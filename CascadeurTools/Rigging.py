"""Character rig generation and Quick Rigging template workflows.

Version-specific algorithms are delegated to the installed official scripts.
Sources: rig_mode/on.py and off.py, prototypes/rigs/rig_tool.py,
rigging/rig.py, csc.tools.RiggingWindow. No automatic skeleton-name guesses.
"""
import json
from pathlib import Path
from . import _core, Skeleton


def _window(scene=None):
    return _core.tool('RiggingToolWindowTool', scene=scene, editor=True)


def _require_active(ds):
    if _core.domain_scene() != ds:
        raise ValueError('Rig generation requires the active scene; activate it with Scene.activate first')


def status(scene=None):
    """Inspect rig-mode state and available rig/prototype objects."""
    ds = _core.domain_scene(scene)
    bv = ds.behaviour_viewer()
    return {'rig_mode': bool(bv.get_behaviours('AnimationInfo')),
            'rigs': [Skeleton.info(bv.get_behaviour_owner(b), ds) for b in bv.get_behaviours('RigInfo')],
            'prototype_count': len(bv.get_behaviours('TechnicalLinks')),
            'joint_count': len(bv.get_behaviours('Joint'))}


def configure(mirror_plane=None, create_autoposing=None, axis_after_qrt=None, scene=None):
    """Set documented Quick Rig options; plane/axis use native integer enums."""
    for name, val in [('mirror_plane', mirror_plane), ('axis_after_qrt', axis_after_qrt)]:
        if val is not None and (isinstance(val, bool) or val not in (0, 1, 2)):
            raise ValueError(name + ' must be 0, 1 or 2')
    if create_autoposing is not None and not isinstance(create_autoposing, bool):
        raise ValueError('create_autoposing must be boolean')
    tool = _window(scene)
    if mirror_plane is not None:
        tool.set_character_mirror_plane(mirror_plane)
    if create_autoposing is not None:
        tool.set_is_create_autoposing(create_autoposing)
    if axis_after_qrt is not None:
        tool.set_axis_after_qrt(axis_after_qrt)
    return {'mirror_plane': tool.get_character_mirror_plane(),
            'create_autoposing': tool.get_is_create_autoposing()}


def _quick_data(path, content):
    if (path is None) == (content is None):
        raise ValueError('Supply exactly one of path or content')
    if path is not None:
        content = Path(path).expanduser().read_text(encoding='utf-8-sig')
    data = content if isinstance(content, dict) else json.loads(content)
    if not isinstance(data, dict) or not isinstance(data.get('Document'), list):
        raise ValueError('Expected Quick Rig Document, not RigBuilder Units')
    try:
        rows = [row for group in data['Document'] for section in group['Sections']
                for row in section['Names']]
    except (TypeError, KeyError) as exc:
        raise ValueError('Invalid Quick Rig sections') from exc
    if not rows or any(not isinstance(r, dict) or not isinstance(r.get('Joint path', []), list)
                       or not all(isinstance(s, str) and s for s in
                                  [r.get('Bone name'), r.get('Joint name'), *r.get('Joint path', [])])
                       for r in rows):
        raise ValueError('Expected nonempty Quick Rig bone and joint assignments')
    return json.dumps(data, allow_nan=False), rows


def _match_rows(rows, ds, objects=None):
    if objects is None:
        objects = Skeleton.objects(limit=len(ds.model_viewer().get_objects()) or 1, scene=ds)['items']
    by_id = {o['id']: o for o in objects}
    paths = []
    for obj in objects:
        if 'Joint' not in obj['behaviours']:
            continue
        names = []
        while obj is not None:
            names.append(obj['name'])
            obj = by_id.get(obj['parent'])
        paths.append(names[::-1])
    missing, ambiguous = [], []
    for row in rows:
        target = [*row.get('Joint path', []), row['Joint name']]
        count = sum(p[-len(target):] == target for p in paths)
        if count != 1:
            (missing if not count else ambiguous).append('/'.join(target))
    return {'total': len(rows), 'matched': len(rows) - len(missing) - len(ambiguous),
            'missing': missing, 'ambiguous': ambiguous}


def match_template(path=None, content=None, scene=None):
    """Read-only Quick Rig check: unique joint name and parent path suffix per slot."""
    _, rows = _quick_data(path, content)
    return _match_rows(rows, _core.domain_scene(scene))


def infer_template(overrides=None, scene=None):
    """Choose a matching installed rig, else infer 21 biped slots by alias and hierarchy."""
    from . import _mapping
    return _mapping.infer(_core.domain_scene(scene), overrides)


def _hinge_warning(dialog):
    import re
    if not dialog or dialog[1] != ['Continue','Cancel']:
        return False
    lines = dialog[0].strip().splitlines()
    pattern = r'Hinge (?:calf|forearm)_[lr] might be bent backwards\. This could cause autoposing issues\.'
    return len(lines)>1 and lines[-1]=='Proceed?' and all(re.fullmatch(pattern,s) for s in lines[:-1])


def auto_rig(path=None, content=None, overrides=None, allow_hinge_warnings=False, create_autoposing=None):
    """Build an unrigged character; explicit opt-in only for known hinge warnings."""
    from . import _host
    if not isinstance(allow_hinge_warnings,bool):
        raise ValueError('Expected boolean allow_hinge_warnings')
    if create_autoposing is not None and not isinstance(create_autoposing,bool):
        raise ValueError('Expected boolean create_autoposing')
    before = status()
    if before['rig_mode'] or before['rigs'] or not before['joint_count'] or _host.dialog():
        raise ValueError('Requires an unrigged active skeleton with no pending dialog')
    source = 'explicit'
    if path is None and content is None:
        guess = infer_template(overrides)
        if not guess['ready']:
            raise ValueError('Unresolved biped slots; inspect Rigging.infer_template()')
        content, source = guess['template'], guess['source']
    elif overrides:
        raise ValueError('Use overrides only with inferred templates')
    encoded, rows = _quick_data(path,content)
    match = match_template(content=encoded)
    if match['matched']!=len(rows):
        raise ValueError('Quick Rig joint path mismatch: '+str(match))
    enter()
    create_from_template(content=encoded)
    dialog = _host.dialog()
    if dialog:
        if not allow_hinge_warnings or not _hinge_warning(dialog):
            return dict(status='blocked',dialog=dialog,source=source,rig_mode=True)
        _host.respond(dialog,'Continue')
    count = status()['prototype_count']
    if count < 1 or _host.dialog():
        raise RuntimeError('No confirmed prototypes; inspect active rig mode before proceeding')
    if create_autoposing is not None:
        configure(create_autoposing=create_autoposing)
    observed = finish()
    if len(observed['rigs'])!=1 or observed['joint_count']!=before['joint_count']:
        raise RuntimeError('Final rig or joint count mismatch')
    return dict(status='completed',source=source,prototypes=count,matched=len(rows),
                warning=dialog[0] if dialog else None,observed=observed)


def load_template(path=None, content=None, scene=None):
    """Load Quick Rig assignments into the editor; use match_template to check paths."""
    encoded, _ = _quick_data(path, content)
    _window(scene).load_template_by_content(encoded)
    return {'status': 'dispatched', 'operation': 'load_quick_rig_template'}


def template(scene=None):
    """Read current Quick Rig template as JSON if available, otherwise raw text."""
    content = _window(scene).get_template_from_qrt()
    try:
        return json.loads(content)
    except (ValueError, TypeError):
        return content


def save_template(path, overwrite=False, scene=None):
    """Write the current Quick Rig template to disk."""
    content = _window(scene).get_template_from_qrt()
    target = Path(path).expanduser().resolve()
    with target.open('w' if overwrite else 'x', encoding='utf-8') as stream:
        stream.write(content)
    return {'path': str(target)}


def _quadruped(ds, encoded):
    """Route Trunk templates through the bundled quadruped generator, not the biped window."""
    from prototypes.qrt_prototypes.create import create_quadruped_rig
    from .Pose import _vector
    api = _core.csc()
    data = json.loads(encoded)
    fields = {'Trunk':'trunk', 'Left fore paw':'left_fore_paw', 'Right fore paw':'right_fore_paw',
              'Left hind paw':'left_hind_paw', 'Right hind paw':'right_hind_paw'}
    q = api.rig.QrtData()
    quad = api.rig.QuadrupedBoneProperty()
    mv = ds.model_viewer()
    joints = _core.tool('RiggingModeTool',editor=True).get_joints_data()
    paths = [(oid,api.model.PathName.get_path_name(oid,mv)) for oid in joints]
    for group in data['Document']:
        sections = []
        for section in group['Sections']:
            props = []
            for row in section['Names']:
                candidates = [(oid,p) for oid,p in paths if mv.get_object_name(oid)==row['Joint name']]
                if len(candidates)!=1:
                    raise ValueError('Missing or ambiguous quadruped joint: '+row['Joint name'])
                prop = api.rig.BoneProperty()
                prop.bone_name = row['Bone name']
                prop.object_id, prop.joint_path_name = candidates[0]
                props.append(prop)
            sections.append(props)
        setattr(quad,fields[group['Title']],sections)
    q.quadruped = [quad]
    settings = data.get('Settings',{})
    q.is_create_layers = settings.get('Is create layers',True)
    q.is_align_pelvis = settings.get('Is align pelvis',True)
    q.is_replace_existing = False
    q.is_spline_ik = False
    q.hinge_leg_direction = q.hinge_arm_direction = 0
    create_quadruped_rig(ds,q,10.,10.,_vector([0,.5,0]),encoded)


def create_from_template(path=None, content=None, scene=None):
    """Dispatch Quick Rig creation in rig mode after checking all assignments.

    Resolve any native warnings and check prototype_count before finish().
    """
    encoded, rows = _quick_data(path, content)
    ds = _core.domain_scene(scene)
    _require_active(ds)
    if len(ds.behaviour_viewer().get_behaviours('AnimationInfo')) != 1:
        raise ValueError('Quick Rig requires rig mode; call Rigging.enter() first')
    check = _match_rows(rows, ds)
    if check['matched'] != check['total']:
        raise ValueError('Quick Rig joint path mismatch: %s' % check)
    if json.loads(encoded)['Document'][0].get('Title') == 'Trunk':
        _quadruped(ds,encoded)
    else:
        _window(scene).create_from_qrt_by_content(encoded)
    return {'status': 'dispatched', 'operation': 'create_from_quick_rig_template',
            'match': check, 'may_require_ui': True, 'observed': status(ds)}


def open_quick_rigging(scene=None):
    """Show the native Quick Rigging editor."""
    _window(scene).open_quick_rigging_tool()
    return {'status': 'dispatched'}


def enter(rig=None, point_color=(0, .5, 0), scene=None):
    """Enter rig mode for an explicit rig, or the sole rig/skeleton in scene."""
    from rig_mode import on
    from rig_mode.camera_context import Camera_context
    from .Pose import _vector
    ds = _core.domain_scene(scene)
    if status(ds)['rig_mode']:
        return status(ds)
    _require_active(ds)
    if _core.csc().additive_layers.get_manager(ds).get_stacked_layers_count() > 0:
        raise ValueError('Merge additive layers before entering rig mode')
    rig_ids = [ds.behaviour_viewer().get_behaviour_owner(b) for b in ds.behaviour_viewer().get_behaviours('RigInfo')]
    if rig is None and len(rig_ids) > 1:
        raise ValueError('Multiple rigs found; provide an explicit rig object')
    rig_id = Skeleton.resolve(rig, ds) if rig is not None else (rig_ids[0] if rig_ids else None)
    if rig_id is not None and rig_id not in rig_ids:
        raise ValueError('Object does not own RigInfo')
    color = _vector(point_color)
    undo, redo = Camera_context(), Camera_context()

    def modify(model, update, su, session):
        on.on(model, update, su, session, color, sel_rig_info=rig_id, undo_context=undo, redo_context=redo)
    _core.edit('Enter rig mode', modify, ds, session=True)
    result = status(ds)
    if not result['rig_mode']:
        raise RuntimeError('Rig mode did not activate; inspect Cascadeur event log')
    return result


def finish(functions_enabled=True, change_view_mode=False, scene=None):
    """Generate the finished rig and leave rig mode in one checked edit."""
    from rig_mode import off
    from rig_mode.camera_context import Camera_context
    ds = _core.domain_scene(scene)
    _require_active(ds)
    if not status(ds)['rig_mode']:
        raise ValueError('Scene is not in rig mode')
    if not isinstance(functions_enabled, bool) or not isinstance(change_view_mode, bool):
        raise ValueError('Boolean options required')
    undo, redo = Camera_context(), Camera_context()
    _core.edit('Finish rig', lambda m, u, su, sess: off.off(
        ds, m, u, su, sess, functions_enabled, change_view_mode, undo, redo), ds, session=True)
    result = status(ds)
    if result['rig_mode']:
        raise RuntimeError('Rig mode is still active after finishing; inspect event log')
    return result


def add_elements(joint_pairs, options=None, allow_warnings=False, scene=None):
    """Build prototype elements from explicit [[start_joint,end_joint_or_null]].

    options are exact csc.rig.AddElementData field names. Uses the installed
    rig algorithm inside a checked transaction and returns created object IDs.
    """
    import pycsc
    from prototypes.add_rig_elements_actions.actions import wrap_joint_pairs
    from prototypes.rigs.rig_tool import RigToolDefinition
    from .Pose import _vector
    ds = _core.domain_scene(scene)
    _require_active(ds)
    pairs = []
    bv = ds.behaviour_viewer()
    for start, end in joint_pairs:
        first = Skeleton.resolve(start, ds)
        last = _core.csc().model.ObjectId.null() if end is None else Skeleton.resolve(end, ds)
        for obj in (first, last):
            if not obj.is_null() and bv.get_behaviour_by_name(obj, 'Joint').is_null():
                raise ValueError('Rig element endpoints must be joints')
        pairs.append((first, last))
    if not pairs:
        raise ValueError('No joint pairs supplied')
    fields = {'only_box_controller', 'is_multiple', 'box_multiplier', 'axis_point_controller',
              'use_global_axis', 'orthogonal_with_parent', 'offset_point_controller',
              'joint_size_without_child', 'point_color'}
    unknown = set(options or {}) - fields
    if unknown:
        raise ValueError('Unknown AddElementData options: %s' % sorted(unknown))
    data = _core.csc().rig.AddElementData()
    for key, val in (options or {}).items():
        setattr(data, key, _vector(val) if key == 'point_color' else val)

    def modify(model, update, su, session):
        wrapped = pycsc.wrap(ds)
        wrapped.set_modifiers(model, update, su, session)
        try:
            rig_tool = RigToolDefinition(wrap_joint_pairs(wrapped, pairs), data, wrapped)
            rig_tool.pre_process()
            errors = rig_tool.get_preprocess_errors()
            warnings = rig_tool.get_preprocess_warnings()
            if errors:
                raise RuntimeError('Rig preflight errors: %s' % errors)
            if warnings and not allow_warnings:
                raise ValueError('Rig preflight warnings (allow_warnings=True to proceed): %s' % warnings)
            if not rig_tool.process():
                raise RuntimeError('Rig element generation reported failure')
            rig_tool.post_process()
            su.generate_update()
            su.run_update(set(), ds.get_current_frame())
            return [str(obj.handle) for obj in rig_tool.get_new_rig_elements()]
        finally:
            wrapped.clear_modifiers()
    return {'created': _core.edit('Add rig elements', modify, ds, session=True)}


def build_from_json(path=None, data=None, allow_warnings=False, scene=None):
    """Build a final rig using the installed RigBuilder JSON schema.

    Requires an unrigged skeleton matching the JSON's joint paths. This is the
    full rig format, distinct from the Quick Rig assignment template. Warnings
    returned here are preflight warnings; inspect host messages for native logs.
    """
    import copy
    import pycsc
    from rigging.rig import RigBuilder
    from rig_mode import on, off
    from rig_gen.rig_context_gen.json_reading import convert_json_to_units
    from prototypes.json_actions.json_import import generate_proto_from_context
    if (path is None) == (data is None):
        raise ValueError('Supply exactly one of path or data')
    if path is not None:
        data = json.loads(Path(path).expanduser().read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError('Rig JSON root must be an object')
    ds = _core.domain_scene(scene)
    _require_active(ds)
    state = status(ds)
    if state['rig_mode'] or state['rigs']:
        raise ValueError('build_from_json requires an unrigged scene; use enter/finish for existing rigs')
    if not state['joint_count'] or not isinstance(data.get('Units'), list) or not data['Units']:
        raise ValueError('A skeleton and non-empty rig Units are required')
    encoded = json.dumps(data, allow_nan=False)

    def modify(model, update, su, session):
        wrapped = pycsc.wrap(ds)
        wrapped.set_modifiers(model, update, su, session)
        try:
            on.on(model, update, su, session, [0, .5, 0])
            builder = RigBuilder.from_json_str(encoded, wrapped)
            builder.scene = wrapped
            builder.reset_logs()
            builder.pre_build(wrapped)
            warnings, errors = builder.get_warnings_and_errors()
            if errors:
                raise RuntimeError('Rig preflight errors: %s' % errors)
            if warnings and not allow_warnings:
                raise ValueError('Rig preflight warnings (allow_warnings=True to proceed): %s' % warnings)
            context = convert_json_to_units(copy.deepcopy(data), ds.model_viewer())
            generate_proto_from_context(wrapped, context, [0, 0, .5], True)
            off.off(ds, model, update, su, session, True)
            bv = ds.behaviour_viewer()
            if bv.get_behaviours('AnimationInfo') or not bv.get_behaviours('RigInfo'):
                raise RuntimeError('Rig generation did not finish; inspect Cascadeur messages')
            return {'warnings': warnings}
        finally:
            wrapped.clear_modifiers()
    result = _core.edit('Build rig from JSON', modify, ds, session=True)
    result['observed'] = status(ds)
    return result


def _rig_delta(before,after):
    def changes(a,b):
        return {k:sorted(diff) for k in a if (diff:=set(a[k])-set(b.get(k,[])))}
    return dict(lost=changes(before,after),added=changes(after,before))


def _inventory(ds):
    rows = Skeleton.hierarchy(scene=ds)['objects']
    groups = {}
    for row in rows:
        for kind in row['behaviours']:
            groups.setdefault(kind,[]).append(row['id'])
    return rows,{k:sorted(set(v)) for k,v in groups.items()}


def _external(ds,targets):
    bv = ds.behaviour_viewer()
    links = []
    for obj in ds.model_viewer().get_objects():
        if obj in targets:
            continue
        for bh in bv.get_behaviours(obj):
            for field in bv.get_behaviour_property_names(bh):
                kind = bv.get_property_type(bh,field).name
                if kind=='ObjectType':
                    refs = [bv.get_behaviour_object(bh,field)]
                elif kind=='ObjectRangeType':
                    refs = bv.get_behaviour_objects_range(bh,field)
                elif kind in ('BehaviourType','BehaviourRangeType'):
                    items = ([bv.get_behaviour_reference(bh,field)] if kind=='BehaviourType'
                             else bv.get_behaviour_reference_range(bh,field))
                    refs = [bv.get_behaviour_owner(j) for j in items if not j.is_null()]
                else:
                    continue
                if targets.intersection(refs):
                    links.append(dict(owner=str(obj),field=bv.get_behaviour_name(bh)+'.'+field))
    return links


def _rig_set(ds,rig):
    from scripts.rig_info.remove import get_rig_objects_by_obj_id
    from rig_mode.related_objects import get_rig_info_related_objects
    bv = ds.behaviour_viewer()
    rigs = [bv.get_behaviour_owner(i) for i in bv.get_behaviours('RigInfo')]
    if rig is None and len(rigs)!=1:
        raise ValueError('Choose an explicit RigInfo object')
    obj = rigs[0] if rig is None else Skeleton.resolve(rig,ds)
    if obj not in rigs:
        raise ValueError('Expected a RigInfo owner')
    bh = bv.get_behaviour_by_name(obj,'RigInfo')
    owned = get_rig_objects_by_obj_id(bv,obj)
    owned.update(get_rig_info_related_objects(ds,[obj]))
    return obj,bh,owned


def removal_plan(rig=None,scene=None):
    """Inspect rig ownership, links to surviving objects and unsafe deletion conditions without editing."""
    from . import Timeline,AutoPhysics,_host
    ds = _core.domain_scene(scene)
    _require_active(ds)
    obj,bh,owned = _rig_set(ds,rig)
    bv,lv = ds.behaviour_viewer(),ds.layers_viewer()
    rows,groups = _inventory(ds)
    ids = set(map(str,owned))
    members = {k:sorted(ids.intersection(v)) for k,v in groups.items() if ids.intersection(v)}
    joints = sorted(map(str,bv.get_behaviour_objects_range(bh,'related_joints')))
    reasons = []
    if len(groups.get('RigInfo',[]))!=1 or status(ds)['rig_mode']:
        reasons.append('Requires one finished rig')
    if not joints or set(joints)!=set(groups.get('Joint',[])):
        reasons.append('Missing or unrelated joints')
    if members.keys() & {'Joint','MeshObject','Camera'}:
        reasons.append('Rig owns protected skeleton, mesh or camera objects')
    if not ids<={r['id'] for r in rows}:
        reasons.append('Dangling rig members')
    if _core.csc().additive_layers.get_manager(ds).get_stacked_layers_count():
        reasons.append('Additive animation layers present')
    if _host.dialog() or AutoPhysics.enabled() or Timeline.playback()['playing']:
        reasons.append('Close dialogs, pause and disable physics')
    viewer = _core.csc().layers.CyclesViewer
    last = ds.data_viewer().get_animation_size()-1
    if any(lv.layer(i).is_locked or viewer(lv.layer(i)).any_cycles_exist_in_frames(0,last)
           for i in lv.all_layer_ids()):
        reasons.append('Locked or cyclic tracks')
    external = _external(ds,owned)
    if external:
        reasons.append('Surviving objects depend on rig members')
    proto = bv.get_behaviour_string(bh,'proto_json')
    try:
        units = json.loads(proto).get('Units')
    except (TypeError,ValueError,AttributeError):
        units = None
    if not isinstance(units,list) or not units:
        reasons.append('Missing rebuildable rig definition')
    if not reasons:
        try:
            _control_channels(ds)
        except ValueError as exc:
            reasons.append(str(exc))
    return dict(rig=str(obj),ready=not reasons,blockers=reasons,external=external,
                members=sorted(ids),counts={k:len(v) for k,v in members.items()},
                related_joints=joints,frames=last+1,mesh_count=len(groups.get('MeshObject',[])))


def _capture_skeleton(ds):
    from . import Pose,Keyframe
    import math
    rows,groups = _inventory(ds)
    protected = set(groups.get('Joint',[])+groups.get('MeshObject',[]))
    topology = {x['id']:[x['name'],x['parent']] for x in rows if x['id'] in protected}
    frames = ds.data_viewer().get_animation_size()
    samples = {}
    for j in ds.behaviour_viewer().get_behaviours('Joint'):
        obj = ds.behaviour_viewer().get_behaviour_owner(j)
        channels = {}
        for k in ('global_position','global_rotation','local_position','local_rotation','local_scale'):
            try:
                d = Pose._data_id(ds,obj,'Transform',k)
            except Pose._Unbound:
                if k.startswith('global'):
                    raise
                continue
            vals = []
            for f in range(frames):
                v = Pose._read_value(ds,d,f)
                row = Pose._quaternion(v) if k.endswith('rotation') else list(map(float,v))
                if not all(map(math.isfinite,row)):
                    raise ValueError('Nonfinite skeleton transform')
                vals.append(row)
            channels[k] = vals
        samples[str(obj)] = channels
    return dict(topology=topology,frames=frames,samples=samples,groups=groups,
                objects=sorted(x['id'] for x in rows),
                keys={x['layer_id']:x['frames'] for x in Keyframe.list_keys(scene=ds)})


def _verify_skeleton(before,after,tolerance):
    from . import Pose
    import math
    if type(tolerance) not in (float,int) or not math.isfinite(tolerance) or tolerance<0:
        raise ValueError('Choose a finite nonnegative tolerance')
    same = (before['topology']==after['topology'] and before['frames']==after['frames'] and
            before['samples'].keys()==after['samples'].keys() and
            all(before['groups'].get(k)==after['groups'].get(k) for k in ('Joint','MeshObject')))
    errors = {}
    checked = 0
    if same:
        for obj,channels in before['samples'].items():
            other = after['samples'][obj]
            if channels.keys()!=other.keys():
                same = False
                break
            for key,rows in channels.items():
                if len(rows)!=len(other[key]) or len(rows)!=before['frames']:
                    raise ValueError('Incomplete comparison samples')
                checked += len(rows)
                errors[key] = max(errors.get(key,0),max(Pose._distance(key,a,b)
                                  for a,b in zip(rows,other[key])))
    layout = before['keys']==after['keys']
    return dict(topology=same,frames=after['frames'],joints=len(after['samples']),checked=checked,
                layout_unchanged=layout,maximum=errors,tolerance=tolerance,
                matched=bool(same and layout and checked and max(errors.values())<=tolerance))


def _control_channels(ds):
    from . import Pose
    _,channels = Pose._character(ds,None)
    mv,bv = ds.model_viewer(),ds.behaviour_viewer()
    result = {}
    for obj,props in channels.items():
        role = next((k for k in ('Joint','Point','RigidBody','CenterOfMass')
                     if not bv.get_behaviour_by_name(obj,k).is_null()),mv.get_object_type_name(obj))
        key = json.dumps([role,mv.get_object_name(obj)],ensure_ascii=False)
        if key in result:
            raise ValueError('Ambiguous rig transform '+key)
        result[key] = props
    return result


def _control_samples(ds,baseline):
    from . import Pose
    controls = {}
    for name,props in _control_channels(ds).items():
        if json.loads(name)[0]=='Joint':
            continue
        channels = controls[name] = {}
        for k,d in props.items():
            rows = []
            for f in range(baseline['frames']):
                value = Pose._read_value(ds,d,f)
                rows.append(Pose._quaternion(value) if k.endswith('rotation') else value.tolist())
            channels[k] = rows
    return controls


def _refine_limbs(ds,targets,old,baseline,drivers,editor,su,f,tolerance):
    """Minimize straight-limb IK rounding error using small endpoint displacements."""
    import math
    from . import Pose
    joint_names = {i:json.dumps(['Joint',baseline['topology'][i][0]],ensure_ascii=False)
                   for i in baseline['samples']}
    def errors():
        return {i:Pose._distance('rotation',old[n]['local_rotation'][f],
                Pose._quaternion(Pose._read_value(ds,targets[n]['local_rotation'],f)))
                for i,n in joint_names.items() if 'local_rotation' in targets[n]}
    initial = errors()
    corrections = {}
    for obj in sorted(initial,key=initial.get,reverse=True):
        err = errors()[obj] if initial[obj]>tolerance else initial[obj]
        if err<=tolerance or err>1.:
            continue
        origin = baseline['samples'][obj]['global_position'][f]
        child = [i for i in joint_names if baseline['topology'][i][1]==obj]
        if not child:
            continue
        tip = max((baseline['samples'][i]['global_position'][f] for i in child),
                  key=lambda x:math.dist(x,origin))
        length = math.dist(origin,tip)
        if length<.1 or not any(math.dist(origin,old[n]['global_position'][f])<.002
                                for n,p in targets.items() if p.get('global_position') in drivers):
            continue
        points = [n for n,p in targets.items() if p.get('global_position') in drivers and
                  math.dist(old[n]['global_position'][f],tip)<.002]
        if len(points)!=1 or points[0] in corrections:
            continue
        name = points[0]
        d = targets[name]['global_position']
        base = Pose._vector(old[name]['global_position'][f])
        direction = Pose._vector([(y-x)/length for x,y in zip(tip,origin)])
        def apply(value):
            for point,props in targets.items():
                data = props.get('global_position')
                if data in drivers:
                    original = corrections.get(point,Pose._vector(old[point]['global_position'][f]))
                    editor.set_data_value(data,f,value if data==d else original)
            su.run_update(drivers,f)
        best = base
        def score():
            e = errors()
            return (sum(x>tolerance for x in e.values()),max(e.values()),e[obj])
        best_score = score()
        directions = [direction]+[Pose._vector(x) for x in ((1,0,0),(0,1,0),(0,0,1))]
        for axis,i in ((v,i) for v in directions for i in (1,-1,2,-2,3,-3,4,-4,6,-6)):
            trial = base+axis*min(tolerance*.01,.00001)*i
            apply(trial)
            cost = score()
            if cost<best_score:
                best,best_score = trial,cost
                if cost[2]<tolerance*.6:
                    break
        apply(best)
        if math.dist(base,best)>0:
            corrections[name] = best
    return len(corrections)


def _restore_samples(ds,baseline,tolerance=.01):
    from . import Pose
    frames = baseline['frames']
    old = baseline['controls'].copy()
    for obj,channels in baseline['samples'].items():
        key = json.dumps(['Joint',baseline['topology'][obj][0]],ensure_ascii=False)
        old[key] = channels
    targets = _control_channels(ds)
    if set(old)!=set(targets) or any(old[n].keys()!=targets[n].keys() for n in old):
        return dict(status='incompatible_controls',missing=sorted(set(old)-set(targets)),
                    added=sorted(set(targets)-set(old)))
    writes,drivers = {},set()
    for name,channels in targets.items():
        for k,d in channels.items():
            rows = old[name][k]
            if len(rows)!=frames:
                raise ValueError('Incomplete animation')
            if Pose._is_static(ds,d):
                continue
            if d in writes and writes[d][0]!=rows:
                raise ValueError('Conflicting shared transform channels')
            for row in rows:
                Pose._components(k,row)
            writes[d] = (rows,Pose._rotation if k.endswith('rotation') else Pose._vector)
            if k=='global_position' and json.loads(name)[0]=='Point':
                drivers.add(d)
    if not drivers:
        return dict(status='missing_drivers')
    adjusted = []
    def edit(model,update,su):
        de = model.data_editor()
        for f in range(frames):
            for d,(rows,encode) in writes.items():
                de.set_data_value(d,f,encode(rows[f]))
            su.run_update(drivers,f)
    _core.edit('Restore rebuilt character animation',edit,ds)
    # Native interpolation may also update adjacent nonkeys at transaction commit.
    for _ in range(2):
        pending = []
        for f in range(frames):
            for name,ch in targets.items():
                if 'local_rotation' in ch and json.loads(name)[0]=='Joint':
                    actual = Pose._quaternion(Pose._read_value(ds,ch['local_rotation'],f))
                    if Pose._distance('rotation',old[name]['local_rotation'][f],actual)>tolerance:
                        pending.append(f)
                        break
        if not pending:
            break
        def refine(model,update,su):
            for f in pending:
                if _refine_limbs(ds,targets,old,baseline,drivers,model.data_editor(),su,f,tolerance):
                    adjusted.append(f)
        _core.edit('Refine limb endpoints',refine,ds)
    return dict(status='written',frames=frames,drivers=len(drivers),channels=len(writes),
                adjusted_frames=adjusted)


def _prepare_rig_edit(backup_path,rig,tolerance):
    import shutil
    from . import Scene
    ds = _core.domain_scene()
    plan = removal_plan(rig)
    if not plan['ready']:
        raise ValueError('Rig edit blocked: '+str(plan['blockers']))
    before = _capture_skeleton(ds)
    _verify_skeleton(before,before,tolerance)
    before['survivors'] = sorted(set(before['objects'])-set(plan['members']))
    before['controls'] = _control_samples(ds,before)
    backup = Path(backup_path).expanduser().resolve()
    work = backup.with_suffix('.working.casc')
    file = backup.with_suffix('.rig.json')
    if backup.suffix.lower()!='.casc' or any(p.exists() for p in (backup,work,file)):
        raise ValueError('Provide an unused .casc backup path and unused .working.casc and .rig.json siblings')
    obj,bh,owned = _rig_set(ds,plan['rig'])
    data = json.loads(ds.behaviour_viewer().get_behaviour_string(bh,'proto_json'))
    saved = Scene.save_as(work)
    if Path(Scene.info()['path']).resolve()!=work:
        raise _core.CascadeurError('Working scene path not confirmed')
    with work.open('rb') as src,backup.open('xb') as dst:
        shutil.copyfileobj(src,dst)
    if backup.stat().st_size!=saved['bytes']:
        raise _core.CascadeurError('Incomplete backup')
    with file.open('x',encoding='utf8') as out:
        json.dump(dict(format='CascadeurTools.Rig.1',prototype=data,plan=plan,baseline=before),
                  out,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    result = dict(backup=str(backup),working=str(work),definition=str(file))
    Scene.clear_selection()
    return ds,plan,before,result


def remove_rig(backup_path,rig=None,tolerance=.01):
    """Back up to new files, remove only the audited rig on a working copy and verify all joint frames."""
    from scripts.rig_info.remove import delete_rig_infos
    ds,plan,before,result = _prepare_rig_edit(backup_path,rig,tolerance)
    obj,bh,owned = _rig_set(ds,plan['rig'])
    if set(map(str,owned))!=set(plan['members']):
        raise _core.CascadeurError('Ownership changed during backup')
    def remove(model,update,su):
        delete_rig_infos(ds,[obj],model,ds.behaviour_viewer())
        su.generate_update()
        su.run_update(set(),ds.get_current_frame())
    _core.edit('Remove audited rig',remove,ds)
    after = _capture_skeleton(ds)
    audit = _verify_skeleton(before,after,tolerance)
    delta = _rig_delta(before['groups'],after['groups'])
    survivors = set(before['objects'])-set(plan['members'])
    residual = set(plan['members']) & set(after['objects'])
    expected = {k:sorted(set(v)&survivors) for k,v in before['groups'].items() if set(v)&survivors}
    unexpected = _rig_delta(expected,after['groups'])
    exact = (survivors==set(after['objects']) and not unexpected['added'] and not unexpected['lost'])
    return dict(result,status='removed' if exact and audit['matched'] else 'review',
                expected_objects=len(plan['members']),residual=sorted(residual),unexpected=unexpected,
                lost_survivors=sorted(survivors-set(after['objects'])),
                removed={k:len(v) for k,v in delta['lost'].items()},audit=audit)


def _rebuild_check(ds,baseline,tolerance,repair=False):
    after = _capture_skeleton(ds)
    audit = _verify_skeleton(baseline,after,tolerance)
    kinds = ('RigInfo','Point','RigidBody','CenterOfMass','EdgeView','AngleConstraints',
             'AutoPosingLink','Constraint','ConnectionPointTwoBody','RigAdditionalInfo')
    counts = {k:[len(s['groups'].get(k,[])) for s in (baseline,after)] for k in kinds}
    ok = all(x==y for x,y in counts.values()) and not status()['rig_mode']
    old_survivors = set(baseline.get('survivors',[]))
    if old_survivors:
        ok = ok and old_survivors.issubset(after['objects']) and len(after['objects'])==len(baseline['objects'])
    result = dict(counts=counts)
    if ok and audit['topology'] and audit['layout_unchanged'] and 'controls' in baseline:
        if repair:
            result['before_restore'] = audit
            result['restore'] = _restore_samples(ds,baseline,tolerance)
            audit = _verify_skeleton(baseline,_capture_skeleton(ds),tolerance)
        from . import Pose
        observed = _control_samples(ds,baseline)
        expected = baseline['controls']
        compatible = observed.keys()==expected.keys() and all(observed[n].keys()==expected[n].keys() for n in expected)
        errors = {}
        if compatible:
            for n,props in expected.items():
                for k,rows in props.items():
                    errors[k] = max(errors.get(k,0),max(Pose._distance(k,a,b)
                                    for a,b in zip(rows,observed[n][k])))
        result['control_maximum'] = errors
        ok = compatible and bool(errors) and max(errors.values())<=tolerance
    else:
        ok = False
    return dict(result,status='rebuilt' if ok and audit['matched'] else 'review',audit=audit)


def rebuild_rig(backup_path,rig=None,tolerance=.01):
    """Regenerate one existing rig through native rig mode, preserving an independent pre-edit backup."""
    ds,plan,before,result = _prepare_rig_edit(backup_path,rig,tolerance)
    entered = enter(plan['rig'])
    if not entered['prototype_count']:
        raise _core.CascadeurError('No editable rig elements. Inspect the working copy and backup.')
    finish()
    return dict(result,prototypes=entered['prototype_count'],**_rebuild_check(ds,before,tolerance,True))


def restore_rig(definition,allow_warnings=False,tolerance=.01,verify_only=False):
    """Restore a trusted .rig.json on its matching unrigged copy, or verify a rebuilt copy."""
    data = json.loads(Path(definition).read_text(encoding='utf8'))
    if data.get('format')!='CascadeurTools.Rig.1' or type(verify_only)!=bool or type(allow_warnings)!=bool:
        raise ValueError('Expected a saved rig definition and boolean options')
    ds = _core.domain_scene()
    before = data['baseline']
    before['survivors'] = sorted(set(before['objects'])-set(data['plan']['members']))
    if verify_only:
        return _rebuild_check(ds,before,tolerance)
    from . import Timeline,AutoPhysics,_host
    if (status()['rig_mode'] or status()['rigs'] or _host.dialog() or AutoPhysics.enabled()
            or Timeline.playback()['playing'] or _core.csc().additive_layers.get_manager(ds).get_stacked_layers_count()):
        raise ValueError('Need a stopped, unrigged scene without additive layers or dialogs')
    lv = ds.layers_viewer()
    viewer = _core.csc().layers.CyclesViewer
    last = ds.data_viewer().get_animation_size()-1
    if any(lv.layer(i).is_locked or viewer(lv.layer(i)).any_cycles_exist_in_frames(0,last)
           for i in lv.all_layer_ids()):
        raise ValueError('Unlock tracks and remove cycles before rig restoration')
    now = _capture_skeleton(ds)
    survivors = set(before['objects'])-set(data['plan']['members'])
    if set(now['objects'])!=survivors or not _verify_skeleton(before,now,tolerance)['matched']:
        raise ValueError('Skeleton, key layout or animation differs from the saved definition')
    result = build_from_json(data=data['prototype'],allow_warnings=allow_warnings)
    return dict(warnings=result['warnings'],**_rebuild_check(ds,before,tolerance,True))
