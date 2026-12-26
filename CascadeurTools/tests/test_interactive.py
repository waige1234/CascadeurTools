"""Offline tests for interactive timing, ownership and rendered preview contracts."""
import math
import unittest
from unittest.mock import patch
from CascadeurTools import (InteractiveIK as I, LiveIK as V, SkinRelay as R, IKConstraints as L,
                            Workflow, _core)


class InteractiveTests(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(I._length(5,36,5,30),160)
        for args in [(0,1,1801,30),(1,0,1,30),(0,3,1,math.nan),(0,9,True,30)]:
            with self.assertRaises(ValueError):
                I._length(*args)

    def test_sampling(self):
        self.assertEqual(I._index(3,8,-1,100),3)
        self.assertEqual(I._index(3,8,101,100),8)
        self.assertEqual(I._goal([[0,0,0],[1,2,3]],.5),[.5,1,1.5])
        self.assertEqual(I._goal([[0,0,0],[1,2,3]],1),[1,2,3])
        self.assertEqual(I._slot(0,.5,30,3),15)
        self.assertEqual(I._slot(0,.49,30,16),16)
        self.assertIsNone(I._timing([0]))
        self.assertAlmostEqual(I._timing([0,.03,.07,.1])['fps'],30)

    def test_tolerance(self):
        self.assertTrue(V._same_input((9,0),(9,.00003)))
        self.assertFalse(V._same_input((9,0),(8,0)))
        self.assertFalse(V._same_input((9,0),(9,.001)))
        self.assertFalse(V._same_input((9,0),(9,math.nan)))

    def test_stale_take(self):
        with patch.object(I,'_take',dict(token='once',state='completed',goals=[[0,0,0]])):
            with self.assertRaises(ValueError):
                I.discard('wrong')
            self.assertEqual(I.pending()['samples'],1)
            self.assertEqual(I.discard('once')['discarded'],1)
            self.assertIsNone(I.pending())

    def test_session_isolation(self):
        with patch.object(L,'_active',dict(display=True)):
            with self.assertRaises(RuntimeError):
                L.pause()
            with self.assertRaises(RuntimeError):
                L.definition()
        with patch.object(L,'_active',dict(report={})):
            with self.assertRaises(RuntimeError):
                I.stop()
        with self.assertRaises(ValueError):
            R.receive_level(None,None,None,None)
        with self.assertRaises(ValueError):
            Workflow.validate([dict(id='bad',op='InteractiveIK.start',args=dict(first=1,last=30))])

    def test_degraded_take(self):
        take = dict(goals=[[]])
        run = dict(report=dict(lost_slots=3,fps=30),take=take,stamps=[],swaps=[],cost=[],acks=[],solve=[])
        with patch.object(L,'_close') as close:
            I._finish(run,'completed')
            close.assert_called_once_with('degraded')
            self.assertEqual(take['state'],'degraded')

    def test_degraded_preview_requires_opt_in(self):
        take = dict(token='test',ds='scene',view='view',state='degraded',file='fixture',
                    specs=[dict(args=dict(target=[0,0,0]))],slots=[0,3],
                    goals=[[1,2,3],[4,5,6]],watch=['tip'])
        with patch.object(I,'_take',take), patch.object(I.F,'_guard'), \
                patch.object(_core,'domain_scene',return_value='scene'), \
                patch.object(_core,'view_scene',return_value='view'), \
                patch.object(I.Scene,'current',return_value={'path':'fixture'}), \
                patch.object(I.Pose,'_frame'), patch.object(L,'_prepare') as prep, \
                patch.object(L,'_plans',return_value=[{}]), patch.object(I.F,'_check'), \
                patch.object(L,'_watch',return_value=['tip']),patch.object(L,'_run') as write:
            with self.assertRaises(ValueError):
                I.commit('test',5)
            result = I.commit('test',5,interpolate=True)
            self.assertEqual(result['interpolated'],2)
            self.assertEqual(result['last'],8)
            self.assertEqual(prep.call_args.args[0]['curves']['target'],{5:[1,2,3],8:[4,5,6]})
            write.assert_not_called()

    def test_refused_entry_only(self):
        error = 'SessionControl::getSession; session exists; current name: Manipulator; new name: IK constraints'
        class Scene:
            def modify_update(self,label,callback):
                if self.enter:
                    callback()
                raise RuntimeError(error)
        scene = Scene()
        with patch.object(_core,'domain_scene',return_value=scene):
            scene.enter = False
            with self.assertRaises(_core.EditOccupied):
                _core.edit('IK constraints',lambda:None)
            scene.enter = True
            with self.assertRaises(RuntimeError) as ctx:
                _core.edit('IK constraints',lambda:None)
            self.assertNotIsInstance(ctx.exception,_core.EditOccupied)
