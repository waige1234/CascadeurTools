"""Portable mapping and math regressions. No running Cascadeur required."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from CascadeurTools import Retarget as t


def clip():
    bones = {s:dict(path=[s],position=[0,i,0],rotation=[1,0,0,0]) for i,s in enumerate(t._BODY)}
    row = {s:[b['position'][:],b['rotation'][:]] for s,b in bones.items()}
    return dict(format=t._CLIP,bones=bones,frames=[row],first=1,last=1)


class RetargetTests(unittest.TestCase):
    def test_ambiguous_side(self):
        paths = {'a':['a','hand_l'],'b':['b','hand_l']}
        slots,amb,_ = t._slots(paths,{}, {})
        self.assertIn('hand_l',amb)
        slots,amb,_ = t._slots(paths,{}, {'hand_l':['a','hand_l']})
        self.assertEqual(slots,{'hand_l':'a'})
        self.assertFalse(amb)

    def test_missing_joint(self):
        with self.assertRaises(ValueError):
            t._slots({}, {}, {'head':'bad'})

    def test_unknown_slot(self):
        with self.assertRaises(ValueError):
            t._slots({'id':['custom']},{},{'had':'custom'})

    def test_crossed(self):
        _,_,bad = t._slots({'a':['hand_l'],'b':['hand_r']},{},
                          {'hand_l':'hand_r','hand_r':'hand_l'})
        self.assertEqual(bad,['hand_l','hand_r'])

    def test_invalid_parent(self):
        _,_,bad = t._slots({'a':['arm_l'],'b':['neck','forearm_l']},{},{})
        self.assertIn('forearm_l',bad)

    def test_twist_does_not_take_body_slot(self):
        def group(title,name):
            return dict(Title=title,Sections=[dict(Names=[{'Bone name':'arm_l','Joint name':name}])])
        q = dict(Document=[group('Twist bones','twist'),group('Body','upper')])
        self.assertEqual(t._slots({'x':['upper'],'y':['twist']},q,{}),({'arm_l':'x'},{},[]))

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            t._slots({'a':['hand_l']},{},{'arm_l':'hand_l'})

    def test_fingers(self):
        paths = {'a':['hand_l'],'b':['hand_l','index_01_l'],'c':['hand_l','f_big1_l']}
        slots,_,bad = t._slots(paths,{}, {})
        self.assertFalse(bad)
        self.assertEqual(slots['thumb_l_1'],'c')
        self.assertEqual(slots['index_finger_l_1'],'b')

    def test_bad_frame_count(self):
        with self.assertRaises(ValueError):
            t._validate(dict(clip(),last=3))

    def test_nan(self):
        data = clip()
        data['frames'][0]['head'][0][0] = float('nan')
        with self.assertRaises(ValueError):
            t._validate(data)

    def test_not_unit(self):
        data = clip()
        data['frames'][0]['head'][1] = [0,0,0,0]
        with self.assertRaises(ValueError):
            t._validate(data)

    def test_geometry(self):
        for b in ([0,1,0],[-1,0,0],[1,0,0]):
            m = t._swing([1,0,0],b)
            np.testing.assert_allclose(m@[1,0,0],b,atol=1e-7)
            self.assertAlmostEqual(np.linalg.det(m),1.)
        with self.assertRaises(ValueError):
            t._swing([0,0,0],[1,0,0])

    def test_straight_arm(self):
        self.assertIsNone(t._basis(np.array([1,0,0]),np.array([2,0,0])))

    def test_save_protection(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'test.json'
            t._save(clip(),path,False)
            self.assertEqual(t._validate(path),clip())
            with self.assertRaises(FileExistsError):
                t._save({},path,False)
            with self.assertRaises(ValueError):
                t._save({},Path(d)/'test.casc',True)

    def test_root_modes(self):
        data = clip()
        data['frames'][0]['pelvis'][0] = [3,5,7]
        bones = data['bones']
        with patch.object(t,'_mat',return_value=np.eye(3)),patch.object(t,'_rot',return_value=None):
            for mode,want in [('in_place',[1,10,0]),('absolute',[7,10,14]),
                              ('relative',[7,10,14]),('anchored',[1,0,0])]:
                plan,_ = t._plan(data,bones,bones,list(bones),mode,2,[1,0,0])
                np.testing.assert_allclose(plan[0][0],want)

    def test_scale(self):
        bones = clip()['bones']
        with self.assertRaises(ValueError):
            t._plan(clip(),bones,bones,[],'absolute',float('nan'),[0,0,0])

    def test_license(self):
        dialog = ['Retargeting is not available in this version',[]]
        with patch.object(t._host,'dialog',side_effect=[None,dialog]), \
                patch.object(t.Animation,'edit_selection',return_value={'status':'dispatched'}):
            self.assertEqual(t.native('copy')['status'],'license_blocked')
