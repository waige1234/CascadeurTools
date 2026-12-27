"""Nonblocking keyed pose display, interactive scrubbing and optional UE level rendering."""
import math
import time
import uuid
from . import (FastIK as F, IKConstraints as L, LiveIK, LiveLinkPlayback, MotionRelay as M,
               Pose, Scene, SkinRelay, Timeline, Workflow, _core, _host)

_now = time.perf_counter
_take = globals().get('_take')


def _length(first,last,cycles,fps):
    Timeline._range(first,last)
    if (type(cycles)!=int or cycles<1 or type(fps) not in (int,float)
            or not 1<=fps<=60 or not 2<=(last-first+1)*cycles<=3600):
        raise ValueError('Expected 2..3600 samples and 1..60 fps')
    return (last-first+1)*cycles


def level_channel(path,joints,first,last,*,cycles=1,fps=30):
    """Prepare a single-use Windows UE level channel for an ordered display loop."""
    count = _length(first,last,cycles,fps)
    F._guard()
    Pose._frame(last,_core.domain_scene())
    rows = M._sample(M._names(joints),first)
    info = M.create(path,'unreal',joints,first=0,last=count-1,fps=fps)
    M._publish(M._root(path)/'bind.json',dict(session=info['session'],rows=rows,
        level=True,span=[first,last,cycles],frame=first))
    return info


def _connect(channel,session,first,last,cycles,fps,ds):
    root,data,bind = SkinRelay._contract(channel,session)
    if (not bind.get('level') or bind['span']!=[first,last,cycles] or data['fps']!=fps
            or data['peer']!='unreal' or data['targets'] or
            data['last']+1!=_length(first,last,cycles,fps) or data['first']!=0
            or M._sample(data['joints'],first)!=bind['rows']):
        raise ValueError('Stale or different display channel')
    sample = F._channels(ds,data['joints'])
    return SkinRelay._Sender(root,data,bind),sample


def _timing(stamps):
    if len(stamps)<2:
        return None
    ms = [(b-a)*1000 for a,b in zip(stamps,stamps[1:])]
    return dict(fps=1000*len(ms)/sum(ms),interval_ms=F._stats(ms))


def _finish(run,state):
    r = run['report']
    r.update(seeks=_timing(run['stamps']),swaps=_timing(run['swaps']),
             seek_ms=F._stats(run['cost']),ack_ms=F._stats(run['acks']))
    if r.get('mode')=='idle_probe':
        r['timer'] = r.pop('seeks')
        r['ticks'] = r.pop('shown')
    if 'drag' in run:
        r['swap_notifications'] = len(run['swaps'])
        r['swapped'] = r['swap_notifications']
        r['input_readback_ms'] = F._stats(run['input_ms'])
        r['input_swap_ms'] = F._stats(run['swap_ms'])
        r['edit_ms'] = r.pop('seek_ms')
        r['readbacks'] = r.pop('seeks')
    if 'native' in run:
        r['swapped'] = len(run['swaps'])
        r.update(native_ms=F._stats(run['native']),transactions=len(run['native']),
                 swap_notifications=len(run['swaps']),
                 over_budget=sum(ms>1000/r['fps'] for ms in run['cost']))
        if 'drag' not in run:
            r['edit_ms'] = r.pop('seek_ms')
            r['readbacks'] = r.pop('seeks')
        r['late_ms'] = F._stats(run['late'])
        r['elapsed_ms'] = round(1000*(run['stamps'][-1]-run['begin']),3) if run['stamps'] else 0.
        if state=='completed':
            try:
                if run['outside']:
                    r['outside'] = LiveIK._verify_outside(run['outside'])
                    if not r['outside']['ok']:
                        state = 'partial'
                if any(_joint_sig(_joint_input(run['ds'],run['refs'],f))!=sig
                       for f,sig in run['expected'].items()):
                    state = 'partial'
            except Exception as exc:
                r['error'] = str(exc)[:240]
                state = 'unverified'
    if 'take' in run:
        r.update(solve_ms=F._stats(run['solve']),recorded=len(run['take']['goals']))
        if state=='completed' and r['lost_slots']:
            state = 'degraded'
        run['take']['state'] = state
    if r.get('skipped') and state=='completed':
        state = 'degraded'
    if r['swaps']:
        r['long_swaps'] = sum((b-a)>1.5/r['fps'] for a,b in zip(run['swaps'],run['swaps'][1:]))
    if 'transaction_samples' in run:
        samples = run['transaction_samples']
        r.update(transactions=len(samples),over_budget=sum(ms>1000/r['fps'] for ms in run['cost']))
        if state in ('completed','unconfirmed_display') and run['outside']:
            try:
                if not _drag_context(run):
                    state = 'context_changed'
                else:
                    r['outside'] = LiveIK._verify_outside(run['outside'])
                    if not r['outside']['ok']:
                        state = 'partial'
            except Exception as exc:
                r['error'] = str(exc)[:240]
                state = 'unverified'
        if samples:
            r['transaction_ms'] = {k:F._stats([item[k] for item in samples]) for k in samples[0]}
    if 'native' in run or 'transaction_samples' in run:
        r['cadence_ok'] = _cadence(r,state)
    L._close(state)


def _index(first,last,x,width):
    return first+round(max(0.,min(1.,x/width))*(last-first))


def _slot(origin,now,fps,current):
    return max(current,int((now-origin)*fps))


def _travel(run,pos,shift):
    """Accumulate motion without jumping between planar and depth modes."""
    old = run.get('cursor',pos)
    dx,dy = pos[0]-old[0],pos[1]-old[1]
    run['cursor'] = pos
    x,y = run.get('plane_pos',pos)
    if shift and run['depth_step']:
        run['depth'] -= run['scale']*dy
        run['report']['shift_events'] += 1
    else:
        y += dy
    run['plane_pos'] = (x+dx,y)
    run['report']['depth'] = run['depth']
    return run['plane_pos']


def _receive(run,event):
    from PySide6.QtCore import Qt
    now = _now()
    pos = _travel(run,event.position().toTuple(),bool(event.modifiers() & Qt.ShiftModifier))
    return pos,now,run['depth']


def _controls(run):
    from PySide6.QtCore import QObject,QEvent,Qt
    class Scrub(QObject):
        def eventFilter(self,window,event):
            if run is not L._active or window!=run['window']:
                return False
            kind = event.type()
            if 'drag' in run and run['held'] and kind==QEvent.Type.WindowDeactivate:
                run['cancel'] = True
                return False
            if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
                if event.modifiers()!=Qt.KeyboardModifier.AltModifier and not (
                        run.get('plain_proxy') and event.modifiers()==Qt.NoModifier
                        and 60<event.position().x()<window.width()*.65
                        and 160<event.position().y()<window.height()*.7):
                    return False
                if 'drag' in run:
                    if run['held'] or 'released' in run:
                        return False
                    run['press'] = event.position().toTuple()
                if 'take' in run and 'released' in run:
                    return False
                run['held'] = True
            elif kind==QEvent.Type.Wheel and run['held'] and run.get('depth_step'):
                steps = event.angleDelta().y()/120.
                if not steps:
                    return True
                run['depth'] += steps*run['depth_step']
                run['report']['wheel_events'] += 1
                run['report']['depth'] = run['depth']
            elif not run['held'] or kind not in (QEvent.Type.MouseMove,QEvent.Type.MouseButtonRelease):
                return False
            if kind==QEvent.Type.MouseButtonRelease:
                if event.button()!=Qt.MouseButton.LeftButton:
                    return False
                run['held'] = False
                run['released'] = _now()
            r = run['report']
            r['events'] += 1
            if 'drag' in run:
                if run['requested'] is not None:
                    r['merged'] += 1
                run['requested'] = _receive(run,event)
                return True
            width = max(1,window.width())
            run['fraction'] = max(0.,min(1.,event.position().x()/width))
            run['requested'] = _index(r['first'],r['last_frame'],event.position().x(),width)
            return True
    return Scrub(run['window'])


def start(first,last,*,cycles=1,fps=30,scrub=False,timeout=120,channel=None,session=None,realtime=False):
    """Display existing evaluated frames in order or scrub via Alt+left drag. No key writes."""
    count = _length(first,last,cycles,fps)
    if (type(realtime)!=bool or realtime and (scrub or channel is not None) or
            type(scrub)!=bool or (channel is None)!=(session is None)
            or type(timeout) not in (int,float) or not 1<=timeout<=3600
            or scrub and (channel is not None or cycles!=1)):
        raise ValueError('Use a bounded local scrub or an ordered loop')
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    F._guard()
    ds,window = _core.domain_scene(),_host._window()
    Pose._frame(last,ds)
    if not window.isExposed():
        raise RuntimeError('Show the Cascadeur viewport first')
    r = dict(active=True,state='armed',first=first,last_frame=last,fps=fps,events=0,
             requested=count,realtime=realtime,skipped=0,shown=0,confirmed=0,misses=0,swapped=0,writes=0,
             mode='scrub' if scrub else 'display',session=session)
    run = dict(display=True,ds=ds,view=_core.view_scene(),window=window,report=r,
               tick=_tick,paused=False,running=False,subscriptions=[],path=Scene.current()['path'],
               size=ds.data_viewer().get_animation_size(),deadline=_now()+timeout,held=False,
               requested=None,origin=None,stamps=[],swaps=[],cost=[],acks=[],peer=None)
    if channel is not None:
        run['peer'],run['sample'] = _connect(channel,session,first,last,cycles,fps,ds)

    def swapped():
        if run is L._active and r['swapped']<r['shown']:
            if ('native' in run or 'transaction_samples' in run) and run['swaps']:
                _stall(r,'swap_interval',run['swaps'][-1],_now())
            run['swaps'].append(_now())
            r['swapped'] = r['shown']
            if 'drag' in run and run.get('event_time') is not None:
                run['swap_ms'].append((_now()-run['event_time'])*1000)
            if 'drag' in run and 'release_readback_ms' in r:
                r['release_swap_ms'] = (_now()-run['released'])*1000
            if 'release_seek_ms' in r and 'release_swap_ms' not in r:
                r['release_swap_ms'] = (_now()-run['last_release'])*1000

    def dispose():
        if 'take' in run and run['take']['state']=='recording':
            run['take']['state'] = 'interrupted'
        if run['peer']:
            run['peer'].close()
        if 'filter' in run:
            app.removeEventFilter(run['filter'])
            run['filter'].deleteLater()
        if run.get('connected'):
            window.frameSwapped.disconnect(swapped)
    run['dispose'] = dispose
    try:
        window.frameSwapped.connect(swapped,Qt.ConnectionType.QueuedConnection)
        run['connected'] = True
        if scrub:
            run['filter'] = _controls(run)
            app.installEventFilter(run['filter'])
        L._arm(run,2)
        run['timer'].setTimerType(Qt.TimerType.PreciseTimer)
        return L.status()
    except Exception:
        if run is L._active:
            L._close('start_failed')
        elif run:
            dispose()
        raise


def _tick(run):
    if run is not L._active or run['running']:
        return
    r = run['report']
    run['running'] = True
    try:
        now = _now()
        if now>=run['deadline']:
            return _finish(run,'timeout')
        i = r['shown']
        scrub = r['mode'] in ('scrub','record')
        take = run.get('take')
        if run['peer'] and run['peer'].pending:
            ack = run['peer'].poll()
            if ack is None:
                return
            run['acks'].append(ack)
            r['confirmed'] += 1
            if now>run['origin']+i/r['fps']:
                r['misses'] += 1
        if r['swapped']<i:
            return
        if (not scrub and i+r['skipped']==r['requested']) or (take and (i==take['limit'] or 'release_seek_ms' in r)):
            return _finish(run,'completed')
        if scrub and run['requested'] is None:
            return
        if run['origin'] is None:
            run['origin'] = now
        slot = i
        if r['realtime']:
            current = i+r['skipped']
            slot = min(r['requested']-1,_slot(run['origin'],now,r['fps'],current))
            r['skipped'] += slot-current
        if take:
            current = i+r['lost_slots']
            slot = _slot(run['origin'],now,r['fps'],current)
            r['lost_slots'] += slot-current
        due = run['origin']+slot/r['fps']
        if (not scrub or take and 'released' not in run) and now<due:
            return
        ds = run['ds']
        if (not run['window'].isExposed() or _core.domain_scene()!=ds or
                ds.data_viewer().get_animation_size()!=run['size'] or
                run['view'].get_path_name()!=run['path'] or Workflow.active()
                or LiveLinkPlayback.status()['active']):
            return _finish(run,'context_changed')
        busy = L._busy()
        if busy and not (busy=='dragging' and run['held']):
            return _finish(run,'interrupted')
        f = run['requested'] if scrub else r['first']+slot%(r['last_frame']-r['first']+1)
        if not take:
            run['requested'] = None
        start = _now()
        ds.set_current_frame(f)
        if run is not L._active:
            return
        if ds.get_current_frame()!=f:
            raise RuntimeError('Seek refused')
        if take:
            started = _now()
            goal = _goal(take['path'],run['fraction'])
            spec = take['specs'][0]
            spec['args']['target'] = goal
            plans = L._plans(take['specs'],f)
            if not plans[0]['result']['within_tolerance'] or L._watch(plans,take['specs'])!=take['watch']:
                raise ValueError('Invalid interactive solve')
            take['goals'].append(goal)
            take['slots'].append(slot)
            r['goal'] = goal
            r['planned'] = plans[0]['result']['planned']
            r['max_preview_distance'] = max(r.get('max_preview_distance',0.),
                                             math.dist(goal,take['path'][f-r['first']]))
            run['solve'].append((_now()-started)*1000)
        run['cost'].append((_now()-start)*1000)
        run['stamps'].append(_now())
        r.update(state='showing',shown=i+1,frame=f)
        if 'released' in run:
            run['last_release'] = run.pop('released')
            r['release_seek_ms'] = (_now()-run['last_release'])*1000
            r.pop('release_swap_ms',None)
        run['window'].update()
        if run['peer']:
            run['peer'].post(i+1,run['sample'](f))
        elif (not scrub or take) and _now()>due+1/r['fps']:
            r['misses'] += 1
    except Exception as exc:
        if run is L._active:
            r['error'] = str(exc)[:200]
            _finish(run,'error')
    finally:
        if run is L._active:
            run['running'] = False


def status():
    """Inspect the shared timer and the number of seeks followed by a Qt swap notification."""
    return L.status()


def stop():
    """End only this display session, leaving the playhead at the last inspected pose."""
    if L._active is not None:
        if not L._active.get('display'):
            raise RuntimeError('Another IK session owns the timer')
        _finish(L._active,'stopped')
    return status()


def _goal(path,fraction):
    value = fraction*(len(path)-1)
    i = min(int(value),len(path)-2)
    return [a+(b-a)*(value-i) for a,b in zip(path[i],path[i+1])]


def record(points,first,last,*,fps=30,limit=900,timeout=120):
    """Sample a continuous chain target along an existing tip path during one Alt+left drag."""
    global _take
    if _take is not None:
        raise RuntimeError('Commit or discard the existing take first')
    if first==last or type(limit)!=int or not 2<=limit<=3600:
        raise ValueError('Use a path of at least two frames and 2..3600 samples')
    _length(first,last,1,fps)
    F._guard()
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    spec = dict(kind='chain',args=dict(points=points,target=[0,0,0]))
    specs = L._prepare(spec,first)
    from . import IK
    tip = str(IK._Pose(first).path(specs[0]['args']['points'])[-1])
    path = [Pose.get_transform(tip,frame=f)['position'] for f in range(first,last+1)]
    specs[0]['args']['target'] = path[0]
    plans = L._plans(specs,first)
    take = dict(token=uuid.uuid4().hex,ds=ds,view=_core.view_scene(),file=Scene.current()['path'],
                specs=specs,path=path,watch=L._watch(plans,specs),limit=limit,goals=[],slots=[],
                state='recording',tip=tip)
    start(first,last,scrub=True,fps=fps,timeout=timeout)
    run = L._active
    run.update(take=take,solve=[])
    run['report'].update(mode='record',token=take['token'],requested=limit,lost_slots=0)
    _take = take
    return status()


def _recording(token):
    if not _take or _take['token']!=token or L._active is not None:
        raise ValueError('Expected the finished take and idle timer')
    return _take


def pending():
    """Return the in-memory take token, state and sample count, or None."""
    if _take:
        return dict(token=_take['token'],state=_take['state'],samples=len(_take['goals']))


def discard(token):
    """Release the recorded target samples without writing keys."""
    global _take
    take = _recording(token)
    _take = None
    return dict(discarded=len(take['goals']))


def commit(token,first,*,interpolate=False,apply=False):
    """Re-solve a finished take on existing destination keys. Preview unless explicitly applied."""
    global _take
    take = _recording(token)
    F._guard()
    ds = _core.domain_scene()
    if (type(apply)!=bool or type(interpolate)!=bool or not take['goals'] or
            not (take['state']=='completed' or take['state']=='degraded' and interpolate) or
            _core.view_scene()!=take['view'] or ds!=take['ds'] or Scene.current()['path']!=take['file']):
        raise ValueError('Use the original page and a complete take, or opt in to interpolate degraded slots')
    if take['slots'][-1]>=3600:
        raise ValueError('Expanded take exceeds 3600 frames')
    last = first+take['slots'][-1]
    Timeline._range(first,last)
    Pose._frame(last,ds)
    spec = take['specs'][0]
    args = dict(spec['args'])
    args.pop('target')
    keys = {first+i:goal for i,goal in zip(take['slots'],take['goals'])}
    move = dict(kind='chain',args=args,curves=dict(target=keys))
    specs = L._prepare(move,first)
    plans = []
    for f in range(first,last+1):
        rows = L._plans(specs,f)
        F._check(rows,ds)
        if L._watch(rows,specs)!=take['watch']:
            raise ValueError('Tracked chain changed')
        plans.extend(rows)
    if not apply:
        return dict(first=first,last=last,frames=len(plans),interpolated=len(plans)-len(keys),state='preview')
    outside = LiveIK._outside(ds,first,last)
    take['state'] = 'writing'
    before = _now()
    result = L._run(ds,plans,True,False)
    elapsed = (_now()-before)*1000
    check = LiveIK._verify_outside(outside) if outside else None
    ok = result['within_tolerance'] and (not check or check['ok'])
    if ok:
        _take = None
    return dict(first=first,last=last,frames=len(plans),interpolated=len(plans)-len(keys),
                state='completed' if ok else 'partial',
                applied=result['applied'],edit_readback_ms=elapsed,outside=check,
                peak_target=max(v['observed']['target'] for v in result['results']))

def _plane(horizontal,vertical):
    def unit(axis):
        if (not isinstance(axis,(tuple,list)) or len(axis)!=3 or
                any(type(v) not in (float,int) or not math.isfinite(v) for v in axis)):
            raise ValueError('Expected finite XYZ axes')
        length = math.hypot(*axis)
        if not 1e-9<length<math.inf:
            raise ValueError('Degenerate axis')
        return [v/length for v in axis]
    right,up = unit(horizontal),unit(vertical)
    if abs(sum(a*b for a,b in zip(right,up)))>1e-5:
        raise ValueError('Expected perpendicular right and up vectors')
    return right,up


def _point(origin,axes,scale,press,pos,depth=0.):
    """Add signed wheel travel along right cross up, independent of cursor travel."""
    dx,dy = pos[0]-press[0],press[1]-pos[1]
    right,up = axes
    normal = [right[i]*up[j]-right[j]*up[i] for i,j in ((1,2),(2,0),(0,1))]
    return [v+scale*(dx*a+dy*b)+depth*n for v,a,b,n in zip(origin,right,up,normal)]


def drag(points,*,horizontal=(1,0,0),vertical=(0,1,0),scale=.02,fps=30,timeout=60,apply=False,depth_step=0.,plain_proxy=False):
    """Own one Alt+left gesture on the current keyed chain. Each accepted move edits one key."""
    if type(plain_proxy)!=bool or type(depth_step) not in (int,float) or not 0<=depth_step<=100:
        raise ValueError('Use 0 to disable depth or up to 100 scene units per wheel detent')
    if (apply is not True or _take is not None or type(scale) not in (int,float)
            or not 0<scale<=10):
        raise ValueError('Confirm writes, clear pending takes and use 0 < scale <= 10')
    axes = _plane(horizontal,vertical)
    F._guard()
    if plain_proxy and (_proxy is None or _link_state()['proxy']!=_core.view_scene()
                        or _proxy['state'] not in ('ready','captured')):
        raise ValueError('Plain left drag is only for a linked proxy')
    ds = _core.domain_scene()
    f = ds.get_current_frame()
    if ds.data_viewer().get_animation_size()<2:
        raise ValueError('Use an animated scene with at least two frames')
    from . import IK
    spec = dict(kind='chain',args=dict(points=points,target=[0,0,0],tolerance=.001))
    specs = L._prepare(spec,f)
    chain = IK._Pose(f).path(specs[0]['args']['points'])
    if plain_proxy and (list(map(str,chain))!=_proxy['node_ids'] or not _proxy['first']<=f<=_proxy['last']):
        raise ValueError('Use the linked proxy chain and frame range')
    tip = str(chain[-1])
    origin = Pose.get_transform(tip,frame=f)['position']
    specs[0]['args']['target'] = origin
    plans = L._plans(specs,f)
    F._check(plans,ds)
    watch = L._watch(plans,specs)
    sig = L._signature(ds,watch,f)
    layout = L._layout(ds)
    outside = LiveIK._outside(ds,f,f)
    start(max(0,f-1),max(1,f),scrub=True,fps=fps,timeout=timeout)
    run = L._active
    run.update(outside=outside,transaction_samples=[],drag=specs,tick=_drag_tick,tip=tip,anchor=origin,scale=scale,axes=axes,
               plain_proxy=plain_proxy,depth_step=depth_step,depth=0.,swap_ms=[],
               input_ms=[],watch=watch,seen=sig,layout=layout,next_due=0.)
    run['report'].update(mode='drag',stall_count=0,worst_stalls=[],first=f,last_frame=f,requested=None,merged=0,
                         held_writes=0,peak_error=0.,anchor=origin,wheel_events=0,shift_events=0,depth=0.)
    return status()


def _drag_context(run):
    ds,r = run['ds'],run['report']
    f = r['first']
    if (_core.view_scene()!=run['view'] or _core.domain_scene()!=ds
            or run['view'].get_path_name()!=run['path']):
        r['context_reason'] = 'scene'
    elif ds.get_current_frame()!=f or ds.data_viewer().get_animation_size()!=run['size']:
        r['context_reason'] = 'timeline'
    elif L._signature(ds,run['watch'],f)!=run['seen']:
        r['context_reason'] = 'controller'
    elif L._layout(ds)!=run['layout']:
        r['context_reason'] = 'keys'
    else:
        return True
    return False


def _drag_tick(run):
    if run is not L._active or run['running']:
        return
    r,ds = run['report'],run['ds']
    run['running'] = True
    start_tick,cpu = _heartbeat(run)
    try:
        now = start_tick
        if now>=run['deadline']:
            return _finish(run,'timeout')
        if run.get('cancel'):
            return _finish(run,'interrupted')
        # Never block the final release on a slow renderer.
        if 'release_readback_ms' in r:
            if r['swapped']==r['shown']:
                return _finish(run,'completed')
            if now-run['stamps'][-1]>.5:
                return _finish(run,'unconfirmed_display')
            return
        if run['requested'] is None or ('released' not in run and now<run['next_due']):
            return
        # After an over-budget write, give the viewport one bounded chance to
        # present before a second slow host transaction occupies the GUI thread.
        if ('released' not in run and r['swapped']<r['shown'] and run['cost'][-1]>1000/r['fps']
                and now-run['stamps'][-1]<min(.020,1/r['fps'])):
            return
        f = r['first']
        busy = L._busy()
        if (not run['window'].isExposed() or Workflow.active() or LiveLinkPlayback.status()['active']
                or (busy and not (busy=='dragging' and run['held'])) or not _drag_context(run)):
            r.setdefault('context_reason',busy or 'window_or_task')
            return _finish(run,'context_changed')
        pos,received,depth = run['requested']
        run['requested'] = None
        goal = _point(run['anchor'],run['axes'],run['scale'],run['press'],pos,depth)
        run['drag'][0]['args']['target'] = goal
        plans = L._plans(run['drag'],f)
        if (L._watch(plans,run['drag'])!=run['watch'] or run.get('cancel')
                or _now()>=run['deadline']):
            return _finish(run,'interrupted')
        # Correct small native solver drift before leaving this one transaction.
        plans[0]['passes'] = 3
        result = L._run(ds,plans,True,False)
        if run is not L._active:
            return
        if result['applied'] and 'transaction_ms' in plans[0]:
            run['transaction_samples'].append(plans[0]['transaction_ms'])
        r['writes'] += int(result['applied'])
        r['held_writes'] += int(result['applied'] and run['held'])
        actual = Pose.get_transform(run['tip'],frame=f)['position']
        error = math.dist(goal,actual)
        r.update(goal=goal,actual=actual,peak_error=max(r['peak_error'],error),
                 residual=result['results'][0].get('observed'),
                 passes=result['results'][0].get('passes'))
        if not result['within_tolerance'] or not error<=.001:
            return _finish(run,'partial')
        run['seen'] = L._signature(ds,run['watch'],f)
        end = _now()
        run['stamps'].append(end)
        run['cost'].append((end-now)*1000)
        run['input_ms'].append((end-received)*1000)
        run['event_time'] = received
        r['misses'] += int(end-received>1/r['fps'])
        # Correct timer rounding while limiting catch-up after an idle gap.
        run['next_due'] = max(now-.003,run['next_due'])+1/r['fps']
        r.update(state='dragging',shown=r['shown']+1)
        if 'released' in run and run['requested'] is None:
            r['release_readback_ms'] = (end-run['released'])*1000
        run['window'].update()
    except Exception as exc:
        if run is L._active:
            r['error'] = str(exc)[:240]
            _finish(run,'error')
    finally:
        if run is L._active:
            if 'transaction_samples' in run:
                _return_tick(run,start_tick,cpu)
            run['running'] = False


_proxy = globals().get('_proxy')


def _link_state():
    if _proxy is None:
        raise ValueError('No linked chain')
    tabs = list(_core.app().get_scene_manager().scenes())
    for key in ('source','proxy'):
        if _proxy[key] not in tabs or _proxy[key].get_path_name()!=_proxy[key+'_path']:
            raise ValueError('A linked page was closed or saved under a different name')
    return _proxy


def proxy_status():
    """Identify a temporary lightweight chain and its original tab without activating either."""
    if _proxy is None:
        return None
    link = _proxy
    tabs = list(_core.app().get_scene_manager().scenes())
    result = dict(token=link['token'],state=link['state'],points=list(link['points']),
                  first=link['first'],last=link['last'])
    for k in ('source','proxy'):
        result[k] = tabs.index(link[k]) if link[k] in tabs else None
    return result


def proxy_create(points,first,last,*,landmarks=(),confirm=False):
    """Copy keyed controller positions to a new lightweight scene for independent edits."""
    global _proxy
    if (confirm is not True or _proxy is not None or _take is not None
            or not isinstance(landmarks,(list,tuple)) or len(landmarks)>40):
        raise ValueError('Confirm a new chain tab, finish pending work and use up to 40 landmarks')
    _length(first,last,1,30)
    F._guard()
    from . import IK, Skeleton, Keyframe
    from samples import model_cube
    from rig_gen.add_support_info import create_rig_info
    source = _core.view_scene()
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    ctx = IK._Pose(first)
    ids = ctx.path(points)
    if len(ids)>32 or last>=3600:
        raise ValueError('Use up to 32 points and frames 0..3599')
    layers = ctx._validate_tracks(ids,False)
    frames = range(first,last+1)
    layout = L._layout(ds)
    if any(not set(frames)<=layout[str(i)] for i in layers):
        raise ValueError('Bake all source keys first')
    refs = [str(o) for o in ids]
    path = _positions(refs,frames)
    markers = [Pose.get_transform(Skeleton.resolve(x,ds),frame=first)['position'] for x in landmarks]
    names = ['CT_IK_'+str(i) for i in range(len(ids))]
    token = uuid.uuid4().hex
    tabs = list(_core.app().get_scene_manager().scenes())
    Scene.new()
    view = _core.view_scene()
    if view in tabs or Scene.current()['object_count']:
        raise RuntimeError('Expected an empty new proxy tab')
    link = _proxy = dict(token=token,source=source,source_path=source.get_path_name(),
                         proxy=view,proxy_path=view.get_path_name(),state='building',
                         first=first,last=last,refs=refs,points=names,path=path,
                         layout=layout,source_size=ds.data_viewer().get_animation_size())
    target = _core.domain_scene()
    objects = []
    for i,pos in enumerate(path[0]+markers):
        if _core.view_scene()!=view:
            raise ValueError('Proxy tab changed')
        name = names[i] if i<len(names) else 'CT_landmark_'+str(i)
        obj = model_cube.create_and_add_cube(target,global_position=Pose._vector(pos),
                                            name=name,box_view_size=3. if i<len(names) else 1.5)
        objects.append(obj)
    nodes = objects[:len(ids)]
    def build(model,update,su):
        rig = create_rig_info(model,update.root().create_object('CT chain').object_id(),'{}','')
        be = model.behaviour_editor()
        be.set_behaviour_model_objects_to_range(rig,'rig_objects',nodes)
        for a,b in zip(nodes,nodes[1:]):
            edge = be.add_behaviour(b,'EdgeView')
            be.set_behaviour_model_object(edge,'first_object',a)
            be.set_behaviour_model_object(edge,'second_object',b)
        su.generate_update()
        su.run_update(set(),0)
    _core.edit('Link proxy controls',build,target)
    tracks = [row['layer_id'] for row in Keyframe.list_keys()]
    Timeline.extend(last,tracks)
    Keyframe.bake(first,last,layer_ids=tracks)
    channels = [Pose._data_id(target,o,'Transform','global_position') for o in nodes]
    def populate(model,update,su):
        editor = model.data_editor()
        for f,row in zip(frames,path):
            for data,v in zip(channels,row):
                Pose._write_value(target,editor,data,f,Pose._vector(v))
            su.run_update(set(channels),f)
    _core.edit('Initialize proxy keys',populate,target)
    target.set_current_frame(first)
    link['node_ids'] = [str(o) for o in nodes]
    link['proxy_layout'] = L._layout(target)
    if _positions(link['node_ids'],frames)!=path:
        raise RuntimeError('Proxy did not reproduce source positions')
    link['state'] = 'ready'
    return proxy_status()


def _positions(ids,frames,scene=None):
    from . import Sampling
    data = Sampling.capture(ids,frames=list(frames),channels=['position'],space='global',scene=scene)
    return [list(row) for row in zip(*(data['tracks'][k]['values']['position'] for k in ids))]

def _validate_chain(row,initial):
    if len(row)!=len(initial) or len(row)<3 or not math.dist(row[0],initial[0])<=.001:
        raise ValueError('Expected an unchanged chain root')
    for i in range(1,len(row)):
        diff = math.dist(row[i-1],row[i])-math.dist(initial[i-1],initial[i])
        if not abs(diff)<=.001:
            raise ValueError('Proxy link length changed')


def proxy_capture(token):
    """Freeze changed proxy keys in memory. Does not switch tabs or write to the character."""
    F._guard()
    link = _link_state()
    if (link['token']!=token or link['state'] not in ('ready','captured') or
            _core.view_scene()!=link['proxy'] or L._layout(_core.domain_scene())!=link['proxy_layout']):
        raise ValueError('Expected the same keyed proxy tab')
    frames = range(link['first'],link['last']+1)
    rows = _positions(link['node_ids'],frames)
    changed = {}
    for f,row,base in zip(frames,rows,link['path']):
        if row!=base:
            _validate_chain(row,base)
            changed[f] = row
    link.update(state='captured',changed=changed)
    return dict(frames=sorted(changed),source=proxy_status()['source'])


def proxy_commit(token,*,apply=False):
    """Preflight captured chain positions or submit them together on the unchanged source."""
    F._guard()
    link = _link_state()
    ds = _core.domain_scene()
    if (type(apply)!=bool or token!=link['token'] or link['state']!='captured'
            or _core.view_scene()!=link['source'] or L._layout(ds)!=link['layout']
            or ds.data_viewer().get_animation_size()!=link['source_size']):
        raise ValueError('Expected the original keyed source and a captured proxy')
    refs = link['refs']
    frames = range(link['first'],link['last']+1)
    if _positions(refs,frames)!=link['path']:
        raise ValueError('Source points changed since capture')
    plans = []
    changed = link['changed']
    proxy = _core.domain_scene(link['proxy'])
    if (L._layout(proxy)!=link['proxy_layout'] or
            _positions(link['node_ids'],frames,proxy)!=[changed.get(f,base) for f,base in zip(frames,link['path'])]):
        raise ValueError('Proxy keys changed, capture again')
    for f,row in changed.items():
        args = dict(points=refs,target=row[-1],tolerance=.001)
        plan = L._plans(L._prepare(dict(kind='chain',args=args),f),f)[0]
        ctx = plan['ctx']
        ids = ctx.path(refs)
        # Transfer the full solution, including the bend direction.
        plan['drivers'] = {o:L.g.vector(v) for o,v in zip(ids,row)}
        if not plan['matched'](plan['metrics'](plan['drivers'])):
            raise ValueError('Proxy no longer matches the original chain dimensions')
        plan['passes'] = 3
        F._check([plan],ds)
        plans.append(plan)
    if not apply or not plans:
        return dict(state='preview' if plans else 'unchanged',frames=sorted(changed),applied=False)
    before = LiveIK._outside(ds,min(changed),max(changed),changed)
    link['state'] = 'writing'
    try:
        result = L._run(ds,plans,True,False)
    finally:
        link['state'] = 'unverified'
    actual = _positions(refs,frames)
    peak = max(math.dist(x,y) for f,base,values in zip(frames,link['path'],actual)
               for x,y in zip(changed.get(f,base),values))
    outside = LiveIK._verify_outside(before) if before else None
    ok = result['within_tolerance'] and peak<=.001 and (not outside or outside['ok'])
    link['state'] = 'committed' if ok else 'partial'
    return dict(state=link['state'],frames=sorted(changed),applied=result['applied'],
                peak_error=peak,outside=outside)


def proxy_forget(token):
    """Release only the in-memory link. Never discard or close a page."""
    global _proxy
    if _proxy is None or _proxy['token']!=token or L._active is not None:
        raise ValueError('Expected an idle linked session')
    _proxy = None
    return dict(released=True)


def _joint_input(ds,refs,f):
    """Resolve again on each frame. A native data ID cannot outlive its scene layout."""
    from . import Controller, Animation, Actions
    bv,lv = ds.behaviour_viewer(),ds.layers_viewer()
    if (bv.get_behaviours('RigInfo') or bv.get_behaviours('AnimationInfo') or
            Animation.additive_layers(ds)['count'] or Actions.ik_settings()['ExperimentalIkSolve']):
        raise ValueError('Use an unrigged FK copy without additive layers or experimental IK')
    lookup = {str(o):o for o in ds.model_viewer().get_objects()}
    if any(k not in lookup for k in refs):
        raise ValueError('Joint was removed')
    bones = [lookup[k] for k in refs]
    rows = []
    for i,o in enumerate(bones):
        if not Actions._has(bv,o,'Joint'):
            raise ValueError('Expected three consecutive joints')
        if i and bv.get_behaviour_object(bv.get_behaviour_by_name(o,'Basic'),'parent')!=bones[i-1]:
            raise ValueError('Joint hierarchy changed or nonconsecutive joints')
        if i<2:
            layer = lv.layer(lv.layer_id_by_obj_id(o))
            if layer.is_locked or not layer.is_key(f):
                raise ValueError('Bake and unlock both rotation tracks')
            zones = _core.csc().layers.CyclesViewer(layer)
            if zones.is_pos_in_active_cycle_zone(f) or zones.is_pos_in_inactive_cycle_zone(f):
                raise ValueError('Cycle on driven frame')
            del zones
            if any(Controller.locks(o,f,ds)['rotate'] or ()):
                raise ValueError('Joint rotation locked')
        def channel(key):
            return Pose._data_id(ds,o,'Transform',key)
        scale = Pose._read_value(ds,channel('local_scale'),f).reshape(3)
        if not min(scale)>0 or not max(scale)-min(scale)<1.e-5:
            raise ValueError('Use positive uniform joint scale')
        pos = Pose._read_value(ds,channel('global_position'),f)
        global_rot = Pose._read_value(ds,channel('global_rotation'),f)
        local = channel('local_rotation')
        if i<2 and Pose._is_static(ds,local):
            raise ValueError('Need animated local rotations')
        rows.append((L.g.vector(pos.reshape(3)),global_rot,Pose._read_value(ds,local,f),local))
    return rows


def _joint_sig(rows):
    return tuple((tuple(pos),tuple(Pose._quaternion(rot)),tuple(Pose._quaternion(local)),str(data))
                 for pos,rot,local,data in rows)


def _joint_solution(base,goal):
    """Two shortest swing rotations with the original bend transported along the reach axis."""
    g = L.g
    a,b,c = [row[0] for row in base]
    lengths = [g.norm(b-a),g.norm(c-b)]
    if min(lengths)<1e-6:
        raise ValueError('Degenerate bones')
    target,_ = g.target_in_shell([a,b,c],lengths,g.vector(goal),'error')
    turn = g.align(c-a,target-a)
    guide = a+turn@(b-a)
    if g.norm(g.radial(guide-a,g.unit(target-a)))<1e-6:
        raise ValueError('Start with a bent limb')
    _,middle,_ = g.two_bone([a,guide,c],lengths,target)
    return middle,g.align(b-a,middle-a),g.align(c-b,target-middle)


def _joint_rotations(base,goal):
    from . import Retarget
    mid,left,right = _joint_solution(base,goal)
    a = Retarget._rot(left)*base[0][1]
    b = Retarget._rot(right)*base[1][1]
    return mid,(base[0][2]*base[0][1].inverse()*a,a.inverse()*b)


def _joint_edit(run,f,goal):
    ds = run['ds']
    rows = _joint_input(ds,run['refs'],f)
    if _joint_sig(rows)!=run['expected'][f]:
        raise ValueError('Joint changed or undone')
    base = run['base'][f]
    mid,rot = _joint_rotations(base,goal) if 'drag' in run else run['planned'][f]
    def residual(values):
        return max(math.dist(values[i][0],p) for i,p in enumerate((base[0][0],mid,goal)))
    if residual(rows)>.0001:
        def write(model,update,su):
            editor = model.data_editor()
            for row,value in zip(rows,rot):
                editor.set_data_value(row[3],f,value)
            su.run_update({rows[0][3],rows[1][3]},f)
        t = _now()
        cpu = time.thread_time()
        _core.edit('Two-bone joint IK',write,ds)
        end = _now()
        _stall(run['report'],'native',t,end,time.thread_time()-cpu)
        run['native'].append((end-t)*1000)
        run['report']['writes'] += 1
        run['report']['held_writes'] += int(run['held'])
        rows = _joint_input(ds,run['refs'],f)
    if L._layout(ds)!=run['layout']:
        raise RuntimeError('Unexpected change in key layout')
    run['expected'][f] = _joint_sig(rows)
    r = run['report']
    r.update(actual=rows[2][0].tolist(),goal=goal,peak_error=max(r['peak_error'],residual(rows)))
    return r['peak_error']<=.001


def _joint_tick(run):
    if run is not L._active or run['running']:
        return
    run['running'] = True
    ds,r = run['ds'],run['report']
    now,cpu = _heartbeat(run)
    try:
        if now>=run['deadline']:
            return _finish(run,'timeout')
        if run.get('cancel'):
            return _finish(run,'interrupted')
        if 'released_done' in run:
            if (_core.view_scene()!=run['view'] or run['view'].get_path_name()!=run['path']
                    or ds.get_current_frame()!=run['frame'] or L._layout(ds)!=run['layout']):
                return _finish(run,'context_changed')
            if r['swapped']==r['shown']:
                return _finish(run,'completed')
            if now-run['stamps'][-1]>.5:
                return _finish(run,'unconfirmed_display')
            return
        drag = 'drag' in run
        if drag and run['requested'] is None:
            return
        if now<run['next_due'] and 'released' not in run:
            return
        if (r['swapped']<r['shown'] and now-run['stamps'][-1]<run['swap_wait']):
            return
        if not run['stamps']:
            run['begin'] = now
        busy = L._busy()
        if (not run['window'].isExposed() or _core.domain_scene()!=ds or run['view']!=_core.view_scene()
                or run['view'].get_path_name()!=run['path'] or ds.get_current_frame()!=run['frame']
                or ds.data_viewer().get_animation_size()!=run['size'] or Workflow.active()
                or LiveLinkPlayback.status()['active'] or L._layout(ds)!=run['layout']
                or (busy and not (busy=='dragging' and run['held']))):
            return _finish(run,'context_changed')
        f = r['first']
        if drag:
            pos,received,depth = run['requested']
            run['requested'] = None
            goal = _point(r['anchor'],run['axes'],run['scale'],run['press'],pos,depth)
        else:
            i = r['shown']
            f += i
            goal = run['goals'][i]
            if i and _joint_sig(_joint_input(ds,run['refs'],f-1))!=run['expected'][f-1]:
                raise ValueError('Previous frame edited or undone')
            ds.set_current_frame(f)
            if run is not L._active:
                return
            if ds.get_current_frame()!=f or L._busy() or _core.domain_scene()!=ds:
                return _finish(run,'context_changed')
            run['frame'] = f
        if run.get('cancel') or _now()>=run['deadline']:
            return _finish(run,'interrupted')
        if not _joint_edit(run,f,goal):
            return _finish(run,'partial')
        if run is not L._active:
            return
        end = _now()
        run['stamps'].append(end)
        run['cost'].append((end-now)*1000)
        r.update(state='dragging' if drag else 'writing',shown=r['shown']+1,last=f)
        if drag:
            run['event_time'] = received
            run['input_ms'].append((end-received)*1000)
            run['next_due'] = max(now-.003,run['next_due'])+1/r['fps']
            run['late'].append(max(0.,1000*(end-received-1/r['fps'])))
            r['misses'] += int(end-received>1/r['fps'])
            if 'released' in run and run['requested'] is None:
                r['release_readback_ms'] = (end-run['released'])*1000
                run['released_done'] = True
        else:
            if not i:
                run['origin'] = now
            run['next_due'] = run['origin']+r['shown']/r['fps']
            run['late'].append(max(0.,1000*(end-run['next_due'])))
            r['misses'] += int(end>run['next_due'])
            if r['shown']==len(run['goals']):
                run['released_done'] = True
        run['window'].update()
    except Exception as exc:
        if run is L._active:
            r['error'] = str(exc)[:240]
            _finish(run,'error')
    finally:
        if run is L._active:
            _return_tick(run,now,cpu)
            run['running'] = False


def joint_ik(joints,*,targets=None,first=None,horizontal=(1,0,0),vertical=(0,1,0),
             scale=.01,depth_step=.35,fps=30,timeout=60,pace_display=True,apply=False):
    """Preview or start two-bone drag or ordered world targets on a keyed FK skeleton without a control rig."""
    from . import Skeleton
    drag = targets is None
    if (type(apply)!=bool or type(pace_display)!=bool or _take is not None or _proxy is not None
            or not isinstance(joints,(list,tuple)) or len(joints)!=3
            or type(scale) not in (int,float) or not 0<scale<=10
            or type(depth_step) not in (int,float) or not 0<=depth_step<=100
            or type(timeout) not in (int,float) or not 1<=timeout<=3600
            or (drag and first is not None) or (not drag and (first is None
                or not isinstance(targets,(list,tuple)) or not 2<=len(targets)<=900))):
        raise ValueError('Use three joints, a current-frame gesture or 2..900 consecutive targets and first')
    axes = _plane(horizontal,vertical)
    F._guard()
    ds = _core.domain_scene()
    first = Pose._frame(first,ds)
    last = first if drag else Pose._frame(first+len(targets)-1,ds)
    initial,final = (max(0,first-1),max(1,first)) if drag else (first,last)
    _length(initial,final,1,fps)
    Pose._frame(final,ds)
    refs = [str(o) for o in Skeleton.resolve_many(joints,ds)]
    if len(refs)!=3:
        raise ValueError('Use three distinct joints')
    frames = range(first,last+1)
    base = {f:_joint_input(ds,refs,f) for f in frames}
    goals = [] if drag else [L.g.vector(v).tolist() for v in targets]
    anchor = base[first][-1][0].tolist()
    planned = {f:_joint_rotations(base[f],goal) for f,goal in zip(frames,[anchor] if drag else goals)}
    if not apply:
        return dict(state='preview',first=first,last_frame=last,anchor=anchor,writes=0)
    outside = LiveIK._outside(ds,first,last)
    expected = {f:_joint_sig(row) for f,row in base.items()}
    layout = L._layout(ds)
    start(initial,final,scrub=drag,fps=fps,timeout=timeout)
    run = L._active
    run['timer'].setInterval(1)
    run.update(tick=_joint_tick,refs=refs,frame=ds.get_current_frame(),base=base,goals=goals,
               planned=planned,swap_wait=1.5/fps if pace_display else 0.,late=[],
               expected=expected,native=[],outside=outside,layout=layout,next_due=0.)
    run['report'].update(mode='joint_drag' if drag else 'joint_sequence',first=first,last_frame=last,
                         stall_count=0,worst_stalls=[],pace_display=pace_display,peak_error=0.,held_writes=0,anchor=anchor,
                         requested=None if drag else len(goals))
    if drag:
        run.update(drag=True,axes=axes,scale=scale,depth=0.,depth_step=depth_step,input_ms=[],swap_ms=[])
        run['report'].update(wheel_events=0,shift_events=0,depth=0.,merged=0)
    return status()


def _cadence(r,state):
    return bool(state=='completed' and r['shown']>=2 and not r['misses']
                and not r['over_budget'] and not r.get('long_swaps')
                and r['swapped']==r['shown'] and r['swaps']['fps']>=r['fps']*.99)


def _stall(report,phase,start,end,cpu_seconds=None):
    elapsed = end-start
    if elapsed <= 1.5/report['fps']:
        return
    entry = dict(phase=phase,after=report['shown'],ms=round(elapsed*1000,3))
    if cpu_seconds is not None:
        entry['thread_cpu_ms'] = round(max(0.,cpu_seconds)*1000,3)
    report['stall_count'] += 1
    report['worst_stalls'] = sorted(report['worst_stalls']+[entry],
                                    key=lambda row:row['ms'],reverse=True)[:8]


def _heartbeat(run):
    now,cpu = _now(),time.thread_time()
    if 'returned' in run:
        _stall(run['report'],'between_callbacks',run['returned'],now,cpu-run['cpu'])
    return now,cpu


def _return_tick(run,start,cpu):
    run['returned'],run['cpu'] = _now(),time.thread_time()
    _stall(run['report'],'callback',start,run['returned'],run['cpu']-cpu)


def _idle_tick(run):
    if run is not L._active or run['running']:
        return
    run['running'] = True
    now,cpu = _heartbeat(run)
    try:
        if run['view']!=_core.view_scene() or run['ds']!=_core.domain_scene():
            return _finish(run,'context_changed')
        if now>=run['deadline']:
            return _finish(run,'completed')
        run['stamps'].append(now)
        run['report']['shown'] += 1
    except Exception as exc:
        if run is L._active:
            run['report']['error'] = str(exc)[:240]
            _finish(run,'error')
    finally:
        if run is L._active:
            _return_tick(run,now,cpu)
            run['running'] = False


def idle_probe(*,seconds=15,fps=30):
    """Measure GUI timer gaps and main-thread CPU on the current visible page without moving its playhead."""
    if type(seconds) not in (float,int) or not 1<=seconds<=300:
        raise ValueError('Use a 1..300 second observation')
    _length(0,1,1,fps)
    from PySide6.QtCore import Qt
    F._guard()
    if not _host._window().isExposed():
        raise RuntimeError('Show the Cascadeur viewport first')
    report = dict(active=True,mode='idle_probe',state='observing',fps=fps,shown=0,
                  stall_count=0,worst_stalls=[],writes=0)
    run = dict(display=True,view=_core.view_scene(),ds=_core.domain_scene(),report=report,
               tick=_idle_tick,paused=False,running=False,subscriptions=[],deadline=_now()+seconds,
               stamps=[],swaps=[],cost=[],acks=[])
    L._arm(run,10)
    run['timer'].setTimerType(Qt.TimerType.PreciseTimer)
    return status()
