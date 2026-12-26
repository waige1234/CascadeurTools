"""Opt-in fixture for LiveIK and MotionRelay. Only use a new Cascy or Quinn copy."""
from . import live_character as h
from .. import (FootIK, IK, IKConstraints as L, Keyframe, LiveIK, Timeline, Pose,
                MotionRelay as M, _core, Sampling, AnimationDiff)


def prepare():
    h.guard()
    FootIK._guard()
    s = h._state
    if s['kind'] not in ('posing','ue5') or Timeline.info()['frame_count'] != 1:
        raise ValueError('Use a fresh single-frame fixture')
    layers = [r['layer_id'] for r in Keyframe.list_keys()]
    Timeline.extend(32,layers)
    Keyframe.bake(0,32,layer_ids=layers)
    boxes = ['arm_Box_l','forearm_Box_l'] if s['kind']=='posing' else ['upperarm_Box_l','lowerarm_Box_l']
    a,b,c = IK.triangle(boxes[0],frame=0)['positions']
    tip = IK.triangle(boxes[1],frame=0)['positions'][1]
    target = [v+.14*(root-v)+.15*(aux-mid) for v,root,mid,aux in zip(tip,a,b,c)]
    s['hand'] = dict(kind='chain',name='hand',args=dict(points=boxes,target=target))
    s['tip'] = IK.triangle(boxes[1],frame=0)['points'][1]
    s['base'] = Sampling.capture()
    s['keys'] = Keyframe.list_keys(details=True)
    return h.record('prepare_live',dict(target=target,tip=tip,frames=33,tracks=len(layers)))


def play():
    h.guard()
    FootIK._guard()
    Timeline.set_range(0,32)
    LiveIK.start(h._state['hand'],0,32,timeout=12)
    return Timeline.playback(playing=True,seconds=1.2)


def run(first,last,peer=None,block_size=1):
    h.guard()
    FootIK._guard()
    s = h._state
    spec = s['hand']
    target = spec['args']['target']
    if peer:
        link = s[peer]
        return LiveIK.start(spec,first,last,mode='sequence',apply=True,timeout=60,
                            channel=link['path'],session=link['session'])
    end = [target[0],target[1]+1.5,target[2]]
    move = dict(kind='chain',name='hand',args=dict(points=spec['args']['points']),
                curves=dict(target={first:target,last:end}))
    return LiveIK.start(move,first,last,mode='sequence',block_size=block_size,apply=True,timeout=40)


def channel(peer,first,last,tag=''):
    h.guard()
    FootIK._guard()
    s = h._state
    root = s['folder']/(peer+tag)
    if root.parent.resolve() != s['folder'].resolve():
        raise ValueError('Use a simple suffix')
    joints = [row['name'] for row in s['base']['tracks'].values()]
    info = M.create(root,peer,joints,targets=['hand.target'],first=first,last=last)
    target = s['hand']['args']['target']
    points = [M.convert([target[0],target[1]+.45*(f-first),target[2]],peer=peer)['position']
              for f in range(first,last+1)]
    s[peer] = dict(path=str(root),session=info['session'],targets=points)
    return h.record('channel',s[peer])


def check(first,last,peer=None):
    h.guard()
    s = h._state
    report = LiveIK.status()
    if report['active']:
        raise RuntimeError('Still active')
    if report['state'] != 'completed' or report['accepted'] != last-first+1:
        return h.record('incomplete',report)
    errors = []
    from math import dist
    for f in range(first,last+1):
        expected = s['hand']['args']['target'].copy()
        if peer:
            expected = M.convert(s[peer]['targets'][f-first],peer=peer,inverse=True)['position']
        else:
            expected[1] += 1.5*(f-first)/max(1,last-first)
        errors.append(dist(Pose.get_transform(s['tip'],frame=f)['position'],expected))
    result = dict(state=report['state'],frames=report['accepted'],writes=report['writes'],
                  over_budget=report['over_budget'],max_ms=report['max_ms'],
                  elapsed_ms=report['elapsed_ms'],tip_error=max(errors),protected=report['outside'],
                  keys=Keyframe.list_keys(details=True)==s['keys'],
                  outside=AnimationDiff.check(s['base'],frames=[0,32],position=.001,rotation=.001)['ok'])
    if peer:
        result['peer'] = M.report(s[peer]['path'],s[peer]['session'])
    return h.record('results',result)

def solver(case,first):
    """Use disjoint baked frames for each of the seven solvers."""
    h.guard()
    FootIK._guard()
    boxes = ['arm_Box_l','forearm_Box_l','hand_Box_l','thigh_Box_l','calf_Box_l',
             'foot_Box_l','toe_Box_l','foot_Self0Point_l']
    if h._state['kind']=='ue5':
        boxes[:2] = ['upperarm_Box_l','lowerarm_Box_l']
        boxes[6] = 'ball_Box_l'
    arm,fore,hand,thigh,calf,foot,toe,heel = boxes
    spec = dict(kind=case)
    last = first+1
    a = IK.triangle(arm,frame=first)
    b = IK.triangle(fore,frame=first)
    _,mid,aux = a['positions']
    if case in ('chain','jacobian','pole'):
        args = h._state['hand']['args'].copy()
        x,y,z = args.pop('target')
        if case=='pole':
            args['guide'] = [v+.65*(w-v) for v,w in zip(mid,aux)]
        if case=='jacobian':
            args['points'] = a['points'][:2]+b['points'][1:2]
        spec['curves'] = dict(target={first:[x,y,z],last:[x,y+.35,z]})
    elif case=='frames':
        guide = [x+y for x,y in zip(aux,a['axes'][1])]
        args = dict(triangle=a['points'],guide=guide,follow=[fore,hand])
    elif case=='rotation_limit':
        args = dict(parent=thigh,child=calf,minimum=[-6,-.1,-.1],maximum=[6,.1,.1],follow=[foot,toe])
    elif case in ('point_on_frame','connection'):
        args = IK.bind(heel,toe,frame=first) if case=='point_on_frame' else IK.bind_connection(
            heel,foot,toe,frame=first)
        for f in (first,last):
            t = IK.triangle(toe,frame=f)
            Pose.translate([t['points'][1]],[(.65+.04*(f-first))*v for v in t['axes'][1]],frame=f)
    else:
        raise ValueError('Bad case')
    spec['args'] = args
    h._state['case'] = spec
    return LiveIK.start(spec,first,last,mode='sequence',timeout=15,apply=True)['state']


def verify_solver():
    h.guard()
    FootIK._guard()
    s = h._state
    r = LiveIK.status()
    first,last = r['first'],r['last_frame']
    if r['state']!='completed':
        return h.record('failed',r)
    result = dict(case=s['case']['kind'],frames=r['accepted'],writes=r['writes'],
                  maximum_ms=r['max_ms'],last_driver_error=r['last']['results'][0]['max_driver_error'],
                  keys=Keyframe.list_keys(details=True)==s['keys'],
                  guards=AnimationDiff.check(s['base'],frames=[0,32],position=.001,rotation=.001)['ok'])
    for f in [first,last]:
        current = L._plans(L._prepare(s['case'],first),f)[0]
        result[str(f)] = current['result']['before']
    return h.record('verified_solver',result)

def follow():
    h.guard()
    FootIK._guard()
    state = h._state
    Timeline.set_frame(9)
    initial = state['hand']['args']['target']
    state['goal'] = [initial[0],initial[1]+2,initial[2]]
    LiveIK.start(state['hand'],9,9,mode='follow',apply=True,timeout=120)
    LiveIK.pause()
    preview = LiveIK.update({'hand.target':state['goal']})
    assert preview['within_tolerance'] and not preview['applied']
    return LiveIK.update({'hand.target':state['goal']},apply=True)['status']


def finish_follow():
    h.guard()
    from math import dist
    state = h._state
    r = LiveIK.stop()
    point = Pose.get_transform(state['tip'],frame=9)['position']
    return h.record('follow',dict(writes=r['writes'],evaluations=r['evaluations'],
                                  error=dist(point,state['goal']),state=r['state']))


def disconnect():
    """Publish one solved pose with no receiver. Verify timeout before any second write."""
    h.guard()
    FootIK._guard()
    s = h._state
    path = s['folder']/'silent'
    data = M.create(path,'cascadeur',['hand_l'],first=10,last=11)
    s['untouched'] = Sampling.capture(frames=[11])
    return LiveIK.start(s['hand'],10,11,mode='sequence',channel=path,session=data['session'],
                        apply=True,timeout=2)['state']


def verify_timeout():
    h.guard()
    FootIK._guard()
    r = LiveIK.status()
    return h.record('timeout',dict(state=r['state'],accepted=r['accepted'],writes=r['writes'],
                                   next_unchanged=AnimationDiff.check(h._state['untouched'])['ok']))
