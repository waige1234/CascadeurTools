import math
import unittest
from unittest.mock import patch
from CascadeurTools import Contact as C, FootIK as F, _ik_math as g
from CascadeurTools._ik_math import np


@unittest.skipIf(np is None,'Requires numpy for IK math')
class ContactTests(unittest.TestCase):
    def setUp(self):
        self.frames = list(range(7))
        self.points = {s:{k:np.zeros((7,3)) for k in C._MARKERS} for s in 'lr'}
        self.flat = dict(side='l',first=0,last=6,phase='flat')
        self.leg = dict(hip=[0,2,0],knee=[0,1,.1],ankle=[0,0,0],
                        pole=[0,1,3],target=[0,-.5,0])

    def test_plane(self):
        o,a = C._axes(C.surface([2,0,-1],[.2,1,.1],[1,0,0]))
        p = np.array([4,5,6])
        np.testing.assert_allclose(a.T@(o+a@p-o),p)
        self.assertAlmostEqual(np.linalg.det(a),1)

    def test_invalid(self):
        for n in ([0,0,1],[0,-1,0],[0,0,0],[math.nan,1,0]):
            with self.assertRaises(ValueError):
                C.surface(normal=n)
        with self.assertRaises(ValueError):
            C._axes(dict(origin=[0,0,0],axes=np.diag([1,1,-1])))
        with self.assertRaises(ValueError):
            C._planes({'0':C.surface()},self.frames,0)

    def test_platform(self):
        sample = dict(frames=[2,3],tracks={'a':dict(values=dict(position=[[0,0,0],[3,0,0]],
                       rotation=[[1,0,0,0],[0,0,1,0]]))})
        with patch.object(C.Sampling,'capture',return_value=sample):
            path=C.platform('base',2,3,offset=[1,0,0])
        self.assertEqual(path['3']['origin'],[2,0,0])
        self.assertEqual(path['2']['origin'],[1,0,0])

    def test_intervals(self):
        positions=self.points['l']
        positions['heel'][4:,1]=1.
        positions['ball'][:2,1]=1.
        positions['toe'][:2,1]=1.
        positions['ball'][5:,1]=1.
        phases=C._segment(positions,.1,2,1,1)
        self.assertEqual(phases,['heel','heel','flat','flat','ball','toe','toe'])
        self.assertEqual(len(C._detect(self.frames,self.points,.1,2,1,1)),5)

    def test_separate_ground(self):
        roles = {s:{k:s+k for k in C._MARKERS} for s in 'lr'}
        rest = {v:[0,2,0] for group in roles.values() for v in group.values()}
        model = dict(floor=0,roles=roles,rest=rest)
        tracks = {k:dict(values=dict(position=[[0,3,0]]*7)) for k in rest}
        data = dict(frames=self.frames,tracks=tracks)
        ground = {'l':C.surface([0,1,0]),'r':C.surface([0,2,0])}
        with patch.object(C,'_validate',return_value=list(rest)), patch.object(
                C.Sampling,'capture',return_value=data):
            self.assertEqual(C.detect(model,0,6,ground=ground),[self.flat])
            report=C.measure(model,0,6,[dict(self.flat,side='r')],ground=ground)
            self.assertEqual(report['max_penetration'],1)

    def test_minimum(self):
        for path in self.points['l'].values():
            path[:,1]=1.
            path[3,1]=0.
        self.assertEqual(C._segment(self.points['l'],.1,2,1,2),['air']*7)
        self.assertEqual(C._segment(self.points['l'],.1,2,1,1)[3],'flat')

    def test_hysteresis(self):
        for path in self.points['l'].values():
            path[:,1]=[.12,.02,.12,.16,.12,0,0]
        self.assertEqual(C._segment(self.points['l'],.1,1,1.5,1),
                         ['air','flat','flat','air','air','flat','flat'])

    def test_speed(self):
        for path in self.points['l'].values():
            path[:,0]=np.arange(7)
        self.assertEqual(C._segment(self.points['l'],.1,.2,1,1),['air']*7)

    def test_single(self):
        seg=dict(self.flat,last=0,anchor=[2,1])
        r=C._measure(self.frames,self.points,[seg],0)
        self.assertIsNone(r['max_drift'])
        self.assertAlmostEqual(r['max_anchor_error'],math.sqrt(5))

    def test_wrong_anchor(self):
        self.points['l']['ball'][:,0]=3
        report=C._measure(self.frames,self.points,[dict(self.flat,anchor=[0,0])],2)
        self.assertEqual(report['max_drift'],0)
        self.assertEqual(report['max_anchor_error'],3)

    def test_handoff(self):
        self.points['l']['heel'][:,0]=10
        self.points['l']['toe'][3:,0]=.5
        segs=[dict(self.flat,last=2,phase='heel'),dict(self.flat,first=3,phase='toe')]
        r=C._measure(self.frames,self.points,segs,4)
        self.assertEqual(r['max_handoff'],.5)
        self.assertEqual(r['max_drift'],0)

    def test_guard(self):
        for segs in ([{}],[self.flat,self.flat],[dict(self.flat,last=9)],[dict(self.flat,roll=[0,5])],
                     [dict(self.flat,side='x')],[dict(self.flat,phase='toe',roll=[0,95])],
                     [dict(self.flat,anchor=[False,0])]):
            with self.assertRaises(ValueError):
                C._schedule(segs,self.frames)

    def test_other_contacts(self):
        self.points['l']['ball'][3,1]=-.2
        r=C._measure(self.frames,self.points,[dict(self.flat,phase='heel')],1)
        self.assertAlmostEqual(r['max_penetration'],.2)
        self.assertEqual(r['max_height'],0)

    def test_pair(self):
        r=F.two_leg([self.leg,dict(self.leg,target=[.2,-.1,0])],reserve=.1)
        self.assertLess(r['pelvis_y'],0)
        self.assertAlmostEqual(r['legs'][0]['hip'][1],r['legs'][1]['hip'][1])
        for leg in r['legs']:
            self.assertAlmostEqual(math.dist(leg['hip'],leg['knee']),math.sqrt(1.01))
            self.assertAlmostEqual(math.dist(leg['ankle'],leg['knee']),math.sqrt(1.01))

    def test_impossible(self):
        for args in [dict(pelvis_limit=.01),dict(reserve=2)]:
            with self.assertRaises(ValueError):
                F.two_leg([self.leg],**args)
        with self.assertRaises(ValueError):
            F.two_leg([dict(self.leg,target=[3,0,0])])

    def test_extra(self):
        extra={s:{k:v.copy() for k,v in d.items()} for s,d in self.points.items()}
        self.points['r']['ball'][1,1]=-.7
        extra['r']['ball'][1,1]=-.9
        self.assertAlmostEqual(F._extra(self.points,extra),.2)

    def test_blend(self):
        model=dict(floor=0,roles=dict(l={k:k for k in F._FOOT}),
                   rest=dict(heel=[0,0,-1],ball=[0,0,0],ankle=[0,1,0],toe=[0,0,1],edge=[1,0,0]))
        world={k:np.array([v]*7,dtype=float) for k,v in model['rest'].items()}
        planes={'l':C._planes(None,self.frames,0)}
        segs=[dict(self.flat,first=2,last=4,anchor=[1,0])]
        targets,_=F._targets(model,self.frames,world,planes,segs,1)
        self.assertNotIn(('l',0),targets)
        self.assertEqual(targets['l',1]['ball'][0],.5)
        self.assertEqual(targets['l',4]['ball'][0],1)
        self.assertEqual(targets['l',5]['ball'][0],.5)
