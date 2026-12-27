"""Offline protocol, clock and safety regression."""
import copy
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from CascadeurTools import LiveIK as I, MotionRelay as M, RelayPeers as P, Workflow, IKConstraints as L


class RelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()/'local'
        self.d = M.create(self.path,'blender',['Arm'],targets=['arm.target'],first=1,last=2)
        self.s = self.d['session']
        self.targets = {'arm.target':[.4,0,1.5]}
        self.pose = dict(Arm=dict(id='one',parent=None,position=[40,150,0],rotation=[1,0,0,0]))

    def send(self,f=1):
        t = M.submit(self.path,self.s,f,self.targets)
        M._emit(self.path,self.d,f,self.pose,t)
        return M.receive(self.path,self.s,f)

    def test_basis(self):
        q = [.5,.5,-.5,.5]
        for peer,position,rotation in [('unreal',[10,30,20],[.5,-.5,-.5,.5]),
                                       ('blender',[.1,-.3,.2],[.5,.5,-.5,-.5])]:
            v=M.convert([10,20,30],q,peer=peer)
            self.assertEqual(v,dict(position=position,rotation=rotation))
            self.assertEqual(M.convert(**v,peer=peer,inverse=True),
                             dict(position=[10,20,30],rotation=q))

    def test_bad_inputs(self):
        for v in ([math.nan,0,0],[1,True,3],[1,2]):
            with self.assertRaises(ValueError):
                M.convert(v,peer='unreal')
        with self.assertRaises(ValueError):
            M.convert([0]*3,[0]*4,peer='unreal')
        with self.assertRaises(ValueError):
            M.create(self.path,'unreal',['hand','Hand'])
        with self.assertRaises(FileExistsError):
            M.create(self.path,'unreal',['hand'])

    def test_pending_and_order(self):
        self.assertEqual(M.receive(self.path,self.s,1)['status'],'pending')
        for s,f,t in [(self.s,0,self.targets), ('wrong',1,self.targets),
                      (self.s,1,{}), (self.s,2,self.targets)]:
            with self.assertRaises(ValueError):
                M.submit(self.path,s,f,t)

    def test_receipts(self):
        for f in [1,2]:
            row=self.send(f)
            obs=copy.deepcopy(row['values'])
            obs['Arm']['rotation'][0]=-1
            ack=M.acknowledge(self.path,self.s,f,row['digest'],obs)
            self.assertEqual(ack['maximum']['rotation'],0.)
            with self.assertRaises(FileExistsError):
                M.acknowledge(self.path,self.s,f,row['digest'],obs)
        self.assertEqual(M.report(self.path,self.s)['status'],'completed')

    def test_fail_closed(self):
        r=self.send()
        obs=copy.deepcopy(r['values'])
        obs['Arm']['position'][1]+=.001
        for digest,v in [(r['digest'],obs),('old',r['values']),(r['digest'],{})]:
            with self.assertRaises(ValueError):
                M.acknowledge(self.path,self.s,1,digest,v)
        with self.assertRaises(ValueError):
            M.submit(self.path,self.s,1,self.targets)
        self.assertEqual(M.report(self.path,self.s)['frames'],0)

    def test_damaged_and_cross_frame(self):
        self.send()
        data=(self.path/'pose-1.json').read_bytes()
        (self.path/'pose-2.json').write_bytes(data)
        with self.assertRaises(ValueError):
            M.receive(self.path,self.s,2)
        (self.path/'pose-1.json').write_bytes(data.replace(b'Arm',b'Leg'))
        with self.assertRaises(ValueError):
            M.receive(self.path,self.s,1)

    def test_unclaimed_peer(self):
        with self.assertRaises(ValueError):
            P.run(self.path,self.s)
        with self.assertRaises(ValueError):
            P.run(self.path,self.s,confirm=True,targets=[])

    def test_hierarchy(self):
        row=dict(schema={'b':['2','1'],'a':['1',None]},values={'a':{},'b':{}})
        self.assertEqual(P._order(row),[('a',None),('b','a')])
        row['schema']['a'][1]='2'
        with self.assertRaises(ValueError):
            P._order(row)

    def test_target_binding(self):
        with self.assertRaises(ValueError):
            I._relay(self.path,self.s,1,2,30,[])
        with self.assertRaises(ValueError):
            I._relay(self.path,self.s,1,2,24,[])
        with self.assertRaises(ValueError):
            I._relay(self.path,self.s,1,2,30,[dict(name='arm',args={'target':'ctrl'})])


class LiveTests(unittest.TestCase):
    def test_clock_options(self):
        for kw in [dict(mode='follow'),dict(apply=True),dict(fps=True),dict(timeout=0),
                   dict(channel='file'),dict(fps=float('nan')),dict(mode='sequence')]:
            with self.assertRaises(ValueError):
                I.start({},0,1,**kw)

    def test_no_nested_job(self):
        for op,args in [('LiveIK.start',dict(constraints={},first=0,last=1)),
                        ('MotionRelay.info',dict(path='sample'))]:
            with self.assertRaises(ValueError):
                Workflow.validate([dict(id='bad',op=op,args=args)])

    def test_timeout_while_paused(self):
        run=dict(paused=True,started=1,deadline=2,next_due=1,running=False,
                 report=dict(active=True),subscriptions=[])
        with patch.object(L,'_active',run),patch.object(L,'_last',{}),patch.object(I,'_clock',return_value=3):
            I._tick(run)
            self.assertEqual(I.status()['state'],'timeout')
            I._tick(run)
            self.assertIsNone(L._active)

    def test_no_reentry(self):
        run=dict(running=True)
        with patch.object(L,'_active',run):
            I._tick(run)
            self.assertEqual(run,{'running':True})

    def test_last_frame(self):
        r=dict(accepted=0,last_frame=2)
        run=dict(report=r,cursor=1,pending=(1,'x'))
        with patch.object(I,'_end') as end:
            I._finish_frame(run,1)
            self.assertIsNone(run['pending'])
            self.assertEqual(run['cursor'],2)
            end.assert_not_called()
            I._finish_frame(run,2)
            end.assert_called_once_with(run,'completed')
            self.assertEqual(r['accepted'],2)

    def test_block_options(self):
        for kw in (dict(block_size=True),dict(block_size=2),
                   dict(mode='sequence',apply=True,channel='p',session='s',block_size=2)):
            with self.assertRaises(ValueError):
                I.start({},0,1,**kw)

    def test_block_transaction_and_cache(self):
        run = dict(ds=None,cache={},deadline=1e20,watch=[],baseline={0:(),1:()},
                   report=dict(block_size=2,last_frame=1,transactions=0))
        result = dict(within_tolerance=True,applied=True,results=[dict(frame=0),dict(frame=1)])
        with patch.object(L,'_signature',return_value=()),patch.object(L,'_plans',return_value=[]), \
                patch.object(L,'_run',return_value=result) as solve:
            a = I._solve(run,[],0,False)
            b = I._solve(run,[],1,False)
        self.assertTrue(a['applied'])
        self.assertFalse(b['applied'])
        self.assertEqual(b['results'],[dict(frame=1)])
        self.assertEqual(run['report']['last_written_block'],[0,1])
        solve.assert_called_once()

    def test_outside_failures_stop_success(self):
        run = dict(report=dict(accepted=0,last_frame=3),outside=[{}])
        with patch.object(I,'_verify_outside',return_value=dict(ok=False)),patch.object(I,'_end') as end:
            I._finish_frame(run,3)
            end.assert_called_once_with(run,'partial')

    def test_no_blind_repetition_when_inputs_change(self):
        run = dict(ds=None,cache={},watch=[],baseline={0:(),1:(1,)},
                   report=dict(block_size=2,last_frame=1))
        with patch.object(L,'_signature',return_value=(2,)),patch.object(L,'_plans',return_value=[]), \
                patch.object(L,'_run') as solve:
            with self.assertRaisesRegex(ValueError,'Input changed'):
                I._solve(run,[],0,False)
            solve.assert_not_called()

    def test_synchronous_adjustments_are_bounded_by_original(self):
        original = {2:(2,0.,0.,0.),3:(3,0.,0.,0.)}
        run = dict(original=original,baseline=original.copy(),drift_limit=.001,
                   report=dict(native_adjustments=0,peak_adjustment=0.))
        I._refresh(run,{2:(2,.0006,0.,0.)})
        self.assertEqual(run['report']['peak_adjustment'],.0006)
        for bad in [(2,.0011,0.,0.),(2,math.nan,0.,0.),(2,1.),(1,0.,0.,0.)]:
            with self.assertRaises(ValueError):
                I._refresh(run,{3:(3,.0001,0.,0.),2:bad})
        self.assertEqual(run['baseline'][3],original[3])
        self.assertEqual(run['baseline'][2][1],.0006)
        self.assertEqual(run['report']['native_adjustments'],1)

    def test_future_external_change_blocks_write_even_below_tolerance(self):
        run = dict(ds=None,cache={},watch=[],deadline=math.inf,baseline={1:(1,0.,0.,0.)},
                   drift_limit=.001,report=dict(mode='sequence',block_size=1,last_frame=1))
        plan = dict(result=dict(kind='chain'),passes=1)
        with patch.object(L,'_plans',return_value=[plan]),patch.object(L,'_watch',return_value=[]), \
                patch.object(I,'_positions',return_value={1:(1,.00001,0.,0.)}),patch.object(L,'_run') as write:
            with self.assertRaisesRegex(ValueError,'Future input'):
                I._solve(run,[],0,False)
            write.assert_not_called()
            self.assertEqual(plan['passes'],3)

    def test_driver_layer_filter_is_read_only(self):
        from unittest.mock import Mock
        ctx = Mock()
        ctx._validate_tracks.return_value = ['a','a','b']
        rows = [dict(kind='layer',id=x,name=x,keys=[0]) for x in 'cab']
        p = dict(ctx=ctx,drivers={},result=dict(within_tolerance=True))
        with patch.object(I.FootIK,'_guard'),patch.object(I._core,'domain_scene'), \
                patch.object(I.Pose,'_frame',return_value=0),patch.object(L,'_prepare'), \
                patch.object(L,'_plans',return_value=[p]),patch.object(I.Timeline,'layers',return_value=rows), \
                patch.object(I._core,'edit') as edit:
            result = I.driven_layers({},reference=0)
            self.assertEqual(result['layer_ids'],['a','b'])
            self.assertTrue(result['within_tolerance'])
            rows.pop()
            with self.assertRaises(ValueError):
                I.driven_layers({},reference=0)
            edit.assert_not_called()
