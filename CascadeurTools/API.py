"""Discovery and a structured bridge to every public native csc API surface.

High-level modules are preferred. This escape hatch avoids writing new Python
for less common APIs; it does not claim all GUI features have a public API.
"""
from __future__ import annotations

import ast
import hashlib
import importlib
import inspect
import json
import re
from pathlib import Path

from . import _core


_UNSAFE_RENDER = {'play_to_images_sequence','play_to_video_file'}


def _guarded_action(method):
    def checked(action_id):
        _core._check_action(action_id)
        return method(action_id)
    return checked


def _guarded_attract(method):
    def checked(*args,**kwargs):
        _core._check_relaxation()
        return method(*args,**kwargs)
    return checked


def _public_get(obj, path):
    for part in path.split('.'):
        if part in _UNSAFE_RENDER:
            raise ValueError('Use external Bridge.render_range to avoid native playback during MCP calls')
        if part=='get_cycles_in_frames':
            raise _core.CapabilityError('Use Animation.cycle_zones to avoid borrowed cycle records')
        if not part or part.startswith('_'):
            raise ValueError('Only public attribute paths are supported')
        obj = getattr(obj, part)
        if part=='call_action':
            obj = _guarded_action(obj)
        if part=='attract':
            obj = _guarded_attract(obj)
    return obj


def _target(target, scene=None, refs=None):
    refs = refs or {}
    if target in refs:
        return refs[target]
    if target == 'csc' or target.startswith('csc.'):
        return _core.csc() if target == 'csc' else _public_get(_core.csc(), target[4:])
    if target == 'app':
        return _core.app()
    managers = {'actions': 'get_action_manager', 'scene_manager': 'get_scene_manager',
                'data_source': 'get_data_source_manager', 'settings': 'get_setting_manager',
                'tools_manager': 'get_tools_manager', 'clipboard': 'get_scene_clipboard',
                'status_manager': 'get_status_manager', 'file_dialogs': 'get_file_dialog_manager'}
    if target=='tool:DataSourceManager':
        target='data_source'
    if target in managers:
        return getattr(_core.app(), managers[target])()
    if target.startswith('tool:') or target.startswith('editor:'):
        kind, name = target.split(':', 1)
        return _core.tool(name, scene, editor=kind == 'editor')
    if target == 'view':
        return _core.view_scene(scene)
    if target == 'boundary':
        return _core.view_scene(scene).animation_boundary()
    if target == 'viewport':
        return _core.view_scene(scene).active_viewport()
    if target == 'viewport_domain':
        return _core.view_scene(scene).active_viewport().domain_viewport()
    if target in ('groups','mirror'):
        name = 'SelectionGroupsTool' if target=='groups' else 'MirrorTool'
        return _core.tool(name,scene,editor=True).core()
    if target == 'additive':
        return _core.csc().additive_layers.get_manager(_core.domain_scene(scene))
    if target == 'pivot':
        return _core.domain_scene(scene).selector().pivot()
    ds = _core.domain_scene(scene)
    if target == 'scene':
        return ds
    viewers = {'model': 'model_viewer', 'data': 'data_viewer', 'behaviour': 'behaviour_viewer',
               'layers': 'layers_viewer', 'selector': 'selector', 'layer_selector': 'get_layers_selector',
               'assets': 'assets_manager'}
    if target in viewers:
        return getattr(ds, viewers[target])()
    raise ValueError('Unknown target: ' + str(target))


def _decode(value, scene=None, refs=None):
    """Decode {$ref:...}, {$enum:...}, {$type:...,args:[...]} native arguments."""
    if isinstance(value, list):
        return [_decode(v, scene, refs) for v in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {'$ref'}:
        return _target(value['$ref'], scene, refs)
    if set(value) == {'$enum'}:
        return _target(value['$enum'], scene, refs)
    if set(value) == {'$set'}:
        return set(_decode(v, scene, refs) for v in value['$set'])
    if set(value)=={'$object'}:
        from . import Scene
        return Scene.resolve_object(value['$object'],scene)
    if set(value)=={'$layer'}:
        from . import Timeline
        return Timeline._layer_ids([value['$layer']],_core.domain_scene(scene))[0]
    if set(value)=={'$tuple'}:
        return tuple(_decode(v,scene,refs) for v in value['$tuple'])
    if set(value)=={'$map'}:
        return {_decode(k,scene,refs):_decode(v,scene,refs) for k,v in value['$map']}
    if set(value)=={'$array'}:
        import numpy as np
        array = np.asarray(_decode(value['$array'],scene,refs),dtype=np.float32)
        if not array.size or not np.isfinite(array).all():
            raise ValueError('Expected nonempty finite float32 array')
        return array
    if set(value)=={'$item'}:
        obj,key = value['$item']
        return _decode(obj,scene,refs)[_decode(key,scene,refs)]
    if set(value)=={'$slice'}:
        obj,start,stop = value['$slice']
        return _decode(obj,scene,refs)[start:stop]
    if set(value)=={'$keys'}:
        return list(_decode(value['$keys'],scene,refs).keys())
    if '$type' in value:
        if set(value) - {'$type', 'args', 'kwargs'}:
            raise ValueError('Unexpected typed argument keys')
        constructor = _target(value['$type'], scene, refs)
        return constructor(*_decode(value.get('args', []), scene, refs),
                           **_decode(value.get('kwargs', {}), scene, refs))
    return {k: _decode(v, scene, refs) for k, v in value.items()}


def members(target='app', query='', details=False, scene=None):
    """Inspect public runtime members without invoking methods or properties."""
    obj = _target(target, scene)
    result = []
    for name in dir(obj):
        if name.startswith('_') or query.casefold() not in name.casefold():
            continue
        descriptor = inspect.getattr_static(obj, name, None)
        entry = {'name': name, 'kind': type(descriptor).__name__}
        if details:
            entry['help'] = inspect.getdoc(descriptor)
        result.append(entry)
    return result


def get(target, attribute, scene=None):
    """Read a public native attribute (methods are not invoked)."""
    return _core.jsonable(_public_get(_target(target, scene), attribute))


def invoke(target, method, args=None, kwargs=None, scene=None):
    """Call public API using structured args. Editors require pipeline(edit=True).

    Use typed args, e.g. {'$type':'csc.model.ObjectId','args':['GUID']}.
    This is low-level: method availability and parameter meaning come from stubs.
    """
    function = _public_get(_target(target, scene), method)
    if not callable(function):
        raise TypeError(method + ' is not callable; use API.get')
    return _core.jsonable(function(*_decode(args or [], scene), **_decode(kwargs or {}, scene)))


def pipeline(steps, edit=False, label='CascadeurTools API pipeline', scene=None, update=True, session=False):
    """Chain native calls without writing Python. Steps use target, call/get/set.

    Each step: {target, call, args?, kwargs?, as?}, {target,get,as?}, or
    {target,set,value}. '$ref' reuses native intermediate values within this call.
    edit=True provides model_editor, update_editor, scene_updater (or edit_scene),
    and optionally session. The return contains JSON-converted step results.
    A typed target such as {"$type":"csc.tools.RenderParameters"} constructs the receiver.
    Entire pipeline runs in one host edit, but rollback is NOT guaranteed.
    """
    if not isinstance(steps, list) or any(type(v)!=bool for v in (edit,update,session)):
        raise ValueError('steps must be a list')
    for step in steps:
        if not isinstance(step, dict) or 'target' not in step or len(set(step) & {'call', 'get', 'set'}) != 1:
            raise ValueError('Each step needs target and exactly one of call/get/set')
        for key in set(step) & {'call', 'get', 'set'}:
            if not isinstance(step[key], str) or any(p.startswith('_') or not p for p in step[key].split('.')):
                raise ValueError('Only public paths are allowed')
            if _UNSAFE_RENDER.intersection(step[key].split('.')):
                raise ValueError('Use Bridge.render_range')
            if 'get_cycles_in_frames' in step[key].split('.'):
                raise _core.CapabilityError('Use Animation.cycle_zones to avoid borrowed cycle records')
            if key=='call' and step[key].split('.')[-1]=='attract':
                _core._check_relaxation()
            if step[key].split('.')[-1]=='call_action' and isinstance(step.get('args'),list):
                args=step['args']
                if len(args)==1 and isinstance(args[0],str):
                    _core._check_action(args[0])
        if 'as' in step and (not isinstance(step['as'], str) or not step['as'] or step['as'].startswith('_')):
            raise ValueError('Invalid reference name')
        action = next(iter(set(step)&{'call','get','set'}))
        allowed = {'target','as','emit',action} | {'call':{'args','kwargs'},'set':{'value'},'get':set()}[action]
        receiver=step['target']
        if (step.keys()-allowed or not (isinstance(receiver,str) and receiver or
                isinstance(receiver,dict) and (set(receiver) in ({'$item'},{'$ref'},{'$object'},{'$layer'})
                or '$type' in receiver and set(receiver)<={'$type','args','kwargs'}))
                or type(step.get('emit',True))!=bool or action=='set' and 'value' not in step
                or not isinstance(step.get('args',[]),list) or not isinstance(step.get('kwargs',{}),dict)):
            raise ValueError('Invalid '+action+' step')
    def run(refs):
        results = []
        for step in steps:
            obj = (_target(step['target'], scene, refs) if isinstance(step['target'],str)
                   else _decode(step['target'],scene,refs))
            if 'call' in step:
                result = _public_get(obj, step['call'])(*_decode(step.get('args', []), scene, refs),
                                                        **_decode(step.get('kwargs', {}), scene, refs))
            elif 'get' in step:
                result = _public_get(obj, step['get'])
            else:
                attr = step['set']
                parent, _, leaf = attr.rpartition('.')
                holder = _public_get(obj, parent) if parent else obj
                setattr(holder, leaf, _decode(step['value'], scene, refs))
                result = getattr(holder, leaf)
            if 'as' in step:
                refs[step['as']] = result
            if step.get('emit',True):
                results.append(_core.jsonable(result))
        return results
    if not edit:
        return run({})
    def callback(model, upd, third, *extra):
        refs = {'model_editor': model, 'update_editor': upd,
                'scene_updater' if update else 'edit_scene': third}
        if extra:
            refs['session'] = extra[0]
        return run(refs)
    return _core.edit(label, callback, scene, update=update, session=session)


def tools(details=False, scene=None):
    """List tools registered in this running build; optionally inspect editors."""
    result = []
    for item in _core.app().get_tools_manager().tools():
        name = item.name() if callable(getattr(item,'name',None)) else type(item).__name__
        entry = {'name': name, 'type': type(item).__name__}
        if details:
            entry['members'] = [{'name':k,'kind':type(inspect.getattr_static(item,k,None)).__name__}
                                for k in dir(item) if not k.startswith('_')]
            entry['target'] = 'data_source' if name=='DataSourceManager' else 'tool:'+name
            if callable(getattr(item,'editor',None)):
                try:
                    editor=item.editor(_core.view_scene(scene))
                    if editor is not None:
                        entry['editor']=[k for k in dir(editor) if not k.startswith('_')]
                except Exception as exc:
                    entry['editor_error']=str(exc)
        result.append(entry)
    return result


def actions(query='', limit=50, offset=0):
    """Search documented action IDs; catalog presence is not runtime verification."""
    path = Path(__file__).parent / 'data' / 'actions.json'
    with path.open(encoding='utf-8') as f:
        data = json.load(f)
    entries = data.get('actions', []) if isinstance(data, dict) else data
    hits = [row for row in entries if query.casefold() in json.dumps(row, ensure_ascii=False).casefold()]
    _core.require(isinstance(limit, int) and limit > 0 and isinstance(offset, int) and offset >= 0, 'Invalid pagination')
    return {'total': len(hits), 'offset': offset, 'items': hits[offset:offset + limit]}


def action(action_id):
    """Dispatch a documented menu action; check scene after asynchronous actions."""
    return _core.action(action_id)


def stub_index(query='', limit=30, offset=0):
    """Search full local csc signature index offline, without importing csc."""
    path = Path(__file__).parent / 'data' / 'api_index.json'
    with path.open(encoding='utf-8') as f:
        data = json.load(f)
    hits = [row for row in data['symbols'] if query.casefold() in (row['path'] + ' ' + row.get('signature', '')).casefold()]
    _core.require(isinstance(limit, int) and limit > 0 and isinstance(offset, int) and offset >= 0, 'Invalid pagination')
    return {'total': len(hits), 'offset': offset, 'items': hits[offset:offset + limit]}


def build_stub_index(stub_root=None, output=None):
    """Rebuild API index from the installed .pyi files after a Cascadeur upgrade."""
    root = Path(stub_root or _core.install_root() / 'resources/scripts/stubs/csc')
    output = Path(output or Path(__file__).parent / 'data/api_index.json')
    symbols, hashes = [], {}
    for file in sorted(root.rglob('*.pyi')):
        relative = file.relative_to(root)
        parts = list(relative.with_suffix('').parts)
        if parts[-1] == '__init__':
            parts.pop()
        module = '.'.join(['csc'] + parts)
        data = file.read_bytes()
        hashes[str(relative)] = hashlib.sha256(data).hexdigest()
        # pybind11 stubs can declare enum members named Python keywords.
        source = re.sub(r'(?m)^(\s*)(None|True|False)(\s*:)', r'\1\2_\3', data.decode('utf-8-sig'))
        tree = ast.parse(source)
        def visit(nodes, prefix):
            for node in nodes:
                if isinstance(node, ast.ClassDef):
                    path = prefix + '.' + node.name
                    symbols.append({'path': path, 'kind': 'class', 'source': str(relative), 'line': node.lineno})
                    visit(node.body, path)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (node.name=='__init__' or not node.name.startswith('_')):
                    signature = ast.unparse(node.args)
                    returns = ' -> ' + ast.unparse(node.returns) if node.returns else ''
                    decorators = [ast.unparse(d) for d in node.decorator_list]
                    kind = ('constructor' if node.name=='__init__' else
                            'property' if 'property' in decorators else
                            'setter' if any(d.endswith('.setter') for d in decorators) else 'callable')
                    symbols.append({'path': prefix if kind=='constructor' else prefix+'.'+node.name,
                                    'kind':kind,'decorators':decorators,
                                    'signature': '(' + signature + ')' + returns,
                                    'source': str(relative), 'line': node.lineno})
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and not node.target.id.startswith('_'):
                    attr_name = node.target.id[:-1] if node.target.id in ('None_', 'True_', 'False_') else node.target.id
                    symbols.append({'path': prefix + '.' + attr_name, 'kind': 'attribute',
                                    'signature': ast.unparse(node.annotation), 'source': str(relative), 'line': node.lineno})
        visit(tree.body, module)
    _core.require(bool(symbols), 'No .pyi files found at ' + str(root))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({'schema': 2, 'stub_hashes': hashes, 'symbols': symbols}, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'files': len(hashes), 'symbols': len(symbols), 'path': str(output)}


def diagnostics():
    """Read-only runtime information and scene/tool counts; no scene mutation."""
    import sys
    application = _core.app()
    scenes = application.get_scene_manager().scenes()
    return {'python': sys.version.split()[0], 'library_root': str(_core.library_root()),
            'install_root': str(_core.install_root()),
            'scene_count': len(scenes), 'tool_count': len(application.get_tools_manager().tools()),
            'export_available': application.is_export_available(),
            'pro_features_available': application.is_pro_features_available()}
