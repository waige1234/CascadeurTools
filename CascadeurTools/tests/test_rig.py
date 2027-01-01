"""Offline contract tests: bad requests must fail before any scene mutation."""
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
import numpy as np
from CascadeurTools import Pose, Skeleton, Rigging, Controller, AutoPosing


class BindPoseTests(unittest.TestCase):
    def test_paired_reach_prioritizes_larger_outward_shift_only(self):
        def limb(frame,shift):
            return (None,None,frame,None,None,(None,shift,None))
        left = [limb(1,.001),limb(2,-.001),limb(3,.002),limb(5,.001)]
        right = [limb(1,.002),limb(2,.002),limb(3,.001),limb(6,.003)]
        pairs = left+right
        result = Rigging._order_reach(pairs)
        self.assertEqual(result,[right[0],*left[1:],left[0],*right[1:]])
        self.assertEqual(pairs,left+right)

    def test_collapsed_elbow_recovers_excess_span_only_on_rigid_clips(self):
        normal = np.array([[0.,0.,0.],[25,0,0],[50,0,0]])
        source = normal.copy()
        source[1,1] = .014
        straight = normal.copy()
        straight[2,0] += .00006
        samples = [normal]*4+[straight]
        length = Rigging._rigid_length(samples)
        self.assertEqual(length,50)
        self.assertIsNone(Rigging._reach_offset(source,straight))
        axis,delta,bound = Rigging._reach_offset(source,straight,rest_length=length)
        np.testing.assert_allclose(axis,[1,0,0])
        self.assertAlmostEqual(delta,-.00006-.014**2/25,places=9)
        self.assertLess(abs(delta),bound)
        self.assertIsNone(Rigging._rigid_length(samples[:4]))
        self.assertIsNone(Rigging._rigid_length(samples+[normal*1.01]))
        for rest in (49.9995,50.1,np.nan):
            self.assertIsNone(Rigging._reach_offset(source,straight,rest_length=rest))

    def test_wrist_offset_uses_full_axis_and_recovers_elbow_height(self):
        axis = np.array([2.,1.,-2.])/3
        normal = np.array([1.,-2.,0.])/np.sqrt(5)
        origin = np.array([712.,43.,-24.])
        straight = np.array([origin,origin+29*axis,origin+54*axis])
        bent = straight.copy()
        bent[1] += .035*normal
        direction,offset,bound = Rigging._reach_offset(straight,bent)
        np.testing.assert_allclose(direction,axis)
        self.assertAlmostEqual(offset,.035**2*.5*(1/29+1/25),places=9)
        self.assertLess(offset,bound)
        self.assertAlmostEqual(Rigging._reach_offset(bent,straight)[1],-offset,places=9)

    def test_wrist_ignores_stretch_bent_misdirected_or_degenerate_arms(self):
        ref = np.array([[0.,0,0],[25,0,0],[50,0,0]])
        for height in (0,.001,1):
            arm = ref.copy()
            arm[1,1] = height
            self.assertIsNone(Rigging._reach_offset(ref,arm))
        arm = ref.copy()
        arm[1,1] = .035
        self.assertIsNone(Rigging._reach_offset(arm,ref-[0,.002,0]))
        other = arm.copy()
        other[1,1] *= -1
        self.assertIsNone(Rigging._reach_offset(arm,other))
        self.assertIsNone(Rigging._reach_offset(arm,np.zeros_like(arm)))
        self.assertIsNone(Rigging._reach_offset(ref,ref*np.nan))

    def test_small_inward_wrist_step_requires_a_rigid_length(self):
        actual = np.array([[0.,0,0],[25,.05,0],[50,0,0]])
        ref = actual.copy()
        ref[1,1] += .004
        for length in (None,49.,np.nan):
            self.assertIsNone(Rigging._reach_offset(ref,actual,rest_length=length))
        axis,shift,limit = Rigging._reach_offset(ref,actual,rest_length=50.0001)
        self.assertTrue(-limit<shift<0)
        np.testing.assert_allclose(axis,[1.,0,0])

    def test_reach_requires_unique_complete_rig_triangle(self):
        ds = Mock()
        bv = ds.behaviour_viewer.return_value
        bv.get_behaviours.return_value = [Mock(),Mock()]
        bv.get_behaviour_reference.return_value.is_null.return_value = False
        bv.get_behaviour_owner.return_value = 'hand'
        with patch('CascadeurTools.Actions._box_points',side_effect=ValueError('missing')) as resolve:
            self.assertIsNone(Rigging._tip_drivers(ds,'hand'))
            resolve.assert_not_called()
            bv.get_behaviours.return_value = [Mock()]
            self.assertIsNone(Rigging._tip_drivers(ds,'hand'))
            resolve.assert_called_once()

    def test_ancestry_stops_crossed_limbs_with_valid_names(self):
        paths = {}
        for suffix in ('_l','_r'):
            for chain in (('thigh','calf','foot'),('arm','forearm','hand')):
                a,b,c = (k+suffix for k in chain)
                paths.update({a:'base',b:a+'helper',a+'helper':a,c:b})
        slots = {k:k for k in paths}
        Rigging._check_chains(slots,paths)
        slots['calf_l'],slots['calf_r'] = 'calf_r','calf_l'
        with self.assertRaisesRegex(ValueError,'same-side'):
            Rigging._check_chains(slots,paths)
        with self.assertRaisesRegex(ValueError,'Cyclic'):
            list(Rigging._ancestors('a',dict(a='b',b='a')))

    def test_leg_offset_ignores_non_extension_and_stretch(self):
        rest = np.array([[0.,0,0],[0,-50.,0],[0,-100.,0]])
        motion = np.stack([rest,rest])
        motion[:,2,1] += .0002
        self.assertAlmostEqual(Rigging._leg_offset(rest,motion)['length_delta'],-.0002)
        self.assertIsNone(Rigging._leg_offset(rest,motion[:1]))
        motion[0,2,1] += .01
        self.assertIsNone(Rigging._leg_offset(rest,motion))
        motion[:,2,:] = [50-.0002,-50.,0]
        self.assertIsNone(Rigging._leg_offset(rest,motion))
        self.assertIsNone(Rigging._leg_offset(rest,np.stack([rest,rest])))

    def test_two_opposed_near_extension_samples_do_not_bias_bind(self):
        rest = np.array([[0.,0,0],[0.,-50,0],[0.,-100,0]])
        motion = np.stack([rest,rest])
        motion[:,2,1] += [-.0003,.0001]
        self.assertIsNone(Rigging._leg_offset(rest,motion))
        motion[:,2,1] = [-100.0002,-100.0003]
        plan = Rigging._leg_offset(rest,motion)
        self.assertEqual(plan['samples'],2)
        self.assertAlmostEqual(plan['length_delta'],.00025)

    def test_long_extension_respects_smallest_non_worsening_interval(self):
        rest = np.array([[0.,0,0],[0.,-50,0],[0.,-100,0]])
        motion = np.stack([rest]*16)
        for sign in (-1,1):
            errors = np.linspace(.000035,.00027,16)*sign
            motion[:,2,1] = -100-errors
            plan = Rigging._leg_offset(rest,motion)
            self.assertEqual(plan['samples'],16)
            self.assertAlmostEqual(plan['length_delta'],sign*.00007,places=10)
            self.assertTrue(np.all(abs(errors-plan['length_delta'])<=abs(errors)+1e-12))

    def test_only_the_reference_foot_subtree_moves(self):
        parents,ref,tracks = {},{},{}
        for suffix in ('_l','_r'):
            parent = 'root'
            for j,name in enumerate(('thigh','calf','foot','toe')):
                key = name+suffix
                parents[key],parent = parent,key
                m = ref[key] = np.eye(4)
                m[1,3] = -50.*j
                p = m[:3,3].copy()
                if suffix=='_r' and name=='foot':
                    p[1] += .0002
                tracks[key] = dict(values=dict(position=[p,p]))
        result = Rigging._calibrate_legs(ref,{k:k for k in ref},parents,tracks)
        self.assertEqual(list(result),['calf_r'])
        self.assertEqual(result['calf_r']['moved'],2)
        self.assertAlmostEqual(ref['toe_r'][1,3],-149.9998)
        self.assertEqual(ref['calf_r'][1,3],-50.)
        self.assertEqual(ref['foot_l'][1,3],-100.)
        self.assertEqual(tracks['toe_r']['values']['position'][0][1],-150.)

    def test_reference_not_first_frame(self):
        positions = {}
        for side,x in (('l',1.),('r',-1.)):
            for part,y,z in [('thigh',2,0),('calf',1,1),('foot',0,0),
                             ('arm',4,0),('forearm',3,-1),('hand',2,0)]:
                positions[part+'_'+side] = np.array([x,y,z])
        self.assertTrue(all(h['safe'] for h in Rigging._hinges(positions).values()))
        positions['calf_l'][2] = -1
        positions['calf_r'][2] = -.1
        report = Rigging._hinges(positions)
        self.assertFalse(report['calf_l']['safe'])
        self.assertTrue(report['calf_r']['safe'])
        positions['foot_l'] = positions['thigh_l']
        with self.assertRaisesRegex(ValueError,'Degenerate'):
            Rigging._hinges(positions)

    def test_inverse_binds_must_be_rigid(self):
        m = np.eye(4)
        m[:3,3] = [4,5,6]
        np.testing.assert_allclose(Rigging._bind_matrices([m])[0][:3,3],[-4,-5,-6])
        for value in (0,-1,2,float('nan')):
            m[0,0] = value
            with self.assertRaises(ValueError):
                Rigging._bind_matrices([m])
        for values in ([],[np.eye(3)]):
            with self.assertRaises(ValueError):
                Rigging._bind_matrices(values)

    def test_twist_slots_use_unique_parent_paths(self):
        rows = [{'Joint name':'hand','Joint path':[prefix]} for prefix in ['L','R']]
        objects = [dict(id=i,name=n,parent=p,behaviours=['Joint'])
                   for i,n,p in [('1','R',None),('2','L',None),('3','hand','1'),('4','hand','2')]]
        self.assertEqual(Rigging._resolve_rows(rows,None,objects)[1],['4','3'])
        objects[0]['parent'] = '3'
        with self.assertRaisesRegex(ValueError,'Cyclic'):
            Rigging._resolve_rows(rows,None,objects)

    def test_incompatible_solver_rejected_before_prop_separation(self):
        ds = Mock()
        with patch('CascadeurTools._core.domain_scene',return_value=ds), \
                patch('CascadeurTools._core.csc') as csc, \
                patch('CascadeurTools.IKConstraints._busy',return_value=None), \
                patch('CascadeurTools.IKConstraints.status',return_value=dict(active=False)), \
                patch('CascadeurTools.IK._ready',side_effect=ValueError('incompatible')), \
                patch.object(Rigging,'_bind_plan') as plan:
            csc.return_value.additive_layers.get_manager.return_value.get_stacked_layers_count.return_value = 0
            with self.assertRaisesRegex(ValueError,'incompatible'):
                Rigging._prepare_bind('{}',[],[])
            plan.assert_not_called()

    def test_knee_options_require_bind_before_host_access(self):
        self.assertEqual([Rigging._hinge_sides(k) for k in ('hinge','left','right','both')],
                         ['','l','r','lr'])
        with patch.object(Rigging,'status') as status:
            for value in ('left','right','both',True,None,'knee_l'):
                with self.assertRaises(ValueError):
                    Rigging.auto_rig(free_knees=value)
                with self.assertRaises(ValueError):
                    Rigging.auto_rig(free_elbows=value)
            status.assert_not_called()

    def test_bad_bind_fails_before_entering_rig_mode(self):
        with patch.object(Rigging,'status',return_value=dict(rig_mode=False,rigs=[],joint_count=1)), \
                patch('CascadeurTools._host.dialog',return_value=None), \
                patch.object(Rigging,'_source',return_value=('explicit','{}',[],[])), \
                patch.object(Rigging,'_prepare_bind',side_effect=ValueError('bad skin')), \
                patch.object(Rigging,'enter') as enter:
            with self.assertRaisesRegex(ValueError,'bad skin'):
                Rigging.auto_rig(use_bind_pose=True)
            with self.assertRaisesRegex(ValueError,'boolean'):
                Rigging.auto_rig(use_bind_pose=1)
            enter.assert_not_called()

    def test_reference_never_accepts_hinge_dialog(self):
        from CascadeurTools import _host
        dlg = ['Hinge calf_r might be bent backwards. This could cause autoposing issues.\nProceed?',
               ['Continue','Cancel']]
        self.assertTrue(Rigging._hinge_warning(dlg))
        with patch.object(Rigging,'status',return_value=dict(rig_mode=False,rigs=[],joint_count=1)), \
                patch.object(_host,'dialog',side_effect=[None,dlg]), patch.object(_host,'respond') as reply, \
                patch.object(Rigging,'_source',return_value=('explicit','{}',[],[])), \
                patch.object(Rigging,'_prepare_bind'), patch.object(Rigging,'_set_reference'), \
                patch.object(Rigging,'enter'), patch.object(Rigging,'create_from_template'):
            result=Rigging.auto_rig(use_bind_pose=True,allow_hinge_warnings=True)
        reply.assert_not_called()
        self.assertEqual(result['status'],'blocked')

    def test_partial_rig_job_cannot_pass_on_structure(self):
        from CascadeurTools import Jobs
        with patch.object(Jobs,'_job',None), patch.object(Jobs,'_history',{}), \
                patch.object(Jobs._core,'domain_scene'), patch.object(Jobs._host,'dialog',return_value=None), \
                patch.object(Rigging,'auto_rig',return_value=dict(status='partial',applied=True)):
            r = Jobs.start('rig',use_bind_pose=True)
            self.assertEqual(r['status'],'failed')
            self.assertEqual(Jobs.status(r['job_id']),r)
            self.assertIsNone(Jobs.active())


class PoseTests(unittest.TestCase):
    def setUp(self):
        self.ds = Mock()
        self.ds.behaviour_viewer.return_value.get_behaviours.return_value = []
        self.ds.get_current_frame.return_value = 2
        self.ds.data_viewer.return_value.get_animation_size.return_value = 10
        self.ds.data_viewer.return_value.get_data.return_value.mode = 1
        self.ds.data_viewer.return_value.get_setting.return_value.mode = 1
        self.ds.model_viewer.return_value.get_object_name.return_value = 'joint'
        self.domain = patch.object(Pose._core, 'domain_scene', return_value=self.ds)
        self.resolve = patch.object(Skeleton, 'resolve', side_effect=lambda ref, ds=None: ref)
        self.domain.start()
        self.resolve.start()
        self.native = patch.object(Pose._core, 'csc', return_value=SimpleNamespace(model=SimpleNamespace(
            DataMode=SimpleNamespace(Static=0, Animation=1), SettingMode=SimpleNamespace(Static=0, Animation=1))))
        self.native.start()
        self.addCleanup(self.native.stop)
        self.addCleanup(self.domain.stop)
        self.addCleanup(self.resolve.stop)

    def test_frame_bounds_and_bool(self):
        for frame in (-1, 10, True, 1.5):
            with self.assertRaises(ValueError):
                Pose._frame(frame, self.ds)
        self.assertEqual(2, Pose._frame(None, self.ds))

    def test_vectors_reject_invalid_values(self):
        for vec in ([1, 2], [1, 2, float('inf')], 'xyz'):
            with self.assertRaises(ValueError):
                Pose._vector(vec)

    def test_coercion_preserves_native_array_shape_dtype(self):
        result = Pose._coerce([1, 2, 3], np.zeros((3, 1), dtype=np.float32))
        self.assertEqual(result.shape, (3, 1))
        self.assertEqual(result.dtype, np.float32)
        with self.assertRaises(ValueError):
            Pose._coerce(1, False)
        with self.assertRaises(ValueError):
            Pose._coerce(True, 1)

    def test_quaternion_zero_rejected_before_host_call(self):
        with patch.object(Pose._core, 'csc') as csc:
            with self.assertRaises(ValueError):
                Pose._rotation([0, 0, 0, 0])
            csc.assert_not_called()

    def test_quaternion_normalized_wxyz(self):
        rotation = Mock()
        with patch.object(Pose._core, 'csc', return_value=SimpleNamespace(math=SimpleNamespace(Rotation=rotation))):
            Pose._rotation([2, 0, 0, 0])
        rotation.from_quaternion.assert_called_once_with(1., 0., 0., 0.)

    def test_late_invalid_pose_does_not_modify_earlier_objects(self):
        with patch.object(Pose, '_data_id', return_value='data'), patch.object(Pose._core, 'edit') as edit:
            with self.assertRaises(ValueError):
                Pose.set_transforms([{'object': 'a', 'position': [1, 2, 3]},
                                     {'object': 'b', 'position': [4, 5]}])
            edit.assert_not_called()

    def test_duplicate_channels_rejected_before_edit(self):
        with patch.object(Pose, '_data_id', return_value='data'), patch.object(Pose._core, 'edit') as edit:
            with self.assertRaises(ValueError):
                Pose.set_transforms([{'object': 'a', 'position': [1, 2, 3]},
                                     {'object': 'a', 'position': [4, 5, 6]}])
            edit.assert_not_called()

    def test_batch_one_edit_marks_actuals(self):
        model, update, su = Mock(), Mock(), Mock()
        def run(label, callback, scene):
            callback(model, update, su)
        with patch.object(Pose, '_data_id', side_effect=lambda ds, obj, b, p: obj + '/' + p), \
                patch.object(Pose._core, 'edit', side_effect=run) as edit:
            result = Pose.set_transforms([{'object': 'a', 'position': [1, 2, 3]},
                                         {'object': 'b', 'scale': [2, 2, 2]}], frame=3)
        self.assertEqual(result['channels'], 2)
        self.assertEqual(edit.call_count, 1)
        self.assertEqual(model.data_editor.return_value.set_data_value.call_count, 2)
        su.run_update.assert_called_once_with({'a/global_position', 'b/local_scale'}, 3)

    def test_global_transform_reads_explicitly_local_scale(self):
        q = SimpleNamespace(w=lambda: 1., x=lambda: 0., y=lambda: 0., z=lambda: 0.)
        dv = self.ds.data_viewer.return_value
        values = {'global_position': [7, 8, 9], 'global_rotation': q, 'local_scale': [2, 3, 4]}
        dv.get_data_value.side_effect = lambda data, frame: values[data]
        with patch.object(Pose, '_data_id', side_effect=lambda ds, obj, behaviour, prop: prop) as lookup:
            record = Pose.get_transform('a', space='global')
        self.assertEqual(record['space'], 'global')
        self.assertEqual(record['scale_space'], 'local')
        self.assertEqual(record['scale'], [2, 3, 4])
        self.assertEqual([call.args[-1] for call in lookup.call_args_list],
                         ['global_position', 'global_rotation', 'local_scale'])

    def test_global_scale_write_rejected_before_edit(self):
        with patch.object(Pose._core, 'edit') as edit:
            with self.assertRaisesRegex(ValueError, 'only local_scale'):
                Pose.set_transform('a', scale=[2, 2, 2], scale_space='global')
            edit.assert_not_called()

    def test_global_snapshot_preserves_scale_label(self):
        snapshot = {'format': 'CascadeurTools.Pose', 'version': 1, 'transforms': [
            {'id': 'old', 'name': 'Hand', 'space': 'global', 'scale_space': 'local', 'scale': [2, 3, 4]}]}
        with patch.object(Pose, 'set_transforms') as setter:
            Pose.apply(snapshot, mapping={'old': 'new'})
        spec = setter.call_args.args[0][0]
        self.assertEqual(spec['object'], 'new')
        self.assertEqual(spec['space'], 'global')
        self.assertEqual(spec['scale_space'], 'local')

    def test_snapshot_mapping_uses_destination_frame(self):
        snapshot = {'format': 'CascadeurTools.Pose', 'version': 1, 'frame': 8,
                    'transforms': [{'id': 'old', 'name': 'Hand', 'frame': 8,
                                    'space': 'local', 'position': [1, 2, 3]}]}
        with patch.object(Pose, 'set_transforms') as setter:
            Pose.apply(snapshot, frame=2, mapping={'Hand': 'new'}, match='name')
        specs, frame, scene = setter.call_args.args
        self.assertEqual(specs[0]['object'], 'new')
        self.assertNotIn('frame', specs[0])
        self.assertEqual(frame, 2)

    def test_unknown_pose_key_rejected(self):
        with patch.object(Pose._core, 'edit') as edit:
            with self.assertRaises(ValueError):
                Pose.set_transforms([{'object': 'a', 'postion': [1, 2, 3]}])
            edit.assert_not_called()

    def test_static_data_and_setting_use_no_frame_overloads(self):
        dv, editor = self.ds.data_viewer.return_value, Mock()
        dv.get_data.return_value.mode = 0
        dv.get_setting.return_value.mode = 0
        Pose._read_value(self.ds, 'data', 3)
        dv.get_data_value.assert_called_once_with('data')
        Pose._write_value(self.ds, editor, 'data', 3, 9)
        editor.set_data_value.assert_called_once_with('data', 9)
        Pose._read_value(self.ds, 'setting', 3, setting=True)
        dv.get_setting_value.assert_called_once_with('setting')
        Pose._write_value(self.ds, editor, 'setting', 3, True, setting=True)
        editor.set_setting_value.assert_called_once_with('setting', True)

    def test_animated_setting_preserves_frame_overload(self):
        editor = Mock()
        Pose._read_value(self.ds, 'setting', 3, setting=True)
        self.ds.data_viewer.return_value.get_setting_value.assert_called_once_with('setting', 3)
        Pose._write_value(self.ds, editor, 'setting', 3, True, setting=True)
        editor.set_setting_value.assert_called_once_with('setting', 3, True)

    def test_static_write_does_not_fix_animation_interpolation(self):
        dv, model, update, su = self.ds.data_viewer.return_value, Mock(), Mock(), Mock()
        dv.get_data.return_value.mode = 0
        dv.get_data_value.return_value = 2
        with patch.object(Pose, '_data_id', return_value='visibility'), \
                patch.object(Pose._core, 'edit', side_effect=lambda label, callback, scene: callback(model, update, su)):
            Pose.write_data('a', 'Basic', 'visibility', 0, frame=3)
        model.data_editor.return_value.set_data_value.assert_called_once_with('visibility', 0)
        model.set_fixed_interpolation_if_need.assert_not_called()


class RigBuildFailureTests(unittest.TestCase):
    def setUp(self):
        self.ds = Mock()
        self.wrapped = Mock()
        self.builder = Mock()
        self.builder.get_warnings_and_errors.return_value = ([], [])
        self.generate = Mock()
        modules = {
            'pycsc': SimpleNamespace(wrap=lambda ds: self.wrapped),
            'rigging.rig': SimpleNamespace(RigBuilder=SimpleNamespace(from_json_str=lambda text, scene: self.builder)),
            'rig_mode': SimpleNamespace(on=Mock(), off=Mock()),
            'rig_gen.rig_context_gen.json_reading': SimpleNamespace(convert_json_to_units=Mock()),
            'prototypes.json_actions.json_import': SimpleNamespace(generate_proto_from_context=self.generate),
        }
        self.enterContext(patch.dict('sys.modules', modules))
        self.enterContext(patch.object(Rigging._core, 'domain_scene', return_value=self.ds))
        self.enterContext(patch.object(Rigging, '_require_active'))
        self.enterContext(patch.object(Rigging, 'status', return_value={'rig_mode': False, 'rigs': [], 'joint_count': 1}))
        self.enterContext(patch.object(Rigging._core, 'edit', side_effect=lambda label, cb, ds, session: cb(Mock(), Mock(), Mock(), Mock())))

    def test_preflight_warning_blocks_generation_and_releases_session(self):
        self.builder.get_warnings_and_errors.return_value = (['joint conflict'], [])
        with self.assertRaisesRegex(ValueError, 'joint conflict'):
            Rigging.build_from_json(data={'Units': [{}]})
        self.generate.assert_not_called()
        self.wrapped.clear_modifiers.assert_called_once_with()

    def test_native_return_without_rig_is_not_success(self):
        self.ds.behaviour_viewer.return_value.get_behaviours.return_value = []
        with self.assertRaisesRegex(RuntimeError, 'did not finish'):
            Rigging.build_from_json(data={'Units': [{}]})
        self.generate.assert_called_once()
        self.wrapped.clear_modifiers.assert_called_once_with()


class ActionAndOptionsTests(unittest.TestCase):
    def test_quick_rig_rejects_full_rig_json_before_loading(self):
        with patch.object(Rigging, '_window') as window:
            with self.assertRaisesRegex(ValueError, 'Document'):
                Rigging.load_template(content={'Units': [{}]})
            window.assert_not_called()

    def test_quick_rig_duplicate_names_require_the_correct_parent(self):
        ds = Mock()
        ds.model_viewer.return_value.get_objects.return_value = range(5)
        objs = [{'id': i, 'name': name, 'parent': parent, 'behaviours': ['Joint']}
                for i, (name, parent) in enumerate([('root', None), ('L', 0), ('R', 0),
                                                  ('hand', 1), ('hand', 2)])]
        rows = [{'Bone name': 'slot', 'Joint name': 'hand', 'Joint path': p}
                for p in (['L'], [], ['R', 'L'])]
        data = {'Document': [{'Sections': [{'Names': rows}]}]}
        with patch.object(Rigging._core, 'domain_scene', return_value=ds), \
                patch.object(Skeleton, 'objects', return_value={'items': objs}), \
                patch.object(Rigging, '_window') as window:
            ds.behaviour_viewer.return_value.get_behaviours.return_value = ['AnimationInfo']
            self.assertEqual(Rigging.match_template(content=data),
                             {'total': 3, 'matched': 1, 'missing': ['R/L/hand'], 'ambiguous': ['hand']})
            with self.assertRaisesRegex(ValueError, 'path mismatch'):
                Rigging.create_from_template(content=data)
            window.assert_not_called()

    def test_quick_rig_requires_exactly_one_animation_info(self):
        data = {'Document': [{'Sections': [{'Names': [{'Bone name': 'pelvis', 'Joint name': 'Hip'}]}]}]}
        ds = Mock()
        with patch.object(Rigging._core, 'domain_scene', return_value=ds), \
                patch.object(Rigging, '_window') as window:
            for infos in ([], ['one', 'two']):
                ds.behaviour_viewer.return_value.get_behaviours.return_value = infos
                with self.assertRaisesRegex(ValueError, 'rig mode'):
                    Rigging.create_from_template(content=data)
            window.assert_not_called()

    def test_visibility_bool_maps_verified_enum_and_selectable_uses_bool_channel(self):
        with patch.object(Controller, 'set_property') as setter:
            Controller.set_visible('a', True)
            setter.assert_called_with('a', 'Basic', 'visibility', 2, None, None)
            Controller.set_visible('a', False)
            setter.assert_called_with('a', 'Basic', 'visibility', 0, None, None)
            Controller.set_selectable('a', False)
            setter.assert_called_with('a', 'Basic', 'selectable', False, None, None)

    def test_autoposing_actions_distinguish_interval_and_error_policy(self):
        with patch.object(AutoPosing._core, 'action') as action:
            AutoPosing.toggle_lock(interval=True)
            action.assert_called_with('AutoPosingTool.SwitchLockOnInterval')
            AutoPosing.auto_unlock(mute_certain_errors=True)
            action.assert_called_with('AutoPosingTool.AutoUnlock_MuteCertainErrors')

    def test_controller_mode_requires_known_name(self):
        from CascadeurTools import Scene
        with patch.object(Scene, 'set_viewport_mode') as setter, patch.object(Controller._core, 'view_scene') as view:
            with self.assertRaises(ValueError):
                Controller.set_mode('unknown')
            setter.assert_not_called()
            actual = view.return_value.active_viewport.return_value.domain_viewport.return_value
            actual.mode_visualizers.return_value.name = 'Controller'
            self.assertEqual(Controller.set_mode('box')['status'],'verified')
            setter.assert_called_once_with('Controller')
            with self.assertRaises(Controller._core.CascadeurError):
                Controller.set_mode('mesh')

    def test_rig_config_validates_every_option_before_write(self):
        with patch.object(Rigging, '_window') as window:
            with self.assertRaises(ValueError):
                Rigging.configure(mirror_plane=1, create_autoposing='yes')
            window.assert_not_called()

    def test_template_json_validated_before_dispatch(self):
        with patch.object(Rigging, '_window') as window:
            with self.assertRaises(ValueError):
                Rigging.create_from_template(content='{broken')
            window.assert_not_called()


if __name__ == '__main__':
    unittest.main()
