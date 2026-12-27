"""Continuous IK with a read-only preview and a paced, ordered single-pass clock."""
import copy
import math
import time
import uuid
from . import (Actions, AnimationDiff, FootIK, IKConstraints as L, MotionRelay as M,
               Pose, Sampling, Scene, Timeline, Workflow, LiveLinkPlayback, _core)


def _clock():
    return time.perf_counter()


def _end(run, state):
    report = run['report']
    report['elapsed_ms'] = round((_clock()-run['started'])*1000, 3)
    report['paused'] = False
    if run.get('transaction_samples'):
        from .FastIK import _stats
        samples = run['transaction_samples']
        report['transaction_ms'] = {k:_stats([item[k] for item in samples]) for k in samples[0]}
    L._close(state)


def _due(run):
    now = _clock()
    if now >= run['deadline']:
        _end(run,'timeout')
        return False
    if now < run['next_due']:
        return False
    return True


def _relay(path, session, first, last, fps, specs):
    root, data = M._contract(path, session, first)
    if (data['first'],data['last'],data['fps']) != (first,last,fps):
        raise ValueError('Channel frame range and rate must match')
    if (root/'source.json').exists() or any(next(root.glob(k+'-*.json'),None) for k in ('pose','ack')):
        raise ValueError('Use a fresh channel. Never replay an existing pose')
    by_name = {s['name']:s for s in specs}
    for key in data['targets']:
        name,_,field = key.rpartition('.')
        if name not in by_name or field not in by_name[name]['args'] or isinstance(
                by_name[name]['args'][field],str):
            raise ValueError('External slots require an explicit initial vector in args')
    return root, data, M._schema(M._sample(data['joints'],first))


def _inputs(run,f):
    if not run['link']:
        return run['specs'],None
    root,data,_ = run['link']
    if M.info(root) != data or M._read(root/'source.json') != run['claim']:
        raise ValueError('Channel contract changed')
    if not data['targets']:
        return run['specs'],None
    if not M._file(root,'target',f).exists():
        return None,None
    target = M._get(root,data,'target',f)
    if set(target['targets']) != set(data['targets']):
        raise ValueError('Unexpected IK targets')
    specs = copy.deepcopy(run['specs'])
    names = {s['name']:s for s in specs}
    for k,v in target['targets'].items():
        name,_,field = k.rpartition('.')
        names[name]['args'][field] = M._vec(v)
    return specs,target


def _finish_frame(run,f):
    r = run['report']
    r['accepted'] += 1
    r['last_accepted'] = f
    run['pending'] = None
    if f == r['last_frame']:
        if run.get('outside'):
            r['outside'] = _verify_outside(run['outside'])
            if not r['outside']['ok']:
                _end(run,'partial')
                return
        _end(run,'completed')
    else:
        run['cursor'] += 1
        r['state'] = 'advancing'


def _outside(ds,first,last,changed=None):
    edited = range(first,last+1) if changed is None else changed
    frames = [f for f in range(ds.data_viewer().get_animation_size()) if f not in edited]
    if not frames:
        return []
    bv = ds.behaviour_viewer()
    points = [str(bv.get_behaviour_owner(b)) for b in bv.get_behaviours('Point')]
    result = []
    if not points or bv.get_behaviours('Joint'):
        result.append(Sampling.capture(frames=frames,channels=['position','rotation','scale']))
    if points:
        result.append(Sampling.capture(points,frames=frames,space='global',channels=['position']))
    return result


def _verify_outside(samples):
    peaks = {}
    failures = set()
    for sample in samples:
        check = AnimationDiff.check(sample,position=.001,rotation=.001,scale=.00001,limit=8)
        for k,v in check['metrics'].items():
            peaks[k] = max(peaks.get(k,0),v['max'])
        failures.update(check['frames_over'])
    return dict(ok=not failures,frames=len(samples[0]['frames']),maximum=peaks,
                examples=sorted(failures)[:8])


def _same_input(a,b):
    return len(a)==len(b) and a[:1]==b[:1] and all(abs(x-y)<=.0001 for x,y in zip(a[1:],b[1:]))


def _positions(ds,watch,frames):
    """Resolve once per snapshot. Never retain native channels across edits."""
    lookup = {str(o):o for o in ds.model_viewer().get_objects()}
    dv = ds.data_viewer()
    data = [Pose._data_id(ds,lookup[k],'Transform','global_position') for k in watch]
    static = [Pose._is_static(ds,d) for d in data]
    result = {}
    for f in frames:
        row = [f]
        for d,fixed in zip(data,static):
            value = dv.get_data_value(d) if fixed else dv.get_data_value(d,f)
            row.extend(value.reshape(3).tolist())
        if not all(map(math.isfinite,row)):
            raise ValueError('Non-finite controller position')
        result[f] = tuple(row)
    return result


def _refresh(run,after):
    """Only accept bounded, synchronous native movement of future drivers."""
    baseline = run['baseline']
    changes = {}
    peak = 0.
    for f,new in after.items():
        old = run['original'][f]
        if baseline[f]==new:
            continue
        if len(new)!=len(old) or new[0]!=f or len(new)%3!=1:
            raise ValueError('Changed point signature')
        for i in range(1,len(old),3):
            error = math.dist(new[i:i+3],old[i:i+3])
            if not error<=run['drift_limit']:
                raise ValueError('Native edit moved a future controller outside tolerance at frame '+str(f))
            peak = max(peak,error)
        changes[f] = new
    baseline.update(changes)
    r = run['report']
    r['native_adjustments'] += len(changes)
    r['peak_adjustment'] = max(r['peak_adjustment'],peak)


def _solve(run,specs,f,preview):
    ds,r = run['ds'],run['report']
    if f in run['cache']:
        return run['cache'].pop(f)
    last = min(f+r['block_size']-1,r['last_frame'])
    plans = []
    for i in range(f,last+1):
        if i>f and not _same_input(L._signature(ds,run['watch'],i),run['baseline'][i]):
            raise ValueError('Input changed before block solve')
        rows = L._plans(specs,i)
        if L._watch(rows,specs) != run['watch']:
            raise ValueError('IK topology changed')
        plans.extend(rows)
    if _clock() >= run['deadline']:
        raise TimeoutError('Deadline exceeded before commit')
    # On the full rig other controllers can push a point outside tolerance.
    # Reassert the same targets inside this edit only when the residual requires it.
    if not preview and r.get('mode')=='sequence' and not run.get('link') and r['block_size']==1:
        for plan in plans:
            if plan['result']['kind']=='chain':
                plan['passes'] = max(3,plan['passes'])
    future = range(f+1,r['last_frame']+1)
    track_drift = not preview and run.get('drift_limit') is not None and bool(future)
    if track_drift:
        before = _positions(ds,run['watch'],future)
        if any(run['baseline'][i]!=sig for i,sig in before.items()):
            raise ValueError('Future input changed outside the current transaction')
        if _clock() >= run['deadline']:
            raise TimeoutError('Deadline exceeded while checking future inputs')
    result = L._run(ds,plans,not preview,False)
    if result['applied'] and plans and 'transaction_ms' in plans[0]:
        run.setdefault('transaction_samples',[]).append(plans[0]['transaction_ms'])
        if any(p.get('used',0)>1 for p in plans):
            r['corrected_transactions'] = r.get('corrected_transactions',0)+1
    r['transactions'] += int(result['applied'])
    if result['applied']:
        r['last_written_block'] = [f,last]
        if track_drift:
            _refresh(run,_positions(ds,run['watch'],future))
    if last==f or not result['within_tolerance']:
        return result
    for i in range(f,last+1):
        run['baseline'][i] = L._signature(ds,run['watch'],i)
        run['cache'][i] = dict(result,frames=[i],results=[v for v in result['results'] if v['frame']==i],
                               applied=result['applied'] and i==f,block=[f,last])
    return run['cache'].pop(f)


def _confirm(run):
    root,data,_ = run['link']
    f, digest = run['pending']
    if M._read(root/'source.json') != run['claim']:
        raise ValueError('Lost channel ownership')
    if not M._file(root,'ack',f).exists():
        return
    ack = M._receipt(root,data,f)
    if digest != ack['pose'] or M.info(root) != data:
        raise ValueError('Acknowledged a different pose')
    item = M.receive(root,data['session'],f)
    rows = M._sample(data['joints'],f)
    if M._schema(rows) != item['schema']:
        raise ValueError('Hierarchy changed before receipt')
    values = {k:M.convert(v['position'],v['rotation'],peer=data['peer']) for k,v in rows.items()}
    if max(M._compare(item['values'],values,data['peer']).values()) > .001:
        raise ValueError('Source motion changed while waiting for receipt')
    r = run['report']
    r['max_ack_ms'] = max(r['max_ack_ms'],ack['elapsed_ms'])
    _finish_frame(run,f)


def _wait_release(run,busy):
    if run['report']['mode']!='follow':
        return False
    if busy=='dragging':
        run['drag_preview'] = True
        run.pop('release',None)
        run.pop('released_at',None)
    elif run.get('drag_preview'):
        if 'release' not in run:
            import events
            ticket = run['release'] = [False]
            def idle():
                ticket[0] = True
                if run is L._active and run.get('release') is ticket:
                    run['next_due'] = 0
                    _tick(run)
            events.scene_idle_manager.execute_when_idle(idle)
        if not run['release'][0]:
            run['report']['state'] = 'waiting_for_idle'
            return True
        run.pop('release')
        run.pop('drag_preview')
        run['seen'] = None
    return False


def _tick(run):
    if run is not L._active or run['running']:
        return
    run['running'] = True
    r = run['report']
    try:
        if run.get('drag_preview') and 'release' not in run and not run['paused']:
            if not L._busy():
                run['next_due'] = 0
        if not _due(run) or run['paused']:
            return
        view,ds = _core.view_scene(),_core.domain_scene()
        if (view != run['view'] or ds != run['ds'] or Scene.current()['path'] != run['path']
                or ds.data_viewer().get_animation_size() != run['size']):
            _end(run,'scene_changed')
            return
        r['ticks'] += 1
        busy = L._busy()
        if Workflow.active() or LiveLinkPlayback.status()['active']:
            raise RuntimeError('Competing workflow or preview')
        if busy and busy!='dragging' and r['mode']=='follow':
            r['state'] = busy
            return
        # The native manipulator owns the edit until mouse release. Give follow
        # sessions live residuals as well, then force an idle evaluation.
        drag_preview = r['mode']=='follow' and busy=='dragging'
        preview = r['mode'] == 'preview' or drag_preview
        # Let the manipulator finish the release event and one UI refresh.
        if r['mode']=='follow' and not busy and run.get('drag_preview') and 'release' not in run:
            detected = run.setdefault('released_at',_clock())
            if _clock()-detected < .035:
                r['state'] = 'releasing'
                return
        released = (r['mode']=='follow' and not busy and run.get('drag_preview')
                    and 'release' not in run)
        if released:
            run.pop('drag_preview')
            run['seen'] = None
        elif _wait_release(run,busy):
            return
        if busy and not (preview and busy in ('dragging','playing')):
            r['state'] = busy
            return
        if run['pending']:
            r['state'] = 'awaiting_ack'
            _confirm(run)
            return
        sequence = r['mode']=='sequence'
        f = run['cursor'] if sequence else ds.get_current_frame()
        if not r['first'] <= f <= r['last_frame']:
            r['state'] = 'outside'
            return
        specs,target = _inputs(run,f)
        if specs is None:
            r['state'] = 'awaiting_target'
            return
        sig = L._signature(ds,run['watch'],f)
        if sequence:
            if run['seen'] and L._signature(ds,run['watch'],run['seen'][0]) != run['seen']:
                raise ValueError('Previously solved frame changed or undone')
            if sig != run['baseline'][f] and (r['block_size']==1 or not _same_input(sig,run['baseline'][f])):
                raise ValueError('Input changed before frame '+str(f))
            if run['link']:
                root,data,schema = run['link']
                if (M._file(root,'pose',f).exists() or M._file(root,'ack',f).exists()
                        or M._schema(M._sample(data['joints'],f)) != schema):
                    raise ValueError('Peer frame or hierarchy conflict')
            if Timeline.set_frame(f)['frame'] != f:
                raise RuntimeError('Timeline refused the frame')
            if (run is not L._active or L._busy() or ds != _core.domain_scene()
                    or _clock() >= run['deadline']):
                raise RuntimeError('Scene or activity changed during seek')
        elif sig == run['seen']:
            r['state'] = 'watching'
            return
        elif not preview and run['undo'] and all(abs(a-b)<=1e-6 for a,b in zip(sig,run['undo'])):
            run['paused'] = True
            r['state'] = 'undo_or_revert'
            return
        started = _clock()
        try:
            result = _solve(run,specs,f,preview)
        except _core.EditOccupied:
            if not released:
                raise
            run['drag_preview'] = True
            r['refused_before_write'] = r.get('refused_before_write',0)+1
            _wait_release(run,None)
            return
        if run is not L._active:
            return
        elapsed = (_clock()-started)*1000
        r.update(last=result, last_ms=round(elapsed,3), max_ms=max(r['max_ms'],round(elapsed,3)))
        r['evaluations'] += 1
        r['writes'] += int(result['applied'])
        if not preview and 'released_at' in run:
            released = run.pop('released_at')
            r.update(detected_to_start_ms=(started-released)*1000,
                     detected_to_readback_ms=(_clock()-released)*1000)
        if result['applied']:
            r['last_write_clock'] = _clock()
        if elapsed > 1000/r['fps']:
            r['over_budget'] += 1
        if busy:
            r[busy+'_samples'] += 1
        seen = L._signature(ds,run['watch'],f)
        if not sequence and run['seen']:
            previous = run['seen'][0]
            if previous > f and previous-f > (r['last_frame']-r['first'])/2:
                r['wraps'] += 1
            else:
                r['skipped'] += max(0,abs(f-previous)-1)
        due = started+1/r['fps']
        if sequence and not run['link']:
            # Pace local transactions from the initial clock, including single keys.
            origin = run.setdefault('origin',started)
            due = origin+(f-r['first']+1)/r['fps']
            if _clock()>due:
                r['late_frames'] = r.get('late_frames',0)+1
            if result['applied']:
                r['last_commit_ms'] = round(elapsed,3)
        run.update(seen=seen,undo=sig if result['applied'] else None,next_due=due)
        if not result['within_tolerance'] and not preview:
            _end(run,result['status'])
            return
        r['state'] = 'watching'
        if sequence:
            if run['link']:
                root,data,schema = run['link']
                rows = M._sample(data['joints'],f)
                if M._schema(rows) != schema:
                    raise ValueError('Joint hierarchy changed')
                pose = M._emit(root,data,f,rows,target)
                run['pending'] = f,M._digest(pose)
                r['state'] = 'awaiting_ack'
            else:
                _finish_frame(run,f)
    except Exception as exc:
        if run is L._active:
            r['error'] = type(exc).__name__+': '+str(exc)[:350]
            _end(run,'error')
    finally:
        if run is L._active:
            run['running'] = False


def driven_layers(constraints, *, reference=None):
    """List only the writable driver layers for an IK plan at one existing frame, without editing."""
    FootIK._guard()
    ds = _core.domain_scene()
    frame = Pose._frame(ds.get_current_frame() if reference is None else reference,ds)
    plans = L._plans(L._prepare(constraints,frame),frame)
    ids = {str(layer) for p in plans for layer in p['ctx']._validate_tracks(p['drivers'],True)}
    rows = [row for row in Timeline.layers() if row['kind']=='layer' and row['id'] in ids]
    if not ids or len(rows)!=len(ids):
        raise ValueError('Missing IK driver layers')
    return dict(reference=frame,layer_ids=[row['id'] for row in rows],
                layers=[dict(id=row['id'],name=row['name'],keys=len(row['keys'])) for row in rows],
                within_tolerance=all(p['result']['within_tolerance'] for p in plans))


def start(constraints, first, last, *, mode='preview', fps=30, timeout=60, reference=None,
          channel=None, session=None, block_size=1, apply=False):
    """Start read-only live preview, idle follow or an ordered keyed sequence with optional peer."""
    if (mode not in ('preview','follow','sequence') or type(apply) is not bool
            or apply != (mode!='preview')):
        raise ValueError('Preview is read-only. Follow and sequence require apply=True')
    if (type(fps) not in (int,float) or not 1<=fps<=60 or type(timeout) not in (int,float)
            or not 1<=timeout<=3600 or (channel is None)!=(session is None)
            or channel is not None and mode!='sequence'):
        raise ValueError('Use 1..60 fps, 1..3600 seconds and a sequence channel/session pair')
    Timeline._range(first,last)
    if last-first >= 10000:
        raise ValueError('Split into at most 10000 frames per sequence')
    if (type(block_size) is not int or not 1<=block_size<=64 or
            block_size>1 and (mode!='sequence' or channel is not None)):
        raise ValueError('Blocks of 2..64 frames are only for local sequences')
    FootIK._guard()
    if Workflow.active() or LiveLinkPlayback.status()['active']:
        raise RuntimeError('Finish the active workflow or preview first')
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    ref = first if reference is None else Pose._frame(reference,ds)
    specs = L._prepare(constraints,ref)
    plans = L._plans(specs,first)
    watch = L._watch(plans,specs)
    if apply:
        Actions._ik_unique_frames(ds.behaviour_viewer(),[])
        for plan in plans:
            if not plan['result']['within_tolerance']:
                raise ValueError('Unmet initial IK')
            ids = plan['ctx']._validate_tracks(plan['drivers'],False)
            layout = L._layout(ds)
            if any(not set(range(first,last+1)) <= layout[str(i)] for i in ids):
                raise ValueError('Bake the driven tracks first')
    drift_limit = None
    if (mode=='sequence' and block_size==1 and channel is None and len(plans)==1
            and plans[0]['result']['kind']=='chain' and len(watch)*(last-first+1)<=4096
            and not any(isinstance(specs[0]['args'].get(k),str) for k in ('target','guide','direction'))):
        drift_limit = min(.001,plans[0]['result']['tolerance'])
    baseline = (_positions(ds,watch,range(first,last+1)) if mode=='sequence' else {})
    outside = _outside(ds,first,last) if mode=='sequence' else []
    link = _relay(channel,session,first,last,fps,specs) if channel is not None else None
    claim = None
    if link:
        claim = dict(session=session, nonce=uuid.uuid4().hex)
        M._publish(link[0]/'source.json',claim)
    started = _clock()
    interval = 5 if mode=='follow' else max(8,min(25,int(500/fps)))
    if mode=='sequence' and channel is None:
        interval = 4
    report = dict(active=True,state='armed',mode=mode,first=first,last_frame=last,reference=ref,
                  fps=fps,interval_ms=interval,insert_keys=False,timeout=timeout,
                  session=session, names=[s['name'] for s in specs],ticks=0,evaluations=0,
                  writes=0,accepted=0,last_accepted=None,over_budget=0,skipped=0,wraps=0,last=None,
                  transactions=0,block_size=block_size,last_written_block=None,outside=None,
                  native_adjustments=0,peak_adjustment=0.,corrected_transactions=0,
                  dragging_samples=0,playing_samples=0,max_ms=0.,max_ack_ms=0.)
    run = dict(tick=_tick,report=report,ds=ds,view=_core.view_scene(),specs=specs,
                       watch=watch,seen=None,undo=None,subscriptions=[],pending=None,
                       running=False,paused=False,path=Scene.current()['path'],cursor=first,
                       baseline=baseline,original=baseline.copy(),cache={},outside=outside,
                       claim=claim,drift_limit=drift_limit,
                       size=ds.data_viewer().get_animation_size(),
                       started=started,next_due=started,deadline=started+timeout,link=link)
    L._arm(run,interval)
    if mode=='follow' or mode=='sequence' and channel is None:
        from PySide6.QtCore import Qt
        run['timer'].setTimerType(Qt.TimerType.PreciseTimer)
    return status()


def _owned():
    if L._active is None or L._active.get('tick') is not _tick:
        raise RuntimeError('No active LiveIK session')
    return L._active


def status():
    """Return the shared IK timer state, last measured residuals and deadline statistics."""
    return L.status()


def update(targets, *, apply=False):
    """Preview or replace named world targets in a live preview/follow session without rearming."""
    run = _owned()
    r = run['report']
    if (type(apply) is not bool or r['mode']=='sequence' or L._busy()
            or run['running'] or _core.view_scene()!=run['view'] or _clock()>=run['deadline']):
        raise RuntimeError('Use an idle live preview or follow session')
    if not isinstance(targets,dict) or not targets:
        raise ValueError('Supply name.target, name.guide or name.direction vectors')
    f = Timeline.current_frame()
    if not r['first'] <= f <= r['last_frame']:
        raise ValueError('Current frame outside live range')
    specs = copy.deepcopy(run['specs'])
    names = {s['name']:s for s in specs}
    for name,point in targets.items():
        key,_,field = name.rpartition('.')
        if (key not in names or field not in ('target','guide','direction')
                or field not in names[key]['args'] or isinstance(names[key]['args'][field],str)):
            raise ValueError('Only explicit vector goals can be updated')
        names[key]['args'][field] = M._vec(point)
    plans = L._plans(specs,f)
    result = L._run(run['ds'],plans,False,False)
    if apply and result['within_tolerance']:
        run.update(specs=specs,seen=None,undo=None)
        result['status'] = 'queued'
    return result


def pause():
    """Suspend this live session without resetting its timeout."""
    _owned()
    return L.pause()


def resume():
    """Resume on the original idle page without skipping pending frames or acknowledgments."""
    run = _owned()
    if not run['paused'] or L._busy() or _core.view_scene()!=run['view'] or _clock()>=run['deadline']:
        raise RuntimeError('Expected an idle, paused and unexpired live session')
    run.update(paused=False,undo=None)
    if 'origin' in run:
        run['origin'] = _clock()-run['report']['accepted']/run['report']['fps']
    if run['report']['mode']!='sequence':
        run['seen'] = None
    run['report']['state'] = 'armed'
    return status()


def stop():
    """Remove the LiveIK timer and subscriptions. Leave already applied animation intact."""
    if L._active is not None:
        _end(_owned(),'stopped')
    return status()
