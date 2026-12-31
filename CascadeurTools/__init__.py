"""Reusable Cascadeur automation. Prefer call('Scene.info') or module functions."""
from __future__ import annotations

import importlib
import inspect
import json
import math

from ._core import CascadeurError, CapabilityError, ModifyError, jsonable

__version__ = '1.0.0'
MODULES = ('Scene', 'Skeleton', 'Rigging', 'Controller', 'Pose', 'Keyframe',
           'Timeline', 'AutoPosing', 'AutoPhysics', 'Unbaking', 'Animation', 'Retarget', 'FBX', 'API', 'Jobs',
            'Menu', 'Viewport', 'Audit', 'Actions', 'IK', 'IKConstraints',
            'Sampling', 'AnimationDiff', 'Workflow', 'AnimationQuality', 'CurveOptimization',
            'Contact', 'FootIK', 'AnimationTiming', 'AdvancedRetarget', 'Checkpoint', 'Recovery',
            'LiveIK', 'MotionRelay', 'FastIK','InteractiveIK')


def reload_tools():
    """Explicitly refresh library modules after editing files; does not edit scenes."""
    import sys
    workflow = sys.modules.get(__name__ + '.Workflow')
    if workflow is not None and workflow.active():
        raise RuntimeError('Finish or abandon the pending workflow before reload')
    importlib.invalidate_caches()
    runtime = sys.modules.get(__name__ + '.IKConstraints')
    if runtime is not None:
        runtime.stop()
    preview = sys.modules.get(__name__ + '.LiveLinkPlayback')
    if preview is not None:
        preview.stop()
    order = ('_core', '_host', '_mapping', 'Scene', 'Skeleton', 'Pose', 'Timeline', 'Keyframe',
             'Animation', 'Rigging', 'Controller', 'AutoPosing', 'AutoPhysics',
             'Unbaking', 'Retarget', 'FBX', 'API', 'Jobs', 'Bridge', '_state','Menu','Viewport','Audit','Actions',
              '_ik_math','IK','IKConstraints','LiveLinkPlayback','LiveLinkMulticast',
              'Sampling','AnimationDiff','Workflow','AnimationQuality','CurveOptimization',
              'Contact','FootIK','AnimationTiming','_fbx_clock','AdvancedRetarget','Checkpoint','Recovery',
              'MotionRelay','LiveIK','SkinRelay','FastIK','InteractiveIK')
    reloaded = []
    for name in order:
        fullname = __name__ + '.' + name
        if fullname in sys.modules:
            importlib.reload(sys.modules[fullname])
            reloaded.append(name)
    # Public names must follow the freshly reloaded _core, not stale module objects.
    core = sys.modules[__name__ + '._core']
    for alias in ('CascadeurError', 'CapabilityError', 'ModifyError', 'jsonable'):
        globals()[alias] = getattr(core, alias)
    return reloaded


def __getattr__(name):
    if name in MODULES or name == 'Bridge':
        module = importlib.import_module('.' + name, __name__)
        globals()[name] = module
        return module
    raise AttributeError(name)


def _function(name):
    if not isinstance(name, str) or name.count('.') != 1:
        raise ValueError('Use Module.function, for example Scene.info')
    module_name, function_name = name.split('.')
    if module_name not in MODULES or function_name.startswith('_'):
        raise ValueError(f'Unknown public operation: {name}')
    module = __getattr__(module_name)
    function = getattr(module, function_name, None)
    if not inspect.isfunction(function) or function.__module__ != module.__name__:
        raise ValueError(f'Unknown public operation: {name}')
    return function


def call(operation=None, /, **kwargs):
    """Execute one named library function, returning JSON-compatible data."""
    if operation is None:
        operation = kwargs.pop('operation')
    return jsonable(_function(operation)(**kwargs))


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'Duplicate JSON key: {key}')
        obj[key] = value
    return obj


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError('Expected a finite JSON number')
    return value


def _loads(text):
    return json.loads(text, object_pairs_hook=_unique_object,
                      parse_float=_finite_float, parse_constant=_finite_float)


def _prepare_item(entry):
    if not isinstance(entry, dict) or 'op' not in entry or set(entry) - {'op', 'args'}:
        raise ValueError('Expected op and optional args only')
    op, kwargs = entry['op'], entry.get('args', {})
    if not isinstance(kwargs, dict):
        raise ValueError('args must be an object')
    function = _function(op)
    inspect.signature(function).bind(**kwargs)
    # Check nested plans before an earlier item can write to the scene.
    if op in ('Workflow.run', 'Workflow.save', 'Workflow.validate'):
        __getattr__('Workflow').validate(kwargs['steps'])
    elif op == 'Jobs.submit':
        __getattr__('Jobs')._validate_submit(**kwargs)
    elif op == 'Jobs.start':
        __getattr__('Jobs')._validate_start(kwargs)
    return op, function, kwargs


def _prepare_batch(operations, stop_on_error):
    if type(stop_on_error) is not bool:
        raise ValueError('stop_on_error must be true or false')
    if not isinstance(operations, (list, tuple)) or not operations:
        raise ValueError('batch must be a nonempty array')
    prepared = []
    for index, entry in enumerate(operations):
        try:
            prepared.append(_prepare_item(entry))
        except (TypeError, ValueError) as exc:
            # JSONDecodeError and other subclasses need more than a message.
            error = TypeError if isinstance(exc, TypeError) else ValueError
            raise error(f'batch[{index}]: {exc}') from exc
    return prepared


def _prepare(request):
    if isinstance(request, str):
        request = _loads(request)
    if not isinstance(request, dict):
        raise ValueError('request must be an object')
    if 'batch' not in request:
        return [_prepare_item(request)], None
    if set(request) - {'batch', 'stop_on_error'}:
        raise ValueError('Expected batch and optional stop_on_error only')
    stop = request.get('stop_on_error', True)
    return _prepare_batch(request['batch'], stop), stop


def validate(request):
    """Check request structure and signatures offline. No scene access or execution."""
    prepared, stop = _prepare(request)
    return dict(ok=True, operations=[op for op, _, _ in prepared],
                batch=stop is not None, stop_on_error=stop, atomic=False)


def batch(operations, stop_on_error=True):
    """Validate all items, then run in order. Stop on exceptions by default. NOT atomic."""
    return _run_batch(_prepare_batch(operations, stop_on_error), stop_on_error)


def _run_batch(prepared, stop_on_error):
    results = []
    for operation, function, kwargs in prepared:
        try:
            results.append({'op': operation, 'ok': True, 'result': jsonable(function(**kwargs))})
        except Exception as exc:
            results.append({'op': operation, 'ok': False, 'error': str(exc), 'type': type(exc).__name__})
            if stop_on_error:
                break
    return {'ok': all(r['ok'] for r in results), 'completed': len(results),
            'requested': len(prepared), 'atomic': False, 'results': results}


def catalog(module=None, query='', details=False, *, names_only=False):
    """List signatures offline, or just matching operation names with names_only=True."""
    if type(names_only) is not bool or (details and names_only):
        raise ValueError('Use names_only=True or details=True separately')
    names = (module,) if module else MODULES
    result = []
    for module_name in names:
        if module_name not in MODULES:
            raise ValueError('Unknown module: ' + str(module_name))
        obj = __getattr__(module_name)
        for name, function in inspect.getmembers(obj, inspect.isfunction):
            if name.startswith('_') or function.__module__ != obj.__name__:
                continue
            full = module_name + '.' + name
            doc = inspect.getdoc(function) or ''
            if query.casefold() not in (full + ' ' + doc).casefold():
                continue
            if names_only:
                result.append(full)
                continue
            entry = {'op': full, 'signature': str(inspect.signature(function))}
            if details:
                entry['help'] = doc
            result.append(entry)
    return result


def help(operation):
    """Return full docstring and signature of one function."""
    function = _function(operation)
    return {'op': operation, 'signature': str(inspect.signature(function)),
            'help': inspect.getdoc(function)}


def execute(request):
    """Accept JSON string/object: {op,args} or {batch:[...],stop_on_error:true}."""
    prepared, stop = _prepare(request)
    if stop is not None:
        return _run_batch(prepared, stop)
    _, function, kwargs = prepared[0]
    return jsonable(function(**kwargs))
