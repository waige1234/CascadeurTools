"""Typed transforms, bulk pose edits, snapshots and reusable pose files.

Positions use scene units. Rotations use quaternion [w,x,y,z], or Euler XYZ
radians via set_transform(euler=...). Scale always uses the native local_scale
channel and is explicitly labelled scale_space='local', even when position and
rotation are global. An edit does not implicitly add keys.
"""
import json
import math
from pathlib import Path
from . import _core, Skeleton


def _vector(value, size=3):
    import numpy as np
    if isinstance(value, (str, bytes)):
        raise ValueError('Expected a numeric vector')
    result = np.asarray(value, dtype=np.float32)
    if result.size != size or not np.isfinite(result).all():
        raise ValueError('Expected %s finite vector components' % size)
    return result.reshape(size)


def _frame(frame, ds):
    frame = ds.get_current_frame() if frame is None else frame
    if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0:
        raise ValueError('frame must be a nonnegative integer')
    if frame >= ds.data_viewer().get_animation_size():
        raise ValueError('frame is outside animation; extend Timeline first')
    return frame


def _space(space):
    if space not in ('local', 'global'):
        raise ValueError("space must be 'local' or 'global'")
    return space


def _rotation(value):
    q = _vector(value, 4)
    length = float(sum(float(v) ** 2 for v in q)) ** .5
    if length < 1e-12:
        raise ValueError('A zero quaternion is not a rotation')
    return _core.csc().math.Rotation.from_quaternion(*(float(v) / length for v in q))


def _quaternion(rotation):
    q = rotation.to_quaternion() if hasattr(rotation, 'to_quaternion') else rotation
    return [float(q.w()), float(q.x()), float(q.y()), float(q.z())]


class _Unbound(ValueError):
    pass


def _data_id(ds, obj, behaviour, prop):
    bv = ds.behaviour_viewer()
    bh = bv.get_behaviour_by_name(obj, behaviour)
    if bh.is_null():
        raise ValueError('Object %s has no %s behaviour' % (obj, behaviour))
    if prop not in bv.get_behaviour_property_names(bh):
        raise ValueError('Unknown %s property: %s' % (behaviour, prop))
    data = bv.get_behaviour_data(bh, prop)
    if data.is_null():
        raise _Unbound('Unbound data property: %s.%s' % (behaviour, prop))
    return data


def _encode(value):
    if hasattr(value, 'to_quaternion'):
        return {'rotation': _quaternion(value)}
    if all(hasattr(value, n) for n in ('w', 'x', 'y', 'z')):
        return {'quaternion': _quaternion(value)}
    return _core.jsonable(value)


def _is_static(ds, data, setting=False):
    dv = ds.data_viewer()
    if setting:
        return dv.get_setting(data).mode == _core.csc().model.SettingMode.Static
    return dv.get_data(data).mode == _core.csc().model.DataMode.Static


def _read_value(ds, data, frame, setting=False):
    """Select the overload by declared storage mode, never by exception fallback."""
    getter = ds.data_viewer().get_setting_value if setting else ds.data_viewer().get_data_value
    return getter(data) if _is_static(ds, data, setting) else getter(data, frame)


def _write_value(ds, editor, data, frame, value, setting=False):
    setter = editor.set_setting_value if setting else editor.set_data_value
    if _is_static(ds, data, setting):
        setter(data, value)
    else:
        setter(data, frame, value)


def _coerce(value, current):
    """Preserve the native data type, so JSON lists become correctly typed arrays."""
    if hasattr(current, 'to_quaternion'):
        return _rotation(value.get('rotation') if isinstance(value, dict) else value)
    if all(hasattr(current, n) for n in ('w', 'x', 'y', 'z')):
        q = value.get('quaternion') if isinstance(value, dict) else value
        return _rotation(q).to_quaternion()
    if hasattr(current, 'dtype') and hasattr(current, 'shape'):
        import numpy as np
        result = np.asarray(value, dtype=current.dtype)
        if result.size != current.size:
            raise ValueError('Array shape mismatch; expected %s' % (current.shape,))
        if not np.isfinite(result).all():
            raise ValueError('Array contains nonfinite values')
        return result.reshape(current.shape)
    if isinstance(current, bool):
        if not isinstance(value, bool):
            raise ValueError('Expected a boolean')
    elif isinstance(current, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError('Expected an integer')
    elif isinstance(current, float):
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
            raise ValueError('Expected a finite number')
        return float(value)
    elif isinstance(current, str) and not isinstance(value, str):
        raise ValueError('Expected a string')
    return value


def get_transform(reference, frame=None, space='global', scene=None):
    """Read bound transforms in requested space. Omit absent channels on partial controls.

    Cascadeur Transform has no global_scale binding. The returned scale_space
    is always 'local'; position and quaternion [w,x,y,z] follow space.
    """
    ds = _core.domain_scene(scene)
    obj, space, frame = Skeleton.resolve(reference, ds), _space(space), _frame(frame, ds)
    dv = ds.data_viewer()
    result = {'id': str(obj), 'name': ds.model_viewer().get_object_name(obj),
              'frame': frame, 'space': space, 'scale_space': 'local'}
    for channel in ('position', 'rotation', 'scale'):
        try:
            data = _data_id(ds, obj, 'Transform', 'local_scale' if channel == 'scale' else space + '_' + channel)
        except _Unbound:
            continue
        value = _read_value(ds, data, frame)
        result[channel] = _quaternion(value) if channel == 'rotation' else _core.jsonable(value)
    if not any(k in result for k in ('position','rotation','scale')):
        raise _Unbound('No bound transform in '+space+' space for '+result['name'])
    return result


def _position_goal(target, tolerance):
    if (type(tolerance) not in (int, float) or not math.isfinite(tolerance) or tolerance < 0
            or not isinstance(target, (list, tuple)) or len(target) != 3
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in target)):
        raise ValueError('Expected three finite coordinates and a nonnegative finite tolerance')


def check_position(reference, target, frame=None, space='global', tolerance=0.0001, scene=None):
    """Read the evaluated position and check Euclidean distance in scene units without writing."""
    _position_goal(target, tolerance)
    row = get_transform(reference, frame, space, scene)
    position = row.get('position')
    if position is None or len(position) != 3 or not all(map(math.isfinite, position)):
        raise ValueError('Expected a bound position with three finite coordinates')
    distance = math.dist(position, target)
    if not math.isfinite(distance):
        raise ValueError('Position error exceeds numeric range')
    matched = distance <= tolerance
    return dict(ok=matched, matched=matched, id=row['id'], frame=row['frame'], space=row['space'],
                target=list(target), observed=position, distance=distance, tolerance=tolerance)


def place_point(reference, target, frame=None, *, tolerance=0.0001, passes=12, apply=False):
    """Preview or place a keyed rig Point at world XYZ with bounded updates in one undo step.

    Only the designated Point is driven. The rig can move other controls. A partial
    receipt may involve a write or a failed check. Inspect before any further edit.
    """
    from . import IK, IKConstraints, Workflow
    _position_goal(target, tolerance)
    if type(apply) is not bool or type(passes) is not int or not 1 <= passes <= 12:
        raise ValueError('Use boolean apply and 1 to 12 passes')
    if IKConstraints.status()['active'] or (Workflow.active() and not Workflow._advancing):
        raise RuntimeError('Finish the active IK or workflow before editing points')
    goal = IK.g.vector(target)
    pose = IK._Pose(frame)
    point = pose.point(reference)
    before = IK.g.norm(pose.initial[point] - goal)
    plan = dict(id=str(point), name=pose.names[point], frame=pose.frame, space='global',
                target=list(target), tolerance=tolerance, max_passes=passes, before=before)
    if not apply or before <= tolerance:
        pose._check_write([point])
        info = dict(plan, applied=False, passes=0, distance=before, observed=pose.initial[point].tolist())
        if not apply:
            return dict(info, status='preview', already_matched=before <= tolerance)
        return dict(info, status='unchanged', matched=True, ok=True)
    try:
        report = pose.finish('place_point', {point: goal},
                             lambda state: {'distance': IK.g.norm(state[point] - goal)},
                             True, tolerance, passes=passes)
    except _core.ModifyError as exc:
        return dict(plan, status='partial', applied=None, matched=False, ok=False, error=str(exc))
    except _core.CapabilityError:
        raise
    except _core.CascadeurError as exc:
        return dict(plan, status='partial', applied=True, matched=False, ok=False, error=str(exc))
    try:
        check = check_position(point, target, pose.frame, tolerance=tolerance, scene=pose.ds)
    except Exception as exc:
        return dict(plan, status='partial', applied=True, matched=False, ok=False,
                    passes=report['passes'], error=str(exc))
    ok = check['matched'] and report['within_tolerance']
    return dict(plan, status='matched' if ok else 'partial', applied=True, ok=ok, matched=ok,
                passes=report['passes'], distance=check['distance'], observed=check['observed'])


def set_transform(reference, position=None, rotation=None, scale=None, euler=None,
                  frame=None, space='global', scene=None, scale_space='local'):
    """Set position/rotation in space; scale in scale_space='local' only.

    rotation is [w,x,y,z]; euler is XYZ radians. There is no native global_scale
    channel, so scale_space='global' is rejected rather than reinterpreted.
    """
    spec = {'object': reference, 'space': space, 'scale_space': scale_space}
    for key, val in [('position', position), ('rotation', rotation), ('scale', scale), ('euler', euler)]:
        if val is not None:
            spec[key] = val
    return set_transforms([spec], frame, scene)


def set_transforms(transforms, frame=None, scene=None):
    """Apply [{object,space,position?,rotation?,scale?,euler?}] in one undo step.

    Scale is local and scale_space defaults to 'local'; any other value fails.
    This separate label is preserved in captured poses and across remapping.
    """
    ds = _core.domain_scene(scene)
    frame = _frame(frame, ds)
    writes, objects = _prepare_transforms(ds, transforms, frame)

    def modify(model, update, su):
        _apply_transforms(ds, model, su, frame, writes)
    _core.edit('Set pose', modify, ds)
    return {'objects': objects, 'frame': frame, 'channels': len(writes)}


def _prepare_transforms(ds, transforms, frame):
    writes, objects = [], []
    seen = set()
    for spec in transforms:
        unknown = set(spec) - {'object', 'id', 'space', 'scale_space', 'position', 'rotation', 'scale', 'euler', 'name', 'frame'}
        if unknown:
            raise ValueError('Unknown transform fields: %s' % sorted(unknown))
        if spec.get('frame', frame) != frame:
            raise ValueError('All transforms in a batch must use the target frame')
        obj = Skeleton.resolve(spec.get('object', spec.get('id')), ds)
        space = _space(spec.get('space', 'global'))
        if spec.get('scale_space', 'local') != 'local':
            raise ValueError("Cascadeur exposes only local_scale; scale_space must be 'local'")
        if 'rotation' in spec and 'euler' in spec:
            raise ValueError('Specify either rotation or euler')
        count = 0
        for channel in ('position', 'rotation', 'scale'):
            val = spec.get(channel)
            if channel == 'rotation' and 'euler' in spec:
                val = _core.csc().math.Rotation.from_euler(_vector(spec['euler']))
            elif channel == 'rotation' and val is not None:
                val = _rotation(val)
            elif val is not None:
                val = _vector(val)
            if val is None:
                continue
            data = _data_id(ds, obj, 'Transform', 'local_scale' if channel == 'scale' else space + '_' + channel)
            if data in seen:
                raise ValueError('Duplicate transform channel in batch')
            seen.add(data)
            writes.append((data, val))
            count += 1
        if not count:
            raise ValueError('Transform must contain at least one channel')
        objects.append(str(obj))
    if not writes:
        raise ValueError('No transforms supplied')
    # Older test archives can have two frames on the same three points.
    from . import Actions
    Actions._ik_unique_frames(ds.behaviour_viewer(),[])

    return writes, objects


def _apply_transforms(ds, model, su, frame, writes):
    de = model.data_editor()
    for data, val in writes:
        _write_value(ds, de, data, frame, val)
    animated = {d for d, _ in writes if not _is_static(ds, d)}
    if animated:
        model.set_fixed_interpolation_if_need(animated, frame)
    su.run_update(set(d for d, _ in writes), frame)


def translate(references, offset, frame=None, space='global', scene=None):
    """Offset several objects' positions in one edit."""
    ds = _core.domain_scene(scene)
    delta = _vector(offset)
    transforms = []
    for obj in Skeleton.resolve_many(references, ds):
        position = read_data(obj, 'Transform', _space(space)+'_position', frame, ds)
        transforms.append({'object': obj, 'space': space,
                           'position': _vector(position) + delta})
    return set_transforms(transforms, frame, ds)


def capture(references=None, frame=None, space='local', scene=None):
    """Capture actual channels. Controls without local transforms use labelled global space."""
    ds = _core.domain_scene(scene)
    frame = _frame(frame, ds)
    records = []
    for i in Skeleton.resolve_many(references, ds):
        try:
            records.append(get_transform(i, frame, space, ds))
        except _Unbound:
            if space != 'local':
                raise
            records.append(get_transform(i, frame, 'global', ds))
    return {'format': 'CascadeurTools.Pose', 'version': 1, 'frame': frame, 'transforms': records}


def apply(snapshot, frame=None, mapping=None, match='id', scene=None):
    """Apply a snapshot; mapping maps original ID/name to target object refs.

    match='name' supports another scene, requiring unique names. Explicit frame
    overrides the source frame; None uses the current destination frame.
    """
    if snapshot.get('format') != 'CascadeurTools.Pose' or snapshot.get('version') != 1:
        raise ValueError('Unsupported pose snapshot format/version')
    if match not in ('id', 'name'):
        raise ValueError("match must be 'id' or 'name'")
    specs = []
    for record in snapshot['transforms']:
        spec = {k: v for k, v in record.items() if k not in ('id', 'name', 'frame')}
        ref = record[match]
        spec['object'] = (mapping or {}).get(ref, ref)
        specs.append(spec)
    return set_transforms(specs, frame, scene)


def save(path, references=None, frame=None, space='local', overwrite=False, scene=None):
    """Save a JSON pose file; refuse existing files unless overwrite=True."""
    snapshot = capture(references, frame, space, scene)
    target = Path(path).expanduser().resolve()
    with target.open('w' if overwrite else 'x', encoding='utf-8') as stream:
        json.dump(snapshot, stream, ensure_ascii=False, indent=2)
    return {'path': str(target), 'objects': len(snapshot['transforms'])}


def load(path, frame=None, mapping=None, match='name', scene=None):
    """Load a previously saved pose file and apply it."""
    with Path(path).expanduser().open(encoding='utf-8') as stream:
        snapshot = json.load(stream)
    return apply(snapshot, frame, mapping, match, scene)


def read_data(reference, behaviour, property_name, frame=None, scene=None):
    """Read bound data in its declared Static/Animation mode, retaining rotation metadata."""
    ds = _core.domain_scene(scene)
    data = _data_id(ds, Skeleton.resolve(reference, ds), behaviour, property_name)
    return _encode(_read_value(ds, data, _frame(frame, ds)))


def write_data(reference, behaviour, property_name, value, frame=None, scene=None):
    """Write a bound data channel with native-type/storage validation.

    Static values affect all frames; frame chooses the evaluation/update frame,
    not a conversion to animation. Animated values change the specified frame.
    """
    ds = _core.domain_scene(scene)
    frame = _frame(frame, ds)
    data = _data_id(ds, Skeleton.resolve(reference, ds), behaviour, property_name)
    value = _coerce(value, _read_value(ds, data, frame))

    def modify(model, update, su):
        _write_value(ds, model.data_editor(), data, frame, value)
        if not _is_static(ds, data):
            model.set_fixed_interpolation_if_need({data}, frame)
        su.run_update({data}, frame)
    _core.edit('Set behaviour data', modify, ds)
    return read_data(reference, behaviour, property_name, frame, ds)


def _character(ds, rig):
    bv = ds.behaviour_viewer()
    rigs = list(bv.get_behaviours('RigInfo'))
    if rig is not None:
        owner = Skeleton.resolve(rig,ds)
        rigs = [b for b in rigs if bv.get_behaviour_owner(b)==owner]
    if len(rigs)!=1:
        raise ValueError('Supply the unique RigInfo owner for the target character')
    info = rigs[0]
    objects = set(bv.get_behaviour_objects_range(info,'rig_objects'))
    joints = set(bv.get_behaviour_objects_range(info,'related_joints'))
    if not objects or not joints:
        raise ValueError('RigInfo lacks controls or related joints')
    channels = {}
    for obj in objects | joints:
        tr = bv.get_behaviour_by_name(obj,'Transform')
        if tr.is_null():
            continue
        for k in ('global_position','local_position','global_rotation','local_rotation','local_scale'):
            data = bv.get_behaviour_data(tr,k)
            if not data.is_null():
                channels.setdefault(obj,{})[k] = data
    if not joints.issubset(channels):
        raise ValueError('Missing joint transforms')
    return bv.get_behaviour_owner(info), channels


def capture_character(rig=None, frame=None, scene=None):
    """Capture all bound transforms of one RigInfo and its joints, independent of selection."""
    ds = _core.domain_scene(scene)
    frame = _frame(frame,ds)
    owner,channels = _character(ds,rig)
    mv = ds.model_viewer()
    objects = {}
    for obj in sorted(channels,key=str):
        values = {}
        for k,data in channels[obj].items():
            value = _read_value(ds,data,frame)
            values[k] = _quaternion(value) if k.endswith('rotation') else value.tolist()
            _components(k,values[k])
        objects[str(obj)] = dict(name=mv.get_object_name(obj),type=mv.get_object_type_name(obj),values=values)
    return dict(format='CascadeurTools.Character',version=1,rig=str(owner),frame=frame,objects=objects)


def _components(key,value):
    size = 4 if key.endswith('rotation') else 3
    if (not isinstance(value,list) or len(value)!=size or
            any(type(v) not in (float,int) or not math.isfinite(v) or abs(v)>3e38 for v in value)):
        raise ValueError('Invalid pose vector: '+key)
    if size==4 and not math.isclose(math.hypot(*value),1,abs_tol=.0001):
        raise ValueError('Expected normalized quaternion')
    return value


def _distance(key,a,b):
    if not key.endswith('rotation'):
        return math.dist(a,b)
    dot = abs(sum(x*y for x,y in zip(a,b))/(math.hypot(*a)*math.hypot(*b)))
    return math.degrees(2*math.acos(min(1.,dot)))


def _compare(snapshot,actual,tolerance):
    if (snapshot['format']!='CascadeurTools.Character' or snapshot['version']!=1 or
            snapshot['rig']!=actual['rig'] or snapshot['objects'].keys()!=actual['objects'].keys()):
        raise ValueError('Character identity or membership mismatch')
    maxima = {}
    count = 0
    for oid,row in actual['objects'].items():
        expected = snapshot['objects'][oid]
        if (expected['type']!=row['type'] or expected['name']!=row['name']
                or expected['values'].keys()!=row['values'].keys()):
            raise ValueError('Character schema mismatch: '+oid)
        for k,observed in row['values'].items():
            error = _distance(k,_components(k,expected['values'][k]),observed)
            maxima[k] = max(maxima.get(k,0),error)
            count += 1
    return dict(frame=actual['frame'],objects=len(actual['objects']),channels=count,
                maximum=maxima,matched=all(v<=tolerance for v in maxima.values()))


def compare_character(snapshot, frame=None, tolerance=.01, scene=None):
    """Compare every channel against this rig. Rotation errors are sign-invariant degrees."""
    if type(tolerance) not in (float,int) or not math.isfinite(tolerance) or tolerance<0:
        raise ValueError('Expected a nonnegative finite tolerance')
    return _compare(snapshot,capture_character(snapshot['rig'],frame,scene),tolerance)


def restore_character(snapshot, frame=None, insert_keys=False, tolerance=.01, scene=None):
    """Restore a full pose on the same rig and verify all channels. Missing keys require opt-in."""
    ds = _core.domain_scene(scene)
    frame = _frame(frame,ds)
    if type(insert_keys) is not bool:
        raise ValueError('insert_keys must be boolean')
    before = compare_character(snapshot,frame,tolerance,ds)
    _,channels = _character(ds,snapshot['rig'])
    lv = ds.layers_viewer()
    layers = {lv.layer_id_by_obj_id(obj) for obj in channels}
    missing = [i for i in layers if not lv.layer(i).is_key(frame)]
    if any(lv.layer(i).is_locked for i in layers) or (missing and not insert_keys):
        raise ValueError('Unlock tracks and insert missing keys or supply insert_keys=True')
    writes = {}
    for obj,props in channels.items():
        for k,data in props.items():
            val = snapshot['objects'][str(obj)]['values'][k]
            if _is_static(ds,data):
                old = _read_value(ds,data,frame)
                if _distance(k,val,_quaternion(old) if k.endswith('rotation') else old.tolist())>tolerance:
                    raise ValueError('Will not overwrite static transforms')
                continue
            if data in writes and writes[data][0]!=val:
                raise ValueError('Conflicting shared transform')
            writes[data] = (val,_rotation(val) if k.endswith('rotation') else _vector(val))
    # Supplying driven joint rotations to run_update as inputs can twist a limb.
    # Write the full coherent state but solve from the rig's point positions.
    bv = ds.behaviour_viewer()
    drivers = {props['global_position'] for obj,props in channels.items()
               if 'global_position' in props and not bv.get_behaviour_by_name(obj,'Point').is_null()}
    if not drivers:
        raise ValueError('No point controllers for this rig')
    def change(model,update,su):
        for i in missing:
            model.layers_editor().set_fixed_interpolation_or_key_if_need(i,frame,True)
        de = model.data_editor()
        for data,(_,val) in writes.items():
            de.set_data_value(data,frame,val)
        su.run_update(drivers,frame)
    _core.edit('Restore character pose',change,ds)
    after = compare_character(snapshot,frame,tolerance,ds)
    after.update(inserted=len(missing),previous=before['maximum'])
    if not after['matched'] or any(not lv.layer(i).is_key(frame) for i in layers):
        raise _core.CascadeurError('Pose readback mismatch. Inspect or undo: '+str(after))
    return after


def save_character(path, rig=None, frame=None, overwrite=False, scene=None):
    """Write a full JSON pose. Use load_character for the same persisted rig."""
    snapshot = capture_character(rig,frame,scene)
    target = Path(path).expanduser().resolve()
    with target.open('w' if overwrite else 'x',encoding='utf-8') as stream:
        json.dump(snapshot,stream,ensure_ascii=False,allow_nan=False)
    return dict(path=str(target),objects=len(snapshot['objects']),frame=snapshot['frame'])


def load_character(path, frame=None, insert_keys=False, tolerance=.01, scene=None):
    """Validate identity, apply the saved character pose and return measured errors."""
    snapshot = json.loads(Path(path).expanduser().read_text(encoding='utf-8'))
    return restore_character(snapshot,frame,insert_keys,tolerance,scene)


def mirror_plane(normal=None,point=None,through=None):
    """Read or set native mirror plane by normal and point, or three world-space points."""
    import numpy as np
    core=_core.tool('MirrorTool',editor=True).core()
    if through is not None:
        if normal is not None or point is not None or len(through)!=3:
            raise ValueError('Use three XYZ points only')
        point,b,c=map(_vector,through)
        normal=np.cross(b-point,c-point)
    if normal is None and point is not None:
        raise ValueError('Specify a normal')
    if normal is not None:
        vec=_vector(normal)
        length=float(np.linalg.norm(vec))
        if not math.isfinite(length) or length<1e-6:
            raise ValueError('Degenerate mirror plane')
        vec=vec/length
        pivot=_vector([0,0,0] if point is None else point)
        core.set_plane(_core.csc().math.Plane(vec,pivot))
    plane=core.plane()
    origin=plane.projection([0,0,0])
    # Projection matrix has one null direction. Sign is irrelevant.
    axes=np.eye(3,dtype=np.float32)
    residual=np.array([x-(plane.projection(x)-origin) for x in axes])
    axis=residual[np.argmax(np.linalg.norm(residual,axis=1))]
    axis=axis/np.linalg.norm(axis)
    if not np.isfinite(axis).all() or (normal is not None and
            (abs(float(np.dot(axis,vec)))<.99999 or np.linalg.norm(plane.projection(pivot)-pivot)>.001)):
        raise _core.CascadeurError('Mirror plane readback failed')
    return dict(normal=axis.tolist(),point=origin.tolist())


def mirror(references=None,interval=False):
    """Mirror selected objects on the current frame or selected interval and measure transform changes."""
    from . import Timeline
    if type(interval)!=bool:
        raise ValueError('Expected boolean interval')
    ds=_core.domain_scene()
    ids=Skeleton.resolve_many(references,ds)
    frames=sorted(Timeline.selection()['frames']) if interval else [ds.get_current_frame()]
    if not ids or not frames or frames!=list(range(frames[0],frames[-1]+1)):
        raise ValueError('Select model objects and a contiguous frame range')
    lv=ds.layers_viewer()
    if any(lv.layer(lv.layer_id_by_obj_id(i)).is_locked for i in ids):
        raise ValueError('Unlock affected layers before mirroring')
    def snapshot():
        return [capture(ids,frame=f,space='global') for f in frames]
    before=snapshot()
    core=_core.tool('MirrorTool',editor=True).core()
    (core.mirror_interval if interval else core.mirror_frame)(set(ids))
    changed=[f for f,x,y in zip(frames,before,snapshot()) if x!=y]
    return dict(status='changed' if changed else 'unchanged',changed_frames=changed,objects=len(ids))
