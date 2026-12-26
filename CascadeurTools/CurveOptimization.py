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


def _layers_safe(ds, ids, keys, frames):
    for layer in ids:
        sections = keys[str(layer)]['sections']
        baseline = sections[str(frames[0])]
        for f in frames:
            s = sections[str(f)]
            if (s['label'] is not None or s['description'] or s['tangents'] != 'Continuous'
                    or any(abs(s[k]-1/3)>1e-5 for k in ('left_weight_velocity','right_weight_velocity'))
                    or any(s[k] != 'Free' for k in ('key_fixation','interval_fixation'))
                    or s['key_ik_fk'] != baseline['key_ik_fk'] or s['interval_ik_fk'] != baseline['interval_ik_fk']
                    or f != frames[-1] and s['interpolation'] not in ('STEP','LINEAR')):
                raise ValueError('Protect labeled, fixed, custom or switching sections: '+str(f))
        bv = ds.behaviour_viewer()
        for obj in ds.layers_viewer().layer(layer).obj_ids:
            if not bv.get_behaviour_by_name(obj,'ManipulatorLocker').is_null():
                for f in frames:
                    if any(any(flags or []) for flags in Controller.locks(obj,f,ds).values()):
                        raise ValueError('Locked transform on target track')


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


def _verify(before, expected, limits, first, last, protected):
    errors = {}
    ok = layout = _keys() == expected
    for kind,base in before.items():
        after = Sampling.resample(base)
        report = D.compare(base,after,limit=3,**limits)
        outside = [f for f in base['frames'] if f<=first or f>=last or f in protected]
        if outside:
            guard = D.compare(Sampling._subset(base,None,outside),
                              Sampling._subset(after,None,outside),limit=2)
            errors[kind+'_protected'] = guard
            if not guard['ok']:
                ok = False
        errors[kind] = report
        ok = ok and report['ok']
    return dict(ok=ok,status='matched' if ok else 'partial',applied=True,
                layout_matched=layout,observed=errors)


def _commit(label,change,ds,before,expected,limits,first,last,protected,update=True):
    try:
        _core.edit(label,change,ds,update=update)
    except Exception as exc:
        return dict(ok=False,status='partial',applied=None,error=str(exc))
    try:
        return _verify(before,expected,limits,first,last,set(protected or ()))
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
    ds = _ready(first,last,layer_ids,apply)
    ids = _layers(ds,layer_ids,first,last)
    frames = list(range(first,last+1))
    keys = _keys()
    _layers_safe(ds,ids,keys,frames)
    limits = _limits(position,rotation,scale)
    fixed = _protect(frames,protected)
    scalar = Q._number(scalar)
    pinned, samples = _scalar_keys(ds,ids,frames,scalar)
    fixed.update(pinned)
    before = _snapshot(ds)
    objects = {str(o) for layer in ids for o in ds.layers_viewer().layer(layer).obj_ids}
    curves = [(ch,values[first:last+1]) for s in before.values() for k,t in s['tracks'].items()
              if k in objects for ch,values in t['values'].items()]
    sampled = set().union(*(s['tracks'] for s in before.values()))
    for layer in ids:
        if not sampled.intersection(str(o) for o in ds.layers_viewer().layer(layer).obj_ids):
            raise ValueError('Require sampled joints or points on every track')
    if scalar:
        curves.extend(('scalar', [[v] for v in values]) for values in samples.values()
                      if type(values[0])==float and min(values)!=max(values))
    plan = _simplify(frames,curves,dict(limits,scalar=scalar),fixed,max_gap)
    info = dict(plan,tracks=len(ids),removed_sections=0)
    if not apply or not plan['remove']:
        return dict(info,status='preview' if plan['remove'] else 'unchanged',applied=False)
    # Adjacent baked keys use STEP. Only the new gaps need LINEAR spans.
    linear = _core.csc().layers.layer.Interpolation.LINEAR
    patches = []
    for layer in ids:
        row = keys[str(layer)]
        for f in plan['remove']:
            row['sections'].pop(str(f))
            row['frames'].remove(f)
        for a,b in zip(plan['keep'],plan['keep'][1:]):
            if b-a>1:
                section = Keyframe._copy_section(ds.layers_viewer().layer(layer).section(a))
                patches.append((layer,a,Keyframe._patch_section(section,dict(interpolation=linear))))
                row['sections'][str(a)]['interpolation'] = 'LINEAR'
    def change(model,update,su):
        le = model.layers_editor()
        for layer in ids:
            for f in plan['remove']:
                le.unset_section(f,layer)
        for layer,f,section in patches:
            le.set_section(section,f,layer)
    report = _commit('Reduce baked keys',change,ds,before,keys,limits,first,last,protected,update=False)
    if report.get('layout_matched'):
        info['removed_sections'] = len(ids)*len(plan['remove'])
    if report.get('applied'):
        try:
            peak = 0.
            dv = ds.data_viewer()
            for data, values in samples.items():
                for f, old in zip(frames, values):
                    actual = dv.get_data_value(data,f)
                    if type(old)!=type(actual) or type(old)!=float and old!=actual:
                        raise ValueError('Discrete channel changed at frame '+str(f))
                    peak = max(peak,Q._number(abs(actual-old)))
            report['scalar_max'] = peak
            if peak>scalar:
                report.update(ok=False,status='partial')
        except Exception as exc:
            report.update(ok=False,status='partial',error=str(exc))
    return dict(info,**report)
