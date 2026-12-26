import copy
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from CascadeurTools import AdvancedRetarget as A
from CascadeurTools._ik_math import np


def clip():
    bones = {}
    tracks = {}
    for k,path,p,parent in [('pelvis',['H'],[0,2,0],None),('foot_l',['H','L'],[1,0,0],'pelvis'),
                           ('foot_r',['H','R'],[-1,0,0],'pelvis')]:
        bones[k] = dict(path=path,position=p,rotation=[1,0,0,0],parent=parent)
        tracks[k] = dict(position=[p,[p[0]+1,p[1]+3,p[2]]],rotation=[[1,0,0,0]]*2)
    profile = dict(kind='custom',feet=['foot_l','foot_r'],bones=bones)
    return dict(format=A._CLIP,first=2,last=3,profile=profile,tracks=tracks)


@unittest.skipIf(np is None,'Requires numpy')
class Advanced(unittest.TestCase):
    def test_clip(self):
        self.assertEqual(A._load(clip()),clip())
        for key,value in [('rotation',[[0,0,0,0]]*2),('position',[[0,0,math.nan]]*2),('rotation',[])]:
            c = clip()
            c['tracks']['foot_l'][key] = value
            with self.assertRaises(ValueError):
                A._load(c)

    def test_path(self):
        c = clip()
        c['profile']['bones']['foot_l']['parent'] = 'foot_r'
        with self.assertRaises(ValueError):
            A._load(c)

    def test_unique(self):
        p = clip()['profile']
        for opts in [{'foot_l':'foot_r'},{'foot_l':'foot_r','foot_r':'foot_l'},
                     {'toe':'foot_r'},{'pelvis':None},{'foot_l':'arm'}]:
            with self.assertRaises(ValueError):
                A._links(p,p,opts)

    def test_ratio(self):
        p = clip()['profile']
        target = copy.deepcopy(p)
        target['bones']['pelvis']['position'][1] = 6
        self.assertEqual(A._map(p,target,None)['scale'],3)

    def test_ancestry(self):
        p = clip()['profile']
        b = copy.deepcopy(p)
        b['bones']['foot_l']['parent'] = 'foot_r'
        with self.assertRaises(ValueError):
            A._links(p,b,None)

    def test_custom(self):
        paths = {1:['Base'],2:['Base','Tip']}
        self.assertEqual(A._roles(paths,{},'custom',dict(pelvis='Base',paw='Tip'))[1],
                         dict(pelvis=1,paw=2))
        for roles in [dict(pelvis='Tip',paw='Base'),dict(pelvis='Tip',paw='Tip')]:
            with self.assertRaises(ValueError):
                A._roles(paths,{},'custom',roles)

    def test_alias(self):
        self.assertTrue(A._matches('animal:Paw_F_L','hand_l'))
        self.assertTrue(A._matches('RightHindPaw','foot_r'))
        self.assertFalse(A._matches('LeftHindPaw','foot_r'))

    def test_extra_chain(self):
        b = {'a':dict(parent=None),'b':dict(parent='a'),'c':dict(parent='b'),'d':dict(parent='c')}
        self.assertEqual(A._bridges(b,{'a','d'}),{'b':('a','d',1/3),'c':('a','d',2/3)})
        b['e'] = dict(parent='b')
        self.assertNotIn('b',A._bridges(b,{'a','d','e'}))

    def test_air(self):
        c = clip()
        self.assertEqual(A._air(c,1,.5,1),1.5)
        c['tracks']['foot_r']['position'][1][1] = 0
        self.assertEqual(A._air(c,1,.5,1),0)

    def test_plan(self):
        c = clip()
        p = c['profile']
        with patch.object(A.R,'_rot',side_effect=lambda m:m):
            args = (None,c,p,{},A._links(p,p,None),{},None,4,2.,'in_place',[1,1,0],0,'joints',1,.5)
            poses,_,supports = A._plan(*args,5.)
            np.testing.assert_allclose(poses[1][0],[1,9,0])
            self.assertEqual(supports[1]['lift'],6)
            with self.assertRaises(ValueError):
                A._plan(*args[:-2],10,.5,1)

    def test_yaw(self):
        c = clip()
        p = c['profile']
        with patch.object(A.R,'_rot',side_effect=lambda m:m):
            rows = list(A._motion(c,p,A._links(p,p,None),1,'anchored',[0,0,0],90))
            np.testing.assert_allclose(rows[1][0]['pelvis'],[0,5,-1],atol=1e-9)

    def test_skin(self):
        v = np.array([[0,0,0,1],[1,1,0,1.]])
        def w(i,x):
            return SimpleNamespace(index=i,weight=x)
        weights = A._weights(v,[[w(0,.2),w(1,.8)],[w(0,1)]],2)
        mats = np.stack([np.eye(4),np.eye(4)])
        mats[1,1,3] = 10
        np.testing.assert_allclose(A._deform(v,weights,mats),[[0,8,0],[1,1,0]])
        for row in [[],[w(0,0)],[w(2,1)],[w(1,-1)],[w(1,math.nan)]]:
            with self.assertRaises(ValueError):
                A._weights(v,[row,[w(0,1)]],2)

    def test_bind_sum(self):
        v = np.array([[1.,2,3,1]])
        w = A._weights(v,[[SimpleNamespace(index=0,weight=.5)]],1)
        self.assertEqual(w[3],.5)

    def test_apply(self):
        with self.assertRaises(ValueError):
            A.transfer(clip(),0,apply=1)
