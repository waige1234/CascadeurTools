"""Reusable Cascadeur automation. Prefer call('Scene.info') or module functions."""
from __future__ import annotations

import importlib
import inspect
import json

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


def batch(operations, stop_on_error=True):
    """Execute [{op, args}] in order. NOT atomic; reports partial completion."""
    prepared = []
    for entry in operations:
        if not isinstance(entry, dict) or set(entry) - {'op', 'args'}:
            raise ValueError('Each batch item must contain op and optional args')
        function = _function(entry['op'])
        kwargs = entry.get('args', {})
        if not isinstance(kwargs, dict):
            raise ValueError('args must be an object')
        inspect.signature(function).bind(**kwargs)
        prepared.append((entry['op'], function, kwargs))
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


def catalog(module=None, query='', details=False):
    """List compact signatures; available in ordinary Python without csc."""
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
    if isinstance(request, str):
        request = json.loads(request)
    if not isinstance(request, dict):
        raise ValueError('request must be an object')
    if 'batch' in request:
        return batch(request['batch'], request.get('stop_on_error', True))
    return call(request['op'], **request.get('args', {}))
