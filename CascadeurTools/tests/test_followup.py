"""Offline regression tests for the second pass on unresolved menu actions."""
from unittest import TestCase
from unittest.mock import MagicMock, patch

from CascadeurTools import API, Actions as A, Animation, AutoPhysics, Menu, Skeleton, _core


INACTIVE='Timeline.Set cycle inactive frames'
FIX='BallisticTrajectoryTool.Set fixation frame for free rotation'


class GuardTests(TestCase):
    def test_quarantine_before_selection(self):
        with patch.object(Animation,'_tracks') as tracks,patch.object(_core,'app') as app:
            self.assertEqual(Menu.routes(INACTIVE)['items'][0]['blocked'],'unsafe_host')
            with self.assertRaises(_core.CapabilityError):
                Menu.perform(INACTIVE,first=1,last=9,layer_ids=['A'],confirm=True)
            with self.assertRaises(_core.CapabilityError):
                API.action(INACTIVE)
            tracks.assert_not_called()
            app.assert_not_called()

    def test_native_api_protection(self):
        with patch.object(_core,'app') as app:
            manager=app().get_action_manager()
            for key in (INACTIVE,'Scripts.IK.Add Relaxation To Selected',
                        'Scripts.Rig additional.Correct Auto Rig Pro proto rig'):
                with self.assertRaises(_core.CapabilityError):
                    API.invoke('actions','call_action',[key])
                with self.assertRaises(_core.CapabilityError):
                    API.pipeline([dict(target='app',call='get_action_manager',emit=False,**{'as':'am'}),
                                  dict(target='am',call='call_action',args=[{'$item':[[key],0]}])])
            manager.call_action.assert_not_called()
            manager.call_action.return_value=None
            API.invoke('actions','call_action',['View.Silhouette mode'])
            manager.call_action.assert_called_once_with('View.Silhouette mode')

    def test_native_preflight(self):
        with patch.object(_core,'app') as app:
            for call,args in [('call_action',[INACTIVE]),('get_cycles_in_frames',[2,10])]:
                with self.assertRaises(_core.CapabilityError):
                    API.pipeline([dict(target='app',call='get_action_manager'),
                                  dict(target='actions',call=call,args=args)])
            app.assert_not_called()

    def test_stretch_preflight(self):
        with patch.object(Animation,'_tracks',return_value=['A']), \
                patch.object(Animation,'cycles',return_value={'A':True}),patch.object(A.Timeline,'set_frame') as frame:
            with self.assertRaises(_core.CapabilityError):
                A.timeline_tool('stretch',['A'],2,4)
            with self.assertRaises(ValueError):
                A.timeline_tool('stretch',['A'],2,2)
            frame.assert_not_called()

    def test_cycle_zone_read(self):
        with self.assertRaises(ValueError):
            Animation.cycle_zones(1,7,None)
        with patch.object(Animation,'_tracks',return_value=['A']),patch.object(_core,'domain_scene'), \
                patch.object(_core,'csc') as csc:
            viewer=csc().layers.CyclesViewer.return_value
            viewer.is_pos_in_active_cycle_zone.side_effect=lambda f: 3<=f<6
            viewer.is_pos_in_inactive_cycle_zone.side_effect=lambda f: f in (2,6)
            self.assertEqual(Animation.cycle_zones(1,6,['A']),{'A':dict(active=[3,4,5],inactive=[2,6])})
            viewer.get_cycles_in_frames.assert_not_called()

    def test_grid_unreliable(self):
        with patch.object(A._host,'_component',return_value=False),patch.object(_core,'action') as action:
            self.assertEqual(A.grid(),dict(value=None,indicator=False,verified=False))
            for value in (False,True,1):
                with self.assertRaises(_core.CapabilityError):
                    A.grid(value)
            action.assert_not_called()

    def test_grid_axis(self):
        camera=MagicMock(position=[1,1,1],target=[0,0,0])
        camera.type.name='ISOMETRIC'
        with patch.object(A._host,'_component'),patch.object(A,'_ready'), \
                patch.object(A.Scene,'_viewport') as view,patch.object(_core,'action',return_value={}) as action:
            view().domain_viewport().camera_struct.return_value=camera
            with self.assertRaises(ValueError):
                A.grid('toggle')
            camera.position=[0,0,10]
            self.assertFalse(A.grid('toggle')['verified'])
            action.assert_called_once_with('View.Isometric Grid')

    def test_ballistic_solver_explicit(self):
        with patch.object(AutoPhysics,'free_rotation',return_value={'fixation':4}) as solve, \
                patch.object(_core,'action',return_value={'status':'dispatched'}) as send:
            for args in (dict(fixation=2),dict(solver='unknown'),dict(solver='point_masses',first=1,last=9),
                         dict(solver='point_masses',first=1,last=9,fixation=4,insert_keys=1)):
                with self.assertRaises(ValueError):
                    Menu.perform(FIX,**args)
            self.assertFalse(Menu.perform(FIX,first=1,last=9,fixation=4,solver='point_masses')['native_menu'])
            solve.assert_called_once_with(1,9,4,None,False)
            send.assert_not_called()
            self.assertFalse(Menu.perform(FIX)['fixation_verified'])
            send.assert_called_once_with(FIX)

    def test_live_link_notice_is_not_a_connection(self):
        with patch.object(A,'_dialog',return_value={'status':'dispatched'}), \
                patch.object(A._host,'dialog',return_value=None):
            result=A.service('live_link',confirm=True)
            self.assertTrue(result['activation_only'])
            self.assertFalse(result['connection_verified'])


class DataTests(TestCase):
    def test_frame_owner_is_chain_target(self):
        viewer=MagicMock()
        frame=viewer.get_behaviour_by_name.return_value
        frame.is_null.return_value=False
        refs=[MagicMock() for _ in range(3)]
        for ref in refs:
            ref.is_null.return_value=False
        viewer.get_behaviour_reference.side_effect=refs*2
        viewer.get_behaviour_name.return_value='RelaxationPoint'
        viewer.get_behaviour_owner.side_effect=['main','direction','additional','main','main','additional']
        self.assertEqual(A._box_points(viewer,'f','TriangleRelaxationFrame'),['main','direction','additional'])
        viewer.get_behaviour_by_name.assert_called_once_with('f','TriangleRelaxationFrame')
        with self.assertRaises(ValueError):
            A._box_points(viewer,'f','TriangleRelaxationFrame')

    def test_graph_position_channels(self):
        for suffix in ('Position','global_position'):
            rows=[(axis+' '+suffix,n) for n,axis in enumerate('XYZ')]
            self.assertEqual(A._position_channels(rows[::-1],[0,1,2]),[r[0] for r in rows])

    def test_ambiguous_position_channels(self):
        rows=[(a+' Position',n) for n,a in enumerate('XYZ')]
        for bad in (rows[:2],rows+[rows[0]],rows+[(a+' global_position',n) for n,a in enumerate('XYZ')],
                    rows[:2]+[('Z Position',float('nan'))],rows[:2]+[('Z Position',True)],
                    rows[:2]+[('Z Position',3)]):
            with self.assertRaises(_core.CapabilityError):
                A._position_channels(bad,[0,1,2])

    def test_wrong_graph_object(self):
        with patch.object(A._host,'_eval',return_value='["different",[]]'), \
                patch.object(A.Pose,'get_transform',return_value={'name':'point','position':[1,2,3]}):
            with self.assertRaises(_core.CapabilityError):
                A._position_graph('point',8)

    def test_bone_format(self):
        row=dict(joint='head',index=0,imported=True,exported=False)
        self.assertEqual(Skeleton._bone_rows([row]),{'head':dict(index=0,imported=True,exported=False)})
        for rows in (None,[],[{}],[dict(row,extra=True)],[dict(row,joint=' ')],[row,dict(row,index=3)],
                     [row,dict(row,joint='other')],[dict(row,imported=1)],[dict(row,exported=None)],
                     [dict(row,index=-1)],[dict(row,index=2**31)],[dict(row,index=True)]):
            with self.assertRaises(ValueError):
                Skeleton._bone_rows(rows)


    def test_path_and_consent(self):
        with patch.object(A,'_ready') as ready,patch.object(A,'_menu') as menu:
            for key,kwargs in [('View.Bind texture',dict(path='t.png')),
                               ('View.Bind texture',dict(path='t.png',reference='A',confirm=1)),
                               ('File.Import.Bones id...',dict(path='bones.json',confirm=1)),
                               ('File.Import.Bones id...',dict(path='native.bin',confirm=True))]:
                with self.assertRaises(ValueError):
                    Menu.perform(key,**dict({'confirm':True},**kwargs))
            ready.assert_not_called()
            menu.assert_not_called()

    def test_mesh_flag_and_missing_container(self):
        with patch.object(A,'_ready'),patch.object(A,'_selection',return_value=['mesh']), \
                patch.object(A,'image_binding',return_value={'paths':[],'container':None}), \
                patch.object(A.Pose,'write_data') as write,patch.object(A,'_select') as select:
            for value in (1,True):
                with self.assertRaises(ValueError):
                    Menu.perform('Visible.Textures',reference='mesh',value=value)
            with self.assertRaises(ValueError):
                Menu.perform('View.Unbind texture',references=['mesh'],confirm=True)
            write.assert_not_called()
            select.assert_not_called()
