"""Same-machine preview for an already bound UE Level Sequence.

Load this file via runpy in UE. No import-time host dependencies. On Windows a
playback mapping carries only frame numbers and acknowledgments. In native
mode the official Live Link plugin alone drives the cursor. In local mode both
roles must already have matching clips; no socket is opened by this module.
An independent opt-in editing session sends local pose samples to preview clips.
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
    with memoryview(buf).cast('I') as words:
        return words[offset // 4]


def _put(buf, offset, value):
    # On Windows x64 publish one aligned 32-bit word. struct.pack_into first
    # clears its destination, briefly exposing a false zero to the peer.
    with memoryview(buf).cast('I') as words:
        words[offset // 4] = value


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
        for event,listener in s.pop('observers',[]):
            attempt(lambda: event.remove_callable(listener))
        if 'restore' in s:
            attempt(s.pop('restore'))
        if 'edit_buf' in s:
            buf = s.pop('edit_buf')
            if reason != 'complete' and s.get('attached'):
                attempt(lambda: _put(buf, _SEEN if role=='ue' else _SENT, _STOP))
            attempt(buf.close)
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


# Local pose messages use a different name and format from cursor-only playback.
# Only numeric samples cross the mapping. The receiver owns all asset references.
_EDIT_HEADER = struct.Struct('<4sII32s')
_SENT, _SEEN, _TIME, _DATA = 48, 56, 64, 80
_EDIT_SIZE = _DATA + 256*40
_SAMPLE = struct.Struct('<10f')


def _schema(sources, frame):
    import hashlib
    import json
    _require(type(frame) is int and 0 <= frame <= 10_000_000, 'Invalid edit frame')
    _require(isinstance(sources,(list,tuple)) and 1 <= len(sources) <= 256
             and all(isinstance(k,str) and k.strip() for k in sources)
             and len(set(sources))==len(sources), 'Pass 1–256 unique ordered source joint names or UUIDs')
    return (b'CTE1',frame,len(sources),hashlib.sha256(json.dumps(list(sources)).encode()).digest())


def _edit_map(ticket):
    if not isinstance(ticket,str) or not re.fullmatch('[a-f0-9]{32}',ticket):
        raise ValueError('Expected a fresh UE edit ticket')
    return mmap.mmap(-1,_EDIT_SIZE,tagname='Local\\CascadeurToolsEdit_'+ticket)


def _checked(values):
    _require(len(values)==10 and all(math.isfinite(v) and abs(v)<1e8 for v in values)
             and abs(math.hypot(*values[3:7])-1)<.001,'Invalid translation, rotation or scale')
    return tuple(values)


def _ue_sample(position, rotation, scale):
    # Cascadeur local wxyz -> UE local xyzw for the matched mannequin axes.
    x,y,z = position
    w,i,j,k = rotation
    return _checked((float(x),-float(y),float(z),-i,j,-k,w,*map(float,scale)))


def _different(a,b):
    return (math.dist(a[:3],b[:3]) > .00001 or math.dist(a[7:],b[7:]) > .00001
            or _arc(a[3:7],b[3:7]) > .0001)


def _unpack_transform(t):
    p,q,v = t.translation,t.rotation,t.scale3d
    return _checked((p.x,p.y,p.z,q.x,q.y,q.z,q.w,v.x,v.y,v.z))


def _same_pose(a,b):
    return (math.dist(a[:3],b[:3]) < .001 and _arc(a[3:7],b[3:7]) < .01
            and math.dist(a[7:],b[7:]) < .0001)


def _source_pose(u,clip,bones,frame):
    # AnimationLibrary defaults to retargeted samples. Writing those back
    # would bake the skeleton's translation overrides across the entire clip.
    options = u.AnimPoseEvaluationOptions(evaluation_type=u.AnimDataEvalType.SOURCE,
                                          should_retarget=False,retrieve_additive_as_full_pose=False)
    pose = u.AnimPoseExtensions.get_anim_pose_at_frame(clip,frame,options)
    _require(pose.is_valid(),'Invalid source pose')
    return [u.AnimPoseExtensions.get_bone_pose(pose,b) for b in bones]


def _track_cache(u,clip,bones):
    """Read each clip once. The UE change delegate invalidates concurrent edits."""
    lib = u.AnimationLibrary
    count = lib.get_num_keys(clip)
    bones = list(bones)
    _require(lib.get_additive_animation_type(clip)==u.AdditiveAnimationType.AAT_NONE,
             'Additive clips are not supported')
    _require(0<count and count*len(bones)<=65536, 'Oversized track patch')
    columns = [[] for _ in bones]
    for i in range(count):
        poses = _source_pose(u,clip,bones,i)
        _require(len(poses)==len(bones),'Incomplete track read')
        for values,t in zip(columns,poses):
            values.append(t)
    return {b:([v.translation for v in col],[v.rotation for v in col],[v.scale3d for v in col])
            for b,col in zip(bones,columns)}


def _ue_write(u,clip,frame,updates,cache,guard):
    controller = clip.controller
    guard()
    controller.open_bracket('Live pose on temporary preview',False)
    try:
        for name,sample in updates.items():
            guard()
            p,q,scale = cache[name]
            p[frame] = u.Vector(*sample[:3])
            q[frame] = u.Quat(*sample[3:7])
            scale[frame] = u.Vector(*sample[7:])
            _require(controller.set_bone_track_keys(name,p,q,scale,False),'Track write failed: '+name)
    finally:
        controller.close_bracket(False)


def listen_edits(sequence, bindings, frame, *, timeout=45, boost=False, confirm=False, done=None):
    """UE. Explicit temporary clips only. Patches selected local tracks on a single frame.

    bindings = [(binding, clip, {UE_bone: Cascadeur_joint_or_uuid, ...}), ...].
    The clips must already be aligned. This writes keys without UE undo or save.
    Do not concurrently edit the clips. Stop the native link before use.
    """
    import unreal as u
    _require(confirm is True and type(boost)==bool and type(timeout) in (float,int)
             and 1<=timeout<=120 and type(frame)==int and frame>=0 and bindings,
             'Confirm writing temporary clips and check frame and timeout')
    ed = _sequence(u,sequence)
    lib = u.AnimationLibrary
    targets, sources = [], []
    rate = sequence.get_display_rate()
    _require(sequence.get_playback_start()<=frame<sequence.get_playback_end(),
             'Frame outside sequence')
    def active_sections(binding):
        return [section for track in binding.get_tracks()
                if isinstance(track,u.MovieSceneSkeletalAnimationTrack)
                for section in track.get_sections() if section.is_active()
                and section.get_start_frame()<=frame<section.get_end_frame()]
    bindings = list(bindings)
    for binding,clip,links in bindings:
        _require(isinstance(links,dict) and links and all(isinstance(b,str) and b for b in links),
                 'Expected a nonempty target to source dictionary')
        bid = sequence.get_binding_id(binding)
        obj, = ed.get_bound_objects(bid)
        comp = obj.get_component_by_class(u.SkeletalMeshComponent)
        sections = active_sections(binding)
        tracks = set(map(str,lib.get_animation_track_names(clip)))
        count = lib.get_num_keys(clip)
        _require(len(sections)==1 and sections[0].get_start_frame()==0
                 and count>frame and count*len(links)<=65536 and rate.numerator>0
                 and abs(lib.get_sequence_length(clip)*rate.numerator/rate.denominator-count+1)<.01
                 and comp and all(n in tracks and comp.get_bone_index(n)>=0 for n in links),
                 'Require aligned clips, existing tracks and a bound mesh')
        targets.append((bid,obj,comp,sections[0],clip,tuple(links),count))
        sources.extend(links.values())
    _require(sum(len(t[5])*t[6] for t in targets)<=65536, 'Session exceeds track cache limit')
    _require(len({c.get_path_name() for _,_,_,_,c,_,_ in targets})==len(targets)
             and len({o.get_path_name() for _,o,*_ in targets})==len(targets),'Use unique actors and clips')
    schema = _schema(sources,frame)

    def check():
        _sequence(u,sequence)
        pos = ed.get_global_position()
        current = sequence.get_display_rate()
        _require((rate.numerator,rate.denominator)==(current.numerator,current.denominator)
                 and sequence.get_playback_start()<=frame<sequence.get_playback_end(),
                 'Sequence time mapping changed')
        _require(not u.LiveLinkBlueprintLibrary.get_live_link_subjects(True,True)
                 and pos.frame.frame_number.value==frame and abs(pos.frame.sub_frame)<1e-5,
                 'Unlink subjects and pause UE on the specified frame')
        for (binding,_,_), (bid,obj,c,section,clip,_,count) in zip(bindings,targets):
            _require(active_sections(binding)==[section], 'Animation section removed or overlapped')
            params = section.get_editor_property('params')
            _require(list(ed.get_bound_objects(bid))==[obj] and obj.get_component_by_class(u.SkeletalMeshComponent)==c
                     and section.is_active() and params.animation==clip and lib.get_num_keys(clip)==count
                     and section.get_start_frame()==0 and section.get_end_frame()>frame
                     and not params.reverse and abs(params.play_rate.to_fixed_play_rate()-1)<1e-6
                     and params.start_frame_offset.value==params.first_loop_start_frame_offset.value
                     ==params.end_frame_offset.value==0,
                     'Binding, time mapping or clip changed')
        return pos

    check()
    s = _session_start('ue',timeout,done)
    report = s['report']
    report.update(mode='edits',frame=frame,sources=sources,tracks_written=0)
    try:
        caches = {}
        observers = s['observers'] = []
        def changed(kind,model,payload):
            if not s.get('writing'):
                s['invalidated'] = True
        for _,_,_,_,clip,names,_ in targets:
            event = clip.data_model_interface.get_editor_property('ModifiedEventDynamic')
            event.add_callable(changed)
            observers.append((event,changed))
            _require(event.contains_callable(changed),'UE model observer unavailable')
            caches[clip.get_path_name()] = _track_cache(u,clip,names)
        report['prepared'] = _clock()
        ticket = secrets.token_hex(16)
        buf = s['edit_buf'] = _edit_map(ticket)
        _require(not any(buf[:]),'Edit mapping already exists')
        _EDIT_HEADER.pack_into(buf,0,*schema)
        s.update(attached=True,index=0)

        def advance(now):
            _require(not s.get('invalidated'),'UE clip changed outside this session')
            req = _read(buf,_SENT)
            if req==_STOP:
                s['close']('peer_stopped')
                return
            if req==_DONE:
                _require(s['index']>0, 'No pose samples')
                s['close']('complete')
                return
            if req==s['index']:
                return
            _require(req==s['index']+1 and req<=32, 'Out of order pose')
            pos = check()
            sent, = struct.unpack_from('<Q',buf,_TIME)
            samples = [_checked(_SAMPLE.unpack_from(buf,_DATA+i*_SAMPLE.size)) for i in range(len(sources))]
            changes = []
            offset = 0
            for _,_,_,_,clip,names,_ in targets:
                old = _source_pose(u,clip,names,frame)
                _require(len(old)==len(names),'Missing pose')
                patch = {b:v for b,t,v in zip(names,old,samples[offset:]) if _different(_unpack_transform(t),v)}
                changes.append((clip,patch))
                offset += len(names)
            def guard():
                _require(not s.get('invalidated') and _clock()<s['deadline']
                         and _read(buf,_SENT)==req, 'Edit cancelled, expired or invalidated')
            for clip,patch in changes:
                if patch:
                    s['writing'] = True
                    try:
                        _ue_write(u,clip,frame,patch,caches[clip.get_path_name()],guard)
                    finally:
                        s['writing'] = False
                    report['tracks_written'] += len(patch)
            ed.set_global_position(pos)
            actual = []
            for _,_,c,_,clip,names,_ in targets:
                for bone,t in zip(names,_source_pose(u,clip,names,frame)):
                    val = _unpack_transform(t)
                    _require(_same_pose(val,samples[len(actual)]),'UE key mismatch: '+bone)
                    actual.append(_quat(c.get_socket_transform(bone,u.RelativeTransformSpace.RTS_PARENT_BONE_SPACE).rotation))
            error = max(_arc(a,b[3:7]) for a,b in zip(actual,samples))
            _require(error<=.05, 'Actor mismatch, check retargeting and overrides')
            check()
            guard()
            report['events'].append(dict(step=req,sent=sent,received=now,verified=_clock(),
                                         rotation_error=error,rotations=actual))
            s['index'] = req
            _put(buf,_SEEN,req)
        _ue_run(u,s,advance,boost)
        return dict(ticket=ticket,sources=sources,frame=frame)
    except Exception:
        s['close']('setup_error')
        raise


def _channels(ds,sources):
    from . import Pose,Skeleton
    channels = []
    for ref in sources:
        oid = Skeleton.resolve(ref,ds)
        _require(not ds.behaviour_viewer().get_behaviour_by_name(oid,'Joint').is_null(),
                 'Source is not a joint: '+ref)
        channels.append(tuple(Pose._data_id(ds,oid,'Transform','local_'+field)
                              for field in ('position','rotation','scale')))
    _require(len(set(channels))==len(channels),'Duplicate joint mapping')
    return channels


def _capture_edit(ds,channels,frame):
    from . import Pose
    result = []
    for p,q,v in channels:
        result.append(_ue_sample(Pose._read_value(ds,p,frame),
                                 Pose._quaternion(Pose._read_value(ds,q,frame)),
                                 Pose._read_value(ds,v,frame)))
    return result


def _exchange(s,values,started):
    report = s['report']
    req = len(report['events'])+1
    buf = s['edit_buf']
    _require(_read(buf,_SEEN)==req-1 and _clock()<s['deadline'],'Receiver stopped or timed out')
    for i,val in enumerate(values):
        _SAMPLE.pack_into(buf,_DATA+i*_SAMPLE.size,*val)
    struct.pack_into('<Q',buf,_TIME,started)
    event = dict(step=req,start=started,published=_clock())
    report['events'].append(event)
    _put(buf,_SENT,req)
    deadline = min(s['deadline'],_clock()+750_000_000)
    while True:
        ack = _read(buf,_SEEN)
        now = _clock()
        _require(ack in (req-1,req) and now<deadline,
                 'UE did not verify pose in time. Check both hosts for partial changes before continuing')
        if ack==req:
            event['confirmed'] = now
            return
        time.sleep(.0007)


def send_edits(ticket, sources, frame, *, steps=None, confirm=False):
    """Cascadeur. Send an existing pose, or edit absolute poses in one undo step.

    Use **listen_edits_result on the sender. steps is a list of 1–32 lists
    in Pose.set_transforms format, for one paused frame. UE preview samples
    are provisional until this call returns and the UE report is complete.
    A failed exchange can leave partial edits. Never automatically replay.
    """
    entered = _clock()
    from . import Pose, Timeline, IKConstraints, _core, _host
    schema = _schema(sources,frame)
    _require(confirm is True and (steps is None or isinstance(steps,(list,tuple))
             and 1<=len(steps)<=32 and all(isinstance(v,(list,tuple)) and v for v in steps)),
             'Confirm the target clips and specify at most 32 steps')
    ds = _core.domain_scene()
    _require(not Timeline.playback()['playing'] and ds.get_current_frame()==frame and
             not IKConstraints.status()['active'] and not _host.dialog(),'Pause and select the matching frame')
    channels = _channels(ds,sources)
    prepared = [Pose._prepare_transforms(ds,step,frame)[0] for step in steps or ()]
    s = _session_start('cascadeur',4,None)
    report = s['report']
    report.update(mode='edits',frame=frame,edits=len(prepared),entered=entered)
    try:
        buf = s['edit_buf'] = _edit_map(ticket)
        _require(_EDIT_HEADER.unpack_from(buf)==schema and not _read(buf,_SENT)
                 and not _read(buf,_SEEN),'Expired, busy or mismatched UE ticket')
        s['attached'] = True
        def apply(model,update,su):
            model.data_editor()
            report['ready'] = _clock()
            for writes in prepared:
                _require(_clock()<s['deadline'] and _read(buf,_SEEN)==len(report['events']),
                         'Edit window closed')
                started = _clock()
                Pose._apply_transforms(ds,model,su,frame,writes)
                values = _capture_edit(ds,channels,frame)
                _exchange(s,values,started)
                s['last'] = values
        report['begin'] = _clock()
        if prepared:
            _core.edit('Live pose preview',apply,ds)
            report['committed'] = _clock()
            final = _capture_edit(ds,channels,frame)
            _require(all(_same_pose(a,b) for a,b in zip(s.pop('last'),final)),
                     'Pose changed on commit. Inspect both hosts')
        else:
            _exchange(s,_capture_edit(ds,channels,frame),report['begin'])
        _require(_clock()<s['deadline'] and _read(buf,_SEEN)==len(report['events']),
                 'Confirmation lost or commit timed out. Inspect both hosts')
        _put(buf,_SENT,_DONE)
        s['close']('complete')
        return copy.deepcopy(report)
    except BaseException as exc:
        report.update(error=repr(exc),partial=bool(report['events'] or 'ready' in report))
        s['close']('error')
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


def _pace(s, advance, fps):
    """Short synchronous take on the calling thread. Do not pump nested Qt events."""
    tick = _tick(s, advance)
    while s['report']['active']:
        tick()
        if not s['report']['active']:
            break
        now = _clock()
        if s['index'] and _read(s['buf'],_ACK) != s['index'] and now - s['report']['events'][-1][2] > 500_000_000:
            s['close']('ack_timeout')
            break
        # Sleep without holding the Python GIL. Poll for peer cancellation too.
        due = s['origin'] + s['index'] * 1_000_000_000 // fps
        time.sleep(max(.00045, min(.002, (due-now)/1e9)))


def play(ticket, first, last, fps=30, *, mode='native', timeout=20, done=None,
         paced=False):
    """Advance a paused scene. paced=True runs a bounded, foreground-blocking take.

    Paced mode keeps the Cascadeur UI busy for up to four seconds. UE must
    already be listening in another process. Use the default asynchronous
    mode for interactive work or longer clips.
    """
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QGuiApplication
    from . import Timeline, IKConstraints, _core, _host
    _params(first,last,fps,timeout)
    if type(paced) is not bool or (paced and last-first>3*fps):
        raise ValueError('Paced playback supports up to three seconds per take')
    scene = _core.app().current_scene()
    ds = _core.domain_scene()
    p = Timeline.playback()
    _require(mode in ('native','local') and not p['playing'] and p['frame']==first and
             fps==p['fps'] and last<Timeline.info()['frame_count'] and not _host.dialog()
             and not IKConstraints.status()['active'],
             'Pause at the first frame and check range, rate and mode')
    s = _session_start('cascadeur',min(timeout,4) if paced else timeout,done)
    r = s['report']
    r.update(mode=mode,first=first,last=last,fps=fps,paced=paced)
    try:
        buf = s['buf'] = _mapping(ticket)
        _require(_HEADER.unpack_from(buf)==(b'CTP1',first,last,fps,int(mode=='local'))
                 and not _read(buf,_REQUEST) and not _read(buf,_ACK), 'Receiver missing or mismatched')
        s.update(attached=True,index=0)
        def advance(now):
            ack = _read(buf,_ACK)
            if ack==_STOP:
                s['close']('peer_stopped')
                return
            idx = s['index']
            _require(_core.app().current_scene()==scene and ds.get_current_frame()==first+max(0,idx-1),
                     'Scene or frame changed')
            if ack!=idx:
                _require(ack==idx-1, 'Out of order acknowledgement')
                return
            if idx>last-first:
                _put(buf,_REQUEST,_DONE)
                s['close']('complete')
                return
            if idx and now<s['origin']+idx*1000000000//fps:
                return
            _require((paced or not Timeline.playback()['playing']) and QGuiApplication.modalWindow() is None,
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

        if paced:
            try:
                _pace(s,advance,fps)
            finally:
                if r['active']:
                    s['close']('interrupted')
            return copy.deepcopy(r)
        timer = QTimer(_host._window())
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        def unregister():
            timer.stop()
            timer.deleteLater()
        s['unregister'] = unregister
        timer.timeout.connect(_tick(s,advance))
        timer.start(2)
        return dict(active=True,mode=mode,first=first,last=last)
    except Exception:
        s['close']('setup_error')
        raise
