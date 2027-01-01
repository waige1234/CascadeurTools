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
    def test_repair_follows_sensitive_neighbors_but_stops_at_smooth_span(self):
        row = dict(keep=[4,6,8,11,13,16],sensitive_starts=[4,6,8,13])
        self.assertEqual(C._repair_spans({'hand':row},{5}),
                         [('hand',4,6),('hand',6,8),('hand',8,11)])
        self.assertEqual(C._repair_spans({'hand':row},{12}),[('hand',11,13)])

    def test_targeted_fk_repair_does_not_restore_the_other_hand(self):
        plans = {key:dict(space='local',keep=[1,3],remove=[2]) for key in ('left','right')}
        metric = dict(failed=1,examples=[dict(id='index',frame=2)])
        report = dict(observed=dict(joints=dict(ok=False,metrics=dict(rotation=metric))))
        members = {'left':{'index'},'right':{'thumb'}}
        targets = C._repair_targets(report,plans,members,set())
        self.assertEqual(C._repair_spans(plans,{2},targets),[('left',1,3)])
        self.assertFalse(C._repair_targets(report,plans,members,{2}))
        metric['failed'] = 5
        self.assertFalse(C._repair_targets(report,plans,members,set()))
        self.assertEqual(len(C._repair_spans(plans,{2},{})),2)

    def test_terminal_cubic_candidates_keep_neighbor_and_fixed_keys(self):
        frames = list(range(12,30))
        limits = dict(position=1,rotation=1,scalar=1,scale=1)
        branch = [('position',[[0.,0,0] for _ in frames])]
        rough = [('position',[[float(f%2)*10,0,0] for f in frames])]
        plans = {'tip':dict(keep=frames,remove=[]),'parent':dict(keep=frames,remove=[])}
        C._refine_mixed(frames,plans,list(plans),rough,{'tip':branch},{},limits,{12,19,29},True)
        self.assertFalse(plans['parent']['remove'])
        row = plans['tip']
        self.assertTrue(row['remove'])
        self.assertIn(19,row['keep'])
        self.assertTrue(all(f-1 in row['keep'] and f+1 in row['keep'] for f in row['remove']))

    def test_adaptive_bounds_and_preview_gate(self):
        with patch.object(C,'_reduce') as write:
            for value in (-1,True,1.0,5):
                with self.assertRaisesRegex(ValueError,'repair_passes'):
                    ct.Unbaking.reduce(['x'],0,8,mode='editable',bezier_fk=True,repair_passes=value)
            with self.assertRaisesRegex(ValueError,'repair_passes'):
                ct.Unbaking.reduce(['x'],0,8,mode='editable',repair_passes=1)
            write.assert_not_called()

    def test_adaptive_restores_both_sides_of_knot_and_original_sections(self):
        plans = {'a':dict(keep=[5,7,10,12],remove=[6,8,9,11],bezier_starts=[5,7,10]),
                 'b':dict(keep=[5,6,7,8,9,10,12],remove=[11])}
        info = dict(layer_plans=plans,keep=[5,7,10,12],remove=[6,8,9,11])
        keys = {'a':dict(frames=plans['a']['keep'],sections={})}
        original = {'a':dict(sections={str(f):f for f in range(5,13)})}
        spans = C._repair_spans(plans,{7})
        self.assertEqual(spans,[('a',5,7),('a',7,10)])
        C._repair_plan(info,spans,original,keys)
        self.assertEqual(keys['a']['frames'],[5,6,7,8,9,10,12])
        self.assertEqual(keys['a']['sections']['9'],9)
        self.assertEqual(info['remove'],[11])
        self.assertEqual(plans['a']['bezier_starts'],[10])
        self.assertEqual(info['bezier_sections'],1)

    def test_scalar_repair_uses_absolute_frames_and_rejects_discrete_edits(self):
        ds = MagicMock()
        ds.data_viewer.return_value.get_data_value.side_effect = [1.,2.1,3.,True]
        report = dict(ok=True)
        self.assertEqual(C._scalar_report(report,ds,{'a':[1.,2.,3.]},[8,9,10],.01),{9})
        self.assertFalse(report['ok'])
        with self.assertRaisesRegex(ValueError,'Discrete'):
            C._scalar_report(report,ds,{'a':[False]},[8],.01)

    def test_mixed_intervals_keep_existing_spans_and_exact_boundaries(self):
        frames = list(range(12,31))
        limits = dict(position=.05,rotation=.1,scalar=.001,scale=.0001)
        curves = [('position',[[f,0,0] for f in frames])]
        removed = {16,17}
        plans = {'tip':dict(keep=sorted(set(frames)-removed),remove=sorted(removed)),
                 'body':dict(keep=frames,remove=[])}
        C._refine_mixed(frames,plans,list(plans),curves,{}, {},limits,{12,21,30})
        for v in plans.values():
            self.assertTrue({12,21,30}<=set(v['keep']))
            self.assertEqual(sorted(v['keep']+v['remove']),frames)
            self.assertTrue(all(f in v['keep'] and f+2 in v['keep'] and f+1 in v['remove']
                                for f in v['bezier_starts']))
        self.assertFalse({15,18}&set(plans['tip']['remove']))
        self.assertTrue(removed<=set(plans['tip']['remove']))

    def test_cubic_test_checks_discontinuities_and_quaternion_signs(self):
        frames = list(range(10,19))
        curves = [('rotation',[quat(i%2*360) for i in frames])]
        test = C._cubic_test(frames,curves,dict(rotation=.1),{10,18})
        self.assertTrue(test(4))
        self.assertFalse(test(0))
        self.assertFalse(test(2))
        curves[0][1][4] = quat(16)
        self.assertFalse(test(4))

    def test_bezier_option_is_explicit_and_editable_only(self):
        with patch.object(C,'_reduce') as write:
            for options in [dict(bezier_fk=True),dict(mode='editable',bezier_fk=1)]:
                with self.assertRaisesRegex(ValueError,'bezier_fk'):
                    ct.Unbaking.reduce(['a'],0,20,**options)
            write.assert_not_called()

    def test_smooth_fk_keeps_boundaries_parent_frames_and_max_gap(self):
        frames = list(range(30,99))
        curves = [('position',[[i*i*.01,1,0] for i in range(len(frames))]),
                  ('rotation',[quat(i%2*360) for i in frames])]
        limits = dict(rotation=.1,position=.05)
        fixed = {30,51,98}
        plan = dict(remove=[41,42])
        self.assertFalse(C._smooth_fk(frames,curves,limits,plan,fixed,{75},1))
        added = C._smooth_fk(frames,curves,limits,plan,fixed,{75},2)
        self.assertGreater(len(added),2)
        self.assertEqual(plan['remove'],[])
        self.assertTrue(all(abs(f-k)>2 for f in added for k in fixed|{75}))
        self.assertTrue(all(b-a>=2 for a,b in zip(added,added[1:])))

    def test_cubic_does_not_replace_more_efficient_linear_keys(self):
        frames = list(range(32))
        curves = [('position',[[f,0.,0.] for f in frames])]
        plan = dict(remove=frames[1:-1])
        self.assertEqual(C._smooth_fk(frames,curves,dict(position=.05),plan,{0,31},set(),None),[])
        self.assertEqual(plan['remove'],frames[1:-1])
        # A large second difference must not pass even on a perfect quadratic.
        curves = [('position',[[f*f,0.,0.] for f in frames])]
        self.assertEqual(C._smooth_fk(frames,curves,dict(position=.05),dict(remove=[]),{0,31},set(),None),[])

    def test_bezier_plan_reports_real_intervals_and_total(self):
        frames = list(range(34))
        data = sample([.08*f*f for f in frames])
        fk = {k:dict(v) for k,v in data['tracks'].items()}
        with patch.object(ct.Sampling,'capture',return_value=dict(tracks=fk)):
            args = (frames,dict(joints=data),{'A':{'a'}},{'A':{}},
                    dict(position=.05,rotation=.1,scale=.0001,scalar=.001),{0,33},None)
            original = C._editable_plan(*args)
            alt = C._editable_plan(*args,bezier_fk=True)
            limited = C._editable_plan(*args[:-1],3,bezier_fk=True)
        self.assertEqual(original['planned_sections'],0)
        layer = alt['layer_plans']['A']
        intervals = dict(zip(layer['keep'],layer['keep'][1:]))
        cubic = [(a,intervals[a]) for a in layer['bezier_starts']]
        self.assertEqual([f for a,b in cubic for f in range(a+1,b)],layer['remove'])
        self.assertEqual(max(b-a for a,b in cubic),4)
        self.assertEqual([b-a for a,b in cubic[:2]+cubic[-2:]],[2,2,2,2])
        self.assertGreater(cubic[0][0],0)
        self.assertLess(cubic[-1][1],33)
        self.assertGreater(alt['planned_sections'],limited['planned_sections'])
        keep = limited['layer_plans']['A']['keep']
        self.assertTrue(all(b-a<=3 for a,b in zip(keep,keep[1:])))
        self.assertEqual(len(layer['remove']),alt['planned_sections'])
        self.assertFalse(set(layer['keep']) & set(layer['remove']))

    def test_wider_bezier_spans_recheck_curvature(self):
        frames = list(range(30,64))
        curves = [('position',[[.08*i*i+.03*math.cos(i*math.pi/3),0,0]
                               for i in range(len(frames))])]
        added = C._smooth_fk(frames,curves,dict(position=.05),dict(remove=[]),{30,63},set(),None)
        self.assertTrue({41,42,44,46,48,49,50}<=set(added))
        self.assertNotIn(45,added)

    def test_bezier_lead_in_keeps_linear_tail_and_fixed_frames(self):
        frames = list(range(30,64))
        curves = [('position',[[i*i/128,0,0] for i in range(len(frames))])]
        # A capped fit keeps the efficiently reduced linear tail intact.
        plan = dict(remove=list(range(48,61)))
        added = C._smooth_fk(frames,curves,dict(position=.05),plan,{30,63},set(),4)
        self.assertEqual(added,[36,38,40])
        self.assertEqual(plan['remove'],list(range(48,61)))
        # When longer spans fit, count reinstated linear keys against the gain.
        added = C._smooth_fk(frames,curves,dict(position=.05),plan,{30,63},set(),6)
        self.assertEqual(len(added)+len(plan['remove']),20)
        self.assertTrue(set(added).isdisjoint(plan['remove']))
        kept = sorted(set(frames)-set(added)-set(plan['remove']))
        self.assertEqual((kept[0],kept[-1]),(30,63))
        self.assertEqual(max(y-x for x,y in zip(kept,kept[1:])),6)
        # The nine remaining intervals in the tail already have stride two.
        # Equal net gains should leave their interpolation untouched.
        plan = dict(remove=list(range(44,61,2)))
        added = C._smooth_fk(frames,curves,dict(position=.05),plan,{30,63},set(),2)
        self.assertEqual(added,[36,38,40])
        self.assertEqual(plan['remove'],list(range(44,61,2)))
        tail = list(range(42,63))
        plan = dict(remove=tail.copy())
        added = C._smooth_fk(frames,curves,dict(position=.05),plan,{30,63},set(),None)
        self.assertEqual(added,[36,38,40])
        self.assertEqual(plan['remove'],tail)
        plan = dict(remove=[41]+tail)
        self.assertEqual(C._smooth_fk(frames,curves,dict(position=.05),plan,{30,63},set(),None),[])
        self.assertEqual(plan['remove'],[41]+tail)

    def test_bezier_gap_preserves_short_shared_ik_spans(self):
        data = dict(points=sample([0.,0.,0.,0.,0.,2.,0.,0.]))
        args = (list(range(8)),data,{'A':{'a'}},{'A':{}},
                dict(position=.8,rotation=.1,scale=.0001,scalar=.001),{0,7})
        normal = C._editable_plan(*args,None,bezier_fk=True)
        self.assertEqual(normal['keep'],[0,4,5,6,7])
        self.assertEqual(C._editable_plan(*args,4,bezier_fk=True)['keep'],normal['keep'])
        self.assertEqual(C._editable_plan(*args,2,bezier_fk=True)['keep'],[0,2,4,5,6,7])

    def test_quiet_hinges_check_only_target_range_and_all_controls(self):
        frames = [1,2,3]
        joints = sample([5,0,.002,0,5])
        points = sample([5,0,.002,0,5])
        points['tracks'] = {'pole':points['tracks']['a']}
        before = dict(points=points,joints=joints)
        layers = {'hinge':{'pole','a'}, 'other':{'base'}}
        def quiet():
            return C._quiet_hinges(frames,before,layers,{'hinge','unselected'})
        self.assertEqual(quiet(),{'hinge'})
        points['tracks']['pole']['values']['position'][2][1] = .02
        self.assertFalse(quiet())
        points['tracks']['pole']['values']['position'][2][1] = 0
        joints['tracks']['a']['values']['position'][2][0] = .1
        self.assertFalse(quiet())

    def test_quiet_hinge_alone_is_unchanged(self):
        ds = MagicMock()
        ds.layers_viewer().layer.return_value.obj_ids = ['a']
        ds.behaviour_viewer().get_behaviours.return_value = ['limb']
        ds.layers_viewer().layer_id_by_obj_id.return_value = 'arm'
        with patch.object(C,'_ready',return_value=ds),patch.object(C,'_layers',return_value=['arm']), \
                patch.object(C,'_keys'),patch.object(C,'_layers_safe',return_value=set()), \
                patch.object(C,'_scalar_keys',return_value=(set(),{})),patch.object(C,'_commit') as write, \
                patch.object(C,'_unbake_snapshot',return_value=dict(points=sample([0,.002,0]))):
            args = ['arm'],0,2,.05,.1,.0001,None
            result = C._reduce(*args,2,.001,True,'editable')
            self.assertEqual(result['status'],'unchanged')
            self.assertEqual(result['retained_layers'],['arm'])
            self.assertEqual(result['layer_plans']['arm']['keep'],[0,1,2])
            with self.assertRaisesRegex(ValueError,'max_gap'):
                C._reduce(*args,0,.001,False,'editable')
            write.assert_not_called()

    def test_editable_reconsiders_worst_sample_split(self):
        args = list(range(4,9)), [('position',[[x] for x in (0,0,0,3,3)])], {'position':1.}
        greedy = C._simplify(*args,{4,8},None)
        result = C._fit_spans(*args,{4,8},None)
        self.assertEqual(greedy['keep'],[4,6,7,8])
        self.assertEqual(result['keep'],[4,5,8])
        self.assertEqual(result['predicted']['position'],1.)
        self.assertIn(6,C._fit_spans(*args,{4,6,8},None)['keep'])
        limited = C._fit_spans(*args,{4,8},2)
        self.assertTrue(all(b-a<=2 for a,b in zip(limited['keep'],limited['keep'][1:])))

    def test_long_valid_span_survives_search_window(self):
        frames = list(range(10,80))
        curves = [('rotation',[quat(f) for f in frames])]
        result = C._fit_spans(frames,curves,{'rotation':.001},{10,79},None,lambda a,b:True)
        self.assertEqual(result['keep'],[10,79])

    def test_fk_guard_distinguishes_ancestors_from_siblings(self):
        joints = sample([0]*3,[0,.045,0])['tracks']
        joints['base']['values']['rotation'] = [quat(0),quat(.045),quat(0)]
        def accepts():
            return C._fk_guard(joints,['a','base'],[7,8,9],.1,set())(0,2)
        self.assertFalse(accepts())
        joints['a']['parent']='world'
        self.assertTrue(accepts())
        joints['a']['parent']='a'
        with self.assertRaisesRegex(ValueError,'Cyclic'):
            accepts()

    def test_fk_guard_reserves_parent_motion_at_removed_frames(self):
        joints = sample([0]*3,[0,.06,0])['tracks']
        self.assertTrue(C._fk_guard(joints,['a'],[7,8,9],.1,{1})(0,2))
        self.assertFalse(C._fk_guard(joints,['a'],[7,8,9],.1,{8})(0,2))

    def test_fk_composes_opposing_rotation_errors_and_checks_lever_arm(self):
        joints = sample([1.]*3,[0,-.08,0])['tracks']
        joints['base']['values']['rotation'][1] = [-x for x in quat(.08)]
        # Opposing local deviations cancel in the child orientation. A long
        # segment still amplifies its parent's small angular displacement.
        def fits():
            return C._fk_guard(joints,['a','base'],[5,6,7],.1,set(),.05)(0,2)
        self.assertTrue(fits())
        joints['a']['values']['position'] = [[0,100,0]]*3
        self.assertFalse(fits())

    def test_paired_hinge_requires_complete_spans_and_respects_frame_offset(self):
        frames = list(range(20,29))
        body = dict(keep=[20,21,22,24,25,26,27,28],remove=[23])
        tip = dict(keep=[20,22,24,28],remove=[21,23,25,26,27])
        # A localized error in 24..28 must preserve that entire pole span.
        curves = [('scalar',[[v] for v in (0.,0.,0.,0.,0.,0.,.002,0.,0.)])]
        def plan():
            return C._paired_hinge_plan(frames,curves,dict(scalar=.001),4,body,tip)
        self.assertEqual(plan()['remove'],[21,23])
        tip['remove'].remove(23)
        self.assertIsNone(plan())

    def test_pole_and_hand_can_share_safe_spans_with_selected_fk_descendants(self):
        frames = [5,6,7,8,9]
        def row(parent,x,y=0):
            return dict(parent=parent,values=dict(position=[[x,y,0]]*10))
        joints = {'base':row(None,0),'bend':row('base',40,40),'tip':row('bend',80),
                  'finger':row('tip',81),'end':row('finger',82)}
        points = {'hand':row('pole',80),'pole':row(None,40,40),'control':row(None,0)}
        # Prevent synchronized deletion. No local spike should affect either
        # tip or pole, except that frame 7 is explicitly protected.
        points['control']['values']['position'] = [[i%2,0,0] for i in range(10)]
        data = dict(joints=dict(tracks=joints),points=dict(tracks=points))
        layers = dict(hinge={'bend','pole'},target={'tip','hand'},fk={'finger','end'})
        local = sample([0.]*5,[0,.06,0,0,0])['tracks']
        local['a']['parent']='tip'
        local['base']['parent']='finger'
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        def plans(retained=(),bezier=False):
            with patch.object(ct.Sampling,'capture',return_value=dict(
                    tracks={'finger':local['a'],'end':local['base']})):
                return C._editable_plan(frames,data,layers,{k:{} for k in layers},limits,
                                        {5,7,9},2,{'bend','pole'},bezier,retained)['layer_plans']
        p = plans()
        self.assertTrue(p['hinge']['paired'])
        self.assertEqual(p['hinge']['remove'],[6,8])
        self.assertEqual(p['target']['remove'],[6,8])
        self.assertEqual(p['fk']['remove'],[8])  # Parent reserves its own motion at 6.
        joints['end']['values']['position'][8] = [82.044,0,0]
        self.assertEqual(plans()['target']['remove'],[6,8])
        self.assertEqual(plans(bezier=True)['target']['remove'],[6])
        self.assertEqual(plans(bezier=True)['hinge']['remove'],[6])
        joints['end']['values']['position'][8] = [82,0,0]
        layers['fk'].remove('end')
        self.assertEqual(plans()['target']['remove'],[])
        layers['fk'].add('end')
        del layers['hinge']
        points['control']['values']['position'] = [[0,0,0]]*10
        self.assertEqual(plans()['target']['remove'],[])
        self.assertEqual(plans({'bend','pole'})['target']['remove'],[6,8])

    def test_ik_tip_rejects_bend_amplification_near_extension(self):
        def row(parent,positions):
            return dict(parent=parent,values=dict(position=positions))
        a = row('other',[[0,0,0]]*3)
        end = [[80-.01,0,0],[80.,0,0],[80-.01,0,0]]
        c = row('b',end)
        p = row('elbow',end)
        def guard(y):
            b = row('a',[[40,y,0]]*3)
            return C._hinge_guard({'c','p'},{'b','elbow'},{'a':a,'b':b,'c':c},{'p':p},
                                  [0,1,2],dict(position=.05,rotation=.1,scalar=.001))
        self.assertFalse(guard(0)(0,2))
        self.assertFalse(guard(3)(0,2))
        self.assertTrue(guard(40)(0,2))
        p['values']['position']= [[81,0,0]]*3
        self.assertIsNone(guard(40))

    def test_terminal_fit_keeps_common_intervals_and_boundaries(self):
        frames = list(range(8))
        def row(parent,xs):
            return dict(parent=parent,values=dict(position=[[x,0,0] for x in xs]))
        b = row('a',[40]*8)
        b['values']['position'] = [[40,40,0]]*8
        joints = {'a':row(None,[0]*8),'b':b,'c':row('b',[80]*8)}
        points = {'p':row('elbow',[80]*8),'elbow':row(None,[0,8,3,2,1,0,5,1])}
        data = dict(joints=dict(tracks=joints),points=dict(tracks=points))
        layers = {'main':{'a','b','elbow'},'tip':{'c','p'}}
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        args = frames,data,layers,{'main':{},'tip':{}},limits,{0,7},None,{'b','elbow'}
        plans = C._editable_plan(*args)['layer_plans']
        self.assertEqual(plans['main']['remove'],[3,4])
        self.assertEqual(plans['tip']['remove'],[1,3,4,6])
        # With a non-coincident target this branch cannot be fit on its own.
        self.assertIn('position',plans['tip']['predicted'])
        points['p'] = row('elbow',[81]*8)
        self.assertEqual(C._editable_plan(*args)['layer_plans']['tip']['remove'],[3,4])
        self.assertEqual(C._editable_plan(frames,data,{'tip':layers['tip']},{'tip':{}},limits,
                         {0,7},None,{'b','elbow'})['remove'],[])

    def test_unselected_parent_does_not_exempt_tip_from_guard(self):
        def row(parent,y,xs):
            return dict(parent=parent,values=dict(position=[[x,y,0] for x in xs]))
        b = row('a',3,[40]*3)
        end = [79.99,80,79.99]
        joints = {'a':row(None,0,[0]*3),'b':b,'c':row('b',0,end)}
        points = {'p':row('elbow',0,end),'elbow':row(None,0,[0]*3)}
        data = dict(joints=dict(tracks=joints),points=dict(tracks=points))
        limits = dict(position=.05,rotation=.1,scale=.0001,scalar=.001)
        out = C._editable_plan([0,1,2],data,{'tip':{'c','p'}},{'tip':{}},limits,{0,2},None,{'b','elbow'})
        self.assertEqual(out['remove'],[])

    def test_mixed_layer_static_props_only(self):
        ds=MagicMock()
        mv = ds.model_viewer()
        types = {'extra':'Locator','prop':'Transform','a':'Joint','base':'Joint','other':'Locator'}
        mv.get_objects.return_value = list(types)
        mv.get_object_type_name.side_effect = types.__getitem__
        ds.layers_viewer().layer().obj_ids = ['a','base','extra','prop']
        with patch.object(C,'_snapshot',side_effect=lambda ds:dict(joints=sample([0,1,2]))), \
                patch.object(ct.Sampling,'capture',return_value=sample([0]*3)) as capture:
            self.assertIn('props',C._unbake_snapshot(ds,['active']))
            self.assertEqual(capture.call_args.args[0],['extra','prop'])
            capture.return_value=sample([0,.001,0])
            with self.assertRaisesRegex(ValueError,'stationary Locator/Transform'):
                C._unbake_snapshot(ds,['active'])
            self.assertNotIn('props',C._unbake_snapshot(ds))

    def test_mixed_layer_props_have_zero_error_budget(self):
        src = dict(joints=sample([1,2,3]),props=sample([0]*3))
        with patch.object(C,'_keys',return_value={}),patch.object(C._core,'domain_scene'), \
                patch.object(C,'_unbake_snapshot',return_value=dict(joints=src['joints'])), \
                patch.object(ct.Sampling,'resample',return_value=sample([0,.00001,0])):
            r = C._verify(src,{},dict(position=.05),0,2,[],dict(position=.001))
            self.assertFalse(r['ok'])
            self.assertFalse(r['observed']['props']['ok'])

    def test_standalone_props_do_not_qualify_as_character_layers(self):
        ds=MagicMock()
        ds.layers_viewer().layer().obj_ids = ['prop']
        before = dict(joints=sample([0]*3),props=dict(tracks={'prop':{}}))
        with patch.object(C,'_ready',return_value=ds),patch.object(C,'_layers',return_value=['alone']), \
                patch.object(C,'_keys'),patch.object(C,'_layers_safe',return_value=set()), \
                patch.object(C,'_scalar_keys',return_value=(set(),{})), \
                patch.object(C,'_unbake_snapshot',return_value=before),patch.object(C,'_commit') as edit:
            with self.assertRaisesRegex(ValueError,'sampled joints or points'):
                C._reduce(['alone'],0,2,.05,.1,.0001,None,None,.001,True,'editable')
            edit.assert_not_called()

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
