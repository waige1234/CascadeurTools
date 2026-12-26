"""Reference-pose motion transfer, support calibration and independent linear skin checks."""
import math
import re
from . import (Animation, AnimationDiff, Controller, CurveOptimization, FootIK, Pose, Retarget as R,
               Sampling, Scene, Timeline, _core, _ik_math as g)
from ._ik_math import np

_CLIP = 'CascadeurTools.AdvancedMotion/1'
_MAP = 'CascadeurTools.AdvancedMap/1'


def _weights(vertices,weights,joints):
    if not len(vertices) or vertices.shape!=(len(weights),4) or not np.isfinite(vertices).all():
        raise ValueError('Inconsistent mesh control points')
    indices,links,amounts = [],[],[]
    for i,row in enumerate(weights):
        for w in row:
            if not math.isfinite(w.weight) or w.weight<0 or not 0<=w.index<joints:
                raise ValueError('Invalid skin influence at vertex '+str(i))
            if w.weight:
                indices.append(i)
                links.append(w.index)
                amounts.append(w.weight)
    sums = np.bincount(indices,weights=amounts,minlength=len(vertices))
    if min(sums)<=0:
        raise ValueError('Zero-weight vertex')
    return np.array(indices),np.array(links),np.array(amounts),float(np.max(abs(sums-1)))


def _deform(v,weights,matrices):
    i,j,w,_ = weights
    result = np.zeros((len(v),3))
    points = np.einsum('nij,nj->ni',matrices[j,:3,:],v[i])
    np.add.at(result,i,points*w[:,None])
    return result


def _mesh(ds,obj):
    b = ds.behaviour_viewer()
    bh = b.get_behaviour_by_name(obj,'MeshObject')
    if bh.is_null():
        raise ValueError('Expected MeshObject')
    mesh,dep = [ds.assets_manager().at(b.get_behaviour_asset(bh,k)) for k in ('mesh','mesh_dependency')]
    links = list(b.get_behaviour_objects_range(bh,'linked_objects'))
    inverse = np.asarray(dep.inverse_bind_matrices(),float)
    if not links or inverse.shape!=(len(links),4,4) or not np.isfinite(inverse).all():
        raise ValueError('Expected inverse binds for every linked joint')
    v = np.asarray(mesh.positions(),float)
    weights = _weights(v,dep.vertices_weights(),len(links))
    channels = [Pose._data_id(ds,o,'Joint','global_matrix') for o in links]
    bind = b.get_behaviour_data(bh,'bindShapeMatrix')
    return (v,weights,inverse,channels,bind,links)


def _meshes(ds,joints,meshes):
    b = ds.behaviour_viewer()
    if meshes is None:
        ids = [b.get_behaviour_owner(bh) for bh in b.get_behaviours('MeshObject')
               if joints.intersection(b.get_behaviour_objects_range(bh,'linked_objects'))]
    else:
        refs = [meshes] if isinstance(meshes,str) else meshes
        if not isinstance(refs,(list,tuple)):
            raise ValueError('Expected mesh names or UUIDs')
        ids = [Scene.resolve_object(r,ds) for r in refs]
    if not ids or len(set(ids))!=len(ids):
        raise ValueError('Need distinct skinned meshes on this character')
    for o in ids:
        bh = b.get_behaviour_by_name(o,'MeshObject')
        if bh.is_null() or not joints.intersection(b.get_behaviour_objects_range(bh,'linked_objects')):
            raise ValueError('Unrelated mesh')
    return {o:_mesh(ds,o) for o in ids}


def _skin(ds,items,first,last,tolerance,weight_tolerance):
    rows = []
    for obj,(v,w,inv,channels,bind,links) in items.items():
        peak = total = motion = 0.
        minimum = math.inf
        worst = None
        for f in range(first,last+1):
            # The native mesh is evaluated independently of the CPU linear blend below.
            actual = np.asarray(_core.csc().domain.calc_skinned_mesh(ds,obj,f).positions,float)
            world = np.asarray([Pose._read_value(ds,d,f) for d in channels],float)
            pred = _deform(v,w,world@inv@np.asarray(Pose._read_value(ds,bind,f),float))
            if actual.shape!=pred.shape or not np.isfinite(actual).all() or not np.isfinite(pred).all():
                raise ValueError('Invalid evaluated vertices')
            if f==first:
                baseline = actual.copy()
            motion = max(motion,float(np.linalg.norm(actual-baseline,axis=1).max()))
            minimum = min(minimum,float(actual[:,1].min()))
            err = np.linalg.norm(actual-pred,axis=1)
            idx = int(err.argmax())
            if err[idx]>peak:
                peak,worst = float(err[idx]),dict(frame=f,vertex=idx)
            total += float(err@err)
        n = len(v)*(last-first+1)
        rows.append(dict(id=str(obj),name=ds.model_viewer().get_object_name(obj),
                         vertices=len(v),samples=n,joints=len(channels),max_error=peak,
                         rms=math.sqrt(total/n),worst=worst,max_motion=motion,min_y=minimum,
                         weight_error=w[3],ok=peak<=tolerance and w[3]<=weight_tolerance))
    ok = all(r['ok'] for r in rows)
    return dict(ok=ok,status='verified' if ok else 'exceeded',meshes=rows,
                samples=sum(r['samples'] for r in rows),max_error=max(r['max_error'] for r in rows),
                max_motion=max(r['max_motion'] for r in rows),min_y=min(r['min_y'] for r in rows))


def verify_skin(first,last,*,rig=None,meshes=None,tolerance=.001,weight_tolerance=.0001):
    """Compare all evaluated vertices against weights, inverse binds and current joint matrices."""
    Timeline._range(first,last)
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    joints = set(R._skeleton(ds,rig)[2])
    return _skin(ds,_meshes(ds,joints,meshes),first,last,g.number(tolerance),g.number(weight_tolerance))


_QUAD = {'pelvis':['pelvis','hips','hip'],'chest':['chest','thorax','ribcage'],
         'neck':['neck1','neck'],'head':['head','skull']}
_QP = {'chest':'pelvis','neck':'chest','head':'neck'}
for _s in 'lr':
    for _chain,_names in [
        ('chest clavicle arm forearm carpal hand front_toe',
         ['scapula shoulder','humerus upperarm','radius forearm','carpals carpal wrist','pawf frontpaw forepaw','toesf fronttoe']),
        ('pelvis thigh calf tarsal foot toe',
         ['femur thigh','tibia shin calf','tarsals tarsal hock','pawh hindpaw backpaw','toesh hindtoe'])]:
        _roles = _chain.split()
        for _i,_words in enumerate(_names):
            _suffix = '_'+_s
            _role = _roles[_i+1]+_suffix
            _QUAD[_role] = _words.split()
            _QP[_role] = _roles[_i]+(_suffix if _i else '')
for _i in range(1,5):
    _QUAD['tail'+str(_i)] = ['tail'+str(_i)]


def _normal(name):
    return re.sub('[^a-z0-9]','',name.split(':')[-1].lower())


def _matches(name,role):
    key = _normal(name)
    if role.endswith(('_l','_r')):
        s = role[-1]
        return any(key in (a+b,b+a) for a in _QUAD[role] for b in [s,'left' if s=='l' else 'right'])
    return key in _QUAD[role]


def _resolve(paths,ref):
    ids = [o for o,p in paths.items() if ref in (str(o),p[-1],p)]
    if len(ids)!=1:
        raise ValueError('Missing or ambiguous joint: '+str(ref))
    return ids[0]


def _roles(paths,quick,kind,overrides):
    if kind=='auto':
        kind = 'quadruped' if any(_matches(p[-1],'hand_l') or _matches(p[-1],'foot_l')
                                  for p in paths.values()) else 'biped'
    if overrides is None:
        overrides = {}
    if kind not in ('biped','quadruped','custom') or not isinstance(overrides,dict):
        raise ValueError('Choose biped, quadruped or custom and supply a role dictionary')
    if kind=='biped':
        overrides = dict(overrides)
        if not quick:
            # Unrigged Mannequin files have no Quick Rig roles.
            for role,pattern in [('chest',r'spine_0*([2-9])'),('neck',r'neck_0*([1-9])')]:
                chain = sorted((len(p),p) for p in paths.values()
                               if re.fullmatch(pattern,p[-1].split(':')[-1].lower()))
                if chain and all(chain[-1][1][:n]==p for n,p in chain):
                    overrides.setdefault(role,chain[-1][1])
            for side in 'lr':
                candidates = [p for p in paths.values() if p[-1].split(':')[-1].lower()=='ball_'+side]
                if len(candidates)==1:
                    overrides.setdefault('toe_'+side,candidates[0])
        slots,amb,bad = R._slots(paths,quick,overrides)
        if amb or bad:
            raise ValueError('Resolve ambiguous or invalid roles: '+str((amb,bad)))
        parents = R._PARENT
    else:
        slots = {}
        if kind=='quadruped':
            for role in _QUAD:
                matches = [o for o,p in paths.items() if _matches(p[-1],role)]
                if role not in overrides and len(matches)>1:
                    raise ValueError('Ambiguous '+role)
                if len(matches)==1:
                    slots[role] = matches[0]
        for role,ref in overrides.items():
            if not isinstance(role,str) or not role or role.startswith('@'):
                raise ValueError('Invalid role name')
            if ref is None:
                slots.pop(role,None)
            else:
                slots[role] = _resolve(paths,ref)
        parents = _QP if kind=='quadruped' else {}
    required = {'pelvis',*parents} if kind!='custom' else {'pelvis'}
    if kind=='quadruped':
        required -= {'carpal_l','carpal_r','tarsal_l','tarsal_r','front_toe_l','front_toe_r',
                     'toe_l','toe_r','clavicle_l','clavicle_r','neck'}
    missing = sorted(required-slots.keys())
    if missing or len(set(slots.values()))!=len(slots) or len(slots)<2:
        raise ValueError('Require distinct mapped joints. Missing: '+str(missing))
    for role,obj in slots.items():
        side = re.search(r'[_\-.]([lr])$',paths[obj][-1].lower())
        if role.endswith(('_l','_r')) and side and side[1]!=role[-1]:
            raise ValueError('Crossed limb '+role)
        parent = parents.get(role)
        while parent and parent not in slots:
            parent = parents.get(parent)
        if role!='pelvis':
            path = paths[slots[parent or 'pelvis']]
            if paths[obj][:len(path)]!=path:
                raise ValueError('Wrong ancestry: '+role)
    return kind,slots


def _inspect(ds,rig,kind,overrides,reference,feet):
    Pose._frame(reference,ds)
    owner,channels,paths,parents,quick,_ = R._skeleton(ds,rig)
    kind,slots = _roles(paths,quick,kind,overrides)
    if feet is None:
        feet = [k+'_'+s for k in (['hand','foot'] if kind=='quadruped' else ['foot']) for s in 'lr']
    if (not isinstance(feet,(tuple,list)) or len(set(feet))!=len(feet) or
            not set(feet)<=slots.keys() or 'pelvis' in feet):
        raise ValueError('Provide unique support roles or an empty list')
    root = paths[slots['pelvis']]
    subtree = {o:p for o,p in paths.items() if p[:len(root)]==root}
    if len(set(map(tuple,subtree.values())))!=len(subtree):
        raise ValueError('Duplicate paths in skeleton')
    ordered = sorted(subtree,key=lambda o:(len(paths[o]),paths[o]))
    keys = {o:s for s,o in slots.items()}
    for i,obj in enumerate(ordered):
        keys.setdefault(obj,'@'+str(i))
    bind = R._reference(paths,parents,{},channels,ds,reference)
    bones = {}
    for o in ordered:
        bones[keys[o]] = dict(path=paths[o],parent=keys.get(parents[o]),
                              position=bind[o][0].tolist(),rotation=Pose._quaternion(bind[o][1]))
    report = dict(rig=str(owner),kind=kind,reference=reference,feet=list(feet),
                  roles=sorted(slots),bones=bones)
    return report,{k:o for o,k in keys.items()},channels,parents,bind


def profile(*,rig=None,kind='auto',overrides=None,reference=0,feet=None,scene=None):
    """Inspect a standing reference, hierarchy and supports. Custom roles must include pelvis."""
    return _inspect(_core.domain_scene(scene),rig,kind,overrides,reference,feet)[0]


def capture(first,last,*,rig=None,kind='auto',overrides=None,reference=0,feet=None,scene=None):
    """Capture all descendants of the motion root and evaluated world poses on inclusive frames."""
    Timeline._range(first,last)
    ds = _core.domain_scene(scene)
    Pose._frame(last,ds)
    report,slots,_,_,_ = _inspect(ds,rig,kind,overrides,reference,feet)
    samples = Sampling.capture([str(v) for v in slots.values()],first,last,space='global',scene=ds)
    rows = {s:samples['tracks'][str(o)]['values'] for s,o in slots.items()}
    return dict(format=_CLIP,profile=report,first=first,last=last,tracks=rows)


def save_clip(path,first,last,**options):
    """Write a new portable advanced clip without overwriting existing files."""
    clip = capture(first,last,**options)
    return dict(path=R._save(clip,path,False),kind=clip['profile']['kind'],
                joints=len(clip['tracks']),frames=last-first+1)


def _load(clip):
    clip = R._load(clip,_CLIP)
    Timeline._range(clip['first'],clip['last'])
    bones = clip['profile']['bones']
    if 'pelvis' not in bones or set(bones)!=set(clip['tracks']):
        raise ValueError('Incomplete track set')
    feet = clip['profile']['feet']
    if (not isinstance(feet,list) or len(feet)!=len(set(feet)) or
            not set(feet)<=bones.keys() or 'pelvis' in feet):
        raise ValueError('Invalid source supports')
    n = clip['last']-clip['first']+1
    for k,b in bones.items():
        path = b['path']
        parent = b['parent']
        if (not isinstance(path,list) or not path or not all(type(p)==str and p for p in path)
                or (k=='pelvis' and parent is not None)
                or (k!='pelvis' and (parent not in bones or bones[parent]['path']!=path[:-1]))):
            raise ValueError('Invalid joint path')
        g.vector(b['position'])
        g.quaternion(b['rotation'])
        row = clip['tracks'][k]
        if len(row['position'])!=n or len(row['rotation'])!=n:
            raise ValueError('Incomplete frames')
        for p,q in zip(row['position'],row['rotation']):
            g.vector(p)
            g.quaternion(q)
    if len({tuple(b['path']) for b in bones.values()})!=len(bones):
        raise ValueError('Repeated source joint path')
    return clip


def _links(source,target,pairs):
    a,b = source['bones'],target['bones']
    if pairs is None:
        pairs = {}
    if not isinstance(pairs,dict) or set(pairs)-b.keys():
        raise ValueError('Use target role to source role overrides')
    links = {k:k for k in b if not k.startswith('@') and k in a}
    for k,v in pairs.items():
        if v is None:
            links.pop(k,None)
        elif v not in a:
            raise ValueError('Unknown source role '+str(v))
        else:
            links[k] = v
    if links.get('pelvis')!='pelvis' or len(links)<2 or len(set(links.values()))!=len(links):
        raise ValueError('Need one-to-one roles including pelvis')
    # Exact helper paths are safe only when anchored at corresponding roots.
    by_path = {tuple(v['path'][len(a['pelvis']['path']):]):k for k,v in a.items() if k.startswith('@')}
    for k,v in b.items():
        match = by_path.get(tuple(v['path'][len(b['pelvis']['path']):]))
        if k.startswith('@') and k not in pairs and match is not None and match not in links.values():
            links[k] = match
    for k,v in links.items():
        if k=='pelvis':
            continue
        if k.endswith(('_l','_r')) and v.endswith(('_l','_r')) and k[-1]!=v[-1]:
            raise ValueError('Crossed role '+k)
        parent = b[k]['parent']
        while parent not in links:
            parent = b[parent]['parent']
        p = a[links[parent]]['path']
        if a[v]['path'][:len(p)]!=p:
            raise ValueError('Mapped hierarchy conflict at '+k)
    return links


def _scale(a,b,links):
    ratios = []
    for k in b['feet']:
        if k in links and links[k] in a['feet']:
            def height(p,s):
                return abs(p['bones']['pelvis']['position'][1]-p['bones'][s]['position'][1])
            x,y = height(a,links[k]),height(b,k)
            if min(x,y)>.0001:
                ratios.append(y/x)
    if not ratios:
        def span(p,names):
            base = p['bones']['pelvis']['position']
            return max(math.dist(base,p['bones'][s]['position']) for s in names)
        x,y = span(a,links.values()),span(b,links)
        if min(x,y)<.0001:
            raise ValueError('Cannot estimate motion scale')
        return y/x
    return float(np.median(ratios))


def _map(source,target,pairs):
    links = _links(source,target,pairs)
    return dict(format=_MAP,source=R._paths(source['bones']),target=R._paths(target['bones']),
                links=links,scale=_scale(source,target,links),feet=target['feet'],
                source_kind=source['kind'],target_kind=target['kind'],source_feet=source['feet'],
                unmapped_source=sorted(source['bones'].keys()-set(links.values())),
                unmapped_target=sorted(target['bones'].keys()-links.keys()))


def bone_map(clip,*,pairs=None,**target):
    """Pair semantic roles and exact helper paths. Overrides map destination roles to source roles."""
    return _map(_load(clip)['profile'],profile(**target),pairs)


def save_map(path,clip,**options):
    """Persist a new mapping with both skeleton path sets for subsequent validation."""
    mapping = bone_map(clip,**options)
    return dict(path=R._save(mapping,path,False),pairs=len(mapping['links']),scale=mapping['scale'])


def _axis(source,target,links,yaw):
    if yaw is not None:
        return g.rotate(np.array([0.,1.,0.]),math.radians(g.number(yaw,-36000)))
    for pair in [('thigh_l','thigh_r'),('arm_l','arm_r'),('foot_l','foot_r')]:
        if all(k in links for k in pair):
            a,b = pair
            def across(p,x,y):
                return np.subtract(p[x]['position'],p[y]['position'])
            return g.twist(np.array([0.,1.,0.]),across(source,links[a],links[b]),across(target,a,b))
    return np.eye(3)


def _bridges(bones,links):
    # Interpolate residual world rotations through extra, unbranched spine/limb joints.
    spans = {}
    for end in links:
        path = []
        k = bones[end]['parent']
        while k is not None and k not in links:
            path.append(k)
            k = bones[k]['parent']
        for i,name in enumerate(reversed(path),1):
            spans[name] = None if name in spans else (k,end,i/(len(path)+1))
    return {k:v for k,v in spans.items() if v is not None}


def _mix(left,right,u):
    q = [Pose._quaternion(R._rot(m)) for m in (left,right)]
    return g.quaternion(CurveOptimization._blend('rotation',*q,u))


def _hinges(delta,rest):
    # A bound elbow derives twist from the actual bend plane. Preserve
    # the two requested segment directions while reconstructing that plane.
    for side in ('_l','_r'):
        a,b,c = [s+side for s in ('arm','forearm','hand')]
        if not {a,b,c}<=delta.keys():
            continue
        x,y = rest[b]-rest[a],rest[c]-rest[b]
        u,v = delta[a]@x,delta[b]@y
        for role,first,second,now,other in [(a,x,y,u,v),(b,y,x,v,u)]:
            old,new = R._basis(first,second),R._basis(now,other)
            if old is not None and new is not None:
                delta[role] = new@old.T


def _motion(clip,target,links,scale,root,offset,yaw):
    if root not in ('relative','anchored','absolute','in_place'):
        raise ValueError('Choose relative, anchored, absolute or in_place')
    a,b = clip['profile']['bones'],target['bones']
    axis = _axis(a,b,links,yaw)
    offset = g.vector(offset)
    rest = {k:g.vector(v['position']) for k,v in b.items()}
    reference = {k:g.quaternion(v['rotation']) for k,v in b.items()}
    src = {k:g.quaternion(a[s]['rotation']) for k,s in links.items()}
    p0 = g.vector(a['pelvis']['position'])
    spans = _bridges(b,links)
    same_paths = R._paths(a)==R._paths(b)
    path = clip['tracks']['pelvis']['position']
    for i,p in enumerate(path):
        delta = {k:axis@g.quaternion(clip['tracks'][s]['rotation'][i])@src[k].T@axis.T
                 for k,s in links.items()}
        if target['kind']=='biped' and not same_paths:
            _hinges(delta,rest)
        for k,(start,end,u) in spans.items():
            delta[k] = _mix(delta[start],delta[end],u)
        hip = rest['pelvis']+axis@(g.vector(p)-(path[0] if root=='anchored' else p0))*scale
        if root=='absolute':
            hip = axis@g.vector(p)*scale
        if root=='in_place':
            hip[[0,2]] = rest['pelvis'][[0,2]]
        positions = {'pelvis':hip+offset}
        rotations = {}
        for k in sorted(b,key=lambda s:len(b[s]['path'])):
            parent = b[k]['parent']
            if parent is not None:
                delta.setdefault(k,delta[parent])
                vector = rest[k]-rest[parent]
                if same_paths and k in links and parent in links and a[links[k]]['parent']==links[parent]:
                    child,base = links[k],links[parent]
                    sampled = np.subtract(clip['tracks'][child]['position'][i],
                                          clip['tracks'][base]['position'][i])
                    origin = np.subtract(a[child]['position'],a[base]['position'])
                    # Preserve animated joint offsets relative to the target's own proportions.
                    if g.norm(origin)>1e-6 and g.norm(vector)>1e-6:
                        local = delta[parent].T@axis@sampled-axis@origin
                        vector = vector+g.align(axis@origin,vector)@local*(g.norm(vector)/g.norm(origin))
                positions[k] = positions[parent]+delta[parent]@vector
            rotations[k] = R._rot(delta[k]@reference[k])
        yield positions,rotations,delta


def _soles(ds,items,profile,slots):
    parts = {}
    for s in profile['feet']:
        path = profile['bones'][s]['path']
        parts[s] = {slots[k] for k,v in profile['bones'].items() if v['path'][:len(path)]==path}
    result = {}
    seen = set()
    f = profile['reference']
    for o,(v,w,inv,channels,bind,links) in items.items():
        i,j,weights,_ = w
        masks = {}
        for role,joints in parts.items():
            influences = np.array([obj in joints for obj in links])
            mask = np.bincount(i,weights=weights*influences[j],minlength=len(v))>=.5
            if mask.any():
                masks[role] = mask
                seen.add(role)
        if masks:
            matrices = np.asarray([Pose._read_value(ds,d,f) for d in channels],float)
            result[o] = masks,matrices,inv@np.asarray(Pose._read_value(ds,bind,f),float)
    if seen!=set(parts):
        raise ValueError('Missing weighted soles. Choose joint grounding or supply the foot meshes')
    return result


def _heights(ds,items,soles,profile,slots,pose=None,frame=None):
    bones = profile['bones']
    if not soles:
        def height(k):
            pos = pose[0][k] if pose else Pose.get_transform(slots[k],frame,scene=ds)['position']
            return float(pos[1]-bones[k]['position'][1])
        return {k:height(k) for k in profile['feet']}
    lookup = {o:k for k,o in slots.items()}
    heights = {}
    for o,(masks,matrices,inv) in soles.items():
        if pose is None:
            points = np.asarray(_core.csc().domain.calc_skinned_mesh(ds,o,frame).positions,float)
        else:
            v,w,_,_,_,links = items[o]
            world = matrices.copy()
            for i,joint in enumerate(links):
                if joint in lookup:
                    k = lookup[joint]
                    world[i,:3,:3] = pose[2][k]@matrices[i,:3,:3]
                    world[i,:3,3] = pose[0][k]
            points = _deform(v,w,world@inv)
        if not np.isfinite(points).all():
            raise ValueError('Invalid support points')
        for role,mask in masks.items():
            heights[role] = min(heights.get(role,math.inf),float(points[mask,1].min()))
    return heights


def _air(clip,index,scale,threshold):
    source = clip['profile']
    feet = source['feet']
    if not feet:
        raise ValueError('Source needs support roles to detect flight')
    lift = min(clip['tracks'][s]['position'][index][1]-source['bones'][s]['position'][1] for s in feet)
    return float(lift*scale) if lift>threshold else 0.


def _plan(ds,clip,target,slots,links,items,soles,first,scale,root,offset,yaw,ground,floor,flight,limit):
    poses,expected,supports = [],[],[]
    for i,pose in enumerate(_motion(clip,target,links,scale,root,offset,yaw)):
        positions,rotations,_ = pose
        if ground!='none':
            heights = _heights(ds,items,soles,target,slots,pose)
            lift = _air(clip,i,scale,flight)
            height = floor+lift
            lowest = min(heights,key=heights.get)
            dy = height-heights[lowest]
            if abs(dy)>limit:
                raise ValueError('Ground correction exceeds limit at frame '+str(first+i))
            for value in positions.values():
                value[1] += dy
            supports.append(dict(frame=first+i,lowest=lowest,lift=lift,shift=dy,target=height))
        poses.append((positions['pelvis'],rotations))
        expected.append(positions)
    return poses,expected,supports


def _outside(ds,first,last):
    frames = [f for f in range(ds.data_viewer().get_animation_size()) if not first<=f<=last]
    if not frames:
        return []
    samples = [Sampling.capture(frames=frames,space='global',channels=['position','rotation','scale'])]
    b = ds.behaviour_viewer()
    points = [str(b.get_behaviour_owner(p)) for p in b.get_behaviours('Point')]
    if points:
        samples.append(Sampling.capture(points,frames=frames,space='global',channels=['position']))
    return samples


def _preflight(ds,ctx,first,last,ids,overwrite):
    target,slots,channels,parents,bind = ctx
    size = ds.data_viewer().get_animation_size()
    if first<=target['reference']<=last:
        raise ValueError('Protect the target reference frame')
    occupied = sorted({f for i in ids for f in ds.layers_viewer().layer(i).key_frame_indices()
                       if first<=f<=last})
    if first<size:
        zones = Animation.cycle_zones(first,min(last,size-1),ids)
        if any(r['active'] or r['inactive'] for r in zones.values()):
            raise ValueError('Transfer intersects a cycle')
    if occupied and not overwrite:
        raise ValueError('Existing keys in destination: '+str(occupied[:8]))
    frames = range(min(first,size-1),min(last,size-1)+1)
    bv = ds.behaviour_viewer()
    driven = set(slots.values())
    ancestor = parents[slots['pelvis']]
    while ancestor is not None:
        driven.add(ancestor)
        ancestor = parents[ancestor]
    for o in driven:
        if not bv.get_behaviour_by_name(o,'ManipulatorLocker').is_null():
            for f in frames:
                flags = Controller.locks(o,f,ds)
                if any(any(flags[a] or ()) for a in ('rotate','translate')):
                    raise ValueError('Locked joint: '+str(o))
    return occupied


def _readback(ds,ctx,first,poses,expected,supports,items,soles,ids,position,rotation,skin_tolerance):
    profile,slots,channels,_,_ = ctx
    measured = R._measure(ds,first,poses,slots,channels)
    peak = length = ground_error = 0.
    worst = None
    contacts = []
    for i,points in enumerate(expected):
        f = first+i
        actual = {k:np.asarray(Pose._read_value(ds,channels[o]['global_position'],f),float).reshape(3)
                  for k,o in slots.items()}
        for k,p in points.items():
            err = g.norm(actual[k]-p)
            if not math.isfinite(err):
                raise ValueError('Nonfinite joint readback')
            if err>peak:
                peak,worst = err,dict(frame=f,role=k,path=profile['bones'][k]['path'])
            parent = profile['bones'][k]['parent']
            if parent:
                length = max(length,abs(g.norm(p-points[parent])-g.norm(actual[k]-actual[parent])))
        if supports:
            heights = _heights(ds,items,soles,profile,slots,frame=f)
            error = abs(min(heights.values())-supports[i]['target'])
            ground_error = max(error,ground_error)
            contacts.append(dict(frame=f,heights=heights,error=error))
    keys_ok = all(ds.layers_viewer().layer(j).is_key(f) for j in ids for f in range(first,first+len(poses)))
    skin = _skin(ds,items,first,first+len(poses)-1,skin_tolerance,.0001) if items else None
    ok = (keys_ok and max(peak,length,ground_error)<=position and measured['rotation_max']<=rotation
          and (skin is None or skin['ok']))
    return dict(**measured,ok=ok,position_max=peak,position_worst=worst,length_max=length,
                ground_error=ground_error,contacts=contacts,keys_ok=keys_ok,skin=skin)


def _run(clip,first,*,rig,kind,overrides,reference,feet,pairs,mapping,scale,root,offset,yaw,
         ground,floor,flight,limit,meshes,skin,position,rotation,skin_tolerance,overwrite,mode):
    Timeline._frame(first)
    if ground not in ('skin','joints','none') or type(skin)!=bool or type(overwrite)!=bool:
        raise ValueError('Choose skin, joints or none and boolean options')
    floor = g.number(floor,-3e38)
    flight,limit,position,rotation,skin_tolerance = map(g.number,(flight,limit,position,rotation,skin_tolerance))
    ds = _core.domain_scene()
    clip = _load(clip)
    last = first+clip['last']-clip['first']
    if last>=2147483647:
        raise ValueError('Invalid frame range')
    if mode!='verify':
        FootIK._guard()
    ctx = _inspect(ds,rig,kind,overrides,reference,feet)
    target,slots,channels,parents,bind = ctx
    source = clip['profile']
    if mapping is not None:
        if pairs is not None:
            raise ValueError('Use mapping or pairs')
        saved = R._load(mapping,_MAP)
        pairs = {k:saved['links'].get(k) for k in target['bones']}
    match = _map(source,target,pairs)
    if mapping is not None:
        if not math.isclose(saved['scale'],match['scale'],rel_tol=1e-5) or dict(saved,scale=match['scale'])!=match:
            raise ValueError('Saved map no longer matches')
    if source['kind']!=target['kind'] and pairs is None:
        raise ValueError('Review cross-kind roles and pass explicit pairs or a saved mapping')
    links = match['links']
    if ground!='none' and (not target['feet'] or set(target['feet'])-links.keys()):
        raise ValueError('Map each target support for grounding')
    scale = match['scale'] if scale is None else g.number(scale,1e-8)
    items = _meshes(ds,set(slots.values()),meshes) if skin or ground=='skin' else {}
    if any(item[1][3]>.0001 for item in items.values()):
        raise ValueError('Unnormalized mesh weights')
    soles = _soles(ds,items,target,slots) if ground=='skin' else {}
    poses,expected,supports = _plan(ds,clip,target,slots,links,items,soles,first,scale,root,
                                   offset,yaw,ground,floor,flight,limit)
    lv = ds.layers_viewer()
    ids = Timeline._layer_ids({lv.layer_id_by_obj_id(o) for o in channels},ds,writable=mode!='verify')
    report = dict(first=first,last=last,frames=len(poses),pairs=len(links),scale=scale,
                  kind=target['kind'],ground=ground,supports=supports,
                  unmapped_source=match['unmapped_source'],unmapped_target=match['unmapped_target'],
                  distributed=sorted(_bridges(target['bones'],links)),applied=False)
    if mode=='verify':
        Pose._frame(last,ds)
    else:
        report['occupied'] = _preflight(ds,ctx,first,last,ids,overwrite)
        layout = Animation._layout(ids)
        R._write(ds,first,poses,slots,channels,ids,parents,bind,True,reference,expected)
        if mode=='preview':
            return dict(report,status='preview')
    try:
        if mode=='apply':
            outside = _outside(ds,first,last)
            report['applied'] = None
            R._write(ds,first,poses,slots,channels,ids,parents,bind,False,reference,expected)
            report['applied'] = True
        report.update(_readback(ds,ctx,first,poses,expected,supports,items,soles,ids,
                                position,rotation,skin_tolerance))
        if mode=='apply':
            report['outside'] = [AnimationDiff._compare(a,Sampling.capture(
                list(a['tracks']),frames=a['frames'],space=a['space'],channels=a['channels']),
                .001,.001,.0001,1) for a in outside]
            after = Animation._layout(ids)
            report['outside_keys_ok'] = all(
                [f for f in frames if not first<=f<=last]==[f for f in after[k] if not first<=f<=last]
                for k,frames in layout.items())
            report['ok'] = report['ok'] and report['outside_keys_ok'] and all(v['ok'] for v in report['outside'])
    except Exception as exc:
        if mode!='apply':
            raise
        return dict(report,ok=False,status='partial',error=str(exc))
    report['status'] = 'verified' if report['ok'] else ('partial' if mode=='apply' else 'exceeded')
    return report


def transfer(clip,first,*,rig=None,kind='auto',overrides=None,reference=0,feet=None,
             pairs=None,mapping=None,scale=None,root='relative',offset=(0,0,0),yaw=None,
             ground='skin',floor=0.,flight=.5,limit=30.,meshes=None,skin=True,
             position=.05,rotation=.1,skin_tolerance=.001,overwrite=False,apply=False):
    """Preview or bake reference-relative world rotations, scaled root and automatic support height."""
    if type(apply)!=bool:
        raise ValueError('apply must be boolean')
    args = locals().copy()
    args.pop('apply')
    return _run(**args,mode='apply' if apply else 'preview')


def verify(clip,first,*,rig=None,kind='auto',overrides=None,reference=0,feet=None,
             pairs=None,mapping=None,scale=None,root='relative',offset=(0,0,0),yaw=None,
             ground='skin',floor=0.,flight=.5,limit=30.,meshes=None,skin=True,
             position=.05,rotation=.1,skin_tolerance=.001):
    """Recompute targets from the protected reference and independently read bones, feet and skin."""
    return _run(**locals(),overwrite=False,mode='verify')


def transfer_from_tab(source_tab,source_first,source_last,first,*,source_options=None,**options):
    """Read a different open tab without switching it. Apply only to the active target."""
    Timeline._frame(source_tab,'source_tab')
    source = Scene._tab(source_tab)
    if source==_core.view_scene():
        raise ValueError('Use capture for the active scene')
    clip = capture(source_first,source_last,scene=source,**(source_options or {}))
    return transfer(clip,first,**options)
