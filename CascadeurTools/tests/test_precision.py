"""Regression checks for typed controller state and character pose verification."""
import copy
import math
import unittest
from unittest.mock import Mock, patch

from CascadeurTools import AutoPosing as ap, Controller, Pose, Skeleton, _core


class PrecisionTests(unittest.TestCase):
    def test_switch_idempotence(self):
        with patch.object(ap,'state',return_value={'enabled':True}),patch.object(ap,'toggle') as toggle:
            self.assertTrue(ap.set_enabled(True)['enabled'])
            toggle.assert_not_called()
            with self.assertRaises(_core.CapabilityError):
                ap.set_enabled(False)
            toggle.assert_called_once()

    def test_prevalidate_all_switches(self):
        with patch.object(ap,'toggle') as toggle:
            with self.assertRaises(ValueError):
                ap.configure(enabled=True,fingers=1)
            toggle.assert_not_called()

    def test_locks_boolean_contract(self):
        with patch.object(ap,'_locks') as edit:
            for value in (1,None,'true',[]):
                with self.assertRaises(ValueError):
                    ap.set_locked('hand',value)
                with self.assertRaises(ValueError):
                    ap.set_locked('hand',True,insert_keys=value)
            edit.assert_not_called()

    def test_axes(self):
        self.assertEqual(Controller._flags(True),[True]*3)
        self.assertEqual(Controller._flags((True,False,True)),[True,False,True])
        for val in (None,1,0,'xyz',[True],[True,True,1]):
            with self.assertRaises(ValueError):
                Controller._flags(val)

    def test_partial_point(self):
        ds = Mock()
        ds.data_viewer.return_value.get_animation_size.return_value=2
        ds.model_viewer.return_value.get_object_name.return_value='hand'
        def data(ds,obj,bh,prop):
            if prop=='global_position':
                return 'position'
            raise Pose._Unbound(prop)
        with patch.object(_core,'domain_scene',return_value=ds),patch.object(Skeleton,'resolve',return_value='id'), \
                patch.object(Skeleton,'resolve_many',return_value=['id']),patch.object(Pose,'_data_id',side_effect=data), \
                patch.object(Pose,'_read_value',return_value=[1,2,3]):
            row=Pose.capture(['id'],frame=0)['transforms'][0]
            self.assertEqual(row['space'],'global')
            self.assertEqual(row['position'],[1,2,3])
            self.assertNotIn('rotation',row)
            self.assertNotIn('scale',row)
            with self.assertRaises(Pose._Unbound):
                Pose.get_transform('id',0,'local')

    def snapshot(self):
        return dict(format='CascadeurTools.Character',version=1,rig='body',frame=2,
            objects={'hand':dict(type='Box',name='Hand',values=dict(global_position=[1,2,3],
                local_rotation=[1,0,0,0]))})

    def test_quaternion_sign_and_error(self):
        a,b=self.snapshot(),self.snapshot()
        b['objects']['hand']['values']['local_rotation']=[-1,0,0,0]
        self.assertTrue(Pose._compare(a,b,.01)['matched'])
        b['objects']['hand']['values']['local_rotation']=[0,1,0,0]
        r=Pose._compare(a,b,.01)
        self.assertFalse(r['matched'])
        self.assertEqual(r['maximum']['local_rotation'],180)

    def test_wrong_rig_or_missing_channel(self):
        a=self.snapshot()
        for key,value in [('rig','other'),('objects',{}),('version',3)]:
            with self.assertRaises(ValueError):
                Pose._compare(dict(a,**{key:value}),a,.01)
        b=copy.deepcopy(a)
        del b['objects']['hand']['values']['global_position']
        with self.assertRaises(ValueError):
            Pose._compare(b,a,.01)

    def test_invalid_components(self):
        for v in ([1,math.nan,2],[True,1,1],[0,1],[0,1,math.inf]):
            with self.assertRaises(ValueError):
                Pose._components('global_position',v)
        with self.assertRaises(ValueError):
            Pose._components('local_rotation',[0,0,0,0])

    def test_gaps_or_locked_layers_prevent_mutation(self):
        ds=Mock()
        ds.data_viewer.return_value.get_animation_size.return_value=4
        layer=ds.layers_viewer.return_value.layer.return_value
        with patch.object(_core,'domain_scene',return_value=ds),patch.object(_core,'edit') as edit, \
                patch.object(Pose,'compare_character',return_value={}), \
                patch.object(Pose,'_character',return_value=('body',{'hand':{}})):
            for locked,insert in [(False,False),(True,True)]:
                layer.is_locked=locked
                layer.is_key.return_value=False
                with self.assertRaises(ValueError):
                    Pose.restore_character(self.snapshot(),2,insert)
            edit.assert_not_called()
