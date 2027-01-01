"""Batched transform sampling. No selection, timeline or persistent native handle changes."""
import hashlib
import math
from . import Pose, _core

_WIDTH = {'position': 3, 'rotation': 4, 'scale': 3}
_FORMAT = 'CascadeurTools.Sampling/1'


def _unique(values, label):
    if not isinstance(values, (list, tuple)) or not values or len(set(values)) != len(values):
        raise ValueError('Expected unique nonempty ' + label)
    return list(values)


def _frames(size, frames, first, last, step):
    if frames is not None:
        if first is not None or last is not None or type(step) is not int or step != 1:
            raise ValueError('Use frames or a range')
        values = _unique(frames, 'frames')
        if any(type(f) is not int or not 0 <= f < size for f in values):
            raise ValueError('Invalid frame')
        return values
    first = 0 if first is None else first
    last = size-1 if last is None else last
    if (any(type(v) is not int for v in (first, last, step))
            or not 0 <= first <= last < size or step < 1):
        raise ValueError('Invalid data range')
    return list(range(first, last+1, step))


def _objects(ds, references):
    bv, mv = ds.behaviour_viewer(), ds.model_viewer()
    if references is None:
        result = list(dict.fromkeys(bv.get_behaviour_owner(b) for b in bv.get_behaviours('Joint')))
    else:
        refs = [references] if isinstance(references, str) else _unique(references, 'references')
        ids = {str(o): o for o in mv.get_objects()}
        names = {}
        missing = set(refs).difference(ids)
        if missing:
            for obj in ids.values():
                name = mv.get_object_name(obj)
                if name in missing:
                    names.setdefault(name, []).append(obj)
        result = []
        for ref in refs:
            if ref in ids:
                result.append(ids[ref])
            elif len(names.get(ref, ())) == 1:
                result.append(names[ref][0])
            else:
                raise ValueError('Missing or ambiguous object: ' + str(ref))
    return _unique(result, 'objects')


def _source(ds):
    view = _core.view_scene(ds)
    tabs = list(_core.app().get_scene_manager().scenes())
    # A consistency hint, not a durable scene ID or permission to edit.
    return hashlib.sha256(repr((tabs.index(view), view.get_path_name())).encode()).hexdigest()


def _vector(channel, value):
    if channel == 'rotation':
        v = Pose._quaternion(value)
    elif hasattr(value, 'tolist'):
        v = value.tolist()
        if len(v) != 3 or isinstance(v[0], list):
            v = value.reshape(3).tolist()
    else:
        v = list(map(float, value))
    _check_vector(channel, v)
    return v


def _check_vector(channel, v):
    if (not isinstance(v, list) or len(v) != _WIDTH[channel]
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in v)
            or channel == 'rotation' and not 1e-12 < math.hypot(*v) < math.inf):
        raise ValueError('Invalid ' + channel + ' sample')


def capture(references=None, first=None, last=None, *, frames=None, step=1,
            space='local', channels=('position', 'rotation'), scene=None):
    """Sample UUIDs or unique names, default all joints and data frames. Scale is always local."""
    ds = _core.domain_scene(scene)
    return _capture(ds,references,first,last,frames,step,space,channels,_source)


def capture_file(path, references=None, first=None, last=None, *, frames=None, step=1,
                 space='local', channels=('position', 'rotation'), private_limit_mib=12288):
    """Read stored .casc transforms in a fresh domain scene without creating a tab or UI tools."""
    from pathlib import Path
    from . import Scene
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if path.suffix.lower()!='.casc':
        raise ValueError('Expected a .casc file')
    Scene._memory_idle()
    if Scene.memory_guard(private_limit_mib=private_limit_mib,apply=True)['ready'] is False:
        raise _core.CascadeurError('Insufficient memory headroom for detached sampling')
    def source(ds):
        stat = path.stat()
        return 'file:'+hashlib.sha256(repr((str(path),stat.st_size,stat.st_mtime_ns)).encode()).hexdigest()
    initial = source(None)
    api = _core.csc()
    Scene._loading = True
    try:
        ds = api.domain.Scene()
        api.app.ProjectLoader.load_from(path.as_posix(),ds)
        if initial!=source(ds):
            raise ValueError('File changed during load')
        return _capture(ds,references,first,last,frames,step,space,channels,source)
    finally:
        Scene._loading = False


def _capture(ds,references,first,last,frames,step,space,channels,identify):
    dv, bv, mv = ds.data_viewer(), ds.behaviour_viewer(), ds.model_viewer()
    size = dv.get_animation_size()
    frames = _frames(size, frames, first, last, step)
    space = Pose._space(space)
    channels = _unique(channels, 'channels')
    if not set(channels) <= _WIDTH.keys():
        raise ValueError('Expected position, rotation or scale')
    objs = _objects(ds, references)
    source = identify(ds)
    tracks = {}
    getter = dv.get_data_value
    for obj in objs:
        basic = bv.get_behaviour_by_name(obj, 'Basic')
        parent = None if basic.is_null() else bv.get_behaviour_object(basic, 'parent')
        track = tracks[str(obj)] = dict(name=mv.get_object_name(obj),
            parent=None if parent is None or parent.is_null() else str(parent),
            bindings={}, static=[], values={})
        for ch in channels:
            prop = 'local_scale' if ch == 'scale' else space + '_' + ch
            data = Pose._data_id(ds, obj, 'Transform', prop)
            track['bindings'][ch] = str(data)
            static = Pose._is_static(ds, data)
            if static:
                track['static'].append(ch)
                value = _vector(ch, getter(data))
                samples = [value.copy() for _ in frames]
            else:
                samples = [_vector(ch, getter(data, f)) for f in frames]
            if static != Pose._is_static(ds, data):
                raise ValueError('Storage mode changed during scan')
            track['values'][ch] = samples
    if size != dv.get_animation_size() or source != identify(ds):
        raise ValueError('Scene changed during scan')
    return dict(format=_FORMAT, source=source, all_joints=references is None,
                frame_count=size, frames=frames, space=space,
                scale_space='local', channels=channels, tracks=tracks)


def _validate(sample, header_only=False):
    if (sample['format'] != _FORMAT or sample['scale_space'] != 'local'
            or not isinstance(sample['source'], str) or not sample['source']
            or type(sample.get('all_joints', False)) is not bool
            or type(sample['frame_count']) is not int or not sample['tracks']):
        raise ValueError('Invalid sample header')
    Pose._space(sample['space'])
    if not isinstance(sample['frames'], list):
        raise ValueError('Missing frames')
    frames = _frames(sample['frame_count'], sample['frames'], None, None, 1)
    channels = set(_unique(sample['channels'], 'channels'))
    if not channels <= _WIDTH.keys():
        raise ValueError('Unknown channel')
    if header_only:
        return
    for key, row in sample['tracks'].items():
        if (not isinstance(key, str) or not key or set(row['values']) != channels
                or set(row['bindings']) != channels or not set(row['static']) <= channels):
            raise ValueError('Invalid track schema')
        for ch, values in row['values'].items():
            if not isinstance(values, list) or len(values) != len(frames):
                raise ValueError('Missing samples')
            for value in values:
                _check_vector(ch, value)


def _subset(sample, references, frames):
    tracks = sample['tracks']
    if references is None:
        ids = list(tracks)
    else:
        refs = [references] if isinstance(references, str) else _unique(references, 'references')
        ids = []
        for ref in refs:
            matches = [ref] if ref in tracks else [k for k, t in tracks.items() if t['name'] == ref]
            if len(matches) != 1:
                raise ValueError('Unknown or ambiguous baseline track')
            ids.append(matches[0])
        _unique(ids, 'track IDs')
    if frames is None:
        frames = sample['frames']
    frames = _frames(sample['frame_count'], frames, None, None, 1)
    index = {f: i for i, f in enumerate(sample['frames'])}
    if not set(frames) <= index.keys():
        raise ValueError('Frames outside baseline')
    rows = {}
    for key in ids:
        t = tracks[key]
        values = {c: [vs[index[f]] for f in frames] for c, vs in t['values'].items()}
        rows[key] = dict(t, values=values)
    return dict(sample, tracks=rows, frames=frames,
                all_joints=sample.get('all_joints', False) and len(ids) == len(tracks))


def select(sample, references=None, frames=None):
    """Extract an independent subset of an existing sample without reading the host."""
    import copy
    _validate(sample)
    return copy.deepcopy(_subset(sample, references, frames))


def _pair(sample, references, frames, scene):
    _validate(sample, header_only=True)
    base = _subset(sample, references, frames)
    _validate(base)
    targets = None if base['all_joints'] else list(base['tracks'])
    current = capture(targets, frames=base['frames'], channels=base['channels'],
                      space=base['space'], scene=scene)
    _compatible(base, current)
    return base, current


def _compatible(a, b):
    for field in ('source', 'frame_count', 'space', 'scale_space', 'frames', 'channels'):
        if a[field] != b[field]:
            raise ValueError('Different sample ' + field)
    if a['tracks'].keys() != b['tracks'].keys():
        raise ValueError('Different objects')
    for key, row in a['tracks'].items():
        for field in ('name', 'parent', 'bindings', 'static'):
            if row[field] != b['tracks'][key][field]:
                raise ValueError('Different ' + field + ' on ' + key)


def resample(sample, references=None, frames=None, scene=None):
    """Read only requested baseline objects and frames again. Never merge unverified values."""
    return _pair(sample, references, frames, scene)[1]
