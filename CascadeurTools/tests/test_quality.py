import copy
import math
import unittest
from unittest.mock import MagicMock, patch

import CascadeurTools as ct
from CascadeurTools import AnimationDiff as D, AnimationQuality as Q, CurveOptimization as C


def quat(angle):
    a = math.radians(angle)/2
    return [math.cos(a),math.sin(a),0.,0.]


def sample(xs, angles=None):
    channels = ['position','rotation','scale']
    frames = list(range(len(xs)))
    row = dict(name='arm',parent='base',static=[],bindings={c:c for c in channels},
               values=dict(position=[[x,0,0] for x in xs],
                           rotation=[quat(x) for x in (angles or [0]*len(xs))],
                           scale=[[1.,1.,1.] for _ in xs]))
    parent = copy.deepcopy(row)
    parent.update(name='root',parent='world')
    parent['values']['position'] = [[0.,0.,0.] for _ in xs]
    parent['values']['rotation'] = [quat(0) for _ in xs]
    return dict(format=ct.Sampling._FORMAT,source='source',space='local',scale_space='local',
                frame_count=len(xs),frames=frames,channels=channels,tracks=dict(a=row,base=parent))


class Quality(unittest.TestCase):
    def test_derivatives(self):
        m = Q.analyze(sample([0,1,4,10]),2)['metrics']
        self.assertEqual(m['speed']['max'],12)
        self.assertEqual(m['acceleration']['max'],12)
        self.assertEqual(m['jerk']['max'],8)

    def test_jitter(self):
        r = Q.analyze(sample([0,0,5,0,0]),24,limit=1)
        self.assertFalse(r['ok'])
        self.assertEqual(r['metrics']['jitter']['worst']['frame'],2)
        self.assertEqual(r['metrics']['jitter']['max'],5)
        self.assertEqual(len(r['examples']),1)
        self.assertLess(r['score'],100)

    def test_local_without_parent(self):
        s = sample([1,2,3])
        del s['tracks']['base']
        self.assertNotIn('length',Q.analyze(s,30)['metrics'])

    def test_world_length(self):
        s = sample([1,2,3])
        s['space']='global'
        s['tracks']['base']['values']['position']=[[x,0,0] for x in range(3)]
        self.assertEqual(Q.analyze(s,30)['metrics']['length']['max'],0)

    def test_pair(self):
        s = sample([1,1,1])
        other = copy.deepcopy(s['tracks']['a'])
        other.update(name='other')
        other['values']['position'][1][0]=2
        s['tracks']['other']=other
        m=Q.analyze(s,30,pairs=[['arm','other']])['metrics']
        self.assertEqual(m['asymmetry']['failures'],1)
        self.assertEqual(m['length']['failures'],1)

    def test_rotation(self):
        s = sample([0,0,0],[0,-30,0])
        m = Q.analyze(s,30,joints=dict(arm=dict(axis=[2,0,0],twist=25,angle=20)))['metrics']
        self.assertAlmostEqual(m['angle']['max'],30)
        self.assertAlmostEqual(m['twist']['max'],30)
        self.assertEqual(m['angular_jitter']['failures'],1)
        self.assertEqual(m['twist']['failures'],1)
        with self.assertRaises(ValueError):
            Q.analyze(s,30,joints=dict(arm=dict(axis=[0,0,0],twist=25)))
        with self.assertRaises(ValueError):
            Q._twist(quat(0),quat(180),[0,1,0])

    def test_sign(self):
        s = sample([1,1,1])
        s['tracks']['a']['values']['rotation'][1]=[-1,0,0,0]
        self.assertEqual(Q.analyze(s,30,loop=True)['score'],100)

    def test_loop(self):
        m = Q.analyze(sample([1,2,5],[0,0,30]),30,loop=True)['metrics']
        self.assertEqual(m['loop_position']['max'],4)
        self.assertAlmostEqual(m['loop_rotation']['max'],30)
        self.assertEqual(m['loop_velocity']['max'],60)

    def test_compare(self):
        a,b = sample([1,3,1]),sample([1,1,1])
        r = Q.compare(Q.analyze(a,30),Q.analyze(b,30))
        self.assertGreater(r['score_delta'],0)
        self.assertFalse(r['worse'])
        with self.assertRaises(ValueError):
            Q.compare(Q.analyze(a,24),Q.analyze(b,30))

    def test_bad_inputs(self):
        for fps in (True,0,-1,math.nan):
            with self.assertRaises(ValueError):
                Q.analyze(sample([0,0]),fps)
        for limits in ({'typo':3},{'jerk':math.inf},{'speed':-1}):
            with self.assertRaises(ValueError):
                Q.analyze(sample([0,0]),30,limits=limits)
        with self.assertRaises(ValueError):
            Q._span(0,10,5,11)
        with self.assertRaises(ValueError):
            Q.analyze(ct.Sampling.select(sample([0,0,0]),frames=[0,2]),30)

    def test_gate(self):
        r = ct.Workflow.run([dict(id='test',op='AnimationQuality.analyze',
             args=dict(sample=sample([0,9,0]),fps=30),output=dict(count=['failures'])),
             dict(id='skip',op='Scene.info')])
        self.assertEqual(r['stopped_at'],'test')
        self.assertGreater(r['results'][0]['output']['count'],0)


class Curves(unittest.TestCase):
    def test_editable_partial_target_does_not_write_other_layers(self):
        frames = list(range(12))
        source = sample([0]*12)
        points = sample([0]*12)
        points['tracks'] = {'p':points['tracks']['base']}
        # A driven control outside the selection must constrain the global fit.
        points['tracks']['driven'] = copy.deepcopy(points['tracks']['p'])
        points['tracks']['driven']['values']['position'][5] = [9,0,0]
        ids = ['fk','body']
        objects = {'body':['p'],'fk':['a'],'outside':['driven','base']}
        ds = MagicMock()
        layers = {k:MagicMock(obj_ids=v) for k,v in objects.items()}
        ds.layers_viewer().layer.side_effect = layers.__getitem__
        before = dict(points=points,joints=source)
        keys = {k:dict(frames=frames[:],sections={str(i):{} for i in frames}) for k in objects}
        original = copy.deepcopy(keys)
        model = MagicMock()
        def change(label,edit,domain,base,expected,*args,**kwargs):
            edit(model,None,None)
            self.assertEqual(expected['outside'],original['outside'])
            self.assertIs(base,before)
            return dict(layout_matched=True,applied=True)
        with patch.object(C,'_ready',return_value=ds),patch.object(C,'_layers',return_value=ids), \
                patch.object(C,'_keys',return_value=keys),patch.object(C,'_layers_safe',return_value={7}), \
                patch.object(C,'_scalar_keys',return_value=({8},{})),patch.object(C,'_unbake_snapshot',return_value=before), \
                patch.object(ct.Sampling,'capture',return_value=sample([0]*9)),patch.object(C._core,'csc'), \
                patch.object(ct.Keyframe,'_copy_section'),patch.object(ct.Keyframe,'_patch_section'), \
                patch.object(C,'_commit',side_effect=change) as commit:
            args = ids,1,9,.05,.1,.0001,[3],4,.001
            planned = C._reduce(*args,False,'editable')
            commit.assert_not_called()
            self.assertEqual(keys,original)
            self.assertEqual(planned['protected'],[1,3,7,8,9])
            self.assertIn(5,planned['layer_plans']['body']['keep'])
            self.assertIn(5,planned['layer_plans']['fk']['remove'])
            result = C._reduce(*args,True,'editable')
        self.assertEqual(planned['layer_plans'],result['layer_plans'])
        expected = {(f,k) for k,p in planned['layer_plans'].items() for f in p['remove']}
        self.assertEqual(len(expected),result['removed_sections'])
        self.assertEqual(len(expected),planned['planned_sections'])
        self.assertEqual({c.args for c in model.layers_editor().unset_section.call_args_list},expected)
        for f,k in expected:
            self.assertIn(k,ids)
            self.assertNotIn(f,[0,1,3,7,8,9,10,11])

    def test_editable_coupled_controls_share_scalar_constraints(self):
        frames = list(range(3,8))
        source = sample([9,8,7,0,0,0,0,0,6])
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        p=C._editable_plan(frames,dict(points=source),{'A':{'a'},'B':{'base'}},
                           {'A':{},'B':{'weight':[0.,0.,1.,0.,0.]}},limits,{3,7},None)
        self.assertEqual(p['remove'],[])
        self.assertEqual(p['keep'],frames)
        self.assertEqual(p['planned_sections'],0)
        self.assertEqual(p['layer_plans']['A']['remove'],[])
        self.assertEqual(p['layer_plans']['B']['remove'],[])

    def test_editable_separate_scalar_and_frame_offset(self):
        frames = list(range(3,8))
        source = sample([9,8,7,0,0,0,0,0,6])
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        with patch.object(ct.Sampling,'capture',return_value=sample([0]*5)):
            p=C._editable_plan(frames,dict(joints=source),{'A':{'a'},'B':{'base'}},
                               {'A':{},'B':{'weight':[0.,0.,1.,0.,0.]}},limits,{3,7},None)
        self.assertEqual(p['remove'],[4,5,6])
        self.assertEqual(p['keep'],[3,7])
        self.assertEqual(p['planned_sections'],3)
        self.assertEqual(p['layer_plans']['A']['remove'],[4,5,6])
        self.assertEqual(p['layer_plans']['B']['remove'],[])

    def test_editable_local_does_not_rekey_inherited_motion(self):
        frames = list(range(9))
        source = sample([0,9,0,9,0,9,0,9,0])
        local = sample([0]*9)
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        with patch.object(ct.Sampling,'capture',return_value=local) as capture:
            p=C._editable_plan(frames,dict(joints=source),{'A':{'a'}},{'A':{}},limits,{0,4,8},2)
        capture.assert_called_once_with(['a'],0,8,space='local',channels=['position','rotation','scale'])
        self.assertEqual(p['layer_plans']['A']['space'],'local')
        self.assertEqual(p['keep'],[0,2,4,6,8])
        self.assertEqual(p['planned_sections'],4)

    def test_editable_local_reserves_rotation_budget(self):
        source = sample([0,0,0],[0,.09,0])
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        with patch.object(ct.Sampling,'capture',return_value=source):
            p=C._editable_plan([0,1,2],dict(joints=source),{'A':{'a'}},{'A':{}},limits,{0,2},None)
        self.assertEqual(p['remove'],[])
        self.assertEqual(p['planned_sections'],0)

    def test_preserve_labels_and_max_gap(self):
        r = C._reduction_plan(list(range(2,14)), [], {}, {2,7,13}, 3, True)
        self.assertEqual(r['keep'], [2,5,7,10,13])
        self.assertEqual(r['remove'], [3,4,6,8,9,11,12])
        self.assertIsNone(r['predicted'])
        for gap in (False,0,1.5):
            with self.assertRaises(ValueError):
                C._reduction_plan([1,2,3],[],{}, {1,3},gap,True)

    def test_editable_uses_worst_sample(self):
        curves = [('position', [[0],[0],[2],[0],[0]])]
        r = C._reduction_plan(list(range(5)),curves,dict(position=.1),{0,4},None,False)
        self.assertIn(2, r['keep'])
        self.assertIsNotNone(r['predicted'])

    def test_unbake_requires_idle(self):
        with patch.object(ct.Jobs,'active',return_value={'job_id':'pending'}), patch.object(C,'_reduce') as edit:
            with self.assertRaises(RuntimeError):
                ct.Unbaking.reduce(['hand'],0,4)
            with self.assertRaises(ValueError):
                ct.Unbaking.reduce(['hand'],0,4,mode='full')
            edit.assert_not_called()

    def test_unbake_default_limits_and_preview(self):
        with patch.object(ct.Jobs,'active',return_value=None), patch.object(ct.Unbaking._host,'dialog',return_value=None), \
                patch.object(C,'_reduce') as reduce:
            for mode, limits in [('preserve',(.001,.001)), ('editable',(.05,.1))]:
                ct.Unbaking.reduce(['hand'],0,4,mode=mode)
                self.assertEqual(reduce.call_args.args[3:5],limits)
                self.assertEqual(reduce.call_args.args[-2:],(False,mode))

    def test_verify_rejects_changed_population(self):
        a = sample([0,1,2])
        with patch.object(C,'_keys',return_value={}),patch.object(C._core,'domain_scene'), \
                patch.object(C,'_unbake_snapshot',return_value=dict(points=a)):
            with self.assertRaisesRegex(ValueError,'population'):
                C._verify(dict(joints=a),{},dict(position=.1),0,2,[],dict(position=.001))

    def test_protected_tolerance_is_stricter(self):
        a,b = sample([0,1,2]),sample([0,1.002,2])
        with patch.object(C,'_keys',return_value={}),patch.object(C._core,'domain_scene'), \
                patch.object(C,'_unbake_snapshot',return_value=dict(joints=b)):
            result=C._verify(dict(joints=a),{},dict(position=.1),0,2,[1],dict(position=.001))
            self.assertTrue(result['observed']['joints']['ok'])
            self.assertFalse(result['ok'])

    def test_filter(self):
        a=sample([0,0,10,0,0],[0,0,90,0,0])
        base=copy.deepcopy(a)
        b=C.smooth(a,passes=8,position=.5,rotation=10,protected=[1,3])
        self.assertEqual(a,base)
        self.assertTrue(D.compare(a,b,position=.5,rotation=10)['ok'])
        self.assertEqual(b['tracks']['a']['values']['position'][1],[0,0,0])
        self.assertAlmostEqual(b['tracks']['a']['values']['position'][2][0],9.5)
        self.assertAlmostEqual(D._distance('rotation',quat(0),b['tracks']['a']['values']['rotation'][2]),80)

    def test_static_and_zero(self):
        a=sample([1,2,1])
        self.assertEqual(a,C.smooth(a,strength=0))
        self.assertEqual(a,C.smooth(a,position=0,rotation=0,scale=0))

    def test_shortest_arc(self):
        mid=C._blend('rotation',quat(170),quat(-170),.5)
        self.assertAlmostEqual(D._distance('rotation',mid,quat(180)),0)
        self.assertAlmostEqual(math.hypot(*mid),1)

    def test_reduce(self):
        r=C.simplify(sample([0,1,2,3,4],[0,20,40,60,80]))
        self.assertEqual(r['keep'],[0,4])
        self.assertEqual(r['remove'],[1,2,3])
        self.assertLess(r['predicted']['rotation'],.0001)

    def test_spike(self):
        r=C.simplify(sample([1,1,1,5,1,1,1]))
        self.assertEqual(r['keep'],[0,2,3,4,6])

    def test_protected(self):
        r=C.simplify(sample(range(20)),protected=[3,7],max_gap=5)
        self.assertTrue({0,3,7,19}<=set(r['keep']))
        self.assertTrue(all(b-a<=5 for a,b in zip(r['keep'],r['keep'][1:])))

    def test_zero_tolerance(self):
        r=C.simplify(sample([1,1.001,1]),position=0)
        self.assertEqual(r['remove'],[])

    def test_bad_options(self):
        a=sample([0,2,0])
        for kwargs in [dict(strength=2),dict(passes=False),dict(protected=[4]),dict(rotation=-1)]:
            with self.assertRaises(ValueError):
                C.smooth(a,**kwargs)
        with self.assertRaises(ValueError):
            C.simplify(a,max_gap=0)
        with self.assertRaises(ValueError):
            C.simplify(sample([1,1]))

    def test_outside(self):
        a=sample([0]*7)
        b=sample([0,0,0,0,0,.01,0])
        with patch.object(C,'_keys',return_value={}), patch.object(ct.Sampling,'resample',return_value=b):
            report=C._verify(dict(joints=a),{},dict(position=.1),1,4,[])
        self.assertTrue(report['observed']['joints']['ok'])
        self.assertEqual(report['status'],'partial')
        self.assertFalse(report['ok'])

    def test_no_auto_retry(self):
        with patch.object(C._core,'edit',side_effect=RuntimeError('check scene')) as edit:
            report=C._commit('test',None,None,{}, {},{},1,4,[])
        self.assertEqual(report['status'],'partial')
        self.assertIsNone(report['applied'])
        edit.assert_called_once()
