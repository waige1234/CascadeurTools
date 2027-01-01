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


class TestStartValidation(unittest.TestCase):
    def test_point_tolerance_preflight(self):
        for limit in [0, .001, None]:
            self.assertTrue(c.validate(dict(op='Jobs.start',args=dict(kind='unbaking',point_tolerance=limit)))['ok'])
        for limit in [False, '1', -1, float('nan')]:
            with self.assertRaises(ValueError):
                j._validate_start(dict(kind='unbaking',point_tolerance=limit))
        with self.assertRaises(TypeError):
            j._validate_start(dict(kind='rig',point_tolerance=.1))

    def test_point_samples_require_complete_finite_values(self):
        a = {'hand': [[0.,0.,0.]]}
        self.assertEqual(j._point_error(a,{'hand':[[3,4,0]]},1),(1,5.))
        with self.assertRaises(ValueError):
            j._point_error(a,{'hand':[]},1)
        with self.assertRaises(ValueError):
            j._point_error(a,{'hand':[[0,0,float('nan')]]},1)

    def test_unbake_detects_drift_and_keeps_evidence(self):
        ds = object()
        for limit, status in ((None,'completed'),(1.,'completed'),(.01,'failed')):
            key = 'unbake'
            job = dict(id=key,operation='unbaking',phase='verify',scene=ds,frames=[0],
                       deadline=float('inf'),point_tolerance=limit,points={'P':[[0,0,0]]},
                       keys=[dict(layer_id='l',frames=[0])])
            with patch.object(j,'_job',job),patch.object(j,'_history',{}), \
                    patch.object(j._core,'domain_scene',return_value=ds),patch.object(j._host,'dialog',return_value=None), \
                    patch.object(j.Keyframe,'list_keys',return_value=job['keys']), \
                    patch.object(j,'_capture',return_value={'P':[[1,0,0]]}) as capture:
                r = j.status(key)
                self.assertEqual(r['status'],status)
                self.assertEqual(r['max_point_error'],1.)
                self.assertEqual(j.status(key),r)
                capture.assert_called_once()

    def test_capture_keeps_identity_and_frame_order(self):
        from unittest.mock import Mock
        ds = Mock()
        bv = ds.behaviour_viewer.return_value
        bv.get_behaviours.return_value = [1, 2, 3]
        bv.get_behaviour_owner.side_effect = ['left', 'left', 'right']
        points = dict(left=[[1, 2, 3], [2, 3, 4]], right=[[3, 4, 5], [4, 5, 6]])
        tracks = {key: {'values': {'position': values}} for key, values in points.items()}
        with patch.object(c.Sampling, 'capture', return_value=dict(tracks=tracks)) as scan:
            self.assertEqual(j._capture(ds, [4, 7]), points)
            scan.assert_called_once_with(['left', 'right'], frames=[4, 7], space='global',
                                         channels=['position'], scene=ds)
            bv.get_behaviours.return_value = []
            with self.assertRaises(ValueError):
                j._capture(ds, [4, 7])

    def test_known_modes_and_options_are_offline(self):
        row = {'Bone name':'arm_l', 'Joint name':'upperarm_l'}
        template = {'Document':[{'Sections':[{'Names':[row]}]}]}
        valid = [dict(kind=kind, mode=mode)
                 for kind in ('physics', 'ragdoll') for mode in (None, 'all', 'keys')]
        valid += [dict(kind='unbaking', mode=mode) for mode in (None, 'full', 'keys', 'interpolation')]
        valid += [dict(kind='physics', timeout=.1, require_pro=True),
                  dict(kind='physics', timeout=3600, require_pro=False),
                  dict(kind='rig'), dict(kind='rig', path='missing.qrigcasc', create_autoposing=None),
                  dict(kind='rig', overrides={'arm_l':'upperarm_l'}, allow_hinge_warnings=True),
                  dict(kind='rig', use_bind_pose=True),
                  dict(kind='rig', use_bind_pose=True, free_knees='both'),
                  dict(kind='rig', use_bind_pose=True, free_elbows='right'),
                  dict(kind='rig', content=template, overrides={}, create_autoposing=False)]
        with patch.object(j, 'active') as active, patch.object(j._host, 'dialog') as dialog, \
                patch.object(j._core, 'domain_scene') as scene, patch.object(j.Path, 'read_text') as read:
            for args in valid:
                with self.subTest(args=args):
                    self.assertTrue(c.validate(dict(op='Jobs.start', args=args))['ok'])
            active.assert_not_called()
            scene.assert_not_called()
            dialog.assert_not_called()
            read.assert_not_called()

    def test_start_checks_full_batch_before_any_dispatch(self):
        invalid = [dict(kind='physics', timeout=value) for value in
                   (0, -1, 3600.01, False, float('inf'), float('nan'), {'$ref':'step'})]
        invalid += [dict(kind='unknown'), dict(kind='physics', mode='full'),
                    dict(kind='physics', require_pro=1), dict(kind='physics', allow_refs=True),
                    dict(kind='ragdoll', require_pro=False), dict(kind='ragdoll', mode='physics'),
                    dict(kind='unbaking', mode='all'), dict(kind='unbaking', require_pro=True),
                    dict(kind='rig', mode='all'), dict(kind='rig', allow_hinge_warnings=1),
                    dict(kind='rig', use_bind_pose=1), dict(kind='rig', use_bind_pose=None),
                    dict(kind='rig',free_knees='left'), dict(kind='rig',use_bind_pose=True,free_knees=True),
                    dict(kind='rig',free_elbows='left'), dict(kind='rig',use_bind_pose=True,free_elbows=None),
                    dict(kind='rig', create_autoposing='False'), dict(kind='rig', unexpected=True),
                    dict(kind='rig', path='a', content={}), dict(kind='rig', path=''),
                    dict(kind='rig', path='a', overrides={'arm_l':'left'}),
                    dict(kind='rig', content={'Document':[]}), dict(kind='rig', content='{'),
                    dict(kind='rig', overrides=['arm_l'])]
        first = dict(op='Timeline.set_frame', args=dict(frame=1))
        with patch.object(c, '_run_batch') as dispatch, patch.object(j._host, 'dialog') as dialog, \
                patch.object(j._core, 'domain_scene') as scene:
            for args in invalid:
                item = dict(op='Jobs.start', args=args)
                with self.subTest(args=args):
                    with self.assertRaisesRegex((ValueError, TypeError), r'batch\[1\]'):
                        c.validate(dict(batch=[first, item]))
                    with self.assertRaisesRegex((ValueError, TypeError), r'batch\[1\]'):
                        c.batch([first, item], stop_on_error=False)
                    with self.assertRaises((ValueError, TypeError)):
                        j.start(**args)
            dispatch.assert_not_called()
            dialog.assert_not_called()
            scene.assert_not_called()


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

    def test_submit_reserves_slot_without_self_blocking(self):
        def write(*args,**kwargs):
            self.assertIsNone(j.active())
            with self.assertRaisesRegex(RuntimeError,'dispatching'):
                self.submit()
            return dict(status='matched')
        with patch.object(c,'call',side_effect=write) as edit:
            key = self.submit()
            edit.assert_called_once()
        self.assertEqual(j.active()['job_id'],key)
        self.assertFalse(j._dispatching)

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
