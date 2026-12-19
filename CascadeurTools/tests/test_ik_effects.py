"""Safety boundaries for native IK."""
from unittest import TestCase
from unittest.mock import Mock, patch

from CascadeurTools import Actions as A, API, Animation, _core


class Safety(TestCase):
    def test_conflicting_frame_across_owners_and_in_batch(self):
        viewer=Mock()
        viewer.get_behaviours.return_value=['triangle']
        links=[Mock() for _ in range(3)]
        for link in links:
            link.is_null.return_value=False
        viewer.get_behaviour_reference.side_effect=links
        viewer.get_behaviour_owner.side_effect=['a','b','c']
        with patch.object(A,'_box_points',return_value=['b','c','a']):
            with self.assertRaisesRegex(ValueError,'already define'):
                A._ik_unique_frames(viewer,['other'])
            viewer.get_behaviours.return_value=[]
            with self.assertRaisesRegex(ValueError,'already define'):
                A._ik_unique_frames(viewer,['one','two'])
            A._ik_unique_frames(viewer,['one'])

    def test_invalid_ref_rejected_before_owner_lookup(self):
        viewer=Mock()
        viewer.get_behaviours.return_value=['broken']
        viewer.get_behaviour_reference.return_value.is_null.return_value=True
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            A._ik_unique_frames(viewer,[])
        viewer.get_behaviour_owner.assert_not_called()

    def test_guards_before_dispatch_and_selection(self):
        with patch.object(A,'ik_settings',return_value={'ExperimentalIkSolve':True}), \
                patch.object(A,'_ready'),patch.object(Animation,'_tracks'), \
                patch.object(A.Timeline,'set_frame') as move,patch.object(_core,'app') as app:
            for k in ('Timeline.Iterative process','Timeline.Interval iterative process',
                      'TweenMachine.Attract to average position.Current frame','Scripts.IK.Add Chain'):
                with self.assertRaises(_core.CapabilityError):
                    _core.action(k)
            with self.assertRaises(_core.CapabilityError):
                A.timeline_tool('solve_frame',['track'],10,10)
            move.assert_not_called()
            app.assert_not_called()

    def test_attractor_guard_covers_native_calls(self):
        target=Mock()
        with patch.object(A,'ik_settings',return_value={'ExperimentalIkSolve':True}):
            with self.assertRaises(_core.CapabilityError):
                API._public_get(target,'attract')(1)
            with self.assertRaises(_core.CapabilityError):
                API.pipeline([dict(target='csc.tools.attractor',call='attract')],edit=True)
        target.attract.assert_not_called()
        with patch.object(A,'ik_settings',return_value={'ExperimentalIkSolve':False}):
            API._public_get(target,'attract')(1)
        target.attract.assert_called_once_with(1)

    def test_preference_scope_restores_partial_change(self):
        orig=dict.fromkeys(A._IK_SWITCHES,False)
        active=orig.copy()
        def change(values):
            active.update(values)
            if values['ExperimentalIkSolve']:
                raise RuntimeError('partial')
        with patch.object(A,'ik_settings',side_effect=active.copy),patch.object(A,'_ik_switches',side_effect=change), \
                patch.object(_core,'domain_scene'),patch.object(A,'_ik_unique_frames'):
            with self.assertRaisesRegex(RuntimeError,'partial'):
                with A._ik_scope(dict(orig,ExperimentalIkSolve=True)):
                    self.fail()
        self.assertEqual(active,orig)
        with self.assertRaises(ValueError):
            A._ik_switches(dict(orig,ExperimentalIkSolve=1))
