import unittest
from unittest.mock import patch
import json
import tempfile
from pathlib import Path
from CascadeurTools import Bridge, Regression as suite, _state, Scene


class TestSuite(unittest.TestCase):
    def test_long_load_case_is_opt_in_and_measures_both_budgets(self):
        from CascadeurTools.tests.live_suite import _soak_summary
        with tempfile.TemporaryDirectory() as root, patch.object(suite,'__file__',str(Path(root)/'test.py')), \
                patch.object(suite,'_call',return_value=[]),patch.object(suite,'_coverage'), \
                patch.object(suite,'_fixture',return_value=None):
            self.assertTrue({'memory_soak','file_soak','reuse_soak'}.isdisjoint(case['case'] for case in suite.run()['results']))
        self.assertEqual(suite.CASES['file_soak'][0][1].split().count('file_samples'),12)
        self.assertEqual(suite.CASES['memory_soak'][0][1].split()[1:-1],
                         ['soak_collect','soak_open','soak_leave','history_close']*60)
        with self.assertRaises(ValueError):
            _soak_summary([])
        summary = _soak_summary([dict(resident_mib=2000-i,private_mib=4500+3*i) for i in range(60)])
        self.assertEqual(summary['resident_mib']['slope'],-1)
        self.assertEqual(summary['private_mib'],dict(first10=4513.5,last10=4663.5,
                                                   low=4500,high=4677,slope=3))

    def test_regression_refuses_open_work_before_collection(self):
        from CascadeurTools.tests import live_suite
        for tabs,count in (([dict(path='file.casc')],0),([dict(path='')],1),
                           ([dict(path='')]*2,0)):
            with patch.object(live_suite,'_idle'),patch.object(Scene,'list_scenes',return_value=tabs), \
                    patch.object(Scene,'current',return_value=dict(object_count=count)), \
                    patch.object(Scene,'_before_load') as collect:
                with self.assertRaisesRegex(RuntimeError,'dedicated host'):
                    live_suite.step('test','preflight')
                collect.assert_not_called()

    def test_unknown_and_empty(self):
        with patch.object(suite,'_call') as run:
            for cases in (['pose','bogus'],[], 'rig'):
                with self.assertRaises(ValueError):
                    suite.run(cases)
            run.assert_not_called()

    def test_cleanup_on_assertion_and_stop_on_disconnect(self):
        for error,expected in ((AssertionError('bad pose'),True),(Bridge.BridgeError('timeout'),False)):
            calls = []
            def host(token,stage,*args):
                calls.append(stage)
                if stage=='finish':
                    return {'restored':True}
                if stage=='pose':
                    raise error
                if stage=='begin':
                    return 'folder'
                return []
            with tempfile.TemporaryDirectory() as root, patch.object(suite,'__file__',str(Path(root)/'test.py')), \
                    patch.object(suite,'_call',side_effect=host):
                report = suite.run(['pose','rig'])
                self.assertEqual(report['status'],'failed')
                self.assertEqual(report['results'][0]['fixtures'][0]['restored'],expected)
                self.assertEqual('finish' in calls,expected)
                self.assertEqual('rig' in calls,expected)
                self.assertEqual(report,json.loads(Path(report['report']).read_text(encoding='utf8')))

    def test_queue_stops(self):
        with patch.object(Bridge,'run_verified',side_effect=[{'status':'completed'},{'status':'blocked'}]) as call:
            task = dict(op='Timeline.navigate', args={'destination':'next'},
                        checks=[dict(op='Timeline.info',path=['frame'],changed=True)])
            r = Bridge.run_queue([task]*3)
            self.assertFalse(r['ok'])
            self.assertEqual(call.call_count,2)

    def test_no_dispatch_for_bad_interval(self):
        with patch.object(Bridge,'run') as run:
            with self.assertRaises(ValueError):
                Bridge.run_verified('Timeline.navigate',[],interval=False)
            run.assert_not_called()


class TestState(unittest.TestCase):
    def test_checksum_state_and_legacy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'a.casc'
            path.write_bytes(b'Test')
            data = dict(version=2,sha256=_state._digest(path),checksum=_state._checksum({'a':1}),state={'a':2})
            sidecar = _state._companion(path)
            sidecar.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'checksum'):
                _state._load(path)
            data['version']=1
            sidecar.write_text(json.dumps(data))
            self.assertEqual(_state._load(path),data['state'])

    def test_unsupported_does_not_trigger_reset_or_pro(self):
        state = {'Physics/Clean kinematic collisions#0:0':True,'Copier/#1:0':False}
        with patch.object(_state.AutoPhysics,'settings',return_value={}), \
                patch.object(_state,'_unit',return_value=False) as unit:
            changes,units,skipped = _state._setting_plan(state,{k:not v for k,v in state.items()})
            self.assertEqual((changes,units,skipped),({},{},list(state)))
            unit.assert_called_once_with('Copier/#1:0',False,False)

    def test_preview_is_not_a_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(_state,'capture',return_value={'physics':True}), \
                patch.object(Scene,'save_as') as save:
            with self.assertRaises(ValueError):
                Scene.save_workspace(Path(folder)/'a.casc')
            save.assert_not_called()

    def test_layer_shape_protects_keys(self):
        row = dict(id='id',locked=False,visible=True,keys=[0,3,4])
        self.assertEqual(_state._shape([row]),_state._shape([dict(row,locked=True)]))
        self.assertNotEqual(_state._shape([row]),_state._shape([dict(row,keys=[0,1,4])]))
        self.assertEqual(_state._shape([row],True),_state._shape([dict(row,keys=[0])],True))

    def test_native_boundary_can_exceed_data(self):
        with patch.object(_state._core,'view_scene') as view:
            bounds = view.return_value.animation_boundary.return_value
            bounds.last_frame=bounds.last_visible_frame=18
            _state._restore_bounds(dict(first=0,last=100,visible_first=0,visible_last=101,frame_count=21))
            self.assertEqual((bounds.last_frame,bounds.last_visible_frame),(100,101))

    def test_fail_fast_stops_after_cleanup(self):
        def host(token,stage,*args):
            if stage=='begin':
                return 'folder'
            if stage=='pose':
                raise AssertionError('bad pose')
            if stage=='finish':
                return {'restored':True}
            return []
        with tempfile.TemporaryDirectory() as folder,patch.object(suite,'__file__',str(Path(folder)/'test.py')), \
                patch.object(suite,'_call',side_effect=host):
            report = suite.run(['pose','rig'],repeat=2,fail_fast=True)
            self.assertEqual(report['requested'],4)
            self.assertEqual(len(report['results']),1)
            self.assertTrue(report['results'][0]['fixtures'][0]['restored'])
