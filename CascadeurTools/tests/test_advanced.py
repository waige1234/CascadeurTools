from unittest import TestCase

from CascadeurTools import Rigging, Timeline


class TestTimelineFolderLayers(TestCase):
    def test_nested_folders(self):
        rows = [
            {"id": "root", "kind": "folder", "parent_id": None},
            {"id": "a", "kind": "layer", "parent_id": "root"},
            {"id": "b", "kind": "folder", "parent_id": "root"},
            {"id": "c", "kind": "folder", "parent_id": "b"},
            {"id": "d", "kind": "layer", "parent_id": "c"},
        ]
        self.assertEqual(Timeline._folder_layers(rows, "root"), ["a", "d"])

    def test_unordered_input(self):
        rows = [
            {"id": "l1", "kind": "layer", "parent_id": None},
            {"id": "f1", "kind": "folder", "parent_id": None},
            {"id": "l2", "kind": "layer", "parent_id": "f1"},
        ]
        self.assertEqual(Timeline._folder_layers(rows, "f1"), ["l2"])

    def test_unknown_folder(self):
        rows = [{"id": "x", "kind": "layer", "parent_id": None}]
        with self.assertRaises(ValueError):
            Timeline._folder_layers(rows, "missing")

    def test_layer_as_root(self):
        rows = [{"id": "l1", "kind": "layer", "parent_id": None}]
        with self.assertRaises(ValueError):
            Timeline._folder_layers(rows, "l1")

    def test_cycle(self):
        rows = [
            {"id": "a", "kind": "folder", "parent_id": "b"},
            {"id": "b", "kind": "folder", "parent_id": "a"},
        ]
        with self.assertRaises(ValueError):
            Timeline._folder_layers(rows, "a")

    def test_duplicate_ids(self):
        rows = [
            {"id": "root", "kind": "folder", "parent_id": None},
            {"id": "l1", "kind": "layer", "parent_id": "root"},
            {"id": "l1", "kind": "layer", "parent_id": "root"},
        ]
        with self.assertRaises(ValueError):
            Timeline._folder_layers(rows, "root")


class TestRigDelta(TestCase):
    def test_same_count_different_ids(self):
        self.assertEqual(Rigging._rig_delta({'Joint':['a','b'],'Mesh':['m']},
                                            {'Joint':['b','c'],'Mesh':['m']}),
                         {'lost':{'Joint':['a']},'added':{'Joint':['c']}})

    def test_missing_and_new(self):
        self.assertEqual(Rigging._rig_delta({'Point':['z','a']},{'Constraint':['x']}),
                         {'lost':{'Point':['a','z']},'added':{'Constraint':['x']}})

    def test_no_changes(self):
        self.assertEqual(Rigging._rig_delta({},{}),{'lost':{},'added':{}})


class TestRigAudit(TestCase):
    def baseline(self):
        return dict(topology={'j':['elbow',None]},groups={'Joint':['j'],'MeshObject':['m']},
                    keys={'k':[0]},frames=1,samples={'j':{'global_rotation':[[1,0,0,0]]}})

    def test_rotation_sign(self):
        after = self.baseline()
        after['samples']['j']['global_rotation'][0][0] = -1
        self.assertTrue(Rigging._verify_skeleton(self.baseline(),after,.01)['matched'])

    def test_mesh_replacement(self):
        after = self.baseline()
        after['groups']['MeshObject'] = ['other']
        self.assertFalse(Rigging._verify_skeleton(self.baseline(),after,.01)['matched'])

    def test_key_loss(self):
        after = self.baseline()
        after['keys'].clear()
        self.assertFalse(Rigging._verify_skeleton(self.baseline(),after,.01)['matched'])

    def test_drift(self):
        after = self.baseline()
        after['samples']['j']['global_rotation'][0] = [0,1,0,0]
        self.assertFalse(Rigging._verify_skeleton(self.baseline(),after,.01)['matched'])

    def test_bad_tolerance(self):
        for x in (True,-1,float('nan')):
            with self.assertRaises(ValueError):
                Rigging._verify_skeleton(self.baseline(),self.baseline(),x)


class TestControls(TestCase):
    def test_invalid_player_settings(self):
        for args in (dict(playing=1),dict(seconds=0),dict(seconds=float('inf')),dict(loop='true')):
            with self.assertRaises(ValueError):
                Timeline.playback(**args)

    def test_invalid_section(self):
        from types import SimpleNamespace
        from CascadeurTools import Keyframe
        api = SimpleNamespace(Interpolation=None,IkFk=None,Fixation=None,Tangents=None)
        for changes in (dict(label=True),dict(unknown=42),dict(left_weight_velocity=float('nan')),
                        dict(right_weight_velocity=-1),dict(description=4),{}):
            with self.assertRaises(ValueError):
                Keyframe._validated_fields(changes,api)

    def test_independent_key_interval(self):
        from types import SimpleNamespace as Obj
        from CascadeurTools import Keyframe
        section = Obj(key=Obj(common=Obj(ik_fk='IK',fixation='Free')),
                      interval=Obj(common=Obj(ik_fk='IK',fixation='Free')))
        Keyframe._patch_section(section,dict(key_ik_fk='FK',interval_fixation='Fulcrum'))
        self.assertEqual((section.key.common.ik_fk,section.key.common.fixation),('FK','Free'))
        self.assertEqual((section.interval.common.ik_fk,section.interval.common.fixation),('IK','Fulcrum'))
