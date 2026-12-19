import unittest
from unittest.mock import patch
import CascadeurTools as c
from CascadeurTools import Jobs as j
from CascadeurTools.Jobs import _matches


class TestMatches(unittest.TestCase):
    def test_nested_equal(self):
        self.assertTrue(_matches({"a": {"b": 1}}, {"a": {"b": 2}}, {"path": ["a", "b"], "equals": 2}))

    def test_changed(self):
        self.assertTrue(_matches({"a": 1}, {"a": 3}, {"path": ["a"], "changed": True}))

    def test_bool_not_number(self):
        self.assertFalse(_matches({"a": True}, {"a": True}, {"path": ["a"], "equals": 1}))

    def test_tolerance(self):
        self.assertTrue(_matches({"a": 5.0}, {"a": 5.1}, {"path": ["a"], "equals": 5.0, "tolerance": 0.2}))

    def test_invalid_path(self):
        with self.assertRaises(ValueError):
            _matches({"a": 1}, {"a": 3}, {"path": ["missing"], "equals": 3})

    def test_missing_or_conflicting(self):
        for check in ({},{'changed':False},{'changed':True,'equals':1},
                      {'equals':1,'tolerance':-1},{'equals':1,'tolerance':float('nan')},
                      {'changed':True,'tolerance':1}):
            with self.subTest(check=check), self.assertRaises(ValueError):
                _matches(1,2,check)

    def test_list_path_and_nested_types(self):
        self.assertFalse(_matches([],[],{'equals':[False]}))
        self.assertFalse(_matches([1],[1],{'equals':[True]}))
        self.assertTrue(_matches([2],[4],{'path':[0],'equals':4}))
        for k in (-1,False,1,'0',None):
            with self.assertRaises(ValueError):
                _matches([1],[1],{'path':[k],'changed':True})


class TestJobs(unittest.TestCase):
    def setUp(self):
        for patcher in [patch.object(j,'_job',None),patch.object(j,'_history',{}),
                        patch.object(j._host,'dialog',return_value=None),
                        patch.object(j._core,'domain_scene',return_value=object())]:
            self.enterContext(patcher)
        self.move = self.enterContext(patch.object(j._core,'action',return_value={'status':'dispatched'}))
        self.observe = j._read
        self.read = self.enterContext(patch.object(j,'_read',return_value={'frame':1}))
        self.check = {'op':'Timeline.info','path':['frame'],'equals':2}

    def submit(self,**options):
        return j.submit('Timeline.navigate',[self.check],{'destination':'next'},**options)['job_id']

    def test_stable_polls_reset_and_receipt(self):
        self.read.side_effect = [{'frame':i} for i in (1,2,1,2,2,1)]
        key = self.submit()
        with self.assertRaises(RuntimeError):
            self.submit()
        self.assertEqual([j.status(key)['consecutive'] for _ in range(4)],[1,0,1,2])
        self.move.assert_called_once()
        j.status(key)['observed'][0]=3
        j.cancel(self.submit())
        self.assertEqual(j.status(key)['observed'],[2])
        self.assertEqual([r['status'] for r in j.history()],['cancelled','completed'])

    def test_invalid_checks_cannot_dispatch(self):
        self.read.side_effect = self.observe
        invoke = self.enterContext(patch.object(c,'call',return_value={'frame':1}))
        for check in [dict(self.check,equals=1),dict(self.check,path=['missing']),
                      {'op':'Scene.clear_selection','changed':True},
                      {'op':'Timeline.playback','args':{'playing':True},'changed':True}]:
            with self.assertRaises(ValueError):
                j.submit('Timeline.navigate',[check],{'destination':'next'})
        self.move.assert_not_called()
        self.assertEqual([args.args[0] for args in invoke.call_args_list],['Timeline.info']*2)

    def test_dialog_or_scene_change(self):
        key = self.submit()
        with patch.object(j._host,'dialog',return_value='modal'):
            self.assertEqual(j.status(key)['status'],'blocked')
        key = self.submit()
        with patch.object(j._core,'domain_scene',return_value=object()):
            self.assertEqual(j.status(key)['status'],'failed')
        self.assertEqual(self.read.call_count,2)

    def test_expired_job_archived_without_dispatch(self):
        key = self.submit()
        j._job['deadline']=0
        self.assertIsNone(j.active())
        self.assertEqual(j.status(key)['status'],'timeout')
        self.assertEqual(self.move.call_count,1)

    def test_history_bounded(self):
        for i in range(65):
            j.cancel(self.submit())
        self.assertEqual(len(j.history(64)),64)
        with self.assertRaises(ValueError):
            j.status('missing')
