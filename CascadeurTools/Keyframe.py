"""关键帧和区间插值。编辑均通过可撤销的 scene.modify_update 完成。

Keyframe metadata is separate from animated object data. Use Animation.copy_frames
to copy both. Removing a section does not delete timeline duration or raw samples.
"""
from . import _core
from .Timeline import _frame, _range, _layer_ids


def _enum(cls, value, name):
    if not isinstance(value, str) or value not in cls.__members__:
        raise ValueError(f"{name} must be one of {list(cls.__members__)}")
    return cls.__members__[value]


def _section_info(section):
    key, interval = section.key, section.interval
    return {"interpolation": interval.interpolation.name,
            "description": getattr(interval,'description_for_ai_interpolation',''),
            "interval_ik_fk": interval.common.ik_fk.name,
            "interval_fixation": interval.common.fixation.name,
            "key_ik_fk": key.common.ik_fk.name, "key_fixation": key.common.fixation.name,
            "tangents": key.tangents.name,
            "left_weight_velocity": key.left_weight_velocity,
            "right_weight_velocity": key.right_weight_velocity,
            "label": None if key.label is None else str(key.label)}


def _copy_section(source):
    """Detach metadata from viewer storage before changing/moving sections."""
    api = _core.csc().layers.layer
    result, key, interval = api.Section(), api.Key(), api.Interval()
    key_common, interval_common = api.Common(), api.Common()
    for dst, src in ((key_common, source.key.common), (interval_common, source.interval.common)):
        dst.ik_fk, dst.fixation = src.ik_fk, src.fixation
    key.common = key_common
    for field in ("label", "tangents", "left_weight_velocity", "right_weight_velocity"):
        setattr(key, field, getattr(source.key, field))
    interval.common = interval_common
    interval.interpolation = source.interval.interpolation
    interval.description_for_ai_interpolation = source.interval.description_for_ai_interpolation
    result.key, result.interval = key, interval
    return result


def _animated_data_ids(domain, layer_ids):
    dv, lv = domain.data_viewer(), domain.layers_viewer()
    return {data_id for item in layer_ids for obj in lv.layer(item).obj_ids
            for data_id in dv.get_all_data_id(obj)
            if dv.get_data(data_id).mode == _core.csc().model.DataMode.Animation}


def _snapshot_value(value):
    # numpy values may be borrowed storage; detach before overlapping writes.
    return value.copy() if hasattr(value, "dtype") and hasattr(value, "copy") else value


def list_keys(layer_ids=None, first=None, last=None, details=False, scene=None, *, summary=False):
    """读取轨道关键帧。details 含插值和切线，summary 只返回各轨道键数和首尾帧。"""
    if type(summary) is not bool or (summary and details):
        raise ValueError('Use summary=True or details=True separately')
    if first is not None:
        _frame(first, "first")
    if last is not None:
        _frame(last, "last")
    if first is not None and last is not None:
        _range(first, last)
    domain = _core.domain_scene(scene)
    lv = domain.layers_viewer()
    result = []
    for item in _layer_ids(layer_ids, domain):
        layer = lv.layer(item)
        selected = (f for f in layer.key_frame_indices()
                    if (first is None or f >= first) and (last is None or f <= last))
        record = {"layer_id": str(item), "name": layer.header.name}
        if summary:
            low = high = None
            count = 0
            for f in selected:
                count += 1
                if low is None or f < low:
                    low = f
                if high is None or f > high:
                    high = f
            record.update(count=count, first=low, last=high)
            result.append(record)
            continue
        frames = record["frames"] = list(selected)
        if details:
            record["sections"] = {str(f): _section_info(layer.section(f)) for f in frames}
        result.append(record)
    return result


def insert(frames, layer_ids=None, scene=None):
    """在选定轨道插入关键帧并保留已有插值；帧必须处于已有动画内。"""
    frames = [frames] if isinstance(frames, int) else list(frames)
    frames = sorted(set(_frame(f) for f in frames))
    if not frames:
        raise ValueError("frames must not be empty")
    domain = _core.domain_scene(scene)
    if frames[-1] >= domain.data_viewer().get_animation_size():
        raise ValueError("Frame exceeds animation data; use Timeline.extend first")
    ids = _layer_ids(layer_ids, domain, selected=True, writable=True)
    dv = domain.data_viewer()
    data_ids = _animated_data_ids(domain, ids)
    samples = [(item, frame, _snapshot_value(dv.get_data_value(item, frame)))
               for item in data_ids for frame in frames]
    def change(model, update, updater):
        for item in ids:
            for frame in frames:
                model.layers_editor().set_fixed_interpolation_or_key_if_need(item, frame, True)
        for item, frame, value in samples:
            model.data_editor().set_data_value(item, frame, value)
    _core.edit("CascadeurTools: insert keys", change, scene=domain)
    return {"frames": frames, "layer_ids": [str(i) for i in ids]}


def remove(frames, layer_ids=None, scene=None):
    """删除关键帧 section，保留 0 帧；不压缩时间轴。"""
    frames = [frames] if isinstance(frames, int) else list(frames)
    frames = sorted(set(_frame(f) for f in frames))
    if not frames or 0 in frames:
        raise ValueError("Provide nonzero frames; frame 0 is the required initial section")
    domain = _core.domain_scene(scene)
    ids = _layer_ids(layer_ids, domain, selected=True, writable=True)
    existing = [(item, f) for item in ids for f in frames
                if domain.layers_viewer().layer(item).find_section(f) is not None]
    def change(model, update, updater):
        for item, frame in existing:
            model.layers_editor().unset_section(frame, item)
        model.layers_editor().normalize_sections(domain)
    _core.edit("CascadeurTools: remove keys", change, scene=domain)
    return {"removed_sections": len(existing)}


def configure(frame, layer_ids=None, interpolation=None, ik_fk=None, fixation=None,
              tangents=None, left_weight=None, right_weight=None, scene=None):
    """修改已有关键帧及其后区间。枚举使用原生名称，例如 BEZIER、IK、Free。"""
    import math
    _frame(frame)
    layer_api = _core.csc().layers.layer
    enums = {}
    for name, cls, value in (("interpolation", layer_api.Interpolation, interpolation),
                             ("ik_fk", layer_api.IkFk, ik_fk),
                             ("fixation", layer_api.Fixation, fixation),
                             ("tangents", layer_api.Tangents, tangents)):
        if value is not None:
            enums[name] = _enum(cls, value, name)
    for value in (left_weight, right_weight):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not math.isfinite(value) or value < 0):
            raise ValueError("Tangent weights must be finite non-negative numbers")
    domain = _core.domain_scene(scene)
    ids = _layer_ids(layer_ids, domain, selected=True, writable=True)
    for item in ids:
        if not domain.layers_viewer().layer(item).is_key(frame):
            raise ValueError(f"Layer {item} has no key at {frame}; insert it first")
    def change(model, update, updater):
        for item in ids:
            section = _copy_section(domain.layers_viewer().layer(item).section(frame))
            interval, key = section.interval, section.key
            if "interpolation" in enums:
                interval.interpolation = enums["interpolation"]
            if "ik_fk" in enums:
                key_common, interval_common = key.common, interval.common
                key_common.ik_fk = interval_common.ik_fk = enums["ik_fk"]
                key.common, interval.common = key_common, interval_common
            if "fixation" in enums:
                key_common, interval_common = key.common, interval.common
                key_common.fixation = interval_common.fixation = enums["fixation"]
                key.common, interval.common = key_common, interval_common
            if "tangents" in enums:
                key.tangents = enums["tangents"]
            if left_weight is not None:
                key.left_weight_velocity = float(left_weight)
            if right_weight is not None:
                key.right_weight_velocity = float(right_weight)
            section.key, section.interval = key, interval
            model.layers_editor().set_section(section, frame, item)
    _core.edit("CascadeurTools: configure key", change, scene=domain)
    return {"frame": frame, "layer_ids": [str(i) for i in ids]}


def set_interpolation(first, last, interpolation, layer_ids=None, scene=None):
    """修改 [first,last) 中已有 section 的插值，区间两端需已存在关键帧。"""
    _range(first, last)
    if first == last:
        raise ValueError("Interpolation requires first < last")
    value = _enum(_core.csc().layers.layer.Interpolation, interpolation, "interpolation")
    domain = _core.domain_scene(scene)
    ids = _layer_ids(layer_ids, domain, selected=True, writable=True)
    for item in ids:
        layer = domain.layers_viewer().layer(item)
        if not layer.is_key(first) or not layer.is_key(last):
            raise ValueError("Both range boundaries must be keys on every target layer")
    count = []
    def change(model, update, updater):
        for item in ids:
            for frame, section in domain.layers_viewer().layer(item).sections.items():
                if first <= frame < last:
                    section = _copy_section(section)
                    interval = section.interval
                    interval.interpolation = value
                    section.interval = interval
                    model.layers_editor().set_section(section, frame, item)
                    count.append(frame)
    _core.edit("CascadeurTools: set interpolation", change, scene=domain)
    return {"sections_changed": len(count), "interpolation": interpolation}


def bake(first, last, step=1, layer_ids=None, scene=None):
    """在范围内按步长添加关键帧；以当前已求值的逐帧动画为输入。"""
    _range(first, last)
    if isinstance(step, bool) or not isinstance(step, int) or step < 1:
        raise ValueError("step must be a positive integer")
    frames = sorted(set(range(first, last + 1, step)) | {last})
    return insert(frames, layer_ids=layer_ids, scene=scene)


def clear_custom_tangents(selected_interval=False):
    """派发 UI 清除动作。要确认各轨道切线及权重，请使用 reset_tangents。"""
    if type(selected_interval)!=bool:
        raise ValueError('Expected bool')
    suffix = "selected interval" if selected_interval else "current frame"
    return _core.action("Timeline.Clear custom tangents on " + suffix)


def _validated_fields(changes,api):
    import math
    if not isinstance(changes,dict) or not changes:
        raise ValueError('Supply nonempty section changes')
    values = {}
    enums = dict(interpolation=api.Interpolation,tangents=api.Tangents,
                 key_ik_fk=api.IkFk,interval_ik_fk=api.IkFk,
                 key_fixation=api.Fixation,interval_fixation=api.Fixation)
    for k,v in changes.items():
        if k in enums:
            values[k] = _enum(enums[k],v,k)
        elif k in ('left_weight_velocity','right_weight_velocity'):
            if type(v) not in (int,float) or not 0<=v<=3.40282346e38 or not math.isfinite(v):
                raise ValueError('Expected a finite nonnegative tangent weight')
            values[k] = float(v)
        elif k=='description' and isinstance(v,str):
            values[k] = v
        elif k=='label' and (v is None or type(v)==int and 0<=v<2**31):
            values[k] = v
        else:
            raise ValueError('Unsupported field or value '+str(k))
    return values


def _patch_section(section,values):
    key,interval = section.key,section.interval
    for k,v in values.items():
        if k.startswith(('key_','interval_')):
            which,attr = k.split('_',1)
            part = key if which=='key' else interval
            common = part.common
            setattr(common,attr,v)
            part.common = common
        elif k=='description':
            interval.description_for_ai_interpolation = v
        elif k=='interpolation':
            interval.interpolation = v
        else:
            setattr(key,k,v)
    section.key,section.interval = key,interval
    return section


def edit_sections(first,last,changes,layer_ids=None,scene=None):
    """Patch existing keys in [first,last] and/or their outgoing intervals, verifying metadata."""
    _range(first,last)
    ds = _core.domain_scene(scene)
    if last>=ds.data_viewer().get_animation_size():
        raise ValueError('Range exceeds animation')
    values = _validated_fields(changes,_core.csc().layers.layer)
    ids = _layer_ids(layer_ids,ds,selected=True,writable=True)
    lv = ds.layers_viewer()
    plan = []
    layout = {i:list(lv.layer(i).key_frame_indices()) for i in ids}
    for i,keys in layout.items():
        frames = [f for f in keys if first<=f<=last]
        if not frames:
            raise ValueError('No keys in range on '+str(i))
        for f in frames:
            section = _copy_section(lv.layer(i).section(f))
            expected = _section_info(_patch_section(section,values))
            plan.append((i,f,section,expected))
    def apply(model,update,su):
        for i,f,section,_ in plan:
            model.layers_editor().set_section(section,f,i)
    _core.edit('Edit key and interval properties',apply,ds)
    if (any(list(lv.layer(i).key_frame_indices())!=keys for i,keys in layout.items())
            or any(_section_info(lv.layer(i).section(f))!=expected for i,f,_,expected in plan)):
        raise _core.CascadeurError('Section or key layout changed unexpectedly. Inspect or undo.')
    return dict(tracks=len(ids),keys=len(plan),first=first,last=last,verified=True,
                fields=list(changes))


def reset_tangents(first,last=None,layer_ids=None,scene=None):
    """Reset key tangent mode and both velocity weights to native defaults, with readback."""
    key = _core.csc().layers.layer.Key()
    return edit_sections(first,first if last is None else last,dict(tangents=key.tangents.name,
                         left_weight_velocity=key.left_weight_velocity,
                         right_weight_velocity=key.right_weight_velocity),layer_ids,scene)


def curve(reference,first,last,space='global',scene=None):
    """Sample evaluated positions, rotations, one-frame displacement and angular step in degrees."""
    import math
    from . import Pose,Skeleton
    _range(first,last)
    ds = _core.domain_scene(scene)
    obj = Skeleton.resolve(reference,ds)
    if last>=ds.data_viewer().get_animation_size() or space not in ('local','global'):
        raise ValueError('Invalid range or space')
    pos = Pose._data_id(ds,obj,'Transform',space+'_position')
    try:
        rot = Pose._data_id(ds,obj,'Transform',space+'_rotation')
    except Pose._Unbound:
        rot = None
    rows = []
    for f in range(first,last+1):
        p = list(map(float,Pose._read_value(ds,pos,f)))
        q = Pose._quaternion(Pose._read_value(ds,rot,f)) if rot is not None else None
        if not all(map(math.isfinite,p+(q or []))):
            raise ValueError('Nonfinite curve')
        rows.append(dict(frame=f,position=p,rotation=q,
                         displacement=math.dist(p,rows[-1]['position']) if rows else None,
                         angle=Pose._distance('rotation',q,rows[-1]['rotation']) if rows and q else None))
    return dict(id=str(obj),space=space,samples=rows,length=sum(x['displacement'] for x in rows[1:]))


def graph_tangents(first,last,reset=False,channels=None):
    """Inspect or clear custom graph velocities for the selected object's named scalar channels."""
    import json
    from . import _host,Skeleton
    _range(first,last)
    ds = _core.domain_scene()
    if type(reset)!=bool or last>=ds.data_viewer().get_animation_size():
        raise ValueError('Expected a valid animation range and bool reset')
    if channels is not None:
        channels = [channels] if isinstance(channels,str) else list(channels)
        if not channels or not all(isinstance(c,str) and c for c in channels):
            raise ValueError('Specify channel names such as X Position')
    objects = Skeleton.resolve_many(None,ds)
    if len(objects)!=1 or len(ds.selector().selected().ids)!=1:
        raise ValueError('Select one model object first')
    obj = objects[0]
    name = ds.model_viewer().get_object_name(obj)
    if len(ds.model_viewer().get_objects(name))!=1:
        raise ValueError('Graph object name must be unique')
    lv = ds.layers_viewer()
    layer = lv.layer(lv.layer_id_by_obj_id(obj))
    if reset and layer.is_locked:
        raise ValueError('Locked graph track')
    frames = [f for f in layer.key_frame_indices() if first<=f<=last]
    if not frames:
        raise ValueError('No graph keys in range')
    code = """(function(options){
        let m=viewModel.currentSceneView.graphModel,root=m.index(0,0),leaves=[],names=[];
        if(m.rowCount()!==1 || m.data(root,256)!==options.name)throw Error('Wait for graph selection');
        function visit(parent){
            for(let i=0;i<m.rowCount(parent);i++){
                let row=m.index(i,0,parent),name=m.data(row,256);
                if(m.rowCount(row)>0){visit(row);continue;}
                if(m.data(row,257)!==3 || (options.names && !options.names.includes(name)))continue;
                names.push(name);
                for(let f of options.frames){
                    let cell=m.index(i,f,parent);
                    if(!cell.valid)throw Error('Invalid graph index');
                    leaves.push({cell:cell,name:name,frame:f});
                }
            }
        }
        visit(root);
        if(!leaves.length || (options.names && options.names.some(n=>names.filter(x=>x===n).length!==1)))
            throw Error('Missing or ambiguous graph channel');
        let defined=leaves.filter(x=>m.containsDefinedVelocities([x.cell]));
        let matches=defined.map(x=>({channel:x.name,frame:x.frame}));
        if(options.reset && defined.length)m.resetVelocitiesAt(defined.map(x=>x.cell));
        return JSON.stringify({channels:names,samples:leaves.length,defined:matches,
               remaining:leaves.filter(x=>m.containsDefinedVelocities([x.cell])).length});
    })(OPTIONS)"""
    args = dict(name=name,frames=frames,names=channels,reset=reset)
    result = json.loads(_host._eval(code.replace('OPTIONS',json.dumps(args))))
    if reset and result['remaining']:
        raise _core.CascadeurError('Custom graph velocities remain after reset')
    return dict(result,object=str(obj),cleared=len(result['defined']) if reset else 0)


_MENUS = {
    'interpolation':dict(BEZIER='Bezier',CLAMPED_BEZIER='Bezier clamped',
                         LOW_AMPLITUDE_BEZIER='Bezier viscous',LINEAR='Linear',STEP='Step',FIXED='Fixed'),
    'interval_ik_fk':dict.fromkeys(('IK','FK','GR')),
    'key_ik_fk':dict.fromkeys(('IK','FK','GR'))}


def _section_action(field,value,interval):
    if field not in _MENUS or value not in _MENUS[field]:
        raise ValueError('Expected interpolation or key/interval IK FK GR value')
    if field=='key_ik_fk':
        return 'Timeline.Change to '+value+' key'+(' on interval' if interval else '')
    label=_MENUS[field][value]
    prefix='IK FK type.'+value+' type' if field=='interval_ik_fk' else label+'.'+label
    return 'Timeline.'+prefix+(' on selected interval' if interval else ' on current frame')


def menu_section(field,value,layer_ids,first,last=None):
    """Apply an explicit native timeline menu choice to keys, inclusive. Leaves the new selection active."""
    from . import Timeline, _host
    action=_section_action(field,value,last is not None)
    end=first if last is None else last
    _range(first,end)
    if layer_ids is None or _host.dialog():
        raise ValueError('Provide explicit layers and close dialogs')
    ds=_core.domain_scene()
    ids=_layer_ids(layer_ids,ds,writable=True)
    def read():
        return {(row['layer_id'],k):section[field] for row in list_keys(ids,first,end,True)
                for k,section in row['sections'].items()}
    before=read()
    if len({i for i,k in before})!=len(ids):
        raise ValueError('Each target must contain a key in range')
    changed=sum(v!=value for v in before.values())
    if changed:
        if Timeline.current_frame()!=first:
            Timeline.set_frame(first)
        selection=Timeline.selection()
        if (set(selection['layer_ids'])!=set(map(str,ids))
                or selection['frames']!=list(range(first,end+1))):
            Timeline.select_exact(first,end,ids)
        _core.action(action)
        if read()!=dict.fromkeys(before,value):
            raise _core.CascadeurError('Timeline choice not confirmed for '+action)
    return dict(action=action,changed=changed,keys=len(before),value=value)
