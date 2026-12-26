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
    if 'take' in run:
        r.update(solve_ms=F._stats(run['solve']),recorded=len(run['take']['goals']))
        if state=='completed' and r['lost_slots']:
            state = 'degraded'
        run['take']['state'] = state
    if r['swaps']:
        r['long_swaps'] = sum((b-a)>1.5/r['fps'] for a,b in zip(run['swaps'],run['swaps'][1:]))
    L._close(state)


def _index(first,last,x,width):
    return first+round(max(0.,min(1.,x/width))*(last-first))


def _slot(origin,now,fps,current):
    return max(current,int((now-origin)*fps))


def _controls(run):
    from PySide6.QtCore import QObject,QEvent,Qt
    class Scrub(QObject):
        def eventFilter(self,window,event):
            if run is not L._active or window!=run['window']:
                return False
            kind = event.type()
            if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
                if event.modifiers()!=Qt.KeyboardModifier.AltModifier:
                    return False
                if 'take' in run and 'released' in run:
                    return False
                run['held'] = True
            elif not run['held'] or kind not in (QEvent.Type.MouseMove,QEvent.Type.MouseButtonRelease):
                return False
            if kind==QEvent.Type.MouseButtonRelease:
                if event.button()!=Qt.MouseButton.LeftButton:
                    return False
                run['held'] = False
                run['released'] = _now()
            r = run['report']
            r['events'] += 1
            width = max(1,window.width())
            run['fraction'] = max(0.,min(1.,event.position().x()/width))
            run['requested'] = _index(r['first'],r['last_frame'],event.position().x(),width)
            return True
    return Scrub(run['window'])


def start(first,last,*,cycles=1,fps=30,scrub=False,timeout=120,channel=None,session=None):
    """Display existing evaluated frames in order or scrub via Alt+left drag. No key writes."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    count = _length(first,last,cycles,fps)
    if (type(scrub)!=bool or (channel is None)!=(session is None)
            or type(timeout) not in (int,float) or not 1<=timeout<=3600
            or scrub and (channel is not None or cycles!=1)):
        raise ValueError('Use a bounded local scrub or an ordered loop')
    F._guard()
    ds,window = _core.domain_scene(),_host._window()
    Pose._frame(last,ds)
    if not window.isExposed():
        raise RuntimeError('Show the Cascadeur viewport first')
    r = dict(active=True,state='armed',first=first,last_frame=last,fps=fps,events=0,
             requested=count,shown=0,confirmed=0,misses=0,swapped=0,writes=0,
             mode='scrub' if scrub else 'display',session=session)
    run = dict(display=True,ds=ds,view=_core.view_scene(),window=window,report=r,
               tick=_tick,paused=False,running=False,subscriptions=[],path=Scene.current()['path'],
               size=ds.data_viewer().get_animation_size(),deadline=_now()+timeout,held=False,
               requested=None,origin=None,stamps=[],swaps=[],cost=[],acks=[],peer=None)
    if channel is not None:
        run['peer'],run['sample'] = _connect(channel,session,first,last,cycles,fps,ds)

    def swapped():
        if run is L._active and r['swapped']<r['shown']:
            run['swaps'].append(_now())
            r['swapped'] = r['shown']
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
        if r['swapped']<i:
            return
        if (not scrub and i==r['requested']) or (take and (i==take['limit'] or 'release_seek_ms' in r)):
            return _finish(run,'completed')
        if scrub and run['requested'] is None:
            return
        if run['origin'] is None:
            run['origin'] = now
        slot = i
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
        f = run['requested'] if scrub else r['first']+i%(r['last_frame']-r['first']+1)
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
            run['acks'].append(run['peer'].send(i+1,run['sample'](f)))
            r['confirmed'] += 1
        if (not scrub or take) and _now()>due+1/r['fps']:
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
