"""Controller discovery, selection, display and typed behaviour properties.

Controller properties differ between rig generations. properties() discovers
actual bindings before writes; no guessed point/box IDs are cached.
"""
from . import _core, Skeleton, Pose

_KINDS = {'point': 'Point', 'box': 'BoxView', 'direction': 'PointLocalController',
          'rig_element': 'TechnicalLinks', 'autoposing': 'AutoPosingLink',
          'rigid_body': 'RigidBody', 'center_of_mass': 'CenterOfMass'}


def list_controllers(kind=None, name_contains=None, limit=100, offset=0, scene=None):
    """List controllers by observed behaviours; kind may also be a behaviour name."""
    if kind is not None:
        return Skeleton.objects(_KINDS.get(kind, kind), name_contains, limit, offset, scene)
    ds = _core.domain_scene(scene)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or offset < 0:
        raise ValueError('Invalid paging')
    bv, mv = ds.behaviour_viewer(), ds.model_viewer()
    ids = list(dict.fromkeys(bv.get_behaviour_owner(b) for behaviour in _KINDS.values()
                            for b in bv.get_behaviours(behaviour)))
    if name_contains is not None:
        ids = [obj for obj in ids if name_contains.casefold() in mv.get_object_name(obj).casefold()]
    return {'total': len(ids), 'offset': offset,
            'items': [Skeleton._record(i, ds) for i in ids[offset:offset + limit]]}


def select(references, mode='replace', scene=None):
    """Select existing controllers/objects, with replace/add/remove mode."""
    from .Scene import select as scene_select
    return scene_select(references, mode=mode, scene=scene)


def properties(reference, behaviour=None, frame=None, scene=None):
    """Inspect actual properties with types, IDs and values for every behaviour."""
    ds = _core.domain_scene(scene)
    obj = Skeleton.resolve(reference, ds)
    frame = Pose._frame(frame, ds)
    bv, dv, pt = ds.behaviour_viewer(), ds.data_viewer(), _core.csc().model.PropertyType
    behaviours = bv.get_behaviours(obj)
    if behaviour is not None:
        behaviours = [b for b in behaviours if bv.get_behaviour_name(b) == behaviour]
        if not behaviours:
            raise ValueError('Object has no ' + behaviour + ' behaviour')
    output = []
    for bh in behaviours:
        props = {}
        for name in bv.get_behaviour_property_names(bh):
            typ = bv.get_property_type(bh, name)
            rec = {'type': str(typ)}
            if typ == pt.DataType:
                data = bv.get_behaviour_data(bh, name)
                rec['id'] = str(data)
                rec['value'] = None
                if not data.is_null() and not dv.has_data(data):
                    rec['unavailable'] = True
                elif not data.is_null():
                    rec['value'] = Pose._encode(Pose._read_value(ds, data, frame))
                    rec['mode'] = 'static' if Pose._is_static(ds, data) else 'animation'
            elif typ == pt.SettingType:
                setting = bv.get_behaviour_setting(bh, name)
                rec['id'] = str(setting)
                rec['value'] = None
                if not setting.is_null() and not dv.has_setting(setting):
                    rec['unavailable'] = True
                elif not setting.is_null():
                    rec['value'] = Pose._encode(Pose._read_value(ds, setting, frame, setting=True))
                    rec['mode'] = 'static' if Pose._is_static(ds, setting, setting=True) else 'animation'
            elif typ == pt.StringType:
                rec['value'] = bv.get_behaviour_string(bh, name)
            elif typ == pt.ObjectType:
                rec['value'] = str(bv.get_behaviour_object(bh, name))
            elif typ == pt.ObjectRangeType:
                rec['value'] = [str(i) for i in bv.get_behaviour_objects_range(bh, name)]
            elif typ == pt.BehaviourType:
                rec['value'] = str(bv.get_behaviour_reference(bh, name))
            elif typ == pt.BehaviourRangeType:
                rec['value'] = [str(i) for i in bv.get_behaviour_reference_range(bh, name)]
            props[name] = rec
        output.append({'id': str(bh), 'name': bv.get_behaviour_name(bh), 'properties': props})
    return {'id': str(obj), 'frame': frame, 'behaviours': output}


def set_property(reference, behaviour, property_name, value, frame=None, scene=None):
    """Set bound Data, Setting or String properties; structural links are read-only here."""
    ds = _core.domain_scene(scene)
    obj = Skeleton.resolve(reference, ds)
    frame = Pose._frame(frame, ds)
    bv, dv, pt = ds.behaviour_viewer(), ds.data_viewer(), _core.csc().model.PropertyType
    bh = bv.get_behaviour_by_name(obj, behaviour)
    if bh.is_null() or property_name not in bv.get_behaviour_property_names(bh):
        raise ValueError('Unknown behaviour property: ' + behaviour + '.' + property_name)
    typ = bv.get_property_type(bh, property_name)
    if typ == pt.DataType:
        if behaviour == 'Basic' and property_name in ('visibility','selectable'):
            data = Pose._data_id(ds,obj,behaviour,property_name)
            value = Pose._coerce(value,Pose._read_value(ds,data,frame))
            def display(model,update,domain):
                Pose._write_value(ds,model.data_editor(),data,frame,value)
            _core.edit('Set display attribute',display,ds,update=False)
            observed = Pose.read_data(obj,behaviour,property_name,frame,ds)
            if observed != value:
                raise _core.CascadeurError('Display attribute readback mismatch')
            return observed
        if behaviour=='ManipulatorLocker' and property_name in _AXES:
            return configure([obj],frame=frame,scene=ds,**{property_name:value})[str(obj)][property_name]
        return Pose.write_data(obj, behaviour, property_name, value, frame, ds)
    if typ == pt.SettingType:
        setting = bv.get_behaviour_setting(bh, property_name)
        if setting.is_null():
            raise ValueError('Setting property is unbound')
        value = Pose._coerce(value, Pose._read_value(ds, setting, frame, setting=True))
        def modify(model, update, su):
            Pose._write_value(ds, model.data_editor(), setting, frame, value, setting=True)
            su.run_update(set(), frame)
    elif typ == pt.StringType:
        if not isinstance(value, str):
            raise ValueError('Expected string value')
        def modify(model, update, su):
            if model.behaviour_editor().set_behaviour_string(bh, property_name, value) is False:
                raise RuntimeError('Cascadeur rejected string property')
            su.generate_update()
            su.run_update(set(), frame)
    else:
        raise ValueError('Use the native API for structural link properties: %s' % typ)
    _core.edit('Set controller property', modify, ds)
    return {'id': str(obj), 'behaviour': behaviour, 'property': property_name, 'value': value}


def set_visible(reference, visible, frame=None, scene=None):
    """Set Basic.visibility: False=0 hidden, True=2 normal/default visibility.

    0/2 match the installed rig_mode hide/restore logic. Raw enum values remain
    available via set_property. This does not override viewport category filters.
    """
    if not isinstance(visible, bool):
        raise ValueError('visible must be boolean')
    return set_property(reference, 'Basic', 'visibility', 2 if visible else 0, frame, scene)


def set_selectable(reference, selectable, frame=None, scene=None):
    """Set Basic.selectable boolean; custom_selectable is a separate policy enum."""
    if not isinstance(selectable, bool):
        raise ValueError('selectable must be boolean')
    return set_property(reference, 'Basic', 'selectable', selectable, frame, scene)


def set_locks(reference, translate=None, rotate=None, scale=None, frame=None, scene=None):
    """Set ManipulatorLocker channels; supply booleans or native XYZ flags.

    Existing channel types are enforced. All channels are prevalidated before
    one transaction, avoiding partial writes caused by a later invalid channel.
    """
    ds = _core.domain_scene(scene)
    obj = Skeleton.resolve(reference,ds)
    configure([obj],translate=translate,rotate=rotate,scale=scale,frame=frame,scene=ds)
    return properties(obj, 'ManipulatorLocker', frame, ds)


def set_mode(mode):
    """Set and read back the active viewport mode without entering rig editing."""
    from . import Scene
    modes = dict(point='PointController',box='Controller',joint='Joint',mesh='Mesh',
                 autoposing='AutoPosing',rigging='Rigging',view='View')
    if mode not in modes:
        raise ValueError('Unknown controller mode: %s' % mode)
    native = modes[mode]
    Scene.set_viewport_mode(native)
    observed = _core.view_scene().active_viewport().domain_viewport().mode_visualizers().name
    if observed != native:
        raise _core.CascadeurError('Viewport mode mismatch')
    return dict(status='verified',mode=mode,observed=observed)


_AXES = ('translate','rotate','scale')


def _flags(value):
    if type(value) is bool:
        return [value]*3
    if not isinstance(value,(list,tuple)) or len(value)!=3 or any(type(x) is not bool for x in value):
        raise ValueError('Locks require bool or three XYZ booleans')
    return list(value)


def locks(reference, frame=None, scene=None):
    """Read manipulator XYZ flags. None denotes an unbound channel."""
    ds = _core.domain_scene(scene)
    obj = Skeleton.resolve(reference,ds)
    bv = ds.behaviour_viewer()
    bh = bv.get_behaviour_by_name(obj,'ManipulatorLocker')
    result = dict.fromkeys(_AXES)
    if not bh.is_null():
        for key in _AXES:
            data = bv.get_behaviour_data(bh,key)
            if not data.is_null():
                result[key] = _flags(_core.jsonable(Pose._read_value(ds,data,Pose._frame(frame,ds))))
    return result


def configure(references, visible=None, selectable=None, translate=None, rotate=None, scale=None,
              frame=None, scene=None):
    """Batch edit display and manipulator locks in one undo step, creating missing XYZ bindings.

    New lock channels are static. Shared bindings are split before independent edits.
    Returns observed values per object. Manipulator locks do not constrain Python data writes.
    """
    ds = _core.domain_scene(scene)
    frame = Pose._frame(frame,ds)
    objs = Skeleton.resolve_many(references,ds)
    if not objs or any(v is not None and type(v) is not bool for v in (visible,selectable)):
        raise ValueError('Expected targets and boolean display options')
    flags = {k:_flags(v) for k,v in zip(_AXES,(translate,rotate,scale)) if v is not None}
    display = {}
    if visible is not None:
        display['visibility'] = 2 if visible else 0
    if selectable is not None:
        display['selectable'] = selectable
    if not flags and not display:
        raise ValueError('Supply a display or lock change')
    bv = ds.behaviour_viewer()
    from collections import Counter
    aliases = Counter(d for bh in bv.get_behaviours('ManipulatorLocker') for k in _AXES
                      for d in [bv.get_behaviour_data(bh,k)] if not d.is_null())
    writes,bindings = {},[]
    for obj in objs:
        for prop,val in display.items():
            data = Pose._data_id(ds,obj,'Basic',prop)
            writes[data] = Pose._coerce(val,Pose._read_value(ds,data,frame))
        if not flags:
            continue
        if bv.get_behaviour_by_name(obj,'Transform').is_null():
            raise ValueError('No transform for manipulator locks')
        bh = bv.get_behaviour_by_name(obj,'ManipulatorLocker')
        new = {}
        for key,val in flags.items():
            data = None if bh.is_null() else bv.get_behaviour_data(bh,key)
            if data is None or data.is_null():
                new[key] = val
            elif aliases[data]>1:
                if not Pose._is_static(ds,data):
                    raise ValueError('Cannot split shared animated locks')
                new[key] = val
            else:
                writes[data] = Pose._coerce(val,Pose._read_value(ds,data,frame))
        if new:
            bindings.append((obj,bh,new))
    def change(model,update,domain):
        import numpy as np
        de,be = model.data_editor(),model.behaviour_editor()
        for obj,bh,new in bindings:
            if bh.is_null():
                bh = be.add_behaviour(obj,'ManipulatorLocker')
            for key,val in new.items():
                d = de.add_data(obj,'Locker '+key,_core.csc().model.DataMode.Static,np.asarray(val,dtype=bool))
                if not be.set_behaviour_data(bh,key,d.id):
                    raise RuntimeError('Host rejected '+key+' lock binding')
        for data,val in writes.items():
            Pose._write_value(ds,de,data,frame,val)
    # Display and manipulator metadata do not drive the pose. Running the
    # character solver here accumulates transform drift on every UI change.
    _core.edit('Configure controllers',change,ds,update=False)
    result = {}
    for obj in objs:
        values = {k:Pose.read_data(obj,'Basic',k,frame,ds) for k in display}
        observed = locks(obj,frame,ds) if flags else {}
        if values!=display or any(observed[k]!=v for k,v in flags.items()):
            raise _core.CascadeurError('Controller readback mismatch: '+str(obj))
        result[str(obj)] = dict(values,**observed)
    return result


def kinematics(references, mode=None, frame=None, scene=None):
    """Read or set IK/FK/GR on the owning tracks' existing keys and following intervals."""
    from . import Keyframe
    ds = _core.domain_scene(scene)
    frame = Pose._frame(frame,ds)
    lv = ds.layers_viewer()
    ids = list(dict.fromkeys(lv.layer_id_by_obj_id(i) for i in Skeleton.resolve_many(references,ds)))
    if not ids or any(not lv.layer(i).is_key(frame) for i in ids):
        raise ValueError('Select objects with keyed tracks at the requested frame')
    if mode is not None:
        if mode not in ('IK','FK','GR'):
            raise ValueError('Expected IK, FK or GR')
        Keyframe.configure(frame,ids,ik_fk=mode,scene=ds)
    rows = Keyframe.list_keys(ids,frame,frame,details=True,scene=ds)
    result = []
    for row in rows:
        info = row['sections'][str(frame)]
        pair = [info['key_ik_fk'],info['interval_ik_fk']]
        if mode is not None and pair != [mode,mode]:
            raise _core.CascadeurError('IK/FK readback mismatch: '+str(pair))
        result.append(dict(layer_id=row['layer_id'],name=row['name'],key=pair[0],interval=pair[1]))
    return dict(frame=frame,tracks=result)


def _slot(index):
    if type(index)!=int or not 0<=index<30:
        raise ValueError('Use selection group 0..29')
    return index


def _groups():
    return _core.tool('SelectionGroupsTool',editor=True).core()


def groups():
    """Read native selection groups. Slots 10..19 and 20..29 are the two additional banks."""
    return [dict(index=i,objects=sorted(map(str,g.objects)),pivot=str(g.pivot))
            for i,g in sorted(_groups().get_groups().items())]


def bind_group(index,references=None,pivot=None,replace=False):
    """Save selected or named model objects to a native slot. Occupied slots require replace=True."""
    _slot(index)
    if type(replace)!=bool:
        raise ValueError('Expected boolean replace')
    ds=_core.domain_scene()
    ids=Skeleton.resolve_many(references,ds)
    if not ids or references is None and len(ids)!=len(ds.selector().selected().ids):
        raise ValueError('Select model objects only')
    center=Skeleton.resolve(pivot,ds) if pivot is not None else (ids[0] if references is not None else
            next(iter(ds.selector().selected().ordered_ids)))
    if center not in ids:
        raise ValueError('Pivot must belong to the group')
    core=_groups()
    if index in core.get_groups() and not replace:
        raise ValueError('Occupied selection group')
    core.set_group(index,_core.csc().tools.selection.Group(set(ids),center))
    group=core.get_groups().get(index)
    if group is None or group.objects!=set(ids) or group.pivot!=center:
        raise _core.CascadeurError('Selection group readback failed')
    return next(r for r in groups() if r['index']==index)


def recall_group(index,multi=False):
    """Use native SingleSelect or MultiSelect. Return the actual model selection."""
    from . import Scene
    core=_groups()
    group=core.get_groups().get(_slot(index))
    if type(multi)!=bool or group is None or not group.objects:
        raise ValueError('Choose an existing non-empty group and boolean multi')
    before=set(_core.domain_scene().selector().selected().ids)
    mode=_core.csc().tools.selection
    # SingleSelect can preserve an existing superset. Explicitly replace it.
    if not multi and before:
        Scene.clear_selection()
    core.process(index,mode.MultiSelect if multi else mode.SingleSelect)
    after=set(_core.domain_scene().selector().selected().ids)
    if (not multi and after!=group.objects or
            multi and after not in (before|group.objects,before^group.objects,before-group.objects)):
        raise _core.CascadeurError('Host filtered the group selection')
    return Scene.selection()


def clear_group(index):
    """Remove a single selection group and verify all other memberships and pivots."""
    core=_groups()
    previous=groups()
    index=_slot(index)
    others=[g for g in previous if g['index']!=index]
    if previous==others:
        raise ValueError('Missing selection group')
    items=core.get_groups()
    del items[index]
    core.set_groups(items)
    if groups()!=others:
        raise _core.CascadeurError('Group removal readback failed')
    return {'removed':index}


def constrain(driver,target,kind='transform'):
    """Create a transform or look_at constraint on two independent, unparented transform helpers."""
    from common.constraints.transform_constraints import constrain_ortho_transform,constrain_look_at
    import math
    ds=_core.domain_scene()
    ids=Skeleton.resolve_many([driver,target],ds)
    if kind not in ('transform','look_at') or len(ids)!=2:
        raise ValueError('Two different objects and transform or look_at required')
    lv=ds.layers_viewer()
    for obj in ids:
        record=Skeleton.info(obj)
        if record['type'] not in ('Transform','Locator') or record['parent'] or record['children']:
            raise ValueError('Use standalone transforms or locators without children')
        if lv.layer(lv.layer_id_by_obj_id(obj)).is_locked:
            raise ValueError('Locked track')
    if kind=='look_at':
        p,q=[Pose.get_transform(i,space='global')['position'] for i in ids]
        if math.hypot(p[0]-q[0],p[2]-q[2])<1e-5:
            raise ValueError('Look direction must be distinct from the vertical axis')
    def change(model,update,domain,session):
        a,b=[update.get_object_by_id(i) for i in ids]
        if not all(b.has_input(k) for k in ('Position','Rotation','Enforce Global')):
            raise ValueError('Unsupported transform inputs')
        connected=b.input('Enforce Global').connected_attributes()
        if not connected or not connected[0].node().is_fictive():
            raise ValueError('Already driven or unsupported target')
        fn=constrain_ortho_transform if kind=='transform' else constrain_look_at
        return fn(domain,model,update,a,b).object_id()
    result=_core.edit('Create '+kind+' constraint',change,ds,update=False,session=True)
    row=Skeleton.info(result)
    if row['parent']!=str(ids[1]):
        raise _core.CascadeurError('Constraint not attached to target')
    return row


def constraint(target,active=None,frame=None,update_on_frame=None):
    """Read or set native constraint activation and optional static frame-update flag."""
    ds=_core.domain_scene()
    obj=Skeleton.resolve(target,ds)
    frame=Pose._frame(frame,ds)
    bv,dv=ds.behaviour_viewer(),ds.data_viewer()
    fields={}
    for bh in bv.get_behaviours(obj):
        if bv.get_behaviour_name(bh)!='Dynamic':
            continue
        label=bv.get_behaviour_data(bh,'behaviourName')
        if label.is_null() or Pose._read_value(ds,label,frame)!='Constraint':
            continue
        for key in bv.get_behaviour_settings_range(bh,'settingsWithSameNames'):
            name=dv.get_setting_name(key)
            if name in fields:
                raise ValueError('Ambiguous constraint settings')
            fields[name]=key
    if 'Constraint active' not in fields:
        raise ValueError('No supported constraint on target')
    changes={'Constraint active':active,'Constraint enabled on frame update':update_on_frame}
    changes={k:v for k,v in changes.items() if v is not None}
    if any(type(v)!=bool or k not in fields for k,v in changes.items()):
        raise ValueError('Unsupported constraint flag')
    def read():
        return {k:Pose._read_value(ds,key,frame,True) for k,key in fields.items()}
    before=read()
    if changes:
        lv=ds.layers_viewer()
        layer=lv.layer(lv.layer_id_by_obj_id(obj))
        if layer.is_locked or not layer.is_key(frame):
            raise ValueError('Use an unlocked target key')
        def change(model,update,su):
            for name,value in changes.items():
                Pose._write_value(ds,model.data_editor(),fields[name],frame,value,True)
            su.run_update(set(),frame)
        _core.edit('Configure constraint',change,ds)
    after=read()
    if any(after[k]!=v for k,v in changes.items()):
        raise _core.CascadeurError('Constraint flags did not persist')
    return dict(before=before,observed=after)


def select_boxes(references):
    """Convert explicit rig selections to related box controllers using the installed command."""
    from . import Scene, Menu
    ids=Skeleton.resolve_many(references)
    if references is None or not ids:
        raise ValueError('Provide rig objects')
    Scene.select(ids)
    Menu.dispatch('Commands.Select boxes from rig selection',allow_special=True)
    boxes=Scene.selection()
    if not boxes or any('BoxView' not in Skeleton.info(i['id'])['behaviours'] for i in boxes):
        raise _core.CascadeurError('No related boxes confirmed')
    return boxes


def point_constraints(point):
    """List actual named constraint drivers. Legacy rigs also expose a current key index."""
    import pycsc
    from commands.constrain import delete_point_constraints as vendor
    ds=_core.domain_scene()
    obj=Skeleton.resolve(point,ds)
    if ds.model_viewer().get_object_type_name(obj)!='Point':
        raise ValueError('Expected a rig point')
    version=vendor.add_c.rig_major_version_for_objects(ds,[obj])
    wrapped=pycsc.wrap(obj,pycsc.wrap(ds))
    if version>=2:
        from rigging.constraints import Constrainable
        typed=wrapped.specialize()
        if not isinstance(typed,Constrainable):
            raise ValueError('Unsupported point')
        return dict(version=version,drivers=[c.driver.name for c in typed.constraints()],index=None)
    data=vendor.get_point_constraint_setting_description(wrapped,ds.data_viewer())
    if not data:
        return dict(version=version,drivers=[],index=0)
    names=vendor.uo.get_enum_values(data[-1])
    index=properties(obj,'Constraint')['behaviours'][0]['properties']['constraint_setting']['value']
    return dict(version=version,drivers=list(names[1:]),index=index)


def point_constraint(point,driver,operation='add',spherical=False):
    """Add or remove a named point constraint. Legacy enable/disable edits only the current key."""
    import pycsc
    from . import Scene, Menu, _host
    from commands.constrain import delete_point_constraints as vendor
    if (operation not in ('add','remove','enable','disable') or type(spherical)!=bool
            or spherical and operation!='add' or _host.dialog()):
        raise ValueError('Invalid point constraint request or active dialog')
    ds=_core.domain_scene()
    obj=Skeleton.resolve(point,ds)
    source=Skeleton.resolve(driver,ds)
    row=Skeleton.info(source)
    name=row['name']
    if (row['type'] not in ('Transform','Locator') or row['parent'] or not name or
            Skeleton.resolve(name,ds)!=source):
        raise ValueError('Use a uniquely named root transform or locator')
    lv=ds.layers_viewer()
    layer=lv.layer(lv.layer_id_by_obj_id(obj))
    if layer.is_locked:
        raise ValueError('Locked point')
    before=point_constraints(obj)
    names=before['drivers']
    if names.count(name)!=(0 if operation=='add' else 1):
        raise ValueError('Driver missing or already attached')
    if operation=='add':
        selected=Scene.select([obj,source])
        if {i['id'] for i in selected}!={str(obj),str(source)}:
            raise ValueError('Point selection was filtered')
        Menu.dispatch('Commands.Constrain.Points'+(' with spherical position' if spherical else ''),True)
    elif operation=='remove':
        def remove(model,update,domain):
            py=pycsc.wrap(domain)
            py.set_modifiers(model,update,domain)
            if before['version']>=2:
                vendor.new_remove_constraints_by_driver(py,[obj],name)
            else:
                vendor.delete_constraint_from_selected_points(model,update,domain,[obj],py,name)
        _core.edit('Remove named point constraint',remove,ds,update=False)
    else:
        if before['version']>=2 or not layer.is_key(Pose._frame(None,ds)):
            raise ValueError('Select a legacy rig point key')
        index=names.index(name)+1
        if operation=='disable' and before['index']!=index:
            raise ValueError('Driver not active')
        expected=index if operation=='enable' else 0
        set_property(obj,'Constraint','constraint_setting',expected)
    after=point_constraints(obj)
    desired=names+[name] if operation=='add' else [n for n in names if n!=name] if operation=='remove' else names
    if sorted(after['drivers'])!=sorted(desired) or operation in ('enable','disable') and after['index']!=expected:
        raise _core.CascadeurError('Point constraint change not confirmed')
    return dict(before=before,observed=after)
