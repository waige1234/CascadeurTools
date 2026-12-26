"""Rational sample clocks, offline interpolation and cross-scene pose comparisons."""
from fractions import Fraction
from . import AnimationDiff as D, CurveOptimization as C, Sampling


def _rate(value):
    if isinstance(value,dict) and set(value)=={'numerator','denominator'}:
        value = [value['numerator'],value['denominator']]
    if isinstance(value,(list,tuple)):
        if len(value)!=2 or any(type(n)!=int or n<=0 for n in value):
            raise ValueError('Use two positive integers')
        value = Fraction(*value)
    elif type(value) in (int,str,float):
        try:
            value = Fraction(str(value))
        except ZeroDivisionError as exc:
            raise ValueError('Zero frame rate denominator') from exc
    else:
        raise ValueError('Use an exact rate such as 24000/1001')
    if not 0<value<=1000000:
        raise ValueError('Rate outside range')
    return value


def _round(x,mode):
    if mode=='nearest':
        return int(x+Fraction(1,2))
    if mode=='floor':
        return int(x)
    if mode=='ceil':
        return -(-x.numerator//x.denominator)
    raise ValueError('Choose floor, nearest or ceil')


def clock(fps, count, *, start=0):
    """Describe inclusive sample endpoints as exact fractions. Decimals are literal."""
    r = _rate(fps)
    if type(count)!=int or count<1 or type(start)!=int:
        raise ValueError('Expected integer origin and positive sample count')
    return dict(rate=str(r),numerator=r.numerator,denominator=r.denominator,
                first=start,last=start+count-1,count=count,start_seconds=str(start/r),
                end_seconds=str((start+count-1)/r),duration=str((count-1)/r))


def plan(count, source_fps, target_fps, *, end='nearest', details=False):
    """Plan a duration-based conversion, including source-key collisions and end drift."""
    a,b = _rate(source_fps),_rate(target_fps)
    src = clock(str(a),count)
    n = 1+_round((count-1)*b/a,end)
    if max(count,n)>1000000 or type(details)!=bool:
        raise ValueError('Use at most one million samples and a boolean details')
    indices = [min(n-1,_round(i*b/a,'nearest')) for i in range(count)]
    unique = len(set(indices))
    report = dict(source=src,target=clock(str(b),n),end=end,collisions=count-unique,
                  interpolated_slots=n-unique,end_drift_seconds=float((n-1)/b-(count-1)/a),
                  max_key_shift_seconds=float(max(abs(j/b-i/a) for i,j in enumerate(indices))))
    if details:
        report['nearest_frames'] = indices
        report['source_coordinates'] = [str(i*a/b) for i in range(n)]
    return report


def _dense(sample):
    Sampling._validate(sample)
    frames = sample['frames']
    if frames!=list(range(frames[0],frames[0]+len(frames))):
        raise ValueError('Capture every frame in ascending order')
    return len(frames)


def _at(sample,coordinates):
    last = len(sample['frames'])-1
    grid = []
    for coord in coordinates:
        x = min(last,max(coord,0))
        grid.append((int(x),float(x-int(x))))
    result = dict(sample,source='derived:'+sample['source'],frames=list(range(len(grid))),
                  frame_count=len(grid),tracks={})
    for key,row in sample['tracks'].items():
        values = {ch:[v[i].copy() if not u else C._blend(ch,v[i],v[i+1],u)
                      for i,u in grid] for ch,v in row['values'].items()}
        result['tracks'][key] = dict(row,values=values,bindings=row['bindings'].copy(),
                                     static=list(row['static']))
    result['channels'] = list(sample['channels'])
    return result


def resample(sample, source_fps, target_fps, *, end='nearest'):
    """Resample a dense clip from its first pose. Linear vectors, SLERP rotations, endpoint hold."""
    report = plan(_dense(sample),source_fps,target_fps,end=end)
    step = _rate(source_fps)/_rate(target_fps)
    return dict(timing=report,sample=_at(sample,(i*step for i in range(report['target']['count']))))


def _align(a,b,mapping):
    if a['space']!=b['space'] or set(a['channels'])!=set(b['channels']):
        raise ValueError('Space and channels must agree')
    def names(s):
        result = {t['name']:k for k,t in s['tracks'].items()}
        if len(result)!=len(s['tracks']) or not all(result):
            raise ValueError('Unique, nonempty joint names required')
        return result
    left,right = names(a),names(b)
    if mapping is None:
        mapping = {}
    if not isinstance(mapping,dict) or set(mapping)-left.keys():
        raise ValueError('Map source names to destination names')
    pairs = {k:right.get(mapping.get(name,name)) for name,k in left.items()}
    if len(pairs)!=len(right) or set(pairs.values())!=set(right.values()):
        raise ValueError('Need exact one-to-one skeleton coverage')
    tracks = {}
    for k,v in pairs.items():
        pa = a['tracks'][k]['parent']
        row = b['tracks'][v]
        pb = row['parent']
        if pairs.get(pa)!=pb and (pa in pairs or pb in b['tracks']):
            raise ValueError('Different parent for '+row['name'])
        tracks[k] = row
    return dict(b,tracks=tracks)


def compare(source, observed, source_fps, observed_fps, *, mode='time', mapping=None,
            position=.001, rotation=.001, scale=.0001, seconds=.000001, limit=5):
    """Verify every source and observed pose, aligned by elapsed time or explicit proxy index."""
    import math
    n,m = _dense(source),_dense(observed)
    if mode not in ('time','index') or type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<0:
        raise ValueError('Use time or index mode and a finite nonnegative timing tolerance')
    a,b = _rate(source_fps),_rate(observed_fps)
    actual = _align(source,observed,mapping)
    drift = (m-1)/b-(n-1)/a
    step = Fraction(1) if mode=='index' else b/a
    args = position,rotation,scale,limit
    at_source = D._compare(source,_at(actual,(i*step for i in range(n))),*args)
    at_target = D._compare(actual,_at(source,(j/step for j in range(m))),*args)
    timing = abs(drift)<=seconds
    passed = (m==n if mode=='index' else timing) and at_source['ok'] and at_target['ok']
    return dict(ok=passed,status='matched' if passed else 'exceeded',mode=mode,
                source=clock(source_fps,n,start=source['frames'][0]),
                observed=clock(observed_fps,m,start=observed['frames'][0]),
                duration_ok=timing,end_drift_seconds=float(drift),same_rate=a==b,
                at_source=at_source,at_observed=at_target)
