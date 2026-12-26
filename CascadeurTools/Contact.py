"""Calibrated biped support markers, moving planes and contact intervals. Y is up."""
from . import IK, Sampling, Timeline, _core, _ik_math as g
from ._ik_math import np

_MARKERS = ('heel','ball','toe')
_GROUPS = {'heel':('heel',), 'ball':('ball',), 'toe':('toe',),
           'flat':_MARKERS, 'air':()}
_LEG = dict(hip='thigh_MainPoint',knee='calf_MainPoint',ankle='foot_MainPoint',
            heel='foot_Self0Point',ball='toe_MainPoint',toe='toe_DirectionPoint',
            edge='toe_AdditionalPoint',side='calf_AdditionalPoint',pole='calf_LimbDir')
_CENTER = dict(center='pelvis_MainPoint',front='pelvis_AdditionalPoint',spine='stomach_MainPoint')


def profile(reference=0, *, rig=None, mapping=None, floor=0.):
    """Resolve one biped and measure point heights at a trusted level standing frame."""
    floor = g.number(floor,-3e38)
    ctx = IK._Pose(reference)
    if rig is not None:
        from . import Skeleton
        obj = Skeleton.resolve(rig,ctx.ds)
        ctx.rig = next((r for r in ctx.rigs if ctx.bv.get_behaviour_owner(r)==obj),None)
        if ctx.rig is None:
            raise ValueError('Expected RigInfo owner')
    if ctx.rig is None:
        if len(ctx.rigs)!=1:
            raise ValueError('Specify rig owner')
        ctx.rig = next(iter(ctx.rigs))
    members = ctx.rigs[ctx.rig]
    defaults = {s:{k:v+'_'+s for k,v in _LEG.items()} for s in ('l','r')}
    defaults['pelvis'] = dict(_CENTER)
    names = {ctx.mv.get_object_name(o) for o in members}
    # Mannequin and Quinn use ball and spine_01 instead of toe and stomach.
    for group in defaults.values():
        for k,v in group.items():
            alias = v.replace('toe_', 'ball_').replace('stomach_', 'spine_01_')
            if v not in names and alias in names:
                group[k] = alias
    if mapping is None:
        mapping = {}
    if not isinstance(mapping,dict) or set(mapping)-defaults.keys():
        raise ValueError('Provide l, r or pelvis override groups')
    groups = {}
    for s,fields in defaults.items():
        overrides = mapping.get(s,{})
        if not isinstance(overrides,dict) or set(overrides)-fields.keys():
            raise ValueError('Unknown role in '+s)
        group = groups[s] = {}
        for name,ref in {**fields,**overrides}.items():
            matches = [o for o in members if str(o)==ref or ctx.mv.get_object_name(o)==ref]
            if len(matches)!=1:
                raise ValueError('Missing or ambiguous '+s+'.'+name+': '+str(ref))
            o = ctx.point(matches[0])
            group[name] = str(o)
    if len(ctx.data)!=sum(map(len,groups.values())):
        raise ValueError('Point roles must be distinct')
    positions = {str(k):v.tolist() for k,v in ctx.initial.items()}
    return dict(format='CascadeurTools.Contact/1',source=Sampling._source(ctx.ds),
                rig=str(ctx.bv.get_behaviour_owner(ctx.rig)),reference=reference,
                floor=floor, roles=groups, rest=positions)


def surface(origin=(0,0,0), normal=(0,1,0), forward=(0,0,1)):
    """Build a rigid right-handed support frame from a world origin, upward normal and heading."""
    y = g.unit(g.vector(normal))
    z = g.unit(g.radial(g.vector(forward),y))
    return _frame(g.vector(origin),np.column_stack([np.cross(y,z),y,z]))


def _frame(origin,axes):
    if axes[1,1]<=1e-5:
        raise ValueError('Floor normal must face upward')
    return dict(origin=origin.tolist(),axes=axes.tolist())


def platform(reference, first, last, *, offset=(0,0,0), normal=(0,1,0), forward=(0,0,1)):
    """Read animated world transforms of a rigid platform. Offset is in unscaled local units."""
    sample = Sampling.capture(reference,first,last,space='global')
    if len(sample['tracks'])!=1:
        raise ValueError('Provide one platform')
    data = next(iter(sample['tracks'].values()))['values']
    local = surface(offset,normal,forward)
    result = {}
    for f,p,q in zip(sample['frames'],data['position'],data['rotation']):
        rot = g.quaternion(q)
        result[str(f)] = _frame(g.vector(p)+rot@g.vector(offset),rot@np.array(local['axes']))
    return result


def _axes(plane):
    if not isinstance(plane,dict) or set(plane)!={'origin','axes'}:
        raise ValueError('Expected a Contact.surface frame')
    axes = np.array([g.vector(row) for row in plane['axes']])
    if (axes.shape!=(3,3) or g.norm(axes.T@axes-np.eye(3))>1e-6
            or np.linalg.det(axes)<0 or axes[1,1]<=1e-5):
        raise ValueError('Invalid support axes')
    return g.vector(plane['origin']),axes


def _planes(ground,frames,floor):
    if ground is None:
        ground = surface([0,floor,0])
    if not isinstance(ground,dict):
        raise ValueError('Use a surface or frame map')
    if 'origin' in ground:
        return [_axes(ground)]*len(frames)
    if any(str(f) not in ground for f in frames):
        raise ValueError('Need one support frame per sampled frame, with string keys')
    return [_axes(ground[str(f)]) for f in frames]


def _validate(model):
    if (model['format']!='CascadeurTools.Contact/1' or set(model['roles'])!={'l','r','pelvis'}
            or model['source']!=Sampling._source(_core.domain_scene())):
        raise ValueError('Rebuild the profile for this scene')
    keys = []
    for s,group in model['roles'].items():
        if set(group)!=set(_CENTER if s=='pelvis' else _LEG):
            raise ValueError('Invalid point roles')
        keys.extend(group.values())
    ctx = IK._Pose(model['reference'])
    for ref in keys:
        ctx.point(ref)
        g.vector(model['rest'][ref])
    if len(set(keys))!=len(keys) or str(ctx.bv.get_behaviour_owner(ctx.rig))!=model['rig']:
        raise ValueError('Rig mismatch')
    g.number(model['floor'],-3e38)
    return keys


def _read(model,first,last,ground):
    Timeline._range(first,last)
    keys = _validate(model)
    data = Sampling.capture(keys,first,last,space='global',channels=['position'])
    if isinstance(ground,dict) and set(ground)=={'l','r'}:
        planes = {s:_planes(v,data['frames'],model['floor']) for s,v in ground.items()}
    else:
        planes = dict.fromkeys(('l','r'),_planes(ground,data['frames'],model['floor']))
    world = {k:np.array(t['values']['position']) for k,t in data['tracks'].items()}
    local = {}
    for s in ('l','r'):
        local[s] = {}
        for m in _MARKERS:
            key = model['roles'][s][m]
            path = np.array([a.T@(p-o) for p,(o,a) in zip(world[key],planes[s])])
            path[:,1] -= model['rest'][key][1]-model['floor']
            local[s][m] = path
    return data['frames'],world,local,planes


def _runs(values):
    i = 0
    while i<len(values):
        j = i+1
        while j<len(values) and values[j]==values[i]:
            j += 1
        yield i,j,values[i]
        i = j


def _segment(points, height, speed, release, minimum):
    flags = {}
    for role in _MARKERS:
        path = points[role]
        delta = np.linalg.norm(np.diff(path,axis=0),axis=1)
        mask = []
        for i,p in enumerate(path):
            factor = release if mask and mask[-1] else 1.
            near = min(delta[max(0,i-1):i+1],default=0.)
            mask.append(bool(abs(p[1])<=height*factor and near<=speed*factor))
        for a,b,active in list(_runs(mask)):
            if active and b-a<minimum:
                mask[a:b] = [False]*(b-a)
        flags[role] = mask
    phases = []
    for heel,ball,toe in zip(*(flags[k] for k in _MARKERS)):
        if heel and ball and toe:
            phases.append('flat')
        elif heel:
            phases.append('heel')
        elif toe and not ball:
            phases.append('toe')
        elif ball:
            phases.append('ball')
        else:
            phases.append('air')
    return phases


def _detect(frames,local,height,speed,release,minimum):
    height,speed,release = g.number(height),g.number(speed),g.number(release,1.)
    if type(minimum)!=int or minimum<1:
        raise ValueError('minimum must be positive')
    result = []
    for s in ('l','r'):
        phases = _segment(local[s],height,speed,release,minimum)
        for i,j,phase in _runs(phases):
            if phase!='air':
                result.append(dict(side=s,first=frames[i],last=frames[j-1],phase=phase))
    return result


def detect(model, first, last, *, ground=None, height=0.5, speed=0.5, release=1.5, minimum=2):
    """Return calibrated contact intervals. Speed is relative scene units per data frame."""
    frames,_,local,_ = _read(model,first,last,ground)
    return _detect(frames,local,height,speed,release,minimum)


def _schedule(segments,frames):
    if not isinstance(segments,list):
        raise ValueError('Use a list of intervals')
    out = {}
    for i,seg in enumerate(segments):
        required = {'first','last','side','phase'}
        if not isinstance(seg,dict) or not required<=seg.keys() or set(seg)-required-{'anchor','roll'}:
            raise ValueError('Expected first, last, side, phase and optional anchor or roll')
        s,a,b,m = (seg[k] for k in ('side','first','last','phase'))
        Timeline._range(a,b)
        if s not in ('l','r') or m not in _GROUPS or m=='air' or a<frames[0] or b>frames[-1]:
            raise ValueError('Invalid interval, side or contact phase')
        if 'anchor' in seg:
            g.vector(seg['anchor'],2)
        if 'roll' in seg:
            if m=='flat':
                raise ValueError('Use a pivot phase for roll')
            if max(abs(g.vector(seg['roll'],2)))>=90:
                raise ValueError('Roll endpoints must be within 90 degrees')
            if a==b and seg['roll'][0]!=seg['roll'][1]:
                raise ValueError('Single frame needs one roll angle')
        for f in range(a,b+1):
            if (s,f) in out:
                raise ValueError('Contact overlap on one foot')
            out[s,f] = i
    return out


def _measure(frames,local,segments,limit):
    _schedule(segments,frames)
    if type(limit)!=int or limit<0:
        raise ValueError('Use a nonnegative limit')
    rows = []
    handoffs = []
    ends = {(r['side'],r['last']) for r in segments}
    for seg in segments:
        i,j = seg['first']-frames[0],seg['last']-frames[0]+1
        s,m = seg['side'],seg['phase']
        if (s,seg['first']-1) in ends:
            role = 'ball' if m=='flat' else m
            p = local[s][role]
            handoffs.append(dict(side=s,frame=seg['first'],point=role,
                                 step=g.norm((p[i]-p[i-1])[[0,2]])))
        peak = height = penetration = offset = 0.
        for role in _GROUPS[m]:
            path = local[s][role][i:j]
            xy = path[:,[0,2]]
            anchor = xy[0]
            if 'anchor' in seg and role==('ball' if m=='flat' else m):
                anchor = g.vector(seg['anchor'],2)
            height = max(height,float(np.max(abs(path[:,1]))))
            offset = max(offset,float(np.linalg.norm(xy-anchor,axis=1).max()))
            peak = max(peak,float(np.linalg.norm(xy-xy[0],axis=1).max()))
        for path in local[s].values():
            penetration = max(penetration,float(-min(path[i:j,1])))
        rows.append(dict(side=s,phase=m,first=seg['first'],last=seg['last'],
                         drift=peak if j-i>1 else None,anchor_error=offset,
                         height=height,penetration=penetration))
    return dict(count=len(rows),samples=sum(r['last']-r['first']+1 for r in rows),
                max_handoff=max((h['step'] for h in handoffs),default=None),
                handoffs=sorted(handoffs,key=lambda h:-h['step'])[:limit],
                max_drift=max((r['drift'] for r in rows if r['drift'] is not None),default=None),
                max_height=max((r['height'] for r in rows),default=None),
                max_anchor_error=max((r['anchor_error'] for r in rows),default=None),
                max_penetration=max((r['penetration'] for r in rows),default=None),
                intervals=sorted(rows,key=lambda r:-max(r['anchor_error'],r['height'],r['penetration']))[:limit])


def measure(model, first, last, segments, *, ground=None, limit=10):
    """Measure platform-relative slip, contact offset, normal gap and deepest penetration."""
    frames,_,local,_ = _read(model,first,last,ground)
    return _measure(frames,local,segments,limit)
