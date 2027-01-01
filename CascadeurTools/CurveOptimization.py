"""Bounded filtering and shared-key reduction, with explicit live writes and readback."""
import math
from . import (Animation, AnimationDiff as D, AnimationQuality as Q, AutoPhysics, Controller,
               IKConstraints, Keyframe, Pose, Sampling, Timeline, _core)


def _blend(ch, a, b, t):
    if ch != 'rotation':
        return [x+(y-x)*t for x,y in zip(a,b)]
    a,b = Q._unit(a),Q._unit(b)
    dot = sum(x*y for x,y in zip(a,b))
    if dot < 0:
        b = [-y for y in b]
    angle = math.acos(min(1,abs(dot)))
    if angle < 1e-7:
        return Q._unit([x+(y-x)*t for x,y in zip(a,b)])
    return Q._unit([x*math.sin((1-t)*angle)+y*math.sin(t*angle) for x,y in zip(a,b)])


def _protect(frames, protected):
    if len(frames)<3 or frames != list(range(frames[0],frames[-1]+1)):
        raise ValueError('Use at least three consecutive frames')
    keep = {frames[0],frames[-1]}
    if protected is not None:
        if not isinstance(protected,(list,tuple)) or any(type(f)!=int or f not in frames for f in protected):
            raise ValueError('Protected frames must be inside the range')
        keep.update(protected)
    return keep


def _limits(position, rotation, scale):
    return {k:Q._number(v) for k,v in dict(position=position,rotation=rotation,scale=scale).items()}


def smooth(sample, *, strength=0.5, passes=1, protected=None, position=0.1, rotation=1., scale=0.001):
    """Filter contiguous position, rotation and scale samples, capping total deviation from input."""
    import copy
    Sampling._validate(sample)
    limits = _limits(position,rotation,scale)
    frames = sample['frames']
    fixed = _protect(frames,protected)
    if Q._number(strength)>1 or type(passes)!=int or not 1<=passes<=100:
        raise ValueError('Use strength 0 to 1 and 1 to 100 passes')
    result = copy.deepcopy(sample)
    for key,track in result['tracks'].items():
        for ch,curve in track['values'].items():
            if ch in track['static'] or not strength or not limits[ch]:
                continue
            original = sample['tracks'][key]['values'][ch]
            for _ in range(passes):
                source = curve[:]
                for i,f in enumerate(frames):
                    if f in fixed:
                        continue
                    mid = _blend(ch,source[i-1],source[i+1],.5)
                    value = _blend(ch,source[i],mid,strength)
                    error = D._distance(ch,original[i],value)
                    if error > limits[ch]:
                        value = _blend(ch,original[i],value,(1-1e-10)*limits[ch]/error)
                    curve[i] = value
    return result


def _simplify(frames, curves, limits, fixed, max_gap):
    if max_gap is not None and (type(max_gap) is not int or max_gap<1):
        raise ValueError('max_gap must be a positive integer')
    indices = sorted(f-frames[0] for f in fixed)
    keep = set(indices)
    pending = list(zip(indices,indices[1:]))
    errors = {ch:0. for ch,_ in curves}
    while pending:
        a,b = pending.pop()
        if b-a <= 1:
            continue
        split = None
        if max_gap and b-a > max_gap:
            split = (a+b)//2
        else:
            worst = 1.
            peaks = dict.fromkeys(errors,0.)
            for ch,values in curves:
                for i in range(a+1,b):
                    estimate = _blend(ch,values[a],values[b],(i-a)/(b-a))
                    d = D._distance(ch,values[i],estimate)
                    peaks[ch] = max(peaks[ch],d)
                    ratio = d/limits[ch] if limits[ch] else (math.inf if d else 0.)
                    if ratio > worst:
                        split,worst = i,ratio
            if split is None:
                errors = {k:max(v,peaks[k]) for k,v in errors.items()}
        if split is not None:
            keep.add(split)
            pending.extend(((a,split),(split,b)))
    return dict(keep=[frames[i] for i in sorted(keep)],
                remove=[f for i,f in enumerate(frames) if i not in keep], predicted=errors)


def simplify(sample, *, position=0.1, rotation=1., scale=0.001, protected=None, max_gap=None):
    """Plan shared keys by iterative worst-error splitting. Linear vectors and shortest-arc SLERP."""
    Sampling._validate(sample)
    frames = sample['frames']
    curves = [(ch,v) for row in sample['tracks'].values() for ch,v in row['values'].items()]
    return _simplify(frames,curves,_limits(position,rotation,scale),_protect(frames,protected),max_gap)


def _ready(first,last,refs,apply):
    from . import Workflow
    if type(apply)!=bool or not refs:
        raise ValueError('Give explicit targets and boolean apply')
    if ((Workflow.active() and not Workflow._advancing) or IKConstraints.status()['active'] or IKConstraints._busy()
            or AutoPhysics.enabled() or Animation.additive_layers()['count']):
        raise RuntimeError('Require idle scene, no active IK, physics preview or additive layers')
    _core._check_relaxation()
    Timeline._range(first,last)
    ds = _core.domain_scene()
    Pose._frame(last,ds)
    _protect(list(range(first,last+1)),None)
    return ds


def _layers(ds, refs, first, last):
    ids = Animation._tracks(first,last,refs)
    if any(Animation.cycles(first,last,ids).values()):
        raise ValueError('Exclude cycles')
    for layer in ids:
        if not all(ds.layers_viewer().layer(layer).is_key(f) for f in range(first,last+1)):
            raise ValueError('Require baked tracks with a key at each frame')
    return ids


def _keys():
    return {r['layer_id']:r for r in Keyframe.list_keys(details=True)}


def _layers_safe(ds, ids, keys, frames, *, unbake=False):
    labels = set()
    for layer in ids:
        sections = keys[str(layer)]['sections']
        baseline = sections[str(frames[0])]
        for f in frames:
            s = sections[str(f)]
            if unbake and s['label'] is not None:
                labels.add(f)
            if ((not unbake and s['label'] is not None) or s['description'] or s['tangents'] != 'Continuous'
                    or any(abs(s[k]-1/3)>1e-5 for k in ('left_weight_velocity','right_weight_velocity'))
                    or any(s[k] != 'Free' for k in ('key_fixation','interval_fixation'))
                    or s['key_ik_fk'] != baseline['key_ik_fk'] or s['interval_ik_fk'] != baseline['interval_ik_fk']
                    or f != frames[-1] and s['interpolation'] not in ('STEP','LINEAR')):
                raise ValueError('Protect labeled, fixed, custom or switching sections: '+str(f))
        bv = ds.behaviour_viewer()
        for obj in ds.layers_viewer().layer(layer).obj_ids:
            if not bv.get_behaviour_by_name(obj,'ManipulatorLocker').is_null():
                # Unbaking separately requires every mesh transform to be constant
                # before the edit and identical afterwards, without unlocking it.
                if (unbake and ds.model_viewer().get_object_type_name(obj)=='Mesh Object'
                        and all(bv.get_behaviour_by_name(obj,b).is_null() for b in ('Joint','Point'))):
                    continue
                for f in frames:
                    if any(any(flags or []) for flags in Controller.locks(obj,f,ds).values()):
                        raise ValueError('Locked transform on target track')
    return labels


def _snapshot(ds):
    # Recheck the entire animation, including the frames outside the requested interval.
    bv = ds.behaviour_viewer()
    result = {}
    if bv.get_behaviours('Joint'):
        result['joints'] = Sampling.capture(space='global',channels=['position','rotation','scale'])
    points = list(dict.fromkeys(str(bv.get_behaviour_owner(b)) for b in bv.get_behaviours('Point')))
    if points:
        result['points'] = Sampling.capture(points,space='global',channels=['position'])
    if not result:
        raise ValueError('Need joints or points for verification')
    return result


def _static_transforms(ids,label):
    sample = Sampling.capture(ids,space='global',channels=['position','rotation','scale'])
    for track in sample['tracks'].values():
        if any(any(v != values[0] for v in values) for values in track['values'].values()):
            raise ValueError('Require stationary '+label+' transforms for unbaking')
    return sample


def _unbake_snapshot(ds, layers=None):
    result = _snapshot(ds)
    mv = ds.model_viewer()
    meshes = [str(o) for o in mv.get_objects() if mv.get_object_type_name(o)=='Mesh Object']
    if meshes:
        result['meshes'] = _static_transforms(meshes,'mesh')
    if layers:
        tracked = set().union(*(s['tracks'] for s in result.values()))
        # Cutting a layer cuts every object on it, including root locators
        # sharing the track. Leave props on unrelated layers out of the plan.
        props = [str(o) for i in layers for o in ds.layers_viewer().layer(i).obj_ids
                 if str(o) not in tracked and mv.get_object_type_name(o) in ('Transform','Locator')]
        if props:
            result['props'] = _static_transforms(props,'Locator/Transform')
    return result


def _verify(before, expected, limits, first, last, protected, guard_limits=None):
    errors = {}
    ok = layout = _keys() == expected
    current = _unbake_snapshot(_core.domain_scene()) if guard_limits is not None else None
    if current is not None and 'props' in before:
        current['props'] = Sampling.resample(before['props'])
    if current is not None and current.keys() != before.keys():
        raise ValueError('Joint or Point population changed')
    for kind,base in before.items():
        after = current[kind] if current is not None else Sampling.resample(base)
        thresholds = dict(position=0.,rotation=0.,scale=0.) if kind in ('meshes','props') else limits
        report = D.compare(base,after,limit=3,**thresholds)
        outside = [f for f in base['frames'] if f<=first or f>=last or f in protected]
        if outside:
            guard = D.compare(Sampling._subset(base,None,outside),
                              Sampling._subset(after,None,outside),limit=2,**(guard_limits or {}))
            errors[kind+'_protected'] = guard
            if not guard['ok']:
                ok = False
        errors[kind] = report
        ok = ok and report['ok']
    return dict(ok=ok,status='matched' if ok else 'partial',applied=True,
                layout_matched=layout,observed=errors)


def _commit(label,change,ds,before,expected,limits,first,last,protected,update=True,guard_limits=None):
    try:
        _core.edit(label,change,ds,update=update)
    except Exception as exc:
        return dict(ok=False,status='partial',applied=None,error=str(exc))
    try:
        return _verify(before,expected,limits,first,last,set(protected or ()),guard_limits)
    except Exception as exc:
        return dict(ok=False,status='partial',applied=True,error=str(exc))


def denoise(references, first, last, *, channel='position', space='global', strength=0.5,
            passes=1, protected=None, position=0.1, rotation=1., scale=0.001, apply=False):
    """Preview or filter baked point positions or unrigged local joint channels in one edit."""
    ds = _ready(first,last,references,apply)
    objs = Sampling._objects(ds,references)
    bv,lv = ds.behaviour_viewer(),ds.layers_viewer()
    for obj in objs:
        point = not bv.get_behaviour_by_name(obj,'Point').is_null()
        if not (point and space=='global' and channel=='position' or
                not bv.get_behaviours('RigInfo') and space=='local' and
                not bv.get_behaviour_by_name(obj,'Joint').is_null() and channel in Sampling._WIDTH):
            raise ValueError('Choose global point position or an unrigged local joint channel')
    ids = _layers(ds,[lv.layer_id_by_obj_id(obj) for obj in objs],first,last)
    frames = list(range(first,last+1))
    keys = _keys()
    _layers_safe(ds,ids,keys,frames)
    limits = _limits(position,rotation,scale)
    base = Sampling.capture([str(o) for o in objs],first,last,space=space,channels=[channel])
    if any(t['static'] for t in base['tracks'].values()):
        raise ValueError('Cannot denoise static channels')
    filtered = smooth(base,strength=strength,passes=passes,protected=protected,**limits)
    predicted = D.compare(base,filtered,**limits)
    if not predicted['ok']:
        raise ValueError('Predicted error outside tolerance')
    planned = {}
    for i,f in enumerate(frames):
        specs = []
        for o in objs:
            a = base['tracks'][str(o)]['values'][channel][i]
            b = filtered['tracks'][str(o)]['values'][channel][i]
            if D._distance(channel,a,b)>1e-7:
                specs.append({'object':o,'space':space,channel:b})
        if specs:
            planned[f] = Pose._prepare_transforms(ds,specs,f)[0]
    info = dict(frames=list(planned), predicted=predicted['metrics'][channel]['max'])
    if not apply or not planned:
        return dict(info,status='preview' if planned else 'unchanged',applied=False)
    before = _snapshot(ds)
    def change(model, update, su):
        for f,writes in planned.items():
            Pose._apply_transforms(ds,model,su,f,writes)
    report = _commit('Denoise baked transforms',change,ds,before,keys,limits,first,last,protected)
    if report.get('applied'):
        try:
            actual = Sampling.resample(base)
            report['target'] = D.compare(filtered,actual,position=.001,rotation=.001,scale=.0001)
            actual_diff = D.compare(base,actual,**limits)
            report['actual'] = actual_diff['metrics'][channel]['max']
            if (not report['target']['ok'] or not actual_diff['ok']
                    or report['actual'] == 0):
                report.update(ok=False,status='partial')
        except Exception as exc:
            report.update(ok=False,status='partial',error=str(exc))
    return dict(info,**report)


def _scalar_keys(ds,ids,frames,scalar):
    # Preserve changes in discrete visibility, physics and other per-layer scalar channels.
    dv = ds.data_viewer()
    fixed, samples = set(), {}
    for data in Keyframe._animated_data_ids(ds,ids):
        last = dv.get_data_value(data,frames[0])
        if type(last) not in (bool,int,float):
            continue
        if type(last)==float and not math.isfinite(last):
            raise ValueError('Non-finite scalar')
        values = [last]
        for f in frames[1:]:
            current = dv.get_data_value(data,f)
            if type(current)==float and not math.isfinite(current):
                raise ValueError('Non-finite scalar')
            values.append(current)
            if last != current and (type(current)!=float or not scalar):
                fixed.update((f-1,f))
            last = current
        samples[data] = values
    return fixed, samples


def reduce_keys(layer_ids, first, last, *, position=0.1, rotation=1., scale=0.001,
                protected=None, max_gap=None, scalar=0., apply=False):
    """Preview or reduce baked tracks together. Verify actual whole-clip joints, points and key layout."""
    return _reduce(layer_ids, first, last, position, rotation, scale, protected, max_gap, scalar, apply)


def _reduction_plan(frames, curves, limits, fixed, max_gap, preserve):
    if not preserve:
        return _simplify(frames, curves, limits, fixed, max_gap)
    if max_gap is not None and (type(max_gap) is not int or max_gap < 1):
        raise ValueError('max_gap must be a positive integer')
    keep = set(fixed)
    if max_gap:
        for a,b in zip(sorted(fixed),sorted(fixed)[1:]):
            keep.update(range(a+max_gap,b,max_gap))
    return dict(keep=sorted(keep),remove=[f for f in frames if f not in keep],predicted=None)


def _scalar_curves(samples,scalar):
    return [('scalar', [[v] for v in values]) for values in samples.values()
            if scalar and type(values[0])==float and min(values)!=max(values)]


def _span_fits(curves,limits,a,b):
    """Test all interior samples, with indices relative to the requested range."""
    for ch,values in curves:
        for i in range(a+1,b):
            guess = _blend(ch,values[a],values[b],(i-a)/(b-a))
            if D._distance(ch,values[i],guess)>limits[ch]:
                return False
    return True


def _fit_spans(frames, curves, limits, fixed, max_gap, extra=None):
    """Minimize segments over short admissible spans plus the original long spans."""
    greedy = _simplify(frames,curves,limits,fixed,max_gap)
    # Include the greedy path to avoid regressing on long smooth runs. Try
    # alternate splits nearby, including across an earlier worst-error split.
    offset = frames[0]
    links = {b-offset:a-offset for a,b in zip(greedy['keep'],greedy['keep'][1:])}
    if len(greedy['keep'])==len(fixed) and (not extra or all(extra(a,b) for b,a in links.items())):
        return greedy
    def fits(a,b):
        return (links.get(b)==a or _span_fits(curves,limits,a,b)) and (not extra or extra(a,b))
    window = min(max_gap or 16,16)
    count,previous = [0],[0]
    start = 0
    for end in range(1,len(frames)):
        best = end-1
        if end in links and fits(links[end],end):
            best = links[end]
        for a in range(max(start,end-window),end):
            if count[a]<count[best] and fits(a,end):
                best = a
        previous.append(best)
        count.append(1+count[best])
        if frames[end] in fixed:
            start = end
    if not extra and count[-1]+1>=len(greedy['keep']):
        return greedy
    keep = {frames[0]}
    i = len(frames)-1
    while i:
        keep.add(frames[i])
        i = previous[i]
    # Measure all selected spans again, including their interior frames.
    return _simplify(frames,curves,limits,keep,max_gap)


def _fk_guard(fk,ids,frames,angle,inherited,position=math.inf,*,margin=.85):
    """Compose each chain in parent order and bound downstream tip motion."""
    from .SkinRelay import _multiply
    order = []
    members = set(ids)
    for key in ids:
        path = []
        while key in members and key not in order:
            if key in path:
                raise ValueError('Cyclic FK chain')
            path.append(key)
            key = fk[key]['parent']
        order.extend(reversed(path))
    def fits(a,b):
        for i in range(a+1,b):
            chain = {}
            t = (i-a)/(b-a)
            factor = .5 if frames[i] in inherited else margin
            for key in order:
                v = fk[key]['values']
                q = _blend('rotation',v['rotation'][a],v['rotation'][b],t)
                r = Q._unit(v['rotation'][i])
                p = v['position']
                shift = math.dist(_blend('position',p[a],p[b],t),p[i])
                parent = fk[key]['parent']
                if parent in chain:
                    estimated,actual,offset,degrees = chain[parent]
                    q,r = _multiply(estimated,q),_multiply(actual,r)
                    shift += offset+2*math.sin(math.radians(degrees)/2)*math.hypot(*p[i])
                degrees = D._distance('rotation',q,r)
                if degrees>angle*factor or shift>position*factor:
                    return False
                chain[key] = q,r,shift,degrees
        return True
    return fits


def _hinge_guard(members, hinges, joints, points, frames, limits):
    """Recognize a terminal joint and its coincident controller on a two-bone chain."""
    roots = [j for j in members if j in joints and joints[j]['parent'] not in members]
    controls = [p for p in members if p in points and points[p]['parent'] not in members]
    if len(roots)!=1 or len(controls)!=1:
        return None
    tip,control = roots[0],controls[0]
    bend = joints[tip]['parent']
    if bend not in hinges or bend not in joints or points[control]['parent'] not in hinges:
        return None
    base = joints[bend]['parent']
    if base not in joints:
        return None
    a,b,c = [joints[k]['values']['position'] for k in (base,bend,tip)]
    p = points[control]['values']['position']
    if any(math.dist(c[f],p[f])>.001 for f in frames):
        return None

    def fits(left,right):
        # Estimate the change of bend from the exact reach triangle. Near
        # extension a small endpoint displacement can change the bend sharply.
        for i in range(left+1,right):
            f = frames[i]
            target = _blend('position',p[frames[left]],p[frames[right]],(i-left)/(right-left))
            u,v = math.dist(a[f],b[f]),math.dist(b[f],c[f])
            d,e = math.dist(a[f],p[f]),math.dist(a[f],target)
            if min(u,v,d,e)<=1e-6 or min(d,e)<=abs(u-v) or max(d,e)>=u+v:
                return False
            def angle(r):
                return math.acos(max(-1.,min(1.,(r*r-u*u-v*v)/(2*u*v))))
            delta = abs(angle(d)-angle(e))
            # Bound displacement of the bend in the reach plane. The actual
            # chord of the elbow/knee can be much shorter than the arc at the tip.
            def bend(r):
                x = (u*u-v*v+r*r)/(2*r)
                return x,math.sqrt(max(0.,u*u-x*x))
            swing = math.dist([(x-y)/d for x,y in zip(p[f],a[f])],
                              [(x-y)/e for x,y in zip(target,a[f])])
            turn = 2*math.asin(min(1.,swing/2))
            if (delta>.82*limits['scalar'] or math.degrees(delta+turn)>.8*limits['rotation']
                    or math.dist(bend(d),bend(e))+u*swing>.8*limits['position']):
                return False
        return True
    return fits


def _quiet_hinges(frames, before, objects, hinge_layers):
    # Recomputing a near-static pole can introduce more jitter than the
    # original motion, even at the retained endpoints of a linear segment.
    tracks = {k:t for group in ('points','joints')
              for k,t in before.get(group,{}).get('tracks',{}).items()}
    quiet = set()
    for layer in hinge_layers.intersection(objects):
        members = objects[layer].intersection(tracks)
        positions = (tracks[k]['values']['position'] for k in members)
        if members and all(math.dist(p[frames[0]],p[f]) <= .01 for p in positions for f in frames):
            quiet.add(layer)
    return quiet


def _paired_hinge_plan(frames,curves,limits,max_gap,body,tip,position_factor=1.):
    # A pole fitted alone can change the tip's length channel. Only extend
    # the shared fit over complete, reach-checked intervals of its tip.
    shared = set(body['remove'])
    if not shared<=set(tip['remove']):
        return None
    budget = {k:v*.95 for k,v in limits.items()}
    if 'position' in budget:
        budget['position'] *= position_factor
    extra = set()
    for a,b in zip(tip['keep'],tip['keep'][1:]):
        if b-a>1 and shared.isdisjoint(range(a+1,b)) and _span_fits(
                curves,budget,a-frames[0],b-frames[0]):
            extra.update(range(a+1,b))
    if extra:
        return _simplify(frames,curves,limits,set(body['keep'])-extra,max_gap)


def _cubic_test(frames,curves,limits,blocked):
    def eligible(i,ratio=.38,stride=1,linear=3.5):
        left,right = i-2*stride,i+2*stride+1
        if left<0 or right>len(frames) or not blocked.isdisjoint(frames[left:right]):
            return False
        for ch,v in curves:
            a,b,x,c,d = v[left:right:stride]
            if ch=='rotation':
                a,b,c,d = [q if sum(t*s for t,s in zip(q,x))>=0 else [-t for t in q]
                           for q in (a,b,c,d)]
            # Cubic through samples at offsets (-2, -1, 1, 2) times stride.
            # This is a smoothness estimate. Verify native tangents on readback.
            pred = [(4*(t+u)-s-w)/6 for s,t,u,w in zip(a,b,c,d)]
            if ch=='rotation':
                if sum(z*z for z in pred)<.8:
                    return False
                pred = Q._unit(pred)
            if D._distance(ch,pred,x)>limits[ch]*(ratio[ch] if isinstance(ratio,dict) else ratio):
                return False
            if D._distance(ch,_blend(ch,b,c,.5),x)>limits[ch]*(linear[ch] if isinstance(linear,dict) else linear)*stride**2:
                return False
        return True
    return eligible


def _smooth_fk(frames,curves,limits,linear,fixed,inherited,max_gap):
    # Keep several neighbors at the edge of each smooth run. Cutting a run
    # short at an old linear key can change the native end tangents sharply.
    if max_gap==1 or not curves:
        return []
    blocked = set(fixed) | set(inherited)
    eligible = _cubic_test(frames,curves,limits,blocked)
    groups,run = [],[]
    for i in range(2,len(frames)-2):
        if eligible(i):
            run.append(frames[i])
        elif run:
            groups.append(run)
            run = []
    if run:
        groups.append(run)
    extra = []
    removed = set(linear['remove'])
    for group in groups:
        if len(group)<12:
            continue
        candidate = group[3:-1:2]
        # The final span borders a non-Bezier interval. Leave a wider
        # margin where the cubic fit already shows a curvature change.
        if not eligible(candidate[-1]-frames[0],.1):
            candidate.pop()
        region = set(range(candidate[0]-2,candidate[-1]+3))
        # Leave the end intervals short. Interior knots on smooth cubic runs
        # can be sparser when the requested gap permits it.
        if (max_gap is None or max_gap>=4) and len(candidate)>=6:
            interior = [f+1 for f in candidate[2:-3:2]
                        if eligible(f+1-frames[0],.65,stride=2)]
            # When widening the first interior span, keep the first sample
            # as an extra tangent anchor and ease into it with a three-frame gap.
            if candidate[2]+1 in interior:
                candidate[:3] = [candidate[0]+1,candidate[1]+1]
            candidate = sorted(candidate+interior)
        gain = max(0,len(candidate)-len(removed & region))
        if {min(region)-1,max(region)+1} & removed:
            gain = 0
        if gain<=3:
            # A long linear tail can obscure a short curved lead-in.
            def curvature(f):
                i = f-frames[0]
                peak = 0.
                for ch,v in curves:
                    error = D._distance(ch,_blend(ch,v[i-1],v[i+1],.5),v[i])
                    if error:
                        peak = max(peak,error/limits[ch] if limits[ch] else math.inf)
                return peak
            start = min(group[3:6],key=curvature)
            lead = set(range(start-1,start+6))
            # Prefer fewer tangent changes on ties. Never truncate a
            # linear span on the boundary or trade away the entire gain.
            if (3-len(removed & lead)>=max(1,gain) and not {start-1,start+5} & removed
                    and curvature(start)<=.5 and curvature(start+4)<=.8):
                candidate = [start,start+2,start+4]
                region = lead
                # A smooth easing tail can be split at inherited keys. Keep
                # these as knots, never remove one or cross a fixed key.
                if (max_gap is None or max_gap>=6) and len(group)>=18:
                    knots = [start-1,start+1]
                    stop = min(frames[-1]-2,group[-1]+1)
                    # Continue through a single upstream key only if the
                    # following samples also settle into a low-curvature run.
                    anchor = group[-1]+3
                    if anchor in inherited and anchor not in fixed:
                        stop = min(frames[-1]-2,anchor+6)
                        if any(f in blocked for f in range(anchor+1,stop+2)):
                            stop = group[-1]+1
                    while knots[-1]<stop:
                        a = knots[-1]
                        gap = min(3 if len(knots)==2 else 5 if len(knots)==3 else 6,stop-a)
                        b = next((f for f in range(a+1,a+gap+1) if f in blocked),a+gap)
                        if b-a<2 or b in fixed:
                            break
                        bound = 1.2 if b-a<=3 else .65 if b-a<=5 else .2
                        if any(curvature(f)>bound for f in range(a+1,b)):
                            break
                        knots.append(b)
                    # A sharp rise after the first minimum can overshoot at
                    # entry. Start one sample later with two short intervals.
                    end = knots[-1]
                    if (end>=start+16 and curvature(start+1)>1 and
                            curvature(start+3)<=1 and curvature(start+5)<.65):
                        alt = [start,start+2,start+4,start+8]
                        while alt[-1]<end:
                            a = alt[-1]
                            b = min(a+6,end)
                            if b-a<2 or any(curvature(f)>.2 for f in range(a+1,b)):
                                break
                            alt.append(b)
                        if alt[-1]==end and len(alt)<=len(knots)+1 and not set(alt)&fixed:
                            knots = alt
                    extended = set(range(knots[0],end+1))
                    interior = extended-set(knots)
                    if (end>=start+10 and not interior & blocked
                            and _span_fits(curves,limits,end-frames[0],
                                next(f for f in frames if f>end and f not in removed)-frames[0])
                            and len(interior)-len(removed & extended)>3-len(removed & lead)):
                        candidate = sorted(interior)
                        region = extended
            elif not gain:
                continue
        removed -= region
        extra.extend(candidate)
    if extra:
        linear['remove'] = sorted(removed)
        linear['keep'] = [f for f in frames if f not in removed]
    return extra


def _refine_mixed(frames,plans,coupled,curves,ends,carriers,limits,fixed,adaptive=False):
    """Use synchronized two-frame intervals only where the complete rig was sampled."""
    start = frames[0]
    linear = dict(limits,position=1.25,rotation=.9,scalar=1.65,scale=.8)
    cubic = dict(limits,position=.1,rotation=.12,scalar=.35,scale=.1)
    test = _cubic_test(frames,curves,limits,fixed)
    rows = {k:dict(plans[str(k)]) for k in coupled}
    dropped = {k:set(v['remove']) for k,v in rows.items()}
    starts = {k:set() for k in coupled}
    for i in range(2,len(frames)-2):
        f = frames[i]
        if not test(i,cubic,linear=linear):
            continue
        # Keep a key on either side. Never split an existing fitted span.
        for k,removed in dropped.items():
            if not {f-1,f+1}&removed:
                removed.add(f)
                starts[k].add(f-1)
    for k,branch in ends.items():
        fits = _cubic_test(frames,branch,limits,fixed)
        if adaptive:
            # A terminal control with no driven descendants may use its
            # own smoothness test. Do not merge adjacent fitted intervals.
            for i in range(2,len(frames)-2):
                f = frames[i]
                if not dropped[k].intersection((f-1,f,f+1)) and fits(i,.23,1,1.5):
                    starts[k].add(f-1)
                    dropped[k].add(f)
        for a,b in zip(rows[k]['keep'],rows[k]['keep'][1:]):
            if 1<b-a<=4 and all(fits(f-start,.09,1,.8) for f in range(a+1,b)):
                starts[k].add(a)
    # Keep pole and tip interpolation identical where they drive a local FK chain.
    for (tip,pole),branch in carriers.items():
        fits = _cubic_test(frames,branch,limits,fixed)
        for a,b in zip(rows[tip]['keep'],rows[tip]['keep'][1:]):
            if (1<b-a<=3 and b>=frames[-1]-4 and a in rows[pole]['keep'] and b in rows[pole]['keep']
                    and all(f in dropped[pole] and fits(f-start,.22,1,.9) for f in range(a+1,b))):
                starts[tip].add(a)
                starts[pole].add(a)
    for k,row in rows.items():
        if starts[k]:
            row.update(keep=sorted(set(frames)-dropped[k]),remove=sorted(dropped[k]),
                       bezier_starts=sorted(starts[k]),prediction_scope='linear_only')
            plans[str(k)] = row


def _editable_plan(frames, before, objects, scalar_samples, limits, fixed, max_gap,
                   hinges=(), bezier_fk=False, retained_controls=(),adaptive=False):
    # FK branches with no Point controls (e.g. fingers) inherit their parents'
    # world motion. Fit the local keys without re-keying the motion of the wrist.
    points = set(before.get('points',{}).get('tracks',{}))
    joints = before.get('joints',{}).get('tracks',{})
    local = {layer:sorted(objs.intersection(joints))
             for layer,objs in objects.items() if objs.isdisjoint(points)}
    local_ids = set().union(*local.values())
    if local:
        fk = Sampling.capture(sorted(local_ids),frames[0],frames[-1],
                              space='local',channels=['position','rotation','scale'])['tracks']
    plans = {}
    ends,carriers = {},{}
    # Point tracks share IK chains. Fit and write their spans together,
    # including dependent joints and controls outside the target selection.
    coupled = [layer for layer in objects if layer not in local]
    if coupled:
        curves = [(ch,values[frames[0]:frames[-1]+1]) for s in before.values()
                  for t in s['tracks'].values() for ch,values in t['values'].items()]
        for layer in coupled:
            curves.extend(_scalar_curves(scalar_samples[layer],limits['scalar']))
        # A maximum gap should only split long shared IK spans. Splitting
        # first can shift even short boundaries and decouple a pole and tip.
        if bezier_fk and max_gap is not None:
            fixed_body = set(_simplify(frames,curves,limits,fixed,None)['keep'])
        else:
            fixed_body = fixed
        body = _simplify(frames,curves,limits,fixed_body,max_gap)
        body_curves = curves
        plans.update((str(layer),dict(body,space='global')) for layer in coupled)
        tracks = {**joints,**before['points']['tracks']}
        shared_objects = set().union(*(objects[i] for i in coupled))
        children = {}
        for k,t in tracks.items():
            children.setdefault(t['parent'],set()).add(k)
        def dependents(members):
            return set().union(*(children.get(k,()) for k in members))-members
        def branch_curves(layer,members):
            return ([(ch,v[frames[0]:frames[-1]+1]) for k in sorted(members)
                     for ch,v in tracks[k]['values'].items()]
                    +_scalar_curves(scalar_samples[layer],limits['scalar']))
        for layer in coupled:
            members = objects[layer].intersection(tracks)
            if members.isdisjoint(joints) or not members.isdisjoint(hinges):
                continue
            guard = None
            parents = {tracks[k]['parent'] for k in members}&set(hinges)
            independent = not parents<=shared_objects
            if independent:
                # An unselected pole cannot share the fallback body intervals.
                plans[str(layer)] = dict(space='global',keep=list(frames),remove=[],predicted={})
            if parents:
                guard = _hinge_guard(members,hinges,joints,before['points']['tracks'],frames,limits)
                if guard is None:
                    continue
            # The tip may drive selected FK branches (e.g. fingers), but
            # never extend its fit through an unselected descendant.
            descendants = dependents(members)
            if descendants:
                # A selected pole deliberately kept baked is different from
                # an unknown external parent. Keep the latter's FK tip baked.
                if not guard or independent and not parents<=set(retained_controls):
                    continue
                subtree = members.copy()
                while descendants and descendants<=local_ids:
                    subtree.update(descendants)
                    descendants = dependents(subtree)
                if descendants:
                    continue
                if bezier_fk:
                    # The wrist can meet its own budget while a fingertip
                    # misses after a local FK fit. Reserve room for both.
                    tips = [('position',tracks[k]['values']['position'][frames[0]:frames[-1]+1])
                            for k in sorted(subtree-members)]
                    def guard(a,b,reach=guard,tips=tips):
                        return reach(a,b) and _span_fits(tips,dict(position=.85*limits['position']),a,b)
            branch = branch_curves(layer,members)
            budget = {k:v*.92 for k,v in limits.items()}
            if guard and not independent:
                # Preserve all common parent intervals. Independent intervals
                # may not span a changing parent or move a common boundary.
                shared = set(body['remove'])
                anchors = {f+d for f in shared for d in (-1,1)}-shared
                required = fixed|anchors|shared
                # A gap limit can change the chosen tip knots even when
                # none exceed it. Preserve the original pole/tip alignment
                # if the unbounded path already satisfies the limit.
                if bezier_fk and max_gap is not None and max_gap>=6:
                    plan = _fit_spans(frames,branch,budget,required,None,guard)
                    if any(b-a>max_gap for a,b in zip(plan['keep'],plan['keep'][1:])):
                        plan = _fit_spans(frames,branch,budget,required,max_gap,guard)
                else:
                    plan = _fit_spans(frames,branch,budget,required,max_gap,guard)
                keep = set(plan['keep'])-shared
                plan = _simplify(frames,branch,limits,keep,max_gap)
            else:
                plan = _fit_spans(frames,branch,budget,fixed,max_gap,guard)
            if independent or len(plan['remove'])>len(body['remove']):
                plans[str(layer)] = dict(plan,space='global',terminal=True)
                if guard is None:
                    ends[layer] = branch
                if guard and not independent:
                    # Require both the driven joint and its control to have
                    # the same selected hinge layer as their parent.
                    poles = [i for i in coupled if parents<=objects[i]]
                    if len(poles)==1:
                        pole = poles[0]
                        branch_ids = objects[pole].intersection(tracks)
                        if dependents(branch_ids)<=members:
                            factor = 1.
                            if bezier_fk and (max_gap is None or max_gap>=6) and not dependents(members):
                                # Reserve room for recomputed pole positions even
                                # when the tip passes the reach test on its own.
                                factor = .86
                            paired = _paired_hinge_plan(frames,branch_curves(pole,branch_ids),
                                                        limits,max_gap,body,plan,position_factor=factor)
                            if paired:
                                plans[str(pole)] = dict(paired,space='global',paired=True)
                                if dependents(members):
                                    carriers[layer,pole] = branch + branch_curves(pole,branch_ids)
    for layer,ids in local.items():
        curves = [(ch,values) for k in ids for ch,values in fk[k]['values'].items()]
        # Errors compound along a local rotation chain.
        margin = .96 if adaptive else .85
        budget = dict(limits,rotation=limits['rotation']*margin,position=limits['position']*.25)
        curves.extend(_scalar_curves(scalar_samples[layer],limits['scalar']))
        inherited = set(body['remove']) if coupled else set()
        parents = {fk[k]['parent'] for k in ids}
        for target in coupled:
            if not objects[target].isdisjoint(parents):
                inherited.update(plans[str(target)]['remove'])
        guard = _fk_guard(fk,ids,frames,limits['rotation'],inherited,limits['position'],margin=margin)
        plan = _fit_spans(frames,curves,budget,fixed,max_gap,guard)
        if bezier_fk:
            extra = _smooth_fk(frames,curves,limits,plan,fixed,inherited,max_gap)
            if extra:
                cubic = set(extra)
                starts = {f-1 for f in cubic if f-1 not in cubic}
                plan['bezier_starts'] = sorted(starts)
                if adaptive:
                    # Removing an endpoint changes its neighbor's tangent. Track
                    # spans whose linear fallback already exceeds the budget.
                    plan['sensitive_starts'] = [a for a in sorted(starts)
                        if not _span_fits(curves,limits,a-frames[0],
                            next(f for f in frames if f>a and f not in cubic)-frames[0])]
                plan['keep'] = [f for f in plan['keep'] if f not in cubic]
                plan['remove'] = sorted(plan['remove']+extra)
                # The host owns the Bezier tangents. No linear prediction
                # for these particular spans, only a measured result.
                plan['prediction_scope'] = 'linear_only'
        plans[str(layer)] = dict(plan,space='local')
    if (bezier_fk and local and coupled and hinges and not retained_controls
            and (max_gap is None or max_gap>=6) and points.union(joints)<=set().union(*objects.values())):
        _refine_mixed(frames,plans,coupled,body_curves,ends,carriers,limits,fixed,adaptive)
    # Top-level keep lists frames retained on *all* layers. A frame under
    # remove loses at least one key. Consult layer_plans for exact intervals.
    changed = set().union(*(p['remove'] for p in plans.values()))
    predicted = {}
    for p in plans.values():
        for ch,v in p['predicted'].items():
            predicted[ch] = max(predicted.get(ch,0.),v)
    return dict(keep=[f for f in frames if f not in changed], remove=sorted(changed),
                predicted=predicted, layer_plans=plans,
                planned_sections=sum(len(p['remove']) for p in plans.values()))


def _repair_spans(plans, failed, targets=None):
    """Restore complete affected spans. Include both sides of a failed knot."""
    spans = []
    for key,p in plans.items():
        covered = {f for f in failed if not targets or f not in targets or key in targets[f]}
        intervals = [(a,b) for a,b in zip(p['keep'],p['keep'][1:]) if b-a>1]
        affected = {(a,b) for a,b in intervals if any(a<=f<=b for f in covered)}
        if affected and p.get('sensitive_starts'):
            # Follow only continuous, high-curvature cubic intervals on
            # the same FK layer. Leave smooth neighboring spans in place.
            sensitive = set(p['sensitive_starts'])
            adjacent = {}
            for a,b in intervals:
                if a in sensitive:
                    adjacent.setdefault(a,[]).append((a,b))
                    adjacent.setdefault(b,[]).append((a,b))
            pending = [ab for ab in affected if ab[0] in sensitive]
            while pending:
                for knot in pending.pop():
                    for pair in adjacent.get(knot,()):
                        if pair not in affected:
                            affected.add(pair)
                            pending.append(pair)
        spans.extend((key,a,b) for a,b in sorted(affected))
    return spans


def _repair_targets(report,plans,objects,scalar_frames):
    """Local FK errors need not undo a concurrent edit on an unrelated track."""
    owner = {obj:str(layer) for layer,members in objects.items() for obj in members}
    targeted = {}
    shared = set(scalar_frames)
    for group,metric in report['observed'].items():
        if metric['ok']:
            continue
        if group not in ('joints','points'):
            raise ValueError('Cannot repair protected or static channels')
        for channel in metric['metrics'].values():
            if not channel['failed']:
                continue
            examples = channel['examples']
            if channel['failed']!=len(examples):
                # Truncated examples cannot establish exclusive ownership.
                return {}
            for item in examples:
                key,f = owner.get(item['id']),item['frame']
                if key in plans and plans[key]['space']=='local' and f in plans[key]['remove']:
                    targeted.setdefault(f,set()).add(key)
                else:
                    shared.add(f)
    return {f:keys for f,keys in targeted.items() if f not in shared}


def _repair_backup(ds,ids,plans):
    backup = {}
    dv = ds.data_viewer()
    for layer in ids:
        key = str(layer)
        p = plans[key]
        if not p['remove']:
            continue
        lv = ds.layers_viewer().layer(layer)
        data = Keyframe._animated_data_ids(ds,[layer])
        for a,b in zip(p['keep'],p['keep'][1:]):
            if b-a<=1:
                continue
            sections = [(f,Keyframe._copy_section(lv.section(f))) for f in range(a,b)]
            values = [(d,f,Keyframe._snapshot_value(dv.get_data_value(d,f)))
                      for f in range(a+1,b) for d in data]
            backup[key,a,b] = layer,sections,values
    return backup


def _restore_spans(ds,backup,spans):
    def change(model,update,scene):
        le,de = model.layers_editor(),model.data_editor()
        for span in spans:
            layer,sections,values = backup[span]
            for f,section in sections:
                le.set_section(section,f,layer)
            for d,f,value in values:
                de.set_data_value(d,f,value)
    _core.edit('Restore out-of-budget intervals',change,ds,update=False)


def _repair_plan(info,spans,original,keys):
    plans = info['layer_plans']
    for key,a,b in spans:
        row = plans[key]
        interior = set(range(a+1,b))
        row['remove'] = sorted(set(row['remove'])-interior)
        row['keep'] = sorted(set(row['keep'])|interior)
        for name in ('bezier_starts','sensitive_starts'):
            if a in row.get(name,()):
                row[name].remove(a)
        keys[key]['frames'] = sorted(set(keys[key]['frames'])|interior)
        for f in range(a,b):
            keys[key]['sections'][str(f)] = original[key]['sections'][str(f)]
    removed = set().union(*(p['remove'] for p in plans.values()))
    info['keep'] = sorted((set(info['keep'])|set(info['remove']))-removed)
    info['remove'] = sorted(removed)
    info['bezier_sections'] = sum(len(p.get('bezier_starts',())) for p in plans.values())
    info['interpolation'] = 'MIXED' if info['bezier_sections'] else 'LINEAR'


def _scalar_report(report,ds,samples,frames,scalar):
    peak,failed = 0.,set()
    dv = ds.data_viewer()
    for data,values in samples.items():
        for f,old in zip(frames,values):
            actual = dv.get_data_value(data,f)
            if type(old)!=type(actual) or type(old)!=float and old!=actual:
                raise ValueError('Discrete channel changed at frame '+str(f))
            error = Q._number(abs(actual-old))
            peak = max(peak,error)
            if error>scalar:
                failed.add(f)
    report['scalar_max'] = peak
    if failed:
        report.update(ok=False,status='partial',scalar_frames=sorted(failed))
    return failed


def _reduce(layer_ids, first, last, position, rotation, scale, protected, max_gap, scalar, apply,
            mode=None, *, bezier_fk=False,repair_passes=0):
    ds = _ready(first,last,layer_ids,apply)
    ids = _layers(ds,layer_ids,first,last)
    frames = list(range(first,last+1))
    keys = _keys()
    labels = _layers_safe(ds,ids,keys,frames,unbake=mode is not None)
    limits = _limits(position,rotation,scale)
    fixed = _protect(frames,protected)
    fixed.update(labels)
    scalar = Q._number(scalar)
    # A LimbDirection is recomputed even on retained keys when its interval
    # changes. Keep these tracks baked in preserve mode and still verify them.
    retained = []
    if mode == 'preserve':
        bv,lv = ds.behaviour_viewer(),ds.layers_viewer()
        sensitive = {lv.layer_id_by_obj_id(bv.get_behaviour_owner(b))
                     for b in bv.get_behaviours('LimbDirection')}
        retained = [str(i) for i in ids if i in sensitive]
        ids = [i for i in ids if i not in sensitive]
        if not ids:
            _reduction_plan(frames,[],{},fixed,max_gap,True)
            return dict(mode=mode,tracks=0,retained_layers=retained,removed_sections=0,
                        keep=frames,remove=[],applied=False,status='unchanged')
    if mode == 'editable':
        scalar_samples, samples = {}, {}
        for layer in ids:
            pinned, scalar_samples[layer] = _scalar_keys(ds,[layer],frames,scalar)
            fixed.update(pinned)
            samples.update(scalar_samples[layer])
    else:
        pinned, samples = _scalar_keys(ds,ids,frames,scalar)
        fixed.update(pinned)
    before = _unbake_snapshot(ds,ids) if mode is not None else _snapshot(ds)
    objects = {layer:{str(o) for o in ds.layers_viewer().layer(layer).obj_ids} for layer in ids}
    sampled = set().union(*(s['tracks'] for group,s in before.items() if group in ('joints','points')))
    if any(sampled.isdisjoint(objs) for objs in objects.values()):
        raise ValueError('Require sampled joints or points on every track')
    budget = dict(limits,scalar=scalar)
    if mode == 'editable':
        bv,lv = ds.behaviour_viewer(),ds.layers_viewer()
        # Hinge controls and their end effectors share an IK solve. Even an
        # unselected parent on a different layer must block independent fitting.
        hinge_layers = {lv.layer_id_by_obj_id(bv.get_behaviour_owner(b))
                        for b in bv.get_behaviours('LimbDirection')}
        hinges = {str(o) for i in hinge_layers for o in lv.layer(i).obj_ids}
        quiet = _quiet_hinges(frames,before,objects,hinge_layers)
        retained = [str(i) for i in ids if i in quiet]
        active = {i:v for i,v in objects.items() if i not in quiet}
        if not active:
            _simplify(frames,[],budget,fixed,max_gap)
        retained_controls = set().union(*(objects[i] for i in quiet))
        plan = _editable_plan(frames,before,active,scalar_samples,budget,fixed,max_gap,
                              hinges,bezier_fk,retained_controls,adaptive=bool(repair_passes))
        by_layer = plan['layer_plans']
        for key in retained:
            by_layer[key] = dict(space='global',keep=list(frames),remove=[],predicted={},retained=True)
    else:
        selected = set().union(*objects.values())
        curves = [(ch,values[first:last+1]) for s in before.values() for k,t in s['tracks'].items()
                  if k in selected for ch,values in t['values'].items()]
        curves.extend(_scalar_curves(samples,scalar))
        plan = _reduction_plan(frames,curves,budget,fixed,max_gap,mode=='preserve')
        by_layer = {str(layer):plan for layer in ids}
    info = dict(plan,tracks=len(ids),removed_sections=0)
    guard_limits = None
    if mode is not None:
        guard_limits = {k:min(v,.001) for k,v in limits.items()}
        protected = sorted(fixed)
        info.update(mode=mode,protected=protected,retained_layers=retained,limits=dict(limits,scalar=scalar),
                    guard_limits=guard_limits,interpolation='FIXED' if mode=='preserve' else 'LINEAR')
    if bezier_fk:
        count = sum(len(p.get('bezier_starts',())) for p in by_layer.values())
        info['bezier_sections'] = count
        if count:
            info.update(interpolation='MIXED',prediction_scope='linear_only')
    if repair_passes:
        info.update(repair_passes=repair_passes,repairs=[])
    if not apply or not plan['remove']:
        return dict(info,status='preview' if plan['remove'] else 'unchanged',applied=False)
    if repair_passes:
        import copy
        original = copy.deepcopy(keys)
        backup = _repair_backup(ds,ids,by_layer)
    # Adjacent keys stay untouched. FIXED keeps the evaluated samples in the gap.
    api = _core.csc().layers.layer.Interpolation
    interpolation = api.FIXED if mode=='preserve' else api.LINEAR
    patches = []
    for layer in ids:
        row = keys[str(layer)]
        layer_plan = by_layer[str(layer)]
        cubic = set(layer_plan.get('bezier_starts',()))
        for f in layer_plan['remove']:
            row['sections'].pop(str(f))
            row['frames'].remove(f)
        for a,b in zip(layer_plan['keep'],layer_plan['keep'][1:]):
            if b-a>1:
                section = Keyframe._copy_section(ds.layers_viewer().layer(layer).section(a))
                kind = api.BEZIER if a in cubic else interpolation
                patches.append((layer,a,Keyframe._patch_section(section,dict(interpolation=kind))))
                row['sections'][str(a)]['interpolation'] = kind.name
    def change(model,update,su):
        le = model.layers_editor()
        for layer in ids:
            for f in by_layer[str(layer)]['remove']:
                le.unset_section(f,layer)
        for layer,f,section in patches:
            le.set_section(section,f,layer)
    report = _commit('Reduce baked keys',change,ds,before,keys,limits,first,last,protected,
                     update=False,guard_limits=guard_limits)
    for attempt in range(repair_passes+1):
        if not report.get('applied'):
            break
        if report.get('layout_matched'):
            info['removed_sections'] = sum(len(p['remove']) for p in by_layer.values())
        try:
            failed = _scalar_report(report,ds,samples,frames,scalar)
            if (attempt==repair_passes or report.get('ok') or not report.get('layout_matched')
                    or report.get('error')):
                break
            targets = _repair_targets(report,by_layer,objects,failed)
            for group,metric in report['observed'].items():
                if metric['ok']:
                    continue
                if group not in ('joints','points'):
                    raise ValueError('Cannot repair protected or static channels')
                failed.update(metric['frames_over'])
                failed.update(v['worst']['frame'] for v in metric['metrics'].values() if v['failed'])
            spans = _repair_spans(by_layer,failed,targets)
            if not spans or _keys()!=keys:
                break
            info['repairs'].append(dict(frames=sorted(failed),spans=spans,
                restored=sum(b-a-1 for _,a,b in spans),scalar_max=report['scalar_max'],
                peaks={k:{ch:v['max'] for ch,v in m['metrics'].items()}
                       for k,m in report['observed'].items() if not m['ok']}))
            report = dict(status='partial',applied=True,ok=False,layout_matched=False)
            info['removed_sections'] = None
            _restore_spans(ds,backup,spans)
            _repair_plan(info,spans,original,keys)
            report = _verify(before,keys,limits,first,last,fixed,guard_limits)
        except Exception as exc:
            report.update(ok=False,status='partial',error=str(exc))
            break
    return dict(info,**report)
