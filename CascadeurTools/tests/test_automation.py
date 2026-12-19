"""Regressions for ambiguous rigs, asynchronous failures and scoped UI work."""
import unittest
from unittest.mock import patch, Mock
from CascadeurTools import Jobs, Rigging, Unbaking, _mapping, _host, _core


class AutomationTests(unittest.TestCase):
    def test_alias_mapping_refuses_ambiguous_and_wrong_side_parent(self):
        objects = [dict(id=i, parent=p, name=name, behaviours=['Joint'])
                   for i,(p,name) in enumerate([(None,'Hips'),(0,'Hero:LeftArm'),
                                              (0,'Hero:RightArm'),(2,'Hero:LeftForeArm'),
                                              (0,'L_upperarm')])]
        def infer(overrides):
            slots = [{'Bone name':'arm_l','Joint path':[]},
                     {'Bone name':'forearm_l','Joint path':['arm_l']}]
            template = {'Document':[{'Sections':[{'Names':slots}]}]}
            return _mapping._infer(objects,template,overrides)
        self.assertIn('arm_l',infer({})['ambiguous'])
        self.assertIn('forearm_l',infer({'arm_l':1})['invalid'])
        self.assertIsNone(infer({'arm_l':1})['template'])

    def test_wrong_dialog_does_not_trigger_callback(self):
        with patch.object(_host,'dialog',return_value=['unknown',['Continue','Cancel']]), \
                patch.object(_host,'_component') as trigger:
            with self.assertRaises(_core.CapabilityError):
                _host.respond(['expected',['Continue','Cancel']],'Continue')
            trigger.assert_not_called()
        self.assertFalse(Rigging._hinge_warning(['unexpected\nProceed?', ['Continue','Cancel']]))

    def test_partial_preference_failure_restores_previous_fields(self):
        original = dict(interpolation_difference=5, ik_preference=.5)
        state = original.copy()
        def write(key,value):
            if key=='ik_preference' and value==.2:
                raise ValueError('setter failed')
            state[key]=value
        with patch.object(Unbaking,'settings',side_effect=state.copy), \
                patch.object(_host,'preferences_open',return_value=True), \
                patch.object(_host,'set_parameter',side_effect=write):
            with self.assertRaisesRegex(ValueError,'setter failed'):
                Unbaking.configure(interpolation_difference=2,ik_preference=.2)
            self.assertEqual(state,original)

    def test_timeout_and_scene_change_cannot_apply_or_replay(self):
        for deadline, result in [(0,'timeout'),(float('inf'),'failed')]:
            job = dict(id='x',operation='physics',scene=object(),phase='solve',deadline=deadline)
            with patch.object(Jobs,'_job',job),patch.object(_core,'domain_scene',return_value=object()), \
                    patch.object(Jobs.AutoPhysics,'apply') as snap:
                for _ in range(2):
                    self.assertEqual(Jobs.status('x')['status'],result)
                snap.assert_not_called()

    def test_no_observed_change_stays_pending(self):
        job = dict(id='x',operation='physics',scene=Mock(),phase='verify',deadline=float('inf'),
                   frames=[0,1],points={'a':[(0,0,0),(1,0,0)]},keys=[],mode='keys')
        with patch.object(Jobs,'_job',job),patch.object(_core,'domain_scene',return_value=job['scene']), \
                patch.object(_host,'dialog',return_value=None),patch.object(Jobs.Keyframe,'list_keys',return_value=[]), \
                patch.object(Jobs,'_capture',return_value=job['points']):
            self.assertEqual(Jobs.status('x')['status'],'pending')
            self.assertEqual(Jobs.cancel('x')['status'],'cancelled')
