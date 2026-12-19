"""自动物理、支撑点、物理动作及惯性张量工具。

Native API: csc.tools.AutoPhysicTool (note singular Physic).
Menu prefix: AutoPhysicsTool (note plural Physics).
Action identifiers: https://cascadeur.com/help/category/301.
"""
import json
import math
import re
from . import _core, _host, Pose, Skeleton, Keyframe, Timeline, Scene


def enabled():
    """Read the active scene's AutoPhysics toolbar switch (not solver completion)."""
    return _host.physics()


def set_enabled(value):
    """Set the visible switch idempotently, checking its observed state."""
    if not isinstance(value, bool):
        raise ValueError('Expected a boolean')
    before = enabled()
    if before != value:
        toggle()
    after = enabled()
    if after != value:
        raise _core.CascadeurError('Physics switch did not reach the requested state')
    return {'before': before, 'enabled': after}


def turn_off(scene=None):
    """Active scene: verify toolbar switch; background tabs use native editor only."""
    if scene is None or _core.domain_scene(scene) == _core.domain_scene():
        return {'status': 'called', 'operation': 'turn_off', **set_enabled(False)}
    _core.tool("AutoPhysicsTool", scene=scene, editor=True).turn_off()
    return {"status": "called", "operation": "turn_off"}


def clear_fulcrum_points(scene=None):
    """关闭支撑点可视化。逐帧排除支撑请用 set_fulcrum(...,'NotFulcrum')。"""
    _core.tool("AutoPhysicsTool", scene=scene, editor=True).turn_off_all_fulcrum_points()
    result = {"status": "called", "operation": "turn_off_all_fulcrum_points"}
    if scene is None or _core.domain_scene(scene)==_core.domain_scene():
        observed = state()
        result['visualizer_off'] = not (observed['all_fulcrums'] or observed['key_fulcrums'])
    return result


def toggle():
    """切换自动物理；优先用 set_enabled 设定明确目标。"""
    return _core.action("AutoPhysicsTool.Switch Auto Physics")


def snap():
    """请求应用物理结果；弹窗确认后回读。Only keys 也可能改变中间帧位置。"""
    result = _core.action("AutoPhysicsTool.Snap to Auto Physics")
    return {**result, "may_require_ui": True, "frame_choices": ["All Frames", "Only keys"]}


def apply(mode='all'):
    """Apply a ready physics preview ('all' or 'keys') without coordinate clicks."""
    if mode not in ('all', 'keys'):
        raise ValueError('Expected all or keys')
    if not enabled() or _host.dialog():
        raise _core.CascadeurError('Need active physics preview and no pending dialog')
    snap()
    expected = ['Which frames should AutoPhysics results be applied to?', ['All Frames','Only keys']]
    _host.respond(expected, expected[1][int(mode == 'keys')])
    return {'status':'dispatched', 'operation':'apply_physics', 'mode':mode}


def toggle_frozen():
    """切换自动物理冻结。"""
    return _core.action("AutoPhysicsTool.Switch Frozen Auto Physics")


def set_priority_frame():
    """将当前帧设为自动物理优先帧。"""
    return _core.action("AutoPhysicsTool.Set priority frame")


def show_fulcrum_points():
    """执行官方 Show all fucrum points（官方 ID 保留拼写）动作。"""
    return _core.action("AutoPhysicsTool.Show all fucrum points")


def ballistic(operation="add",*,solver=None,first=None,last=None,fixation=None,center=None,insert_keys=False):
    """Dispatch a native ballistic command or explicitly solve a fixed pose with solver='point_masses'."""
    if solver is not None:
        if (operation!='fix_rotation' or solver!='point_masses' or None in (first,last,fixation)
                or type(insert_keys)!=bool):
            raise ValueError('The point_masses solver requires fix_rotation, first, last and fixation')
        return dict(free_rotation(first,last,fixation,center,insert_keys),native_menu=False)
    if any(x is not None for x in (first,last,fixation,center)) or insert_keys is not False:
        raise ValueError('Set solver explicitly to use a frame range or fixation')
    actions = {"add": "Add ballistic trajectory", "fix_rotation": "Set fixation frame for free rotation",
               "snap_centers": "Snap centers of mass to selected trajectory",
               "snap_orientation": "Snap orientation to the ghosts of free rotation",
               "toggle_ghosts": "Switch ballistic ghosts"}
    if operation not in actions:
        raise ValueError(f"operation must be one of {list(actions)}")
    result=_core.action("BallisticTrajectoryTool." + actions[operation])
    if operation=='fix_rotation':
        return dict(result,fixation_verified=False)
    return result


def toggle_display(component):
    """切换自动物理显示：ghosts / fulcrum_points / trajectories。"""
    actions = {"ghosts": "Visible.AutoPhysics Ghosts",
               "fulcrum_points": "Visible.AutoPhysics Fulcrum Points",
               "trajectories": "Visible.AutoPhysics Trajectories Center Mass"}
    if component not in actions:
        raise ValueError(f"component must be one of {list(actions)}")
    return _core.action(actions[component])


def inertia_tensor(masses, positions, center):
    """使用原生质量/位置惯性张量计算；长度单位沿用场景单位。"""
    import math
    import numpy as np
    masses, positions = list(masses), list(positions)
    if not masses or len(masses) != len(positions):
        raise ValueError("masses and positions must have equal nonzero length")
    if any(isinstance(m, bool) or not isinstance(m, (int, float)) or m < 0 or not math.isfinite(m) for m in masses):
        raise ValueError("Masses must be finite non-negative numbers")
    if not 0 < sum(masses) <= float(np.finfo(np.float32).max):
        raise ValueError("Total mass must be positive and fit in a native float")
    xyz = np.asarray(positions, dtype=np.float32)
    origin = np.asarray(center, dtype=np.float32)
    if xyz.shape != (len(masses), 3) or origin.shape != (3,) or not np.isfinite(xyz).all() or not np.isfinite(origin).all():
        raise ValueError("positions must be Nx3 and center must be a finite 3-vector")
    api = _core.csc().physics
    return _core.jsonable(api.inertia_tensor([api.PosMass(float(m), p) for m, p in zip(masses, xyz)], origin))


def capabilities():
    """报告 native API 与菜单命令的区别。"""
    return {"native": ["turn_off", "clear_fulcrum_points", "inertia_tensor"],
            "actions": ["toggle", "snap", "toggle_frozen", "set_priority_frame", "ballistic"],
            "enabled_query_native": False, "completion_receipt_for_actions": False,
            "enabled_query_qml": True, "apply_modes": ["all", "keys"], "snap_may_require_ui": True,
            "verified_jobs":["physics","ragdoll"], "setting_groups":list(_GROUPS.values()),
            "point_behaviours":list(_POINT), "display":list(_DISPLAY),
            "support_model":"estimated_floor", "rotation_model":"orbital_point_masses"}


_GROUPS = {
    'Physics':'physics', 'AutoPhysics':'auto', 'Ragdoll':'ragdoll',
    'Physics corrector':'corrector','Physics corrector surface':'surface',
    'Physics corrector pin':'pin','Trajectory smoothness':'trajectory',
    'Compensation motion':'compensation','Separation of motion':'separation',
    'Secondary motion':'secondary','Collision penetration cleaning':'penetration',
    'Collision Penetration Cleaning':'cleaning','Fulcrum Motion Cleaning':'foot'}
_PANEL = """(function(){
 let model=viewModel.currentSceneView.sceneSettingsViewManager.commonSettingsModel.sourceModel;
 let result=[], write=WRITE, found=[];
 for(let i=0;i<model.rowCount();i++){
    let x=model.data(model.index(i,0),260);
    if(!x)continue;
    for(let j=0;j<x.rowCount();j++){
        let path=x.data(x.index(j,0),258),b=x.data(x.index(j,0),261);
        if(!b || !GROUPS.includes(path.split('/')[0]))continue;
        for(let l=0;l<b.count();l++){
            let u=b.getUnit(l);
            if(!u)continue;
            if(write){if(path===write[0] && l===write[1])found.push(u);continue;}
            let q=String(u.qml),a=u.extraData;
            if(/BoolImageButton/.test(q))continue;
            result.push([path,l,u.value,a&&a.MinMaxValue, /IntButton/.test(q)]);
        }
    }
 }
 if(write){
    if(found.length!==1)throw Error('Physics setting missing or ambiguous');
    let u=found[0];
    if(typeof write[2]==='boolean'||write[3])u.setValue(write[2]);
    else u.setFloatValue(write[2]);
    return JSON.stringify(u.value);
 }
 return JSON.stringify(result);
})()""".replace('GROUPS',json.dumps(list(_GROUPS)))


def _panel(write=None):
    return json.loads(_host._eval(_PANEL.replace('WRITE',json.dumps(write,allow_nan=False))))


def _schema():
    rows = {}
    for path,index,value,bounds,integer in _panel():
        group,field = path.split('/',1)
        # The current Indie backend does not solve object-object contacts.
        if 'kinematic collisions' in field.lower() or 'dynamic collisions' in field.lower():
            continue
        key = _GROUPS[group]+'.'+re.sub('[^a-z0-9]+','_',field.lower()).strip('_')
        if field=='Ghost offset':
            key += ('_enabled','_x','_y','_z')[index]
        if key in rows or type(value) not in (int,float,bool):
            raise _core.CapabilityError('Unexpected physics panel field '+key)
        kind = 'bool' if type(value)==bool else 'int' if integer else 'float'
        rows[key] = dict(path=path,index=index,value=value,type=kind,
                         bounds=[float(v) for v in bounds] if bounds else None)
    if 'physics.gravity' not in rows or 'auto.physics_alpha' not in rows:
        raise _core.CapabilityError('Active physics panel unavailable')
    return rows


def settings(group=None,details=False):
    """Read physics settings by group. details=True includes types, paths and limits."""
    if group is not None and group not in _GROUPS.values():
        raise ValueError('Choose a group from '+str(list(_GROUPS.values())))
    return {k:r if details else r['value'] for k,r in _schema().items()
            if group is None or k.startswith(group+'.')}


def _valid_setting(key,row,value):
    if row['type']=='bool':
        if type(value)!=bool:
            raise ValueError(key+' expects bool')
    elif (type(value) not in (int,float) or not abs(value)<=3.40282346e38
          or row['type']=='int' and not -2**31<=value<2**31
          or row['type']=='int' and type(value)!=int
          or row['bounds'] and not row['bounds'][0]<=value<=row['bounds'][1]):
        raise ValueError(key+' is outside the native limits or has the wrong type')


def _same(a,b):
    if type(a) in (float,int) and type(b) in (float,int):
        return math.isclose(a,b,rel_tol=2e-6,abs_tol=1e-6)
    return type(a)==type(b) and a==b


def configure(changes):
    """Prevalidate settings, write with readback and restore on failure. Pass result['before'] to undo."""
    if not isinstance(changes,dict) or not changes:
        raise ValueError('Provide nonempty settings from AutoPhysics.settings()')
    rows = _schema()
    for k,v in changes.items():
        if k not in rows:
            raise ValueError('Unknown or restricted setting '+str(k))
        _valid_setting(k,rows[k],v)
    # Writing an offset axis implicitly enables the offset. Restore the flag last.
    flag = 'physics.ghost_offset_enabled'
    changes = dict(changes)
    if any(k.startswith('physics.ghost_offset_') for k in changes):
        changes[flag] = changes.pop(flag,rows[flag]['value'])
    before = {k:rows[k]['value'] for k in changes}
    written = []
    def put(k,v):
        r = rows[k]
        value = _panel([r['path'],r['index'],v,r['type']=='int'])
        if not _same(value,v):
            raise _core.CascadeurError(f'{k} expected {v}, observed {value}')
    try:
        for k,v in changes.items():
            if not _same(v,before[k]) or k==flag:
                if k==flag and _same(settings('physics')[k],v):
                    continue
                written.append(k)
                put(k,v)
        after = settings()
        diff = {k:(v,after[k]) for k,v in changes.items() if not _same(after[k],v)}
        if diff:
            raise _core.CascadeurError('Settings changed during verification '+str(diff))
    except Exception as exc:
        failed = []
        for k in [k for k in reversed(written) if k!=flag]+([flag] if flag in before else []):
            try:
                put(k,before[k])
            except Exception:
                failed.append(k)
        if failed:
            raise _core.CascadeurError('Check settings '+str(failed)+' original '+str(before)) from exc
        raise
    return dict(before=before,observed={k:after[k] for k in changes},changed=written)


def state():
    """Read preview, freeze, fulcrum visualization, gravity per frame and Pro availability."""
    flags = json.loads(_host._component('AutoPhysics',"""JSON.stringify([
        toolManager.isAutoPhysicsEnabled,toolManager.isFrozenAutoPhysics,
        toolManager.isAllFulcrumPoints,toolManager.isOnlyKeyFulcrumPoints])"""))
    if any(type(v)!=bool for v in flags):
        raise _core.CapabilityError('Unexpected physics toolbar bindings')
    return dict(enabled=flags[0],frozen=flags[1],all_fulcrums=flags[2],key_fulcrums=flags[3],
                gravity_per_frame=_core.view_scene().gravity_per_frame(),
                pro_available=_core.app().is_pro_features_available())


def freeze(value=True):
    """Freeze or resume an active preview, idempotently."""
    prev = state()
    if type(value)!=bool or not prev['enabled']:
        raise ValueError('Enable physics first and supply bool')
    if prev['frozen']!=value:
        toggle_frozen()
    observed = state()
    if observed['frozen']!=value:
        raise _core.CascadeurError('Freeze state not confirmed')
    return observed


def visualize_fulcrums(value=True):
    """Set the independent all-fulcrum visualizer while physics is off."""
    prev = state()
    if type(value)!=bool or prev['enabled']:
        raise ValueError('Turn physics off before using the fulcrum visualizer')
    if prev['all_fulcrums']!=value:
        show_fulcrum_points()
    observed = state()
    if observed['all_fulcrums']!=value:
        raise _core.CascadeurError('Fulcrum visualizer not confirmed')
    return observed


_DISPLAY = dict(ghosts='AutoPhysics Ghosts',fulcrums='AutoPhysics Fulcrum Points',
                trajectories='AutoPhysics Trajectories Center Mass',ballistic='Ballistic Trajectories',
                centers='Centers of Mass',grounder='Centers of Mass Grounder',bodies='Rigid Bodies')


def display(component,visible=None,selectable=None):
    """Query or set visible/selectable for one component in the active viewport mode."""
    if component not in _DISPLAY or any(v is not None and type(v)!=bool for v in (visible,selectable)):
        raise ValueError('Use boolean options and one of '+str(list(_DISPLAY)))
    code = """(function(){
        let v=viewModel.currentSceneView.viewportManager.activeViewport,t=v.modesManager,k=NAME;
        let a=t.containsVisible(k),b=t.containsSelectable(k);
        if(!a || (SELECT!==null && !b))return null;
        if(VIS!==null)t.setVisible(v.mode,k,VIS);
        if(SELECT!==null)t.setSelectable(v.mode,k,SELECT);
        return JSON.stringify([t.isVisible(v.mode,k),b?t.isSelectable(v.mode,k):null]);
    })()"""
    raw = _host._eval(code.replace('NAME',json.dumps(_DISPLAY[component])).replace(
        'SELECT',json.dumps(selectable)).replace('VIS',json.dumps(visible)))
    if not raw:
        raise _core.CapabilityError('Unsupported viewport flag for '+component)
    a,b = json.loads(raw)
    if visible is not None and a!=visible or selectable is not None and b!=selectable:
        raise _core.CascadeurError('Viewport changed the requested display state')
    return dict(component=component,visible=a,selectable=b)


_POINT = {
    'FulcrumPoint':('fulcrum_state','collision_radius','max_speed'),
    'FulcrumGroup':('is_active','group_name'),
    'CompensationMotion':('muscle_stiffness',),
    'SeparationOfMotion':('muscle_stiffness','sphere_parameterization'),
    'SecondaryMotion':('local_blending','global_blending','damping','air_friction'),
    'Ragdoll':('local_stiffness','global_stiffness','local_damping','global_damping',
               'muscle_friction','air_friction','global_pin'),
    'AutoPhysicsApply':('keep_global_translation','keep_global_rotation'),
    'CollisionPenetrationCleaning':('muscle_stiffness',)}
_CENTER = {'AutoPhysics':('frame_weight','rotation_blending','vertical_jerk','horizontal_jerk',
                          'priority_frame')}
_STATES = ('Fulcrum','Enforce','NotFulcrum')


def _frames(ds,first,last):
    start = Pose._frame(first,ds)
    end = start if last is None else Pose._frame(last,ds)
    Timeline._range(start,end)
    return range(start,end+1)


def _center(ds,reference):
    bv = ds.behaviour_viewer()
    if reference is None:
        values = list(bv.get_behaviours('CenterOfMass'))
        if len(values)!=1:
            raise ValueError('Specify exactly one center of mass')
        return bv.get_behaviour_owner(values[0])
    obj = Skeleton.resolve(reference,ds)
    if bv.get_behaviour_by_name(obj,'CenterOfMass').is_null():
        raise ValueError('Expected a CenterOfMass controller')
    return obj


def _bindings(ds,obj,fields):
    bv,dv = ds.behaviour_viewer(),ds.data_viewer()
    result = {}
    for kind,names in fields.items():
        bh = bv.get_behaviour_by_name(obj,kind)
        if bh.is_null():
            continue
        for name in names:
            if name not in bv.get_behaviour_property_names(bh):
                continue
            d = bv.get_behaviour_data(bh,name)
            if not d.is_null() and dv.has_data(d):
                result[kind+'.'+name] = d
    return result


def _inspect(ds,objs,fields,frame):
    f = Pose._frame(frame,ds)
    rows = []
    for obj in objs:
        channels = _bindings(ds,obj,fields)
        values = {k:Pose._encode(Pose._read_value(ds,d,f)) for k,d in channels.items()}
        if 'FulcrumPoint.fulcrum_state' in values:
            values['FulcrumPoint.fulcrum_state'] = _STATES[values['FulcrumPoint.fulcrum_state']]
        rows.append(dict(id=str(obj),name=ds.model_viewer().get_object_name(obj),
                         values=values,static=[k for k,d in channels.items() if Pose._is_static(ds,d)]))
    return rows


def point_settings(references=None,frame=None,scene=None):
    """Read support groups and per-point physical controls. Default lists all fulcrum points."""
    ds = _core.domain_scene(scene)
    bv = ds.behaviour_viewer()
    objects = ([bv.get_behaviour_owner(i) for i in bv.get_behaviours('FulcrumPoint')]
               if references is None else Skeleton.resolve_many(references,ds))
    return _inspect(ds,objects,_POINT,frame)


def _parameter(k,value,old):
    if k=='FulcrumGroup.group_name':
        raise ValueError('Group membership is read-only')
    if k=='FulcrumPoint.fulcrum_state':
        if value not in _STATES:
            raise ValueError('Use Fulcrum, Enforce or NotFulcrum')
        return _STATES.index(value)
    if type(old)==bool:
        return Pose._coerce(value,old)
    lo,hi = {'FulcrumPoint.max_speed':(0,30),'FulcrumPoint.collision_radius':(.1,30),
             'AutoPhysics.frame_weight':(0,1e20),'AutoPhysics.vertical_jerk':(0,1e20),
             'AutoPhysics.horizontal_jerk':(0,1e20)}.get(k,(0,100))
    if type(value) not in (int,float) or not math.isfinite(value) or not lo<=value<=hi:
        raise ValueError(f'{k} expects {lo}..{hi}')
    return Pose._coerce(value,old)


def _configure_channels(ds,objs,fields,changes,first,last,allow_static):
    frames = _frames(ds,first,last)
    if not objs or not isinstance(changes,dict) or not changes or type(allow_static)!=bool:
        raise ValueError('Specify objects, a nonempty changes dict and a boolean static option')
    writes,static = {},set()
    lv = ds.layers_viewer()
    for obj in objs:
        if lv.layer(lv.layer_id_by_obj_id(obj)).is_locked:
            raise ValueError('Locked physics track')
        refs = _bindings(ds,obj,fields)
        for k,v in changes.items():
            if k not in refs:
                raise ValueError('Missing physical property '+str(k))
            d = refs[k]
            if Pose._is_static(ds,d):
                if not allow_static:
                    raise ValueError(k+' affects all frames. Set allow_static=True')
                static.add(d)
            val = _parameter(k,v,Pose._read_value(ds,d,frames.start))
            if d in writes and writes[d]!=val:
                raise ValueError('Conflicting writes to shared data')
            writes[d] = val
    def edit(model,update,domain):
        de = model.data_editor()
        for d,val in writes.items():
            for f in ([frames.start] if d in static else frames):
                Pose._write_value(ds,de,d,f,val)
    _core.edit('Configure physical channels',edit,ds,update=False)
    for d,val in writes.items():
        if any(not _same(Pose._read_value(ds,d,f),val) for f in frames):
            raise _core.CascadeurError('Physics parameter readback mismatch. Inspect or undo.')
    return dict(objects=len(objs),channels=len(writes),static=len(static),frames=len(frames),
                first=frames.start,last=frames.stop-1,verified=True)


def configure_points(references,changes,first=None,last=None,allow_static=False,scene=None):
    """Write per-point controls on an inclusive range, including nonkeys, and check every value."""
    ds = _core.domain_scene(scene)
    return _configure_channels(ds,Skeleton.resolve_many(references,ds),_POINT,changes,
                               first,last,allow_static)


def set_fulcrum(references,mode,first=None,last=None,scene=None):
    """Set exact point state Fulcrum / Enforce / NotFulcrum independently of track fixation."""
    return configure_points(references,{'FulcrumPoint.fulcrum_state':mode},first,last,scene=scene)


def fulcrum_keys(first,last,enabled=True,layer_ids=None,scope='both',scene=None):
    """Change existing key and/or following interval fixation. Scope is key, interval or both."""
    if type(enabled)!=bool or scope not in ('key','interval','both'):
        raise ValueError('Use bool enabled and key/interval/both')
    ds = _core.domain_scene(scene)
    frames = _frames(ds,first,last)
    ids = Timeline._layer_ids(layer_ids,ds,selected=True,writable=True)
    lv = ds.layers_viewer()
    fixation = _core.csc().layers.layer.Fixation.Fulcrum if enabled else _core.csc().layers.layer.Fixation.Free
    pending = []
    for i in ids:
        layer = lv.layer(i)
        for f in layer.key_frame_indices():
            if f not in frames:
                continue
            section = Keyframe._copy_section(layer.section(f))
            for attr in (('key','interval') if scope=='both' else (scope,)):
                part = getattr(section,attr)
                common = part.common
                common.fixation = fixation
                part.common = common
                setattr(section,attr,part)
            pending.append((i,f,section))
    if not pending:
        raise ValueError('No existing keys in range')
    def edit(model,update,su):
        for i,f,section in pending:
            model.layers_editor().set_section(section,f,i)
    _core.edit('Change fulcrum keys',edit,ds)
    for i,f,expected in pending:
        observed = lv.layer(i).section(f)
        for attr in ('key','interval'):
            if getattr(observed,attr).common.fixation!=getattr(expected,attr).common.fixation:
                raise _core.CascadeurError('Fixation readback mismatch')
    return dict(sections=len(pending),scope=scope,fixation=fixation.name)


def frame_settings(first=None,last=None,center=None,scene=None):
    """Read priority, frame weight, rotation blending and jerk channels on each frame."""
    ds = _core.domain_scene(scene)
    obj = _center(ds,center)
    bindings = _bindings(ds,obj,_CENTER)
    return {str(f):{k.split('.')[1]:Pose._read_value(ds,d,f) for k,d in bindings.items()}
            for f in _frames(ds,first,last)}


def configure_frames(changes,first=None,last=None,center=None,scene=None):
    """Set per-frame solver controls including priority_frame without toggling the preview."""
    ds = _core.domain_scene(scene)
    if not isinstance(changes,dict):
        raise ValueError('Expected a dict of per-frame properties')
    return _configure_channels(ds,[_center(ds,center)],_CENTER,
                               {'AutoPhysics.'+k:v for k,v in changes.items()},first,last,False)


def _bodies(ds,center):
    bv = ds.behaviour_viewer()
    obj = _center(ds,center)
    refs = list(bv.get_behaviour_reference_range(bv.get_behaviour_by_name(obj,'CenterOfMass'),
                                                 'rigid_bodies'))
    if not refs:
        raise ValueError('No attached bodies')
    return obj,[bv.get_behaviour_owner(ref) for ref in refs]


def bodies(center=None,frame=None,scene=None):
    """List linked bodies, masses, ellipsoid dimensions and measured world transforms."""
    ds = _core.domain_scene(scene)
    _,objs = _bodies(ds,center)
    fields = {'RigidBody':('mass','position','rotation','ellipsoid','principal_moments'),
              'CollisionMaterial':('friction','bounciness')}
    return _inspect(ds,objs,fields,frame)


def configure_bodies(references,changes,scene=None):
    """Set static mass, positive ellipsoid radii, friction or bounciness for specified bodies."""
    ds = _core.domain_scene(scene)
    objs = Skeleton.resolve_many(references,ds)
    if not objs or not isinstance(changes,dict) or not changes:
        raise ValueError('Choose bodies and properties')
    writes = {}
    for obj in objs:
        if ds.behaviour_viewer().get_behaviour_by_name(obj,'RigidBody').is_null():
            raise ValueError('Expected rigid bodies')
        if ds.layers_viewer().layer(ds.layers_viewer().layer_id_by_obj_id(obj)).is_locked:
            raise ValueError('Locked body')
        for name,value in changes.items():
            if name not in ('mass','ellipsoid','friction','bounciness'):
                raise ValueError('Unsupported body field '+str(name))
            kind = 'RigidBody' if name in ('mass','ellipsoid') else 'CollisionMaterial'
            d = Pose._data_id(ds,obj,kind,name)
            if not ds.data_viewer().has_data(d) or not Pose._is_static(ds,d):
                raise ValueError('Requires static property '+name)
            if name=='ellipsoid':
                value = Pose._vector(value)
                if min(value)<=0:
                    raise ValueError('Ellipsoid dimensions must be positive')
            elif (type(value) not in (int,float) or not 0<=value<=3.40282346e38
                  or name=='mass' and value==0 or name=='bounciness' and value>1):
                raise ValueError('Invalid '+name)
            writes[d] = Pose._coerce(value,Pose._read_value(ds,d,0))
    def edit(model,update,su):
        for d,value in writes.items():
            model.data_editor().set_data_value(d,value)
        su.run_update(set(writes),ds.get_current_frame())
    _core.edit('Configure rigid bodies',edit,ds)
    import numpy as np
    if any(not np.allclose(Pose._read_value(ds,d,0),v,rtol=1e-5) for d,v in writes.items()):
        raise _core.CascadeurError('Body parameter readback mismatch')
    return dict(bodies=len(objs),channels=len(writes),verified=True,scope='all_frames')


def mass_properties(frame=None,center=None,scene=None):
    """Compute weighted COM and point-mass inertia, plus a uniform-ellipsoid estimate when available."""
    import numpy as np
    ds = _core.domain_scene(scene)
    obj,_ = _bodies(ds,center)
    rows = bodies(obj,frame,ds)
    masses = [r['values']['RigidBody.mass'] for r in rows]
    points = [r['values']['RigidBody.position'] for r in rows]
    if not all(math.isfinite(x) and x>=0 for x in masses) or sum(masses)<=0:
        raise ValueError('Need nonnegative body masses with positive total')
    com = np.average(points,axis=0,weights=masses)
    observed = Pose.get_transform(obj,frame,scene=ds)['position']
    tensor = np.array(inertia_tensor(masses,points,com))
    full = tensor.copy()
    for mass,row in zip(masses,rows):
        vals = row['values']
        if 'RigidBody.ellipsoid' not in vals or 'RigidBody.rotation' not in vals:
            full = None
            break
        axes2 = np.square(vals['RigidBody.ellipsoid'])
        r = Pose._rotation(vals['RigidBody.rotation']['rotation']).to_rotation_matrix()
        full += r @ np.diag(mass*(sum(axes2)-axes2)/5) @ r.T
    return dict(bodies=len(rows),mass=sum(masses),weighted_center=com.tolist(),observed=observed,
                center_error=math.dist(com,observed),point_tensor=tensor.tolist(),
                ellipsoid_estimate=full.tolist() if full is not None else None)


def _positions(ds,obj,frames):
    d = Pose._data_id(ds,obj,'Transform','global_position')
    return [Pose._read_value(ds,d,f).tolist() for f in frames]


def _arc(start,end,steps,g):
    if steps<1 or not math.isfinite(g) or g<=0:
        raise ValueError('Need positive duration and gravity per frame')
    return [[a+(z-a)*i/steps+(g*i*(steps-i)/2 if axis==1 else 0)
             for axis,(a,z) in enumerate(zip(start,end))] for i in range(steps+1)]


def trajectory(first,last,center=None,scene=None):
    """Compare evaluated COM to an endpoint-constrained Y-up parabola in scene units per frame."""
    ds = _core.domain_scene(scene)
    frames = _frames(ds,first,last)
    obj = _center(ds,center)
    pts = _positions(ds,obj,frames)
    g = _core.view_scene(ds).gravity_per_frame()
    expected = _arc(pts[0],pts[-1],len(pts)-1,g)
    delta = [math.dist(a,b) for a,b in zip(pts,expected)]
    return dict(center=str(obj),first=frames.start,last=frames.stop-1,gravity_per_frame=g,
                positions=pts,ballistic=expected,maximum=max(delta),
                rms=math.sqrt(sum(x*x for x in delta)/len(delta)),
                apex=frames.start+max(range(len(pts)),key=lambda i:pts[i][1]))


def _cross(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def _support(points,com):
    """Signed distance to the convex footprint. Positive means inside a polygon."""
    pts = sorted(set((p[0],p[2]) for p in points))
    if not pts:
        return dict(hull=[],margin=None,inside=False)
    def chain(rows):
        out = []
        for p in rows:
            while len(out)>=2 and _cross(out[-2],out[-1],p)<=0:
                out.pop()
            out.append(p)
        return out
    hull = chain(pts)[:-1]+chain(reversed(pts))[:-1] if len(pts)>1 else pts
    c = (com[0],com[2])
    distances = []
    inside = len(hull)>=3
    for a,b in zip(hull,hull[1:]+hull[:1]):
        inside = inside and _cross(a,b,c)>=-1e-8
        vec = (b[0]-a[0],b[1]-a[1])
        den = sum(x*x for x in vec)
        u = sum((q-p)*d for p,q,d in zip(a,c,vec))/den if den else 0
        closest = [p+min(1,max(0,u))*d for p,d in zip(a,vec)]
        distances.append(math.dist(closest,c))
    return dict(hull=[list(p) for p in hull],inside=inside,
                margin=min(distances)*(1 if inside else -1))


def support(first,last,references=None,center=None,floor=0.,tolerance=.1,scene=None):
    """Estimate floor support from sphere height, speed and point state. No solver contact claims."""
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in (floor,tolerance)) or tolerance<0:
        raise ValueError('Expected finite floor and nonnegative tolerance')
    ds = _core.domain_scene(scene)
    obj = _center(ds,center)
    frames = _frames(ds,first,last)
    if references is None:
        if len(list(ds.behaviour_viewer().get_behaviours('CenterOfMass')))!=1:
            raise ValueError('Specify support points in multi-center scenes')
        objs = [ds.behaviour_viewer().get_behaviour_owner(i)
                for i in ds.behaviour_viewer().get_behaviours('FulcrumPoint')]
    else:
        objs = Skeleton.resolve_many(references,ds)
    if not objs:
        raise ValueError('Specify fulcrum points')
    size = ds.data_viewer().get_animation_size()
    start = max(0,frames.start-1)
    paths = {o:_positions(ds,o,range(start,min(size,frames.stop+1))) for o in objs}
    props = {o:{n:Pose._data_id(ds,o,'FulcrumPoint',n) for n in _POINT['FulcrumPoint']} for o in objs}
    result = {}
    for f,com in zip(frames,_positions(ds,obj,frames)):
        active,penetrating,forced = [],[],[]
        for o,pts in paths.items():
            j = f-start
            p = pts[j]
            speeds = [math.dist(p,pts[k]) for k in (j-1,j+1) if 0<=k<len(pts)]
            mode,radius,speed = [Pose._read_value(ds,d,f) for d in props[o].values()]
            gap = p[1]-floor-radius
            if mode==1:
                forced.append(str(o))
            if gap < -tolerance:
                penetrating.append(dict(id=str(o),depth=-gap))
            if mode==1 or mode==0 and gap<=tolerance and max(speeds,default=0)<=speed:
                active.append(o)
        result[str(f)] = dict(points=list(map(str,active)),forced=forced,penetration=penetrating,
                              center=com,**_support([paths[o][f-start] for o in active],com))
    return dict(estimated=True,frames=result,names={str(o):ds.model_viewer().get_object_name(o) for o in objs})


def _log_has(offset,token):
    from .Jobs import _log
    with _log().open('rb') as stream:
        stream.seek(offset)
        return token in stream.read()


def create_ballistic(first,last,center=None,layer_ids=None):
    """Create a native ballistic on a selected COM and interval. Confirm the command via the host log."""
    from .Jobs import _log
    Timeline._range(first,last)
    ds = _core.domain_scene()
    frames = _frames(ds,first,last)
    if len(frames)<3 or enabled() or _host.dialog():
        raise ValueError('Need at least three frames, no dialog and physics off')
    obj = _center(ds,center)
    ids = Timeline._layer_ids(layer_ids,ds,writable=True)
    if ds.layers_viewer().layer_id_by_obj_id(obj) not in ids:
        raise ValueError('Include the center track')
    Scene.select([obj])
    Timeline.set_frame(first)
    Timeline.select(first,last,ids)
    if set(Skeleton.resolve_many(None,ds))!={obj}:
        raise _core.CascadeurError('Unexpected COM selection')
    offset = _log().stat().st_size
    ballistic('add')
    return dict(center=str(obj),first=first,last=last,layer_ids=list(map(str,ids)),
                path=Scene.info()['path'],log_offset=offset,
                status='command_logged' if _log_has(offset,b'Command: create ballistic') else 'dispatched')


def _check_ballistic(handle):
    from .Jobs import _log
    if (not isinstance(handle,dict) or handle.get('status')!='command_logged'
            or handle.get('path')!=Scene.info()['path'] or type(handle.get('log_offset'))!=int
            or handle['log_offset']<0):
        raise ValueError('Use the logged handle from create_ballistic in the same scene')
    with _log().open('rb') as stream:
        stream.seek(handle['log_offset'])
        data = stream.read()
    if data.count(b'Command: create ballistic')!=1 or b'Command: load scene' in data:
        raise ValueError('Scene reloaded, trajectory replaced or creation log unavailable')
    Timeline._range(handle['first'],handle['last'])


def apply_ballistic(handle,orientation=False,fixation=None,snap_centers=True):
    """Apply the selected native ballistic, measuring COM error and point motion before/after."""
    from .Jobs import _log
    if type(orientation)!=bool or type(snap_centers)!=bool or not (orientation or snap_centers):
        raise ValueError('Choose centers and/or orientation')
    if not orientation and fixation is not None:
        raise ValueError('Fixation requires orientation')
    _check_ballistic(handle)
    ds = _core.domain_scene()
    obj = _center(ds,handle['center'])
    first,last = handle['first'],handle['last']
    frames = _frames(ds,first,last)
    selection = Timeline.selection()
    if (len(frames)<3 or enabled() or _host.dialog() or set(Skeleton.resolve_many(None,ds))!={obj}
            or sorted(selection['frames'])!=list(frames)
            or set(selection['layer_ids'])!=set(handle['layer_ids'])):
        raise ValueError('Need the original active center and exact interval with physics off')
    Timeline._layer_ids(handle['layer_ids'],ds,writable=True)
    if fixation is not None and Timeline._frame(fixation) not in frames:
        raise ValueError('Fixation outside trajectory')
    before = trajectory(first,last,obj)
    log = _log().stat().st_size
    if snap_centers:
        ballistic('snap_centers')
        if _log_has(log,b'nothing to snap'):
            raise _core.CascadeurError('No selected native trajectory. Check the interval or use fit_ballistic.')
    delta = []
    if orientation:
        if fixation is not None:
            Timeline.set_frame(fixation)
            ballistic('fix_rotation')
        from .Jobs import _capture
        points = _capture(ds,frames)
        ballistic('snap_orientation')
        if _log_has(log,b'nothing to snap'):
            raise _core.CascadeurError('No native rotation ghosts. Inspect any prior center changes.')
        after = _capture(ds,frames)
        delta = [math.dist(x,y) for o in points for x,y in zip(points[o],after[o])]
    final = trajectory(first,last,obj)
    return dict(before_rms=before['rms'],after_rms=final['rms'],maximum=final['maximum'],
                center_displacement=max(map(math.dist,before['positions'],final['positions'])),
                orientation_point_delta=max(delta,default=0),fixation_requested=fixation,
                snap_logged=_log_has(log,b'Command: Snap center of mass to ballistic trajectory'),
                orientation_logged=_log_has(log,b'Command: apply ghost transforms'))


def _motion_tracks(ds,obj):
    bv,lv = ds.behaviour_viewer(),ds.layers_viewer()
    rigs = [bh for bh in bv.get_behaviours('RigInfo')
            if obj in bv.get_behaviour_objects_range(bh,'rig_objects')]
    if len(rigs)!=1:
        raise ValueError('Expected one rig owning this center')
    _,channels = Pose._character(ds,bv.get_behaviour_owner(rigs[0]))
    ids = {lv.layer_id_by_obj_id(i) for i in channels}
    return Timeline._layer_ids(ids,ds,writable=True)


def _drive_center(ds,obj,targets,insert_keys):
    if type(insert_keys)!=bool or not targets:
        raise ValueError('Expected animated targets and bool insert_keys')
    if enabled() or _host.dialog():
        raise ValueError('Disable physics and close dialogs before editing the center')
    ids = _motion_tracks(ds,obj)
    frames = sorted(targets)
    lv = ds.layers_viewer()
    missing = {i:[f for f in frames if not lv.layer(i).is_key(f)] for i in ids}
    count = sum(map(len,missing.values()))
    if count and not insert_keys:
        raise ValueError('Missing character keys. Use insert_keys=True to bake the affected frames.')
    props = {k:Pose._data_id(ds,obj,'Transform','global_'+k) for k in targets[frames[0]]}
    if any(Pose._is_static(ds,d) for d in props.values()):
        raise ValueError('Center requires animated transform data')
    if count:
        Keyframe.insert(frames,ids,ds)
    def edit(model,update,su):
        de = model.data_editor()
        for f in frames:
            for k,d in props.items():
                de.set_data_value(d,f,targets[f][k])
            su.run_update(set(props.values()),f)
    _core.edit('Move center of mass',edit,ds)
    errors = {}
    for k,d in props.items():
        def encode(v):
            return Pose._quaternion(v) if k=='rotation' else v.tolist()
        errors[k] = max(Pose._distance(k,encode(targets[f][k]),encode(Pose._read_value(ds,d,f)))
                        for f in frames)
    if any(not lv.layer(i).is_key(f) for i in ids for f in frames):
        raise _core.CascadeurError('Missing character keys after center update')
    return dict(frames=len(frames),inserted=count,tracks=len(ids),maximum_error=errors)


def move_center(position=None,rotation=None,frame=None,center=None,insert_keys=False):
    """Drive the whole character via the COM controller. Rotation is global quaternion [w,x,y,z]."""
    ds = _core.domain_scene()
    f = Pose._frame(frame,ds)
    values = {}
    if position is not None:
        values['position'] = Pose._vector(position)
    if rotation is not None:
        values['rotation'] = Pose._rotation(rotation)
    if not values:
        raise ValueError('Choose a position or rotation')
    return _drive_center(ds,_center(ds,center),{f:values},insert_keys)


def fit_ballistic(first,last,center=None,insert_keys=False):
    """Fit all intermediate COM samples to gravity with fixed endpoints. Optional bake of missing rig keys."""
    ds = _core.domain_scene()
    obj = _center(ds,center)
    if len(_frames(ds,first,last))<3:
        raise ValueError('Need at least three frames')
    arc = trajectory(first,last,obj,ds)
    targets = {i:{'position':Pose._vector(p)} for i,p in enumerate(arc['ballistic'],arc['first'])}
    result = _drive_center(ds,obj,targets,insert_keys)
    after = trajectory(first,last,obj,ds)
    endpoints = max(math.dist(after['positions'][i],arc['positions'][i]) for i in (0,-1))
    return dict(result,before_rms=arc['rms'],after_rms=after['rms'],maximum=after['maximum'],
                endpoint_error=endpoints)


def momentum(first,last,center=None,scene=None):
    """Sample linear and orbital angular momentum, point kinetic energy and COM velocity per frame."""
    import numpy as np
    ds = _core.domain_scene(scene)
    frames = _frames(ds,first,last)
    obj,objects = _bodies(ds,center)
    n = ds.data_viewer().get_animation_size()
    if n<2:
        raise ValueError('Need at least two frames')
    values = [_bindings(ds,o,{'RigidBody':('mass','position')}) for o in objects]
    def coords(f):
        return np.array([Pose._read_value(ds,r['RigidBody.position'],f) for r in values],float)
    result = {}
    for f in frames:
        left,right = max(f-1,0),min(f+1,n-1)
        xyz = coords(f)
        vel = (coords(right)-coords(left))/(right-left)
        masses = np.array([Pose._read_value(ds,r['RigidBody.mass'],f) for r in values],float)
        total = float(masses.sum())
        if not math.isfinite(total) or total<=0:
            raise ValueError('Expected positive total mass')
        com = np.average(xyz,axis=0,weights=masses)
        linear = vel*masses[:,None]
        result[str(f)] = dict(center=com.tolist(),velocity=(linear.sum(axis=0)/total).tolist(),
                            linear=linear.sum(axis=0).tolist(),
                            angular=np.cross(xyz-com,linear).sum(axis=0).tolist(),
                            kinetic=float(.5*(vel*linear).sum()))
    return dict(center=str(obj),units='scene units per frame',frames=result)


def free_rotation(first,last,fixation,center=None,insert_keys=False):
    """Approximate torque-free rotation about the COM with point masses, holding the fixation pose."""
    import numpy as np
    ds = _core.domain_scene()
    frames = _frames(ds,first,last)
    if len(frames)<3 or Timeline._frame(fixation) not in frames:
        raise ValueError('Choose an interval of at least three frames containing fixation')
    obj,objects = _bodies(ds,center)
    samples = momentum(first,last,obj,ds)['frames']
    target = np.array(samples[str(fixation)]['angular'])
    rotd = Pose._data_id(ds,obj,'Transform','global_rotation')
    original = {f:Pose._read_value(ds,rotd,f) for f in frames}
    plan = {fixation:{'rotation':original[fixation]}}
    tensors = {}
    for f in frames:
        props = mass_properties(f,obj,ds)
        tensor = np.array(props['point_tensor'])
        if np.linalg.cond(tensor)>1e8:
            raise ValueError('Degenerate point inertia tensor')
        tensors[f] = tensor
    for direction,end in [(-1,frames.start),(1,frames.stop-1)]:
        correction = np.eye(3)
        for f in range(fixation,end,direction):
            # L_world = R (L_original + I_original omega_correction).
            def rate(i,r):
                return np.linalg.solve(tensors[i],r.T@target-samples[str(i)]['angular'])
            def step(omega):
                angle = float(np.linalg.norm(omega))
                if angle<1e-10:
                    return np.eye(3)
                return _core.csc().math.Rotation.from_angle_axis(
                    angle,Pose._vector(omega/angle)).to_rotation_matrix()
            k = f+direction
            velocity = rate(f,correction)
            next_velocity = rate(k,correction@step(direction*velocity))
            correction = correction@step(direction*.5*(velocity+next_velocity))
            q = _core.csc().math.Rotation.from_rotation_matrix(correction.astype(np.float32))
            plan[k] = {'rotation':q*original[k]}
    result = _drive_center(ds,obj,plan,insert_keys)
    after = momentum(first,last,obj,ds)['frames']
    def rms(rows):
        return math.sqrt(sum(math.dist(target,rows[str(f)]['angular'])**2
                             for f in frames[1:-1])/(len(frames)-2))
    return dict(result,before_rms=rms(samples),after_rms=rms(after),fixation=fixation,
                angular_target=target.tolist(),model='orbital_point_masses')
