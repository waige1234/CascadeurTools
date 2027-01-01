"""Character rig generation and Quick Rigging template workflows.

Version-specific algorithms are delegated to the installed official scripts.
Sources: rig_mode/on.py and off.py, prototypes/rigs/rig_tool.py,
rigging/rig.py, csc.tools.RiggingWindow. No automatic skeleton-name guesses.
"""
import json
import math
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


def _resolve_rows(rows, ds, objects=None):
    if objects is None:
        objects = Skeleton.objects(limit=len(ds.model_viewer().get_objects()) or 1, scene=ds)['items']
    by_id = {o['id']: o for o in objects}
    paths = {}
    for obj in objects:
        if 'Joint' not in obj['behaviours']:
            continue
        names, seen = [], set()
        key = obj['id']
        while obj is not None:
            if obj['id'] in seen:
                raise ValueError('Cyclic hierarchy')
            seen.add(obj['id'])
            names.append(obj['name'])
            obj = by_id.get(obj['parent'])
        paths[key] = names[::-1]
    missing, ambiguous, resolved = [], [], []
    for row in rows:
        target = [*row.get('Joint path', []), row['Joint name']]
        matches = [k for k,p in paths.items() if p[-len(target):] == target]
        if len(matches) != 1:
            (missing if not matches else ambiguous).append('/'.join(target))
        else:
            resolved.append(matches[0])
    return dict(total=len(rows), matched=len(resolved), missing=missing, ambiguous=ambiguous), resolved


def _match_rows(rows, ds, objects=None):
    return _resolve_rows(rows, ds, objects)[0]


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


def _source(path, content, overrides):
    source = 'explicit'
    if path is None and content is None:
        guess = infer_template(overrides)
        if not guess['ready']:
            raise ValueError('Unresolved biped slots; inspect Rigging.infer_template()')
        content, source = guess['template'], guess['source']
    elif overrides:
        raise ValueError('Use overrides only with inferred templates')
    encoded, rows = _quick_data(path,content)
    match, ids = _resolve_rows(rows,_core.domain_scene())
    if match['matched']!=len(rows):
        raise ValueError('Quick Rig joint path mismatch: '+str(match))
    return source, encoded, rows, ids


def _hinges(positions):
    """Match the biped generator's Y-up signed hinge test (scene units)."""
    import numpy as np
    def unit(v):
        length = np.linalg.norm(v)
        if not np.isfinite(length) or length < 1e-7:
            raise ValueError('Degenerate limb or shoulder direction')
        return v / length
    front = unit(np.cross([0,1,0],positions['arm_r']-positions['arm_l']))
    result = {}
    for side in ('_l','_r'):
        for chain,sign in [(('thigh','calf','foot'),1),(('arm','forearm','hand'),-1)]:
            a,b,c = [positions[name+side] for name in chain]
            line = unit(c-a)
            offset = b-a-line*((b-a)@line)
            depth = float(sign*(offset@front))
            result[chain[1]+side] = dict(depth=depth,safe=bool(np.linalg.norm(offset)<.2 or depth>0))
    return result


def _bind_matrices(inverse):
    import numpy as np
    arr = np.asarray(inverse,float)
    if (arr.ndim!=3 or arr.shape[1:]!=(4,4) or not len(arr) or not np.isfinite(arr).all()
            or not np.allclose(arr[:,3,:],[0,0,0,1],atol=1e-5)):
        raise ValueError('Invalid inverse bind matrices')
    rot = arr[:,:3,:3]
    if (not np.allclose(rot.transpose(0,2,1)@rot,np.eye(3),atol=1e-4)
            or np.any(np.linalg.det(rot)<=0)):
        raise ValueError('Require rigid, non-reflected inverse binds')
    return np.linalg.inv(arr)


def _ancestors(key,parents):
    seen = {key}
    while parents.get(key) is not None:
        key = parents[key]
        if key in seen:
            raise ValueError('Cyclic joint hierarchy')
        seen.add(key)
        yield key


def _check_chains(slots,parents):
    for suffix in ('_l','_r'):
        for chain in (('thigh','calf','foot'),('arm','forearm','hand')):
            a,b,c = [slots[k+suffix] for k in chain]
            if a not in _ancestors(b,parents) or b not in _ancestors(c,parents):
                raise ValueError('Expected same-side joint ancestry for '+chain[1]+suffix)


def _leg_offset(rest,motion):
    """Match tiny bind length errors only on essentially rigid, extended legs."""
    import numpy as np
    lengths = np.linalg.norm(np.diff(rest,axis=0),axis=1)
    total = float(lengths.sum())
    tolerance = min(.001,total*1.e-5)
    if min(lengths)<1.e-6 or len(motion)<2:
        return None
    measured = np.linalg.norm(np.diff(motion,axis=1),axis=2)
    if np.abs(measured-lengths).max()>tolerance:
        return None  # Never compensate animated stretch or a different rest skeleton.
    span = np.linalg.norm(motion[:,2]-motion[:,0],axis=1)
    # The knee may be offset along the hinge axis. Use a scale-relative
    # extension test instead of assuming the joint lies on the hinge plane.
    sums = measured.sum(axis=1)
    frames = np.flatnonzero(span>=sums*(1.-1.e-4))
    if not len(frames):
        return None
    # Minimax length for multiple near-straight samples. A conflicting set
    # must not trade one extended pose for a worse one elsewhere.
    deltas = sums[frames]-total
    if deltas.min()<=0<=deltas.max():
        return None
    # Intersect the minimax shift with every sample's non-worsening
    # interval. A single small same-sign residual need not cancel the
    # entire calibration on a long extension.
    magnitude = np.abs(deltas)
    delta = math.copysign(min(float(magnitude.min()+magnitude.max())*.5,
                              float(magnitude.min())*2),float(deltas[0]))
    if not math.isfinite(delta) or abs(delta)>tolerance or abs(delta)<total*1.e-7:
        return None
    return dict(frame=int(frames[np.argmax(span[frames]/sums[frames])]),
                samples=len(frames),length_delta=delta)


def _calibrate_legs(reference,slots,parents,tracks):
    """Translate only the temporary foot subtree. No animation or skin asset writes."""
    import numpy as np
    changes = {}
    for side in ('_l','_r'):
        a,b,c = [slots[name+side] for name in ('thigh','calf','foot')]
        rest = np.array([reference[k][:3,3] for k in (a,b,c)])
        motion = np.stack([tracks[k]['values']['position'] for k in (a,b,c)],axis=1)
        correction = _leg_offset(rest,motion)
        if correction is None:
            continue
        branch = [k for k in reference if k==c or c in _ancestors(k,parents)]
        direction = rest[2]-rest[1]
        shift = direction/np.linalg.norm(direction)*correction['length_delta']
        for key in branch:
            reference[key][:3,3] += shift
        changes['calf'+side] = dict(correction,joint=b,foot=c,shift=shift.tolist(),moved=len(branch))
    return changes


def _reach_offset(source, current, knee=False, rest_length=None):
    """Estimate the axial shift needed to recover a near-extended hinge."""
    import numpy as np
    a,b,c = np.asarray(source,float)
    x,y,z = np.asarray(current,float)
    if not np.isfinite([a,b,c,x,y,z]).all():
        return None
    norm = np.linalg.norm
    u,v = norm(x-y),norm(y-z)
    length = u+v
    span = norm(z-x)
    limit = min(.0005, length*1.e-5)
    if (min(u,v)<1.e-5 or span<length*.9999 or norm(c-a)<length*.99985
            or max(abs(norm(b-a)-u),abs(norm(c-b)-v),norm(a-x),norm(c-z))>limit):
        return None
    axis = (z-x)/span
    height = norm(np.cross(b-a,c-a))/norm(c-a)
    actual = norm(np.cross(y-x,axis))
    # With cosine law near extension, rounding the wrist to one float32
    # coordinate can shift the solved elbow by hundredths of a scene unit.
    delta = (actual**2-height**2)*.5*(1/u+1/v)
    if not np.isfinite(delta) or abs(delta)>limit:
        return None
    # A knee may be offset sideways from its hinge plane. Its radial height
    # can remain nearly constant even as the bend changes. Only consider
    # knees already identified by the multi-frame bind calibration.
    if knee:
        if norm(y-b)<.005 or (delta<0 and abs(delta)<length*1.e-7):
            return None
    elif abs(height-actual)<.0038 or abs(height-actual)<.8*norm(y-b):
        return None
    elif delta<0 and abs(delta)<length*5.e-7:
        # Beyond full extension the elbow stops responding until the wrist
        # crosses the reach limit. Estimate the excess from other frames.
        if actual>length*1.e-5:
            # Still bending. A tiny inward shift is meaningful when it
            # crosses a representable wrist coordinate on a rigid chain.
            if rest_length is None or not math.isfinite(rest_length) or abs(length-rest_length)>limit:
                return None
            return axis,float(delta),float(limit)
        if (rest_length is None or not np.isfinite(rest_length)
                or not 0 < length-rest_length < limit):
            return None
        delta -= length-rest_length
        if not np.isfinite(delta) or abs(delta)>limit:
            return None
    elif delta>0 and (c-z)@axis>0:
        # When a rounded wrist already lags the reference, approach the
        # analytic solution from below by one projected coordinate step.
        quantum = np.abs(axis) @ np.abs(np.spacing(z.astype(np.float32)))
        if norm(c-z)>=quantum>0 and delta>2*quantum:
            delta -= quantum
    return axis,float(delta),float(limit)


def _rigid_length(samples):
    """Estimate reach from a rigid majority. Decline stretching or short clips."""
    import numpy as np
    if len(samples)<5:
        return None
    lengths = np.linalg.norm(np.diff(np.asarray(samples,float),axis=1),axis=2)
    median = np.median(lengths,axis=0)
    if (not np.isfinite(lengths).all() or min(median)<=1.e-5 or
            np.any(abs(lengths-median)>np.minimum(.0005,median*1.e-5))):
        return None
    return float(np.median(lengths.sum(axis=1)))


def _tip_drivers(ds,tip):
    from . import Actions
    bv = ds.behaviour_viewer()
    boxes = []
    for bh in bv.get_behaviours('RigAdditionalInfo'):
        joint = bv.get_behaviour_reference(bh,'joint')
        if not joint.is_null() and str(bv.get_behaviour_owner(joint))==tip:
            boxes.append(bv.get_behaviour_owner(bh))
    if len(boxes)!=1:
        return None
    try:
        return Actions._box_points(bv,boxes[0])
    except ValueError:
        return None  # This template did not generate a complete tip triangle.


def _order_reach(prepared):
    """Evaluate the smaller outward adjustment last when both arms extend together."""
    paired = {}
    result = list(prepared)
    for i,item in enumerate(prepared):
        f = item[2]
        delta = item[5][1]
        if delta<=0:
            continue
        if f in paired:
            j = paired[f]
            if result[j][5][1]<delta:
                result[i],result[j] = result[j],result[i]
        else:
            paired[f] = i
    return result


def _refine_reach(baseline,chains,knee=False,*,fine=False,asymmetric=False,polish=False):
    """Translate only keyed, unlocked tip triangles. Keep the input clip as reference."""
    from . import Pose, IK, Sampling, AnimationDiff, Actions
    import numpy as np
    if not chains:
        return []
    ds = _core.domain_scene()
    current = Sampling.capture([key for keys in chains.values() for key in keys],space='global')['tracks']
    prepared = []
    for side,keys in chains.items():
        def positions(tracks,f):
            return [tracks[k]['values']['position'][f] for k in keys]
        drivers = _tip_drivers(ds,keys[2])
        if not drivers:
            continue
        rest = None if knee else _rigid_length([positions(current,f) for f in baseline['frames']])
        for f in baseline['frames']:
            goal = positions(baseline['tracks'],f)
            actual = positions(current,f)
            reach = _reach_offset(goal,actual,knee,rest)
            if reach is None:
                continue
            pose = IK._Pose(f)
            try:
                tri = pose.triangle(drivers)
                pose._validate_tracks(tri,False)
            except ValueError:
                continue
            if np.linalg.norm(pose.initial[tri[0]]-actual[2])>.001:
                continue
            axis,shift,limit = reach
            collapsed = not knee and shift<0 and np.linalg.norm(
                np.cross(np.subtract(actual[1],actual[0]),axis))<limit*2
            prepared.append((side,keys,f,pose,tri,reach,collapsed))
    if not prepared:
        return []
    if polish:
        prepared = _order_reach(prepared)
    IK._ready(ds)
    _core._check_relaxation()
    Actions._ik_unique_frames(ds.behaviour_viewer(),[])
    def correct(model,update,su):
        rows = []
        for side,keys,f,pose,tri,(axis,shift,limit),collapsed in prepared:
            def apply(offset):
                writes = [(pose.data[k],Pose._vector(pose.initial[k]+axis*offset)) for k in tri]
                Pose._apply_transforms(ds,model,su,f,writes)
            def error():
                def diff(key,ch):
                    ref = baseline['tracks'][key]['values'][ch][f]
                    return AnimationDiff._distance(ch,ref,Pose.get_transform(key,frame=f)[ch])
                return [diff(k,ch) for k in keys[1:] for ch in ('position','rotation')]
            before = error()
            chosen = 0.
            best = before
            last = None
            # Evaluate a bounded neighborhood around the analytic estimate.
            # Require simultaneous position and rotation improvement.
            steps = (0,1,-1,2,-2,3,-3,4,-4)
            step_size = limit * .04
            goal_error = .001 if knee else .002
            if asymmetric and shift>0:
                a,b,c = [np.asarray(baseline['tracks'][k]['values']['position'][f]) for k in keys]
                # A nearly collinear reference can change branch after float32
                # re-evaluation on load. Approach the reach boundary from the
                # extended side, allowing one projected coordinate of slack.
                if np.linalg.norm(np.cross(b-a,c-a))<limit*np.linalg.norm(c-a):
                    quantum = float(np.abs(axis) @ np.abs(np.spacing(c.astype(np.float32))))
                    steps = (max(1,min(4,math.ceil(quantum/step_size))),)+steps
            if collapsed:
                steps = [0]+[n*i for i in range(1,13) for n in (-1,1)]
                step_size = limit * .008
                goal_error = .004
            for step in steps:
                trial = shift + step * step_size
                if abs(trial)>limit:
                    continue
                apply(trial)
                last = trial
                errors = error()
                if (errors[0]<best[0] and errors[1]<best[1] and
                        errors[2]<limit and errors[3]<.002):
                    best,chosen = errors,trial
                    if best[0]<goal_error:
                        break
            if chosen!=last:
                apply(chosen)
            rows.append(dict(side=side,frame=f,offset=chosen,before=before,trial=best))
        return rows
    rows = _core.edit('Refine extended knees' if knee else 'Refine extended elbows',correct,ds)
    if fine and not knee:
        # A nearly straight elbow may settle on a different solution when
        # committed. Re-evaluate the final pose, always using the same origin.
        for row,(_,keys,f,pose,tri,(axis,shift,limit),collapsed) in zip(rows,prepared):
            if not collapsed:
                continue
            def observed():
                return [AnimationDiff._distance(ch,baseline['tracks'][k]['values'][ch][f],
                        Pose.get_transform(k,frame=f)[ch]) for k in keys[1:] for ch in ('position','rotation')]
            best = observed()
            if best[0]<.005 or not row['offset']:
                continue
            origin = chosen = row['offset']
            def write(offset):
                def adjust(model,update,su):
                    writes = [(pose.data[k],Pose._vector(pose.initial[k]+axis*offset)) for k in tri]
                    Pose._apply_transforms(ds,model,su,f,writes)
                _core.edit('Check extended elbow at commit',adjust,ds)
            last = chosen
            for n in (-3,3,-1,1,-2,2,-4,4):
                trial = origin+n*limit*.008
                if not -limit<=trial<0:
                    continue
                write(trial)
                last = trial
                actual = observed()
                if (actual[0]<best[0] and actual[1]<best[1] and
                        actual[2]<limit and actual[3]<.002):
                    best,chosen = actual,trial
                    if best[0]<.004:
                        break
            if last!=chosen:
                write(chosen)
            row.update(offset=chosen,initial_offset=origin)
    return rows


def _bind_plan(encoded,rows,ids):
    from . import Controller, Sampling, Timeline, Pose
    from common.math_operations import get_pos_rot_from_matrix
    import numpy as np
    data = json.loads(encoded)
    if data['Document'][0].get('Title')!='Body' or not data.get('Settings',{}).get('Is create layers',True):
        raise ValueError('Require a biped Body template with layer creation')
    # The twist sections repeat Body slot names for different joints.
    n = sum(len(s['Names']) for s in data['Document'][0]['Sections'])
    slots = {r['Bone name']:k for r,k in zip(rows[:n],ids)}
    required = {a+'_'+s for a in ('arm','forearm','hand','thigh','calf','foot') for s in 'lr'}
    if not required<=slots.keys() or len(slots)!=n or len(set(slots.values()))!=n:
        raise ValueError('Need distinct, complete left and right limb assignments')
    ds = _core.domain_scene()
    bv,lv = ds.behaviour_viewer(), ds.layers_viewer()
    joints = {bv.get_behaviour_owner(b) for b in bv.get_behaviours('Joint')}
    def parent(o):
        b = bv.get_behaviour_by_name(o,'Basic')
        return None if b.is_null() else bv.get_behaviour_object(b,'parent')
    if sum(parent(o) not in joints for o in joints)!=1:
        raise ValueError('Bind pose requires one connected joint hierarchy')
    parents = {str(o):str(parent(o)) for o in joints}
    _check_chains(slots,parents)
    layers = {lv.layer_id_by_obj_id(o) for o in joints}
    meshes,props,candidates,unlinked = [],[],[],[]
    for b in bv.get_behaviours('MeshObject'):
        obj = bv.get_behaviour_owner(b)
        links = list(bv.get_behaviour_objects_range(b,'linked_objects'))
        if not links or links==[obj]:
            p = parent(obj)
            if p is None or p.is_null():
                unlinked.append(obj)
            continue
        if not set(links)<=joints or len(set(links))!=len(links):
            raise ValueError('Expected unique joint links on a single character')
        meshes.append(str(obj))
        layers.add(lv.layer_id_by_obj_id(obj))
        if set(ids)<=set(map(str,links)):
            candidates.append((len(links),str(obj),links,b))
    Timeline._layer_ids(layers,ds,writable=True)
    for obj in unlinked:
        if lv.layer_id_by_obj_id(obj) not in layers:
            continue
        if (not bv.get_behaviour_by_name(obj,'ManipulatorLocker').is_null()
                and any(any(flags or ()) for f in range(ds.data_viewer().get_animation_size())
                        for flags in Controller.locks(obj,f,ds).values())):
            raise ValueError('Separate locked props before rigging')
        props.append(str(obj))
    if not candidates:
        raise ValueError('Need one primary skin covering every template joint')
    candidates.sort(key=lambda x:-x[0])
    if len(candidates)>1 and candidates[0][0]==candidates[1][0]:
        raise ValueError('Ambiguous primary skin')
    count,primary,links,beh = candidates[0]
    dep = bv.get_behaviour_asset(beh,'mesh_dependency')
    if dep.is_null():
        raise ValueError('Missing mesh dependency')
    matrices = _bind_matrices(ds.assets_manager().at(dep).inverse_bind_matrices())
    if len(matrices)!=count:
        raise ValueError('Incomplete inverse binds')
    reference = dict(zip(map(str,links),matrices))
    motion = Sampling.capture(list(slots.values()),space='global',channels=['position'])['tracks']
    changes = _calibrate_legs(reference,slots,parents,motion)
    after = _hinges({s:reference[k][:3,3] for s,k in slots.items()})
    if not all(r['safe'] for r in after.values()):
        raise ValueError('Unsafe rest-pose hinge: '+str(after))
    try:
        before = _hinges({s:np.array(motion[k]['values']['position'][0]) for s,k in slots.items()})
    except ValueError:
        before = None  # Even a degenerate first frame can have a usable skin.
    props_base = None
    if props:
        if any(lv.layer(i).header.name=='Props' for i in lv.all_layer_ids()):
            raise ValueError('Separate props explicitly, Props already exists')
        props_base = Sampling.capture(props,space='global',channels=['position','rotation','scale'])
        if any(v!=curve[0] for t in props_base['tracks'].values()
               for curve in t['values'].values() for v in curve):
            raise ValueError('Separate animated props before rigging')
    transforms = []
    for k,m in reference.items():
        p,r = get_pos_rot_from_matrix(m)
        transforms.append(dict(object=k,space='global',position=_core.jsonable(p),rotation=Pose._quaternion(r)))
    arms = {side:[slots[n+'_'+side] for n in ('arm','forearm','hand')] for side in 'lr'}
    legs = {s:[slots[n+'_'+s] for n in ('thigh','calf','foot')] for s in 'lr'
            if changes.get('calf_'+s,{}).get('samples',0)>1}
    plan = dict(primary=primary,bind_joints=count,meshes=meshes,props=props,arms=arms,
                knees={s:[slots[n+'_'+s] for n in ('thigh','calf','foot')] for s in 'lr'},
                calibrated_legs=legs,
                leg_calibration=changes,torso_joints=[slots['arm_l'],slots['arm_r']],
                hinges_before=before,hinges_bind=after,feet=[slots['foot_l'],slots['foot_r']])
    return plan,transforms,props_base


def bind_plan(path=None, content=None, overrides=None):
    """Preview biped skin, hinge directions and static props for use_bind_pose=True."""
    before = status()
    if before['rig_mode'] or before['rigs'] or not before['joint_count']:
        raise ValueError('Requires an unrigged skeleton')
    source,encoded,rows,ids = _source(path,content,overrides)
    return dict(_bind_plan(encoded,rows,ids)[0],source=source,matched=len(ids))


def _prepare_bind(encoded,rows,ids):
    from . import AnimationDiff, IK, IKConstraints, Sampling, Timeline
    ds = _core.domain_scene()
    if (_core.csc().additive_layers.get_manager(ds).get_stacked_layers_count()
            or IKConstraints._busy() or IKConstraints.status()['active']):
        raise ValueError('Require an idle character without active IK or additive layers')
    # Reject an incompatible solver before separating props or entering the
    # native rigging tool. The final hand/foot corrections also use this gate.
    IK._ready(ds)
    plan,spec,props = _bind_plan(encoded,rows,ids)
    baseline = {space:Sampling.capture(space=space,channels=['position','rotation','scale'])
                for space in ('global','local')}
    context = dict(plan=plan,spec=spec,props=props,baseline=baseline,timeline=Timeline.info())
    if props:
        lv = ds.layers_viewer()
        objects = Skeleton.resolve_many(plan['props'],ds)
        created = []
        def separate(model,update,su):
            target = model.layers_editor().create_layer('Props',lv.root_id(),None)
            created.append(str(target))
            model.move_obj_ids_in_layers(objects,target)
        _core.edit('Separate static props before Quick Rig',separate,ds)
        plan['props_layer'] = created[0]
        if (any(str(lv.layer_id_by_obj_id(o))!=created[0] for o in objects)
                or not AnimationDiff.check(props,position=0,rotation=0,scale=0)['ok']):
            raise RuntimeError('Prop separation changed transforms or membership. Inspect before continuing')
    return context


def _set_reference(context):
    # enter() has already preserved the original animation in RiggingModeTool.
    # Set only its temporary reference pose, leaving the stored take intact.
    from . import Pose, Sampling, AnimationDiff
    spec = context['spec']
    Pose.set_transforms(spec,0)
    pose = Sampling.capture([r['object'] for r in spec],frames=[0],space='global',
                            channels=['position','rotation'])
    for row in spec:
        values = pose['tracks'][row['object']]['values']
        if any(AnimationDiff._distance(c,v[0],row[c])>.001 for c,v in values.items()):
            raise RuntimeError('Bind reference did not evaluate as requested. Inspect rig mode')


def _verify_bind(context):
    from . import AnimationDiff, Sampling, Timeline, _state
    timeline = context['timeline']
    if Timeline.info()['frame_count']!=timeline['frame_count']:
        raise ValueError('Animation length changed')
    fields = ('first','last','visible_first','visible_last')
    if any(Timeline.info()[k]!=timeline[k] for k in fields):
        _state._restore_bounds(timeline)
    current = Timeline.info()
    ok = all(current[k]==timeline[k] for k in (*fields,'frame'))
    plan = context['plan']
    lv = _core.domain_scene().layers_viewer()
    layers = {k:lv.layer_id_by_obj_id(Skeleton.resolve(k)) for k in plan['meshes']+plan['props']}
    torso = {lv.layer_id_by_obj_id(Skeleton.resolve(k)) for k in plan['torso_joints']}
    ok &= len(torso)==1 and all(layers[k] in torso for k in plan['meshes'])
    if context['props']:
        joint_layers = {lv.layer_id_by_obj_id(Skeleton.resolve(k)) for k in context['baseline']['local']['tracks']}
        ok &= all(str(layers[k])==plan['props_layer'] and layers[k] not in joint_layers for k in plan['props'])
        ok &= AnimationDiff.check(context['props'],position=0,rotation=0,scale=0)['ok']
    report = dict(plan,timeline=current,layers={k:lv.layer(i).header.name for k,i in layers.items()})
    for space,base in context['baseline'].items():
        after = Sampling.capture(space=space,channels=base['channels'])
        # A generated rig may replace data channels. Require identical objects,
        # parent links and frame indices, then compare values by persistent ID.
        if (base['tracks'].keys()!=after['tracks'].keys() or base['frames']!=after['frames']
                or any(r['parent']!=after['tracks'][k]['parent'] or r['name']!=after['tracks'][k]['name']
                       for k,r in base['tracks'].items())):
            raise ValueError('Changed joint identity or parent')
        def measure(left,right,rotation):
            return AnimationDiff._compare(left,right,position=.1,rotation=rotation,scale=.0001,limit=1)
        full = measure(base,after,.2 if space=='local' else .1)
        feet = measure(*(Sampling._subset(s,plan['feet'],None) for s in (base,after)),
                       rotation=.1 if space=='local' else .01)
        ok &= full['ok'] and feet['ok']
        report[space] = dict(joints=full['metrics'],feet=feet['metrics'])
        if plan['leg_calibration']:
            knees = [v['joint'] for v in plan['leg_calibration'].values()]
            leg = measure(*(Sampling._subset(s,knees,None) for s in (base,after)),
                          rotation=.2 if space=='local' else .1)
            report[space]['calibrated_knees'] = leg['metrics']
        elbows = [chain[1] for chain in plan['arms'].values()]
        arm = measure(*(Sampling._subset(s,elbows,None) for s in (base,after)),
                      rotation=.2 if space=='local' else .1)
        report[space]['forearms'] = arm['metrics']
        if space!='global':
            continue
        for group,chains in [('arm_corrections',plan['arms']),('knee_corrections',plan['calibrated_legs'])]:
            checks = []
            for row in context[group]:
                f = row['frame']
                keys = chains[row['side']]
                def observed(k,ch):
                    return AnimationDiff._distance(ch,base['tracks'][k]['values'][ch][f],
                                                   after['tracks'][k]['values'][ch][f])
                errors = [observed(k,ch) for k in keys[1:] for ch in ('position','rotation')]
                # Committing can recalculate a nearly straight hinge. Check
                # the committed clip, including the wrist or foot, after the solve.
                valid = (errors[0]<=row['before'][0]+.001 and errors[1]<=row['before'][1]+.003
                         and errors[2]<=.001 and errors[3]<=.005)
                checks.append(dict(row,observed=errors,ok=valid))
                ok &= valid
            report[group] = checks
    return dict(report,ok=ok)


def _hinge_sides(value):
    if value not in ('hinge','left','right','both'):
        raise ValueError('Use hinge, left, right or both for free_knees or free_elbows')
    return {'hinge':'','left':'l','right':'r','both':'lr'}[value]


def _separate_hinges(plan,knees,elbows):
    """Keep independent upper/lower roll controls when generating the native rig."""
    from . import Pose
    import numpy as np
    bv = _core.domain_scene().behaviour_viewer()
    def linked(t,k):
        bh = bv.get_behaviour_reference(t,k)
        if bh.is_null():
            raise ValueError('Missing hinge prototype link: '+k)
        return bv.get_behaviour_owner(bh)
    def pos(obj):
        return np.array(Pose.get_transform(obj,frame=0)['position'],float)
    links = {}
    for t in bv.get_behaviours('TechnicalLinks'):
        joint = bv.get_behaviour_reference(t,'joint')
        if not joint.is_null():
            links.setdefault(str(bv.get_behaviour_owner(joint)),[]).append(t)
    writes,pairs = [],{}
    for group,side in [('knees',s) for s in knees]+[('arms',s) for s in elbows]:
        upper,lower,_ = plan[group][side]
        if any(len(links.get(k,()))!=1 for k in (upper,lower)):
            raise ValueError('Expected unique hinge prototypes')
        proximal,distal = links[upper][0],links[lower][0]
        a,b = (linked(t,'additional_point') for t in (proximal,distal))
        v = pos(a)-pos(linked(proximal,'direction_point'))
        # The bundled proxy reader merges additional points closer than
        # 0.01 units. Extend the radius, retaining its original direction.
        if (a==b or not np.isfinite(v).all() or np.linalg.norm(v)<.2 or
                np.linalg.norm(pos(a)-pos(b))>=.01):
            raise ValueError('Expected distinct, coincident hinge prototypes of sufficient size')
        writes.append(dict(object=a,position=(pos(a)+.12*v).tolist()))
        pairs[group,side] = a,b
    if len(set(obj for pair in pairs.values() for obj in pair))!=2*len(pairs):
        raise ValueError('Overlapping hinge prototypes')
    Pose.set_transforms(writes,frame=0)
    gaps = {s:float(np.linalg.norm(pos(a)-pos(b))) for s,(a,b) in pairs.items()}
    if any(not math.isfinite(x) or x<=.01 for x in gaps.values()):
        raise RuntimeError('Hinge prototype separation failed. Inspect rig mode before continuing.')
    for key,group in [('free_knees','knees'),('free_elbows','arms')]:
        if any(g==group for g,s in gaps):
            plan[key] = {s:d for (g,s),d in gaps.items() if g==group}


def auto_rig(path=None, content=None, overrides=None, allow_hinge_warnings=False, create_autoposing=None,
             use_bind_pose=False, *, free_knees='hinge', free_elbows='hinge'):
    """Build a rig, optionally using a skinned biped's rest pose and checking its motion."""
    from . import _host
    sides,elbows = _hinge_sides(free_knees),_hinge_sides(free_elbows)
    if (sides or elbows) and use_bind_pose is not True:
        raise ValueError('Independent rotation requires use_bind_pose=True')
    if not isinstance(allow_hinge_warnings,bool):
        raise ValueError('Expected boolean allow_hinge_warnings')
    if create_autoposing is not None and not isinstance(create_autoposing,bool):
        raise ValueError('Expected boolean create_autoposing')
    before = status()
    if before['rig_mode'] or before['rigs'] or not before['joint_count'] or _host.dialog():
        raise ValueError('Requires an unrigged active skeleton with no pending dialog')
    if type(use_bind_pose) is not bool:
        raise ValueError('Expected boolean use_bind_pose')
    source,encoded,rows,ids = _source(path,content,overrides)
    if use_bind_pose:
        context = _prepare_bind(encoded,rows,ids)
    enter()
    if use_bind_pose:
        _set_reference(context)
    create_from_template(content=encoded)
    dialog = _host.dialog()
    if dialog:
        if use_bind_pose or not allow_hinge_warnings or not _hinge_warning(dialog):
            return dict(status='blocked',dialog=dialog,source=source,rig_mode=True)
        _host.respond(dialog,'Continue')
    count = status()['prototype_count']
    if count < 1 or _host.dialog():
        raise RuntimeError('No confirmed prototypes; inspect active rig mode before proceeding')
    if create_autoposing is not None:
        configure(create_autoposing=create_autoposing)
    if sides or elbows:
        _separate_hinges(context['plan'],sides,elbows)
    observed = finish()
    if len(observed['rigs'])!=1 or observed['joint_count']!=before['joint_count']:
        raise RuntimeError('Final rig or joint count mismatch')
    result = dict(status='completed',source=source,prototypes=count,matched=len(rows),
                  warning=dialog[0] if dialog else None,observed=observed)
    if use_bind_pose:
        try:
            baseline = context['baseline']['global']
            arms = {s:k for s,k in context['plan']['arms'].items() if s not in elbows}
            context['arm_corrections'] = _refine_reach(baseline,arms,fine=bool(sides),
                                                       asymmetric=len(sides)==1,
                                                       polish=not sides and not elbows)
            hinges = {s:k for s,k in context['plan']['calibrated_legs'].items() if s not in sides}
            context['knee_corrections'] = _refine_reach(baseline,hinges,True)
            result['bind'] = _verify_bind(context)
            if not result['bind']['ok']:
                result.update(status='partial',applied=True)
        except Exception as exc:
            result.update(status='partial',applied=True,error=str(exc))
    return result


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
