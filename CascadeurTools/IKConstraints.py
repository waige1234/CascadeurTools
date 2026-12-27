"""Persistent GUI-thread IK and range baking on ordinary keyed Cascadeur controls."""
import bisect
import copy
import inspect
import time
from . import IK, Actions, Jobs, Keyframe, Pose, Skeleton, Timeline, Viewport, _core, _host
from . import _ik_math as g


_KINDS = ('chain','frames','jacobian','point_on_frame','pole','rotation_limit','connection')
_VECTORS = ('target','guide','direction','local_position','parent_local','child_local','minimum','maximum')
_active = None
_last = {'active':False,'state':'stopped'}


def _vector_curve(keys):
    if not isinstance(keys,dict) or not keys:
        raise ValueError('A curve requires frame to XYZ pairs')
    result = {}
    for k,v in keys.items():
        if isinstance(k,str) and k.isdecimal():
            k=int(k)
        Timeline._frame(k)
        if k in result:
            raise ValueError('Repeated curve frame')
        result[k]=g.vector(v)
    return sorted(result),result


def _sample(curve,f):
    keys,values=curve
    i=bisect.bisect_right(keys,f)
    if not i or i==len(keys):
        return values[keys[0 if not i else -1]].tolist()
    a,b=keys[i-1:i+1]
    return (values[a]+(values[b]-values[a])*((f-a)/(b-a))).tolist()


def _preview(spec,frame):
    args={**spec['args'],**{k:_sample(v,frame) for k,v in spec['curves'].items()}}
    captured=[]
    token=IK._capture_plan.set(captured)
    try:
        result=getattr(IK,spec['kind'])(frame=frame,**args)
    finally:
        IK._capture_plan.reset(token)
    ctx,drivers,metrics,matched,passes=captured[0]
    return dict(name=spec['name'],result=result,ctx=ctx,drivers=drivers,metrics=metrics,
                matched=matched,passes=passes)


def _prepare(constraints,reference):
    if isinstance(constraints,dict):
        constraints=[constraints]
    if not isinstance(constraints,(list,tuple)) or not constraints:
        raise ValueError('Use a constraint or a nonempty list of constraints')
    ds=_core.domain_scene()
    resolved={}
    def resolve(value):
        if isinstance(value,(list,tuple)):
            return [resolve(x) for x in value]
        if not isinstance(value,str):
            raise ValueError('Use object UUIDs or unique names')
        if value not in resolved:
            resolved[value]=str(Skeleton.resolve(value,ds))
        return resolved[value]
    specs=[]
    names=set()
    for raw in constraints:
        if (not isinstance(raw,dict) or set(raw)-{'kind','name','args','curves'}
                or raw.get('kind') not in _KINDS):
            raise ValueError('Expected kind, args and optional curves, name')
        kind=raw['kind']
        name=raw.get('name',kind)
        if not isinstance(name,str) or not name.strip() or name in names:
            raise ValueError('Constraint names must be unique nonempty strings')
        names.add(name)
        args=copy.deepcopy(raw.get('args',{}))
        curves=raw.get('curves',{})
        if (not isinstance(args,dict) or set(args)&{'frame','apply'} or not isinstance(curves,dict)
                or set(curves)-set(_VECTORS) or set(args)&set(curves)):
            raise ValueError('Use disjoint solver args and vector curves, without frame or apply')
        for k in ('points','triangle','parent','child','point','follow'):
            if args.get(k) is not None:
                args[k]=resolve(args[k])
        for k in ('target','direction','guide'):
            if isinstance(args.get(k),str):
                args[k]=resolve(args[k])
        spec=dict(kind=kind,name=name,args=args,curves={k:_vector_curve(v) for k,v in curves.items()})
        inspect.signature(getattr(IK,kind)).bind(**args,**{k:None for k in curves})
        if kind in ('chain','jacobian','pole') and args.get('lengths') is None:
            ctx=IK._Pose(reference)
            ids=ctx.path(args['points'])
            args['lengths']=[g.norm(ctx.initial[a]-ctx.initial[b]) for a,b in zip(ids,ids[1:])]
        if kind=='frames' and args.get('geometry') is None:
            args['geometry']=IK.triangle(args['triangle'],frame=reference)['geometry']
        specs.append(spec)
    return specs


def _plans(specs,frame):
    plans=[_preview(s,frame) for s in specs]
    owned=set()
    for plan in plans:
        if owned.intersection(plan['drivers']):
            raise ValueError('Overlapping IK drivers at frame '+str(frame))
        owned.update(plan['drivers'])
    for spec in specs:
        for key in ('target','guide','direction'):
            v=spec['args'].get(key)
            if isinstance(v,str) and v in {str(o) for o in owned}:
                raise ValueError('An animated guide must be independent of the driven controls')
    return plans


def _residual(plan):
    ctx=plan['ctx']
    state={o:ctx._read(o) for o in ctx.data}
    observed=plan['metrics'](state)
    drift=max(g.norm(state[o]-v) for o,v in plan['drivers'].items())
    ok=plan['matched'](observed) and drift<=plan['result']['tolerance']
    return ok,observed,drift


def _row(plan,actual=False):
    r=plan['result']
    out=dict(name=plan['name'],kind=r['kind'],frame=r['frame'],before=r['before'],
             planned=r['planned'],clamped=r['details'].get('clamped',False),
             tolerance=r['tolerance'],angle_tolerance=r['angle_tolerance'],
             within_tolerance=r['within_tolerance'])
    if 'requested' in r['details']:
        out['goal']={k:r['details'][k] for k in ('requested','target','unreachable_distance')}
    if actual:
        ok,values,error=_residual(plan)
        out.update(observed=values,max_driver_error=error,within_tolerance=ok,passes=plan.get('used',0))
    else:
        out.update(drivers=r['drivers'])
    return out


def _layout(ds):
    lv=ds.layers_viewer()
    return {str(i):set(lv.layer(i).key_frame_indices()) for i in lv.all_layer_ids()}


def _bind_values(work):
    for p in work:
        ctx=p['ctx']
        p['values']={ctx.data[o]:Pose._vector(v) for o,v in p['drivers'].items()}
        if len(p['values'])!=len(p['drivers']):
            raise ValueError('Duplicate position channel')


def _write_plans(ds,editor,su,work):
    for p in work:
        f=p['ctx'].frame
        values=p['values']
        for iteration in range(p['passes']):
            for data,value in values.items():
                Pose._write_value(ds,editor,data,f,value.copy())
            su.run_update(set(values),f)
            p['used']=iteration+1
            if p['passes']==1 or _residual(p)[0]:
                break


def _commit(ds,plans,insert_keys):
    """Preflight tracks and sample missing keys before the first native write."""
    mode = _active['report'].get('mode') if _active else None
    if (_active and _active.get('running') and
            (mode in ('follow','drag') or (mode=='sequence' and not _active.get('link')))):
        dialog,physics=_host._ik_ui()
        busy = _busy()
        own_drag = (_active['report'].get('mode')=='drag' and _active.get('held')
                    and busy=='dragging' and not _active.get('cancel'))
        if (dialog or physics or (busy and not own_drag) or ds!=_core.domain_scene()
                or Actions.ik_settings()['ExperimentalIkSolve']):
            raise RuntimeError('Scene is not ready for interactive IK')
    else:
        IK._ready(ds)
    Actions._ik_unique_frames(ds.behaviour_viewer(),[])
    lv=ds.layers_viewer()
    layout=_layout(ds)
    missing={}
    work=[]
    for p in plans:
        ctx=p['ctx']
        if ctx.ds!=ds or not p['result']['within_tolerance']:
            raise ValueError('Scene changed or IK plan outside tolerance')
        f=ctx.frame
        for i in ctx._validate_tracks(p['drivers'],insert_keys):
            if not lv.layer(i).is_key(f):
                missing.setdefault(i,set()).add(f)
                layout[str(i)].add(f)
        if not _residual(p)[0]:
            work.append(p)
    added={str(i):sorted(frames) for i,frames in missing.items()}
    if not work and not added:
        return False,added
    samples=[]
    for i,frames in missing.items():
        for data in Keyframe._animated_data_ids(ds,[i]):
            for f in frames:
                samples.append((data,f,Keyframe._snapshot_value(ds.data_viewer().get_data_value(data,f))))
    _bind_values(work)
    clock = time.perf_counter
    def write(model,update,su):
        entered = clock()
        editor=model.data_editor()
        opened = clock()
        for i,frames in missing.items():
            for f in sorted(frames):
                model.layers_editor().set_fixed_interpolation_or_key_if_need(i,f,True)
        for data,f,value in samples:
            editor.set_data_value(data,f,value)
        _write_plans(ds,editor,su,work)
        return entered,opened,clock()
    before = clock()
    entered,opened,written = _core.edit('IK constraints',write,ds)
    done = clock()
    plans[0]['transaction_ms'] = dict(enter=(entered-before)*1000,editor=(opened-entered)*1000,
                                      update=(written-opened)*1000,finish=(done-written)*1000,
                                      total=(done-before)*1000)
    if _layout(ds)!=layout:
        raise _core.CascadeurError('IK changed the expected key layout. Inspect or undo the edit')
    return True,added


def _run(ds,plans,apply,insert_keys):
    ready=all(p['result']['within_tolerance'] for p in plans)
    written=False
    added={}
    if not apply or not ready:
        rows=[_row(p) for p in plans]
        state='preview' if not apply else 'unmet'
    else:
        written,added=_commit(ds,plans,insert_keys)
        try:
            rows=[_row(p,True) for p in plans]
        except Exception as exc:
            raise _core.CascadeurError('IK readback failure. Inspect the scene before continuing') from exc
        ready=all(r['within_tolerance'] for r in rows)
        state=('matched' if written else 'unchanged') if ready else 'partial'
    return dict(status=state,applied=written,within_tolerance=ready,added_keys=added,
                frames=sorted({p['ctx'].frame for p in plans}),results=rows)


def solve_range(constraints,first,last,*,reference=None,apply=False,insert_keys=False):
    """Preview or bake every frame of an inclusive span in one edit. Optional explicit key insertion."""
    if type(apply)!=bool or type(insert_keys)!=bool:
        raise ValueError('apply and insert_keys must be booleans')
    if apply and _active is not None and not _active['paused']:
        raise RuntimeError('Pause or stop live IK before baking')
    ds=_core.domain_scene()
    Timeline._range(first,last)
    Pose._frame(last,ds)
    ref=first if reference is None else Pose._frame(reference,ds)
    specs=_prepare(constraints,ref)
    plans=[p for f in range(first,last+1) for p in _plans(specs,f)]
    return _run(ds,plans,apply,insert_keys)


def _schedule(callback,interval_ms):
    from PySide6.QtCore import QTimer
    timer=QTimer(_host._window())
    timer.setInterval(interval_ms)
    timer.timeout.connect(callback)
    timer.start()
    return timer


def _unhook(subscriptions):
    for manager,key in subscriptions:
        try:
            manager.unsubscribe(key)
        except KeyError:
            pass


def _close(reason,defer=False):
    global _active,_last
    run=_active
    if run is None:
        return
    _active=None
    timer=run.get('timer')
    if timer is not None:
        timer.stop()
        timer.deleteLater()
    if 'dispose' in run:
        try:
            run['dispose']()
        except Exception as exc:
            run['report']['cleanup_error'] = str(exc)[:200]
            reason = 'cleanup_failed'
    subscriptions=run['subscriptions']
    if defer:
        # Vendor event managers iterate a live dict. Never remove a callback during iteration.
        import events
        events.scene_idle_manager.execute_when_idle(lambda:_unhook(subscriptions))
    else:
        _unhook(subscriptions)
    _last=dict(run['report'],active=False,state=reason)
    run.clear()


def _watch(plans,specs):
    ids={str(o) for p in plans for o in p['ctx'].data}
    for s in specs:
        for k in ('target','guide','direction'):
            value=s['args'].get(k)
            if isinstance(value,str):
                ids.add(value)
    return sorted(ids)


def _signature(ds,watched,frame):
    # Resolve only live objects. Do not access cached data channels after topology changes.
    lookup={str(o):o for o in ds.model_viewer().get_objects()}
    result=[frame]
    for uid in watched:
        if uid not in lookup:
            raise ValueError('Watched object disappeared: '+uid)
        data=Pose._data_id(ds,lookup[uid],'Transform','global_position')
        v=Pose._read_value(ds,data,frame)
        result.extend(g.vector(g.np.asarray(v).reshape(3)).tolist())
    return tuple(result)


def _busy():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.modalWindow() is not None:
        return 'modal'
    if Jobs.active() or Viewport.render_state()['active']:
        return 'busy'
    if QGuiApplication.mouseButtons()!=Qt.MouseButton.NoButton:
        return 'dragging'
    if Timeline.playback()['playing']:
        return 'playing'


def _step(run):
    if run is _active and run.get('tick'):
        run['tick'](run)
        return
    if run is not _active or run['paused'] or run['running']:
        return
    run['running']=True
    report=run['report']
    try:
        ds=_core.domain_scene()
        if ds!=run['ds'] or _core.view_scene()!=run['view']:
            _close('scene_changed')
            return
        report['ticks']+=1
        waiting=_busy()
        if waiting:
            if waiting=='playing':
                report['playback_ticks']=report.get('playback_ticks',0)+1
            report['state']=waiting
            return
        f=ds.get_current_frame()
        if not report['first']<=f<=report['last_frame']:
            report['state']='outside'
            return
        sig=_signature(ds,run['watch'],f)
        if sig==run['seen']:
            report['state']='watching'
            return
        if (run.get('undo') and run['seen'] and f==run['seen'][0]
                and len(sig)==len(run['undo']) and all(abs(a-b)<=1e-6 for a,b in zip(sig,run['undo']))):
            run['paused']=True
            report['state']='undo_or_revert'
            return
        started=time.perf_counter()
        plans=_plans(run['specs'],f)
        if _watch(plans,run['specs'])!=run['watch']:
            raise ValueError('IK topology changed. Register the binding again')
        result=_run(ds,plans,True,report['insert_keys'])
        report.update(last=result,elapsed_ms=round((time.perf_counter()-started)*1000,3))
        report['evaluations']+=1
        report['writes']+=int(result['applied'])
        run['seen']=_signature(ds,run['watch'],f)
        run['undo']=sig if result['applied'] and sig!=run['seen'] else None
        if not result['within_tolerance']:
            run['paused']=True
            report['state']=result['status']
            return
        report['state']='watching'
    except Exception as exc:
        if run is _active:
            run['paused']=True
            report.update(state='error',error=type(exc).__name__+': '+str(exc))
    finally:
        if run is _active:
            run['running']=False


def start(constraints,*,first=None,last=None,reference=None,interval_ms=50,insert_keys=False,apply=False):
    """Arm active-scene IK on the GUI thread. Requires apply=True. Stop before editing rig topology."""
    global _active
    if apply is not True or type(insert_keys)!=bool:
        raise ValueError('Live edits require apply=True and boolean insert_keys')
    if _active is not None:
        raise RuntimeError('A live IK session already exists. Stop it first')
    if type(interval_ms)!=int or not 16<=interval_ms<=2000:
        raise ValueError('interval_ms must be an integer in 16..2000')
    ds=_core.domain_scene()
    IK._ready(ds)
    first=0 if first is None else first
    last=ds.data_viewer().get_animation_size()-1 if last is None else last
    Timeline._range(first,last)
    Pose._frame(last,ds)
    f=min(last,max(first,ds.get_current_frame()))
    ref=f if reference is None else Pose._frame(reference,ds)
    specs=_prepare(constraints,ref)
    plans=_plans(specs,f)
    for p in plans:
        p['ctx']._validate_tracks(p['drivers'],insert_keys)
        if not p['result']['within_tolerance']:
            raise ValueError('Initial plan outside tolerance for '+p['name'])
    Actions._ik_unique_frames(ds.behaviour_viewer(),[])
    report=dict(active=True,state='armed',first=first,last_frame=last,reference=ref,
                interval_ms=interval_ms,insert_keys=insert_keys,writes=0,evaluations=0,
                ticks=0,names=[s['name'] for s in specs],last=None)
    run=dict(report=report,view=_core.view_scene(),ds=ds,specs=specs,watch=_watch(plans,specs),
             paused=False,running=False,seen=None,subscriptions=[])
    return _arm(run,interval_ms)


def _arm(run,interval_ms):
    global _active
    import events
    def activated(scene):
        if run is _active and scene!=run['ds']:
            _close('scene_changed',True)
    def removing(scene):
        if run is _active and scene==run['ds']:
            _close('scene_closed',True)
    _active=run
    try:
        for manager,callback in ((events.scene_activated_manager,activated),
                                 (events.scene_before_removed_manager,removing)):
            run['subscriptions'].append((manager,manager.subscribe(callback)))
        run['timer']=_schedule(lambda:_step(run),interval_ms)
    except Exception:
        _close('start_failed')
        raise
    return status()


def status():
    """Read the resident solver state and last measurements without triggering an evaluation."""
    if _active is None:
        return copy.deepcopy(_last)
    return dict(copy.deepcopy(_active['report']),paused=_active['paused'])


def definition():
    """Export normalized constraints, sampled dimensions and range. Re-arming requires apply=True."""
    if _active is None:
        raise RuntimeError('No active IK session')
    if _active.get('display'):
        raise RuntimeError('A viewport session is not a persistent constraint')
    report=_active['report']
    constraints=[]
    for s in _active['specs']:
        curves={k:{str(frame):values[frame].tolist() for frame in keys}
                for k,(keys,values) in s['curves'].items()}
        constraints.append(dict(kind=s['kind'],name=s['name'],args=_core.jsonable(s['args']),curves=curves))
    return dict(constraints=constraints,first=report['first'],last=report['last_frame'],
                reference=report['reference'],interval_ms=report['interval_ms'],insert_keys=report['insert_keys'])


def pause():
    """Suspend automatic edits, keeping the constraints and range in memory."""
    if _active is None:
        raise RuntimeError('No active IK session')
    if _active.get('display'):
        raise RuntimeError('Use stop for viewport sessions')
    _active['paused']=True
    _active['report']['state']='paused'
    return status()


def resume():
    """Revalidate and request a fresh evaluation after an explicit pause or a resolved error."""
    if _active is None or not _active['paused']:
        raise RuntimeError('Expected a paused IK session')
    if _active.get('tick'):
        from . import LiveIK
        return LiveIK.resume()
    IK._ready(_active['ds'])
    _active.update(paused=False,seen=None,undo=None)
    _active['report'].pop('error',None)
    _active['report']['state']='armed'
    return status()


def stop():
    """Stop the timer and remove only this session's subscriptions. Previously solved poses remain."""
    _close('stopped')
    return status()
