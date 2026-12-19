"""Offline checks for COM math, native settings and solver dispatch guards."""
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from CascadeurTools import AutoPhysics as p, Jobs, _core


class PhysicsTests(unittest.TestCase):
    def test_arc_endpoints_and_acceleration(self):
        pts = p._arc([1,2,3],[8,9,-4],7,1.25)
        self.assertEqual(pts[0],[1,2,3])
        self.assertEqual(pts[-1],[8,9,-4])
        for a,b,c in zip(pts,pts[1:],pts[2:]):
            self.assertEqual([u-2*v+w for u,v,w in zip(a,b,c)],[0,-1.25,0])

    def test_invalid_arc(self):
        for length,g in ((0,1),(-1,1),(4,0),(4,-1),(4,math.nan),(4,math.inf)):
            with self.assertRaises(ValueError):
                p._arc([0]*3,[0]*3,length,g)

    def test_support_projection(self):
        pts = [[0,0,0],[1,0,0],[2,0,0],[0,1,2],[2,0,2],[0,3,2]]
        s = p._support(pts,[1,100,1])
        self.assertTrue(s['inside'])
        self.assertEqual(len(s['hull']),4)
        self.assertEqual(s['margin'],1)
        self.assertTrue(p._support(pts,[0,1,1])['inside'])
        self.assertAlmostEqual(p._support(pts,[3,0,3])['margin'],-math.sqrt(2))

    def test_support_degenerate_hull(self):
        self.assertIsNone(p._support([],[0,0,0])['margin'])
        for n in (1,2,3):
            r = p._support([[i,0,0] for i in range(n)],[0,0,2])
            self.assertFalse(r['inside'])
            self.assertEqual(r['margin'],-2)

    def test_mass_and_shape_validation(self):
        for m in ([],[True],[0],[-1],[math.nan],[math.inf],[1e40]):
            with self.assertRaises(ValueError):
                p.inertia_tensor(m,[[0]*3]*len(m),[0]*3)
        with self.assertRaises(ValueError):
            p.inertia_tensor([1],[[0,0]],[0]*3)

    def test_point_state_enumeration(self):
        for i,k in enumerate(('Fulcrum','Enforce','NotFulcrum')):
            self.assertEqual(p._parameter('FulcrumPoint.fulcrum_state',k,0),i)
        with self.assertRaises(ValueError):
            p._parameter('FulcrumPoint.fulcrum_state',1,0)
        with self.assertRaises(ValueError):
            p._parameter('FulcrumGroup.group_name','x','y')

    def test_parameter_limits(self):
        for k,v in [('FulcrumPoint.collision_radius',0),('FulcrumPoint.max_speed',31),
                    ('AutoPhysics.frame_weight',-1),('AutoPhysics.rotation_blending',101),
                    ('SecondaryMotion.damping',math.nan),('SecondaryMotion.damping',True)]:
            with self.assertRaises(ValueError):
                p._parameter(k,v,0.)

    def test_preview_required(self):
        with patch.object(p,'state',return_value={'enabled':False}),patch.object(p,'toggle_frozen') as toggle:
            with self.assertRaises(ValueError):
                p.freeze(True)
            toggle.assert_not_called()

    def test_freeze_idempotent(self):
        with patch.object(p,'state',return_value={'enabled':True,'frozen':True}),patch.object(p,'toggle_frozen') as toggle:
            self.assertTrue(p.freeze()['frozen'])
            toggle.assert_not_called()

    def test_reject_non_native_numbers(self):
        for kind,v in [('int',3.2),('int',2**31),('bool',0),('float',False),
                       ('float',math.nan),('float',1e100)]:
            with self.assertRaises(ValueError):
                p._valid_setting('x',dict(type=kind,bounds=None),v)

    def test_panel_restrictions(self):
        rows = [['Physics/Gravity',0,980,[0,1000],False],
                ['AutoPhysics/Physics alpha',0,100,[0,100],False],
                ['AutoPhysics/Dynamic collisions',0,False,None,False],
                ['AutoPhysics/Kinematic collisions',0,False,None,False]]
        with patch.object(p,'_panel',return_value=rows) as panel:
            self.assertEqual(set(p.settings()),{'physics.gravity','auto.physics_alpha'})
            for key in ('auto.dynamic_collisions','auto.kinematic_collisions','unknown'):
                with self.assertRaises(ValueError):
                    p.configure({'physics.gravity':500,key:True})
            self.assertTrue(all(not c.args for c in panel.call_args_list))

    def test_implicit_ghost_enable(self):
        flag,x = 'physics.ghost_offset_enabled','physics.ghost_offset_x'
        values = {flag:False,x:1.}
        def write(row):
            k,_,v,_ = row
            if k==x:
                values[flag] = True
            values[k] = v
            return v
        rows = {k:dict(path=k,value=v,type='bool' if k==flag else 'float',bounds=None,index=0)
                for k,v in values.items()}
        with patch.object(p,'_schema',return_value=rows),patch.object(p,'_panel',side_effect=write), \
                patch.object(p,'settings',side_effect=lambda *args:values.copy()):
            self.assertEqual(p.configure({x:8.})['observed'],{x:8.,flag:False})

    def test_rollback_on_mismatched_readback(self):
        values = dict(a=1.,b=2.)
        def write(row):
            k,_,v,_ = row
            values[k] = v
            return 7. if k=='b' and v==4 else v
        rows = {k:dict(path=k,value=v,type='float',bounds=[0,10],index=0) for k,v in values.items()}
        with patch.object(p,'_schema',return_value=rows),patch.object(p,'_panel',side_effect=write) as panel:
            with self.assertRaises(ValueError):
                p.configure(dict(a=3,b=11))
            panel.assert_not_called()
            with self.assertRaises(_core.CascadeurError):
                p.configure(dict(a=3,b=4))
            self.assertEqual(values,dict(a=1.,b=2.))

    def test_solver_log_scope(self):
        end = b'Autophysics core finished'
        prior = b'Ragdoll solved'+end
        with TemporaryDirectory() as root,patch.object(Jobs,'_log',return_value=Path(root)/'host.log'):
            for data,expected in ((end,'physics'),(prior,'ragdoll'),(end+end,'ambiguous'),
                                  (b'AutoPhysics will be skipped'+end,'ambiguous')):
                Jobs._log().write_bytes(prior+data)
                self.assertEqual(Jobs._solver_kind(len(prior)),expected)

    def test_ballistic_handle_expiration(self):
        creation = b'Command: create ballistic'
        handle = dict(status='command_logged',path='a',log_offset=0,first=2,last=5)
        with TemporaryDirectory() as root,patch.object(Jobs,'_log',return_value=Path(root)/'host.log'), \
                patch.object(p.Scene,'info',return_value=dict(path='a')):
            Jobs._log().write_bytes(creation)
            p._check_ballistic(handle)
            for key,value in (('path','b'),('status','dispatched'),('log_offset',-1)):
                with self.assertRaises(ValueError):
                    p._check_ballistic(dict(handle,**{key:value}))
            for extra in (creation,b'Command: load scene'):
                Jobs._log().write_bytes(creation+extra)
                with self.assertRaises(ValueError):
                    p._check_ballistic(handle)
