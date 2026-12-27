"""Offline tests for interactive timing, ownership and rendered preview contracts."""
import math
import unittest
from unittest.mock import patch
from CascadeurTools import (InteractiveIK as I, LiveIK as V, SkinRelay as R, IKConstraints as L,
                            Workflow, _core)


class InteractiveTests(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(I._length(5,36,5,30),160)
        for args in [(0,1,1801,30),(1,0,1,30),(0,3,1,math.nan),(0,9,True,30)]:
            with self.assertRaises(ValueError):
                I._length(*args)

    def test_sampling(self):
        self.assertEqual(I._index(3,8,-1,100),3)
        self.assertEqual(I._index(3,8,101,100),8)
        self.assertEqual(I._goal([[0,0,0],[1,2,3]],.5),[.5,1,1.5])
        self.assertEqual(I._goal([[0,0,0],[1,2,3]],1),[1,2,3])
        self.assertEqual(I._slot(0,.5,30,3),15)
        self.assertEqual(I._slot(0,.49,30,16),16)
        self.assertIsNone(I._timing([0]))
        self.assertAlmostEqual(I._timing([0,.03,.07,.1])['fps'],30)

    def test_tolerance(self):
        self.assertTrue(V._same_input((9,0),(9,.00003)))
        self.assertFalse(V._same_input((9,0),(8,0)))
        self.assertFalse(V._same_input((9,0),(9,.001)))
        self.assertFalse(V._same_input((9,0),(9,math.nan)))

    def test_stale_take(self):
        with patch.object(I,'_take',dict(token='once',state='completed',goals=[[0,0,0]])):
            with self.assertRaises(ValueError):
                I.discard('wrong')
            self.assertEqual(I.pending()['samples'],1)
            self.assertEqual(I.discard('once')['discarded'],1)
            self.assertIsNone(I.pending())

    def test_session_isolation(self):
        with patch.object(L,'_active',dict(display=True)):
            with self.assertRaises(RuntimeError):
                L.pause()
            with self.assertRaises(RuntimeError):
                L.definition()
        with patch.object(L,'_active',dict(report={})):
            with self.assertRaises(RuntimeError):
                I.stop()
        with self.assertRaises(ValueError):
            R.receive_level(None,None,None,None)
        with self.assertRaises(ValueError):
            Workflow.validate([dict(id='bad',op='InteractiveIK.start',args=dict(first=1,last=30))])

    def test_degraded_take(self):
        take = dict(goals=[[]])
        run = dict(report=dict(lost_slots=3,fps=30),take=take,stamps=[],swaps=[],cost=[],acks=[],solve=[])
        with patch.object(L,'_close') as close:
            I._finish(run,'completed')
            close.assert_called_once_with('degraded')
            self.assertEqual(take['state'],'degraded')

    def test_degraded_preview_requires_opt_in(self):
        take = dict(token='test',ds='scene',view='view',state='degraded',file='fixture',
                    specs=[dict(args=dict(target=[0,0,0]))],slots=[0,3],
                    goals=[[1,2,3],[4,5,6]],watch=['tip'])
        with patch.object(I,'_take',take), patch.object(I.F,'_guard'), \
                patch.object(_core,'domain_scene',return_value='scene'), \
                patch.object(_core,'view_scene',return_value='view'), \
                patch.object(I.Scene,'current',return_value={'path':'fixture'}), \
                patch.object(I.Pose,'_frame'), patch.object(L,'_prepare') as prep, \
                patch.object(L,'_plans',return_value=[{}]), patch.object(I.F,'_check'), \
                patch.object(L,'_watch',return_value=['tip']),patch.object(L,'_run') as write:
            with self.assertRaises(ValueError):
                I.commit('test',5)
            result = I.commit('test',5,interpolate=True)
            self.assertEqual(result['interpolated'],2)
            self.assertEqual(result['last'],8)
            self.assertEqual(prep.call_args.args[0]['curves']['target'],{5:[1,2,3],8:[4,5,6]})
            write.assert_not_called()

    def test_refused_entry_only(self):
        error = 'SessionControl::getSession; session exists; current name: Manipulator; new name: IK constraints'
        class Scene:
            def modify_update(self,label,callback):
                if self.enter:
                    callback()
                raise RuntimeError(error)
        scene = Scene()
        with patch.object(_core,'domain_scene',return_value=scene):
            scene.enter = False
            with self.assertRaises(_core.EditOccupied):
                _core.edit('IK constraints',lambda:None)
            scene.enter = True
            with self.assertRaises(RuntimeError) as ctx:
                _core.edit('IK constraints',lambda:None)
            self.assertNotIsInstance(ctx.exception,_core.EditOccupied)

    def test_drag_axes(self):
        axes = I._plane([2,0,0],[0,0,-3])
        self.assertEqual(I._point([1,2,3],axes,.5,(3,5),(5,1)),[2,2,1])
        for bad in ([1,0,1],[0,0,0],[0,math.nan,0],[1,True,0],None):
            with self.assertRaises(ValueError):
                I._plane((1,0,0),bad)
        with self.assertRaises(ValueError):
            I.drag(['arm','elbow'])
        with self.assertRaises(ValueError):
            I.drag([],apply=True,scale=math.inf)

    def test_preview_does_not_skip_an_export(self):
        for kwargs in [dict(scrub=True),dict(channel='x',session='s')]:
            with self.assertRaises(ValueError):
                I.start(1,32,realtime=True,**kwargs)
        with patch.object(L,'_close') as close:
            I._finish(dict(report=dict(fps=30,skipped=2),stamps=[],cost=[],acks=[],swaps=[]),'completed')
            close.assert_called_once_with('degraded')

    def test_drag_reports_native_cost_and_collateral_change(self):
        run = dict(report=dict(fps=30,shown=2,misses=0),drag=[],stamps=[1.,1.03],
                   swaps=[1.,1.03],cost=[101.,90.],acks=[],input_ms=[],swap_ms=[],
                   transaction_samples=[dict(total=99.),dict(total=81.)],outside=[{}])
        with patch.object(I,'_drag_context',return_value=True),patch.object(L,'_close') as close, \
                patch.object(V,'_verify_outside',return_value=dict(ok=False)):
            I._finish(run,'completed')
            close.assert_called_once_with('partial')
        r = run['report']
        self.assertEqual(r['transaction_ms']['total']['mean'],90.)
        self.assertEqual(r['transactions'],2)
        self.assertEqual(r['over_budget'],2)
        self.assertFalse(r['cadence_ok'])

    def test_drag_cancel_before_commit(self):
        run = dict(running=False,report={},ds=None,deadline=math.inf,cancel=True)
        with patch.object(L,'_active',run),patch.object(I,'_finish') as close,patch.object(L,'_run') as write:
            I._drag_tick(run)
            close.assert_called_once_with(run,'interrupted')
            write.assert_not_called()

    def test_async_confirmation(self):
        import struct
        sender = R._Sender.__new__(R._Sender)
        sender.buf = bytearray(72)
        sender.sent,sender.count = 0,2
        sender.packet = struct.Struct('<d')
        sender.post(1,[5])
        self.assertIsNone(sender.poll())
        with self.assertRaises(ValueError):
            sender.post(2,[6])
        self.assertEqual(sender.packet.unpack_from(sender.buf,64),(5,))
        R._put(sender.buf,4,1)
        self.assertGreaterEqual(sender.poll(),0)
        self.assertEqual(sender.sent,1)
        sender.post(2,[6])
        with patch.object(R.time,'perf_counter',return_value=sender.pending[1]+3):
            with self.assertRaises(TimeoutError):
                sender.poll()
        R._put(sender.buf,8,2)
        with self.assertRaises(RuntimeError):
            sender.poll()

    def test_color_readback(self):
        from unittest.mock import Mock
        with self.assertRaises(ValueError):
            R.receive_color(None,None,None,None)
        rig = R._Unreal.__new__(R._Unreal)
        rig.preview,rig.u = object(),Mock()
        render = rig.u.CTSkinLibrary.render_color_preview
        for bad in ([],[5,0,2,3],[0,1,1,3],[12,5,0,4]):
            render.return_value = bad
            with self.assertRaises(RuntimeError):
                rig.color()
        render.return_value = [1234,45,2,17]
        self.assertEqual(rig.color()['color_crc'],17)

    def test_spatial_drag(self):
        axes = I._plane([1,0,0],[0,1,0])
        run = dict(depth_step=.5,scale=.1,depth=0.,report=dict(shift_events=0))
        press = I._travel(run,(50,80),False)
        I._travel(run,(60,70),False)
        I._travel(run,(70,40),True)
        pos = I._travel(run,(72,42),False)
        self.assertEqual(run['report']['shift_events'],1)
        self.assertEqual(I._point([0,0,0],axes,.1,press,pos,run['depth']),[2.2,.8,3.])
        self.assertEqual(I._point([0,0,0],I._plane([0,1,0],[0,0,1]),1,press,press,-1),[-1,0,0])
        for invalid in (True,-1,math.nan,101):
            with self.assertRaises(ValueError):
                I.drag([],apply=True,depth_step=invalid)

    def test_chain_guards(self):
        base = [[0,0,0],[0,1,0],[0,2,0]]
        I._validate_chain([[0,0,0],[1,0,0],[1,0,1]],base)
        for row in [base[:2],[[1,0,0]]+base[1:],base[:2]+[[0,2,1]],base[:2]+[[0,math.inf,0]]]:
            with self.assertRaises(ValueError):
                I._validate_chain(row,base)
        with self.assertRaises(ValueError):
            I.proxy_create([],0,1)
        with patch.object(I,'_proxy',dict(token='real')),patch.object(L,'_active',None):
            with self.assertRaises(ValueError):
                I.proxy_forget('stale')
            self.assertTrue(I.proxy_forget('real')['released'])
            self.assertIsNone(I.proxy_status())

    def test_sparse_protection(self):
        from unittest.mock import Mock
        ds = Mock()
        ds.data_viewer().get_animation_size.return_value = 6
        ds.behaviour_viewer().get_behaviours.return_value = []
        with patch.object(V.Sampling,'capture') as capture:
            V._outside(ds,1,4,{1,4})
            self.assertEqual(capture.call_args.kwargs['frames'],[0,2,3,5])
            V._outside(ds,1,4)
            self.assertEqual(capture.call_args.kwargs['frames'],[0,5])

    def test_point_only_outside_capture(self):
        from unittest.mock import Mock
        ds = Mock()
        ds.data_viewer().get_animation_size.return_value = 4
        bv = ds.behaviour_viewer()
        bv.get_behaviours.side_effect = lambda k: ['p'] if k=='Point' else []
        bv.get_behaviour_owner.return_value = 'id'
        with patch.object(V.Sampling,'capture') as capture:
            V._outside(ds,1,2)
            capture.assert_called_once_with(['id'],frames=[0,3],space='global',channels=['position'])

    def test_stale_proxy_is_not_applied(self):
        from unittest.mock import Mock
        ds,source,proxy = Mock(),Mock(),Mock()
        ds.data_viewer().get_animation_size.return_value = 5
        link = dict(token='id',state='captured',source=source,proxy=proxy,first=1,last=2,
                    layout={},proxy_layout={},source_size=5,refs=['original'],node_ids=['copy'],
                    path=['a','b'],changed={2:'c'})
        with patch.object(I.F,'_guard'),patch.object(I,'_link_state',return_value=link), \
                patch.object(_core,'domain_scene',return_value=ds),patch.object(_core,'view_scene',return_value=source), \
                patch.object(L,'_layout',return_value={}),patch.object(L,'_run') as submit:
            with patch.object(I,'_positions',return_value=['a','edited']):
                with self.assertRaisesRegex(ValueError,'Source points'):
                    I.proxy_commit('id',apply=True)
            with patch.object(I,'_positions',side_effect=[link['path'],['a','d']]):
                with self.assertRaisesRegex(ValueError,'Proxy keys'):
                    I.proxy_commit('id',apply=True)
            self.assertEqual(link['state'],'captured')
            submit.assert_not_called()

    def test_stall_attribution(self):
        report = dict(fps=30,shown=7,stall_count=0,worst_stalls=[])
        I._stall(report,'native',1.,1.025,.021)
        self.assertEqual(report['stall_count'],0)
        for i in range(10):
            I._stall(report,'between_callbacks',1.,1.56+.01*i,.003)
        self.assertEqual(len(report['worst_stalls']),8)
        self.assertEqual(report['stall_count'],10)
        self.assertEqual(report['worst_stalls'][0],
            dict(phase='between_callbacks',after=7,ms=650.,thread_cpu_ms=3.))

    def test_joint_cadence(self):
        r = dict(fps=30,shown=60,swapped=60,misses=0,over_budget=0,swaps=dict(fps=29.98))
        self.assertTrue(I._cadence(r,'completed'))
        for change in [dict(swapped=59),dict(misses=1),dict(over_budget=1),dict(long_swaps=1),
                       dict(shown=1),dict(swaps=dict(fps=29.1))]:
            self.assertFalse(I._cadence(dict(r,**change),'completed'))
        self.assertFalse(I._cadence(r,'partial'))

    def test_joint_options(self):
        for kwargs in [dict(first=0),dict(targets=[]),dict(targets=[[1,2,3]]*2),
                       dict(scale=math.inf),dict(depth_step=math.nan),dict(timeout=0),
                       dict(pace_display=1),dict(apply=1)]:
            with self.assertRaises(ValueError):
                I.joint_ik(['arm','forearm','hand'],**kwargs)
        for seconds in [True,math.nan,.1,301]:
            with self.assertRaises(ValueError):
                I.idle_probe(seconds=seconds)

    @unittest.skipIf(L.g.np is None,'requires numpy')
    def test_joint_swing(self):
        g = L.g
        a,b,c = map(g.vector,[[1,1,1],[1,2,1],[2,2,1]])
        base = [(a,),(b,),(c,)]
        for xyz in [[.8,.5,2.5],[1,1,2],[2,2,1]]:
            target = g.vector(xyz)
            mid,left,right = I._joint_solution(base,target)
            self.assertLess(g.norm(a+left@(b-a)-mid),1e-8)
            self.assertLess(g.norm(mid+right@(c-b)-target),1e-8)
        with self.assertRaises(ValueError):
            I._joint_solution(base,[2,1,10])
        with self.assertRaises(ValueError):
            I._joint_solution([(a,),(b,),(2*b-a,)],[2,1,1])

    def test_native_view_direction(self):
        for dx in (-1,0,1):
            for dy in (-.7,0,.7):
                for dz in (-.4,0,.4):
                    if dx==dy==dz==0:
                        continue
                    d = (dx,dy,dz)
                    name,axis,length = I._direction(d)
                    self.assertAlmostEqual(math.hypot(*axis),1)
                    cam = dict(position=axis,target=[0.,0.,0.])
                    self.assertLess(I._aim_error(cam,name,length,d),1e-9)
        for d in [(0,0,0),(.099,0,0),(1001,0,0),(math.nan,0,0)]:
            with self.assertRaises(ValueError):
                I._direction(d)
        self.assertTrue(math.isinf(I._aim_error(dict(position=[0,1,0],target=[0]*3),'Up',1,[0,1,0])))

    def test_native_point_options(self):
        for kwargs in [dict(first=1),dict(targets=[]),dict(targets=[[1,2,3]],first=0),
                       dict(scale=math.inf),dict(depth_step=math.nan),dict(timeout=0),
                       dict(pace_display=1),dict(apply=1),dict(prepare_ui=1)]:
            with self.assertRaises(ValueError):
                I.native_point('hand',**kwargs)

    def test_native_restore_on_dispatch_exception(self):
        from unittest.mock import Mock
        unit = Mock()
        unit.property.side_effect = lambda k: unit.setFloatValue.call_args.args[0]
        cam = dict(position=[0,0,7],target=[0,0,0],type='PERSPECTIVE')
        view = dict(camera=cam)
        run = dict(items=[None,None,unit],arrow=5.,view='owned',camera=view)
        with patch.object(L,'_active',run),patch.object(_core,'view_scene',return_value='owned'), \
                patch.object(I.Scene,'viewports',return_value=[view]),patch.object(I.Scene,'set_camera') as camera, \
                patch.object(_core,'action',side_effect=RuntimeError('rejected')) as action:
            with self.assertRaisesRegex(RuntimeError,'rejected'):
                I._translate(run,[1.,0.,0.])
        action.assert_called_once()
        camera.assert_called_with(cam['position'],cam['target'],cam['type'])
        unit.setFloatValue.assert_called_with(5.)

    def test_optional_save_window(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import datetime
        from CascadeurTools import Jobs
        self.assertIsNone(I._save_window(None,60))
        for v in (True,29,60.0,86401):
            with self.assertRaises(ValueError):
                I.native_point('hand',autosave_period=v)
        with TemporaryDirectory() as folder:
            path = Path(folder)/'test.log'
            now = datetime.datetime(2026,1,6,12,0,50).timestamp()
            with patch.object(Jobs,'_log',return_value=path),patch.object(I.time,'time',return_value=now):
                self.assertEqual(I._save_window(300,10)['state'],'unknown')
                path.write_bytes(b'2026-01-06 11:50:00,000 Autosaving...\r\n'
                                 b'2026-01-06 12:00:00,000 Autosaving...\r\n')
                self.assertEqual(I._save_window(300,240),dict(state='clear',next_seconds=250.))
                self.assertEqual(I._save_window(300,248)['state'],'risk')
                self.assertEqual(I._save_window(240,10)['state'],'unknown')
                self.assertEqual(I._save_window(30,10)['state'],'unknown')

    def test_dense_and_sparse_point_layout(self):
        from unittest.mock import Mock
        class Keys(tuple):
            def size(self): return len(self)
            def first(self): return self[0]
            def last(self): return self[-1]
            def __iter__(self):
                if len(self)>100:
                    raise AssertionError('Avoid materializing the dense track')
                return super().__iter__()
        layers = {'a':Keys(range(900)), 'b':Keys([0,2,9]),'c':Keys()}
        ds = Mock()
        viewer = ds.layers_viewer()
        viewer.all_layer_ids.return_value = list(layers)
        viewer.layer.side_effect = lambda k: Mock(key_frame_indices=lambda:layers[k])
        sig = I._point_layout(ds)
        self.assertEqual(sig,{'a':(0,899),'b':frozenset([0,2,9]),'c':frozenset()})
        run = dict(control='hand',point_layout=sig)
        self.assertTrue(I._same_layout(run,ds))
        layers['b'] = Keys([0,3,9])
        self.assertFalse(I._same_layout(run,ds))
        layers['b'] = Keys([0,2,9])
        layers['a'] = Keys(range(1,901))
        self.assertFalse(I._same_layout(run,ds))

    def test_quiet_outliner_ownership(self):
        from unittest.mock import Mock
        from types import SimpleNamespace
        import sys
        field,model = Mock(),Mock()
        model.rowCount.return_value = 0
        lease = field,model,'CT_owned'
        for value in ('CT_owned','another',''):
            state = {'text':value}
            field.property.side_effect = state.get
            field.setProperty.side_effect = state.__setitem__
            report = {}
            with patch.dict(sys.modules,{'shiboken6':SimpleNamespace(isValid=lambda item:True)}):
                self.assertEqual(I._filter_matches(lease),value=='CT_owned')
                if value=='another':
                    with self.assertRaises(RuntimeError):
                        I._restore_outliner(lease,report)
                    self.assertFalse(report['outliner_restored'])
                    self.assertEqual(state['text'],'another')
                else:
                    I._restore_outliner(lease,report)
                    self.assertTrue(report['outliner_restored'])
                    self.assertEqual(state['text'],'')
        with self.assertRaises(ValueError):
            I.native_point('hand',quiet_outliner=1)

    def test_paced_point_does_not_overwrite_unconfirmed_frame(self):
        run = dict(control='hand', running=False, ds=None, report=dict(fps=30,shown=1,swapped=0),
                   swap_wait=.05, stamps=[10.], deadline=20.)
        with patch.object(L,'_active',run), patch.object(I,'_return_tick'), \
                patch.object(I,'_finish') as finish, patch.object(I,'_joint_busy') as busy:
            with patch.object(I,'_heartbeat',return_value=(10.09,0.)):
                I._joint_tick(run)
            finish.assert_not_called()
            busy.assert_not_called()
            with patch.object(I,'_heartbeat',return_value=(10.51,0.)):
                I._joint_tick(run)
            finish.assert_called_once_with(run,'unconfirmed_display')
            busy.assert_not_called()

    def test_point_window_options(self):
        for opts in [dict(timeline_window=4),dict(timeline_window=True),dict(timeline_window=901),
                     dict(timeline_window=8.),dict(pipeline=1),dict(pipeline=True,pace_display=False)]:
            with self.assertRaises(ValueError):
                I.native_point('hand',**opts)

    def test_reverse_window_follows_every_frame(self):
        from types import SimpleNamespace
        b = SimpleNamespace(first_visible_frame=0,last_visible_frame=901)
        view = SimpleNamespace(animation_boundary=lambda:b)
        run = dict(view=view,ds=object(),size=902,owned_range=(0,901),original_range=(0,901),
                   timeline_window=48,report=dict(range_changes=0))
        I._move_range(run,854,901)
        for f in range(900,0,-1):
            I._follow_point(run,f)
            self.assertLessEqual(0,b.first_visible_frame)
            self.assertLessEqual(b.first_visible_frame,f)
            self.assertLessEqual(f,b.last_visible_frame)
            self.assertLess(b.last_visible_frame-b.first_visible_frame,48)
        self.assertEqual(run['report']['range_changes'],18)
        with patch.object(_core,'view_scene',return_value=view), patch.object(_core,'domain_scene',return_value=run['ds']):
            I._restore_range(run)
        self.assertTrue(run['report']['range_restored'])
        self.assertEqual(I._visible_range(b),(0,901))

    def test_point_window_ownership(self):
        from types import SimpleNamespace
        b = SimpleNamespace(first_visible_frame=50,last_visible_frame=90)
        view = SimpleNamespace(animation_boundary=lambda:b)
        run = dict(view=view,ds=object(),size=902,owned_range=(50,90),original_range=(0,901),
                   timeline_window=41,report={})
        with patch.object(_core,'view_scene',return_value=object()), self.assertRaises(RuntimeError):
            I._restore_range(run)
        b.first_visible_frame = 49
        with patch.object(_core,'view_scene',return_value=view), patch.object(_core,'domain_scene',return_value=run['ds']):
            with self.assertRaises(RuntimeError):
                I._restore_range(run)
        with self.assertRaises(RuntimeError):
            I._follow_point(run,48)
        self.assertFalse(run['report']['range_restored'])
        self.assertEqual(I._visible_range(b),(49,90))

    def test_point_preparation_yields_and_can_stop(self):
        run = dict(running=False,ds=None,report={},deadline=20.,ready_at=12.)
        with patch.object(L,'_active',run), patch.object(I,'_return_tick'), patch.object(I,'_finish') as finish, \
                patch.object(I,'_heartbeat',return_value=(11.,0.)):
            I._joint_tick(run)
            finish.assert_not_called()
            run['cancel'] = True
            I._joint_tick(run)
            finish.assert_called_once_with(run,'interrupted')

    def test_point_sync_limits_lead(self):
        r = dict(synced=0,shown=1,swapped=0)
        run = dict(report=r)
        with patch.object(L,'_active',run), patch.object(I,'_joint_tick') as tick:
            I._synced(run)
            r['shown'] = 2
            I._synced(run)
            tick.assert_called_once_with(run)
            self.assertEqual(r['synced'],1)
            r['swapped'] = 1
            run['released_done'] = True
            I._synced(run)
            self.assertEqual(r['synced'],2)
            tick.assert_called_once_with(run)
        I._synced({})  # stale queued notification after disposal

    def test_window_stays_inside_original_zoom(self):
        from types import SimpleNamespace
        b = SimpleNamespace(first_visible_frame=51,last_visible_frame=98)
        v = SimpleNamespace(animation_boundary=lambda:b)
        run = dict(view=v,size=902,original_range=(50,100),owned_range=(51,98),
                   timeline_window=48,report=dict(range_changes=0))
        I._follow_point(run,50)
        self.assertEqual(I._visible_range(b),(50,97))

    def test_clock_requires_paced_pipeline(self):
        for kwargs in [dict(render_clock=True),dict(pipeline=True,render_clock=1),
                       dict(render_clock=True,pipeline=True,pace_display=False)]:
            with self.assertRaises(ValueError):
                I.native_point('hand',**kwargs)

    def test_render_and_queued_timings_are_independent(self):
        from types import SimpleNamespace
        report = dict(fps=30,shown=3,swapped=3,transactions=3,misses=0,over_budget=0,
                      long_swaps=1,cadence_ok=False)
        rows = [(t+.001,t+.004,t+.009,t+.010) for t in (0.,.033,.067)]
        run = dict(report=report,stamps=[0.,.033,.067],clock=SimpleNamespace(rows=rows),
                   swaps=[.012,.065,.078],drag=True,event_times=[-.02,.013,.047])
        self.assertTrue(I._render_report(run,'completed'))
        render = report['render']
        self.assertTrue(render['cadence_ok'])
        self.assertFalse(report['cadence_ok'])
        self.assertEqual(render['long_swaps'],0)
        self.assertAlmostEqual(render['queue_ms']['maximum'],22)
        self.assertAlmostEqual(render['input_swap_ms']['mean'],30)
        report['misses'] = 1
        I._render_report(run,'completed')
        self.assertFalse(report['render']['cadence_ok'])
        report['misses'] = 0
        rows[-1] = (.068,.071,.10,.101)
        run['swaps'][-1] = .11
        self.assertTrue(I._render_report(run,'completed'))
        self.assertFalse(report['render']['cadence_ok'])
        self.assertEqual(report['render']['long_swaps'],1)
        run['swaps'][-1] = .078
        self.assertFalse(I._render_report(run,'completed'))
        rows.pop()
        self.assertFalse(I._render_report(run,'completed'))

    def test_clock_rejects_stale_sync(self):
        from unittest.mock import Mock
        clock = Mock()
        clock.sync.return_value = 1
        run = dict(clock=clock,report=dict(shown=2,swapped=1,synced=1))
        with patch.object(L,'_active',run), patch.object(I,'_joint_tick') as tick:
            I._synced(run)
            tick.assert_not_called()
            clock.sync.return_value = 2
            I._synced(run)
            tick.assert_called_once_with(run)

    def test_missing_sync_requests_paint_only(self):
        from unittest.mock import Mock
        run = dict(control='point',running=False,ds=None,window=Mock(),
                   report=dict(fps=30,shown=2,swapped=1,synced=1,pipeline=True),
                   swap_wait=.05,stamps=[9.9,10.],deadline=20.)
        with patch.object(L,'_active',run), patch.object(I,'_return_tick'), \
                patch.object(I,'_point_edit') as edit, patch.object(I,'_heartbeat',return_value=(10.02,0.)):
            I._joint_tick(run)
            I._joint_tick(run)
            run['window'].requestUpdate.assert_called_once()
            edit.assert_not_called()
            self.assertEqual(run['report']['swapped'],1)

    def test_performance_core_selection(self):
        import struct
        def core(i,physical,tier,flags=0,group=0):
            return struct.pack('<IIIH6B',20,0,i,group,i,physical,0,0,tier,flags)
        p = b''.join(core(i,i//2,1) for i in range(8))
        e = core(8,4,0)
        self.assertEqual(I._performance_mask(p+e,511),0x55)
        self.assertEqual(I._performance_mask(p+e,510),0x56)
        self.assertEqual(I._performance_mask(p+e+core(9,5,1,2),1023),0x55)
        for invalid in [p,p+e[:-1],p+e+core(1,1,1,group=1),p[:40]+e]:
            with self.assertRaises(ValueError):
                I._performance_mask(invalid,511)

    def test_parallel_requires_native_clock(self):
        for n in (0.,True,1,2,4,6,8,-1,32):
            with self.assertRaises(ValueError):
                I.native_point('hand',parallel_limit=n)

    def test_scoped_scheduler_cleanup(self):
        from unittest.mock import Mock
        for foreign in (True,False):
            s = I._Schedule.__new__(I._Schedule)
            s.handle,s.owner,s.before,s.thread = 18,11,28,99
            s.original,s.priority,s.mask = 255,0,85
            s.raised = s.changed = True
            s.lib,s.k = Mock(),Mock()
            s.lib.ct_parallelism.return_value = 28
            s.k.GetCurrentThreadId.return_value = 11
            s.k.GetThreadPriority.side_effect = [2,2] if foreign else [1,0]
            s.affinity = Mock(side_effect=[7,7] if foreign else [85,255])
            report = {}
            if foreign:
                with self.assertRaises(RuntimeError):
                    s.close(report)
                s.k.SetThreadPriority.assert_not_called()
                s.k.SetThreadAffinityMask.assert_not_called()
            else:
                s.close(report)
                s.k.SetThreadPriority.assert_called_once_with(99,0)
                s.k.SetThreadAffinityMask.assert_called_once_with(99,255)
            self.assertEqual(report['scheduler_restored'],not foreign)
            s.lib.ct_release.assert_called_once_with(18)

    def test_redraw_does_not_increment_pose_count(self):
        from unittest.mock import Mock
        run = dict(report=dict(shown=11,render_requests=0),window=Mock())
        I._keep_rendering(run)
        with patch.object(L,'_active',run):
            I._keep_rendering(run)
            run['released_done'] = True
            I._keep_rendering(run)
        run['window'].requestUpdate.assert_called_once()
        self.assertEqual(run['report'],dict(shown=11,render_requests=1))
