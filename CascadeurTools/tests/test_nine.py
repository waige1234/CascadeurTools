"""Guard conditions for the remaining nine IDs."""
from unittest import TestCase
from unittest.mock import MagicMock, patch

from CascadeurTools import Actions as A, Animation, Menu, _core


GEN='View.MotionGeneration_Run'
NATIVE='View.Inbetweening_RunMotionGeneration'


class MotionTests(TestCase):
    def test_exact_aliases(self):
        self.assertEqual(Menu.routes(NATIVE)['items'][0]['native_action'],NATIVE)
        with patch.object(A,'motion_tracks',side_effect=ValueError('mock rig')) as tracks:
            for key in (GEN,NATIVE):
                with self.assertRaisesRegex(ValueError,'mock rig'):
                    Menu.perform(key,first=3,last=5,layer_ids=['one'],confirm=True)
            self.assertEqual(tracks.call_count,2)
        with patch.object(_core,'app') as app:
            with self.assertRaises(_core.CapabilityError):
                _core.action(GEN)
            app.assert_not_called()

    def test_no_accidental_generation(self):
        with patch.object(A,'motion_tracks') as tracks:
            for args in (dict(confirm=1),dict(first=38),dict(layer_ids=None),dict(first=-1),dict(last=False)):
                options=dict(first=25,last=38,layer_ids=['A'],confirm=True)
                options.update(args)
                with self.assertRaises(ValueError):
                    Menu.perform(GEN,**options)
            with self.assertRaises(ValueError):
                A.application('motion_generation',confirm=True)
            tracks.assert_not_called()

    def test_partial_or_cycle_no_mutation(self):
        with patch.object(A,'motion_tracks',return_value=['a','b']),patch.object(_core,'domain_scene'), \
                patch.object(Animation,'_tracks',side_effect=[['a'],['a','b']]), \
                patch.object(Animation,'cycles',return_value={'a':True,'b':False}), \
                patch.object(A.Timeline,'select_exact') as select,patch.object(A,'_toolbar_action') as send:
            for ids in (['a'],['a','b']):
                with self.assertRaises(ValueError):
                    A.motion_generation(1,3,ids,True)
            select.assert_not_called()
            send.assert_not_called()

    def test_position_threshold(self):
        rows={'a':[(0,0,0)]*3}
        new={'a':[(.0005,0,0),(0,2,0),(0,0,3)]}
        self.assertEqual(A._generation_result(rows,new,10,12)['changed_frames'],[11,12])
        self.assertFalse(A._generation_result(rows,rows,10,12)['changed_frames'])
        with self.assertRaises(_core.CascadeurError):
            A._generation_result(rows,{},10,12)

    def test_source_check_never_connects(self):
        rows=[dict(name='root',id='one',parent=None,behaviours=['Joint'])]
        a=dict(position=[0]*3,rotation=[1,0,0,0],scale=[1]*3)
        b=dict(a,rotation=[-1,0,0,0])
        with patch.object(A,'_ready'),patch.object(_core,'domain_scene'),patch.object(A.Pose,'_frame'), \
                patch.object(A.Skeleton,'hierarchy',return_value={'objects':rows}), \
                patch.object(A.Pose,'get_transform',side_effect=[a,b]),patch.object(Menu,'_live',return_value=[]), \
                patch.object(_core,'action') as start:
            result=A.live_link_preflight(0,1)
            self.assertFalse(result['connection_verified'] or result['changed'] or result['source_enabled'])
            rows.append(dict(rows[0],id='two'))
            with self.assertRaises(ValueError):
                A.live_link_preflight(0,1)
            rows[-1]['name']='different'
            with self.assertRaises(ValueError):
                A.live_link_preflight(0,1)
            start.assert_not_called()


class IKTests(TestCase):
    def test_signed_geometry(self):
        for x in (-2,0,5):
            self.assertEqual(A._ik_geometry([(1,1,1),(1,4,1),(4,1+x,5)]),
                             dict(main_direction=3,main_additional=5,additional_offset=x))

    def test_geometry_rejected(self):
        for main,tip,extra in [([0,0,0],[0,0,0],[0,0,1]),([0,0,0],[1,0,0],[2,0,0]),
                               ([0,0,0],[1,0,0],[1,float('nan'),0])]:
            with self.assertRaises(ValueError):
                A._ik_geometry([main,tip,extra])

    def _viewer(self):
        bv=MagicMock()
        bv.get_behaviours_by_name.return_value=['child_link','parent_link']
        child,parent=MagicMock(),MagicMock()
        for ref in (child,parent):
            ref.is_null.return_value=False
        bv.get_behaviour_by_name.return_value='foot_point'
        bv.get_behaviour_reference.side_effect=lambda obj,k: ('foot_point' if k=='relaxation_point'
                else child if obj=='child_link' else parent)
        bv.get_behaviour_owner.side_effect=lambda rec:'toe' if rec is child else 'foot'
        return bv

    def test_connection_order(self):
        bv=self._viewer()
        with patch.object(A,'_box_points',side_effect=[['b','c','z'],['a','b','y']]):
            expected=dict(point_parent='parent_link',point_child='child_link')
            self.assertEqual(A._ik_connection(bv,'point',None),expected)
            self.assertEqual(A._ik_connection(bv,'point',['foot','toe']),expected)
            for bad in (['foot','bad'],['foot','foot']):
                with self.assertRaises(ValueError):
                    A._ik_connection(bv,'point',bad)

    def test_no_guessed_parent(self):
        bv=self._viewer()
        with patch.object(A,'_box_points',side_effect=[['a','b','c'],['d','e','f']]):
            with self.assertRaisesRegex(ValueError,'frame_order'):
                A._ik_connection(bv,'point',None)
        bv.get_behaviours_by_name.return_value=['single']
        with self.assertRaises(ValueError):
            A._ik_connection(bv,'point',None)

    def test_bad_chain_cannot_dispatch(self):
        with patch.object(A,'_selection',return_value=['one','two']),patch.object(_core,'domain_scene') as ds, \
                patch.object(A,'_has',return_value=True),patch.object(A.Timeline,'_layer_ids'), \
                patch.object(A,'_box_points',side_effect=[['a','b','c'],['d','e','f']]), \
                patch.object(A,'_select') as select,patch.object(A,'_menu') as send:
            ds().behaviour_viewer().get_behaviours_by_name.return_value=[]
            with self.assertRaisesRegex(ValueError,'consecutive'):
                A.ik('chain',['one','two'])
            send.assert_not_called()
            select.assert_not_called()

    def test_no_unsafe_prerequisite(self):
        with patch.object(_core,'app') as app:
            with self.assertRaises(_core.CapabilityError):
                A.ik('relaxation',['A'])
            with self.assertRaises(ValueError):
                A.ik('chain',['A','B'],frame_order=['A','B'])
            app.assert_not_called()

    def test_count_alone_not_success(self):
        scene=MagicMock()
        scene.behaviour_viewer().get_behaviour_reference.return_value='wrong'
        with self.assertRaisesRegex(_core.CascadeurError,'pole_point'):
            A._ik_verify(scene,'pole','chain',dict(pole_point='wanted'))
        scene.behaviour_viewer().get_behaviour_setting.return_value.is_null.return_value=True
        with self.assertRaisesRegex(_core.CascadeurError,'is_active'):
            A._ik_verify(scene,'jacobian','rec',{})

    def test_no_rewiring_unrelated_links(self):
        scene=MagicMock()
        scene.behaviour_viewer().get_behaviour_reference.return_value='unrelated'
        with patch.object(_core,'edit') as edit:
            with self.assertRaises(_core.CascadeurError):
                A._ik_complete(scene,'connection',['new'],[dict(point_parent='a',point_child='b')])
            edit.assert_not_called()
