"""Pollable Cascadeur work. One active job; never block the GUI thread."""
import math
import copy
import inspect
import json
import os
import time
import uuid
from pathlib import Path

from . import _core, _host, AutoPhysics, Keyframe, Rigging, Timeline, Unbaking

_job = globals().get('_job')
_history = globals().get('_history', {})
_dispatching = False


def _log():
    return Path(os.environ['LOCALAPPDATA'])/'Nekki Limited/Cascadeur/logs/cascadeur_log.log'


def _solver_report(offset):
    with _log().open('rb') as stream:
        stream.seek(offset)
        data = stream.read()
    limited = (b'Pro License Required for Full AutoPhysics' in data or
               b'limited to floor interactions' in data)
    # The license permits a solve, but neither it nor "Fix collisions solved"
    # proves that a particular collider made contact.
    scope = 'floor_only' if limited else (
        'pro_available' if _core.app().is_pro_features_available() is True else 'unverified')
    return b'Autophysics core finished' in data, scope


def _solver_kind(offset):
    """Ragdoll and regular physics emit the same core-finished line."""
    with _log().open('rb') as stream:
        stream.seek(offset)
        text = stream.read()
    if text.count(b'Autophysics core finished')!=1 or b'Command: load scene' in text:
        return 'ambiguous'
    if b'Ragdoll solved' in text:
        return 'ragdoll'
    return 'ambiguous' if b'AutoPhysics will be skipped' in text else 'physics'


def _capture(ds, frames):
    from . import Sampling
    bv = ds.behaviour_viewer()
    ids = list(dict.fromkeys(str(bv.get_behaviour_owner(point)) for point in bv.get_behaviours('Point')))
    if not ids:
        raise ValueError('Need character points')
    data = Sampling.capture(ids, frames=frames, space='global', channels=['position'], scene=ds)
    return {key: track['values']['position'] for key, track in data['tracks'].items()}


def _result(job, status, **details):
    reply = dict(job_id=job['id'], operation=job['operation'], status=status, **details)
    if status != 'pending':
        job.clear()
        job.update(id=reply['job_id'], result=copy.deepcopy(reply))
        _history[reply['job_id']] = job['result']
        while len(_history)>64:
            del _history[next(iter(_history))]
    return reply


def _has_ref(value):
    if isinstance(value, dict):
        return '$ref' in value or any(_has_ref(item) for item in value.values())
    return isinstance(value, list) and any(_has_ref(item) for item in value)


def _validate_rig_options(options, allow_refs):
    inspect.signature(Rigging.auto_rig).bind(**options)
    bind = options.get('use_bind_pose',False)
    for field in ('free_knees','free_elbows'):
        value = options.get(field,'hinge')
        if (not _deferred(value,allow_refs) and Rigging._hinge_sides(value)
                and not _deferred(bind,allow_refs) and bind is not True):
            raise ValueError('Independent rotation requires use_bind_pose=True')
    for name in ('allow_hinge_warnings', 'create_autoposing', 'use_bind_pose'):
        value = options.get(name, False)
        if name == 'create_autoposing' and value is None:
            continue
        if not _deferred(value, allow_refs) and type(value) is not bool:
            raise ValueError(name + ' must be boolean')

    # A reference may resolve to None. Recheck exclusivity after resolution.
    path, content, overrides = (None if _deferred(options.get(key), allow_refs) else options.get(key)
                                for key in ('path', 'content', 'overrides'))
    if path is not None and content is not None:
        raise ValueError('Supply path or content, not both')
    if overrides is not None:
        if not isinstance(overrides, dict) or any(
                not isinstance(slot, str) or not slot or
                not (_deferred(target, allow_refs) or isinstance(target, str) and target)
                for slot, target in overrides.items()):
            raise ValueError('Use a map of rig slots to joint names or UUIDs')
        if overrides and (path is not None or content is not None):
            raise ValueError('Use overrides only with inferred templates')
    if path is not None and (not isinstance(path, (str, os.PathLike)) or not os.fspath(path)):
        raise ValueError('Expected a template path')
    # Never read a template file during preflight. Inline data can be checked offline.
    if content is not None and not (allow_refs and _has_ref(content)):
        Rigging._quick_data(None, content)


def _validate_start(arguments, *, allow_refs=False):
    """Check static solver options without inspecting the active job or the host."""
    options = arguments.copy()
    kind = options.pop('kind')
    mode = options.pop('mode', None)
    timeout = options.pop('timeout', 120)
    if not _deferred(timeout, allow_refs):
        _validate_timeout(timeout)
    if kind == 'rig':
        if mode is not None and not _deferred(mode, allow_refs):
            raise ValueError('Rig has no mode')
        _validate_rig_options(options, allow_refs)
        return
    if kind in ('physics', 'ragdoll'):
        modes = ('all', 'keys')
        if kind == 'physics':
            require_pro = options.pop('require_pro', False)
            if not _deferred(require_pro, allow_refs) and type(require_pro) is not bool:
                raise ValueError('require_pro must be boolean')
    elif kind == 'unbaking':
        modes = Unbaking.capabilities()['modes']
        limit = options.pop('point_tolerance', None)
        if limit is not None and not _deferred(limit, allow_refs) and (
                type(limit) not in (int,float) or not math.isfinite(limit) or limit < 0):
            raise ValueError('Expected a finite nonnegative point_tolerance')
    else:
        raise ValueError('Expected physics, ragdoll, unbaking or rig')
    if options:
        raise ValueError(f'Unexpected {kind} options: {sorted(options)}')
    if mode is not None and not _deferred(mode, allow_refs) and mode not in modes:
        raise ValueError(f'{kind} mode must be one of {", ".join(modes)}')


def start(kind, mode=None, timeout=120, **options):
    """Start physics or ragdoll (all/keys), unbaking or rig. Poll status(job_id).

    require_pro gates application on native Pro availability and no floor-only warning.
    This does not certify actual contacts with a collision shape.
    For unbaking, point_tolerance gates the peak world Point error over selected frames.
    """
    global _job
    operation = kind
    _validate_start(dict(kind=kind, mode=mode, timeout=timeout, **options))
    _available(timeout)
    if _host.dialog():
        raise RuntimeError('Resolve pending dialog first')
    ds = _core.domain_scene()
    j = dict(id=uuid.uuid4().hex, operation=operation, scene=ds, deadline=time.monotonic()+timeout)
    if operation == 'rig':
        j['rig'] = Rigging.auto_rig(**options)
        if j['rig']['status']=='blocked':
            _job = j
            return _result(j,'blocked',rig=j['rig'])
        if j['rig']['status']!='completed':
            _job = j
            return _result(j,'failed',rig=j['rig'],reason='Rig verification incomplete. Inspect before retrying')
        j['phase'] = 'verify_rig'
    else:
        selection = Timeline.selection()
        frames = sorted(selection['frames'])
        if len(frames)<2 or not selection['layer_ids'] or frames != list(range(frames[0], frames[-1]+1)):
            raise ValueError('Select a contiguous character interval')
        if len(ds.behaviour_viewer().get_behaviours('RigInfo')) != 1:
            raise ValueError('Verification requires one rig')
        j.update(frames=frames, selection=selection, mode=mode, points=_capture(ds,frames),
                 keys=Keyframe.list_keys(details=True), phase='verify')
        if operation in ('physics','ragdoll'):
            if AutoPhysics.enabled():
                raise ValueError('Start with physics off and mode all or keys')
            panel = AutoPhysics.settings()
            if panel['ragdoll.ragdoll']!=(operation=='ragdoll'):
                raise ValueError('Set ragdoll.ragdoll to match the requested solver before starting')
            flags = AutoPhysics.state()
            if flags['all_fulcrums'] or flags['key_fulcrums']:
                raise ValueError('Turn off the independent fulcrum visualizer first')
            j['parameters'] = panel
            j.update(phase='solve', offset=_log().stat().st_size, require_pro=options.get('require_pro', False),
                     selected=set(ds.selector().selected().ids))
            AutoPhysics.set_enabled(True)
        else:
            j['point_tolerance'] = options.get('point_tolerance')
            Unbaking.run('full' if mode is None else mode)
    _job = j
    return _result(j,'pending',phase=j['phase'])


def _same_keys(left, right):
    # Undo can change enumeration order without changing any track or section.
    def by_id(rows):
        return sorted(rows, key=lambda row: row['layer_id'])
    return by_id(left) == by_id(right)


def status(job_id):
    """Advance one phase on a separate idle call; only report observed changes as completed."""
    j = _job
    if not j or j['id'] != job_id:
        if job_id in _history:
            return copy.deepcopy(_history[job_id])
        raise ValueError('Unknown or expired job')
    if 'result' in j:
        return copy.deepcopy(j['result'])
    if time.monotonic() >= j['deadline']:
        return _result(j,'timeout')
    try:
        ds = _core.domain_scene()
        if ds != j['scene']:
            return _result(j,'failed',reason='Active scene changed')
        if _host.dialog():
            return _result(j,'blocked',reason='Resolve native dialog; no automatic replay')
        if j['phase']=='observe':
            return _observe(j)
        if j['phase'] == 'verify_rig':
            state = Rigging.status()
            if not state['rig_mode'] and len(state['rigs']) == 1 and ds.behaviour_viewer().get_behaviours('Point'):
                return _result(j,'completed',observed=state,rig=j['rig'])
        elif j['phase'] == 'solve':
            if (not AutoPhysics.enabled() or Timeline.selection() != j['selection']
                    or set(ds.selector().selected().ids) != j['selected']):
                return _result(j,'failed',reason='Preview or interval changed')
            solved, scope = _solver_report(j['offset'])
            if solved:
                j['collision_scope'] = scope
                if (_solver_kind(j['offset'])!=j['operation'] or
                        AutoPhysics.settings()!=j['parameters'] or AutoPhysics.state()['frozen']):
                    return _result(j,'failed',reason='Solver, parameters or freeze state changed',applied=False)
                if j['require_pro'] and scope != 'pro_available':
                    AutoPhysics.turn_off()
                    reason = 'Pro license required' if scope=='floor_only' else 'Pro features unavailable or unknown'
                    return _result(j,'blocked',collision_scope=scope,reason=reason,applied=False)
                if not _same_keys(Keyframe.list_keys(details=True), j['keys']):
                    return _result(j,'failed',reason='Keys changed during solve')
                j['phase'] = 'verify'
                AutoPhysics.apply(j['mode'] or 'all')
        else:
            keys = Keyframe.list_keys(details=True)
            after = _capture(ds,j['frames'])
            before = j['points']
            if before.keys() != after.keys():
                return _result(j,'failed',reason='Point set changed')
            changed, peak = _point_error(before, after, len(j['frames']))
            layout = lambda rows: {r['layer_id']:r['frames'] for r in rows}
            count = lambda rows: sum(len(r['frames']) for r in rows)
            evidence = dict(changed_samples=changed,keys=[count(j['keys']),count(keys)],
                            layout_unchanged=layout(keys)==layout(j['keys']))
            if 'collision_scope' in j:
                evidence['collision_scope'] = j['collision_scope']
            if j['operation']=='unbaking':
                limit = j.get('point_tolerance')
                evidence.update(max_point_error=peak,point_tolerance=limit)
                if limit is not None and peak > limit:
                    return _result(j,'failed',reason='Point deviation exceeds tolerance. Inspect the edited copy',
                                   **evidence)
            if j['operation'] in ('physics','ragdoll') and j['mode']=='keys' and not evidence['layout_unchanged']:
                return _result(j,'failed',reason='Keys changed',**evidence)
            if changed or (j['operation']=='unbaking' and not _same_keys(keys,j['keys'])):
                return _result(j,'completed',**evidence)
        return _result(j,'pending',phase=j['phase'])
    except Exception as exc:
        return _result(j,'failed',reason=str(exc))


def _point_error(before, after, count):
    changed = peak = 0
    for key,left in before.items():
        right = after[key]
        if len(left) != count or len(right) != count:
            raise ValueError('Missing point samples')
        for a,b in zip(left,right):
            error = math.dist(a,b)
            if not math.isfinite(error):
                raise ValueError('Non-finite point deviation')
            changed += error > .0001
            peak = max(peak,error)
    return changed, peak


def cancel(job_id):
    """Stop monitoring only; does not undo dispatched native work."""
    if not _job or _job['id'] != job_id or 'result' in _job:
        raise ValueError('No such pending job')
    return _result(_job,'cancelled')


def active():
    """Inspect without advancing a solver or dispatching an operation."""
    if not _job or 'result' in _job:
        return None
    left = _job['deadline']-time.monotonic()
    if left<=0:
        _result(_job,'timeout')
        return None
    return dict(job_id=_job['id'],operation=_job['operation'],phase=_job['phase'],
                remaining_seconds=left,polls=_job.get('polls',0))


def history(limit=10):
    """Recent terminal receipts, newest first. Retained in this host process only."""
    if type(limit)!=int or not 1<=limit<=64:
        raise ValueError('Choose 1 to 64 receipts')
    active()
    return copy.deepcopy(list(reversed(_history.values()))[:limit])


def _validate_timeout(timeout):
    if type(timeout) not in (int,float) or not 0<timeout<=3600:
        raise ValueError('timeout must be in (0,3600]')


def _available(timeout):
    _validate_timeout(timeout)
    if _dispatching:
        raise RuntimeError('A synchronous job is dispatching')
    pending = active()
    if pending:
        raise RuntimeError('Previous job still pending: '+pending['job_id'])


def _validate_path(path, *, nonempty_keys=False):
    if not isinstance(path, list) or any(
            not (isinstance(key, str) and (key or not nonempty_keys)
                 or type(key) is int and key >= 0) for key in path):
        raise ValueError('Paths are arrays of keys or nonnegative indices')
    return path


def _at(data,path):
    if not isinstance(path,list):
        raise ValueError('Use a list path')
    for key in path:
        if ((type(key)==str and isinstance(data,dict) and key in data)
                or (type(key)==int and isinstance(data,list) and 0<=key<len(data))):
            data = data[key]
        else:
            raise ValueError('Invalid observation path '+repr(path))
    return data


def _equal(a,b):
    if type(a) in (int,float) and type(b) in (int,float):
        return a==b
    if type(a)!=type(b):
        return False
    if isinstance(a,list):
        return len(a)==len(b) and all(_equal(x,y) for x,y in zip(a,b))
    if isinstance(a,dict):
        return a.keys()==b.keys() and all(_equal(a[k],b[k]) for k in a)
    return a==b


def _deferred(value, allow_refs):
    # Only Workflow preflight can defer a value. It validates reference syntax and order.
    return allow_refs and isinstance(value, dict) and '$ref' in value


def _validate_match(check, allow_refs=False):
    if ('equals' in check)==('changed' in check):
        raise ValueError('Specify either equals or changed=True')
    if 'changed' in check:
        changed = check['changed']
        if 'tolerance' in check or (changed is not True and not _deferred(changed, allow_refs)):
            raise ValueError('Use changed=True without tolerance')
    elif 'tolerance' in check:
        for key in ('tolerance', 'equals'):
            value = check[key]
            if _deferred(value, allow_refs):
                continue
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or key == 'tolerance' and value < 0):
                raise ValueError('Use finite numbers and nonnegative tolerance')


def _matches(before,current,check):
    _validate_match(check)
    path = check.get('path',[])
    a,b = _at(before,path),_at(current,path)
    if 'changed' in check:
        return not _equal(a,b)
    expected = check['equals']
    if 'tolerance' in check:
        tol = check['tolerance']
        if type(b) not in (int, float) or not math.isfinite(b):
            raise ValueError('Use finite numbers and nonnegative tolerance')
        return abs(expected-b)<=tol
    return _equal(b,expected)


# Only these queries can run repeatedly. Dual-purpose APIs below cannot receive arguments.
_READ = set("""Scene.current Scene.info Scene.list_scenes Scene.objects Scene.selection Scene.viewports
Scene.assets Scene.mesh_points Controller.groups Viewport.controls Viewport.components Menu.items Menu.describe
Timeline.info Timeline.layers Timeline.selection Timeline.current_frame Timeline.playback
Keyframe.list_keys Keyframe.curve Rigging.status Skeleton.joints AutoPosing.state
AutoPhysics.state AutoPhysics.settings AutoPhysics.frame_settings AutoPhysics.point_settings
AutoPhysics.mass_properties Animation.additive_state Animation.inbetweening Animation.inbetween_cleanup
Animation.tween_settings Animation.foot_slide Animation.sample Unbaking.settings Pose.capture
Pose.get_transform Pose.check_position""".split())


def _read_args(check):
    op,args = check['op'],check.get('args',{})
    if (not isinstance(args,dict) or not isinstance(op,str) or op not in _READ or 'scene' in args or
            (args and op in ('Timeline.playback','Animation.inbetweening','Animation.inbetween_cleanup'))):
        raise ValueError('Expected a read-only active scene observation')
    return op, args


def _read(check):
    from . import call
    op, args = _read_args(check)
    return call(op,**args)


def _validate_submit(op, checks, args=None, stable=2, timeout=120, *, allow_refs=False):
    """Validate offline and return the checks to observe, without changing job state."""
    from . import _function
    if not _deferred(timeout, allow_refs):
        _validate_timeout(timeout)
    args = {} if args is None else args
    if (not isinstance(op,str) or op.startswith(('Jobs.','API.','Workflow.','Checkpoint.','Recovery.','LiveIK.','MotionRelay.','FastIK.','InteractiveIK.')) or
            op in ('Scene.close','Scene.new','Scene.open_file','Scene.activate','Timeline.toggle_playback')
            or not isinstance(args,dict) or 'scene' in args or _deferred(args, allow_refs)
            or (op=='Scene.run_action' and args.get('action_id')=='Timeline.Play')):
        raise ValueError('Use a single scene-local operation and bounded playback')
    inspect.signature(_function(op)).bind(**args)
    if (not isinstance(checks,list) or not 1<=len(checks)<=32 or
            not _deferred(stable, allow_refs) and (type(stable)!=int or not 1<=stable<=100)):
        raise ValueError('Use 1–32 checks and 1–100 stable polls')
    # Preserve standalone submit's JSON snapshot. Workflow plans already passed
    # JSON validation and still need their unresolved, literal field paths checked.
    if not allow_refs:
        checks = json.loads(json.dumps(checks,allow_nan=False))
    for check in checks:
        if not isinstance(check,dict) or 'op' not in check or set(check)-{'op','args','path','equals','changed','tolerance'}:
            raise ValueError('Invalid observation')
        query, options = _read_args(check)
        if _deferred(options, allow_refs):
            raise ValueError('Use named observation arguments')
        inspect.signature(_function(query)).bind(**options)
        _validate_path(check.get('path', []), nonempty_keys=allow_refs)
        _validate_match(check, allow_refs)
    return checks


def submit(op, checks, args=None, stable=2, timeout=120):
    """Dispatch one catalog operation once. Verify all check paths over consecutive idle polls.

    checks=[{'op':'Timeline.info','path':['frame'],'equals':8}]. Use changed=True
    instead of equals to compare to baseline. Requires at least one initially unmet goal.
    """
    global _job, _dispatching
    from . import call
    _available(timeout)
    args = {} if args is None else args
    checks = _validate_submit(op, checks, args, stable, timeout)
    if _host.dialog():
        raise RuntimeError('Resolve pending dialog first')
    before, initial = [], []
    for check in checks:
        value = _read(check)
        initial.append(_matches(value,value,check))
        before.append(value)
    if all(initial):
        raise ValueError('All targets already satisfied; add a changed check')
    j = dict(id=uuid.uuid4().hex, operation=op, scene=_core.domain_scene(),
             deadline=time.monotonic()+timeout, phase='observe',checks=checks,
             before=before, polls=0, hits=0, stable=stable)
    # Synchronous scene editors check for a pending observer themselves.
    # Reserve the dispatch slot, then publish the observer after the call.
    _dispatching = True
    try:
        result = call(op,**args)
        if isinstance(result,dict) and (result.get('ok') is False or result.get('status') in
                ('blocked','failed','cancelled','timeout','partial','review','error',
                 'not_improved','unmet','exceeded','license_blocked')):
            return _result(j,'blocked' if result.get('status')=='blocked' else 'failed',
                           reason=str(result)[:512])
    except Exception as exc:
        return _result(j,'failed',reason=str(exc))
    finally:
        _job = j
        _dispatching = False
    return _result(j,'pending',phase='observe',dispatch=result)


def _observe(j):
    hits, observed = [], []
    for before,check in zip(j['before'],j['checks']):
        current = _read(check)
        hits.append(_matches(before,current,check))
        value = _at(current,check.get('path',[]))
        observed.append(value if len(repr(value))<=512 else {'summary':repr(value)[:256]+'...'})
    j['polls']+=1
    j['hits'] = j['hits']+1 if all(hits) else 0
    status = 'completed' if j['hits']>=j['stable'] else 'pending'
    if time.monotonic()>=j['deadline']:
        status='timeout'
    return _result(j,status,phase='observe',polls=j['polls'],consecutive=j['hits'],
                   matched=hits,observed=observed)
