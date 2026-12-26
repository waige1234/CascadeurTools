"""Clock, reference, transport and release-gate regression without vendor modules."""
import math
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from CascadeurTools import FastIK as F, LiveIK as L, SkinRelay as R, MotionRelay as M


class FastTests(unittest.TestCase):
    def test_limits(self):
        F._span(1,90,30)
        for args in [(0,90,30),(0,120,60),(1,0,30),(1,2,math.nan),(0,0,True)]:
            with self.assertRaises(ValueError):
                F._span(*args)
        self.assertEqual(F._stats(range(1,21))['p95'],19)
        self.assertIsNone(F._stats([]))

    def test_skeleton(self):
        R._validate([('a',None),('b','a')],{'b':'a','a':None})
        with self.assertRaises(ValueError):
            R._validate([('b','a')],{'b':None})
        for values in ([1]*6,[1]*7,[0,0,math.nan,1,0,0,0]):
            with self.assertRaises(ValueError):
                R._pose(values,['a'],'unreal')

    def test_local_axes(self):
        a = math.sqrt(.5)
        q = R._pose([0,1,2,a,-a,0,0],['root'],'unreal')['root']
        self.assertEqual(q['position'],[0,2,1])
        self.assertLess(math.dist(R._multiply(q['rotation'],[a,-a,0,0]),[1,0,0,0]),1e-10)
        # XZY world position and reflected local Y preserve the UE mannequin bone direction.
        v = [1,2,3]
        self.assertEqual(M.convert(v,peer='unreal')['position'],[1,3,2])

    def test_release_ticket(self):
        queue = []
        events = SimpleNamespace(scene_idle_manager=SimpleNamespace(execute_when_idle=queue.append))
        r = dict(report=dict(mode='follow'),seen='pose')
        with patch.dict(sys.modules,events=events):
            self.assertFalse(L._wait_release(r,'dragging'))
            self.assertTrue(L._wait_release(r,None))
            self.assertFalse(L._wait_release(r,'dragging'))
            queue.pop(0)()
            self.assertTrue(L._wait_release(r,None))
            self.assertEqual(r['seen'],'pose')
            queue.pop(0)()
            self.assertFalse(L._wait_release(r,None))
            self.assertIsNone(r['seen'])

    def test_single_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'relay'
            d = M.create(root,'unreal',['arm'],targets=['arm.target'])
            b = dict(session=d['session'],rows={'arm':{}})
            M._publish(root/'bind.json',b)
            self.assertEqual(R._contract(root,d['session'])[2],b)
            with self.assertRaises(ValueError):
                R._contract(root,'old')
            m = bytearray(144)
            digest = M._digest([d,b])
            m[16:48] = bytes.fromhex(digest)
            M._publish(root/'ready.json',dict(ticket='mock',contract=digest))
            struct.pack_into('<3d',m,120,2.,4.,3.)
            R._put(m,12,1)
            with patch.object(R,'_map',return_value=m):
                s = R._Sender(root,d,b)
                self.assertEqual(s.goals(1),{'arm.target':[2.,3.,4.]})
                with self.assertRaises(FileExistsError):
                    R._Sender(root,d,b)
                with self.assertRaises(ValueError):
                    s.send(2,[0]*7)
                R._put(m,8,2)
                with self.assertRaises(ValueError):
                    s.send(1,[0]*7)
                with self.assertRaises(RuntimeError):
                    R._wait(m,1,4,time.perf_counter()+1)
            with self.assertRaises(TimeoutError):
                R._wait(bytearray(64),1,4,0)

    def test_vector_slots(self):
        specs = [dict(name='arm',args=dict(target=[0,1,2],guide='object'))]
        self.assertIn('arm.target',F._slots(specs,['arm.target']))
        for key in ('other.target','arm.guide','arm.points','arm.direction'):
            with self.assertRaises(ValueError):
                F._slots(specs,[key])

    def test_peer_requires_opt_in(self):
        with self.assertRaises(ValueError):
            R.receive(None,None,None)
        with self.assertRaises(ValueError):
            R.receive(None,None,None,confirm=True,stride=0)
