"""Portable humanoid motion, RigInfo mapping and reference-space transfer."""
import json
import math
import re
from pathlib import Path
from . import _core, _host, _mapping, Animation, Pose, Scene, Skeleton, Timeline

_PARENT = dict(stomach='pelvis',chest='stomach',neck='chest',head='neck')
for _side in ('_l','_r'):
    for _chain in [('chest','clavicle','arm','forearm','hand'),('pelvis','thigh','calf','foot','toe')]:
        for _a,_b in zip(_chain,_chain[1:]):
            _PARENT[_b+_side] = _a if _a in ('chest','pelvis') else _a+_side
_BODY = ('pelvis',*_PARENT)
_CLIP = 'CascadeurTools.Motion.1'
_MAP = 'CascadeurTools.BoneMap.1'


def _save(data,path,overwrite):
    if type(overwrite)!=bool:
        raise ValueError('overwrite must be boolean')
    target = Path(path).expanduser().resolve()
    if target.suffix.lower()!='.json':
        raise ValueError('Use a JSON file')
    text = json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    with target.open('w' if overwrite else 'x', encoding='utf-8') as f:
        f.write(text)
    return str(target)


def _load(value,kind):
    if isinstance(value,(str,Path)):
        value = json.loads(Path(value).expanduser().read_text(encoding='utf-8-sig'))
    if not isinstance(value,dict) or value.get('format')!=kind:
        raise ValueError('Expected '+kind)
    return value


def _xyz(v):
    return [v[k] for k in 'xyz']


def _bind_rotation(v):
    # RigBuilder serializes quaternion_to_euler_angles_x_y_z, inverse is Rz Ry Rx.
    r = _core.csc().math.Rotation.from_euler
    x,y,z = _xyz(v)
    return r(0.,0.,z)*r(0.,y,0.)*r(x,0.,0.)


def _skeleton(ds,rig):
    bv,mv = ds.behaviour_viewer(),ds.model_viewer()
    if list(bv.get_behaviours('RigInfo')):
        owner,channels = Pose._character(ds,rig)
        info = bv.get_behaviour_by_name(owner,'RigInfo')
        joints = set(bv.get_behaviour_objects_range(info,'related_joints'))
    else:
        info = None
        joints = {bv.get_behaviour_owner(b) for b in bv.get_behaviours('Joint')}
        if not joints:
            raise ValueError('No skeleton in this scene')
    parents = {}
    for obj in joints:
        parent = bv.get_behaviour_object(bv.get_behaviour_by_name(obj,'Basic'),'parent')
        parents[obj] = parent if parent in joints else None
    paths = {}
    for obj in joints:
        path,seen = [],set()
        item = obj
        while item is not None:
            if item in seen:
                raise ValueError('Cyclic joint hierarchy')
            seen.add(item)
            path.insert(0,mv.get_object_name(item))
            item = parents[item]
        paths[obj] = path
    if info is None:
        roots = [o for o,p in parents.items() if p is None]
        owner = Skeleton.resolve(rig,ds) if rig is not None else roots[0] if len(roots)==1 else None
        if owner not in roots:
            raise ValueError('Specify a unique unrigged joint root')
        def belongs(obj):
            while parents[obj] is not None:
                obj = parents[obj]
            return obj==owner
        paths = {o:p for o,p in paths.items() if belongs(o)}
        parents = {o:parents[o] for o in paths}
        channels = {o:{k:Pose._data_id(ds,o,'Transform',k)
                    for k in ('local_position','local_rotation','global_position','global_rotation')}
                    for o in paths}
        return owner,channels,paths,parents,{},{}
    def metadata(key):
        if key not in bv.get_behaviour_property_names(info):
            return {}
        return json.loads(bv.get_behaviour_string(info,key) or '{}')
    proto = metadata('proto_json')
    local = {}
    for name,transform in [('MainJoint','JointLocalData'),('JointPathName','LocalData')]:
        for unit in proto.get('Units' if name=='MainJoint' else 'JointsLocalData',[]):
            if unit.get(name) and unit.get(transform):
                joint = unit[name]
                local[tuple([*joint.get('Path',[]),joint['Name']])] = unit[transform]
    return owner,channels,paths,parents,metadata('qrt_json'),local


def _slots(paths,quick,overrides):
    assigned,ambiguous = {},{}
    for group in quick.get('Document',[]):
        if 'twist' in group.get('Title','').lower():
            continue
        for section in group['Sections']:
            for row in section['Names']:
                slot = row['Bone name']
                path = [*row.get('Joint path',[]),row['Joint name']]
                if not path[-1]:
                    continue
                matches = [o for o,p in paths.items() if p[-len(path):]==path]
                if len(matches)==1 and slot not in assigned:
                    assigned[slot] = matches[0]
                elif matches:
                    ambiguous[slot] = [paths[o] for o in matches]
    candidates = {}
    for obj,path in paths.items():
        match = re.fullmatch(r'(?:f_)?(thumb|index|middle|ring|pinky|big|pointer|main)(?:_finger)?_?0?([1-3])_([lr])',
                             path[-1].lower().split(':')[-1])
        if match:
            digit,i,side = match.groups()
            digit = {'big':'thumb','pointer':'index','main':'pinky'}.get(digit,digit)
            slot = (digit if digit in ('thumb','pinky') else digit+'_finger')+'_'+side+'_'+i
            candidates.setdefault(slot,[]).append(obj)
    for slot,choices in candidates.items():
        if slot not in assigned and len(choices)==1 and choices[0] not in assigned.values():
            assigned[slot] = choices[0]
        elif slot not in assigned and len(choices)>1:
            ambiguous[slot] = [paths[o] for o in choices]
    for slot in _BODY:
        if slot in assigned or slot in ambiguous:
            continue
        matches = [o for o,p in paths.items() if _mapping._slot(p[-1])==slot]
        if len(matches)==1:
            assigned[slot] = matches[0]
        elif len(matches)>1:
            ambiguous[slot] = [paths[o] for o in matches]
    if not isinstance(overrides,dict):
        raise ValueError('Expected a mapping of slot names to joints')
    for slot,ref in overrides.items():
        if not isinstance(slot,str) or not slot or (slot not in _BODY and slot not in assigned
                and slot not in ambiguous and not re.fullmatch(
                    r'(thumb|pinky|(?:index|middle|ring)_finger)_[lr]_[123]',slot)):
            raise ValueError('Unknown target slot: '+str(slot))
        ambiguous.pop(slot,None)
        if ref is None:
            assigned.pop(slot,None)
            continue
        matches = [o for o,p in paths.items() if ref in (p,p[-1],str(o))]
        if len(matches)!=1:
            raise ValueError('Missing or ambiguous joint for '+slot)
        assigned[slot] = matches[0]
    if len(set(assigned.values()))!=len(assigned):
        raise ValueError('Multiple slots refer to the same joint')
    invalid = []
    for slot,obj in assigned.items():
        side = re.search(r'_([lr])(?:_[123])?$',slot)
        explicit = re.search(r'[_\.\-]([lr])$',paths[obj][-1].lower())
        if side and explicit and side[1]!=explicit[1]:
            invalid.append(slot)
        if side and slot.endswith(('_1','_2','_3')):
            prev = 'hand_'+side[1] if slot[-1]=='1' else slot[:-1]+str(int(slot[-1])-1)
            hand = assigned.get(prev)
            if hand is None or paths[obj][:len(paths[hand])]!=paths[hand]:
                invalid.append(slot)
    for slot,parent in _PARENT.items():
        if slot in assigned and parent in assigned:
            path = paths[assigned[parent]]
            if paths[assigned[slot]][:len(path)]!=path:
                invalid.append(slot)
    return assigned,ambiguous,sorted(set(invalid))


def _reference(paths,parents,local,channels,ds,reference_frame):
    import numpy as np
    result = {}
    for obj,path in sorted(paths.items(),key=lambda kv:len(kv[1])):
        if reference_frame is not None:
            props = channels[obj]
            p = Pose._read_value(ds,props['global_position'],reference_frame)
            r = Pose._read_value(ds,props['global_rotation'],reference_frame)
        else:
            row = local.get(tuple(path))
            if row is None or parents[obj] is not None and parents[obj] not in result:
                continue
            p = np.array(_xyz(row['Position']),float)
            r = _bind_rotation(row['Rotation'])
            pp,pr,scale = (result[parents[obj]] if parents[obj] is not None
                           else _parent_transform(ds,obj,0))
            p = pp + pr.to_rotation_matrix() @ (scale*p)
            r = pr*r
        scale = np.ones(3) if reference_frame is not None else np.array(_xyz(row['Scale']))*scale
        result[obj] = np.asarray(p).reshape(3),r,scale
    return result


def _parent_transform(ds,obj,frame):
    import numpy as np
    bv = ds.behaviour_viewer()
    parent = bv.get_behaviour_object(bv.get_behaviour_by_name(obj,'Basic'),'parent')
    if parent.is_null() or bv.get_behaviour_by_name(parent,'Transform').is_null():
        return np.zeros(3),Pose._rotation([1,0,0,0]),np.ones(3)
    tr = Pose.get_transform(parent,frame,scene=ds)
    scale = np.ones(3)
    while not parent.is_null():
        bh = bv.get_behaviour_by_name(parent,'Transform')
        if not bh.is_null():
            d = bv.get_behaviour_data(bh,'local_scale')
            if not d.is_null():
                scale *= Pose._read_value(ds,d,frame)
        parent = bv.get_behaviour_object(bv.get_behaviour_by_name(parent,'Basic'),'parent')
    if min(scale)<=0:
        raise ValueError('Reflected or singular parent scale')
    return np.array(tr['position']),Pose._rotation(tr['rotation']),scale


def _inspect(ds,rig,overrides,reference_frame):
    if reference_frame is not None:
        Pose._frame(reference_frame,ds)
    owner,channels,paths,parents,quick,local = _skeleton(ds,rig)
    if not local and reference_frame is None:
        reference_frame = 0
    slots,ambiguous,invalid = _slots(paths,quick,{} if overrides is None else overrides)
    bind = _reference(paths,parents,local,channels,ds,reference_frame)
    missing = [s for s in _BODY if s not in slots]
    no_ref = [s for s,o in slots.items() if o not in bind]
    bones = {s:dict(path=paths[o],position=bind[o][0].tolist(),rotation=Pose._quaternion(bind[o][1]))
             for s,o in slots.items() if o in bind}
    report = dict(rig=str(owner),joints=len(paths),missing=missing,ambiguous=ambiguous,
                  invalid=invalid,no_reference=no_ref,bones=bones,reference_frame=reference_frame,
                  ready=not (missing or invalid or ambiguous or no_ref))
    return report,slots,channels,parents,bind


def profile(rig=None,overrides=None,reference_frame=None,scene=None):
    """Inspect a RigInfo or bare joint tree. Use reference_frame for custom rest poses, default 0 without bind."""
    return _inspect(_core.domain_scene(scene),rig,overrides,reference_frame)[0]


def _require(report):
    if not report['ready']:
        raise ValueError('Resolve mapping or specify a reference frame: '+str({
            k:report[k] for k in ('missing','ambiguous','invalid','no_reference')}))


def capture(first,last,rig=None,overrides=None,reference_frame=None,scene=None):
    """Sample a portable clip of evaluated world-space joints, inclusive, without changing selection."""
    Timeline._range(first,last)
    ds = _core.domain_scene(scene)
    Pose._frame(last,ds)
    report,slots,channels,_,_ = _inspect(ds,rig,overrides,reference_frame)
    _require(report)
    frames = []
    for f in range(first,last+1):
        row = {}
        for slot,obj in slots.items():
            props = channels[obj]
            p = Pose._read_value(ds,props['global_position'],f).tolist()
            q = Pose._quaternion(Pose._read_value(ds,props['global_rotation'],f))
            row[slot] = [p,q]
        frames.append(row)
    return dict(format=_CLIP,first=first,last=last,bones=report['bones'],frames=frames)


def save_clip(path,first,last,rig=None,overrides=None,reference_frame=None,overwrite=False,scene=None):
    """Write a portable JSON clip and return a small receipt for the MCP caller."""
    clip = capture(first,last,rig,overrides,reference_frame,scene)
    return dict(path=_save(clip,path,overwrite),frames=len(clip['frames']),bones=len(clip['bones']))


def _validate(clip):
    clip = _load(clip,_CLIP)
    Timeline._range(clip['first'],clip['last'])
    bones = clip['bones']
    if set(_BODY)-bones.keys() or len(clip['frames'])!=clip['last']-clip['first']+1:
        raise ValueError('Incomplete clip')
    for item in bones.values():
        if (not isinstance(item['path'],list) or not item['path']
                or not all(isinstance(n,str) and n for n in item['path'])):
            raise ValueError('Bad joint path')
        Pose._components('position',item['position'])
        Pose._components('rotation',item['rotation'])
    for row in clip['frames']:
        if row.keys()!=bones.keys():
            raise ValueError('Inconsistent frame channels')
        for p,q in row.values():
            Pose._components('position',p)
            Pose._components('rotation',q)
    return clip


def _leg(bones):
    def length(a,b):
        return math.dist(bones[a]['position'],bones[b]['position'])
    value = sum(length('thigh_'+s,'calf_'+s)+length('calf_'+s,'foot_'+s) for s in 'lr')/2
    if not math.isfinite(value) or value<1e-6:
        raise ValueError('Invalid reference leg lengths')
    return value


def _paths(bones):
    return {s:b['path'] for s,b in bones.items()}


def bone_map(clip,rig=None,overrides=None,reference_frame=None,scene=None):
    """Build and validate portable source/target joint pairs. Override target slots by path/name/UUID."""
    source = _validate(clip)['bones']
    target = profile(rig,overrides,reference_frame,scene)
    _require(target)
    bones = target['bones']
    shared = sorted(source.keys() & bones.keys())
    return dict(format=_MAP,source=_paths(source),target=_paths(bones),
                pairs={s:[source[s]['path'],bones[s]['path']] for s in shared},
                unmapped_source=sorted(source.keys()-bones.keys()),
                unmapped_target=sorted(bones.keys()-source.keys()),
                scale=_leg(bones)/_leg(source),reference_frame=reference_frame)


def save_map(path,clip,rig=None,overrides=None,reference_frame=None,overwrite=False,scene=None):
    """Persist a validated mapping as paths, never temporary scene IDs."""
    data = bone_map(clip,rig,overrides,reference_frame,scene)
    return dict(path=_save(data,path,overwrite),pairs=len(data['pairs']),scale=data['scale'])


def _swing(a,b):
    import numpy as np
    a,b = np.asarray(a,float),np.asarray(b,float)
    if min(np.linalg.norm(a),np.linalg.norm(b))<1e-7:
        raise ValueError('Coincident reference joints')
    a,b = a/np.linalg.norm(a),b/np.linalg.norm(b)
    dot = float(a@b)
    if dot < -1+1e-9:
        axis = np.cross(a,np.eye(3)[np.argmin(abs(a))])
        axis /= np.linalg.norm(axis)
        return 2*np.outer(axis,axis)-np.eye(3)
    return np.eye(3)+(np.outer(b,a)-np.outer(a,b))@(
        np.eye(3)+(np.outer(b,a)-np.outer(a,b))/(1+dot))


def _rot(m):
    import numpy as np
    return _core.csc().math.Rotation.from_rotation_matrix(np.asarray(m,dtype=np.float32))


def _basis(a,b):
    import numpy as np
    if min(np.linalg.norm(a),np.linalg.norm(b))<1e-7:
        return None
    x = a/np.linalg.norm(a)
    z = np.cross(x,b)
    if np.linalg.norm(z)<1e-4*np.linalg.norm(b):
        return None
    z /= np.linalg.norm(z)
    return np.column_stack((x,np.cross(z,x),z))


def _mat(q):
    return Pose._rotation(q).to_rotation_matrix().astype(float)


def _setup(clip,rig,mapping,overrides,reference_frame,ds):
    clip = _validate(clip)
    saved = None
    if mapping is not None:
        saved = _load(mapping,_MAP)
        if overrides is not None or reference_frame is not None:
            raise ValueError('Use either a saved mapping or overrides and reference_frame')
        overrides,reference_frame = saved['target'],saved['reference_frame']
    report,slots,channels,parents,bind = _inspect(ds,rig,overrides,reference_frame)
    _require(report)
    source,target = clip['bones'],report['bones']
    shared = sorted(source.keys() & target.keys())
    pairs = {s:[source[s]['path'],target[s]['path']] for s in shared}
    if saved and (saved['source']!=_paths(source) or saved['target']!=_paths(target)
                  or saved['pairs']!=pairs):
        raise ValueError('Mapping does not match these skeletons')
    return clip,source,target,shared,slots,channels,parents,bind


def _plan(clip,source,target,shared,root,scale,offset):
    import numpy as np
    if root not in ('relative','absolute','in_place','anchored'):
        raise ValueError('Choose relative, absolute, in_place or anchored')
    if scale is None:
        scale = _leg(target)/_leg(source)
    if type(scale) not in (int,float) or not math.isfinite(scale) or scale<=0:
        raise ValueError('Expected a finite positive scale')
    offset = Pose._vector(offset).astype(float)
    def ref(bones,s):
        return np.array(bones[s]['position'])
    correction = {}
    child = {p:s for s,p in _PARENT.items() if p not in ('pelvis','chest')}
    child['pelvis'],child['chest'] = 'stomach','neck'
    for s in shared:
        swing = np.eye(3)
        if s in child:
            k = child[s]
            swing = _swing(ref(target,k)-ref(target,s),ref(source,k)-ref(source,s))
            if s in ('arm_l','arm_r'):
                tip = 'hand_'+s[-1]
                def limb(b):
                    return _basis(ref(b,k)-ref(b,s),ref(b,tip)-ref(b,k))
                a,b = limb(source),limb(target)
                if a is not None and b is not None:
                    swing = a @ b.T
            if s in ('forearm_l','forearm_r'):
                shoulder = 'arm_'+s[-1]
                def lower(b):
                    return _basis(ref(b,k)-ref(b,s),ref(b,s)-ref(b,shoulder))
                a,b = lower(source),lower(target)
                if a is not None and b is not None:
                    swing = a @ b.T
        elif s in ('hand_l','hand_r','toe_l','toe_r'):
            k = _PARENT[s]
            swing = _swing(ref(target,s)-ref(target,k),ref(source,s)-ref(source,k))
        correction[s] = _mat(source[s]['rotation']).T @ swing @ _mat(target[s]['rotation'])
    start = np.array(clip['frames'][0]['pelvis'][0])
    first = ref(source,'pelvis')
    anchor = ref(target,'pelvis')
    frames = []
    for row in clip['frames']:
        p = np.array(row['pelvis'][0])
        if root=='absolute':
            pos = p*scale
        elif root=='anchored':
            pos = anchor+(p-start)*scale
        else:
            pos = anchor+(p-first)*scale
            if root=='in_place':
                pos[[0,2]] = anchor[[0,2]]
        rotations = {s:_rot(_mat(row[s][1])@correction[s]) for s in shared}
        frames.append((Pose._vector(pos+offset),rotations))
    return frames,scale


def _write(ds,first,plan,slots,channels,ids,parents,bind,preview,reference=0,positions=None):
    data = {s:channels[slots[s]]['local_rotation'] for s in plan[0][1]}
    hip = channels[slots['pelvis']]['local_position']
    ancestors = {o:s for s,o in slots.items() if s in data}
    extra = {}
    for o in ancestors:
        a = parents[o]
        while a is not None and a not in ancestors:
            for prop in ('local_position','local_rotation'):
                d = channels[a][prop]
                if not Pose._is_static(ds,d):
                    parent = parents[a]
                    if parent is not None and prop=='local_rotation':
                        extra[d] = bind[parent][1].inverse()*bind[a][1]
                    else:
                        extra[d] = Animation._snapshot_value(Pose._read_value(ds,d,reference))
            a = parents[a]
    def local(slot,rotations,parent_rotation):
        if slot=='pelvis':
            return parent_rotation.inverse()*rotations[slot]
        parent = parents[slots[slot]]
        if parent is None:
            return rotations[slot]
        a = parent
        while a is not None and a not in ancestors:
            a = parents[a]
        base = bind[parent][1]
        if a is not None:
            base = rotations[ancestors[a]]*bind[a][1].inverse()*base
        return base.inverse()*rotations[slot]
    offsets = {channels[slots[s]]['local_position']:
               Pose._read_value(ds,channels[slots[s]]['local_position'],reference).copy()
               for s in data if s!='pelvis'}
    drivers = set(data.values()) | {hip} | set(offsets) | set(extra)
    if any(Pose._is_static(ds,d) for d in drivers):
        raise ValueError('Static destination transform')
    pp,pr,scale = _parent_transform(ds,slots['pelvis'],reference)
    parent_scales = {}
    if positions is not None:
        # AdvancedRetarget provides parent-first FK order.
        for s in data:
            d = Pose._data_id(ds,slots[s],'Transform','local_scale')
            local_scale = Pose._read_value(ds,d,reference)
            inherited = scale if s=='pelvis' else parent_scales[ancestors[parents[slots[s]]]]
            parent_scales[s] = inherited*local_scale
            if min(parent_scales[s])<=0 or max(parent_scales[s])-min(parent_scales[s])>1e-4:
                raise ValueError('Require uniform positive scale on the driven chain')
    def keys(model,update,su):
        le = model.layers_editor()
        for f,(p,rotations) in enumerate(plan,first):
            for i in ids:
                le.set_fixed_interpolation_or_key_if_need(i,f,True)
                section = Animation._copy_section(ds.layers_viewer().layer(i).section(f))
                key,interval = section.key,section.interval
                kc,ic = key.common,interval.common
                kc.ik_fk = ic.ik_fk = _core.csc().layers.layer.IkFk.FK
                key.common,interval.common = kc,ic
                section.key,section.interval = key,interval
                le.set_section(section,f,i)
        le.normalize_sections(ds)
    prepared = []
    for index,(p,rotations) in enumerate(plan):
        targets = {data[s]:local(s,rotations,pr) for s in rotations}
        targets[hip] = Pose._vector((pr.inverse().to_rotation_matrix() @ (p-pp))/scale)
        targets.update(offsets)
        if positions is not None:
            points = positions[index]
            for s in rotations:
                if s=='pelvis':
                    continue
                parent = parents[slots[s]]
                key = ancestors[parent]
                # Express the requested world vector relative to the reference.
                diff = (rotations[key].inverse().to_rotation_matrix() @ (points[s]-points[key])
                        -bind[parent][1].inverse().to_rotation_matrix() @ (bind[slots[s]][0]-bind[parent][0]))
                channel = channels[slots[s]]['local_position']
                targets[channel] = Pose._vector(offsets[channel]+diff/parent_scales[key])
        targets.update(extra)
        prepared.append(targets)
    def edit(model,update,su):
        de = model.data_editor()
        for f,targets in enumerate(prepared,first):
            requested = targets.copy()
            for attempt in range(6 if positions is not None else 1):
                for d,v in requested.items():
                    de.set_data_value(d,f,v)
                su.run_update(drivers,f)
                if positions is None or attempt==5:
                    break
                # Some FK rigs reorient the pelvis after each graph update.
                # Correct only small local rotation residuals, inside this edit.
                changed = False
                delta = pr.inverse().to_rotation_matrix() @ (plan[f-first][0]-
                    Pose._read_value(ds,channels[slots['pelvis']]['global_position'],f))/scale
                if .0001<math.hypot(*delta)<1.:
                    requested[hip] = Pose._vector(requested[hip]+delta)
                    changed = True
                for s,d in data.items():
                    if s=='pelvis' and parents[slots[s]] is not None:
                        continue
                    actual = Pose._read_value(ds,d,f)
                    angle = Pose._distance('rotation',Pose._quaternion(targets[d]),Pose._quaternion(actual))
                    if .001<angle<4.:
                        requested[d] = targets[d]*actual.inverse()*requested[d]
                        changed = True
                if not changed:
                    break
    if preview:
        return
    last = first+len(plan)-1
    if last>=ds.data_viewer().get_animation_size():
        Timeline.extend(last,ids)
    # FK sections must be committed before the solver builds its dependency graph.
    _core.edit('Prepare transfer keys',keys,ds)
    _core.edit('Transfer character motion',edit,ds)


def _measure(ds,first,plan,slots,channels):
    positions,angles = [],[]
    worst = {}
    for f,(p,rotations) in enumerate(plan,first):
        actual = Pose._read_value(ds,channels[slots['pelvis']]['global_position'],f)
        positions.append(math.dist(p,actual))
        for s,r in rotations.items():
            q = Pose._read_value(ds,channels[slots[s]]['global_rotation'],f)
            err = Pose._distance('rotation',Pose._quaternion(r),Pose._quaternion(q))
            angles.append(err)
            worst[s] = max(err,worst.get(s,0))
    return dict(root_error=max(positions),rotation_max=max(angles),
                rotation_rms=math.sqrt(sum(x*x for x in angles)/len(angles)),
                worst=sorted(worst.items(),key=lambda x:-x[1])[:5],samples=len(angles))


def transfer(clip,first,rig=None,mapping=None,overrides=None,reference_frame=None,
             root='relative',scale=None,offset=(0,0,0),overwrite=False,preview=False):
    """Bake a clip to an active target rig. Inspect preview first. Existing destination keys protected."""
    Timeline._frame(first)
    if type(overwrite)!=bool or type(preview)!=bool:
        raise ValueError('Expected boolean options')
    ds = _core.domain_scene()
    args = _setup(clip,rig,mapping,overrides,reference_frame,ds)
    clip,source,target,shared,slots,channels,parents,bind = args
    plan,factor = _plan(*args[:4],root,scale,offset)
    last = first+len(plan)-1
    lv = ds.layers_viewer()
    ids = {lv.layer_id_by_obj_id(o) for o in channels}
    ids = Timeline._layer_ids(ids,ds,writable=True)
    if last>=2147483647:
        raise ValueError('Frame range too large')
    if Animation.additive_layers()['current_index']!=-1:
        raise ValueError('Select the base animation layer before transfer')
    occupied = sorted({f for i in ids for f in lv.layer(i).key_frame_indices() if first<=f<=last})
    result = dict(first=first,last=last,frames=len(plan),tracks=len(ids),scale=factor,
                  root=root,pairs=len(shared),unmapped_source=sorted(source.keys()-target.keys()),
                  unmapped_target=sorted(target.keys()-source.keys()),occupied=occupied)
    if occupied and not overwrite and not preview:
        raise ValueError('Destination has keys. Choose a free range or set overwrite=True')
    _write(ds,first,plan,slots,channels,ids,parents,bind,preview)
    if preview:
        return dict(result,status='preview')
    if any(not lv.layer(i).is_key(f) for i in ids for f in range(first,last+1)):
        raise _core.CascadeurError('Missing keys after transfer. Inspect target.')
    return dict(result,status='measured',**_measure(ds,first,plan,slots,channels),
                geometry=_geometry(ds,first,clip,slots,channels,bind))


def _geometry(ds,first,clip,slots,channels,bind):
    import numpy as np
    samples = {}
    errors = []
    for slot,parent in _PARENT.items():
        a,b = slots[parent],slots[slot]
        if parent not in ('arm_l','arm_r','forearm_l','forearm_r','thigh_l','thigh_r',
                          'calf_l','calf_r','foot_l','foot_r','stomach','pelvis'):
            continue
        if slot.startswith('thigh'):
            continue
        length = np.linalg.norm(bind[b][0]-bind[a][0])
        angles,drift = [],[]
        for f,row in enumerate(clip['frames'],first):
            def pos(obj):
                return Pose._read_value(ds,channels[obj]['global_position'],f).astype(float)
            v = pos(b)-pos(a)
            src = np.subtract(row[slot][0],row[parent][0])
            angle = math.degrees(math.atan2(np.linalg.norm(np.cross(src,v)),src@v))
            angles.append(angle)
            errors.append(angle)
            drift.append(abs(float(np.linalg.norm(v)-length)))
        samples[slot] = dict(direction_max=max(angles),length_max=max(drift))
    return dict(segments=samples,direction_rms=math.sqrt(sum(x*x for x in errors)/len(errors)),
                direction_max=max(errors),length_max=max(r['length_max'] for r in samples.values()))


def verify(clip,first,rig=None,mapping=None,overrides=None,reference_frame=None,
           root='relative',scale=None,offset=(0,0,0),scene=None):
    """Read back every frame against the plan, plus segment directions against the original clip."""
    Timeline._frame(first)
    ds = _core.domain_scene(scene)
    args = _setup(clip,rig,mapping,overrides,reference_frame,ds)
    clip,source,target,shared,slots,channels,parents,bind = args
    Pose._frame(first+len(clip['frames'])-1,ds)
    plan,factor = _plan(*args[:4],root,scale,offset)
    return dict(first=first,frames=len(plan),pairs=len(shared),scale=factor,
                **_measure(ds,first,plan,slots,channels),
                geometry=_geometry(ds,first,clip,slots,channels,bind))


def transfer_from_tab(source_tab,source_first,source_last,first,source_rig=None,
                      source_overrides=None,source_reference_frame=None,**options):
    """Read a different open source tab by index, bake into the active tab without switching tabs."""
    Timeline._frame(source_tab,'source_tab')
    source = Scene._tab(source_tab)
    if source==_core.view_scene():
        raise ValueError('Use capture and transfer for a same-tab operation')
    clip = capture(source_first,source_last,source_rig,source_overrides,source_reference_frame,source)
    return transfer(clip,first,**options)


def native(operation):
    """Dispatch original copy or paste for the selection. Report visible licensing errors."""
    if operation not in ('copy','paste'):
        raise ValueError('Choose copy or paste')
    if _host.dialog():
        raise _core.CapabilityError('Close the existing dialog first')
    result = Animation.edit_selection('retarget_'+operation)
    dialog = _host.dialog()
    if dialog:
        reason = dialog[0]
        status = 'license_blocked' if 'Retargeting is not available' in reason else 'dialog'
        return dict(result,status=status,message=reason)
    return result
