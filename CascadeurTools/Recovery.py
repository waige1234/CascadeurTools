"""Recoverable scene-only workflows. Explicit checkout, never an implicit retry."""
import json
import os
from pathlib import Path
import uuid
import zlib

from . import Checkpoint as C, Scene, Workflow, _core, _state

# Only explicit, scene-local stage operations. No nested dispatch or file loads.
_WRITE = frozenset("""
Pose.translate Pose.set_transform Pose.set_transforms Pose.restore_character Pose.apply Pose.place_point
Timeline.extend Keyframe.insert Keyframe.remove Keyframe.configure Keyframe.bake
Keyframe.set_interpolation Keyframe.edit_sections Keyframe.reset_tangents
Animation.copy_frames Animation.move_frames Animation.cycle
IK.chain IK.jacobian IK.frames IK.pole IK.point_on_frame IK.connection IK.rotation_limit
CurveOptimization.denoise CurveOptimization.reduce_keys FootIK.solve AdvancedRetarget.transfer
""".split())
_READ = frozenset("""
Pose.get_transform Pose.check_position Pose.capture Pose.capture_character Pose.compare_character
Scene.current Scene.objects Timeline.info Timeline.layers Keyframe.list_keys Keyframe.curve
Animation.sample Animation.cycles Sampling.capture AdvancedRetarget.verify Contact.measure
""".split())


def _plan(stages):
    if not isinstance(stages, list):
        raise ValueError('Expected an ordered list of stages')
    stages = json.loads(C._encode(stages))
    ids = set()
    for stage in stages:
        if not isinstance(stage, dict) or set(stage) != {'id', 'steps'}:
            raise ValueError('Each stage needs id and steps')
        name, steps = stage['id'], stage['steps']
        if not isinstance(name, str) or not name.isidentifier() or name in ids:
            raise ValueError('Expected unique stage identifiers')
        ids.add(name)
        Workflow.validate(steps)
        for step in steps:
            op, args = step['op'], step.get('args', {})
            if op not in _READ | _WRITE or 'when' in step:
                raise ValueError('Unsupported conditional or operation: ' + op)
            if op.startswith('AdvancedRetarget.'):
                for key in ('clip', 'mapping'):
                    data = args.get(key)
                    if data is not None and (not isinstance(data, dict) or '$ref' in data):
                        raise ValueError('Embed the retarget clip and map as JSON objects')
            if (op == 'Pose.place_point' or op in _WRITE and op.split('.')[0] in (
                    'IK', 'FootIK', 'AdvancedRetarget', 'CurveOptimization')) and args.get('apply') is not True:
                raise ValueError('Solver stages require explicit apply=True')
            if op in _WRITE and op.startswith(('Pose.', 'IK.')) and args.get('frame') is None:
                raise ValueError('Use an explicit frame for pose and IK writes')
            if (op in _WRITE and op.startswith(('Keyframe.', 'Animation.', 'Timeline.'))
                    and not args.get('layer_ids')):
                raise ValueError('Specify target layer_ids for timeline, key and animation edits')
        last = steps[-1]
        if (not any(s['op'] in _WRITE for s in steps) or last['op'] not in _READ
                or not last.get('require') or b'"$ref":' in C._encode(last)):
            raise ValueError('End each edit stage with an independent read and literal require checks')
    return stages


def validate(stages):
    """Validate all scene-local workflow stages and their independent final observations offline."""
    return dict(ok=True, ids=[s['id'] for s in _plan(stages)])


def _head(db, token):
    plan, rows = C._load(db)
    row = rows[-1]
    if token != row['token']:
        raise ValueError('Stale token. Inspect Checkpoint.status before deciding what to do')
    return plan, rows, row


def _path(folder, work):
    path = Path(work)
    if (path.parent != folder or path.suffix != '.casc' or path.is_symlink()
            or _state._companion(path).is_symlink()):
        raise ValueError('Invalid working copy path')
    return path


def _files(db, folder, row):
    pending = row['state'] == 'verifying'
    target = _path(folder, row['work'])
    scene, tools, sample = C._asset(db, row['candidate'] if pending else row['snapshot'])
    if target.read_bytes() != scene or _state._companion(target).read_bytes() != tools:
        raise ValueError('Working files changed. Inspect or checkout a new copy')
    return target, json.loads(zlib.decompress(sample))


def _guard(plan):
    C._idle()
    if C._build() != plan['build']:
        raise RuntimeError('Host build differs from the checkpoint')


def _audit(db, folder, plan, row):
    _guard(plan)
    target, saved = _files(db, folder, row)
    C._active(target)
    peaks = C._compare(saved, C._capture())
    workspace = Scene.restore_workspace(check_only=True)
    return dict(matched=not workspace['remaining'], maximum=peaks,
                remaining=workspace['remaining'][:20], skipped=workspace['skipped'])


def audit(path):
    """Compare the active work page to the durable sample, key layout and observable tools."""
    folder = C._folder(path)
    with C._db(folder) as db:
        plan, rows = C._load(db)
        row = rows[-1]
        return dict(_audit(db, folder, plan, row), state=row['state'], token=row['token'])


def _check(steps):
    report = Workflow.run([steps[-1]])
    if not report['ok']:
        raise ValueError('Independent acceptance failed: ' + str(report['results'][-1])[:300])


def _check_last(plan, count):
    if count:
        _check(_plan([plan['stages'][count-1]])[0]['steps'])


def _accept(db, plan, row, count, snapshot):
    return C._event(db, plan, row, 'completed' if count == len(plan['stages']) else 'ready',
                    completed=count, snapshot=snapshot)


def advance(path, token):
    """Execute one ready stage OR confirm a provisional save/checkout on a later idle request."""
    folder = C._folder(path)
    with C._db(folder, True) as db:
        plan, _, row = _head(db, token)
        state, count = row['state'], row['completed']
        if state not in ('ready', 'verifying', 'checkout'):
            raise RuntimeError('Cannot advance ' + state + '. Inspect status and checkout if needed')
        audit_result = _audit(db, folder, plan, row)
        if not audit_result['matched']:
            raise ValueError('Workspace mismatch: ' + str(audit_result['remaining']))
        if state == 'checkout':
            _check_last(plan, count)
            return C._summary(plan, _accept(db, plan, row, count, row['snapshot']))
        stage = _plan([plan['stages'][count]])[0]
        steps = stage['steps']
        if state == 'verifying':
            _check(steps)
            return C._summary(plan, _accept(db, plan, row, count+1, row['candidate']))
        # Once a prior save is accepted it becomes the only automatic fallback.
        # Never start a new edit before checking its independent final observation.
        _check_last(plan, count)
        row = C._event(db, plan, row, 'writing', stage=stage['id'])
        try:
            result = Workflow.run(steps)
            if not result['ok']:
                raise ValueError('Workflow stopped: ' + str(result['results'][-1])[:350])
            _guard(plan)
            C._active(_path(folder, row['work']))
            work, parts = C._save(folder)
            _check(steps)
        except Exception as exc:
            row = C._event(db, plan, row, 'partial', error=str(exc)[:450])
        else:
            row = C._event(db, plan, row, 'verifying', candidate=C._sha(*parts),
                           work=str(work), asset=parts, stage=stage['id'])
        return C._summary(plan, row)


def control(path, token, action):
    """Pause/resume at ready boundaries or cancel future stages, preserving all snapshots."""
    with C._db(C._folder(path), True) as db:
        plan, _, row = _head(db, token)
        state = row['state']
        if action == 'pause' and state == 'ready':
            new = 'paused'
        elif action == 'resume' and state == 'paused':
            new = 'ready'
        elif action == 'cancel' and state in ('ready', 'paused', 'partial', 'writing',
                                              'verifying', 'checkout'):
            new = 'cancelled'
        else:
            raise ValueError('Invalid recovery transition')
        return C._summary(plan, C._event(db, plan, row, new))


def checkout(path, token, generation=None, *, apply=False):
    """Preview or extract a fresh work pair from the last accepted or an earlier generation."""
    folder = C._folder(path)
    if type(apply) is not bool:
        raise ValueError('Use a boolean apply flag')
    with C._db(folder, apply) as db:
        plan, rows, row = _head(db, token)
        source = C._generation(rows, generation)
        scene, tools, _ = C._asset(db, source['snapshot'])
        if not apply:
            return dict(status='preview', completed=source['completed'], bytes=len(scene),
                        snapshot=source['snapshot'], discards_active_page=False)
        work = folder / (uuid.uuid4().hex + '.casc')
        for target, data in ((work, scene), (_state._companion(work), tools)):
            with target.open('xb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        _state._load(work)
        event = C._event(db, plan, row, 'checkout', work=str(work),
                         completed=source['completed'], snapshot=source['snapshot'])
        return C._summary(plan, event)


def open_checkout(path, token):
    """Open a verified checkout in a new tab. Keep previous tabs and wait for host idle."""
    folder = C._folder(path)
    with C._db(folder, True) as db:
        plan, _, row = _head(db, token)
        if row['state'] != 'checkout':
            raise ValueError('First request a fresh checkout')
        _guard(plan)
        target, _ = _files(db, folder, row)
        tabs = Scene.list_scenes()
        if any(t['path'] and Path(t['path']).resolve() == target for t in tabs):
            raise ValueError('Checkout already open. Use the existing tab')
        manager = _core.app().get_scene_manager()
        before = list(manager.scenes())
        Scene.new()
        if manager.current_scene() in before:
            raise RuntimeError('Cannot isolate a new tab')
        Scene.open_file(target)
        C._active(target)
        if manager.current_scene() in before:
            raise RuntimeError('Checkout did not open independently')
        return dict(status='opened', work=str(target), next_request='Recovery.restore')


def restore(path, token, *, apply=False):
    """Audit checkout motion first, optionally restore observable workspace. Confirm separately."""
    folder = C._folder(path)
    if type(apply) is not bool:
        raise ValueError('Use a boolean apply flag')
    with C._db(folder, True) as db:
        plan, _, row = _head(db, token)
        if row['state'] != 'checkout':
            raise ValueError('Only restore tools on a fresh checkout')
        result = _audit(db, folder, plan, row)
        if apply and not result['matched']:
            return Scene.restore_workspace()
        return result
