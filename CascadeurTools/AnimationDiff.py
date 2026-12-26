"""Compare evaluated transforms. Frame indices must agree, no implicit resampling."""
import heapq
import math
from . import Sampling


def _distance(channel, a, b):
    if channel != 'rotation':
        d = math.dist(a, b)
        if not math.isfinite(d):
            raise ValueError('Non-finite distance')
        return d
    # Shortest quaternion arc. Chord lengths avoid acos precision loss near zero.
    na, nb = math.hypot(*a), math.hypot(*b)
    x = [v/na for v in a]
    y = [v/nb for v in b]
    d1, d2 = math.dist(x, y), math.dist(x, [-v for v in y])
    return math.degrees(4 * math.atan2(min(d1, d2), max(d1, d2)))


def _compare(a, b, position, rotation, scale, limit):
    thresholds = dict(position=position, rotation=rotation, scale=scale)
    if (type(limit) is not int or limit < 0 or
            any(type(t) not in (int, float) or not math.isfinite(t) or t < 0
                for t in thresholds.values())):
        raise ValueError('Expected nonnegative finite thresholds and an integer limit')
    metrics = {}
    bad_frames, bad_objects = set(), set()
    failures = 0
    worst = []
    count = len(a['tracks']) * len(a['frames'])
    for ch in a['channels']:
        tol = thresholds[ch]
        peak = squares = misses = 0
        location = None
        for key, row in a['tracks'].items():
            left, right = row['values'][ch], b['tracks'][key]['values'][ch]
            for frame, x, y in zip(a['frames'], left, right):
                err = _distance(ch, x, y)
                if err > peak:
                    squares = squares*(peak/err)**2
                    peak = err
                    location = dict(frame=frame, id=key, name=row['name'])
                if peak:
                    squares += (err/peak)**2
                if err > tol:
                    misses += 1
                    failures += 1
                    bad_frames.add(frame)
                    bad_objects.add(key)
                    if limit:
                        entry = (err, frame, key)
                        if len(worst) < limit:
                            heapq.heappush(worst, entry)
                        else:
                            heapq.heappushpop(worst, entry)
        metrics[ch] = dict(max=peak, rms=peak*math.sqrt(squares/count), worst=location,
                           threshold=tol, failed=misses, unit={'rotation': 'deg',
                           'position': 'scene', 'scale': 'ratio'}[ch],
                           examples=[dict(error=d, frame=f, id=k, name=a['tracks'][k]['name'])
                                     for d, f, k in sorted(worst, reverse=True)])
        worst.clear()
    return dict(ok=failures == 0, status='matched' if not failures else 'exceeded',
                samples=count, frames=len(a['frames']), objects=len(a['tracks']),
                failures=failures, failed_frames=len(bad_frames), failed_objects=len(bad_objects),
                frames_over=sorted(bad_frames)[:limit], metrics=metrics)


def compare(before, after, *, position=0.0001, rotation=0.0001, scale=0.0001, limit=10):
    """Compare aligned samples with absolute tolerances. Rotation in degrees, examples per channel."""
    Sampling._validate(before)
    Sampling._validate(after)
    Sampling._compatible(before, after)
    return _compare(before, after, position, rotation, scale, limit)


def check(sample, references=None, frames=None, *, position=0.0001, rotation=0.0001,
          scale=0.0001, limit=10, scene=None):
    """Resample a baseline or subset. full_baseline only covers the original sampled scope."""
    base, current = Sampling._pair(sample, references, frames, scene)
    report = _compare(base, current, position, rotation, scale, limit)
    report['full_baseline'] = (len(sample['frames']) == report['frames'] and
                               len(sample['tracks']) == report['objects'])
    return report
