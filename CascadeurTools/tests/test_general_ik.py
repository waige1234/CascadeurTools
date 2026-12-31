"""Deterministic geometry, public entry point, edit barriers and historical host checks."""
import math
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np
import CascadeurTools as ct
from CascadeurTools import IK, _ik_math as g


class Geometry(TestCase):
    def test_strict_vector(self):
        for v in ([True,2,3],['1',2,3],[1,2],[1,2,math.nan],[1,np.inf,3],[[1,2,3]],[0,0,1e300]):
            with self.assertRaises(ValueError):
                g.vector(v)
        for v in (False,np.bool_(True),-1,np.nan,np.inf,'1'):
            with self.assertRaises(ValueError):
                g.number(v)
        self.assertEqual(g.number(np.float32(0.5)),.5)

    def test_basis_and_quaternion(self):
        a=np.array([7.,3.,-2.])
        m=g.basis(a,a+[0,0,2],a+[2,0,-3])
        np.testing.assert_allclose(m,np.eye(3))
        np.testing.assert_allclose(g.quaternion([1,0,0,1])@np.eye(3)[0],[0,1,0],atol=1e-12)
        for call in (lambda:g.quaternion([0]*4),lambda:g.basis(a,a,a+1),
                     lambda:g.basis(a,a+1,a+2),lambda:g.twist(a,a,a+1)):
            with self.assertRaises(ValueError):
                call()

    def test_angles_including_gimbal_lock(self):
        for y in (-90,-89,0,34,90):
            m=g.xyz(np.radians([49,y,-164]))
            np.testing.assert_allclose(g.xyz(g.angles(m)),m,atol=1e-12)
            self.assertAlmostEqual(np.linalg.det(m),1)

    def test_align_and_hinge(self):
        x,y,z=np.eye(3)
        for v in (-x,x,y,-z):
            np.testing.assert_allclose(g.align(x,v)@x,v,atol=1e-12)
        m=g.twist(z,2*x+z,2*y+z)
        np.testing.assert_allclose(m@(2*x+z),2*y+z,atol=1e-12)
        np.testing.assert_allclose(m@z,z,atol=1e-12)

    def test_two_bone_pole_and_singularities(self):
        a=np.array([[0.,0,0],[1.,0,0],[2.,0,0]])
        q=g.two_bone(a,[1,1],a[1],np.array([1.,0,-1]))
        np.testing.assert_allclose(q[1],[.5,0,-math.sqrt(.75)])
        np.testing.assert_allclose(g.two_bone(a,[1,1],a[0]),[a[0],a[1],a[0]])
        for tip,guide in ((a[0],a[1]),(a[2],np.ones(3)),(a[1],a[2])):
            with self.assertRaises(ValueError):
                g.two_bone(a,[1,1],tip,guide)

    def test_reachable_shell(self):
        path=np.array([[0.,0,0],[3.,0,0],[4.,0,0]])
        for goal,d in ((path[0],2),(path[2]*4,4)):
            with self.assertRaisesRegex(ValueError,'Unreachable'):
                g.target_in_shell(path,[3,1],goal,'error')
            end,clamped=g.target_in_shell(path,[3,1],goal,'clamp')
            self.assertTrue(clamped)
            np.testing.assert_allclose(end,[d,0,0])
        with self.assertRaises(ValueError):
            g.target_in_shell(path,[3,1],path[2],'allow')

    def test_straight_chain_off_axis_and_collapsed(self):
        for jac in (False,True):
            for lengths in ([1.,1.],[1.,1.,1.],[1.,2.,3.],[1.,1.,5.]):
                path=np.zeros((len(lengths)+1,3))
                path[1:,0]=np.cumsum(lengths)
                for aim in ([.1,.2,.3],[-.1,.2,.3],[0.,0,0],[0.,0,20]):
                    target,_=g.target_in_shell(path,lengths,np.array(aim),'clamp')
                    q,n=g.iterative(path,lengths,target,jac,512,.1)
                    self.assertLessEqual(n,512)
                    self.assertLess(g.norm(q[-1]-target),.01,(jac,lengths,aim))
                    np.testing.assert_allclose(q[0],path[0])
                    np.testing.assert_allclose(np.linalg.norm(np.diff(q,axis=0),axis=1),lengths)

    def test_random_chains_with_fixed_seed(self):
        rng=np.random.default_rng(6601)
        for _ in range(100):
            path=np.cumsum(rng.normal(size=(rng.integers(4,10),3))*10,axis=0)
            lengths=np.linalg.norm(np.diff(path,axis=0),axis=1)
            goal=path[0]+g.unit(rng.normal(size=3))*rng.uniform(0,sum(lengths))
            end,_=g.target_in_shell(path,lengths,goal,'clamp')
            for jac in (False,True):
                q,n=g.iterative(path,lengths,end,jac,96 if jac else 512,.1)
                self.assertLess(g.norm(q[-1]-end),.01)
                np.testing.assert_allclose(np.linalg.norm(np.diff(q,axis=0),axis=1),lengths)

    def test_invalid_options(self):
        for x in (0,True,2.4,513):
            with self.assertRaises(ValueError):
                IK.chain([],[],iterations=x)
        for lo,hi in (([1,0,0],[0]*3),([0]*3,[0,91,0]),([0]*3,[0,0,181])):
            with self.assertRaises(ValueError):
                IK.rotation_limit('a','b',lo,hi)
        with self.assertRaises(ValueError):
            g.iterative(np.eye(3),[1,1],np.ones(3),True,1,0)


def _pose():
    ctx=IK._Pose.__new__(IK._Pose)
    ctx.frame=3
    ctx.rig='rig'
    ctx.ds=Mock()
    ctx.bv=Mock()
    ctx.bv.get_behaviours.return_value=[]
    ctx.bv.get_behaviour_by_name.return_value.is_null.return_value=False
    ctx.bv.get_behaviour_owner.return_value='hero'
    ctx.initial={'a':np.zeros(3),'b':np.array([0.,0,1]),'c':np.array([1.,0,0]),
                 'd':np.array([0.,1,0]),'e':np.array([1.,1,0]),'f':np.array([0.,1,1]),
                 'p':np.array([1.,2,3])}
    ctx.data=ctx.names={o:o for o in ctx.initial}
    lv=ctx.ds.layers_viewer.return_value
    lv.all_layer_ids.return_value=['one']
    lv.layer_id_by_obj_id.return_value='one'
    layer=lv.layer.return_value
    layer.is_locked=False
    layer.is_key.return_value=True
    layer.key_frame_indices.return_value=[3]
    return ctx


class PublicAPI(TestCase):
    def setUp(self):
        self.ctx=_pose()
        for module,attr,value in [(IK,'_Pose',self.ctx),(IK.Skeleton,'resolve',None)]:
            p=patch.object(module,attr,return_value=value)
            obj=p.start()
            self.addCleanup(p.stop)
            if attr=='resolve':
                obj.side_effect=lambda k,ds:k

    def test_catalog_and_clamp(self):
        self.assertEqual(len(ct.catalog('IK')),11)
        report=ct.call('IK.chain',points=['a','b','c'],target=[0,0,5],reach='clamp')
        self.assertEqual(report['status'],'preview')
        self.assertFalse(report['applied'])
        self.assertTrue(report['details']['clamped'])
        self.assertAlmostEqual(report['details']['unreachable_distance'],4-math.sqrt(2))

    def test_place_point_guards_and_noop(self):
        self.ctx._check_write = Mock()
        self.ctx._write = Mock()
        for options in [dict(passes=0),dict(passes=True),dict(passes=13),dict(apply=1),
                        dict(tolerance=-1),dict(tolerance=float('nan'))]:
            with self.assertRaises(ValueError):
                ct.Pose.place_point('p',[0.,0.,0.],**options)
        self.assertEqual(ct.Pose.place_point('p',[0.,0.,0.])['status'],'preview')
        r=ct.Pose.place_point('p',[1.,2.,3.00001],apply=True)
        self.assertEqual(r['status'],'unchanged')
        self.assertTrue(r['matched'])
        self.assertEqual(r['passes'],0)
        self.ctx._write.assert_not_called()
        self.assertEqual(self.ctx._check_write.call_count,2)

    def test_place_point_final_readback(self):
        self.ctx._check_write=Mock(return_value={'one':[3]})
        self.ctx._write=Mock(return_value=4)
        self.ctx._read=lambda obj:np.zeros(3)
        for actual,expected in [([0.,0.,0.],'matched'),([.001,0.,0.],'partial')]:
            with patch.object(ct.Pose,'get_transform',return_value=dict(
                    id='p',frame=3,space='global',position=actual)):
                r=ct.Pose.place_point('p',[0.,0.,0.],apply=True)
                self.assertEqual(r['status'],expected)
                self.assertEqual(r['passes'],4)
                self.assertEqual(r['ok'],expected=='matched')
        self.assertEqual(self.ctx._write.call_count,2)

    def test_place_point_no_replay_after_failed_read(self):
        self.ctx._check_write=Mock(return_value={'one':[3]})
        self.ctx._write=Mock(return_value=2)
        self.ctx._read=lambda obj:np.zeros(3)
        with patch.object(ct.Pose,'check_position',side_effect=ValueError('unbound')):
            r=ct.Pose.place_point('p',[0.,0.,0.],apply=True)
        self.assertEqual(r['status'],'partial')
        self.assertTrue(r['applied'])
        self.ctx._write.assert_called_once()

    def test_reject_invalid_chain_before_edit(self):
        for points,lengths in [(['a','b','b'],None),(['a','b'],None),(['a','b','c'],[0,1]),
                               ([list('abc'),list('dfe')],None)]:
            with self.assertRaises(ValueError):
                IK.chain(points,[0,0,1],lengths=lengths)
        self.ctx.initial['b']=np.zeros(3)
        with self.assertRaisesRegex(ValueError,'coincident'):
            IK.chain(list('abc'),[0,0,1],lengths=[1,1])

    def test_anchor_and_connection(self):
        left,right=list('abc'),list('dfe')
        kw=IK.bind('p',left)
        self.assertEqual(kw['local_position'],[1.,2.,3.])
        self.assertEqual(IK.point_on_frame(**kw)['planned']['attachment'],0)
        for other in [right,list('afd'),list('abd')]:
            anchors=IK.bind_connection('p',left,other)
            self.assertLess(IK.connection(**anchors)['planned']['gap'],1e-7)
        anchors=IK.bind_connection([2,3,4],left,right)
        self.ctx.initial['e']+=2
        result=IK.connection(**anchors)
        self.assertEqual(result['details']['shared'],0)
        self.assertTrue(result['within_tolerance'])
        self.assertGreater(result['before']['gap'],.1)
        for invalid in (lambda:IK.bind('a',left),lambda:IK.bind_connection('a',left,right),
                        lambda:IK.bind_connection('p',left,left),lambda:IK.point_on_frame('p',left,[0]*3,passes=0)):
            with self.assertRaises(ValueError):
                invalid()

    def test_hinge_and_follow(self):
        r=IK.rotation_limit(list('abc'),list('abd'),[-5]*3,[5]*3,follow=['p'])
        self.assertEqual(r['details']['shared'],2)
        self.assertGreater(r['before']['limit_deg'],80.)
        self.assertTrue(r['within_tolerance'])
        self.assertEqual(len(r['drivers']),5)
        self.assertLess(r['planned']['parent_drift'],1e-10)

    def test_relative_offset_and_pivot(self):
        r=IK.rotation_limit(list('abc'),list('abd'),[0]*3,[0]*3,offset=[1,0,0,1])
        self.assertLess(r['before']['limit_deg'],1e-10)
        left,right=list('abc'),list('afd')
        anchors=IK.bind_connection([1,2,3],left,right)
        turn=g.rotate(np.eye(3)[1],.7)
        for k in 'fd':
            self.ctx.initial[k]=turn@self.ctx.initial[k]
        r=IK.connection(**anchors)
        self.assertEqual(r['details']['shared'],1)
        self.assertGreater(r['before']['gap'],.5)
        self.assertLess(r['planned']['gap'],1e-10)

    def test_frames_change_direction_and_preserve_signed_offset(self):
        self.ctx.initial['c'][2]=-.5
        tri=list('abc')
        info=IK.triangle(tri)
        r=IK.frames(tri,[0,0,1],direction=[0,1,0],geometry=info['geometry'])
        q={row['id']:row['position'] for row in r['drivers']}
        np.testing.assert_allclose(q['b'],[0,1,0])
        np.testing.assert_allclose(q['c'],[0,-.5,1])
        self.assertTrue(r['within_tolerance'])
        with self.assertRaises(ValueError):
            IK.frames(tri,[0,0,1])

    def test_unmet_constraint_has_no_write(self):
        self.ctx._check_write=Mock(return_value={'one':[3]})
        self.ctx._write=Mock()
        result=IK.connection(list('abc'),list('abd'),[2,0,0],[1,0,0],apply=True)
        self.assertEqual(result['status'],'unmet')
        same=IK.point_on_frame(**IK.bind('p',list('abc')),apply=True)
        self.assertEqual(same['status'],'unchanged')
        self.ctx._write.assert_not_called()

    def test_preview_and_actual_driver_readback(self):
        ctx=self.ctx
        ctx._check_write=Mock(return_value={'one':[3]})
        ctx._write=Mock(return_value=1)
        ctx._read=lambda obj:ctx.initial[obj]
        measure=lambda state:dict(target=0.)
        drivers={'p':np.zeros(3)}
        self.assertFalse(ctx.finish('test',drivers,measure,False,.01)['applied'])
        ctx._write.assert_not_called()
        report=ctx.finish('test',drivers,measure,True,.01)
        self.assertEqual(report['status'],'partial')
        self.assertGreater(report['max_driver_error'],1.)
        self.assertFalse(report['within_tolerance'])
        ctx.ds.layers_viewer.return_value.layer.return_value.key_frame_indices.return_value=[3,4]
        with self.assertRaisesRegex(ct.CascadeurError,'readback failed'):
            ctx.finish('test',drivers,measure,True,.01)
        for value in (1,'false',None):
            with self.assertRaises(ValueError):
                ctx.finish('test',drivers,measure,value,.01)

    def test_cross_rig(self):
        self.ctx.data={}
        self.ctx.rigs={'rig':{'a'},'two':{'p'}}
        self.ctx.bv.get_behaviour_by_name.return_value.is_null.return_value=False
        with self.assertRaisesRegex(ValueError,'same unambiguous'):
            self.ctx.point('p')

    def test_write_guards(self):
        ctx=self.ctx
        layer=ctx.ds.layers_viewer.return_value.layer.return_value
        with (patch.object(IK.Actions,'_ready'), patch.object(IK._core,'domain_scene',return_value=ctx.ds),
              patch.object(IK.AutoPhysics,'enabled',return_value=False) as physics,
              patch.object(IK.Actions,'ik_settings',return_value={'ExperimentalIkSolve':False}) as flags,
              patch.object(IK.Animation,'cycle_zones',return_value={}) as cycles,
              patch.object(IK.Controller,'locks',return_value={'translate':None}) as locks,
              patch.object(IK.Pose,'_is_static',return_value=False) as static):
            check=lambda:ctx._check_write({'p':np.ones(3)})
            self.assertEqual(check(),{'one':[3]})
            for mock,value in ((flags,{'ExperimentalIkSolve':True}),(physics,True),(layer.is_key,False),
                               (locks,{'translate':[False,True,False]}),(static,True),
                               (cycles,{'one':{'inactive':[3],'active':[]}}),
                               (ctx.bv.get_behaviours,['AnimationInfo'])):
                old=mock.return_value
                mock.return_value=value
                with self.assertRaises((ValueError,ct.CapabilityError)):
                    check()
                mock.return_value=old
            layer.is_locked=True
            with self.assertRaisesRegex(ValueError,'locked'):
                check()
