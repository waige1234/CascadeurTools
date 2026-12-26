"""Run only after live_character.begin('posing' or 'rig') in a separate request."""
from CascadeurTools import (AnimationDiff as D, AnimationQuality as Q, CurveOptimization as C,
                             AutoPhysics, IKConstraints, Keyframe, Pose, Timeline, Workflow, _core)
from . import live_character as h


def _check(condition, details):
    if not condition:
        raise AssertionError(details)


def _guard(kind):
    h.guard()
    _check(h._state['kind']==kind, 'Wrong owned fixture')
    _check(not (Workflow.active() or IKConstraints.status()['active'] or IKConstraints._busy()
                or AutoPhysics.enabled()),'Fixture busy')
    _core._check_relaxation()


def _scan(kind):
    if kind == 'posing':
        return Q.scan(0,20,['hand_MainPoint_l'],channels=['position'])
    return Q.scan(2,8,['toe_r','foot_r'],space='local',
                  joints={'toe_r':dict(angle=4,twist=4,axis=[1,0,0])})


def prepare(kind):
    """Set up one localized spike. Use a fresh, unedited sample copy."""
    _guard(kind)
    if 'quality' in h._state:
        raise RuntimeError('Fixture already prepared')
    h._state['quality'] = {}
    info = Timeline.info()
    if kind=='posing':
        _check(info['frame_count']==1, info)
        ids = [k['layer_id'] for k in Keyframe.list_keys()]
        Timeline.extend(20,ids)
        Keyframe.bake(0,20,layer_ids=ids)
        Pose.translate(['hand_MainPoint_l'],[1.2,0,0],10)
    elif kind=='rig':
        _check(info['frame_count']==11,info)
        Keyframe.bake(0,10,layer_ids=['Track0'])
        Pose.set_transform('toe_r',frame=5,space='local',euler=[.13962634,0,0])
    else:
        raise ValueError('Expected rig or posing')
    baseline = _scan(kind)
    _check(not baseline['ok'],baseline)
    h._state['quality'].update(baseline=baseline,keys=C._keys())
    return h.record('quality_before',baseline)['score']


def filter_spike(kind):
    """Preview and filter once. Validate the host response and the motion metric."""
    _guard(kind)
    state = h._state['quality']
    _check('filtered' not in state and _scan(kind)==state['baseline'], 'Changed baseline')
    state['filtered'] = True
    args = (dict(references='hand_MainPoint_l',first=0,last=20,position=.8,rotation=5,
                 protected=[9,11],strength=.2) if kind=='posing' else
            dict(references='toe_r',first=2,last=8,space='local',channel='rotation',
                 position=1.,rotation=7.,protected=[4,6],strength=.75))
    plan = C.denoise(**args)
    _check(plan['status']=='preview' and _scan(kind)==state['baseline'],plan)
    result = h.record('filtered', C.denoise(**args,apply=True))
    _check(result['ok'] and C._keys()==state['keys'],result)
    quality = _scan(kind)
    change = h.record('quality_change',Q.compare(state['baseline'],quality))
    _check(quality['ok'] and change['score_delta']>0,change)
    return dict(quality=quality['score'],frames=plan['frames'],delta=change['score_delta'])


def reduce(kind):
    """Reduce on baked tracks and retain the independent sample for later verification."""
    _guard(kind)
    state = h._state['quality']
    _check('sample' not in state and _scan(kind)['ok'] and C._keys()==state['keys'],'Changed inputs')
    args = (dict(layer_ids=['Hand_L','Hand_R'],first=2,last=18,protected=[10],
                 max_gap=6,scalar=.001) if kind=='posing' else
            dict(layer_ids='Track0',first=0,last=10,position=.01,rotation=.1))
    state.update(sample=C._snapshot(_core.domain_scene()),args=args)
    plan = C.reduce_keys(**args)
    _check(plan['remove'] and C._keys()==state['keys'],plan)
    result = h.record('reduced', C.reduce_keys(**args,apply=True))
    _check(result['ok'] and result['remove']==plan['remove'],result)
    state['reduced_keys'] = C._keys()
    return dict(removed=result['removed_sections'],kept=result['keep'],scalar=result['scalar_max'])


def verify(kind):
    """Read on a subsequent MCP call. Check every joint and point and the unchanged tracks."""
    _guard(kind)
    state = h._state['quality']
    keys = C._keys()
    _check(keys==state['reduced_keys'], 'Changed keys after idle')
    changed = sorted(row['name'] for k,row in keys.items() if row!=state['keys'][k])
    expected = ['Hand_L','Hand_R'] if kind=='posing' else ['Track0']
    _check(changed==expected,changed)
    args = state['args']
    audit = {}
    for key,s in state['sample'].items():
        observed = D.check(s,position=args.get('position',.1), rotation=args.get('rotation',1.),
                           scale=.001,limit=0)
        frames = [f for f in s['frames'] if f<=args['first'] or f>=args['last']
                  or f in args.get('protected',[])]
        _check(observed['ok'] and D.check(s,frames=frames)['ok'], observed)
        audit[key] = {c:m['max'] for c,m in observed['metrics'].items()}
    _check(_scan(kind)['ok'] and not Workflow.active(), 'Failed post-check')
    return h.record('quality_readback',dict(changed=changed,errors=audit))
