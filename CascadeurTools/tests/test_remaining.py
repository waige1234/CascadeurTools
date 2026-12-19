"""Host-independent guards and audit consistency checks."""
from unittest import TestCase
from unittest.mock import patch
from CascadeurTools import Actions as A, Menu, _core


class RemainingTests(TestCase):
    def test_quarantine(self):
        with patch.object(_core,'app') as app,patch.object(A,'_selection') as selection:
            for key in ('Scripts.IK.Add Relaxation To Selected',
                        'Scripts.Rig additional.Correct Auto Rig Pro proto rig'):
                self.assertEqual(Menu.routes(key)['items'][0]['blocked'],'unsafe_host')
                with self.assertRaises(_core.CapabilityError):
                    _core.action(key)
                with self.assertRaises(_core.CapabilityError):
                    Menu.perform(key,references=['test'],**({'confirm':True} if 'Auto Rig Pro' in key else {}))
            app.assert_not_called()
            selection.assert_not_called()

    def test_broken_action_ids_never_sent(self):
        with patch.object(_core,'app') as app:
            for key in ('Visible.Textures','TrajectoryTool.Reset Selected Tangents'):
                with self.assertRaises(_core.CapabilityError):
                    _core.action(key)
            app.assert_not_called()

    def test_no_implicit_curve_reset(self):
        with patch.object(A.Keyframe,'graph_tangents') as graph:
            for value in (False,1,None):
                with self.assertRaises(_core.CapabilityError):
                    A.trajectory_tangents(['A'],current_key=value)
            graph.assert_not_called()

    def test_tangent_scope(self):
        with patch.object(A,'_selection',return_value=['point']),patch.object(A,'_select'), \
                patch.object(A,'_ready'),patch.object(A.Viewport,'controls',return_value={'trajectory_edit':True}), \
                patch.object(A.Timeline,'current_frame',return_value=2), \
                patch.object(A,'_position_graph',return_value=[k+' global_position' for k in 'XYZ']), \
                patch.object(A.Keyframe,'graph_tangents',return_value={'remaining':0}) as graph:
            result=Menu.perform('TrajectoryTool.Reset Selected Tangents',references=['point'],current_key=True)
            self.assertFalse(result['native_menu'])
            graph.assert_called_once_with(2,2,True,['X global_position','Y global_position','Z global_position'])

    def test_clipboard_rectangle_required(self):
        with patch.object(A.Scene,'selection',return_value=['point']),patch.object(A,'_span',side_effect=ValueError), \
                patch.object(A,'_menu') as menu:
            with self.assertRaises(ValueError):
                A.clipboard('paste_into',confirm=True)
            menu.assert_not_called()

    def test_absent_textures(self):
        with patch.object(A.Viewport,'components',return_value={'Textures':{'visible':None}}), \
                patch.object(A.Viewport,'display') as display:
            with self.assertRaises(_core.CapabilityError):
                Menu.perform('Visible.Textures')
            display.assert_not_called()

    def test_toolbar_confirm(self):
        with patch.object(A,'_toolbar_action') as toolbar:
            for key in ('mocap','invert_hotkeys'):
                with self.assertRaises(ValueError):
                    A.application(key,confirm=1)
            toolbar.assert_not_called()

    def test_version_guard(self):
        with patch.object(A.Scene,'current',return_value={'path':''}),patch.object(A,'_menu') as menu:
            with self.assertRaises(ValueError):
                A.file_dialog('save_version',confirm=True)
            menu.assert_not_called()
