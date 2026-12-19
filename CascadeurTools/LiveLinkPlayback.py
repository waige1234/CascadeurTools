"""Same-machine preview for an already bound UE Level Sequence.

Load this file via runpy in UE. No import-time host dependencies. On Windows a
single named mapping carries only frame numbers and acknowledgments. In native
mode the official Live Link plugin alone drives the cursor. In local mode both
roles must already have matching clips; no socket is opened by this module.
"""
import copy
import math
import mmap
import re
import secrets
import struct
import sys
import time

_clock = time.perf_counter_ns
_SLOT = '_cascadeur_tools_preview_v1'
_SETTING = 'bThrottleCPUWhenNotForeground'
# Single producer per aligned word, one outstanding request. Header is immutable.
_HEADER = struct.Struct('<4sIIII')
_REQUEST, _ACK = 24, 32
_STOP, _DONE = 0xffffffff, 0xfffffffe


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _params(first, last, fps, timeout):
    if not (all(type(n) is int for n in (first, last, fps)) and
            0 <= first < last <= 10000000 and 1 <= fps <= 120 and
            type(timeout) in (int, float) and 1 <= timeout <= 120 and last-first < fps*timeout):
        raise ValueError('Expected an integer frame range and rate within the 1–120 s deadline')


def _mapping(ticket):
    if not re.fullmatch('[a-f0-9]{32}', ticket):
        raise ValueError('Expected the receiver ticket')
    return mmap.mmap(-1, 64, tagname='Local\\CascadeurTools_'+ticket)


def _read(buf, offset):
    return struct.unpack_from('<I', buf, offset)[0]


def _put(buf, offset, value):
    struct.pack_into('<I', buf, offset, value)


def _arc(a, b):
    norm = math.hypot(*a)*math.hypot(*b)
    if not math.isfinite(norm) or norm < 1e-9:
        raise ValueError('Bad rotation')
    return math.degrees(2*math.acos(min(1., abs(sum(x*y for x,y in zip(a,b)))/norm)))


def _quat(q):
    return [q.x, q.y, q.z, q.w]


def _session():
    return getattr(sys, _SLOT, None)


def status():
    """Local process only. Returns the last report including timings."""
    s = _session()
    return copy.deepcopy(s['report']) if s else dict(active=False)


def stop():
    """Stop on this host, signal the peer and restore settings. Does not stop native UDP."""
    s = _session()
    if s and s['report']['active']:
        s['close']('cancelled')
    return status()


def _session_start(role, timeout, done):
    current = _session()
    _require(not current or not current['report']['active'], 'Preview already active in this process')
    _require(done is None or callable(done), 'Expected completion callback')
    report = dict(role=role, start=_clock(), active=True, events=[])
    s = dict(report=report, deadline=report['start']+int(1e9*timeout))

    def close(reason):
        if not report['active']:
            return
        report.update(active=False, end=_clock(), reason=reason)
        errors = []
        def attempt(fn):
            try:
                fn()
            except Exception as exc:
                errors.append(repr(exc))
        if 'unregister' in s:
            attempt(s.pop('unregister'))
        if 'restore' in s:
            attempt(s.pop('restore'))
        if 'buf' in s:
            buf = s.pop('buf')
            if reason != 'complete' and s.get('attached'):
                attempt(lambda: _put(buf, _ACK if role=='ue' else _REQUEST, _STOP))
            attempt(buf.close)
        if errors:
            report['cleanup_errors'] = errors
        if done is not None:
            attempt(lambda: done(report))
            if errors:
                report['cleanup_errors'] = errors
        s.pop('close', None)

    s['close'] = close
    setattr(sys, _SLOT, s)
    return s


def _tick(s, advance):
    def callback(*args):
        if not s['report']['active'] or s.get('busy'):
            return
        s['busy'] = True
        try:
            now = _clock()
            if now >= s['deadline']:
                s['close']('timeout')
            else:
                advance(now)
        except Exception as exc:
            s['report']['error'] = repr(exc)
            if s['report']['active']:
                s['close']('error')
        finally:
            s['busy'] = False
    return callback


def _boost(u, s):
    settings = u.find_object(None, '/Script/UnrealEd.Default__EditorPerformanceSettings')
    old = settings.get_editor_property(_SETTING)
    report = s['report']
    report['throttle_before'] = old

    def set_flag(value):
        settings.set_editor_property(_SETTING, value, u.PropertyAccessChangeNotifyMode.NEVER)
        _require(settings.get_editor_property(_SETTING)==value, 'UE throttle setting did not apply')

    def restore():
        if old and not settings.get_editor_property(_SETTING):
            set_flag(old)
        report['throttle_after'] = settings.get_editor_property(_SETTING)

    s['restore'] = restore
    if old:
        set_flag(False)


def _sequence(u, seq):
    ed = u.LevelSequenceEditorBlueprintLibrary
    _require(seq and ed.get_current_level_sequence()==seq and ed.get_focused_level_sequence()==seq
             and not ed.is_playing() and not u.get_editor_subsystem(u.UnrealEditorSubsystem).get_game_world(),
             'Requires the same paused root sequence outside PIE')
    return ed


def _ue_run(u, s, advance, boost):
    callback = _tick(s, advance)
    handle = u.register_slate_post_tick_callback(callback)
    s['unregister'] = lambda: u.unregister_slate_post_tick_callback(handle)
    if boost:
        _boost(u, s)


def edit_window(sequence, seconds=10, *, done=None, confirm=False):
    """Temporarily allow UE background evaluation for live edits. No playback."""
    import unreal as u
    if confirm is not True or type(seconds) not in (float,int) or not 1 <= seconds <= 60:
        raise ValueError('Confirm a 1–60 s UE edit window')
    _sequence(u, sequence)
    s = _session_start('edits', seconds, done)
    try:
        _ue_run(u, s, lambda now: _sequence(u, sequence), True)
        return dict(active=True, seconds=seconds)
    except Exception:
        s['close']('setup_error')
        raise


def listen(sequence, bindings, first, last, fps=30, *, mode='native', timeout=30,
           tolerance=.05, boost=False, done=None):
    """UE. Pass [(binding_proxy, anim_sequence, bone_names), ...] at 1:1 frame alignment.

    The open sequence must be paused. Explicit boost=True temporarily disables
    background throttling. Returns a one-use ticket for native/local. In cached
    mode start only this side, after animation transfer. No assets are modified.
    """
    import unreal as u
    _params(first,last,fps,timeout)
    if (mode not in ('native','local','cached') or type(boost)!=bool or not isinstance(bindings,(list,tuple))
            or not bindings or type(tolerance) not in (float,int) or not 0 < tolerance <= 1):
        raise ValueError('Invalid mode, bindings, tolerance or boost')
    ed = _sequence(u, sequence)
    rate = sequence.get_display_rate()
    _require(rate.numerator==fps*rate.denominator and sequence.get_playback_start() <= first
             and last < sequence.get_playback_end(), 'Check display rate and playback range')
    def subjects():
        return sorted(str(k.subject_name.name) for k in
                      u.LiveLinkBlueprintLibrary.get_live_link_subjects(True,True))
    initial = subjects()
    if mode=='native':
        _require(len(initial)>=len(bindings),'Missing native subjects')
    if mode=='local':
        _require(not initial,'Unlink native subjects before local playback')
    targets = []
    lib = u.AnimationLibrary
    for binding, clip, bones in bindings:
        bid = sequence.get_binding_id(binding)
        obj, = ed.get_bound_objects(bid)
        comp = obj.get_component_by_class(u.SkeletalMeshComponent)
        tracks = set(map(str, lib.get_animation_track_names(clip)))
        sections = [section for track in binding.get_tracks()
                    if isinstance(track,u.MovieSceneSkeletalAnimationTrack)
                    for section in track.get_sections() if section.is_active()
                    and section.get_editor_property('params').animation==clip]
        _require(comp and len(sections)==1 and isinstance(bones,(list,tuple)) and bones and
                 lib.get_num_keys(clip)>last and all(b in tracks and comp.get_bone_index(b)>=0 for b in bones),
                 'Invalid clip, binding or bones')
        targets.append((bid,obj,comp,sections[0],clip,tuple(bones)))
    _require(len({obj.get_path_name() for _,obj,*_ in targets})==len(targets),'Repeated actor')

    def sample():
        return [_quat(c.get_socket_transform(b, u.RelativeTransformSpace.RTS_PARENT_BONE_SPACE).rotation)
                for _,_,c,_,_,bones in targets for b in bones]

    s = _session_start('ue', timeout, done)
    report = s['report']
    report.update(mode=mode, first=first, last=last, fps=fps, forced=0, misses=0,
                  clips=[clip.get_path_name() for _,_,_,_,clip,_ in targets])
    try:
        s['index'] = 0
        ticket = None
        if mode!='cached':
            ticket = secrets.token_hex(16)
            buf = s['buf'] = _mapping(ticket)
            _require(not any(buf[:]), 'Mapping already exists')
            _HEADER.pack_into(buf,0,b'CTP1',first,last,fps,int(mode=='local'))
            s['attached'] = True

        def advance(now):
            _sequence(u, sequence)
            if mode=='cached':
                if now < report['start']+500000000:
                    return
                origin = s.setdefault('origin', now)
                if now < origin+s['index']*1000000000//fps:
                    return
                req = s['index']+1
            else:
                req = _read(buf,_REQUEST)
            if req==_STOP:
                s['close']('peer_stopped')
                return
            if req==_DONE and s['index']==last-first+1:
                s['close']('complete')
                return
            if req==s['index']:
                return
            _require(req==s['index']+1 and req<=last-first+1,'Out of order request')
            _require(subjects()==initial, 'Live Link subjects changed')
            f = first+req-1
            pos = ed.get_global_position()
            if pos.frame.frame_number.value!=f or abs(pos.frame.sub_frame)>1e-5:
                if mode=='native':
                    return
                ed.set_global_position(u.MovieSceneSequencePlaybackParams(frame=u.FrameTime(u.FrameNumber(f))))
                pos = ed.get_global_position()
                if pos.frame.frame_number.value!=f or abs(pos.frame.sub_frame)>1e-5:
                    return
            for bid,obj,c,section,clip,_ in targets:
                _require(list(ed.get_bound_objects(bid))==[obj] and obj.get_component_by_class(u.SkeletalMeshComponent)==c
                         and section.is_active() and section.get_editor_property('params').animation==clip,
                         'Binding changed')
            expected = [_quat(lib.get_bone_pose_for_frame(clip,b,f,False).rotation)
                        for _,_,_,_,clip,bones in targets for b in bones]
            actual = sample()
            def error():
                return max(_arc(a,b) for a,b in zip(actual,expected))
            if error()>tolerance:
                # Setting the same position requests ForceEvaluate in UE 5.8.
                report['forced'] += 1
                ed.set_global_position(pos)
                actual = sample()
                if error()>tolerance:
                    report['misses'] += 1
                    return
            actual_pos = ed.get_global_position().frame
            _require(actual_pos.frame_number.value==f and abs(actual_pos.sub_frame)<=1e-5,'Cursor changed')
            report['events'].append([now,actual_pos.frame_number.value,actual,_clock(),error()])
            s['index'] = req
            if mode=='cached':
                if f==last:
                    s['close']('complete')
            else:
                _put(buf,_ACK,req)

        _ue_run(u, s, advance, boost)
        return ticket if ticket else dict(mode=mode,active=True)
    except Exception:
        s['close']('setup_error')
        raise


def play(ticket, first, last, fps=30, *, mode='native', timeout=20, done=None):
    """Cascadeur. Advance the paused scene without running the native Play action."""
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QGuiApplication
    from . import Timeline, IKConstraints, _core, _host
    _params(first,last,fps,timeout)
    scene = _core.app().current_scene()
    ds = _core.domain_scene()
    p = Timeline.playback()
    _require(mode in ('native','local') and not p['playing'] and p['frame']==first and
             fps==p['fps'] and last<Timeline.info()['frame_count'] and not _host.dialog()
             and not IKConstraints.status()['active'],
             'Pause at the first frame and check range, rate and mode')
    s = _session_start('cascadeur',timeout,done)
    r = s['report']
    r.update(mode=mode,first=first,last=last,fps=fps)
    try:
        buf = s['buf'] = _mapping(ticket)
        _require(_HEADER.unpack_from(buf)==(b'CTP1',first,last,fps,int(mode=='local'))
                 and not _read(buf,_REQUEST) and not _read(buf,_ACK), 'Receiver missing or mismatched')
        s.update(attached=True,index=0)
        timer = QTimer(_host._window())
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        def unregister():
            timer.stop()
            timer.deleteLater()
        s['unregister'] = unregister

        def advance(now):
            ack = _read(buf,_ACK)
            if ack==_STOP:
                s['close']('peer_stopped')
                return
            idx = s['index']
            _require(_core.app().current_scene()==scene and ds.get_current_frame()==first+max(0,idx-1),
                     'Scene or frame changed')
            if ack!=idx:
                return
            if idx>last-first:
                _put(buf,_REQUEST,_DONE)
                s['close']('complete')
                return
            if idx and now<s['origin']+idx*1000000000//fps:
                return
            _require(not Timeline.playback()['playing'] and QGuiApplication.modalWindow() is None,
                     'Playback or dialog opened')
            f = first+idx
            start = _clock()
            if not idx:
                s['origin'] = start
            else:
                ds.set_current_frame(f)
            _require(ds.get_current_frame()==f,'Frame rejected')
            s['index'] += 1
            r['events'].append([start,f,_clock(),QGuiApplication.applicationState()==Qt.ApplicationState.ApplicationActive])
            _put(buf,_REQUEST,idx+1)

        timer.timeout.connect(_tick(s,advance))
        timer.start(2)
        return dict(active=True,mode=mode,first=first,last=last)
    except Exception:
        s['close']('setup_error')
        raise
