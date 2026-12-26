"""Paced channel writes inside one bounded Cascadeur transaction."""
import math
import time
from . import (Actions, FootIK, IKConstraints as L, LiveIK, LiveLinkPlayback,
               MotionRelay as M, Pose, Sampling, SkinRelay, Timeline, Workflow, _core)

_now = time.perf_counter


def _span(first, last, fps):
    Timeline._range(first,last)
    if type(fps) not in (int,float) or not 1 <= fps <= 60 or last-first+1 > min(120,3*fps):
        raise ValueError('Use 1..60 fps and at most three seconds or 120 frames')


def _guard():
    FootIK._guard()
    if Workflow.active() or LiveLinkPlayback.status()['active']:
        raise RuntimeError('Finish the workflow or playback first')


def _stats(ms):
    if not ms:
        return None
    return dict(mean=sum(ms)/len(ms),p95=sorted(ms)[math.ceil(.95*len(ms))-1],maximum=max(ms))


def _pace(due):
    while True:
        left = due-_now()
        if left <= 0:
            return
        if left > .002:
            time.sleep(min(.005,left-.0015))
        elif left > .0004:
            time.sleep(0)


def _channels(ds, names):
    getter = ds.data_viewer().get_data_value
    ids = []
    for obj in Sampling._objects(ds,names):
        for ch in ('position','rotation'):
            data = Pose._data_id(ds,obj,'Transform','global_'+ch)
            ids.append((ch,data,Pose._is_static(ds,data)))

    def sample(f):
        return [v for ch,d,static in ids for v in Sampling._vector(ch,getter(d) if static else getter(d,f))]
    return sample


def channel(path, peer, joints, first, last, *, reference=0, fps=30, targets=None, mesh=None):
    """Prepare a fresh Windows local skin stream with a matched reference pose."""
    _span(first,last,fps)
    if peer not in ('unreal','blender'):
        raise ValueError('Expected unreal or blender')
    _guard()
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    Pose._frame(reference,ds)
    rows = M._sample(M._names(joints),reference)
    bind = dict(frame=reference,rows=rows)
    if mesh is not None:
        if peer!='blender':
            raise ValueError('Vertex correspondence requires a matched Blender FBX')
        from . import Scene
        obj = Scene.resolve_object(mesh,ds)
        points = _core.csc().domain.calc_skinned_mesh(ds,obj,reference).positions
        if not 0<len(points)<=90000:
            raise ValueError('Use a matched reference mesh with up to 90000 vertices')
        bind['skin'] = [M.convert(list(map(float,p)),peer='blender')['position'] for p in points]
    info = M.create(path,peer,joints,first=first,last=last,fps=fps,targets=targets)
    M._publish(M._root(path)/'bind.json',dict(session=info['session'],**bind))
    return info


def _slots(specs,names):
    args = {s['name']:s['args'] for s in specs}
    slots = {}
    for name in names:
        key,_,attr = name.rpartition('.')
        if attr not in ('target','guide','direction') or key not in args:
            raise ValueError('Expected explicit target slots')
        M._vec(args[key].get(attr))
        slots[name] = args[key],attr
    return slots


def _open(ds,channel,session,first,last,fps,specs):
    root,data,bind = SkinRelay._contract(channel,session)
    if (first,last,fps) != (data['first'],data['last'],data['fps']):
        raise ValueError('Stream range or rate mismatch')
    current = M._sample(data['joints'],bind['frame'])
    def poses(rows):
        return {k:dict(position=v['position'],rotation=v['rotation']) for k,v in rows.items()}
    if (M._schema(current)!=M._schema(bind['rows']) or
            max(M._compare(poses(current),poses(bind['rows']),'cascadeur').values())>.001):
        raise ValueError('Reference or skeleton changed')
    slots = _slots(specs,data['targets'])
    sample = _channels(ds,data['joints'])
    return SkinRelay._Sender(root,data,bind),sample,slots


def _check(rows,ds):
    for p in rows:
        if p['ctx'].ds != ds or not p['result']['within_tolerance']:
            raise ValueError('Unmet IK or changed scene')
        p['ctx']._validate_tracks(p['drivers'],False)
    return [set(p['drivers']) for p in rows]


def stream(constraints, first, last, *, fps=30, reference=None, channel=None, session=None,
           apply=False):
    """Write, evaluate and read keyed poses on a paced clock in one blocking edit. Opt in to apply."""
    _span(first,last,fps)
    if type(apply) is not bool or (channel is None)!=(session is None):
        raise ValueError('Use boolean apply and a channel/session pair')
    _guard()
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    ref = first if reference is None else Pose._frame(reference,ds)
    specs = L._prepare(constraints,ref)
    Actions._ik_unique_frames(ds.behaviour_viewer(),[])
    frames = range(first,last+1)
    expected = [_check(L._plans(specs,f),ds) for f in frames]
    if not apply:
        return dict(state='preview',frames=len(frames),writes=0)
    layout = L._layout(ds)
    outside = LiveIK._outside(ds,first,last)
    _guard()
    if _core.domain_scene()!=ds:
        raise ValueError('Scene changed')
    peer = None
    if channel is not None:
        peer,sample,slots = _open(ds,channel,session,first,last,fps,specs)
    rows,ack,times,cost,slips,packets = [],[],[],[],[],[]
    report = dict(state='running',first=first,last=last,fps=fps,writes=0,accepted=0)

    def write(model,update,su):
        editor = model.data_editor()
        start = _now()
        try:
            for i,f in enumerate(frames):
                due = start+i/fps
                before = _now()
                if before-start>3.25 or before-due>.2:
                    raise TimeoutError('Schedule overrun')
                if peer:
                    for name,value in peer.goals(i+1).items():
                        args,attr = slots[name]
                        args[attr] = value
                plans = L._plans(specs,f)
                if _check(plans,ds)!=expected[i]:
                    raise ValueError('IK drivers changed')
                L._bind_values(plans)
                prepared = _now()
                # Stage only this frame. Hold the native write to a fixed phase.
                _pace(due+.30/fps)
                writing = _now()
                L._write_plans(ds,editor,su,plans)
                report.update(writes=i+1,last_written=f)
                rows.extend(plans)
                if not all(L._residual(p)[0] for p in plans):
                    raise ValueError('Native evaluation failed tolerance')
                stamp = _now()
                times.append(stamp)
                cost.append(((stamp-writing)+(prepared-before))*1000)
                if peer:
                    packet = sample(f)
                    ack.append(peer.send(i+1,packet))
                    packets.append(packet)
                slips.append((_now()-due)*1000)
                report['accepted'] += 1
        except Exception as exc:
            report.update(state='partial',error=type(exc).__name__+': '+str(exc)[:250],
                          inspect_frame=f)
    start_edit = _now()
    try:
        _core.edit('Paced IK stream',write,ds)
    finally:
        if peer:
            peer.close()
    elapsed = (_now()-start_edit)*1000
    intervals = [(b-a)*1000 for a,b in zip(times,times[1:])]
    check = [L._residual(p) for p in rows]
    protected = LiveIK._verify_outside(outside) if outside else None
    if peer:
        names = peer.data['joints']
        peak = 0.
        for f,packet in zip(frames,packets):
            diff = M._compare(SkinRelay._pose(packet,names,'cascadeur'),
                              SkinRelay._pose(sample(f),names,'cascadeur'),'cascadeur')
            peak = max(peak,*diff.values())
        report['post_commit_peak'] = peak
    report['keys_preserved'] = L._layout(ds)==layout
    ok = (report['accepted']==len(frames) and all(v[0] for v in check)
          and report.get('post_commit_peak',0)<=.001 and report['keys_preserved']
          and (not protected or protected['ok']))
    report.update(state='completed' if ok else 'partial',edit_ms=elapsed,
                  interval_ms=_stats(intervals),solve_write_read_ms=_stats(cost),
                  deadline_ms=_stats(slips),misses=sum(v>1000/fps for v in slips),
                  measured_fps=(len(times)-1)/(times[-1]-times[0]) if intervals else None,
                  ack_ms=_stats(ack),outside=protected,
                  max_driver_error=max((v[2] for v in check),default=None))
    return report
