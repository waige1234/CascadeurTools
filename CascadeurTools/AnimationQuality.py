"""Read-only animation diagnostics. Thresholds are review criteria, not physical laws."""
import hashlib
import json
import math
from . import AnimationDiff as D, AutoPhysics, Sampling, Timeline

_HINTS = {
    'speed': 'Check spacing, cuts and root motion.',
    'acceleration': 'Inspect the keys on both sides of the velocity change.',
    'jerk': 'Review abrupt acceleration changes and tangent continuity.',
    'jitter': 'Inspect isolated position reversals before smoothing.',
    'angular_speed': 'Inspect rapid turns and orientation discontinuities.',
    'angular_jitter': 'Inspect isolated rotation spikes before smoothing.',
    'length': 'Check bone scale, stretch and parent transforms.',
    'asymmetry': 'Check the paired lengths and asymmetric posing.',
    'angle': 'Inspect local orientation against the supplied reference.',
    'twist': 'Review axial rotation against the reference and local axis.',
    'loop_position': 'Align the first and final positions or remove root travel.',
    'loop_rotation': 'Align the first and final orientations.',
    'loop_velocity': 'Check segment velocities on either side of the seam.',
    'slip': 'Check contact intervals and measure drift in the support frame.',
    'penetration': 'Check the floor height, support radius and point position.',
    'floating': 'Check contact height during the declared planted interval.',
    'unsupported': 'Inspect the expected support interval and point speeds.',
    'balance': 'Review the projected center of mass and support polygon.'
}
_DEFAULTS = dict(speed=1000., acceleration=30000., jerk=900000., jitter=1.,
                 angular_speed=1440., angular_jitter=5., length=.05, asymmetry=.1,
                 loop_position=.1, loop_rotation=1., loop_velocity=10.,
                 slip=.1, penetration=.1, floating=.5, balance=1.)


def thresholds():
    """Return the default scene-unit, second and degree review thresholds."""
    return _DEFAULTS.copy()


def _number(x, positive=False):
    if type(x) not in (int, float) or not math.isfinite(x) or (x <= 0 if positive else x < 0):
        raise ValueError('Expected finite ' + ('positive' if positive else 'nonnegative') + ' number')
    return x


class _Report:
    def __init__(self, limit, limits):
        if type(limit) is not int or limit < 0:
            raise ValueError('limit must be a nonnegative integer')
        self.limit = limit
        self.limits = thresholds()
        if limits is not None:
            if not isinstance(limits, dict) or set(limits) - self.limits.keys():
                raise ValueError('Unknown threshold')
            self.limits.update({k:_number(v) for k,v in limits.items()})
        self.data = {}
        self.frames = set()
        self.examples = []

    def test(self, kind, value, frame, key, name, bound=None):
        _number(value)
        threshold = self.limits[kind] if bound is None else _number(bound)
        item = self.data.setdefault(kind, dict(tests=0, failures=0, max=0., worst=None))
        item['tests'] += 1
        event = dict(kind=kind, id=key, name=name, frame=frame, value=value, threshold=threshold)
        if value > item['max'] or item['worst'] is None:
            item.update(max=value, worst=event)
        if value > threshold:
            item['failures'] += 1
            self.frames.add(frame)
            if self.limit:
                self.examples.append(event)
                self.examples.sort(key=lambda e: -e['value']/max(e['threshold'], 1e-12))
                del self.examples[self.limit:]

    def finish(self, scope, **meta):
        if not self.data:
            raise ValueError('No applicable checks for these samples')
        failed = [k for k,r in self.data.items() if r['failures']]
        # Give every tested category equal weight, independent of skeleton size.
        score = 100*(1-sum(r['failures']/r['tests'] for r in self.data.values())/len(self.data))
        stamp = json.dumps([scope,meta],sort_keys=True,allow_nan=False)
        return dict(ok=not failed, status='matched' if not failed else 'review',
                    scope=hashlib.sha256(stamp.encode()).hexdigest(),
                    score=round(score, 6), metrics=self.data,
                    failures=sum(r['failures'] for r in self.data.values()),
                    failed_frames=len(self.frames), frames_over=sorted(self.frames)[:self.limit],
                    examples=self.examples, hints={k:_HINTS[k] for k in failed}, **meta)


def _resolve(tracks, ref):
    if ref in tracks:
        return ref
    keys = [k for k,t in tracks.items() if t['name'] == ref]
    if len(keys) != 1:
        raise ValueError('Missing or ambiguous track: ' + str(ref))
    return keys[0]


def _delta(a, b, fps):
    return [(y-x)*fps for x,y in zip(a,b)]


def _unit(q):
    n = math.hypot(*q)
    if n < 1e-12 or not math.isfinite(n):
        raise ValueError('Undefined axis or quaternion')
    return [x/n for x in q]


def _midpoint(a, b):
    a, b = _unit(a), _unit(b)
    sign = -1 if sum(x*y for x,y in zip(a,b)) < 0 else 1
    return _unit([x+sign*y for x,y in zip(a,b)])


def _twist(ref, q, axis):
    # Vector part of conjugate(reference) * current projected on the local axis.
    w,x,y,z = _unit(ref)
    s,a,b,c = _unit(q)
    dot = w*s+x*a+y*b+z*c
    v = (w*a-x*s-y*c+z*b, w*b-y*s-z*a+x*c, w*c-z*s-x*b+y*a)
    projection = sum(i*j for i,j in zip(v,axis))
    if math.hypot(dot,projection) < 1e-10:
        raise ValueError('Twist undefined for a perpendicular half turn')
    return math.degrees(2*math.atan2(abs(projection),abs(dot)))


def _lengths(sample, key):
    tracks = sample['tracks']
    row = tracks[key]
    p = row['values']['position']
    if row['parent'] in tracks:
        if sample['space'] == 'local':
            return [math.hypot(*v) for v in p]
        parent = tracks[row['parent']]['values']['position']
        return [math.dist(x,y) for x,y in zip(p,parent)]
    return None


def analyze(sample, fps, *, limits=None, loop=False, pairs=None, joints=None, limit=10):
    """Check contiguous transforms. Pairs compare bone lengths. Joint limits use local degrees."""
    Sampling._validate(sample)
    fps = _number(fps, True)
    frames, tracks = sample['frames'], sample['tracks']
    if (len(frames) < 2 or frames != list(range(frames[0], frames[-1]+1))
            or type(loop) is not bool):
        raise ValueError('Need consecutive ascending frames, at least two, and a boolean loop')
    r = _Report(limit, limits)
    lengths = {}
    for key,row in tracks.items():
        name = row['name']
        p = row['values'].get('position')
        q = row['values'].get('rotation')
        if p:
            sequence = p
            for order,kind in enumerate(('speed','acceleration','jerk'),1):
                sequence = [_delta(a,b,fps) for a,b in zip(sequence,sequence[1:])]
                for f,v in zip(frames[order:],sequence):
                    r.test(kind,math.hypot(*v),f,key,name)
                if order == 1:
                    if loop:
                        r.test('loop_position',math.dist(p[0],p[-1]),frames[-1],key,name)
                        if len(sequence) > 1:
                            r.test('loop_velocity',math.dist(sequence[0],sequence[-1]),frames[-1],key,name)
                    for f,u,v in zip(frames[1:],sequence,sequence[1:]):
                        reversal = sum(x*y for x,y in zip(u,v)) < 0
                        r.test('jitter',math.dist(u,v)/(2*fps) if reversal else 0.,f,key,name)
            values = _lengths(sample,key)
            if values:
                lengths[key] = values
                for f,v in zip(frames,values):
                    r.test('length',abs(v-values[0]),f,key,name)
        if q:
            for f,a,b in zip(frames[1:],q,q[1:]):
                r.test('angular_speed',D._distance('rotation',a,b)*fps,f,key,name)
            for f,a,b,c in zip(frames[1:],q,q[1:],q[2:]):
                r.test('angular_jitter',D._distance('rotation',b,_midpoint(a,c)),f,key,name)
            if loop:
                r.test('loop_rotation',D._distance('rotation',q[0],q[-1]),frames[-1],key,name)
    for left,right in pairs or []:
        a,b = _resolve(tracks,left),_resolve(tracks,right)
        if a == b or a not in lengths or b not in lengths:
            raise ValueError('Pairs require two distinct bone lengths')
        for f,x,y in zip(frames,lengths[a],lengths[b]):
            r.test('asymmetry',abs(x-y),f,a,tracks[a]['name']+' / '+tracks[b]['name'])
    for ref,rule in (joints or {}).items():
        key = _resolve(tracks, ref)
        row = tracks[key]
        if (sample['space'] != 'local' or 'rotation' not in row['values'] or
                set(rule)-{'reference','angle','twist','axis'} or not ('angle' in rule or 'twist' in rule)
                or ('twist' in rule) != ('axis' in rule)):
            raise ValueError('Use local rotation with angle or twist and axis')
        q = row['values']['rotation']
        base = rule.get('reference',q[0])
        Sampling._check_vector('rotation',base)
        if 'axis' in rule:
            Sampling._check_vector('position',rule['axis'])
            axis = _unit(rule['axis'])
        for f,v in zip(frames,q):
            if 'angle' in rule:
                r.test('angle',D._distance('rotation',base,v),f,key,row['name'],rule['angle'])
            if 'twist' in rule:
                r.test('twist',_twist(base,v,axis),f,key,row['name'],rule['twist'])
    scope = [sample['source'],{k:[t['name'],t['parent'],t['bindings']] for k,t in tracks.items()},
             loop,pairs,joints]
    return r.finish(scope,first=frames[0],last=frames[-1],fps=fps,objects=len(tracks),
                    space=sample['space'],channels=sample['channels'],limits=r.limits)


def scan(first, last, references=None, *, space='global', channels=('position','rotation'),
         fps=None, limits=None, loop=False, pairs=None, joints=None, limit=10):
    """Sample the active scene and audit motion without moving the playhead."""
    if fps is None:
        fps = Timeline.playback()['fps']
    data = Sampling.capture(references,first,last,space=space,channels=channels)
    return analyze(data,fps,limits=limits,loop=loop,pairs=pairs,joints=joints,limit=limit)


def support(first, last, references=None, *, floor=0., center=None, contacts=None,
            grounded=None, limits=None, limit=10):
    """Audit estimated support, penetration and COM. Contacts are [point, first, last] rows."""
    from . import Pose, Skeleton, _core
    r = _Report(limit,limits)
    info = AutoPhysics.support(first,last,references,center,floor,0.1)
    names = info['names']
    ds = _core.domain_scene()
    for f in range(first,last+1):
        row = info['frames'][str(f)]
        # No footprint in flight. Keep that separate from support-interval errors.
        if row['margin'] is not None:
            r.test('balance',max(0,-row['margin']),f,'com','COM')
    paths = Sampling.capture(list(names),first,last,space='global',channels=['position'])
    gaps = {}
    for key,name in names.items():
        obj = _core.csc().model.ObjectId(key)
        radius = Pose._data_id(ds,obj,'FulcrumPoint','collision_radius')
        points = paths['tracks'][key]['values']['position']
        gaps[key] = []
        for f,p in enumerate(points,first):
            gap = p[1]-floor-Pose._read_value(ds,radius,f)
            gaps[key].append(gap)
            r.test('penetration',max(0,-gap),f,key,name)
    for start,end in grounded or []:
        _span(first,last,start,end)
        for f in range(start,end+1):
            r.test('unsupported',int(not info['frames'][str(f)]['points']),f,'com','COM',0)
    for ref,start,end in contacts or []:
        _span(first,last,start,end)
        obj = Skeleton.resolve(ref,ds)
        key = str(obj)
        if key not in names:
            raise ValueError('Contact not in support set')
        points = paths['tracks'][key]['values']['position'][start-first:end-first+1]
        for f,p in enumerate(points,start):
            gap = gaps[key][f-first]
            r.test('floating',max(0,gap),f,key,names[key])
            r.test('slip',math.hypot(p[0]-points[0][0],p[2]-points[0][2]),f,key,names[key])
    scope = [Sampling._source(ds),names,floor,center,contacts,grounded]
    return r.finish(scope,first=first,last=last,estimated=True,limits=r.limits)


def _span(first,last,start,end):
    Timeline._range(start,end)
    if not first <= start <= end <= last:
        raise ValueError('Interval outside audit')


def compare(before, after):
    """Compare like-for-like reports and flag categories with increased counts or peaks."""
    if before['scope'] != after['scope'] or before['metrics'].keys() != after['metrics'].keys():
        raise ValueError('Different audit scope or settings')
    changes = {}
    for k, old in before['metrics'].items():
        new = after['metrics'][k]
        if new['tests'] != old['tests']:
            raise ValueError('Different check counts')
        changes[k] = dict(failures=new['failures']-old['failures'], peak=new['max']-old['max'])
    return dict(ok=after['ok'],status=after['status'],
                score_delta=after['score']-before['score'], changes=changes,
                remaining=after['failures'], worse=[k for k,v in changes.items()
                if v['failures'] > 0 or v['peak'] > 0])
