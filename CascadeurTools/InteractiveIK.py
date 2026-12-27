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
        if 'commands' in run:
            r['input_gaps'] = run.get('input_gaps',0)
            r.update(command_ms=F._stats(run['commands']),commands=len(run['commands']))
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
                if 'control' in run:
                    _point_context(run)
                if any(_expected_input(run,f)!=sig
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
        if 'control' in run:
            r['cadence_ok'] = r['cadence_ok'] and r['transactions']==r['shown']
            if 'clock' in run and not _render_report(run,state):
                r['cadence_ok'] = False
                if state=='completed':
                    state = 'unconfirmed_display'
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
            if (run.get('test_input') and event.spontaneous() and kind in
                    (QEvent.Type.MouseMove,QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonRelease,QEvent.Type.Wheel)):
                # The gesture harness owns only synthetic input. A real click
                # must yield control, never change the recorded trajectory.
                if kind!=QEvent.Type.MouseMove or event.buttons():
                    run['cancel'] = True
                return False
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
        if run is L._active and run.get('ready_at',0)>_now() and r.get('pipeline') and not r['shown']:
            r['warmup_swaps'] += 1
            window.update()
            window.requestUpdate()
        if run is L._active and r['swapped']<r.get('synced',r['shown']):
            if 'clock' in run and not run['clock'].capture(r['swapped']+1):
                return
            if ('native' in run or 'transaction_samples' in run) and run['swaps']:
                _stall(r,'swap_interval',run['swaps'][-1],_now())
            run['swaps'].append(_now())
            r['swapped'] = r.get('synced',r['shown'])
            if 'drag' in run and run.get('event_time') is not None:
                received = run['event_times'][r['swapped']-1] if 'synced' in r else run['event_time']
                run['swap_ms'].append((_now()-received)*1000)
            if 'drag' in run and 'release_readback_ms' in r and r['swapped']==r['shown']:
                r['release_swap_ms'] = (_now()-run['released'])*1000
            if 'release_seek_ms' in r and 'release_swap_ms' not in r:
                r['release_swap_ms'] = (_now()-run['last_release'])*1000

            # This slot runs on the GUI thread via QueuedConnection. Once the
            # display fence opens, avoid another full turn of the 1 ms timer.
            if 'clock' in run and r['synced']<r['shown']:
                _synced(run)
            elif 'control' in run and 'drag' not in run and 'released_done' not in run:
                _joint_tick(run)

    run['check_swap'] = swapped

    def dispose():
        if 'take' in run and run['take']['state']=='recording':
            run['take']['state'] = 'interrupted'
        if run['peer']:
            run['peer'].close()
        try:
            if 'filter' in run:
                app.removeEventFilter(run['filter'])
                run['filter'].deleteLater()
            if 'clock' in run:
                run['clock'].close()
            if run.get('render_connection'):
                window.disconnect(run['render_connection'])
            if run.get('sync_connection'):
                window.disconnect(run['sync_connection'])
            if run.get('connected'):
                window.frameSwapped.disconnect(swapped)
        finally:
            try:
                try:
                    if 'schedule' in run:
                        run['schedule'].close(r)
                finally:
                    if 'owned_range' in run:
                        _restore_range(run)
            finally:
                if run.get('outliner'):
                    _restore_outliner(run['outliner'],r)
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


def _joint_busy(run):
    if 'control' not in run:
        return L._busy()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from shiboken6 import isValid
    from . import Jobs, Viewport
    player = run['items'][-1]
    if (not isValid(player) or player.property('isPlaying') is not False
            or QGuiApplication.modalWindow() is not None or Jobs.active() or Viewport.render_state()['active']):
        return 'busy'
    if QGuiApplication.mouseButtons()!=Qt.NoButton:
        return 'dragging'


def _expected_input(run,f):
    if 'control' in run:
        return _point_input(run,f)
    return _joint_sig(_joint_input(run['ds'],run['refs'],f))


def _point_layout(ds):
    """Compact exact signature for a contiguous run. Never keep native indices over an edit."""
    viewer = ds.layers_viewer()
    result = {}
    for layer in viewer.all_layer_ids():
        keys = viewer.layer(layer).key_frame_indices()
        count = keys.size()
        if count and keys.last()-keys.first()+1==count:
            result[str(layer)] = (keys.first(),keys.last())
        else:
            result[str(layer)] = frozenset(keys)
    return result


def _same_layout(run,ds):
    if 'control' in run:
        return _point_layout(ds)==run['point_layout']
    return L._layout(ds)==run['layout']


def _visible_range(boundary):
    return boundary.first_visible_frame,boundary.last_visible_frame


def _move_range(run,first,last):
    bounds = run['view'].animation_boundary()
    before = _visible_range(bounds)
    if before!=run['owned_range']:
        raise RuntimeError('Timeline zoom changed. Inspect the original tab')
    if before==(first,last):
        return
    if first>last or first<0 or last>=run['size']:
        raise ValueError('Invalid display window')
    try:
        if last>before[1]:
            bounds.last_visible_frame = last
        if first!=before[0]:
            bounds.first_visible_frame = first
        if last<before[1]:
            bounds.last_visible_frame = last
    finally:
        run['owned_range'] = _visible_range(bounds)
    if run['owned_range']!=(first,last):
        raise RuntimeError('Host changed the visible frame range')


def _restore_range(run):
    r = run['report']
    r['range_restored'] = False
    if run['view']!=_core.view_scene() or run['ds']!=_core.domain_scene():
        raise RuntimeError('Page changed. Inspect the original timeline zoom')
    _move_range(run,*run['original_range'])
    r['range_restored'] = True


def _follow_point(run,f):
    width = run['timeline_window']
    if not width:
        return
    if _visible_range(run['view'].animation_boundary())!=run['owned_range']:
        raise RuntimeError('Timeline zoom changed')
    if not run['owned_range'][0]<=f<=run['owned_range'][1]:
        left = max(run['original_range'][0],f-width+1)
        _move_range(run,left,min(run['original_range'][1],left+width-1))
        run['report']['range_changes'] += 1


def _performance_mask(data,allowed):
    """Select a single logical processor per fast physical core in group zero."""
    import struct
    pos = 0
    cores = []
    while pos<len(data):
        size,kind = struct.unpack_from('<II',data,pos)
        if size<8 or pos+size>len(data):
            raise ValueError('Invalid processor topology')
        if kind==0:
            if size<20:
                raise ValueError('Truncated CPU set')
            group,lp,core,_,_,tier,flags = struct.unpack_from('<H6B',data,pos+12)
            if group:
                raise ValueError('Multiple processor groups are not supported')
            if allowed&(1<<lp) and not flags&2:
                cores.append((tier,core,lp))
        pos += size
    levels = {t for t,_,_ in cores}
    if len(levels)<2:
        raise ValueError('Requires a hybrid CPU with multiple available performance classes')
    selected = {}
    for tier,core,lp in sorted(cores):
        if tier==max(levels):
            selected.setdefault(core,lp)
    if len(selected)<4:
        raise ValueError('Fewer than four available performance cores')
    return sum(1<<lp for lp in selected.values())


class _Schedule:
    """Optional GUI-thread placement and scoped TBB cap for a dedicated host."""
    def __init__(self,limit):
        import ctypes as ct
        import sys
        from pathlib import Path
        if sys.platform!='win32' or ct.sizeof(ct.c_void_p)!=8:
            raise _core.CapabilityError('Scheduling requires x64 Windows')
        self.limit = limit
        self.k = k = ct.WinDLL('kernel32',use_last_error=True)
        self.thread = ct.c_void_p(-2)
        self.owner = k.GetCurrentThreadId()
        self.handle = None
        self.changed = self.raised = False
        k.SetThreadAffinityMask.restype = ct.c_size_t
        k.SetThreadAffinityMask.argtypes = [ct.c_void_p,ct.c_size_t]
        self.original = self.affinity()
        self.priority = k.GetThreadPriority(self.thread)
        if self.priority!=0:
            raise ValueError('Requires a normal priority GUI thread')
        needed = ct.c_ulong()
        for query,handle in [(k.GetThreadSelectedCpuSets,self.thread),
                             (k.GetProcessDefaultCpuSets,ct.c_void_p(-1))]:
            if not query(handle,None,0,ct.byref(needed)) or needed.value:
                raise ValueError('Existing CPU set policy or unavailable query')
        query = k.GetSystemCpuSetInformation
        query(None,0,ct.byref(needed),None,0)
        info = ct.create_string_buffer(needed.value)
        if not query(info,len(info),ct.byref(needed),None,0):
            raise ct.WinError(ct.get_last_error())
        self.mask = _performance_mask(info.raw[:needed.value],self.original)
        path = Path(__file__).resolve().parent/'extras'/'CTFrameClock'/'CTParallel.dll'
        if not path.is_file() or path.is_symlink():
            raise _core.CapabilityError('Build CTParallel before enabling the scheduler')
        k.GetModuleHandleW.restype = ct.c_void_p
        module = k.GetModuleHandleW('tbb.dll')
        if not module or ct.CDLL('tbb.dll',handle=module).TBB_runtime_interface_version()!=11103:
            raise _core.CapabilityError('Requires an already loaded TBB runtime with interface 11103')
        self.lib = lib = ct.CDLL(str(path))
        lib.ct_limit.argtypes = [ct.c_int]
        lib.ct_limit.restype = ct.c_void_p
        lib.ct_release.argtypes = [ct.c_void_p]
        lib.ct_release.restype = None
        self.before = lib.ct_parallelism()
        if lib.ct_tbb_version()!=11103 or limit>self.before:
            raise _core.CapabilityError('Incompatible scheduler or existing lower parallelism cap')

    def affinity(self):
        import ctypes as ct
        group = (ct.c_size_t*2)()
        if not self.k.GetThreadGroupAffinity(self.thread,ct.byref(group)) or group[1]&65535:
            raise _core.CapabilityError('Cannot verify GUI processor group')
        return group[0]

    def enter(self,report):
        k = self.k
        if k.GetCurrentThreadId()!=self.owner or self.affinity()!=self.original:
            raise RuntimeError('GUI thread changed during preparation')
        report['scheduler'] = dict(previous=self.before,limit=self.limit,cores=bin(self.mask).count('1'))
        self.handle = self.lib.ct_limit(self.limit)
        if not self.handle or self.lib.ct_parallelism()!=self.limit:
            raise RuntimeError('TBB cap unavailable')
        if not k.SetThreadAffinityMask(self.thread,self.mask):
            raise RuntimeError('Cannot select performance cores')
        self.changed = True
        if k.GetThreadPriority(self.thread)!=0 or not k.SetThreadPriority(self.thread,1):
            raise RuntimeError('Cannot adjust GUI priority')
        self.raised = True

    def close(self,report):
        k = self.k
        try:
            if k.GetCurrentThreadId()!=self.owner:
                raise RuntimeError('GUI thread ownership lost')
            if self.raised and k.GetThreadPriority(self.thread)==1:
                k.SetThreadPriority(self.thread,self.priority)
            if self.changed and self.affinity()==self.mask:
                k.SetThreadAffinityMask(self.thread,self.original)
        finally:
            if self.handle:
                self.lib.ct_release(self.handle)
                self.handle = None
        ok = (self.lib.ct_parallelism()==self.before and self.affinity()==self.original
              and k.GetThreadPriority(self.thread)==self.priority)
        report['scheduler_restored'] = ok
        if not ok:
            raise RuntimeError('Check GUI scheduling and TBB state after cleanup')


class _FrameClock:
    """Time native Qt Quick signals without calling Python on the render thread."""
    def __init__(self):
        import ctypes as ct
        import sys
        from pathlib import Path
        from PySide6.QtCore import qVersion
        if sys.platform!='win32' or qVersion()!='6.5.3' or ct.sizeof(ct.c_void_p)!=8:
            raise _core.CapabilityError('The optional frame clock requires Windows x64 and Qt 6.5.3')
        path = Path(__file__).resolve().parent/'extras'/'CTFrameClock'/'CTFrameClock.dll'
        if not path.is_file() or path.is_symlink():
            raise _core.CapabilityError('Build the optional CTFrameClock from source before using render_clock')
        lib = ct.CDLL(str(path))
        ptr,tick = ct.c_void_p,ct.c_longlong
        def bind(name,result,*args):
            fn = getattr(lib,'ct_'+name)
            fn.restype,fn.argtypes = result,args
            return fn
        if bind('version',ct.c_int)()!=0x060503:
            raise ValueError('Mismatched Qt SDK')
        self.start = bind('start',ptr,ptr)
        self.stop = bind('stop',None,ptr)
        self.mark = bind('mark',None,ptr,tick)
        self.sync = bind('sync',tick,ptr)
        self.read = bind('read',tick,ptr,tick,ct.POINTER(tick))
        self.row = (tick*5)()
        hz = tick()
        ct.windll.kernel32.QueryPerformanceFrequency(ct.byref(hz))
        self.hz = hz.value
        def sample():
            value = tick()
            a = _now()
            ct.windll.kernel32.QueryPerformanceCounter(ct.byref(value))
            b = _now()
            return b-a,(a+b)/2-value.value/self.hz
        self.offset = min(sample() for _ in range(10))[1]
        self.rows = []
        self.handle = None

    def attach(self,window):
        from shiboken6 import getCppPointer
        self.handle = self.start(getCppPointer(window)[0])
        if not self.handle:
            raise RuntimeError('Cannot attach Qt frame clock')

    def capture(self,index):
        if self.read(self.handle,index,self.row) not in (index,index+1):
            return False
        self.rows.append(tuple(t/self.hz+self.offset for t in self.row[:4]))
        return True

    def close(self):
        if self.handle:
            self.stop(self.handle)
            self.handle = None


def _render_report(run,state):
    """Keep queued notification timing and Qt render-thread timing separate."""
    rows = run['clock'].rows
    report = run['report']
    result = dict(samples=len(rows),cadence_ok=False)
    report['render'] = result
    if not rows or len(rows)!=len(run['swaps']) or len(rows)!=report['shown']:
        return False
    if any(not (written<=a<=b<=c<=d<=queued) for written,(a,b,c,d),queued
           in zip(run['stamps'],rows,run['swaps'])):
        return False
    starts,syncs,ends,swaps = zip(*rows)
    if any(x>=y for x,y in zip(swaps,swaps[1:])):
        return False
    def latency(first,last):
        return F._stats([(y-x)*1000 for x,y in zip(first,last)])
    result.update(swaps=_timing(swaps),wait_ms=latency(run['stamps'],starts),
                  sync_ms=latency(starts,syncs),draw_ms=latency(syncs,ends),
                  present_ms=latency(ends,swaps),queue_ms=latency(swaps,run['swaps']),
                  long_swaps=sum(y-x>1.5/report['fps'] for x,y in zip(swaps,swaps[1:])))
    if 'drag' in run:
        result['input_swap_ms'] = latency(run['event_times'],swaps)
    measured = dict(report,swaps=result['swaps'],long_swaps=result['long_swaps'])
    result['cadence_ok'] = (_cadence(measured,state) and report['transactions']==report['shown'])
    return True


def _keep_rendering(run):
    """Keep Qt's render loop warm between active edits without counting redraws."""
    if run is not L._active or 'released_done' in run or run.get('cancel'):
        return
    if 'drag' in run:
        return
    run['window'].update()
    run['window'].requestUpdate()
    run['report']['render_requests'] += 1


def _prepare_display(run):
    from PySide6.QtCore import Qt
    r = run['report']
    r['synced'] = 0
    run['event_times'] = []
    run['sync_connection'] = run['window'].afterSynchronizing.connect(lambda:_synced(run),Qt.QueuedConnection)
    if 'schedule' in run:
        r['render_requests'] = 0
        run['render_connection'] = run['window'].frameSwapped.connect(
            lambda:_keep_rendering(run),Qt.QueuedConnection)


def _synced(run):
    # Queued on the GUI thread. Only one rendered state may await swap.
    if run is not L._active:
        return
    r = run['report']
    if r['synced']!=r['swapped'] or r['synced']>=r['shown']:
        return
    clock = run.get('clock')
    if clock and clock.sync(clock.handle)!=r['shown']:
        return
    r['synced'] += 1
    if 'released_done' not in run:
        _joint_tick(run)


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
        if 'clock' in run and r['swapped']<r['shown'] and now-run['stamps'][-1]>.012:
            # Reconcile an out-of-order GUI delivery against the actual Qt frame ID.
            before = r['swapped']
            run['check_swap']()
            if r['swapped']>before:
                r['polled_swaps'] = r.get('polled_swaps',0)+1
        if 'released_done' in run:
            if r.get('pipeline') and now-run['stamps'][-1]>.016 and now-run.get('refresh',0.)>.016:
                run['window'].update()
                run['refresh'] = now
            if (_core.view_scene()!=run['view'] or run['view'].get_path_name()!=run['path']
                    or ds.get_current_frame()!=run['frame'] or not _same_layout(run,ds)):
                return _finish(run,'context_changed')
            if r['swapped']==r['shown']:
                return _finish(run,'completed')
            if now-run['stamps'][-1]>.5:
                return _finish(run,'unconfirmed_display')
            return
        if now<run.get('ready_at',0.) and not run.get('drag'):
            return
        if r.get('pipeline') and r['synced']<r['shown'] and now-run['stamps'][-1]>.016:
            # A coalesced update can leave a pose without a fresh sync. Request
            # rendering only. Never repeat the command or invent a swap.
            if now-run.get('refresh',0.)>.016:
                run['window'].update()
                run['window'].requestUpdate()
                run['refresh'] = now
                r['refresh_requests'] = r.get('refresh_requests',0)+1
        ready = r.get('synced',r['swapped'])
        if 'control' in run and run['swap_wait'] and ready<r['shown']:
            # A busy host can delay a queued swap past a frame and a half.
            # Never overwrite an unacknowledged pose in display-paced mode.
            if now-run['stamps'][-1]>.5:
                return _finish(run,'unconfirmed_display')
            return
        drag = 'drag' in run
        if drag and run.get('test_input') and not run['window'].isActive():
            return _finish(run,'interrupted')
        if drag and run['requested'] is None:
            return
        lead = min(.010,.30/r['fps']) if 'control' in run and not drag else 0.
        if now<run['next_due']-lead and 'released' not in run:
            return
        if ready<r['shown'] and now-run['stamps'][-1]<run['swap_wait']:
            return
        if 'begin' not in run:
            run['begin'] = now
        busy = _joint_busy(run)
        if (not run['window'].isExposed() or _core.domain_scene()!=ds or run['view']!=_core.view_scene()
                or run['view'].get_path_name()!=run['path'] or ds.get_current_frame()!=run['frame']
                or ds.data_viewer().get_animation_size()!=run['size'] or Workflow.active()
                or LiveLinkPlayback.status()['active'] or not _same_layout(run,ds)
                or (busy and not (busy=='dragging' and run['held']))):
            return _finish(run,'context_changed')
        if 'control' in run:
            # Schedule a render before the synchronous command occupies the GUI.
            # Qt can then deliver the pending update as soon as we return.
            run['window'].update()
            run['window'].requestUpdate()
        f = r['first']
        if drag:
            pos,received,depth = run['requested']
            run['requested'] = None
            goal = _point(r['anchor'],run['axes'],run['scale'],run['press'],pos,depth)
        else:
            i = r['shown']
            reverse = run.get('timeline_window',0)
            index = len(run['goals'])-1-i if reverse else i
            f += index
            goal = run['goals'][index]
            previous = f+1 if reverse else f-1
            if i and _expected_input(run,previous)!=run['expected'][previous]:
                raise ValueError('Previous frame edited or undone')
            if reverse:
                _follow_point(run,f)
            ds.set_current_frame(f)
            if run is not L._active:
                return
            if ds.get_current_frame()!=f or _joint_busy(run) or _core.domain_scene()!=ds:
                return _finish(run,'context_changed')
            run['frame'] = f
        if run.get('cancel') or _now()>=run['deadline']:
            return _finish(run,'interrupted')
        written = _point_edit(run,f,goal) if 'control' in run else _joint_edit(run,f,goal)
        if written is None:
            return
        if not written:
            return _finish(run,'partial')
        if run is not L._active:
            return
        end = _now()
        if 'clock' in run:
            clock = run['clock']
            clock.mark(clock.handle,r['shown']+1)
        run['stamps'].append(end)
        run['cost'].append((end-now)*1000)
        r.update(state='dragging' if drag else 'writing',shown=r['shown']+1,last=f)
        if drag:
            run['event_time'] = received
            if 'synced' in r:
                run['event_times'].append(received)
            run['input_ms'].append((end-received)*1000)
            if 'control' in run:
                # Keep the gesture clock independent of sampling jitter and idle time.
                run['next_due'] = max(now-min(.008,.25/r['fps']),run['next_due'])+1/r['fps']
            else:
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


# Resolve the typed settings control once per session on the current page.
# Avoid compiling QML expressions or scanning the UI for each mouse event.
_ARROW = """(function(){
    let v=viewModel.currentSceneView;
    let m=v.sceneSettingsViewManager.commonSettingsModel.sourceModel;
    for(let i=0;i<m.rowCount();i++){
        let x=m.data(m.index(i,0),260);
        if(!x||!x.rowCount()||x.data(x.index(0,0),258)!=='Manipulators/Arrows step')continue;
        let b=x.data(x.index(0,0),261), u=b&&b.count()&&b.getUnit(0);
        if(!u || !String(u.qml).includes('BasicFloatButton'))break;
        let range=u.extraData.MinMaxValue;
        if(!range||Number(range[0])!==0.1||Number(range[1])!==1000)break;
        return u;
    }
    return null;
})()"""


def _set_arrow(unit,value):
    if not .1<=value<=1000:
        raise ValueError('Step outside the supported range')
    unit.setFloatValue(value)
    if not math.isclose(unit.property('value'),value,rel_tol=1e-6):
        raise _core.CapabilityError('Cannot verify manipulator step')


def _point_modes(domain):
    return tuple(domain.property(name) for name in ('editMode','coordinateMode','frameModificationMode'))


def _direction(delta):
    """Use camera right for XZ or signed camera up for a general displacement."""
    x,y,z = delta
    length = math.hypot(x,y,z)
    if not .1<=length<=1000:
        raise ValueError('Native translation requires 0.1 to 1000 scene units')
    h = math.hypot(x,z)
    if abs(y)<.0004:
        return 'Right',[-z/h,0.,x/h],length
    if h:
        sign = 1 if y>0 else -1
        eye = [-x/h*abs(y)/length*sign,h/length,-z/h*abs(y)/length*sign]
    else:
        eye = [0.,0.,1.]
    return 'Up' if y>0 else 'Down',eye,length


def _aim_error(cam,name,step,delta):
    """Estimate world error in the measured camera basis, including near-pole amplification."""
    x,y,z = (a-b for a,b in zip(cam['position'],cam['target']))
    h = math.hypot(x,z)
    if not math.isfinite(h) or h<1e-6 or not math.isfinite(y):
        return math.inf
    if name=='Right':
        predicted = (step*z/h,0.,-step*x/h)
    else:
        k = (step if name=='Up' else -step)/math.hypot(h,y)
        predicted = (-x/h*y*k,h*k,-z/h*y*k)
    return math.dist(predicted,delta)


def _translate(run,delta):
    name,axis,step = _direction(delta)
    unit,previous = run['items'][2],run['arrow']
    view = run['camera']
    cam = view['camera']
    eye = [a+700*b for a,b in zip(cam['target'],axis)]
    try:
        _set_arrow(unit,step)
        Scene.set_camera(eye,cam['target'])
        if run is not L._active or _core.view_scene()!=run['view'] or run.get('cancel'):
            raise RuntimeError('Manipulator interrupted')
        # Fall back only before dispatch. A changed pose is never retried.
        actual = Scene.viewports()[0]['camera']
        if not _aim_error(actual,name,unit.property('value'),delta)<=.0006:
            return False
        start_action,cpu = _now(),time.thread_time()
        _core.action('ManipulatorsController.Translator.Move '+name)
        done = _now()
        _stall(run['report'],'move_command',start_action,done,time.thread_time()-cpu)
        run['commands'].append(1000*(done-start_action))
    finally:
        if _core.view_scene()!=run['view']:
            raise RuntimeError('Page changed, inspect camera and arrow step')
        try:
            Scene.set_camera(cam['position'],cam['target'],cam['type'])
        finally:
            _set_arrow(unit,previous)
        if Scene.viewports()!=[view]:
            raise RuntimeError('Camera not restored exactly')
    return True


def _point_input(run,f):
    ds = run['ds']
    owners = ds.selector().selected().ordered_ids
    if len(owners)!=1 or str(owners[0])!=run['control']:
        raise ValueError('Selected point changed')
    data = Pose._data_id(ds,owners[0],'Transform','global_position')
    value = Pose._read_value(ds,data,f).reshape(3).tolist()
    if not all(map(math.isfinite,value)):
        raise ValueError('Non-finite control position')
    return (f,*value)


def _point_context(run):
    from . import Actions, Animation
    from shiboken6 import isValid
    switch,physics,unit,domain,manager,vp,trajectory,player = run['items']
    bounds = run['view'].animation_boundary()
    if run.get('outliner') and not _filter_matches(run['outliner']):
        raise ValueError('Temporary Outliner filter changed')
    if 'owned_range' in run:
        if _visible_range(bounds)!=run['owned_range']:
            raise ValueError('Timeline zoom changed')
        left = right = run['ds'].get_current_frame()
    else:
        left,right = run['first'],run['last']
    if (bounds.first_frame>run['first'] or bounds.last_frame<run['last']
            or bounds.first_visible_frame>left or bounds.last_visible_frame<right
            or len(Timeline.selection()['frames'])>1 or Animation.additive_layers()['count']
            or not all(map(isValid,run['items']))
            or vp.property('isTracking') is not False or vp.property('isAlignCameraLocked') is not False
            or trajectory.property('active') is not False or not trajectory.isVisible()
            or not switch.isVisible() or not physics.isVisible() or switch.activeTriggerButtonIndex()!=1
            or manager.property('isAutoPhysicsEnabled') is not False or player.property('isPlaying') is not False
            or Actions.ik_settings()['ExperimentalIkSolve'] or _point_modes(domain)!=run['modes']
            or any(v['active'] for v in Scene.cameras())
            or Scene.viewports()!=[run['camera']] or unit.property('value')!=run['arrow']
            or [str(o) for o in run['ds'].selector().selected().ordered_ids]!=[run['control']]):
        raise ValueError('Selection, settings, camera or manipulator changed')


def _point_edit(run,f,goal):
    from . import IK
    _point_context(run)
    ds,r = run['ds'],run['report']
    if _point_input(run,f)!=run['expected'][f]:
        raise ValueError('Controller changed or undone')
    current = run['expected'][f][1:]
    distance = math.dist(current,goal)
    if not math.isfinite(distance) or distance>1000:
        raise ValueError('Invalid point displacement')
    if 'drag' in run and 'released' not in run and distance<.1:
        r['small_moves'] += 1
        run['waiting_move'] = True
        return None
    if run.pop('waiting_move',False) and run['stamps'] and _now()-run['stamps'][-1]>1.5/r['fps']:
        run['input_gaps'] = run.get('input_gaps',0)+1
    if distance>.001:
        ctx = IK._Pose(f)
        ctx._validate_tracks([ctx.point(ds.selector().selected().ordered_ids[0])],False)
        if run.get('cancel') or _now()>=run['deadline']:
            raise TimeoutError('Interrupted before native translation')
        t,cpu = _now(),time.thread_time()
        if distance<.1 or not _translate(run,[b-a for a,b in zip(current,goal)]):
            if distance>=.1:
                r['alignment_fallbacks'] += 1
            r['fine_writes'] += 1
            Pose.set_transform(run['control'],position=goal,frame=f)
        end = _now()
        _stall(r,'native',t,end,time.thread_time()-cpu)
    actual = _point_input(run,f)
    if distance>.001 and actual!=run['expected'][f]:
        run['native'].append(1000*(end-t))
        r['writes'] += 1
        r['held_writes'] += int(run['held'])
    error = math.dist(actual[1:],goal)
    run['expected'][f] = actual
    r.update(goal=goal,actual=list(actual[1:]),before=list(current),peak_error=max(r['peak_error'],error))
    return error<=.001 and ds.get_current_frame()==f and _same_layout(run,ds)


def _point_items():
    switch,physics,trajectory = [],[],[]
    for item in _host._items(_host._window().contentItem()):
        if not item.isVisible():
            continue
        if item.metaObject().className().split('_QML')[0]=='AutoPhysics':
            physics.append(item)
        if item.metaObject().className().startswith('TrajectoryEditMode_'):
            trajectory.append(item)
        if (item.metaObject().indexOfProperty('switchName')>=0 and
                _host._eval('switchName',item)=='Manipulators.ActiveManipulator'):
            switch.append(item)
    if len(switch)!=1 or len(physics)!=1 or len(trajectory)!=1:
        raise ValueError('Show the main translation and physics toolbars')
    unit = _host._eval(_ARROW)
    if unit is None or not hasattr(unit,'setFloatValue') or not .1<=unit.property('value')<=1000:
        raise _core.CapabilityError('Unsupported arrow step control')
    return (switch[0],physics[0],unit,_host._eval('viewModel.currentSceneView.toolbarManager.domainState'),
            _host._eval('toolManager',physics[0]),
            _host._eval('viewModel.currentSceneView.viewportManager.activeViewport'),trajectory[0],
            _host._eval('viewModel.currentSceneView.timelineViewModel.topBar.playerContext'))


def _prepare_ui():
    """Move one Qt JavaScript collection into preflight. Keep context alive for PySide."""
    from PySide6.QtQml import QQmlEngine
    from shiboken6 import isValid
    context = QQmlEngine.contextForObject(_host._window())
    engine = context.engine() if context else None
    if engine is None or not isValid(engine):
        raise _core.CapabilityError('Qt UI engine unavailable')
    started = _now()
    engine.collectGarbage()
    return round(1000*(_now()-started),3)


def _outliner_filter():
    """Identify the current scene's name field, without touching other tabs or floating docks."""
    fields = [item for item in _host._items(_host._window().contentItem())
              if item.isVisible() and item.metaObject().className().startswith('OutlinerFilterPanel_')]
    if (len(fields)!=3 or not fields[0].x()<fields[1].x()<fields[2].x()
            or any(f.parentItem()!=fields[0].parentItem() for f in fields[1:])
            or any(f.property('text')!='' or f.hasActiveFocus() for f in fields)):
        raise ValueError('Show the docked Outliner and clear its three filters before using quiet_outliner')
    return fields[0],_host._eval('viewModel.currentSceneView.outlinerViewModel.proxyModel')


def _filter_matches(lease):
    from shiboken6 import isValid
    field,model,token = lease
    return (isValid(field) and isValid(model) and field.property('text')==token
            and model.rowCount()==0)


def _restore_outliner(lease,report):
    from shiboken6 import isValid
    field,model,token = lease
    report['outliner_restored'] = False
    if not isValid(field):
        raise RuntimeError('Outliner field no longer available. Inspect the original tab')
    current = field.property('text')
    if current==token:
        field.setProperty('text','')
    if field.property('text')!='':
        raise RuntimeError('Outliner filter changed. Inspect the original tab')
    report['outliner_restored'] = True


def _save_window(period,seconds):
    """Estimate a conflict only for a caller-confirmed interval and matching local log."""
    if period is None:
        return None
    import datetime
    from . import Jobs
    try:
        with Jobs._log().open('rb') as stream:
            stream.seek(max(0,stream.seek(0,2)-1048576))
            data = stream.read(1048576)
    except (OSError,KeyError):
        data = b''
    stamps = []
    for line in reversed(data.splitlines()):
        if line[23:]!=b' Autosaving...':
            continue
        try:
            dt = datetime.datetime.strptime(line[:23].decode('ascii'),'%Y-%m-%d %H:%M:%S,%f')
            stamps.append(dt.timestamp())
        except (ValueError,OSError,OverflowError):
            continue
        if len(stamps)==2:
            break
    if len(stamps)==2:
        gap = stamps[0]-stamps[1]
        age = time.time()-stamps[0]
        steps = round(gap/period)
        if 1<=steps<=4 and abs(gap-period*steps)<=1 and 0<=age<=period*2:
            remaining = period-age%period
            return dict(state='risk' if remaining<=seconds+3 or remaining>=period-3 else 'clear',
                        next_seconds=round(remaining,2))
    return dict(state='unknown',next_seconds=None)


def native_point(control,*,targets=None,first=None,horizontal=(1,0,0),vertical=(0,1,0),
                 scale=.025,depth_step=.35,fps=30,timeout=60,pace_display=True,prepare_ui=True,autosave_period=None,quiet_outliner=False,
                 timeline_window=0,pipeline=False,render_clock=False,parallel_limit=0,apply=False):
    """Move a selected rig point with view restoration. A timeline window reverses sequences. Pipeline overlaps rendering."""
    from . import IK, Viewport
    drag = targets is None
    if type(parallel_limit)!=int or parallel_limit not in (0,6,8) or parallel_limit and not render_clock:
        raise ValueError('Use parallel_limit=0 or a dedicated host with render_clock and 6 or 8')
    if type(render_clock)!=bool or render_clock and not pipeline:
        raise ValueError('render_clock requires a display-paced pipeline')
    if (type(timeline_window)!=int or timeline_window!=0 and not 8<=timeline_window<=900
            or type(pipeline)!=bool or pipeline and not pace_display):
        raise ValueError('Use timeline_window=0 or 8..900. Pipeline requires pace_display=True')
    if autosave_period is not None and (type(autosave_period)!=int or not 30<=autosave_period<=86400):
        raise ValueError('Confirm the host autosave interval in seconds')
    if (type(apply)!=bool or type(pace_display)!=bool or type(prepare_ui)!=bool or type(quiet_outliner)!=bool
            or _take is not None or _proxy is not None or not isinstance(control,str) or not control or type(scale) not in (int,float) or not 0<scale<=10
            or type(depth_step) not in (int,float) or not 0<=depth_step<=100
            or type(timeout) not in (int,float) or not 1<=timeout<=3600
            or (drag and first is not None) or (not drag and (first is None
                or not isinstance(targets,(list,tuple)) or not 2<=len(targets)<=900))):
        raise ValueError('Select one rig point and use a gesture or 2..900 consecutive targets and first')
    axes = _plane(horizontal,vertical)
    goals = [] if drag else [L.g.vector(v).tolist() for v in targets]
    F._guard()
    ds = _core.domain_scene()
    first = Pose._frame(first,ds)
    last = first if drag else Pose._frame(first+len(goals)-1,ds)
    initial,final = (max(0,first-1),max(1,first)) if drag else (first,last)
    _length(initial,final,1,fps)
    Pose._frame(final,ds)
    bounds = Timeline.info()
    if first<max(bounds['first'],bounds['visible_first']) or last>min(bounds['last'],bounds['visible_last']):
        raise ValueError('Set playback and visible ranges to include all targets and wait for interpolation')
    view,options,items = Scene.viewports(),Viewport.controls(),_point_items()
    if (len(view)!=1 or view[0]['mode'] not in ('PointController','AutoPosing')
            or any(v['active'] for v in Scene.cameras())
            or options['edit']!='frame' or options['coordinates']!='global'
            or options['manipulator']!='translate' or options['tracking'] or options['align_lock']
            or options['trajectory_edit'] or options['on_change']!='none'
            or len(Timeline.selection()['frames'])>1):
        raise ValueError('Use one untracked point or AutoPosing viewport, current frame, global translate and no auto-key')
    ctx = IK._Pose(first)
    obj = ctx.point(control)
    uid = str(obj)
    frames = range(first,last+1)
    ids = ctx._validate_tracks([obj],False)
    layout = L._layout(ds)
    if any(not set(frames)<=layout[str(k)] for k in ids):
        raise ValueError('Bake the driven tracks first')
    expected = LiveIK._positions(ds,[uid],frames)
    anchor = list(expected[first][1:])
    distances = [math.dist(expected[f][1:],g) for f,g in zip(frames,goals)]
    if any(d>1000 for d in distances):
        raise ValueError('Unsupported translation distance')
    opts = dict(control=uid,timeline_window=timeline_window,point_layout=_point_layout(ds),view=_core.view_scene(),first=first,last=last,camera=view[0],
                arrow=items[2].property('value'),items=items,modes=_point_modes(items[3]),ds=ds)
    _point_context(opts)
    lease = (*_outliner_filter(),'CT_'+uuid.uuid4().hex) if quiet_outliner else None
    clock = _FrameClock() if render_clock else None
    schedule = _Schedule(parallel_limit) if parallel_limit else None
    duration = timeout if drag else len(goals)/fps+int(bool(timeline_window))
    window = _save_window(autosave_period,duration)
    if not apply:
        return dict(state='preview',first=first,last_frame=last,anchor=anchor,writes=0,
                    quiet_outliner=quiet_outliner,timeline_window=timeline_window,pipeline=pipeline,render_clock=render_clock,
                    parallel_limit=parallel_limit,order='current' if drag else 'descending' if timeline_window else 'ascending',save_window=window,fine_steps=sum(.001<d<.1 for d in distances))
    if window and window['state']!='clear':
        raise ValueError('Unconfirmed or conflicting autosave window. Inspect preview before starting')
    outside = LiveIK._outside(ds,first,last)
    prepare_ms = _prepare_ui() if prepare_ui else 0.
    if opts['view']!=_core.view_scene() or ds!=_core.domain_scene():
        raise RuntimeError('Page changed during preparation')
    _point_context(opts)
    if window:
        window = _save_window(autosave_period,duration)
        if window['state']!='clear':
            raise ValueError('Autosave window changed during preparation')
    start(initial,final,scrub=drag,fps=fps,timeout=timeout)
    run = L._active
    run['timer'].setInterval(1)
    run.update(tick=_joint_tick,frame=ds.get_current_frame(),goals=goals,expected=expected,commands=[],
               swap_wait=1.5/fps if pace_display else 0.,late=[],native=[],outside=outside,
               layout=layout,next_due=0.,**opts)
    run['report'].update(mode='point_drag' if drag else 'point_sequence',first=first,last_frame=last,
                         quiet_outliner=quiet_outliner,timeline_window=timeline_window,pipeline=pipeline,
                         order='current' if drag else 'descending' if timeline_window else 'ascending',range_changes=0,
                         render_clock=render_clock,warmup_swaps=0,
                         save_window=window,prepare_ui_ms=prepare_ms,window_active=run['window'].isActive(),
                         stall_count=0,worst_stalls=[],pace_display=pace_display,peak_error=0.,held_writes=0,
                         anchor=anchor,small_moves=0,fine_writes=0,alignment_fallbacks=0,requested=None if drag else len(goals))
    if drag:
        run.update(drag=True,axes=axes,scale=scale,depth=0.,depth_step=depth_step,input_ms=[],swap_ms=[])
        run['report'].update(wheel_events=0,shift_events=0,depth=0.,merged=0)
    try:
        if schedule:
            run['schedule'] = schedule
            schedule.enter(run['report'])
        if clock:
            run['clock'] = clock
            clock.attach(run['window'])
        if pipeline:
            _prepare_display(run)
        if timeline_window:
            run['original_range'] = run['owned_range'] = _visible_range(run['view'].animation_boundary())
        if lease:
            field,model,token = lease
            if field.property('text')!='':
                raise RuntimeError('Outliner changed during preparation')
            run['outliner'] = lease
            if not field.setProperty('text',token) or not _filter_matches(lease):
                raise RuntimeError('Cannot isolate Outliner rows')
            _point_context(run)
        if timeline_window:
            end = min(run['size']-1,last+(timeline_window//2 if drag else 1))
            end = min(end,run['original_range'][1])
            left = max(run['original_range'][0],end-timeline_window+1)
            _move_range(run,left,min(run['original_range'][1],left+timeline_window-1))
            run['report']['range_changes'] = int(run['owned_range']!=run['original_range'])
            if not drag:
                ds.set_current_frame(last)
                run['frame'] = last
                run['ready_at'] = _now()+1.
                run['report']['state'] = 'preparing'
            if pipeline:
                run['ready_at'] = _now()+1.
                run['window'].update()
    except Exception:
        if run is L._active:
            L._close('start_failed')
        raise
    return status()
