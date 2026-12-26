"""Dialog-free FBX/DAE and GLB/glTF import/export using bundled native APIs.

Source: resources/scripts/stubs/csc/fbx.pyi and glb.pyi, Cascadeur 2026.2.3.
Export methods enforce output paths and explicit overwrite. Native imports may
emit errors in the Cascadeur event log; their None return means returned, not a
guarantee that the desired animation or model was successfully imported.
"""
from __future__ import annotations

import math
from pathlib import Path
from . import _core


_EXPORT_METHODS = {
    "scene": ("export_all_objects", True),
    "model": ("export_model", True),
    "animation": ("export_joints", False),
    "scene_selected": ("export_scene_selected", False),
    "scene_selected_frames": ("export_scene_selected_frames", False),
    "scene_selected_objects": ("export_scene_selected_objects", False),
    "animation_selected": ("export_joints_selected", False),
    "animation_selected_frames": ("export_joints_selected_frames", False),
    "animation_selected_objects": ("export_joints_selected_objects", False),
}


def _input_path(path, extensions):
    value = Path(path).expanduser().resolve()
    if value.suffix.lower() not in extensions:
        raise ValueError("Expected file extension: " + ", ".join(extensions))
    if not value.is_file():
        raise FileNotFoundError(str(value))
    return value


def _output_path(path, overwrite, extensions):
    value = Path(path).expanduser().resolve()
    if value.suffix.lower() not in extensions:
        raise ValueError("Expected file extension: " + ", ".join(extensions))
    if value.exists() and not overwrite:
        raise FileExistsError("Pass overwrite=True to replace: " + str(value))
    if value.exists() and not value.is_file():
        raise IsADirectoryError(str(value))
    if not value.parent.is_dir():
        raise FileNotFoundError("Output directory does not exist: " + str(value.parent))
    return value


def _fingerprint(path):
    if not path.is_file():
        return None
    info = path.stat()
    return info.st_mtime_ns, info.st_size


def _export_result(path, before):
    after = _fingerprint(path)
    if after is None or after[1] == 0:
        raise RuntimeError("Cascadeur did not produce a nonempty output file: " + str(path))
    if before == after:
        raise RuntimeError("Output file did not change; inspect Cascadeur's event log: " + str(path))
    return {"status": "exported", "path": str(path), "bytes": after[1]}


def _loader(scene=None):
    tool = _core.tool("FbxSceneLoader")
    return tool.get_fbx_loader(_core.view_scene(scene))


def _take(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < -1:
        raise ValueError("take must be -1 (default) or a nonnegative integer")
    return value


def make_settings(mode=None, up_axis=None, bake_animation=None, apply_euler_filter=None):
    """Construct native FbxSettings, leaving unspecified fields at host defaults.

    mode: Binary/Ascii. up_axis: X/Y/Z. Boolean options must be actual bools.
    Pass this object or a same-key dictionary to import/export settings.
    """
    if mode is not None and mode not in ("Binary", "Ascii"):
        raise ValueError("mode must be Binary or Ascii")
    if up_axis is not None and up_axis not in ("X", "Y", "Z"):
        raise ValueError("up_axis must be X, Y or Z")
    for label, value in (("bake_animation", bake_animation), ("apply_euler_filter", apply_euler_filter)):
        if value is not None and not isinstance(value, bool):
            raise ValueError(label + " must be a bool")
    fbx = _core.csc().fbx
    settings = fbx.FbxSettings()
    if mode is not None:
        settings.mode = getattr(fbx.FbxSettingsMode, mode)
    if up_axis is not None:
        settings.up_axis = getattr(fbx.FbxSettingsAxis, up_axis)
    if bake_animation is not None:
        settings.bake_animation = bake_animation
    if apply_euler_filter is not None:
        settings.apply_euler_filter = apply_euler_filter
    return settings


def _settings(value):
    return make_settings(**value) if isinstance(value, dict) else value


def set_settings(settings, scene=None):
    """Set persistent loader FBX settings; unspecified dict fields use host defaults."""
    value = _settings(settings)
    _loader(scene).set_settings(value)
    return {"mode": value.mode.name, "up_axis": value.up_axis.name,
            "bake_animation": value.bake_animation, "apply_euler_filter": value.apply_euler_filter}


def takes(path, scene=None):
    """List animation takes with the zero-based indices accepted by import methods."""
    path = _input_path(path, (".fbx", ".dae"))
    names = _loader(scene).get_takes(_core.csc().Path(str(path)))
    return [{"index": i, "name": name} for i, name in enumerate(names)]


def import_scene(path, take=-1, set_offset=True, settings=None, scene=None):
    """Import scene/model/animation into the supplied/current tab."""
    path = _input_path(path, (".fbx", ".dae"))
    take = _take(take)
    if not isinstance(set_offset, bool):
        raise ValueError("set_offset must be a bool")
    loader = _loader(scene)
    if settings is not None:
        loader.set_settings(_settings(settings))
    loader.import_scene(_core.csc().Path(str(path)), take, set_offset)
    return {"status": "returned", "path": str(path), "operation": "import_scene", "take": take}


def import_model(path, add=False, selected=False, settings=None, scene=None):
    """Import model, add model, or add model to selected joints (add=True)."""
    path = _input_path(path, (".fbx", ".dae"))
    if type(add)!=bool or type(selected)!=bool:
        raise ValueError('add and selected must be booleans')
    if selected and not add:
        raise ValueError("selected=True requires add=True")
    if add:
        ds=_core.domain_scene(scene)
        before=set(ds.model_viewer().get_objects())
        if selected:
            from . import Skeleton
            bv=ds.behaviour_viewer()
            if not any(not bv.get_behaviour_by_name(i,'Joint').is_null()
                       for i in Skeleton.resolve_many(None,ds)):
                raise ValueError('Select target joints for the new model')
    loader = _loader(scene)
    if settings is not None:
        loader.set_settings(_settings(settings))
    method = "add_model_to_selected" if selected else "add_model" if add else "import_model"
    getattr(loader, method)(_core.csc().Path(str(path)))
    if add:
        after=set(ds.model_viewer().get_objects())
        if not before<after:
            raise _core.CascadeurError('No verified additions. Check FBX name conflicts and the event log before retrying')
        return dict(status='verified',path=str(path),operation=method,added=sorted(map(str,after-before)))
    return {"status": "returned", "path": str(path), "operation": method}


def add_model(path, selected=False, settings=None, scene=None):
    """Add model without replacing existing scene objects."""
    return import_model(path, add=True, selected=selected, settings=settings, scene=scene)


def import_animation(path, take=-1, target="all", settings=None, scene=None):
    """Import animation into all, selected_frames, or selected_objects."""
    methods = {"all": "import_animation", "selected_frames": "import_animation_to_selected_frames",
               "selected_objects": "import_animation_to_selected_objects"}
    if target not in methods:
        raise ValueError("target must be all, selected_frames or selected_objects")
    path = _input_path(path, (".fbx", ".dae"))
    take = _take(take)
    loader = _loader(scene)
    if settings is not None:
        loader.set_settings(_settings(settings))
    getattr(loader, methods[target])(_core.csc().Path(str(path)), take)
    return {"status": "returned", "path": str(path), "operation": methods[target], "take": take}


def export(path, kind="scene", settings=None, overwrite=False, scene=None):
    """Export FBX with explicit kind and verify a nonempty file was written.

    Kinds: scene/model/animation; scene_selected, scene_selected_frames,
    scene_selected_objects; animation_selected, animation_selected_frames,
    animation_selected_objects. Selection-dependent variants use current selection.
    Native _selected is distinct from _selected_objects and is preserved verbatim.
    """
    if kind not in _EXPORT_METHODS:
        raise ValueError("Unknown export kind; expected " + ", ".join(_EXPORT_METHODS))
    path = _output_path(path, overwrite, (".fbx", ".dae"))
    if not _core.app().is_export_available():
        raise RuntimeError("File export is unavailable in the current Cascadeur license/session")
    loader = _loader(scene)
    if settings is not None:
        loader.set_settings(_settings(settings))
    before = _fingerprint(path)
    method, uses_path_object = _EXPORT_METHODS[kind]
    argument = _core.csc().Path(str(path)) if uses_path_object else str(path)
    getattr(loader, method)(argument)
    result = _export_result(path, before)
    result["kind"] = kind
    return result


def selection_parents(scene=None):
    """Return missing exportable transform ancestors of the selected FBX objects."""
    from . import Skeleton
    ds=_core.domain_scene(scene)
    ids=Skeleton.resolve_many(None,ds)
    rows={str(i):Skeleton._record(i,ds) for i in ds.model_viewer().get_objects()}
    relevant={k for k,r in rows.items() if {'FbxExport','Transform'}<=set(r['behaviours'])}
    selected=set(map(str,ids))
    if not selected & relevant:
        raise ValueError('Select at least one FBX transform')
    missing=set()
    for obj in selected & relevant:
        visited={obj}
        parent=rows[obj]['parent']
        while parent in relevant:
            if parent in visited:
                raise ValueError('Cyclic export hierarchy')
            visited.add(parent)
            if parent not in selected:
                missing.add(parent)
            parent=rows[parent]['parent']
    return [dict(id=i,name=rows[i]['name']) for i in sorted(missing)]


def export_scene(path, target="all", settings=None, overwrite=False, scene=None, include_parents=False):
    """Export an FBX scene. For selected_objects optionally add missing ancestors for this export."""
    if target not in ("all", "selected", "selected_frames", "selected_objects"):
        raise ValueError("Unknown export target")
    if type(include_parents)!=bool or include_parents and target!='selected_objects':
        raise ValueError('include_parents is a boolean for selected_objects only')
    if target=='selected_objects':
        from . import _state
        missing=selection_parents(scene)
        if missing:
            if not include_parents:
                raise ValueError('Missing selected FBX parents: '+str(missing))
            ds=_core.domain_scene(scene)
            if ds!=_core.domain_scene():
                raise ValueError('Parent expansion requires the active scene')
            initial=list(ds.selector().selected().ordered_ids)
            if any(not isinstance(i,_core.csc().model.ObjectId) for i in initial):
                raise ValueError('Only object selections can be expanded')
            try:
                _state._ordered_select(initial+[i['id'] for i in missing])
                if selection_parents(ds):
                    raise RuntimeError('Missing ancestors after selection expansion')
                result=export(path,'scene_selected_objects',settings,overwrite,ds)
            finally:
                if ds==_core.domain_scene():
                    _state._ordered_select(initial)
            if ds!=_core.domain_scene() or list(ds.selector().selected().ordered_ids)!=initial:
                raise RuntimeError('Check selection after FBX export')
            return dict(result,included_parents=missing)
    return export(path, "scene" if target == "all" else "scene_" + target,
                  settings, overwrite, scene)


def export_animation(path, target="all", settings=None, overwrite=False, scene=None):
    """Export joint animation with optional object/frame selection."""
    if target not in ("all", "selected", "selected_frames", "selected_objects"):
        raise ValueError("Unknown export target")
    return export(path, "animation" if target == "all" else "animation_" + target,
                  settings, overwrite, scene)


def export_model(path, settings=None, overwrite=False, scene=None):
    """Export the model using the native model-only export path."""
    return export(path, "model", settings, overwrite, scene)


_GLB_COMMON = {"for_selected_interval", "for_selected_objects", "fps", "include_animation",
               "scale_factor", "throw_exception"}
_GLB_IMPORT = {"adjust_meshes_rotations", "ignore_mesh_transform", "include_objects",
               "is_update_mode", "move_meshes_to_root"}
_GLB_EXPORT = {"add_stub_material_if_need", "call_process_skinned_mesh", "minimize_skins_count",
               "normalize_weights", "remove_empty_nodes", "rotate_meshes_primitive_attributes",
               "scale_meshes_primitive_attributes", "set_parents_for_meshes",
               "translate_meshes_primitive_attributes", "unset_parents_of_meshes", "weights_per_vertex_limit"}


def _glb_options(options, exporting):
    if options is not None and not isinstance(options, dict):
        raise TypeError("GLB options must be a dictionary")
    options = dict(options or {})
    allowed = _GLB_COMMON | (_GLB_EXPORT if exporting else _GLB_IMPORT)
    unknown = set(options) - allowed
    if unknown:
        raise ValueError("Unknown GLB options: " + ", ".join(sorted(unknown)))
    # Surface native failures as Python exceptions, instead of silent event-log errors.
    options.setdefault("throw_exception", True)
    for key, value in options.items():
        if key in ("fps", "scale_factor"):
            if key == "scale_factor" and value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(key + " must be a finite positive number")
        elif key == "weights_per_vertex_limit":
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
                raise ValueError("weights_per_vertex_limit must be None or a positive integer")
        elif not isinstance(value, bool):
            raise ValueError(key + " must be a bool")
    glb = _core.csc().glb
    result = glb.ExportOptions() if exporting else glb.ImportOptions()
    for key, value in options.items():
        setattr(result, key, value)
    return result


def inspect_gltf(path):
    """Check text glTF 2.0 JSON, embedded/local buffer sizes, images and view bounds."""
    import base64
    import json
    from urllib.parse import unquote, unquote_to_bytes, urlsplit
    path = _input_path(path, ('.gltf',))
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(doc,dict) or doc.get('asset',{}).get('version') != '2.0':
        raise ValueError('Expected glTF 2.0 JSON')
    external = []
    def size(uri):
        if not isinstance(uri,str) or not uri:
            raise ValueError('Missing glTF resource URI')
        if uri.startswith('data:'):
            header, payload = uri.split(',',1)
            data = unquote_to_bytes(payload)
            return len(base64.b64decode(data,validate=True) if header.endswith(';base64') else data)
        parsed = urlsplit(uri)
        if parsed.scheme or parsed.netloc:
            raise ValueError('Only local relative glTF resources are supported')
        item = (path.parent / unquote(parsed.path)).resolve()
        if not item.is_relative_to(path.parent) or not item.is_file():
            raise ValueError('Missing or non-local glTF resource: '+uri)
        external.append(uri)
        return item.stat().st_size
    lengths = []
    for buf in doc.get('buffers',[]):
        length = buf.get('byteLength')
        if type(length) is not int or length <= 0 or size(buf.get('uri')) < length:
            raise ValueError('Invalid or truncated glTF buffer')
        lengths.append(length)
    views = doc.get('bufferViews',[])
    for view in views:
        i, start, n = view.get('buffer'), view.get('byteOffset',0), view.get('byteLength')
        if (not all(type(v) is int for v in (i,start,n)) or not 0<=i<len(lengths)
                or start<0 or n<=0 or start+n>lengths[i]):
            raise ValueError('Out of range glTF bufferView')
    for image in doc.get('images',[]):
        if 'uri' in image:
            if not size(image['uri']):
                raise ValueError('Empty glTF image')
        elif type(image.get('bufferView')) is not int or not 0<=image['bufferView']<len(views):
            raise ValueError('Missing glTF image bufferView')
    return {'version':'2.0','buffers': lengths, 'external':external,
            **{k:len(doc.get(k,[])) for k in ('meshes','nodes','skins','animations','images','bufferViews')}}


def import_glb(path, options=None, scene=None):
    """Import GLB/glTF. Set include_animation=True and matching fps for animation."""
    path = _input_path(path, (".glb", ".gltf"))
    if path.suffix.lower() == '.gltf':
        inspect_gltf(path)
    settings = _glb_options(options, False)
    from . import Scene
    domain = _core.domain_scene(scene)
    Scene._protect_import(domain)
    _core.csc().glb.process_import(domain, str(path), settings)
    return {"status": "returned", "path": str(path), "operation": "import_glb",
            "include_animation": settings.include_animation, "fps": settings.fps}


def export_glb(path, options=None, overwrite=False, scene=None):
    """Export GLB/glTF. Animation defaults off; set include_animation=True on both ends."""
    path = _output_path(path, overwrite, (".glb", ".gltf"))
    if not _core.app().is_export_available():
        raise RuntimeError("File export is unavailable in the current Cascadeur license/session")
    settings = _glb_options(options, True)
    before = _fingerprint(path)
    _core.csc().glb.process_export(_core.domain_scene(scene), str(path), settings)
    result = {**_export_result(path, before), "include_animation": settings.include_animation,
              "fps": settings.fps}
    if path.suffix.lower()=='.gltf':
        result['gltf'] = inspect_gltf(path)
    return result


def _binary(path):
    from ._fbx_clock import Binary
    p = _input_path(path,('.fbx',))
    if p.stat().st_size>256*1024**2:
        raise ValueError('Use a joint-only file under 256 MiB')
    return Binary(p.read_bytes())


def inspect_timing(path):
    """Check binary FBX time mode, take span and all baked curve timestamps."""
    return _binary(path).info()


def calibrate(path, output, target_fps, *, expected_fps=None, apply=False):
    """Preview or create a new clock-adjusted FBX. Preserve key order and values, not duration."""
    from . import AnimationTiming as T
    from ._fbx_clock import Binary
    if type(apply)!=bool:
        raise ValueError('apply must be boolean')
    dest = _output_path(output,False,('.fbx',))
    source = _binary(path)
    if expected_fps is not None and T._rate(expected_fps)!=source.fps:
        raise ValueError('Unexpected FBX sample rate')
    content = source.convert(target_fps)
    result = Binary(content)
    if (result.fps!=T._rate(target_fps) or result.count!=source.count or
            result.samples!=source.samples or len(result.arrays)!=len(source.arrays)):
        raise ValueError('Converted grid does not match the request')
    report = dict(status='preview',applied=False,path=str(dest),source=source.info(),
                  output=result.info(),duration_factor=str(source.fps/result.fps))
    if apply:
        with dest.open('xb') as f:
            f.write(content)
        if dest.read_bytes()!=content:
            raise RuntimeError('Unexpected FBX readback. Inspect the new file')
        report.update(status='exported',applied=True)
    return report


def import_calibrated(path, proxy, *, expected_fps=None, apply=False):
    """Stage a sample-preserving proxy at the empty tab's fps. Verify in a later request."""
    from . import Scene, Timeline, IKConstraints, Workflow
    if (Scene.current()['object_count'] or Scene.current()['path'] or IKConstraints._busy()
            or IKConstraints.status()['active'] or Workflow.active() and not Workflow._advancing):
        raise RuntimeError('Use an idle empty unsaved tab')
    report = calibrate(path,proxy,Timeline.playback()['fps'],expected_fps=expected_fps,apply=apply)
    if apply:
        report['status'] = 'unverified'
        report['native'] = import_scene(report['path'],set_offset=False)
    return report


def export_calibrated(path, target_fps, *, expected_count=None, apply=False):
    """Export all joint samples on a new FBX grid. Require a full one-key-per-frame file."""
    import tempfile
    from . import Timeline, IKConstraints, Workflow, AnimationTiming as T
    if (type(apply)!=bool or IKConstraints._busy() or IKConstraints.status()['active']
            or Workflow.active() and not Workflow._advancing):
        raise ValueError('Use boolean apply and an idle scene')
    dest = _output_path(path,False,('.fbx',))
    n = Timeline.info()['frame_count']
    if n<2 or expected_count is not None and (type(expected_count)!=int or expected_count!=n):
        raise ValueError('Unexpected frame count or static clip')
    target = T.clock(target_fps,n)
    rate = Timeline.playback()['fps']
    if not apply:
        return dict(status='preview',applied=False,source=T.clock(rate,n),target=target,path=str(dest))
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        raw = Path(tmp)/dest.name
        export_animation(str(raw))
        if inspect_timing(raw)['clock']['count']!=n:
            raise ValueError('Export omitted or added samples')
        return calibrate(raw,dest,target_fps,expected_fps=rate,apply=True)


def verify_import(reference, path, *, proxy=None, mapping=None, position=.001,
                  rotation=.001, scale=.0001, seconds=.000001, limit=5):
    """Read all imported joints, verify sample coverage, duration and pose against a source capture."""
    from . import AnimationTiming as T, Sampling, Timeline
    original = _binary(path)
    info = original.info()
    source = info['clock']
    if T._dense(reference)!=source['count'] or not {'position','rotation'}<=set(reference['channels']):
        raise ValueError('Require position and rotation for every source sample')
    grid = source
    if proxy is not None:
        candidate = _binary(proxy)
        via = candidate.info()
        grid = via['clock']
        if candidate.data!=original.convert(grid['rate']):
            raise ValueError('Proxy does not derive from this source')
    actual = Sampling.capture(space=reference['space'],channels=reference['channels'])
    rate = Timeline.playback()['fps']
    report = T.compare(reference,actual,source['rate'],rate,
                       mode='time' if proxy is None else 'index',mapping=mapping,
                       position=position,rotation=rotation,scale=scale,seconds=seconds,limit=limit)
    exact = (T._rate(rate)==T._rate(grid['rate']) and grid['count']==len(actual['frames']))
    report.update(grid_ok=exact,ok=bool(exact and report['ok']),file=info)
    report['status'] = 'verified' if report['ok'] else 'exceeded'
    return report


def restore_timing(reference, path, proxy, output, *, mapping=None, position=.001,
                   rotation=.001, scale=.0001, apply=False):
    """Verify a proxy scene against approved poses and export its samples on the original grid."""
    if type(apply)!=bool:
        raise ValueError('apply must be boolean')
    check = verify_import(reference,path,proxy=proxy,mapping=mapping,position=position,
                          rotation=rotation,scale=scale)
    if not check['ok']:
        return dict(ok=False,status='unmet',applied=False,check=check)
    source = check['file']['clock']
    result = export_calibrated(output,source['rate'],expected_count=source['count'],apply=apply)
    result['check'] = check
    return result
