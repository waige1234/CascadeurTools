"""Biped foot planting in rigid support frames. Explicit, range-checked IK edits."""
import math
from . import (Animation, AnimationDiff, Contact as C, IK, IKConstraints as L, Sampling,
               Workflow, _core, _ik_math as g)
from ._ik_math import np

_FOOT = ('ankle','heel','ball','toe','edge')


def _intervals(legs, budget, reserve):
    # Intersect exact vertical slices of both two-bone reach shells.
    ranges = [(-budget,budget)]
    for hip,target,lengths in legs:
        v = hip-target
        horizontal = v[0]**2+v[2]**2
        outer,inner = sum(lengths)-reserve,abs(lengths[0]-lengths[1])+reserve
        if outer<inner or horizontal>outer**2+1e-8:
            raise ValueError('Horizontal target outside leg reach')
        lo = math.sqrt(max(0,inner**2-horizontal))
        hi = math.sqrt(max(0,outer**2-horizontal))
        intervals = [(lo-v[1], hi-v[1]),(-hi-v[1],-lo-v[1])]
        ranges = [(max(x,a),min(y,b)) for x,y in ranges for a,b in intervals
                  if max(x,a)<=min(y,b)+1e-9]
    if not ranges:
        raise ValueError('No shared pelvis height within budget')
    return min((max(a,min(0.,b)) for a,b in ranges),key=abs)


def _lengths(leg):
    result = [g.norm(leg[b]-leg[a]) for a,b in [('hip','knee'),('knee','ankle')]]
    if min(result)<1e-6:
        raise ValueError('Degenerate leg')
    return result


def _bend(leg,target,shift,lengths):
    h,k,a = (leg[x] for x in ('hip','knee','ankle'))
    axis = g.unit(a-h)
    new_axis = g.unit(target-h-shift)
    rot = g.align(axis,new_axis)
    pole = h+shift+rot@(leg['pole']-h)
    bend = g.radial(k-h,axis)
    guide = rot@bend if g.norm(bend)>1e-5 else g.radial(pole-h-shift,new_axis)
    if g.norm(guide)<1e-7:
        raise ValueError('Ambiguous knee direction')
    knee = g.two_bone([h+shift,h+shift+guide,target],lengths,target)[1]
    # LimbDir guides the bend. Its display point is recomputed by the rig.
    return dict(hip=h+shift,knee=knee,ankle=target,side=knee+rot@(leg['side']-k))


def two_leg(legs, *, pelvis_limit=10., reserve=0.):
    """Solve one or two hip/knee/ankle/pole/target rows with one bounded vertical shift."""
    if not isinstance(legs,list) or not 1<=len(legs)<=2:
        raise ValueError('Provide one or two legs')
    rows = []
    for raw in legs:
        leg = {k:g.vector(raw[k]) for k in ('hip','knee','ankle','pole','target')}
        leg['side'] = leg['knee']
        rows.append((leg,_lengths(leg)))
    y = _intervals([(v['hip'],v['target'],lengths) for v,lengths in rows],
                   g.number(pelvis_limit),g.number(reserve))
    result = []
    for v,lengths in rows:
        solved = _bend(v,v['target'],np.array([0.,y,0.]),lengths)
        result.append({k:solved[k].tolist() for k in ('hip','knee','ankle')})
    return dict(pelvis_y=float(y),legs=result)


def _foot_axes(leg):
    z = g.unit(leg['toe']-leg['heel'])
    y = g.unit(g.radial(leg['ankle']-leg['heel'],z))
    x = g.unit(np.cross(y,z))
    return np.column_stack((x,y,np.cross(x,y)))


def _state(model,world,s,i):
    return {k:world[v][i] for k,v in model['roles'][s].items()}


def _reference(model,s):
    return {k:g.vector(model['rest'][v]) for k,v in model['roles'][s].items()}


def _targets(model,frames,world,planes,segments,blend):
    schedule = C._schedule(segments,frames)
    targets, anchors = {}, []
    for seg in sorted(segments,key=lambda v:v['first']):
        s = seg['side']
        start,end = seg['first'],seg['last']
        i = start-frames[0]
        pivot = 'ball' if seg['phase']=='flat' else seg['phase']
        ref = _reference(model,s)
        original = _state(model,world,s,i)
        o,a = planes[s][i]
        # At handoff use the new marker at the previous corrected pose, never
        # the old marker's coordinates. This avoids a heel-to-toe translation jump.
        prev = targets.get((s,start-1))
        if prev is None:
            local = {k:a.T@(p-o) for k,p in original.items()}
        else:
            po,pa = planes[s][i-1]
            local = {k:pa.T@(p-po) for k,p in prev.items()}
        direction = np.array(local['toe']-local['heel'])
        direction[1] = 0
        rest_dir = ref['toe']-ref['heel']
        rest_dir[1] = 0
        yaw = g.twist(np.array([0.,1.,0.]),rest_dir,direction)
        x,z = seg.get('anchor',local[pivot][[0,2]])
        anchor = np.array([x,ref[pivot][1]-model['floor'],z],dtype=float)
        anchored = dict(seg,anchor=[float(x),float(z)])
        anchors.append(anchored)
        for f in range(start,end+1):
            idx = f-frames[0]
            o,a = planes[s][idx]
            current = _state(model,world,s,idx)
            if 'roll' in seg:
                u = (f-start)/max(1,end-start)
                r0,r1 = seg['roll']
                turn = g.rotate(g.unit(np.cross([0.,1.,0.],rest_dir)),math.radians(r0+(r1-r0)*u))
            elif seg['phase']=='flat':
                turn = np.eye(3)
            else:
                # Preserve the sampled rotation about a planted rolling pivot.
                turn = yaw.T@a.T@_foot_axes(current)@_foot_axes(ref).T
            targets[s,f] = {k:o+a@(anchor+yaw@turn@(ref[k]-ref[pivot])) for k in _FOOT}
            # A positive roll over the ball raises the heel while the toes
            # remain planted. Do not rotate the distal segment into the floor.
            if pivot=='ball' and 'roll' in seg and r0+(r1-r0)*u>0:
                targets[s,f]['toe'] = o+a@(anchor+yaw@(ref['toe']-ref[pivot]))
    # Ease the adjacent swing frames without moving a declared contact.
    if blend:
        original = dict(targets)
        for s in ('l','r'):
            for i,f in enumerate(frames):
                if (s,f) in schedule:
                    continue
                offsets = []
                for direction in (-1,1):
                    for d in range(1,blend+1):
                        other = original.get((s,f+direction*d))
                        if other is not None:
                            u = 1-d/(blend+1)
                            offsets.append((u*u*(3-2*u),other,_state(model,world,s,i+direction*d)))
                            break
                if offsets:
                    denom = max(1.,sum(w for w,_,_ in offsets))
                    current = _state(model,world,s,i)
                    targets[s,f] = {k:current[k]+sum(w*(t[k]-p[k]) for w,t,p in offsets)/denom
                                    for k in _FOOT}
    return targets,anchors


def _plan(model,world,targets,f,i,budget,reserve,tolerance,passes):
    legs = {s:_state(model,world,s,i) for s in ('l','r')}
    feet = {s:targets.get((s,f),leg) for s,leg in legs.items()}
    lengths = {s:_lengths(v) for s,v in legs.items()}
    y = _intervals([(v['hip'],feet[s]['ankle'],lengths[s]) for s,v in legs.items()],
                   budget,reserve)
    shift = np.array([0.,y,0.])
    ctx = IK._Pose(f)
    drivers,chains = {},[]
    for s,leg in legs.items():
        refs = model['roles'][s]
        if (s,f) not in targets and abs(y)<1e-8:
            continue
        desired = _bend(leg,feet[s]['ankle'],shift,lengths[s])
        desired.update({k:feet[s][k] for k in _FOOT})
        if abs(y)<1e-8:
            desired.pop('hip')
        for role,position in desired.items():
            drivers[ctx.point(refs[role])] = position
        chains.append(([ctx.point(refs[k]) for k in ('hip','knee','ankle')],lengths[s]))
    if abs(y)>1e-8:
        for key in model['roles']['pelvis'].values():
            drivers[ctx.point(key)] = world[key][i]+shift

    def measure(state):
        return dict(length=max(abs(g.norm(state[a]-state[b])-d) for ids,ds in chains
                               for a,b,d in zip(ids,ids[1:],ds)),
                    placement=max(g.norm(state[k]-p) for k,p in drivers.items()))

    captures = []
    marker = IK._capture_plan.set(captures)
    try:
        result = ctx.finish('foot',drivers,measure,False,tolerance,passes=passes)
    finally:
        IK._capture_plan.reset(marker)
    ctx,drivers,metrics,matched,passes = captures[0]
    return dict(ctx=ctx,drivers=drivers,metrics=metrics,matched=matched,
                passes=passes,result=result,name='feet'),float(y)


def _guard():
    if (L.status()['active'] or L._busy() or Workflow.active() and not Workflow._advancing
            or Animation.additive_layers()['count']):
        raise RuntimeError('Use an idle scene without running constraints or additive layers')
    IK._ready(_core.domain_scene())


def _protected(first,last):
    ds = _core.domain_scene()
    frames = [i for i in range(ds.data_viewer().get_animation_size()) if i<first or i>last]
    if not frames:
        return []
    result = []
    for behaviour,channels in [('Point',['position']),('Joint',['position','rotation','scale'])]:
        bv = ds.behaviour_viewer()
        ids = list(dict.fromkeys(str(bv.get_behaviour_owner(b)) for b in bv.get_behaviours(behaviour)))
        if ids:
            result.append(Sampling.capture(ids,frames=frames,space='global',channels=channels))
    return result


def _predicted(model,frames,targets,local,planes):
    paths = {s:{k:v.copy() for k,v in rows.items()} for s,rows in local.items()}
    for (s,f),target in targets.items():
        i = f-frames[0]
        o,a = planes[s][i]
        for k in C._MARKERS:
            paths[s][k][i] = a.T@(target[k]-o)
            paths[s][k][i,1] -= model['rest'][model['roles'][s][k]][1]-model['floor']
    return paths


def _extra(local,after):
    return max(float(np.max(np.maximum(0,np.minimum(0,p[:,1])-after[s][m][:,1])))
               for s,rows in local.items() for m,p in rows.items())


def _peak(report):
    return max(report['max_height'],report['max_anchor_error'],report['max_penetration'],
               report['max_drift'] or 0.,report['max_handoff'] or 0.)


def solve(model, first, last, segments=None, *, ground=None, detection=None, blend=0,
          pelvis_limit=10., reserve=0., tolerance=0.05, passes=5, insert_keys=False,
          apply=False, details=False):
    """Preview or apply a biped contact solve, then remeasure original anchors, reach and neighbours."""
    C.Timeline._range(first,last)
    if (type(blend)!=int or blend<0 or blend>last-first+1
            or type(passes)!=int or not 1<=passes<=12
            or any(type(v)!=bool for v in (insert_keys,apply,details))):
        raise ValueError('Use a bounded blend frame count and boolean options')
    _guard()
    tol = g.number(tolerance)
    budget = g.number(pelvis_limit)
    reserve = g.number(reserve)
    frames,world,local,planes = C._read(model,first,last,ground)
    if segments is None:
        if detection is not None and (not isinstance(detection,dict) or
                                      set(detection)-{'height','speed','release','minimum'}):
            raise ValueError('Unknown detection setting')
        options = dict(height=.5,speed=.5,release=1.5,minimum=2)
        options.update(detection or {})
        segments = C._detect(frames,local,**options)
    elif detection is not None:
        raise ValueError('Use segments or detection')
    if not isinstance(segments,list):
        raise ValueError('Use a list of intervals')
    if not segments:
        return dict(ok=False,status='unmet',reason='No contacts detected',applied=False)
    targets,anchors = _targets(model,frames,world,planes,segments,blend)
    before = C._measure(frames,local,anchors,10)
    planned = _predicted(model,frames,targets,local,planes)
    predicted = C._measure(frames,planned,anchors,10)
    if _peak(predicted)>tol or _extra(local,planned)>tol:
        return dict(status='unmet',ok=False,applied=False,reason='Contact geometry exceeds tolerance',
                    predicted=predicted,extra_penetration=_extra(local,planned))
    plans,shifts = [],{}
    for i,f in enumerate(frames):
        if not any((s,f) in targets for s in ('l','r')):
            continue
        try:
            plan,y = _plan(model,world,targets,f,i,budget,reserve,tol,passes)
        except ValueError as exc:
            return dict(ok=False,status='unmet',frame=f,applied=False,reason=str(exc))
        plans.append(plan)
        shifts[str(f)] = y
    ds = _core.domain_scene()
    for p in plans:
        p['ctx']._validate_tracks(p['drivers'],insert_keys)
    outside = _protected(first,last) if apply else []
    try:
        result = L._run(ds,plans,apply,insert_keys)
    except Exception as exc:
        if not apply:
            raise
        return dict(ok=False,status='partial',applied=None,error=str(exc),anchors=anchors)
    report = dict(ok=result['within_tolerance'],status=result['status'],applied=result['applied'],anchors=anchors,
                  frames=len(plans),before=before,predicted=predicted,added_keys=result['added_keys'],
                  within_tolerance=result['within_tolerance'],pelvis_y=shifts,
                  max_pelvis_shift=max(map(abs,shifts.values())))
    if details:
        report['results'] = result['results']
    if apply:
        try:
            _,_,actual,_ = C._read(model,first,last,ground)
            after = C._measure(frames,actual,anchors,10)
            errors = [AnimationDiff.check(base,limit=1) for base in outside]
            extra = _extra(local,actual)
        except Exception as exc:
            report.update(ok=False,status='partial',within_tolerance=False,error=str(exc))
            return report
        peak = max((r.get('max_driver_error',0.) for r in result['results']),default=0.)
        ok = (result['within_tolerance'] and all(e['ok'] for e in errors) and extra<=tol and
              _peak(after)<=tol)
        report.update(ok=ok,within_tolerance=ok,after=after,max_driver_error=peak,
                      extra_penetration=extra,outside=errors)
        if not ok:
            report['status'] = 'partial' if result['applied'] else 'unmet'
    return report
