"""AutoPosing native add/update and documented menu controls.

Source: csc.tools.AutoPosingTool, rig_mode/off.py, official actions list:
https://cascadeur.com/help/category/301 . Actions depend on current selection.
"""
from . import _core, Skeleton


def _editor(scene=None):
    return _core.tool('AutoPosingTool', scene=scene, editor=True)


def links(limit=100, offset=0, scene=None):
    """List underlying objects carrying AutoPosingLink; these are model objects."""
    return Skeleton.objects('AutoPosingLink', limit=limit, offset=offset, scene=scene)


def add(references=None, scene=None):
    """Create AutoPosing for explicit/current rig selection using a Session."""
    ds = _core.domain_scene(scene)
    ids = Skeleton.resolve_many(references, ds)
    if not ids:
        raise ValueError('Select or provide a point belonging to the target rig')
    editor = _editor(ds)
    def modify(model, update, su, session):
        session.take_selector().select(set(ids), ids[0])
        editor.add(session)
    _core.edit('Add AutoPosing', modify, ds, session=True)
    return {'status': 'dispatched', 'operation': 'add_autoposing', 'selection': [str(i) for i in ids]}


def update(scene=None):
    """更新当前选择的自动姿势；求解可能移动所选点，不会将其锁在目标位置。"""
    ds, editor = _core.domain_scene(scene), _editor(scene)
    _core.edit('Update AutoPosing', lambda model, update, su, session: editor.update(session),
               ds, session=True)
    return {'status': 'dispatched', 'operation': 'update_autoposing'}


def activate(mapping, scene=None):
    """Restore tool state with explicit old->new model object mapping.

    This is the native ActivateDeactivate lifecycle API, not an enable toggle.
    """
    ds = _core.domain_scene(scene)
    native_map = {Skeleton.resolve(old, ds): Skeleton.resolve(new, ds) for old, new in mapping.items()}
    editor = _editor(ds)
    def modify(model, update, su, session):
        if not editor.activate(session, native_map):
            raise RuntimeError('AutoPosing activation returned False')
    _core.edit('Activate AutoPosing', modify, ds, session=True)
    return {'activated': True}


def deactivate(references, scene=None):
    """Deactivate AutoPosing state associated with explicit model objects."""
    ds = _core.domain_scene(scene)
    ids = set(Skeleton.resolve_many(references, ds))
    if not ids:
        raise ValueError('No objects supplied')
    editor = _editor(ds)
    _core.edit('Deactivate AutoPosing', lambda model, update, su, session: editor.deactivate(session, ids),
               ds, session=True)
    return {'status': 'dispatched', 'objects': [str(i) for i in ids]}


def toggle():
    """Dispatch the AutoPosing menu toggle; not an idempotent enable call."""
    return _core.action('AutoPosingTool.AutoPosing')


def auto_unlock(mute_certain_errors=False):
    """Run native automatic lock inference. Use set_locked(...,False) to force unlock."""
    return _core.action('AutoPosingTool.AutoUnlock_MuteCertainErrors' if mute_certain_errors else 'AutoPosingTool.AutoUnlock')


def toggle_lock(interval=False):
    """Toggle lock on selected AutoPosing handles, optionally across interval."""
    return _core.action('AutoPosingTool.SwitchLockOnInterval' if interval else 'AutoPosingTool.SwitchLock')


def toggle_additional_points():
    """Toggle display of additional AutoPosing points."""
    return _core.action('AutoPosingTool.SwitchAdditionalPointsDrawing')


def toggle_fingers():
    """Toggle display of finger controls."""
    return _core.action('AutoPosingTool.SwitchFingersDrawing')


def state():
    """Read toolbar flags. selected_locked is meaningful only for one AutoPosing handle."""
    import json
    from . import _host
    raw = _host._component('AutoPosingTool', """JSON.stringify([
        toolManager.isAutoPosingEnabled,toolManager.isAutoPosingFingersEnabled,
        toolManager.isAutoPosingAdditionalPointsEnabled,toolManager.isLocked])""")
    flags = json.loads(raw)
    if not all(type(v) is bool for v in flags):
        raise _core.CapabilityError('AutoPosing toolbar state unavailable')
    ds = _core.domain_scene()
    ids = ds.selector().selected().ids
    if len(ids) != 1 or _core.csc().domain.get_tool_name(ds,next(iter(ids))) != 'AutoPosing':
        flags[-1] = None
    return dict(zip(('enabled','fingers','additional_points','selected_locked'),flags))


def enabled():
    """Read the active AutoPosing toolbar switch."""
    return state()['enabled']


def configure(enabled=None, fingers=None, additional_points=None):
    """Set requested toolbar switches idempotently, verifying each change."""
    options = [(k,v,fn) for k,v,fn in [('enabled',enabled,toggle),('fingers',fingers,toggle_fingers),
               ('additional_points',additional_points,toggle_additional_points)] if v is not None]
    if any(type(v) is not bool for _,v,_ in options):
        raise ValueError('AutoPosing switches require booleans')
    before = current = state()
    if not before['enabled'] and enabled is not True and any(k!='enabled' for k,_,_ in options):
        raise ValueError('Enable AutoPosing before changing display options')
    for k,v,fn in sorted(options,key=lambda row: row[:2]==('enabled',False)):
        if current[k] != v:
            fn()
            current = state()
            if current[k] != v:
                raise _core.CapabilityError('AutoPosing switch did not change: '+k)
    return dict(before=before, observed=current)


def set_enabled(value):
    """Enable or disable AutoPosing without toggling an already correct state."""
    if type(value) is not bool:
        raise ValueError('Expected boolean')
    return configure(enabled=value)['observed']


def _pick(ds,ids):
    if list(map(str,ds.selector().selected().ordered_ids)) == list(map(str,ids)):
        return
    pivot = ids[0] if ids else _core.csc().model.ObjectId.null()
    def change(model,update,domain,session):
        session.take_selector().select(set(ids),pivot)
    _core.edit('Select AutoPosing handles',change,ds,update=False,session=True)
    if set(map(str,ds.selector().selected().ids)) != set(map(str,ids)):
        raise _core.CascadeurError('Host changed the handle selection')


def _discover(ds):
    from . import Pose
    import math
    api = _core.csc().domain
    frame = ds.get_current_frame()
    if not enabled():
        raise ValueError('Enable AutoPosing first')
    seeds = {i for i in ds.selector().selected().ids if api.get_tool_name(ds,i)=='AutoPosing'}
    if not seeds:
        _core.action('Application.Select all')
        seeds = {i for i in ds.selector().selected().ids if api.get_tool_name(ds,i)=='AutoPosing'}
    if not seeds:
        raise _core.CapabilityError('Select one AutoPosing handle to identify the tool')
    ids = {i for group in api.get_all_visible_ids_by_proc(ds,seeds,frame) for i in group
           if api.get_tool_name(ds,i)=='AutoPosing'}
    points = []
    bv = ds.behaviour_viewer()
    for b in bv.get_behaviours('AutoPosingLink'):
        obj = bv.get_behaviour_owner(b)
        tr = bv.get_behaviour_by_name(obj,'Transform')
        if tr.is_null():
            continue
        data = bv.get_behaviour_data(tr,'global_position')
        if not data.is_null():
            points.append((obj,Pose._read_value(ds,data,frame),not bv.get_behaviour_by_name(obj,'Point').is_null()))
    def scan(model,update,domain,session):
        result = []
        selector = session.take_selector()
        for item in sorted(ids,key=str):
            selector.select({item},item)
            pos = ds.selector().pivot().position().tolist()
            matches = [(obj,point) for obj,p,point in points if math.dist(p,pos)<.001]
            candidates = [obj for obj,point in matches if point] or [obj for obj,_ in matches]
            obj = candidates[0] if len(candidates)==1 else None
            result.append((item,dict(handle=str(item),position=pos,
                object_id=str(obj) if obj is not None else None,
                name=ds.model_viewer().get_object_name(obj) if obj is not None else None)))
        return result
    return _core.edit('Resolve AutoPosing handles',scan,ds,update=False,session=True)


def handles():
    """Discover live tool IDs by pivot. Unmatched or ambiguous handles have no model name."""
    ds = _core.domain_scene()
    original = list(ds.selector().selected().ordered_ids)
    try:
        return [row for _,row in _discover(ds)]
    finally:
        _pick(ds,original)


def _resolve_handles(ds,refs):
    original = list(ds.selector().selected().ordered_ids)
    if refs is None:
        refs = [str(i) for i in original]
    if isinstance(refs,(str,_core.csc().model.ObjectId,_core.csc().domain.Tool_object_id)):
        refs = [refs]
    refs = list(refs)
    if not refs:
        raise ValueError('Supply a control point or select a handle')
    found = _discover(ds)
    result = []
    for ref in refs:
        matches = [(i,r) for i,r in found if str(ref) == r['handle']]
        if not matches:
            obj = str(Skeleton.resolve(ref,ds))
            matches = [(i,r) for i,r in found if obj == r['object_id']]
        if len(matches)!=1 or any(str(i)==str(matches[0][0]) for i,_ in result):
            raise ValueError('Missing, duplicate or ambiguous handle: '+str(ref))
        result.append(matches[0])
    return result


def _locks(refs, first, last, target, insert_keys=False):
    from . import Timeline, Pose, Keyframe
    ds = _core.domain_scene()
    original = list(ds.selector().selected().ordered_ids)
    initial = ds.get_current_frame()
    first = Pose._frame(first,ds)
    last = first if last is None else Pose._frame(last,ds)
    Timeline._range(first,last)
    results,missing = [],{}
    try:
        found = _resolve_handles(ds,refs)
        if target is not None:
            lv = ds.layers_viewer()
            for _,row in found:
                if row['object_id']:
                    layer = lv.layer(lv.layer_id_by_obj_id(Skeleton.resolve(row['object_id'],ds)))
                    absent = [i for i in range(first,last+1) if not layer.is_key(i)]
                    if layer.is_locked or (absent and not insert_keys):
                        raise ValueError('Lock edits require unlocked keyed frames. Insert missing keys first.')
                    if absent:
                        lid = lv.layer_id_by_obj_id(Skeleton.resolve(row['object_id'],ds))
                        missing[str(lid)] = absent
                elif insert_keys:
                    raise ValueError('Cannot infer the layer of an unmatched handle')
            for lid,frames in missing.items():
                Keyframe.insert(frames,[lid],ds)
        for handle,row in found:
            _pick(ds,[handle])
            values,changed = [],[]
            for frame in range(first,last+1):
                if ds.get_current_frame()!=frame:
                    Timeline.set_frame(frame)
                current = state()['selected_locked']
                if current is None:
                    raise _core.CapabilityError('Lost AutoPosing handle selection')
                if target is not None and current != target:
                    toggle_lock()
                    current = state()['selected_locked']
                    if current != target:
                        raise _core.CascadeurError('Lock readback failed at frame '+str(frame))
                    changed.append(frame)
                values.append(current)
            results.append(dict(handle=str(handle),name=row['name'],locked=values,changed=changed))
    finally:
        if ds.get_current_frame()!=initial:
            Timeline.set_frame(initial)
        _pick(ds,original)
    return dict(first=first,last=last,items=results,inserted=missing)


def locks(references=None, first=None, last=None):
    """Read each handle's locks on an inclusive interval. Temporarily changes selection/frame."""
    return _locks(references,first,last,None)


def set_locked(references, locked, first=None, last=None, insert_keys=False):
    """Set and verify per-handle locks on keyed frames. Multi-step, restores selection/frame."""
    if type(locked) is not bool or type(insert_keys) is not bool:
        raise ValueError('locked and insert_keys must be boolean')
    return _locks(references,first,last,locked,insert_keys)


def solve(targets, tolerance=.01):
    """Pin linked model points at world XYZ targets and solve the current keyed pose.

    Leaves requested handles locked. Multiple host edits. Reports residuals for
    unreachable targets rather than claiming the solver achieved an exact pose.
    """
    from . import Pose, Scene
    import math
    if (not isinstance(targets,dict) or not targets or type(tolerance) not in (float,int)
            or not math.isfinite(tolerance) or tolerance<0):
        raise ValueError('Supply point targets and a finite nonnegative tolerance')
    ds = _core.domain_scene()
    specs = []
    for ref,value in targets.items():
        obj = Skeleton.resolve(ref,ds)
        if ds.behaviour_viewer().get_behaviour_by_name(obj,'Point').is_null():
            raise ValueError('Only model points may be solved')
        Pose._data_id(ds,obj,'Transform','global_position')
        specs.append(dict(object=obj,position=Pose._vector(value).tolist()))
    original = list(ds.selector().selected().ordered_ids)
    try:
        refs = [s['object'] for s in specs]
        pinned = set_locked(refs,True)
        Scene.select(refs)
        Pose.set_transforms(specs)
        update()
        errors = {str(s['object']):math.dist(s['position'],Pose.read_data(s['object'],'Transform','global_position'))
                  for s in specs}
        if not all(map(math.isfinite,errors.values())):
            raise _core.CascadeurError('Nonfinite AutoPosing output')
        return dict(status='matched' if max(errors.values())<=tolerance else 'partial',
                    residuals=errors,maximum=max(errors.values()),locks=pinned)
    finally:
        _pick(ds,original)
