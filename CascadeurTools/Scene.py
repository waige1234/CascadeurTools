"""Scene tabs, object discovery/selection, viewport cameras and application actions.

API source: bundled csc/app, csc/domain, csc/model and csc/view stubs (2026.2.3).
All host calls must execute inside Cascadeur's GUI/scene-idle thread.
"""
from __future__ import annotations

import fnmatch
import functools
import json
import math
from pathlib import Path

from . import _core


def current(scene=None):
    """Return compact information about the active or supplied scene."""
    view = _core.view_scene(scene)
    domain = view.domain_scene()
    return {"name": view.name(), "path": view.get_path_name(),
            "frame": domain.get_current_frame(),
            "object_count": len(domain.model_viewer().get_objects()),
            "selection_count": len(domain.selector().selected().ids),
            "viewport_count": len(view.viewports())}


def info(scene=None):
    """Return the compact scene overview (alias of current)."""
    return current(scene)


def list_scenes():
    """List open scene tabs with zero-based indices for activate/close."""
    manager = _core.app().get_scene_manager()
    active = manager.current_scene()
    return [{"index": i, "name": s.name(), "path": s.get_path_name(),
             "active": s == active} for i, s in enumerate(manager.scenes())]


def _tab(scene):
    if isinstance(scene, int) and not isinstance(scene, bool):
        scenes = _core.app().get_scene_manager().scenes()
        if not 0 <= scene < len(scenes):
            raise IndexError("Scene tab index out of range")
        return scenes[scene]
    return _core.view_scene(scene)


def _tab_guard():
    if _loading or _pending_imports:
        raise _core.CascadeurError('Let Cascadeur idle after loading a scene or GLB. Use a separate run_script call')


def new(activate=True):
    """Create a new scene tab, optionally making it active."""
    _tab_guard()
    manager = _core.app().get_scene_manager()
    view = manager.create_application_scene()
    if activate:
        manager.set_current_scene(view)
    return current(view)


def activate(scene):
    """Activate a scene by tab index or native view/domain scene."""
    _tab_guard()
    view = _tab(scene)
    _core.app().get_scene_manager().set_current_scene(view)
    return current(view)


@functools.lru_cache(maxsize=1)
def _memory_api():
    """Reuse the structure type. ctypes.POINTER retains every distinct target type."""
    import ctypes as c
    from ctypes import wintypes as w
    class Counters(c.Structure):
        _fields_ = [('cb',w.DWORD), ('faults',w.DWORD)] + [
            (name,c.c_size_t) for name in
            ('peak','resident','peak_paged','paged','peak_nonpaged','nonpaged',
             'pagefile','peak_pagefile','private')]
    kernel = c.WinDLL('kernel32',use_last_error=True)
    api = c.WinDLL('psapi',use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    api.GetProcessMemoryInfo.argtypes = (w.HANDLE,c.POINTER(Counters),w.DWORD)
    api.EmptyWorkingSet.argtypes = (w.HANDLE,)
    return Counters,kernel,api


def _process_memory(trim=False):
    """Windows PROCESS_MEMORY_COUNTERS_EX, restricted to the calling process."""
    import ctypes as c
    Counters,kernel,api = _memory_api()
    process = kernel.GetCurrentProcess()
    stats = Counters()
    stats.cb = c.sizeof(stats)
    if trim and not api.EmptyWorkingSet(process):
        raise c.WinError(c.get_last_error())
    if not api.GetProcessMemoryInfo(process,c.byref(stats),stats.cb):
        raise c.WinError(c.get_last_error())
    # Round up so the guard never overstates remaining headroom.
    return dict(resident_mib=math.ceil(stats.resident/1048576),
                private_mib=math.ceil(stats.private/1048576))


def _memory_idle():
    from . import _host, IKConstraints, Workflow, AutoPhysics
    if (_loading or _pending_imports or _host.dialog() or IKConstraints._busy() or
            IKConstraints._active is not None or Workflow.active() or AutoPhysics.enabled()):
        raise _core.CascadeurError('Wait for idle with no pending import, operation, IK or physics preview')


def _compact_heaps():
    """Request release of unused LFH pages in this process (Windows 8.1+)."""
    import ctypes as c
    from ctypes import wintypes as w
    fn = c.WinDLL('kernel32',use_last_error=True).HeapSetInformation
    fn.argtypes = (w.HANDLE,c.c_int,c.c_void_p,c.c_size_t)
    fn.restype = w.BOOL
    # winnt.h HEAP_OPTIMIZE_RESOURCES_INFORMATION, Version=1, Flags=0.
    info = (w.DWORD*2)(1,0)
    if not fn(None,3,c.byref(info),c.sizeof(info)):  # HeapOptimizeResources
        raise c.WinError(c.get_last_error())


def _retired_menus(apply):
    """Inspect known dynamic lists on the tested host without forcing deletion."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtCore import qVersion
    from PySide6.QtQml import QQmlEngine
    from shiboken6 import isValid, ownedByPython
    from . import _host
    if QGuiApplication.applicationVersion()!='2026.2.0.16863' or qVersion()!='6.5.3':
        raise _core.CapabilityError('Unverified host or Qt build for menu collection')
    def kind(obj):
        return obj.metaObject().className().split('_QML')[0] if obj is not None else None
    def child(obj,name):
        found = [x for x in obj.children() if kind(x)==name]
        if len(found)!=1:
            raise _core.CapabilityError('Unexpected menu structure: '+name)
        return found[0]
    def entries(m):
        return [_host._eval('menuAt(%d)'%i,m) for i in range(m.property('count'))]
    bar = child(child(_host._window(),'QQuickFocusScope'),'MainMenuBar')
    snapshots,retired,counts = [],[],{}
    for key in ('MenuCommands','MenuScripts','MenuTimeline'):
        m = child(bar,key)
        view = child(m,'QQuickListView')
        model = entries(m)
        live = {x for x in model if x is not None}
        if (not live or m.property('visible') or m.property('opened') or
                any(kind(x)!='CustomMenu' or x.parent()!=view or x.property('visible')
                    or kind(x.property('parent'))!='CustomMenuItem' for x in live)):
            raise _core.CapabilityError('Expected closed dynamic menus with attached live items')
        # Keep the intermediate PySide wrappers alive through the entire pass.
        snapshots.append((m,view,model))
        signatures = {(x.property('title'),x.property('count')) for x in live}
        old = [x for x in view.children() if kind(x)=='CustomMenu' and x not in live
               and x.parent()==view and x.property('parent')==view
               and x.property('visible') is False and x.property('opened') is False
               and (x.property('title'),x.property('count')) in signatures
               and QQmlEngine.objectOwnership(x)==QQmlEngine.JavaScriptOwnership
               and not ownedByPython(x)]
        counts[key] = dict(active=len(live),retired=len(old))
        retired.extend((view,x) for x in old[:256])
    detached = 0
    if apply:
        # Drop only the obsolete QObject parent. Respect Qt and Python references.
        for view,obj in retired:
            if not isValid(obj) or not isValid(view) or obj.parent()!=view or ownedByPython(obj):
                continue
            obj.setParent(None)
            detached += 1
        if any(model!=entries(m) for m,view,model in snapshots):
            raise RuntimeError('Menu changed during collection. Stop and inspect the host.')
    return dict(counts=counts,detached=detached)


def memory_guard(*, limit_mib=6000, reserve_mib=1536, apply=False,
                 private_limit_mib=12288, compact=False, menus=False):
    """Check resident and private budgets. Opt in to idle collection and process heap compaction."""
    import sys
    if (type(apply)!=bool or type(compact)!=bool or type(menus)!=bool or type(limit_mib)!=int or type(reserve_mib)!=int
            or type(private_limit_mib)!=int or not 0<reserve_mib<min(limit_mib,private_limit_mib)):
        raise ValueError('Require boolean flags and integer budgets exceeding the positive reserve')
    if apply or menus:
        _tab_guard()
    if sys.platform!='win32':
        return dict(status='unsupported',applied=False,ready=None)
    _core.app()
    before = after = _process_memory()
    threshold = limit_mib-reserve_mib
    actions = []
    private_threshold = private_limit_mib-reserve_mib
    pressure = before['private_mib']>=private_threshold or before['resident_mib']>=threshold
    menu_report = None
    if menus:
        _memory_idle()
        menu_report = _retired_menus(apply)
        if menu_report['detached']:
            actions.append('detach_menus')
    if apply and (pressure or compact or actions):
        import gc
        from . import InteractiveIK
        _memory_idle()
        gc.collect(2)
        actions.append('python_gc')
        try:
            InteractiveIK._prepare_ui()
            actions.append('qml_gc')
        except (ImportError,_core.CapabilityError):
            pass
        _memory_idle()
        _compact_heaps()
        actions.append('compact_heaps')
        after = _process_memory()
        if after['resident_mib']>=threshold:
            _memory_idle()
            after = _process_memory(trim=True)
            actions.append('trim')
    ready = after['resident_mib']<threshold and after['private_mib']<private_threshold
    return dict(status='ready' if ready else 'pressure',ready=ready,applied=bool(actions),
                limit_mib=limit_mib,reserve_mib=reserve_mib,actions=actions,
                private_limit_mib=private_limit_mib,menus=menu_report,
                private_released_mib=before['private_mib']-after['private_mib'],before=before,after=after)


_closed_since_load = False


def _closed_idle():
    global _closed_since_load
    _closed_since_load = True


def _before_load(*, private_limit_mib=12288):
    global _closed_since_load
    if _loading or _pending_imports:
        raise _core.CascadeurError('Wait for idle after loading before opening another file')
    # Let the host release closed scene objects before collecting their pages.
    report = memory_guard(apply=True,compact=_closed_since_load,private_limit_mib=private_limit_mib)
    if report['ready'] is False:
        raise _core.CascadeurError('Insufficient resident or private memory headroom for another scene. '
                                   'Save a copy and check Scene.memory_guard() before continuing.')
    _closed_since_load = False
    return report


def open_file(path, *, private_limit_mib=12288, reuse_open=False):
    """Load a complete .casc file. Explicit reuse activates a unique open tab including unsaved edits."""
    global _loading
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if path.suffix.lower() != ".casc":
        raise ValueError("Use FBX.import_scene or FBX.import_glb for exchange files")
    if type(reuse_open)!=bool:
        raise ValueError("reuse_open must be boolean")
    if reuse_open:
        _memory_idle()
        manager = _core.app().get_scene_manager()
        matches = [tab for tab in manager.scenes() if tab.get_path_name()
                   and Path(tab.get_path_name()).resolve()==path]
        if len(matches)>1:
            raise ValueError("Multiple open tabs match this file. Activate one explicitly")
        if matches:
            memory = memory_guard(private_limit_mib=private_limit_mib)
            tab = matches[0]
            if manager.current_scene()!=tab:
                if memory['ready'] is False:
                    raise _core.CascadeurError("Insufficient headroom to switch tabs")
                activate(tab)
            if manager.current_scene()!=tab or Path(tab.get_path_name()).resolve()!=path:
                raise _core.CascadeurError("Unexpected tab after activation")
            return dict(status='reused',path=str(path),current=current(),memory=memory)
    memory = _before_load(private_limit_mib=private_limit_mib)
    _loading = True
    try:
        if _core.app().get_data_source_manager().load_scene(path.as_posix()) is False:
            raise RuntimeError("Cascadeur failed to load scene: " + str(path))
        _protect_import(_core.domain_scene(),settle=True)
    finally:
        _loading = False
    return {"status": "loaded", "path": str(path), "current": current(), "memory": memory}


def save(scene=None):
    """Save an already named scene; use save_as for an unnamed scene.

    Cascadeur may complete saving asynchronously. A pending status is not success.
    """
    view = _core.view_scene(scene)
    if not view.get_path_name():
        raise ValueError("Unnamed scene: use Scene.save_as(path)")
    result = {"status": "pending", "path": view.get_path_name()}

    def completed(ok):
        result["status"] = "saved" if ok else "failed"

    _core.app().get_data_source_manager().save_scene(view, completed)
    if result["status"] == "failed":
        raise RuntimeError("Cascadeur failed to save scene")
    return result


def save_as(path, overwrite=False, scene=None, backend="direct"):
    """Save to an explicit .casc path, checking the resulting file.

    direct (default) uses view.save, verified in 2026.2.3 and used by bundled
    batch-save examples. Completeness of auxiliary tool/UI state is not assumed.
    managed explicitly uses DataSourceManager.save_scene_as; it may return pending
    and was observed to produce no file on this build. No automatic fallback or
    retry occurs. Managed pending status does not establish eventual completion.
    """
    if backend not in ("direct", "managed"):
        raise ValueError("backend must be direct or managed")
    path = Path(path).expanduser().resolve()
    if path.suffix.lower() != ".casc":
        raise ValueError("Scene path must end in .casc")
    if path.exists() and not overwrite:
        raise FileExistsError("Pass overwrite=True to replace: " + str(path))
    if path.exists() and not path.is_file():
        raise IsADirectoryError(str(path))
    if not path.parent.is_dir():
        raise FileNotFoundError("Output directory does not exist: " + str(path.parent))
    before = (path.stat().st_mtime_ns, path.stat().st_size) if path.is_file() else None
    view = _core.view_scene(scene)
    if backend == "direct":
        view.save(path.as_posix())
    else:
        _core.app().get_data_source_manager().save_scene_as(view, path.as_posix())
    after = (path.stat().st_mtime_ns, path.stat().st_size) if path.is_file() else None
    written = bool(after and after[1] > 0 and after != before)
    if backend == "direct" and not written:
        raise RuntimeError("Scene save did not produce a changed nonempty file; inspect Cascadeur's event log: " + str(path))
    return {"status": "saved" if written else "pending", "backend": backend,
            "path": str(path), "bytes": after[1] if after else None}


def save_workspace(path, overwrite=False):
    """Save the active .casc plus a SHA-256-bound .casc.tools.json of observable state."""
    from . import _state
    return _state.save(path, overwrite)


def workspace_state():
    """Read scene settings, viewport, tracks, playback, selection and tool state."""
    from . import _state
    return _state.capture()


def restore_workspace(check_only=False, preferences=False):
    """Audit or restore the active scene from a trusted workspace sidecar after opening.

    Use preferences=True to also restore global unbaking preferences. Does not
    restart playback or solvers. Inspect remaining and skipped before continuing.
    """
    from . import _state
    return _state.restore(check_only, preferences)


_pending_imports = globals().get('_pending_imports', [])
_loading = globals().get('_loading',False)


def _protect_import(domain,*,settle=False):
    # The native importer may still have queued work after process_import returns.
    from events import scene_idle_manager
    entry = (object(), domain)
    _pending_imports.append(entry)
    def release():
        _pending_imports.remove(entry)
    if settle:
        # The host can pump events inside load_scene. Do not count an
        # idle callback on the return stack as a full post-load idle.
        scene_idle_manager.execute_when_idle(lambda: scene_idle_manager.execute_when_idle(release))
    else:
        scene_idle_manager.execute_when_idle(release)


def close(scene=None, discard=False):
    """Close one tab. discard=False preserves Cascadeur's unsaved-work prompt.

    discard=True explicitly removes the tab without the DataSourceManager prompt.
    """
    _tab_guard()
    view = _tab(scene)
    result = {"name": view.name(), "path": view.get_path_name()}
    app = _core.app()
    if discard:
        app.get_scene_manager().remove_application_scene(view)
    else:
        app.get_data_source_manager().close_scene(view)
    result["status"] = "closed" if view not in app.get_scene_manager().scenes() else "pending"
    if result["status"] == "closed":
        # During a tab switch both old and new tool panels can still exist.
        # Never run proactive GC on this stack (including immediate reopen).
        from events import scene_idle_manager
        scene_idle_manager.execute_when_idle(_closed_idle)
    return result


def objects(type_name=None, name=None, selected=False, limit=100, offset=0, scene=None):
    """List objects; name is a case-sensitive glob, type_name is an exact type.

    Pagination keeps MCP output small. Use limit=None only when all data is needed.
    """
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
        raise ValueError("limit must be None or a nonnegative integer")
    domain = _core.domain_scene(scene)
    viewer = domain.model_viewer()
    ids = viewer.get_objects()
    if selected:
        selection = domain.selector().selected().ids
        ids = [oid for oid in ids if oid in selection]
    rows = []
    for oid in ids:
        obj_name = viewer.get_object_name(oid)
        obj_type = viewer.get_object_type_name(oid)
        if type_name is not None and obj_type != type_name:
            continue
        if name is not None and not fnmatch.fnmatchcase(obj_name, name):
            continue
        rows.append({"id": str(oid), "name": obj_name, "type": obj_type})
    rows.sort(key=lambda row: (row["name"], row["id"]))
    stop = None if limit is None else offset + limit
    return {"total": len(rows), "offset": offset, "items": rows[offset:stop]}


def resolve_object(reference, scene=None):
    """Resolve an existing object ID or unique exact name to a native ObjectId.

    Ambiguous names fail instead of silently choosing the first character/object.
    """
    viewer = _core.domain_scene(scene).model_viewer()
    ids = viewer.get_objects()
    if not isinstance(reference, str):
        if reference in ids:
            return reference
        raise ValueError("Object does not belong to this scene")
    matches = [oid for oid in ids if str(oid) == reference]
    if not matches:
        matches = [oid for oid in ids if viewer.get_object_name(oid) == reference]
    if not matches:
        raise ValueError("Object not found: " + reference)
    if len(matches) != 1:
        raise ValueError("Ambiguous object name; use an ID: " + reference)
    return matches[0]


def selection(scene=None):
    """Describe current selection, including tool objects when present."""
    domain = _core.domain_scene(scene)
    viewer = domain.model_viewer()
    model_ids = set(viewer.get_objects())
    return [{"id": str(oid), "name": viewer.get_object_name(oid),
             "type": viewer.get_object_type_name(oid)} if oid in model_ids
            else {"id": str(oid), "type": "tool_object"}
            for oid in domain.selector().selected().ordered_ids]


def select(references, mode="replace", scene=None):
    """Select object IDs/names; mode is replace/add/remove/toggle/single."""
    if isinstance(references, str):
        references = [references]
    modes = {"replace": "NewSelection", "add": "AdditionSelection",
             "remove": "SubtractionSelection", "toggle": "MultiSelection",
             "single": "SingleSelection"}
    if mode not in modes:
        raise ValueError("Unknown selection mode: " + mode)
    ids = [resolve_object(ref, scene) for ref in references]
    csc = _core.csc()

    def change(model, update, domain, session):
        session.take_selector().select(set(ids), ids[0] if ids else csc.model.ObjectId.null(),
                                       csc.domain.SelectorFilter.Free,
                                       getattr(csc.domain.SelectorMode, modes[mode]))

    _core.edit("CascadeurTools: select objects", change, scene=scene, update=False, session=True)
    return selection(scene)


def select_all(scene=None):
    """Select every model object in this scene."""
    return select(_core.domain_scene(scene).model_viewer().get_objects(), scene=scene)


def clear_selection(scene=None):
    """Clear object selection."""
    return select([], scene=scene)


def rename(reference, name, scene=None):
    """Rename an object in one undoable edit."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a nonempty string")
    oid = resolve_object(reference, scene)
    _core.edit("CascadeurTools: rename object", lambda model, update, domain:
               model.set_object_name(oid, name), scene=scene, update=False)
    return {"id": str(oid), "name": name}


def delete(references, scene=None):
    """Delete explicitly identified model objects and regenerate the update graph.

    This is the low-level model deletion API. For rig-aware removal (including
    related rig objects and constraints), select objects then use the native
    Scene.Delete objects action and handle its dialog/context requirements.
    """
    if isinstance(references, str):
        references = [references]
    ids = {resolve_object(ref, scene) for ref in references}
    if not ids:
        return {"deleted": []}
    frame = _core.domain_scene(scene).get_current_frame()

    def change(model, update, updater):
        model.delete_objects(ids, True)
        updater.generate_update()
        updater.run_update(set(), frame)

    _core.edit("CascadeurTools: delete objects", change, scene=scene)
    return {"deleted": sorted(str(oid) for oid in ids)}


def undo():
    """Dispatch Undo in the active scene; action dispatch is not proof of change."""
    return _core.action("Scene.Undo")


def redo():
    """Dispatch Redo in the active scene."""
    return _core.action("Scene.Redo")


def actions(query=None, limit=100, offset=0):
    """Search the source-backed action catalog without dumping every action."""
    data = json.loads((Path(__file__).parent / "data" / "actions.json").read_text(encoding="utf-8"))
    rows = data["actions"]
    if query:
        query = query.casefold()
        rows = [row for row in rows if query in row["id"].casefold()]
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
        raise ValueError("limit must be None or a nonnegative integer")
    return {"total": len(rows), "offset": offset,
            "items": rows[offset:None if limit is None else offset + limit],
            "note": "Documented IDs; runtime availability depends on version/context/license."}


def run_action(action_id):
    """Dispatch a documented menu action ID in the active scene."""
    return _core.action(action_id)


def tools():
    """List tools actually registered in the running application."""
    return sorted(t.name() if callable(getattr(t, 'name', None)) else type(t).__name__
                  for t in _core.app().get_tools_manager().tools())


def _viewport(index, scene):
    view = _core.view_scene(scene)
    if index is None:
        return view.active_viewport()
    views = view.viewports()
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(views):
        raise ValueError("viewport must be a valid zero-based index or None")
    return views[index]


def viewports(scene=None):
    """Inspect viewport modes and camera positions without changing them."""
    result = []
    for i, view in enumerate(_core.view_scene(scene).viewports()):
        domain = view.domain_viewport()
        camera = domain.camera_struct()
        result.append({"index": i, "id": str(domain.id()), "main": domain.is_main(),
                       "mode": domain.mode_visualizers().name,
                       "camera": {"position": _core.jsonable(camera.position),
                                  "target": _core.jsonable(camera.target), "type": camera.type.name}})
    return result


def set_viewport_mode(mode, viewport=None, scene=None):
    """Set View/AutoPosing/PointController/Controller/Joint/Mesh/Rigging mode."""
    names = ("View", "AutoPosing", "PointController", "Controller", "Joint", "Mesh", "Rigging")
    if mode not in names:
        raise ValueError("mode must be one of: " + ", ".join(names))
    _viewport(viewport, scene).domain_viewport().set_mode_visualizers(getattr(_core.csc().view.ViewportMode, mode))
    return {"mode": mode}


def _vector3(value, label):
    values = list(value)
    if len(values) != 3 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
        raise ValueError(label + " must contain three finite numbers")
    import numpy as np
    return np.asarray(values, dtype=np.float32)


def set_camera(position=None, target=None, camera_type=None, viewport=None, scene=None):
    """Set viewport camera world position/target and PERSPECTIVE/ISOMETRIC type."""
    domain = _viewport(viewport, scene).domain_viewport()
    camera = domain.camera_struct()
    if position is not None:
        camera.position = _vector3(position, "position")
    if target is not None:
        camera.target = _vector3(target, "target")
    if camera_type is not None:
        if camera_type not in ("PERSPECTIVE", "ISOMETRIC"):
            raise ValueError("camera_type must be PERSPECTIVE or ISOMETRIC")
        camera.type = getattr(_core.csc().view.CameraType, camera_type)
    domain.set_camera_struct(camera)
    return {"position": _core.jsonable(camera.position), "target": _core.jsonable(camera.target),
            "type": camera.type.name}


def frame_points(points, viewport=None, scene=None):
    """Fit viewport camera to a nonempty list of world-space XYZ points."""
    values = [_vector3(p, "point") for p in points]
    if not values:
        raise ValueError("At least one point is required")
    _viewport(viewport, scene).domain_viewport().camera().zoom_to_points(values)
    return {"framed_points": len(values)}


def cameras(scene=None, viewport=None):
    """List scene cameras with active status for the requested viewport."""
    utils = _core.csc().view.camera_utils
    vp = _viewport(viewport, scene)
    return [{"id": str(camera.id()), "name": camera.name(), "custom": camera.isCustom(),
             "active": utils.is_camera_active(vp, camera)}
            for camera in utils.get_cameras(_core.view_scene(scene))]


def activate_camera(reference, viewport=None, scene=None):
    """Activate a scene camera by unique name or ID."""
    utils = _core.csc().view.camera_utils
    matches = [camera for camera in utils.get_cameras(_core.view_scene(scene))
               if str(camera.id()) == reference or camera.name() == reference]
    if len(matches) != 1:
        raise ValueError("Camera reference must match exactly one camera")
    utils.set_camera_active(_viewport(viewport, scene), matches[0])
    return {"id": str(matches[0].id()), "name": matches[0].name()}


def reset_camera(viewport=None, scene=None):
    """Reset the selected viewport's camera."""
    _core.csc().view.camera_utils.reset_camera(_viewport(viewport, scene))
    return {"status": "reset"}


def copy(scene=None):
    """Copy selected scene objects to Cascadeur's scene clipboard."""
    _core.app().get_scene_clipboard().copy(_core.view_scene(scene))
    return {"status": "copied"}


def paste(scene=None):
    """Paste Cascadeur's scene clipboard into this scene."""
    _core.app().get_scene_clipboard().paste(_core.view_scene(scene))
    return {"status": "dispatched"}


def setting(key, value_type="float", scene=None):
    """Read application settings, or per-scene settings using a [section, key] pair."""
    methods = {"bool": "get_bool_value", "float": "get_float_value", "int": "get_int_value",
               "string": "get_string_value", "color": "get_color_value"}
    if value_type not in methods:
        raise ValueError("Unknown setting value_type")
    if isinstance(key, (list, tuple)):
        if len(key) != 2 or value_type == "color":
            raise ValueError("Scene settings need [section, key] and bool/float/int/string type")
        handler = _core.view_scene(scene).get_setting_handler()
        value = getattr(handler, methods[value_type])(*key)
    else:
        if value_type not in ("bool", "float", "color"):
            raise ValueError("Application settings support bool/float/color")
        value = getattr(_core.app().get_setting_manager(), methods[value_type])(key)
    return _core.jsonable(value)


def environment():
    """Report native build, licenses and runtime tool names."""
    csc = _core.csc()
    app = _core.app()
    return {"version": csc.SystemVariables.git_version(), "git_sha": csc.SystemVariables.git_sha(),
            "export_available": app.is_export_available(), "pro_features": app.is_pro_features_available(),
            "tools": tools()}


def assets(limit=50,offset=0,scene=None):
    """Page asset IDs, native type, external link flags and mesh vertex counts."""
    if type(limit)!=int or limit<1 or type(offset)!=int or offset<0:
        raise ValueError('Invalid asset page')
    manager=_core.domain_scene(scene).assets_manager()
    ids=sorted(manager.all_ids(),key=str)
    links=set(manager.link_ids())
    rows=[]
    for key in ids[offset:offset+limit]:
        item=manager.at(key)
        row=dict(id=str(key),type=type(item).__name__,linked=key in links)
        if isinstance(item,_core.csc().domain.assets.Mesh):
            row.update(vertices=item.vertices_count(),polygon_size=item.vertices_in_polygon())
        rows.append(row)
    return dict(total=len(ids),items=rows,offset=offset)


def mesh_points(reference,frame=None,offset=0,limit=0,scene=None):
    """Evaluate skinned mesh positions, bounds and optional vertex page at one frame."""
    import numpy as np
    from . import Pose
    ds=_core.domain_scene(scene)
    obj=resolve_object(reference,ds)
    if ds.behaviour_viewer().get_behaviour_by_name(obj,'MeshObject').is_null():
        raise ValueError('Choose a mesh object')
    if type(limit)!=int or limit<0 or type(offset)!=int or offset<0:
        raise ValueError('Invalid vertex page')
    frame=Pose._frame(frame,ds)
    result=_core.csc().domain.calc_skinned_mesh(ds,obj,frame)
    points=np.asarray(result.positions)
    if not points.size or points.ndim!=2 or points.shape[1]!=3 or not np.isfinite(points).all():
        raise _core.CapabilityError('Expected finite skinned positions')
    return dict(id=str(obj),frame=frame,count=len(points),minimum=points.min(0).tolist(),
                maximum=points.max(0).tolist(),offset=offset,points=points[offset:offset+limit].tolist())
