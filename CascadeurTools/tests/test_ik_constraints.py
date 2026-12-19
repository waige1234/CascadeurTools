"""Unit coverage for curve sampling, preflight, timer lifecycle and measured results."""
from unittest import TestCase
from unittest.mock import Mock, patch
from contextlib import ExitStack
import math
import CascadeurTools as ct
from CascadeurTools import IK, IKConstraints as live, _core


class SpecTests(TestCase):
    def test_catalog(self):
        self.assertEqual({v['op'].split('.')[1] for v in ct.catalog('IKConstraints')},
                         {'start','solve_range','status','pause','resume','stop','definition'})

    def test_curves(self):
        curve=live._vector_curve({'5':[4,8,-8],1:[0,0,0]})
        self.assertEqual(live._sample(curve,0),[0,0,0])
        self.assertEqual(live._sample(curve,2),[1,2,-2])
        self.assertEqual(live._sample(curve,5),[4,8,-8])
        self.assertEqual(live._sample(curve,9),[4,8,-8])
        for value in ({},[],{True:[0,0,0]},{-1:[0,0,0]},{1:[0,math.nan,2]},{'1':[1,0,0],1:[0,0,0]}):
            with self.assertRaises(ValueError):
                live._vector_curve(value)

    def test_bad_options_no_host_access(self):
        for options in ({},{'apply':1},{'apply':True,'interval_ms':True},
                        {'apply':True,'interval_ms':0},{'apply':True,'insert_keys':1}):
            with self.assertRaises(ValueError):
                live.start([],**options)
        with self.assertRaises(ValueError):
            live.solve_range({},0,1,apply=1)

    def test_invalid_spec(self):
        with patch.object(_core,'domain_scene',return_value=Mock()):
            for spec in ([],{'kind':'delete'},{'kind':'pole','args':{'apply':True}},
                         {'kind':'chain','curves':{'points':{}}},{'kind':'chain','name':''},
                         {'kind':'pole','curves':{'target':{1:[0,0,0]}},'args':{'target':[1,0,0]}}):
                with self.assertRaises(ValueError):
                    live._prepare(spec,0)

    def test_capture_scope_resets_on_exception(self):
        self.assertIsNone(IK._capture_plan.get())
        with patch.object(IK,'chain',side_effect=ValueError('x')):
            with self.assertRaises(ValueError):
                live._preview(dict(kind='chain',args={},curves={}),0)
        self.assertIsNone(IK._capture_plan.get())

    def test_no_overlap_or_feedback(self):
        with patch.object(live,'_preview',return_value={'drivers':{'x':None}}):
            with self.assertRaisesRegex(ValueError,'Overlapping'):
                live._plans([{},{}],0)
            with self.assertRaisesRegex(ValueError,'independent'):
                live._plans([{'args':{'target':'x'}}],0)

    def test_unmet_never_enters_edit(self):
        plan=dict(result=dict(within_tolerance=False),ctx=Mock(frame=3))
        with patch.object(live,'_commit') as edit,patch.object(live,'_row',return_value={}):
            self.assertEqual(live._run(None,[plan],True,True)['status'],'unmet')
            edit.assert_not_called()


class TimerTests(TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.ds=Mock()
        self.ds.get_current_frame.return_value=3
        self.run=dict(ds=self.ds,view=1,seen=None,paused=False,running=False,
                      specs=[],watch=[],timer=Mock(),subscriptions=[],
                      report=dict(state='armed',active=True,first=1,last_frame=4,
                                  insert_keys=False,ticks=0,writes=0,evaluations=0))
        def mock(obj,k,value):
            return self.stack.enter_context(patch.object(obj,k,return_value=value))
        self.stack.enter_context(patch.object(live,'_active',self.run))
        self.stack.enter_context(patch.object(live,'_last',{}))
        mock(_core,'domain_scene',self.ds)
        self.view=mock(_core,'view_scene',1)
        self.sig=mock(live,'_signature',(3,1.))
        self.busy=mock(live,'_busy',None)
        mock(live,'_plans',[])
        mock(IK,'_ready',None)
        self.apply=mock(live,'_run',dict(applied=True,within_tolerance=True,status='matched'))

    def test_no_idle_repeats_and_pause(self):
        live._step(self.run)
        live._step(self.run)
        self.assertEqual(self.apply.call_count,1)
        live.pause()
        self.sig.return_value=(3,4.)
        live._step(self.run)
        self.assertEqual(self.apply.call_count,1)
        live.resume()
        live._step(self.run)
        self.assertEqual(self.apply.call_count,2)
        last=live.status()
        last['last']['applied']=False
        self.assertTrue(live.status()['last']['applied'])

    def test_playback_bounds_and_reentry(self):
        self.busy.return_value='playing'
        live._step(self.run)
        self.assertEqual(live.status()['state'],'playing')
        self.busy.return_value=None
        self.ds.get_current_frame.return_value=0
        live._step(self.run)
        self.assertEqual(live.status()['state'],'outside')
        self.ds.get_current_frame.return_value=3
        self.run['running']=True
        live._step(self.run)
        self.apply.assert_not_called()

    def test_errors_suspend(self):
        self.apply.side_effect=RuntimeError('locked')
        live._step(self.run)
        live._step(self.run)
        self.assertTrue(live.status()['paused'])
        self.assertIn('locked',live.status()['error'])
        self.assertEqual(self.apply.call_count,1)

    def test_partial_suspends(self):
        self.apply.return_value=dict(applied=True,within_tolerance=False,status='partial')
        live._step(self.run)
        self.assertTrue(live.status()['paused'])
        self.assertEqual(live.status()['state'],'partial')

    def test_undo_pauses(self):
        self.sig.side_effect=[(3,0),(3,2),(3,0)]
        live._step(self.run)
        live._step(self.run)
        self.assertEqual(live.status()['state'],'undo_or_revert')
        self.assertEqual(self.apply.call_count,1)

    def test_scene_change_stops_and_drops_stale_ticks(self):
        timer=self.run['timer']
        manager=Mock()
        self.run['subscriptions'].append((manager,1))
        self.view.return_value=2
        live._step(self.run)
        live._step(self.run)
        manager.unsubscribe.assert_called_once_with(1)
        timer.stop.assert_called_once()
        self.assertFalse(live.stop()['active'])
        self.apply.assert_not_called()

    def test_no_bake_while_armed(self):
        with self.assertRaisesRegex(RuntimeError,'Pause'):
            live.solve_range({},1,3,apply=True)

    def test_definition_is_detached_and_needs_explicit_rearm(self):
        self.run['report'].update(reference=1,interval_ms=50)
        self.run['specs']=[dict(kind='chain',name='hand',args={'points':['a','b','c']},
                                curves={'target':live._vector_curve({1:[1,2,3]})})]
        config=live.definition()
        self.assertNotIn('apply',config)
        config['constraints'][0]['args']['points'].clear()
        self.assertEqual(live.definition()['constraints'][0]['args']['points'],['a','b','c'])
        self.assertEqual(config['constraints'][0]['curves']['target'],{'1':[1,2,3]})
        with self.assertRaises(ValueError):
            live.start(**config)
