"""Opt-in only, exclusively on live_character.begin('motion') copies, one call per stage."""
import json
import statistics
import time
from . import live_character as h
from CascadeurTools import (AnimationDiff as D, IKConstraints, Jobs, Keyframe, Pose,
                             Sampling as S, Scene, Timeline, Workflow as W)

_HAND = 'hand_MainPoint_l'
_CHANNELS = ['position', 'rotation', 'scale']


def _guard():
    h.guard()
    if (h._state['kind'] != 'motion' or Jobs.active() or IKConstraints.status()['active']
            or Timeline.playback()['playing']):
        raise RuntimeError('Expected idle motion copy')


def _require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def _state():
    return [Timeline.info(), Scene.selection(), sorted(Keyframe.list_keys(), key=lambda r: r['layer_id'])]


def _old(ids, frames, space):
    return [[Pose.get_transform(key, f, space) for f in frames] for key in ids]


def _same(sample, old):
    for track, poses in zip(sample['tracks'].values(), old):
        for ch in _CHANNELS:
            _require(track['values'][ch] == [p[ch] for p in poses], ch)


def baseline():
    """Read all joints and time identical subsets with both interfaces before any edits."""
    _guard()
    state = _state()
    start = time.perf_counter()
    base = S.capture(channels=_CHANNELS)
    elapsed = time.perf_counter()-start
    ids = list(base['tracks'])[:6]
    frames = [0, 32, 123]
    times = {'new': [], 'old': []}
    for i in range(5):
        rows = {}
        for mode in (['old', 'new'] if i%2 else ['new', 'old']):
            start = time.perf_counter()
            rows[mode] = (_old(ids, frames, 'local') if mode == 'old' else
                          S.capture(ids, frames=frames, channels=_CHANNELS))
            times[mode].append((time.perf_counter()-start)*1000)
        _same(rows['new'], rows['old'])
    _same(S.capture(ids, 0, 4, step=2, space='global', channels=_CHANNELS),
          _old(ids, [0, 2, 4], 'global'))
    _require(S.resample(base, ids, frames) == S.select(base, ids, frames), 'subset mismatch')
    check = D.check(base)
    hand = S.capture(_HAND, frames=[0, 32, 123], space='global', channels=['position'])
    _require(check['ok'] and state == _state(), check)
    h._state['workflow'] = (base, hand, state)
    return h.record('baseline', dict(samples=check['samples'], full_ms=elapsed*1000,
        medians_ms={k: statistics.median(v) for k, v in times.items()}, times_ms=times,
        bytes=len(json.dumps(base)), same=True))


def edit():
    """Apply one hand edit, then verify the failed gate prevented the sentinel frame change."""
    _guard()
    base, hand, state = h._state['workflow']
    _require(state == _state() and D.check(base)['ok'] and D.check(hand)['ok'], 'Baseline changed')
    steps = [
        dict(id='before', op='Sampling.capture',
             args=dict(references=_HAND, frames=[0, 32, 123], space='global', channels=['position'])),
        dict(id='skip', op='Timeline.set_frame', args=dict(frame=3),
             when={'from':'before', 'path':['frames', 0], 'test':'ne', 'value':0}),
        dict(id='move', op='Pose.translate', args=dict(references=[_HAND], offset=[1, 0, 0],
             frame={'$ref':'before', 'path':['frames', 1]})),
        dict(id='verify', op='AnimationDiff.check', args=dict(sample={'$ref':'before'}),
             output=dict(frames=['frames_over'], drift=['metrics','position','max'])),
        dict(id='sentinel', op='Timeline.set_frame', args=dict(frame=5))]
    path = h._state['folder']/'workflow.json'
    W.save(steps, path)
    report = W.run(W.load(path))
    h.record('edit', report)
    _require(report.get('stopped_at') == 'verify' and report['skipped'] == 1 and
             report['results'][-1].get('outcome') == 'exceeded' and state == _state(), report)
    return report


def inspect_edit():
    """Independent subsequent request, including unsampled neighbours and all sampled joints."""
    _guard()
    base, hand, state = h._state['workflow']
    diff = D.compare(hand, S.resample(hand))
    full = D.check(base)
    part = D.check(hand, frames=[0, 123])
    observed = Pose.get_transform(_HAND, 32)['position']
    expected = next(iter(hand['tracks'].values()))['values']['position'][1]
    _require(diff['frames_over'] == [32] and abs(observed[0]-expected[0]-1) < .001 and
             not full['ok'] and part['ok'] and not part['full_baseline'] and state == _state(), diff)
    return h.record('independent', dict(affected_frames=full['failed_frames'],
        affected_joints=full['failed_objects'], drift=diff['metrics']['position']['max'],
        peak_degrees=full['metrics']['rotation']['max'], subset=part['ok']))


def undo_edit():
    """Check ownership and mutation immediately before requesting one undo."""
    _guard()
    inspect_edit()
    return Scene.undo()


def after_undo():
    """Record any strict residuals after native undo. Discard this copy if unmatched."""
    _guard()
    base, hand, state = h._state['workflow']
    _require(state == _state() and D.check(hand)['ok'], 'Unexpected key/hand change')
    return h.record('undo_audit', D.check(base, limit=0))


def restored():
    """Verify a fresh copy against its baseline and exercise a successful multi-step workflow."""
    _guard()
    base, hand, state = h._state['workflow']
    check = D.check(base)
    _require(state == _state() and D.check(hand)['ok'] and check['ok'], check)
    result = W.run([
        dict(id='a', op='Sampling.capture', args=dict(channels=_CHANNELS)),
        dict(id='b', op='Sampling.resample', args=dict(sample={'$ref':'a'})),
        dict(id='c', op='AnimationDiff.compare',
             args=dict(before={'$ref':'a'}, after={'$ref':'b'}),
             require=[dict(path=['samples'], test='eq', value=check['samples'])],
             output=dict(max_angle=['metrics','rotation','max']))])
    _require(result['ok'] and state == _state(), result)
    return h.record('restored', dict(samples=check['samples'], result=result,
                                      bytes=len(json.dumps(result))))
