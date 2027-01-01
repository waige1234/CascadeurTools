"""Offline safety checks for the native and Qt animation adapters."""
import json
import unittest
from unittest.mock import patch
from CascadeurTools import Animation as a, _core
from CascadeurTools.tests.test_animation import FakeHost


class AnimationControls(unittest.TestCase):
    def test_reopened_rig_expands_root_before_nested_track(self):
        from unittest.mock import Mock,call
        from CascadeurTools import _host
        ds,model = Mock(),Mock()
        lv = ds.layers_viewer.return_value
        lv.root_id.return_value = 'root'
        lv.folders_map.return_value = {'root':None,'arm':None}
        lv.folder.return_value.header.parent = 'root'
        model.property.return_value = True
        closed = dict(root=(0,False))
        shown = dict(root=(0,True),arm=(2,False))
        expanded = dict(shown,arm=(2,True))
        with patch.object(_core,'domain_scene',return_value=ds), \
                patch.object(_host,'_eval',return_value=model), \
                patch.object(a.Timeline,'_tree_rows',side_effect=[closed,shown,shown,expanded]):
            self.assertEqual(a.Timeline.expand_folder('arm')['changed'],['root','arm'])
        self.assertEqual(model.expand.call_args_list,[call(0),call(2)])
        model.hideExpanded.assert_called_once()

    def test_tween_validation(self):
        for mode,factor in [('bad',1),('next',True),('next',float('nan')),('next',0),('next',1.01)]:
            with self.assertRaises(ValueError):
                a.apply_tween(mode,factor)
        with self.assertRaises(ValueError):
            a.apply_tween(settings={'invalid':1})

    def test_tween_does_not_accept_truthy_strings(self):
        with self.assertRaises(ValueError):
            a.apply_tween(hard='no')

    def test_no_dispatch_if_locked(self):
        host = FakeHost()
        host.layer.is_locked = True
        with host.patched(), self.assertRaisesRegex(ValueError,'locked'):
            a.cycle(1,3)

    def test_shift_collision(self):
        with FakeHost().patched(), self.assertRaisesRegex(ValueError,'overwrite'):
            a.move_frames(1,2,'right')

    def test_remove_collision(self):
        with FakeHost().patched(), self.assertRaisesRegex(ValueError,'unkeyed'):
            a.remove_frame_after(1)

    def test_resize_key_density(self):
        with FakeHost().patched(), self.assertRaisesRegex(ValueError,'too many keys'):
            a.resize_interval(1,3,2)

    def test_cycle_guards(self):
        with FakeHost().patched(), patch.object(a,'cycles',return_value={'layer':True}):
            with self.assertRaisesRegex(ValueError,'Existing'):
                a.cycle(1,3)
        with FakeHost().patched(), patch.object(a,'cycles',return_value={'layer':False}):
            self.assertFalse(a.cycle(1,3,'remove')['changed'])

    def test_cycle_dispatch_is_insufficient(self):
        with FakeHost().patched(), patch.object(a,'cycles',return_value={'layer':False}), \
                patch.object(a.Timeline,'select_exact') as exact,patch.object(a,'edit_selection'), \
                self.assertRaisesRegex(_core.CascadeurError,'readback'):
            a.cycle(1,3)
        exact.assert_called_once()

    def test_interpolation_respects_disabled_update(self):
        with FakeHost().patched(), patch.object(a,'inbetweening',return_value={'enabled':False}), \
                self.assertRaisesRegex(ValueError,'Enable'):
            a.interpolate(1,3)

    def test_foot_metrics_ignore_height_and_detect_return_trip(self):
        row = a._slip([[[1,0,0],[4,9,4],[1,-2,0]],[[0,2,1],[0,-2,1],[0,1,1]]])
        self.assertEqual((row['max_step'],row['max_path'],row['max_drift']),(5,10,5))

    def test_invalid_contact_mode(self):
        for bad in (True,-1,float('nan')):
            with self.assertRaises(ValueError):
                a.fix_foot(['foot'],0,2,tolerance=bad)

    def test_qt_row_inversion(self):
        rows = [['Base',True,1,True],['Lower',True,.75,False],['Upper',False,.5,False]]
        with patch.object(a,'additive_layers',return_value=dict(count=2,current_index=1)), \
                patch.object(a._host,'_eval',return_value=json.dumps([0,rows])):
            self.assertEqual(a._stack_row(0)[1],1)
            self.assertEqual(a._stack_row(1)[0]['layers'][1]['name'],'Upper')
            with self.assertRaisesRegex(ValueError,'enable'):
                a.merge_additive_layers()

    def test_qt_stale_stack(self):
        with patch.object(a,'additive_layers',return_value=dict(count=1,current_index=-1)), \
                patch.object(a._host,'_eval',return_value='[0,[]]'), \
                self.assertRaises(_core.CapabilityError):
            a.remove_additive_layer(0)

    def test_base_cannot_be_removed(self):
        with self.assertRaises(ValueError):
            a.remove_additive_layer(-1)

    def test_merge_report_includes_mismatch(self):
        with patch.object(a.Pose,'compare_character',return_value={'matched':False}):
            self.assertEqual(a._merge_report([{'frame':10}])['status'],'pose_mismatch')
        self.assertEqual(a._merge_report([])['status'],'structure_only')

    def test_merge_backup_failure_aborts(self):
        state = dict(count=1,current_index=-1,layers=[dict(enabled=True)],base=dict(enabled=True))
        with patch.object(a,'additive_state',return_value=state),patch.object(a,'_merge_baseline'), \
                patch('CascadeurTools.Scene.save_as',side_effect=FileExistsError), \
                patch.object(a._host,'_eval') as dispatch:
            with self.assertRaises(FileExistsError):
                a.merge_additive_layers('saved.casc')
            dispatch.assert_not_called()
