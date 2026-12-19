"""动画采样、复制/移动、烘焙、叠加层、补间及菜单编辑工具。

Raw channel edits require existing DataId values; query channels() first.
All frame ranges are inclusive except where a function explicitly states otherwise.
"""
import math
import json
from . import _core, _host, Timeline, Keyframe, Pose, Skeleton
from .Timeline import _frame, _range, _layer_ids
from .Keyframe import _copy_section, _animated_data_ids, _snapshot_value


def channels(object_id, scene=None):
    """读取对象所有数据通道的 ID、名称及静态/动画模式。"""
    domain = _core.domain_scene(scene)
    mv = domain.model_viewer()
    matches = [i for i in mv.get_objects() if str(i) == str(object_id)]
    if len(matches) != 1:
        raise ValueError("object_id must identify one existing object (use Scene/Skeleton queries)")
    dv = domain.data_viewer()
    return [{"id": str(i), "name": dv.get_data_name(i), "mode": dv.get_data(i).mode.name}
            for i in dv.get_all_data_id(matches[0])]


def _data_ids(data_ids, domain):
    data_ids = [data_ids] if isinstance(data_ids, str) else list(data_ids)
    result = [_core.csc().model.DataId(i) if isinstance(i, str) else i for i in data_ids]
    if not result or any(not domain.data_viewer().has_data(i) for i in result):
        raise ValueError("Provide non-empty, existing DataId values")
    return result


def sample(data_ids, first, last, step=1, scene=None):
    """读取通道求值结果；静态值重复到请求的各帧，不移动播放头。"""
    _range(first, last)
    if isinstance(step, bool) or not isinstance(step, int) or step < 1:
        raise ValueError("step must be a positive integer")
    domain = _core.domain_scene(scene)
    if last >= domain.data_viewer().get_animation_size():
        raise ValueError("Sample range exceeds animation data")
    ids = _data_ids(data_ids, domain)
    dv = domain.data_viewer()
    frames = range(first, last + 1, step)
    result = {}
    for item in ids:
        if dv.get_data(item).mode == _core.csc().model.DataMode.Static:
            value = dv.get_data_value(item)
            result[str(item)] = {str(frame): _core.jsonable(value) for frame in frames}
        else:
            result[str(item)] = {str(frame): _core.jsonable(dv.get_data_value(item, frame))
                                 for frame in frames}
    return result


def set_channel(data_id, value, frames=None, scene=None):
    """设置原生通道数据并运行更新。向量/矩阵列表按现有 numpy dtype 转换。

    Rotation/Quaternion values must be native objects; use Pose for JSON rotations.
    Static channels require frames=None. Animation channels require explicit frames.
    """
    domain = _core.domain_scene(scene)
    item = _data_ids([data_id], domain)[0]
    dv = domain.data_viewer()
    data = dv.get_data(item)
    is_static = data.mode == _core.csc().model.DataMode.Static
    if is_static and frames is not None:
        raise ValueError("Static channels must use frames=None")
    if not is_static and frames is None:
        raise ValueError("Animation channels require explicit frames")
    targets = [] if is_static else ([frames] if isinstance(frames, int) else list(frames))
    targets = sorted(set(_frame(f) for f in targets))
    if not is_static and (not targets or targets[-1] >= dv.get_animation_size()):
        raise ValueError("Provide frames within animation data")
    old = dv.get_data_value(item) if is_static else dv.get_data_value(item, targets[0])
    if hasattr(old, "dtype"):
        import numpy as np
        value = np.asarray(value, dtype=old.dtype)
        if value.shape != old.shape or not np.all(np.isfinite(value)):
            raise ValueError(f"Value must have finite values and shape {old.shape}")
    elif isinstance(old, bool):
        if not isinstance(value, bool):
            raise ValueError("Boolean channel requires bool")
    elif isinstance(old, (int, float)):
        import math
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("Numeric channel requires a finite number")
        if isinstance(old, int) and not isinstance(value, int):
            raise ValueError("Integer channel requires int")
    elif not isinstance(value, type(old)):
        raise ValueError(f"Channel requires native {type(old).__name__}; use Pose for JSON transforms")
    def change(model, update, updater):
        if is_static:
            model.data_editor().set_data_value(item, value)
            size = dv.get_animation_size()
            if size > 0:
                updater.run_update({item}, _core.csc().layers.index.FramesIndices.from_range(0, size - 1))
        else:
            for frame in targets:
                model.set_fixed_interpolation_if_need({item}, frame)
                model.data_editor().set_data_value(item, frame, value)
                updater.run_update({item}, frame)
    _core.edit("CascadeurTools: set animation channel", change, scene=domain)
    return {"data_id": str(item), "frames": targets, "static": is_static}


def copy_frames(first, last, target_first, layer_ids=None, move=False,
                overwrite=False, scene=None):
    """复制逐帧数据及 section 元数据；move=True 同时移除源 section。

    Supports overlapping source/destination: all source values are captured before
    any write. It does not ripple/delete duration. Existing destination sections
    require overwrite=True, except sections already part of the same move.
    Source endpoints must be keys on every target layer. overwrite=True replaces
    all destination sections in the range, reproducing the source key layout.
    """
    _range(first, last)
    _frame(target_first, "target_first")
    domain = _core.domain_scene(scene)
    dv, lv = domain.data_viewer(), domain.layers_viewer()
    if last >= dv.get_animation_size():
        raise ValueError("Source range exceeds animation data")
    ids = _layer_ids(layer_ids, domain, selected=True, writable=True)
    offset = target_first - first
    if offset == 0:
        return {"changed": False, "offset": 0}
    if move and first == 0:
        raise ValueError("Cannot move the initial key at frame 0; copy instead")
    target_last = last + offset
    section_snapshots = []
    destination_sections = []
    data_ids = _animated_data_ids(domain, ids)
    for item in ids:
        layer = lv.layer(item)
        if not layer.is_key(first) or not layer.is_key(last):
            raise ValueError("Source endpoints must be keys on every target layer; insert boundaries first")
        for frame, section in layer.sections.items():
            if target_first <= frame <= target_last:
                if not overwrite and not (move and first <= frame <= last):
                    raise ValueError(f"Destination key already exists: {item} frame {frame}")
                destination_sections.append((item, frame))
            if first <= frame <= last:
                section_snapshots.append((item, frame, _copy_section(section)))
    samples = [(item, frame + offset, _snapshot_value(dv.get_data_value(item, frame)))
               for item in data_ids for frame in range(first, last + 1)]
    def change(model, update, updater):
        le, de = model.layers_editor(), model.data_editor()
        if move:
            for item, source, section in section_snapshots:
                le.unset_section(source, item)
        if overwrite:
            for item, destination in destination_sections:
                # Frame 0 remains present until replaced by the copied first key.
                if destination != 0:
                    le.unset_section(destination, item)
        for item, source, section in section_snapshots:
            le.set_section(section, source + offset, item)
        # Ensure all destination samples have backing storage even if the final
        # sampled frame was not a source key.
        if target_last >= dv.get_animation_size():
            for item in ids:
                if lv.layer(item).find_section(target_last) is None:
                    le.set_section(_core.csc().layers.layer.Section(), target_last, item)
            model.fit_animation_size_by_layers()
        for item, destination, value in samples:
            de.set_data_value(item, destination, value)
        # The snapshot includes evaluated channels. Solving newly extended
        # frames before the transaction commits can hit an unbuilt update map.
        le.normalize_sections(domain)
    _core.edit("CascadeurTools: move frames" if move else "CascadeurTools: copy frames",
               change, scene=domain, update=False)
    return {"changed": True, "source": [first, last], "target": [target_first, target_last],
            "moved": move, "sections": len(section_snapshots), "channels": len(data_ids)}


def inbetweening(enabled=None, scene=None):
    """读取或明确设置自动补间更新，避免状态未知时反复 toggle。"""
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("enabled must be bool or None")
    editor = _core.tool("InbetweeningTool", scene=scene, editor=True)
    if enabled is not None:
        editor.set_update_parameter(enabled)
    observed = editor.get_update_parameter()
    if enabled is not None and observed != enabled:
        raise _core.CascadeurError('Automatic inbetween update did not change')
    return {"enabled": observed}


def additive_layers(scene=None):
    """读取叠加动画层数量和当前索引。"""
    manager = _core.csc().additive_layers.get_manager(_core.domain_scene(scene))
    if manager is None:
        raise RuntimeError("Additive layers manager unavailable in this scene/version")
    return {"count": manager.get_stacked_layers_count(),
            "current_index": manager.get_current_layer_index()}


def add_additive_layer(scene=None):
    """添加叠加动画层。"""
    manager = _core.csc().additive_layers.get_manager(_core.domain_scene(scene))
    if manager is None:
        raise RuntimeError("Additive layers manager unavailable")
    count = manager.get_stacked_layers_count()
    manager.add_stacked_layer()
    after = additive_layers(scene)
    if after['count'] != count+1:
        raise _core.CascadeurError('Layer was not added')
    return dict(after,index=count)


def configure_additive_layer(index, weight=None, enabled=None, make_current=False, scene=None):
    """用 0 到 1 的权重配置叠加层，索引 -1 只用于切回基础层。"""
    if index != -1 or type(index) is not int:
        _frame(index, "index")
    if type(make_current) is not bool:
        raise ValueError('make_current must be boolean')
    if index == -1 and (weight is not None or enabled is not None or not make_current):
        raise ValueError('Base index -1 only supports make_current=True')
    if _core.domain_scene(scene) != _core.domain_scene():
        raise ValueError('Activate the target scene first')
    manager = _core.csc().additive_layers.get_manager(_core.domain_scene(scene))
    if manager is None or index >= manager.get_stacked_layers_count():
        raise ValueError("Additive layer index is out of range")
    if weight is not None and (isinstance(weight, bool) or not isinstance(weight, (int, float))
                               or not math.isfinite(weight)):
        raise ValueError("weight must be finite")
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("enabled must be bool or None")
    if weight is not None and not 0<=weight<=1:
        raise ValueError('Use normalized weight in [0,1]')
    additive_state()
    if weight is not None:
        manager.set_stacked_layer_weight(float(weight), index)
    if enabled is not None:
        manager.set_stacked_layer_enabled(enabled, index)
    if make_current:
        manager.set_current_layer_index(index)
    state = additive_state()
    row = state['layers'][index] if index>=0 else state['base']
    if ((weight is not None and not math.isclose(row['weight'],weight,abs_tol=1e-5))
            or (enabled is not None and row['enabled'] != enabled)
            or (make_current and state['current_index']!=index)):
        raise _core.CascadeurError('Layer settings readback mismatch: '+str(state))
    return dict(row,updated=True,current_index=state['current_index'])


def additive_state():
    """Active scene layers in native order, base -1. Weight and enabled come from Qt."""
    state = additive_layers()
    raw = _host._eval("""(function(){
        let m=viewModel.currentSceneView.animationLayerModel.viewModel, rows=[];
        for(let i=m.rowCount()-1;i>=0;i--){
            let r=m.index(i,0);
            rows.push([m.data(r,257),m.data(r,258),m.data(r,259),m.data(r,260)]);
        }
        return JSON.stringify([m.currentLayerIndex,rows]);
    })()""")
    current,rows = json.loads(raw)
    if (len(rows)!=state['count']+1 or state['count']-current-1!=state['current_index']
            or any(base!=(i==0) or type(on)!=bool or type(w) not in (float,int)
                   for i,(_,on,w,base) in enumerate(rows))):
        raise _core.CapabilityError('Layer panel and native stack disagree. Wait for scene idle.')
    output = [dict(index=i-1,name=name,enabled=on,weight=w) for i,(name,on,w,_) in enumerate(rows)]
    return dict(state,base=output[0],layers=output[1:])


def remove_additive_layer(index):
    """Remove one specified stacked layer (including its edits), never the base."""
    state,row = _stack_row(index)
    _host._eval('viewModel.currentSceneView.animationLayerModel.removeLayerAt(%d)' % row)
    observed = additive_state()
    if observed['count']!=state['count']-1:
        raise _core.CascadeurError('Layer removal not confirmed')
    return dict(removed=state['layers'][index],observed=observed)


def edit_selection(operation):
    """对当前 UI 选区执行已核实的动画编辑命令，返回 dispatched。"""
    actions = {"remove_frames": "Timeline.Remove frames", "move_left": "Timeline.Move frames left",
               "move_right": "Timeline.Move frames right", "merge_tracks": "Timeline.Merge tracks",
               "create_cycle": "Timeline.Create cycle", "remove_cycles": "Timeline.Remove cycles",
               "cycle_position_offset": "Timeline.Create cycle with position offset",
               "cycle_position_rotation_offset": "Timeline.Create cycle with position and rotation offsets",
               "resize_interval": "Timeline.Resize interval",
               "retarget_copy": "View.Retargeting_Copy", "retarget_paste": "View.Retargeting_Paste",
               "clean_fulcrum_motion": "View.FixFoot",
               "clean_fulcrum_keep_keys": "View.FixFoot_KeepKeyFrames"}
    if operation not in actions:
        raise ValueError(f"operation must be one of {list(actions)}")
    return _core.action(actions[operation])


def tween(target="average", selected_interval=False, hard=False):
    """执行 Tween Machine：average/inertial/interpolation/inverse_inertial/next/previous。"""
    names = {"average": "average", "inertial": "inertial", "interpolation": "interpolation",
             "inverse_inertial": "inverse inertial", "next": "next", "previous": "previous"}
    if target not in names:
        raise ValueError(f"target must be one of {list(names)}")
    scope = "Selected frames" if selected_interval else "Current frame"
    suffix = " (hard)" if hard else ""
    return _core.action(f"TweenMachine.Attract to {names[target]} position.{scope}{suffix}")


_TWEEN_FIELDS = ('mode','mode_relative_to_pivot','physic_type','pivot',
                 'position_axis','rotation_axis','scale_axis')


def _settings_row(settings):
    values = {k:getattr(settings,k) for k in _TWEEN_FIELDS}
    return {k:v if type(v)==bool else v.name for k,v in values.items()}


def tween_settings():
    """Read current Tween Machine defaults. Per-call overrides do not change UI preferences."""
    settings = _core.tool('AttractorTool',editor=True).get_general_settings()
    return dict(settings=_settings_row(settings),factor=settings.factor,
                options={k:list(type(getattr(settings,k)).__members__) for k in _TWEEN_FIELDS
                         if k!='mode_relative_to_pivot'})


def inbetween_cleanup(enabled=None):
    """Read or set the active scene's Use Fulcrum Motion Clearing option for inbetweening."""
    if enabled is not None and type(enabled)!=bool:
        raise ValueError('enabled must be boolean')
    query = """(function(){
        let m=viewModel.currentSceneView.sceneSettingsViewManager.commonSettingsModel.sourceModel;
        for(let i=0;i<m.rowCount();i++){
            let x=m.data(m.index(i,0),260);
            if(!x)continue;
            for(let j=0;j<x.rowCount();j++){
                let path=x.data(x.index(j,0),258),b=x.data(x.index(j,0),261);
                if(path==='Inbetweening/Use Fulcrum Motion Clearing' && b){
                    let u=b.getUnit(0);
                    if(typeof u.value!=='boolean')return;
                    WRITE
                    return u.value;
                }
            }
        }
    })()"""
    change = '' if enabled is None else 'u.setValue('+json.dumps(enabled)+');'
    observed = _host._eval(query.replace('WRITE',change))
    if type(observed)!=bool or enabled is not None and observed!=enabled:
        raise _core.CapabilityError('Could not verify inbetween cleanup option')
    return dict(enabled=observed)


def _stack_row(index):
    _frame(index,'index')
    state = additive_state()
    if index>=state['count']:
        raise ValueError('Missing stacked layer')
    return state,state['count']-1-index


def rename_additive_layer(index,name):
    """Rename a stacked layer by native index, keeping the base protected."""
    if not isinstance(name,str) or not name.strip() or any(ord(ch)<32 for ch in name):
        raise ValueError('Expected a nonempty single-line layer name')
    _,row = _stack_row(index)
    _host._eval('viewModel.currentSceneView.animationLayerModel.renameSelectedLayer(%s,%d)' %
                (json.dumps(name),row))
    observed = additive_state()['layers'][index]
    if observed['name']!=name:
        raise _core.CascadeurError('Layer rename not confirmed')
    return observed


def move_additive_layer(index,direction):
    """Move a stacked layer one row up/down in the UI. Native indices change."""
    if direction not in ('up','down'):
        raise ValueError('Use up or down')
    state,row = _stack_row(index)
    target = index+(1 if direction=='up' else -1)
    if not 0<=target<state['count']:
        raise ValueError('Cannot cross stack boundary or move the base')
    name = state['layers'][index]['name']
    if sum(layer['name']==name for layer in state['layers'])!=1:
        raise ValueError('Give this layer a unique name before moving')
    _host._eval('viewModel.currentSceneView.animationLayerModel.moveLayer%s(%d)' %
                (direction.title(),row))
    observed = additive_state()
    if observed['layers'][target]['name']!=name:
        raise _core.CascadeurError('Layer reorder not confirmed')
    return dict(index=target,observed=observed)


def _merge_baseline():
    ds = _core.domain_scene()
    bv = ds.behaviour_viewer()
    return [Pose.capture_character(bv.get_behaviour_owner(b)) for b in bv.get_behaviours('RigInfo')]


def _merge_report(snapshots):
    checks = [Pose.compare_character(p,p['frame']) for p in snapshots]
    status = ('structure_only' if not checks else
              'current_pose_matched' if all(c['matched'] for c in checks) else 'pose_mismatch')
    return dict(status=status,poses=checks)


def merge_additive_layers(backup_path=None):
    """Flatten the stack into the active base. Optional new .casc backup, undo is unreliable."""
    state = additive_state()
    if not state['count'] or state['current_index']!=-1 or not all(
            x['enabled'] for x in state['layers']+[state['base']]):
        raise ValueError('Switch to the base and enable all layers before flattening')
    baseline = _merge_baseline()
    backup = None
    if backup_path is not None:
        from . import Scene
        backup = Scene.save_as(backup_path)
        if backup['status']!='saved' or state!=additive_state():
            raise _core.CascadeurError('Backup or layer state not confirmed, merge cancelled')
    _host._eval('viewModel.currentSceneView.animationLayerModel.mergeLayers()')
    after = additive_state()
    if after['count'] or after['current_index']!=-1:
        raise _core.CascadeurError('Additive merge not confirmed')
    return dict(merged=state['count'],observed=after,backup=backup,undo_reliable=False,
                **_merge_report(baseline))


def merge_tracks(layer_ids):
    """Merge explicitly named whole tracks, verifying object membership and key coverage."""
    if layer_ids is None:
        raise ValueError('Explicit tracks required')
    ds = _core.domain_scene()
    ids = _tracks(0,0,layer_ids)
    if len(ids)<2:
        raise ValueError('Select two or more tracks')
    def members():
        lv = ds.layers_viewer()
        return {str(i):set(map(str,lv.layer(i).obj_ids)) for i in lv.all_layer_ids()}
    before = members()
    objects = set().union(*(before[str(i)] for i in ids))
    other = {i:v for i,v in before.items() if i not in set(map(str,ids))}
    keys = set().union(*_layout(ids).values())
    baseline = _merge_baseline()
    Timeline.select(0,ds.data_viewer().get_animation_size()-1,ids)
    edit_selection('merge_tracks')
    after = members()
    merged = set(after)-set(other)
    if (len(merged)!=1 or any(after.get(i)!=v for i,v in other.items())
            or after[next(iter(merged))]!=objects):
        raise _core.CascadeurError('Track membership mismatch. Inspect or undo.')
    dest = merged.pop()
    observed = Keyframe.list_keys([dest])[0]['frames']
    if not keys.issubset(observed):
        raise _core.CascadeurError('Missing keys after merge. Inspect or undo.')
    return dict(tracks=len(ids),layer_id=dest,objects=len(objects),keys=observed,
                **_merge_report(baseline))


def _foot_inputs(references,first,last):
    _range(first,last)
    ds = _core.domain_scene()
    if references is None or first==last or last>=ds.data_viewer().get_animation_size():
        raise ValueError('Specify foot points and at least two in-range frames')
    objs = Skeleton.resolve_many(references,ds)
    bv = ds.behaviour_viewer()
    if not objs or any(bv.get_behaviour_by_name(o,'FulcrumPoint').is_null() for o in objs):
        raise ValueError('Expected explicit FulcrumPoint objects')
    data = [Pose._data_id(ds,o,'Transform','global_position') for o in objs]
    if any(Pose._is_static(ds,d) for d in data):
        raise ValueError('Expected animated foot positions')
    return ds,objs,data


def _slip(paths):
    distances = [[math.hypot(q[0]-p[0],q[2]-p[2]) for p,q in zip(path,path[1:])]
                 for path in paths]
    return dict(points=len(paths),frames=len(paths[0]),max_step=max(map(max,distances)),
                max_path=max(map(sum,distances)),
                max_drift=max(math.hypot(p[0]-path[0][0],p[2]-path[0][2])
                              for path in paths for p in path))


def _paths(ds,data,first,last):
    return [[Pose._read_value(ds,d,f).tolist() for f in range(first,last+1)] for d in data]


def foot_slide(references,first,last):
    """Measure horizontal drift, longest path and peak step over an explicit contact interval."""
    ds,_,data = _foot_inputs(references,first,last)
    return _slip(_paths(ds,data,first,last))


def fix_foot(references,first,last,mode='native',layer_ids=None,tolerance=.01):
    """Native cleaning, keep_keys or pin. Pin aligns XZ at existing keys to the first frame."""
    if mode not in ('native','keep_keys','pin') or type(tolerance) not in (int,float) or (
            not math.isfinite(tolerance) or tolerance<0):
        raise ValueError('Expected native, keep_keys or pin and nonnegative finite tolerance')
    ds,objs,data = _foot_inputs(references,first,last)
    lv = ds.layers_viewer()
    owners = {lv.layer_id_by_obj_id(o) for o in objs}
    ids = _tracks(first,last,owners if mode=='pin' else layer_ids,mode=='pin')
    if not owners.issubset(ids) or mode=='pin' and layer_ids is not None:
        raise ValueError('Select affected tracks for native cleanup. Pin derives its own tracks.')
    layout = _layout(ids)
    paths = _paths(ds,data,first,last)
    before = _slip(paths)
    if before['max_drift']<=tolerance:
        return dict(mode=mode,before=before,after=before,status='within_tolerance')
    if mode=='pin':
        writes = {}
        for obj,d,path in zip(objs,data,paths):
            for f in layout[str(lv.layer_id_by_obj_id(obj))]:
                if first<f<=last:
                    point = [path[0][0],path[f-first][1],path[0][2]]
                    writes.setdefault(f,{})[d] = Pose._vector(point)
        def change(model,update,su):
            for f,values in sorted(writes.items()):
                for d,value in values.items():
                    model.data_editor().set_data_value(d,f,value)
                su.run_update(set(values),f)
        _core.edit('Pin foot contact',change,ds)
    else:
        from . import Scene
        Scene.select(objs)
        if set(Skeleton.resolve_many(None,ds))!=set(objs):
            raise _core.CascadeurError('Foot point selection changed')
        Timeline.select(first,last,ids)
        edit_selection('clean_fulcrum_keep_keys' if mode=='keep_keys' else 'clean_fulcrum_motion')
    _verify_layout(ids,layout)
    after = _slip(_paths(ds,data,first,last))
    drift = after['max_drift']
    status = ('within_tolerance' if drift<=tolerance else
              'improved' if drift<before['max_drift']-1e-5 else 'not_improved')
    return dict(mode=mode,before=before,after=after,status=status,keys_preserved=True)


def _tracks(first, last, layer_ids, boundaries=True, writable=True):
    _range(first, last)
    ds = _core.domain_scene()
    if last >= ds.data_viewer().get_animation_size():
        raise ValueError("Range exceeds animation")
    ids = _layer_ids(layer_ids, ds, selected=True, writable=writable)
    lv = ds.layers_viewer()
    if not ids or boundaries and any(not lv.layer(i).is_key(f) for i in ids for f in (first,last)):
        raise ValueError("Select tracks with both boundary keys")
    return ids


def _layout(ids):
    lv = _core.domain_scene().layers_viewer()
    return {str(i): sorted(lv.layer(i).key_frame_indices()) for i in ids}


def _verify_layout(ids, expected):
    if _layout(ids) != expected:
        raise _core.CascadeurError("Unexpected key layout after edit. Inspect or undo before continuing.")


def move_frames(first, last, direction, layer_ids=None):
    """Move a keyed block one frame left or right without replacing adjacent keys."""
    if direction not in ('left','right'):
        raise ValueError('direction must be left or right')
    delta = 1 if direction == 'right' else -1
    ids = _tracks(first,last,layer_ids)
    keys = _layout(ids)
    if first == 0 or first+delta <= 0 or any(
            (last+1 if delta > 0 else first-1) in row for row in keys.values()):
        raise ValueError('Would overwrite a key or move the initial key')
    expected = {i:[f+delta if first<=f<=last else f for f in row] for i,row in keys.items()}
    Timeline.select(first,last,ids)
    edit_selection('move_'+direction)
    _verify_layout(ids,expected)
    return dict(first=first+delta,last=last+delta,tracks=len(ids))


def remove_frame_after(frame, layer_ids=None):
    """Compress the interval following frame by one tick. Refuse adjacent key collisions."""
    _frame(frame)
    ids = _tracks(frame,frame+1,layer_ids,False)
    layout = _layout(ids)
    if any(frame+1 in row or row[-1]<=frame for row in layout.values()):
        raise ValueError('Need an unkeyed tick followed by another key on each track')
    Timeline.set_frame(frame)
    Timeline.select(frame,frame,ids)
    edit_selection('remove_frames')
    _verify_layout(ids,{i:[f-1 if f>frame else f for f in row] for i,row in layout.items()})
    return dict(removed=frame+1,tracks=len(ids))


def resize_interval(first, last, length, layer_ids=None):
    """Resize a keyed selection from its left edge, length includes both endpoints."""
    if _frame(length,'length') < 2 or first == last:
        raise ValueError('Need two or more frames')
    ids = _tracks(first,last,layer_ids)
    layout = _layout(ids)
    delta = length-(last-first+1)
    if not delta:
        return dict(changed=False)
    if any(row[-1]+delta>=2147483647 or len([f for f in row if first<=f<=last])>length
           for row in layout.values()):
        raise ValueError('Invalid length or too many keys')
    name = 'TimelineResizeIntervalDialog'
    if _host._component(name,'dialog.length',optional=True) is not None:
        raise _core.CascadeurError('Close the existing resize dialog first')
    Timeline.select(first,last,ids)
    edit_selection('resize_interval')
    if _host._component(name,'dialog.length') != last-first+1:
        raise _core.CascadeurError('Unexpected resize dialog selection')
    _host._component(name,'(dialog.direction=1,dialog.length=%d)' % length)
    if not _host._component(name,'dialog.direction===1 && dialog.length===%d' % length):
        raise _core.CascadeurError('Resize parameters rejected')
    _host._component(name,'dialog.apply()')
    after = _layout(ids)
    for i,row in layout.items():
        observed = after[i]
        if (len(row)!=len(observed) or first not in observed or last+delta not in observed
                or [f for f in row if f<first]!=[f for f in observed if f<first]
                or [f+delta for f in row if f>=last]!=[f for f in observed if f>=last+delta]):
            raise _core.CascadeurError('Resize mismatch. Inspect or undo.')
    return dict(changed=True,first=first,last=last+delta,tracks=len(ids),delta=delta)


def cycles(first,last,layer_ids=None):
    """Query native cycle intersections per track without retaining borrowed cycle objects."""
    ids = _tracks(first,last,layer_ids,False,False)
    lv = _core.domain_scene().layers_viewer()
    viewer = _core.csc().layers.CyclesViewer
    result={}
    for i in ids:
        layer=lv.layer(i)
        result[str(i)]=viewer(layer).any_cycles_exist_in_frames(first,last)
    return result


def cycle_zones(first,last,layer_ids):
    """Read active and inactive frame numbers using layer-scoped viewers, without borrowing cycle records."""
    if layer_ids is None:
        raise ValueError('Provide explicit tracks')
    ids=_tracks(first,last,layer_ids,False,False)
    lv=_core.domain_scene().layers_viewer()
    result={}
    for i in ids:
        layer=lv.layer(i)
        viewer=_core.csc().layers.CyclesViewer(layer)
        interval=range(first,last+1)
        result[str(i)]=dict(active=[f for f in interval if viewer.is_pos_in_active_cycle_zone(f)],
                            inactive=[f for f in interval if viewer.is_pos_in_inactive_cycle_zone(f)])
        del viewer
    return result


def cycle(first,last,mode='plain',layer_ids=None):
    """Create plain/position/position_rotation cycles or remove intersecting cycles."""
    actions = dict(plain='create_cycle',position='cycle_position_offset',
                   position_rotation='cycle_position_rotation_offset',remove='remove_cycles')
    if mode not in actions or first==last:
        raise ValueError('Choose plain, position, position_rotation or remove and a nonempty interval')
    ids = _tracks(first,last,layer_ids,mode!='remove')
    before = cycles(first,last,ids)
    create = mode!='remove'
    if create and any(before.values()):
        raise ValueError('Existing cycle in range')
    if not create and not any(before.values()):
        return dict(changed=False)
    Timeline.select_exact(first,last,ids)
    action = edit_selection(actions[mode])
    after = cycles(first,last,ids)
    if any(value!=create for value in after.values()):
        raise _core.CascadeurError('Cycle intersection readback mismatch. Inspect or undo.')
    return dict(changed=True,mode=mode,action=action['action'],before=sum(before.values()),
                after=sum(after.values()),tracks=len(ids))


def interpolate(first,last,method='AI',layer_ids=None):
    """Set automatic interpolation and verify section modes without inserting extra keys."""
    ids = _tracks(first,last,layer_ids)
    if method=='AI' and not inbetweening()['enabled']:
        raise ValueError('Enable Animation.inbetweening(True) before AI interpolation')
    layout = _layout(ids)
    result = Keyframe.set_interpolation(first,last,method,ids)
    _verify_layout(ids,layout)
    lv = _core.domain_scene().layers_viewer()
    if any(section.interval.interpolation.name != method for i in ids
           for f,section in lv.layer(i).sections.items() if first<=f<last):
        raise _core.CascadeurError('Interpolation readback mismatch')
    return dict(result,tracks=len(ids),verified_sections=True)


def _tween_args(target,factor,selected_interval,hard,only_keys):
    modes = dict(average='Average',inertial='Inertial',interpolation='Interpolation',
                 inverse_inertial='InverseInertial',next='Next',previous='Previous')
    if target not in modes or type(factor) not in (int,float) or not 0<factor<=1:
        raise ValueError('Choose a valid target and factor in (0,1]')
    if any(type(i) is not bool for i in (selected_interval,hard,only_keys)):
        raise ValueError('Tween options must be boolean')
    return modes[target]


def apply_tween(target='average',factor=.5,selected_interval=False,hard=False,only_keys=True,
                settings=None):
    """Run native Tween Machine on selected objects and measure evaluated transforms."""
    mode = _tween_args(target,factor,selected_interval,hard,only_keys)
    overrides = {} if settings is None else settings
    if not isinstance(overrides,dict) or overrides.keys()-set(_TWEEN_FIELDS):
        raise ValueError('Use settings keys from tween_settings(), excluding factor')
    ds = _core.domain_scene()
    objects = Skeleton.resolve_many(None,ds)
    if not objects:
        raise ValueError('Select animated objects first')
    lv = ds.layers_viewer()
    layers = {lv.layer_id_by_obj_id(obj) for obj in objects}
    frames = sorted(Timeline.selection()['frames']) if selected_interval else [ds.get_current_frame()]
    if not frames or frames!=list(range(frames[0],frames[-1]+1)):
        raise ValueError('Select one contiguous range')
    _tracks(frames[0],frames[-1],layers,False)
    if selected_interval and not set(map(str,layers))<=set(Timeline.selection()['layer_ids']):
        raise ValueError('Select the corresponding tracks')
    samples = [(obj,f) for obj in objects for f in frames
               if not only_keys or lv.layer(lv.layer_id_by_obj_id(obj)).is_key(f)]
    if not samples:
        raise ValueError('No target samples')
    _core._check_relaxation()
    def read():
        return [Pose.get_transform(obj,f,scene=ds) for obj,f in samples]
    before = read()
    api = _core.csc().tools.attractor
    settings = _core.tool('AttractorTool',editor=True).get_general_settings()
    for name,value in overrides.items():
        kind = type(getattr(settings,name))
        if kind==bool:
            if type(value) is not bool:
                raise ValueError(name+' requires bool')
        else:
            value = Keyframe._enum(kind,value,name)
        setattr(settings,name,value)
    settings.factor = float(factor)
    api.attract(api.Args(ds,_core.view_scene().gravity_per_frame(),settings,only_keys,
                         getattr(api.ArgsMode,mode),selected_interval,hard))
    errors = [max((Pose._distance(k,x[k],y[k]) for k in ('position','rotation','scale')
                   if k in x),default=0.) for x,y in zip(before,read())]
    return dict(target=target,factor=factor,hard=hard,only_keys=only_keys,
                frames=[frames[0],frames[-1]],samples=len(samples),
                changed_samples=sum(e>1e-5 for e in errors),maximum=max(errors),
                settings=_settings_row(settings))


def reverse(first,last,layer_ids=None):
    """Reverse a contiguous selection using the installed script, then check each reflected key."""
    from . import Menu
    if first==last:
        raise ValueError('Select at least two frames')
    ids=_tracks(first,last,layer_ids)
    if any(cycles(first,last,ids).values()):
        raise ValueError('Remove cycles before reversal')
    expected={i:sorted(first+last-f if first<=f<=last else f for f in frames)
              for i,frames in _layout(ids).items()}
    Timeline.select_exact(first,last,ids)
    # The vendor script may skip individual tracks without boundary keys.
    Menu.dispatch('Scripts.Animation Scripts.Reverse animation',allow_special=True)
    _verify_layout(ids,expected)
    return dict(status='layout_verified',tracks=len(ids),first=first,last=last)
