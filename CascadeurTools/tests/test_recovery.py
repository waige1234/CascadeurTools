"""Durability, crash windows, replay guards and client budgets without Cascadeur."""
import copy
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

import CascadeurTools as ct
from CascadeurTools import Bridge as B, Checkpoint as C, Recovery as R, Workflow as W
from CascadeurTools.tests.live_recovery import stage


class PlanTests(unittest.TestCase):
    def test_explicit_position_acceptance(self):
        t = stage(1, 1)
        t['steps'][-1] = dict(id='observe', op='Pose.check_position',
                             args=dict(reference='hand', frame=1, target=[0, 0, 0]),
                             require=[dict(path=['matched'], test='eq', value=True)])
        self.assertTrue(R.validate([t])['ok'])

    def test_registered(self):
        for op in R._READ | R._WRITE:
            self.assertEqual(ct.help(op)['op'], op)
        self.assertTrue(R.validate([stage(1, 1)])['ok'])

    def test_keyed_point_requires_apply_and_frame(self):
        t = stage(1, 1)
        args = dict(reference='hand', target=[0, 1, 2], frame=1)
        t['steps'][0] = dict(id='move', op='Pose.place_point', args=args)
        with self.assertRaises(ValueError):
            R.validate([t])
        args.update(apply=True)
        self.assertTrue(R.validate([t])['ok'])
        del args['frame']
        with self.assertRaises(ValueError):
            R.validate([t])

    def test_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'test'
            self.assertEqual(C.create(root, [stage(1, 1)])['status'], 'preview')
            self.assertFalse(root.exists())
            with self.assertRaises(ValueError):
                C.create(tmp)
            with self.assertRaises(ValueError):
                C.create(root, apply=1)

    def test_reject(self):
        s = stage(1, 1)
        for bad in (None, [s, s], [dict(s, steps=[])], [dict(s, steps=s['steps'][:1])],
                    [dict(s, steps=s['steps'][1:])], [dict(s, junk=True)]):
            with self.assertRaises(ValueError):
                R.validate(bad)
        for op, args in [('Scene.save_as', dict(path='x.casc')),
                         ('Scene.delete', dict(references=['x'])),
                         ('Recovery.advance', dict(path='p', token='x')),
                         ('Jobs.start', dict(kind='physics')),
                         ('Keyframe.remove', dict(frames=[1])),
                         ('Pose.translate', dict(references=['x'], offset=[1,2,3]))]:
            t = copy.deepcopy(s)
            t['steps'][0].update(op=op, args=args)
            with self.assertRaises(ValueError, msg=op):
                R.validate([t])

    def test_read_must_be_independent(self):
        t = stage(1, 1)
        t['steps'][-1]['require'][0]['value'] = {'$ref':'move', 'path':['channels']}
        with self.assertRaises(ValueError):
            R.validate([t])
        with self.assertRaises(ValueError):
            W.validate([dict(id='nested', op='Recovery.audit', args=dict(path='p'))])

    def test_retaining_external_paths_is_unsafe(self):
        t = stage(1, 1)
        t['steps'][0].update(op='AdvancedRetarget.transfer',
                             args=dict(clip='changeable.json', first=1, apply=True))
        with self.assertRaisesRegex(ValueError, 'Embed'):
            R.validate([t])


class JournalTests(unittest.TestCase):
    # The child imports the library from disk before it can reach the lock.
    # Keep this watchdog independent of the 2 s database busy timeout.
    _child_timeout = 120

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name).resolve()/'job'
        self.plan = dict(format=C._FORMAT, run='id', build=['x','y'], source='',
                         stages=[stage(1, 1), stage(2, 1)])
        C._init(self.p, self.plan)
        self.work = self.p/'start.casc'
        self.parts = (b'scene', C._encode(dict(version=2, state={}, checksum=C._state._checksum({}),
                        sha256=C.hashlib.sha256(b'scene').hexdigest())),
                      zlib.compress(C._encode(dict(frames=3, objects={'a':1}))))
        self.work.write_bytes(self.parts[0])
        C._state._companion(self.work).write_bytes(self.parts[1])
        with C._db(self.p, True) as db:
            self.row = C._event(db, self.plan, {}, 'ready', asset=self.parts,
                                snapshot=C._sha(*self.parts), work=str(self.work), completed=0)
        self.t = self.row['token']

    def test_verify_and_inspect(self):
        self.assertTrue(C.verify(self.p, 1)['ok'])
        self.assertEqual(C.inspect(self.p)['stages'], ['frame_1','frame_2'])
        self.assertEqual(C.inspect(self.p, 'frame_2'), stage(2,1))
        self.assertTrue(C.status(self.p)['next_id'])
        with self.assertRaises(ValueError):
            C.verify(self.p, True)

    def test_control(self):
        r = R.control(self.p, self.t, 'pause')
        with self.assertRaises(ValueError):
            R.control(self.p, self.t, 'cancel')
        with self.assertRaises(RuntimeError):
            R.advance(self.p, r['token'])
        r = R.control(self.p, r['token'], 'resume')
        self.assertEqual(r['state'], 'ready')
        self.assertEqual(R.control(self.p, r['token'], 'cancel')['state'], 'cancelled')
        self.assertEqual([r['seq'] for r in C.history(self.p, 2, before=4)], [2,3])
        with self.assertRaises(ValueError):
            R.checkout(self.p, C.status(self.p)['token'], 2)

    def test_checkout_from_protected_asset(self):
        self.work.write_bytes(b'partial')
        with C._db(self.p) as db, self.assertRaises(ValueError):
            R._files(db, self.p, self.row)
        self.assertEqual(R.checkout(self.p, self.t)['status'], 'preview')
        r = R.checkout(self.p, self.t, apply=True)
        self.assertEqual(Path(r['work']).read_bytes(), b'scene')
        self.assertEqual(self.work.read_bytes(), b'partial')
        self.assertEqual(C.verify(self.p)['completed'], 0)

    def test_corrupt_asset(self):
        with C._db(self.p, True) as db, db:
            db.execute("UPDATE snapshots SET tools=?", (b'broken',))
        with self.assertRaises(ValueError):
            R.checkout(self.p, self.t, apply=True)
        self.assertEqual(C.status(self.p)['seq'], 1)

    def test_corrupt_plan(self):
        with C._db(self.p, True) as db, db:
            db.execute('UPDATE plan SET body=?', (b'{}',))
        with self.assertRaisesRegex(ValueError, 'plan'):
            C.status(self.p)

    def test_corrupt_event(self):
        with C._db(self.p, True) as db, db:
            db.execute('UPDATE events SET body=?', (b'{}',))
        with self.assertRaisesRegex(ValueError, 'chain'):
            C.status(self.p)

    def test_atomic_snapshot_failure(self):
        with C._db(self.p, True) as db:
            asset = (b'new', b'tools', b'sample')
            with self.assertRaises(sqlite3.IntegrityError):
                C._event(db, self.plan, {}, 'writing', asset=asset)
            self.assertEqual(db.execute('SELECT count(*) FROM snapshots').fetchone()[0], 1)
        self.assertEqual(C.status(self.p)['token'], self.t)

    def test_other_process(self):
        code = """from CascadeurTools import Recovery
import sys
try:
    Recovery.control(sys.argv[1], sys.argv[2], 'pause')
except RuntimeError as e:
    if 'busy' in str(e): sys.exit(6)
    raise
"""
        # These isolated journal probes need only the stdlib. Skip external site
        # hooks and optional dependencies before entering the timed lock test.
        args = [sys.executable, '-B', '-S', '-c', code, str(self.p), self.t]
        with C._lock(self.p):
            self.assertEqual(subprocess.run(args, timeout=self._child_timeout).returncode, 6)
        subprocess.run(args, check=True, timeout=self._child_timeout)
        self.assertEqual(C.status(self.p)['state'], 'paused')

    def test_crash_releases_lock_and_rolls_back(self):
        code = """from CascadeurTools import Checkpoint as C
import os,sys
from pathlib import Path
with C._db(Path(sys.argv[1]),True) as db:
    plan, rows = C._load(db)
    C._event(db, plan, rows[-1], 'writing')
    db.execute('DELETE FROM events')
    os._exit(71)
"""
        result = subprocess.run([sys.executable, '-B', '-S', '-c', code, str(self.p)],
                                timeout=self._child_timeout)
        self.assertEqual(result.returncode, 71)
        r = C.status(self.p)
        self.assertEqual(r['state'], 'writing')
        with self.assertRaises(RuntimeError):
            R.advance(self.p, r['token'])
        self.assertEqual(R.checkout(self.p, r['token'], apply=True)['completed'], 0)

    def test_two_phases(self):
        with patch.object(R, '_audit', return_value=dict(matched=True)), patch.object(
                R,'_guard'), patch.object(C,'_active'), patch.object(C, '_save',
                return_value=(self.work,self.parts)), patch.object(W, 'run', return_value={'ok':True}) as run:
            r = R.advance(self.p, self.t)
            self.assertEqual((r['state'], r['completed']), ('verifying', 0))
            with self.assertRaises(ValueError):
                R.advance(self.p, self.t)
            result = R.advance(self.p, r['token'])
            self.assertEqual((result['state'], result['completed']), ('ready', 1))
            self.assertEqual([len(c.args[0]) for c in run.call_args_list], [2,1,1])

    def test_partial(self):
        with patch.object(R, '_audit', return_value=dict(matched=True)), patch.object(
                W,'run', side_effect=ValueError('stopped')) as run:
            result = R.advance(self.p, self.t)
            self.assertEqual(result['state'], 'partial')
            with self.assertRaises(RuntimeError):
                R.advance(self.p, result['token'])
            run.assert_called_once()
        self.assertEqual(C.verify(self.p)['completed'], 0)

    def test_budget(self):
        with patch.object(B, 'run', return_value=dict(state='verifying', token='new')) as run:
            self.assertEqual(B.run_recovery(self.p, self.t, stop=lambda:True)['requests'], 0)
            with patch.object(B.time,'monotonic',side_effect=[1,3]):
                self.assertEqual(B.run_recovery(self.p,self.t,budget=1)['stopped'],'budget')
            run.assert_not_called()
            self.assertEqual(B.run_recovery(self.p,self.t,max_requests=1)['stopped'],'limit')
            run.assert_called_once()

    def test_timeout(self):
        with patch.object(B,'run',side_effect=B.BridgeError('disconnected')) as run:
            with self.assertRaises(B.BridgeError):
                B.run_recovery(self.p,self.t)
            run.assert_called_once()
