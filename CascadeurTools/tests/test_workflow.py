import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import CascadeurTools as ct
from CascadeurTools import AnimationDiff as D, Sampling as S, Workflow as W, Bridge, Jobs


def sample():
    channels = ['position','rotation','scale']
    track = dict(name='hand', parent=None, static=['scale'], bindings={k:k for k in channels},
        values=dict(position=[[0,0,0],[0,1,0]], rotation=[[1,0,0,0],[1,0,0,0]],
                    scale=[[1,1,1],[1,1,1]]))
    return dict(format=S._FORMAT, source='scene', frame_count=5, frames=[0,4], space='local',
                scale_space='local', channels=channels, tracks={'id':track})


class TestSampling(unittest.TestCase):
    def test_sparse(self):
        self.assertEqual(S._frames(8,None,1,7,3), [1,4,7])
        self.assertEqual(S._frames(8,[5,2],None,None,1), [5,2])
        for args in (([],None,None,1), ([1,1],None,None,1),([False],None,None,1),
                     ([3],0,None,1), (None,1,8,1), (None,1,5,False), (None,-1,0,1)):
            with self.assertRaises(ValueError):
                S._frames(8,*args)

    def test_select(self):
        a = sample()
        b = S.select(a, 'hand', [4,0])
        self.assertEqual(b['tracks']['id']['values']['position'][0], [0,1,0])
        b['tracks']['id']['values']['position'][0][1] = 10
        self.assertEqual(a,sample())
        with self.assertRaises(ValueError):
            S.select(a,frames=[1])

    def test_ambiguity(self):
        a = sample()
        a['tracks']['id2'] = a['tracks']['id']
        with self.assertRaises(ValueError):
            S.select(a,'hand')
        with self.assertRaises(ValueError):
            S.select(sample(),['id','hand'])

    def test_incremental(self):
        base = sample()
        with patch.object(S,'capture',return_value=S.select(base,frames=[4])) as read:
            report = D.check(base, 'hand', [4])
            self.assertFalse(report['full_baseline'])
            self.assertTrue(report['ok'])
            read.assert_called_once_with(['id'],frames=[4],channels=base['channels'],
                                         space='local',scene=None)

    def test_schema(self):
        for path,value in [(('source',),'other'),(('frames',),[4,0]),(('space',),'global'),
                           (('tracks','id','bindings','scale'),'changed'),
                           (('tracks','id','static'),[]),(('tracks','id','parent'),'other'),
                           (('tracks','id','name'),'other'),(('frame_count',),8)]:
            b = sample()
            target = b
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.assertRaises(ValueError):
                D.compare(sample(), b)

    def test_new_joint(self):
        base = dict(sample(), all_joints=True)
        changed = sample()
        changed['tracks']['new'] = changed['tracks']['id']
        with patch.object(S,'capture',return_value=changed), self.assertRaises(ValueError):
            D.check(base)

    def test_unit_quaternions(self):
        for q in ([-2,0,0,0],[1,0,0,0]):
            self.assertEqual(D._distance('rotation',[1,0,0,0],q),0)
        self.assertAlmostEqual(D._distance('rotation',[1,0,0,0],[0,1,0,0]),180)
        self.assertAlmostEqual(D._distance('rotation',[1,0,0,0],[1,1e-10,0,0]),
                               math.degrees(2e-10), places=14)

    def test_errors(self):
        b = sample()
        v = b['tracks']['id']['values']
        v['position'] = [[1,0,0],[0,4,4]]
        v['rotation'][0] = [1,0,0,1]
        v['scale'][1] = [2,1,1]
        r = D.compare(sample(), b, limit=1)
        self.assertFalse(r['ok'])
        self.assertEqual(r['failures'],4)
        self.assertEqual(r['failed_frames'],2)
        self.assertEqual(r['metrics']['position']['examples'][0]['frame'],4)
        self.assertAlmostEqual(r['metrics']['rotation']['max'],90)
        self.assertAlmostEqual(r['metrics']['position']['rms'],math.sqrt(13))
        self.assertTrue(D.compare(sample(), b, position=5, rotation=90.01,scale=1)['ok'])
        self.assertEqual(D.compare(sample(), b,limit=0)['frames_over'],[])

    def test_invalid(self):
        for q in ([0]*4,[math.nan]*4, [1,2], [False,0,1,0]):
            b = sample()
            b['tracks']['id']['values']['rotation'][0] = q
            with self.assertRaises(ValueError):
                D.compare(sample(),b)
        for options in [dict(position=-1),dict(scale=True),dict(rotation=math.inf),dict(limit=-1)]:
            with self.assertRaises(ValueError):
                D.compare(sample(),sample(),**options)


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.base = dict(id='base',op='Sampling.select',args=dict(sample=sample()))
        self.diff = dict(id='diff',op='AnimationDiff.compare',
                         args=dict(before={'$ref':'base'}, after=sample()),
                         output=dict(worst=['metrics','position','max']))
        self.addCleanup(self.release)

    def release(self):
        if W.active():
            W.abandon(W.active()['job_id'])

    def test_small(self):
        r = ct.execute(dict(op='Workflow.run',args=dict(steps=[self.base,self.diff])))
        self.assertTrue(r['ok'])
        self.assertNotIn('tracks',json.dumps(r))
        self.assertEqual(r['results'][1]['output']['worst'],0)

    def test_when(self):
        self.diff['when'] = {'from':'base','path':['frames',0],'test':'gt','value':0}
        skipped = W.run([self.base,self.diff])
        self.assertTrue(skipped['ok'])
        self.assertEqual(skipped['skipped'],1)
        last = dict(id='last',op='Sampling.select',args={'sample':{'$ref':'diff'}})
        self.assertFalse(W.run([self.base,self.diff,last])['results'][-1]['called'])

    def test_threshold(self):
        self.diff['require'] = [dict(path=['samples'], test='gt',value=2)]
        result = W.run([self.base,self.diff,dict(id='must_not_run',op='Scene.info')])
        self.assertEqual(result['stopped_at'],'diff')
        self.assertEqual(result['results'][-1]['failed_check']['actual'],'2')

    def test_failed_output(self):
        self.diff['args']['after']['tracks']['id']['values']['position'][1][0] = 1
        r = W.run([self.base,self.diff])
        self.assertEqual(r['results'][-1]['output']['worst'],1)
        self.assertFalse(r['ok'])

    def test_preflight(self):
        with patch.object(W,'_execute') as execute:
            for bad in (self.base,dict(id='x',op='Workflow.run',args={'steps':[]}),
                        dict(id='x',op='Timeline.set_frame'),dict(id='x',op='Scene.close'),
                        dict(id='x',op='Sampling.select',args=dict(sample={'$ref':'later'})),
                        dict(id='x',op='Scene.info',output=dict(no=[-1])),
                        dict(id='x',op='Scene.info',require=[dict(path=[],test='le',value=True)])):
                with self.assertRaises((ValueError,TypeError)):
                    W.run([self.base,bad])
            execute.assert_not_called()

    def test_failure_status(self):
        self.assertTrue(W._reject(dict(matched=False),{}))
        for status in ('not_improved','unmet','exceeded','dispatched','pending','partial',
                       'license_blocked','improved','unknown','measured'):
            self.assertTrue(W._reject({'status':status},{}))
        self.assertIsNone(W._reject({'status':'improved'},
            {'require':[dict(path=['after','max_drift'],test='le',value=.05)]}))

    def test_track_order(self):
        a = [{'layer_id':'left','frames':[1]}, {'layer_id':'right','frames':[2]}]
        self.assertTrue(Jobs._same_keys(a, a[::-1]))
        self.assertFalse(Jobs._same_keys(a, [a[0],dict(a[1],frames=[3])]))

    def test_files(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'plan.json'
            steps = [self.base,self.diff]
            W.save(steps,path)
            self.assertEqual(W.load(path),steps)
            with self.assertRaises(FileExistsError):
                W.save(steps,path)
            with self.assertRaises(ValueError):
                W.save(steps,path.with_suffix('.py'))

    def test_continue(self):
        def dispatch(kind):
            return dict(status='pending',phase='verify',job_id='x')
        step = dict(id='asyncJob',op='Jobs.start',args=dict(kind='rig'))
        scene = object()
        with patch.object(W,'_function',side_effect=lambda name: dispatch if name=='Jobs.start'
                          else ct._function(name)), patch.object(W._core,'domain_scene',return_value=scene), \
                patch.object(Jobs,'status',return_value=dict(status='completed')) as poll:
            result = W.run([step,self.base])
            self.assertEqual(result['status'],'pending')
            with self.assertRaises(RuntimeError):
                W.run([self.base])
            with self.assertRaises(ValueError):
                W.advance('wrong')
            with patch.object(W._core,'domain_scene',return_value=object()), self.assertRaises(RuntimeError):
                W.advance('x')
            poll.assert_not_called()
            self.assertTrue(W.advance('x')['ok'])
            self.assertEqual(result['completed'],0)
            self.assertIsNone(W.active())
            self.assertEqual(poll.call_count,1)
            W.run([step,self.base])
            W.abandon('x')
            self.assertIsNone(W.active())
            self.assertEqual(poll.call_count,1)

    def test_bridge(self):
        with patch.object(Bridge,'run',side_effect=[dict(status='pending',job_id='a'),
                          dict(status='stopped')]) as run, patch.object(Bridge.time,'sleep'):
            self.assertEqual(Bridge.run_workflow([self.base])['status'],'stopped')
            self.assertEqual([c.args[0]['op'] for c in run.call_args_list],
                             ['Workflow.run','Workflow.advance'])
