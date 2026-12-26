"""Fail-closed workflows for trusted JSON plans. No retries or rollback."""
import copy
import inspect
import json
import math
import operator
from pathlib import Path

from . import _function, _core, Jobs

_pending = globals().get('_pending')
_advancing = False

_TESTS = dict(eq=operator.eq, ne=operator.ne, lt=operator.lt, le=operator.le,
              gt=operator.gt, ge=operator.ge)
_SUCCESS = frozenset(('ok', 'success', 'matched', 'completed', 'verified', 'exported',
                      'within_tolerance', 'unchanged', 'applied', 'saved', 'restored'))
_BLOCK = frozenset(('Scene.new', 'Scene.close', 'Scene.activate', 'Scene.open_file',
                    'Scene.run_action', 'Timeline.toggle_playback', 'Timeline.playback',
                    'IKConstraints.start', 'IKConstraints.resume', 'Retarget.native',
                    'AutoPhysics.apply', 'Unbaking.run', 'Rigging.auto_rig',
                    'Scene.undo', 'Scene.redo', 'Scene.save', 'Scene.save_as',
                    'FBX.import_scene', 'FBX.import_animation', 'FBX.import_model',
                    'FBX.add_model', 'FBX.import_glb'))


def _path(path):
    if not isinstance(path, list) or any(not (isinstance(p, str) and p or
                                             type(p) is int and p >= 0) for p in path):
        raise ValueError('Paths are arrays of keys or nonnegative indices')
    return path


def _at(value, path):
    for part in path:
        if not (isinstance(value, dict) and isinstance(part, str) or
                isinstance(value, (list, tuple)) and type(part) is int):
            raise ValueError('Cannot follow path ' + repr(path))
        value = value[part]
    return value


def _refs(item, results, validate=False):
    if isinstance(item, dict):
        if '$ref' in item:
            key = item['$ref']
            if set(item) - {'$ref', 'path'} or key not in results:
                raise ValueError('Missing or invalid previous step ' + str(key))
            path = _path(item.get('path', []))
            return None if validate else _at(results[key], path)
        return {k: _refs(v, results, validate) for k, v in item.items()}
    if isinstance(item, list):
        return [_refs(v, results, validate) for v in item]
    return item


def _condition(test, results, current=None, validate=False, when=False):
    keys = {'path', 'test', 'value'}
    if when:
        keys.add('from')
    if not isinstance(test, dict) or set(test) != keys or test['test'] not in _TESTS:
        raise ValueError('Use path, test, value and (for when) from')
    if when:
        if test['from'] not in results:
            raise ValueError('Missing previous step for when')
        current = results[test['from']]
    path = _path(test['path'])
    expected = _refs(test['value'], results, validate)
    op = test['test']
    if validate and isinstance(test['value'], dict) and '$ref' in test['value']:
        return
    numeric = op not in ('eq', 'ne')
    if numeric and (type(expected) not in (int, float) or not math.isfinite(expected)):
        raise ValueError('Ordering requires finite numbers')
    if validate:
        return
    actual = _at(current, path)
    if numeric and (type(actual) not in (int, float) or not math.isfinite(actual)):
        raise ValueError('Expected a finite observation')
    if isinstance(actual, float) and not math.isfinite(actual):
        raise ValueError('Nonfinite observation')
    if isinstance(actual, bool) != isinstance(expected, bool):
        raise ValueError('Boolean comparison requires two booleans')
    matched = (_TESTS[op](actual, expected) if numeric else
               Jobs._equal(actual, expected) == (op == 'eq'))
    if not matched:
        return dict(path=path, test=op, actual=repr(actual)[:180], expected=repr(expected)[:180])


def _prepare(steps):
    if not isinstance(steps, list) or not steps:
        raise ValueError('Provide a nonempty list of steps')
    json.dumps(steps, allow_nan=False)
    seen = {}
    for step in steps:
        if not isinstance(step, dict) or set(step) - {'id','op','args','when','require','output'}:
            raise ValueError('Invalid workflow fields')
        key, op = step.get('id'), step.get('op')
        if not isinstance(op, str):
            raise ValueError('Expected op')
        if not isinstance(key, str) or not key.isidentifier() or key in seen:
            raise ValueError('Use unique step identifiers')
        if (op.startswith(('Workflow.', 'API.', 'Menu.', 'Actions.', 'Checkpoint.', 'Recovery.', 'LiveIK.', 'MotionRelay.','FastIK.','InteractiveIK.')) or op in _BLOCK
                or op.startswith('Jobs.') and op not in ('Jobs.start', 'Jobs.submit')):
            raise ValueError('Use a separate request for ' + op)
        fn = _function(op)
        args = step.get('args', {})
        if not isinstance(args, dict) or 'scene' in args or '$ref' in args:
            raise ValueError('Use named arguments in the active scene')
        inspect.signature(fn).bind(**args)
        if op == 'Jobs.submit':
            child = args['op']
            if (not isinstance(child, str) or (child in _BLOCK and child not in (
                    'FBX.import_scene', 'FBX.import_model', 'FBX.import_animation',
                    'FBX.add_model', 'FBX.import_glb')) or
                    child.startswith(('Workflow.', 'API.', 'Menu.', 'Jobs.', 'Actions.', 'Checkpoint.', 'Recovery.', 'LiveIK.', 'MotionRelay.','FastIK.','InteractiveIK.'))):
                raise ValueError('Unsupported nested operation')
            inspect.signature(_function(child)).bind(**args.get('args', {}))
            if child.startswith('FBX.export') or child == 'Animation.fix_foot':
                raise ValueError('Use this synchronous operation directly with require')
            checks = args['checks']
            if not isinstance(checks, list) or not 1 <= len(checks) <= 32:
                raise ValueError('Expected 1 to 32 checks')
            for check in checks:
                if not isinstance(check, dict) or check.get('op') not in Jobs._READ:
                    raise ValueError('Expected read-only check')
                if set(check) - {'op','args','path','equals','changed','tolerance'}:
                    raise ValueError('Invalid check fields')
                inspect.signature(_function(check['op'])).bind(**check.get('args', {}))
                _path(check.get('path', []))
                if ('equals' in check) == ('changed' in check):
                    raise ValueError('Specify equals or changed')
        if op == 'Jobs.start' and args['kind'] not in ('rig','physics','ragdoll','unbaking'):
            raise ValueError('Unknown job kind')
        _refs(args, seen, True)
        if 'when' in step:
            _condition(step['when'], seen, validate=True, when=True)
        if 'require' in step:
            if not isinstance(step['require'], list) or not step['require']:
                raise ValueError('Provide a nonempty list of checks')
            for test in step['require']:
                _condition(test, seen, validate=True)
        output = step.get('output', {})
        if not isinstance(output, dict):
            raise ValueError('output maps labels to field paths')
        for path in output.values():
            _path(path)
        seen[key] = fn
    return seen


def validate(steps):
    """Check all signatures, references and condition syntax without calling any operation."""
    return dict(ok=True, ids=list(_prepare(steps)), atomic=False)


def _reject(result, step):
    if result is False and not step.get('require'):
        return 'False result requires an explicit check'
    if not isinstance(result, dict):
        return
    if (result.get('ok', True) is not True or result.get('success', True) is not True
            or result.get('matched') is False or result.get('within_tolerance') is False
            or result.get('verified') is False or result.get('matched_observable') is False
            or result.get('error') or result.get('errors')):
        return 'Operation reported failure'
    if 'status' in result:
        status = result['status']
        if status in _SUCCESS:
            return
        if status == 'improved' and not any(
                t['path'] == ['after', 'max_drift'] and t['test'] in ('lt', 'le')
                for t in step.get('require', [])):
            return 'Improved but outside tolerance, require a maximum drift bound'
        if status in ('measured', 'improved', 'preview') and step.get('require'):
            return
        return 'Unverified outcome: ' + str(status)


def _execute(steps, functions):
    results, receipts = {}, []
    report = dict(ok=False, status='stopped', atomic=False, completed=0, skipped=0,
                  requested=len(steps), results=receipts)
    for step in steps:
        key = step['id']
        row = dict(id=key, op=step['op'], called=False)
        receipts.append(row)
        try:
            if 'when' in step and _condition(step['when'], results, when=True):
                row['status'] = 'skipped'
                report['skipped'] += 1
                continue
            args = _refs(step.get('args', {}), results)
            row['called'] = True
            result = functions[key](**args)
            if step['op'] in ('Jobs.start', 'Jobs.submit'):
                row['job_id'] = result['job_id']
                while result['status'] == 'pending':
                    row.update(status='pending', phase=result['phase'])
                    yield dict(report, status='pending', job_id=row['job_id'])
                    result = Jobs.status(row['job_id'])
                row.pop('phase', None)
            if isinstance(result, dict) and 'status' in result:
                row['outcome'] = result['status']
            reason = _reject(result, step)
            row['output'] = {}
            for label, path in step.get('output', {}).items():
                try:
                    row['output'][label] = _at(result, path)
                except (ValueError, KeyError, IndexError):
                    if not reason:
                        raise
            if reason:
                if isinstance(result, dict) and result.get('reason'):
                    row['reason'] = str(result['reason'])[:300]
                raise ValueError(reason)
            for test in step.get('require', []):
                failure = _condition(test, results, result)
                if failure:
                    row['failed_check'] = failure
                    raise ValueError('Acceptance check failed')
            results[key] = result
            row['status'] = 'completed'
            report['completed'] += 1
        except Exception as exc:
            row.update(status='failed', error=str(exc)[:400], type=type(exc).__name__)
            report['stopped_at'] = key
            return report
    report.update(ok=True, status='completed')
    return report


def _drive(iterator):
    global _pending
    try:
        report = next(iterator)
    except StopIteration as done:
        _pending = None
        return done.value
    _pending = (iterator, report['job_id'], _core.domain_scene())
    return copy.deepcopy(report)


def run(steps):
    """Run once. On pending, call advance(job_id) on later host requests. No rollback."""
    if _pending or Jobs.active():
        raise RuntimeError('Previous workflow or job still pending')
    steps = copy.deepcopy(steps)
    return _drive(_execute(steps, _prepare(steps)))


def advance(job_id):
    """Poll the owned job once and continue only after observed completion in the same scene."""
    global _advancing
    if not _pending or _pending[1] != job_id:
        raise ValueError('No pending workflow for this job')
    iterator, _, scene = _pending
    active = Jobs.active()
    if _core.domain_scene() != scene or active and active['job_id'] != job_id:
        raise RuntimeError('Return to the same scene with no competing job or abandon')
    if _advancing:
        raise RuntimeError('Already advancing')
    _advancing = True
    try:
        return _drive(iterator)
    finally:
        _advancing = False


def active():
    """Return the job ID of the pending workflow without advancing it."""
    return dict(job_id=_pending[1]) if _pending else None


def abandon(job_id):
    """Discard remaining steps. Does not cancel native work or erase the Jobs receipt."""
    global _pending
    if not _pending or _pending[1] != job_id:
        raise ValueError('No pending workflow for this job')
    _pending[0].close()
    _pending = None
    return dict(status='abandoned', job_id=job_id)


def save(steps, path):
    """Save a validated JSON workflow to a new file. Never overwrite an existing file."""
    validate(steps)
    target = Path(path)
    if target.suffix.lower() != '.json':
        raise ValueError('Use a .json file')
    data = json.dumps(dict(format='CascadeurTools.Workflow/1', steps=steps),
                      ensure_ascii=False, allow_nan=False, indent=2)
    with target.open('x', encoding='utf8') as stream:
        stream.write(data)
    return dict(status='saved', steps=len(steps))


def load(path):
    """Load and validate a trusted JSON plan. Does not execute the plan."""
    data = json.loads(Path(path).read_text(encoding='utf8'))
    if data.get('format') != 'CascadeurTools.Workflow/1':
        raise ValueError('Unknown workflow format')
    validate(data['steps'])
    return data['steps']
