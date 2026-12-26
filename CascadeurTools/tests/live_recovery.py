"""Opt-in on live_character.begin('posing') only. Separate calls for open, restore, accept."""
from pathlib import Path
from unittest.mock import patch
from .. import Checkpoint as C, Recovery as R, Pose, Timeline, Keyframe, Scene, _core
from . import live_character as h

_HAND = 'hand_MainPoint_l'


def folder():
    return h._state['folder'] / 'journal'


def owned():
    root = folder().resolve()
    return {Path(r['work']).resolve() for r in C.history(root, 1000)
            if Path(r['work']).resolve().parent == root and Path(r['work']).suffix == '.casc'}


def _guard():
    h.guard()
    if h._state['kind'] != 'posing':
        raise ValueError('Use a fresh Cascy fixture')
    C._idle()


def _read(f):
    return Pose.get_transform(_HAND, frame=f)['position'][0]


def stage(f, x, offset=.4):
    return dict(id='frame_'+str(f), steps=[
        dict(id='move', op='Pose.translate', args=dict(references=[_HAND], frame=f,
                                                       offset=[offset, 0, 0])),
        dict(id='observe', op='Pose.get_transform', args=dict(reference=_HAND, frame=f),
             require=[dict(path=['position', 0], test='ge', value=x+offset-.001),
                      dict(path=['position', 0], test='le', value=x+offset+.001)])])


def begin():
    _guard()
    if folder().exists():
        raise ValueError('Already started')
    ids = [r['layer_id'] for r in Keyframe.list_keys()]
    if Timeline.info()['frame_count'] == 1:
        Timeline.extend(12, ids)
        Keyframe.bake(0, 12, layer_ids=ids)
    assert all(r['frames'] == list(range(13)) for r in Keyframe.list_keys())
    s = h._state
    s['base_x'] = [_read(f) for f in range(13)]
    s['base_keys'] = Keyframe.list_keys(details=True)
    s['base_pose'] = [Pose.capture_character(frame=f) for f in range(13)]
    stages = [stage(f, s['base_x'][f]) for f in range(1, 13)]
    result = C.create(folder(), stages, apply=True)
    s['recovery'] = True
    s['other_work'] = []
    h.guard()
    return h.record('checkpoint', result)


def fault(mode):
    """Simulate interruption in the host function, never terminate the host process."""
    _guard()
    root = folder()
    row = C.status(root)
    assert row['state'] == 'ready'
    f = row['completed']+1
    if mode == 'partial':
        run = R.Workflow.run
        def partial(steps):
            if len(steps) == 1:
                return run(steps)
            Pose.translate([_HAND], [.15, 0, 0], f)
            raise RuntimeError('injected partial stage')
        with patch.object(R.Workflow, 'run', side_effect=partial):
            result = R.advance(root, row['token'])
        assert result['state'] == 'partial'
    elif mode == 'interrupt':
        class Interrupted(BaseException):
            pass
        try:
            with patch.object(C, '_save', side_effect=Interrupted()):
                R.advance(root, row['token'])
        except Interrupted:
            pass
        result = C.status(root)
        assert result['state'] == 'writing'
    else:
        raise ValueError('Unknown fault')
    return h.record(mode, dict(state=result['state'], completed=result['completed'],
                               delta=_read(f)-h._state['base_x'][f]))


def open_copy(token):
    _guard()
    s = h._state
    previous = s['test']
    result = R.open_checkout(folder(), token)
    active = _core.view_scene()
    assert active not in s['tabs'] and active != previous
    s['other_work'].append(previous)
    s['test'] = active
    h.guard()
    return h.record('open', result)


def measure():
    _guard()
    s = h._state
    r = C.status(folder())
    assert r['state'] in ('ready', 'completed')
    completed = r['completed']
    deltas = [_read(f)-x for f,x in enumerate(s['base_x'])]
    assert max(abs(d-(.4 if 0 < f <= completed else 0)) for f,d in enumerate(deltas)) < .001
    assert s['base_keys'] == Keyframe.list_keys(details=True)
    untouched = [0]+list(range(completed+1, 13))
    assert all(Pose.compare_character(s['base_pose'][i], frame=i, tolerance=.001)['matched']
               for i in untouched)
    audit = R.audit(folder())
    assert audit['matched']
    return h.record('measure', dict(completed=completed, deltas=deltas,
                    maximum=audit['maximum'], untouched=len(untouched), layers=len(s['base_keys'])))


def close_one():
    """Close one known inactive abandoned test copy per idle request."""
    _guard()
    s = h._state
    manager = _core.app().get_scene_manager()
    tab = s['other_work'][-1]
    if (tab not in manager.scenes() or tab in s['tabs'] or tab == s['test']
            or Path(tab.get_path_name()).resolve() not in owned()):
        raise ValueError('Unexpected tab')
    if Scene.close(tab, discard=True)['status'] != 'closed':
        raise RuntimeError('Check test tabs before continuing')
    s['other_work'].pop()
    return len(s['other_work'])


def park():
    _guard()
    if h._state['other_work']:
        raise RuntimeError('Close abandoned test copies first')
    from . import live_precision
    return live_precision.park()
