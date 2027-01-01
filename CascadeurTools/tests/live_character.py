"""Explicit opt-in character integration tests; only copied fixtures are edited."""
import json
import math
import shutil
import time
from pathlib import Path
from CascadeurTools import _core, Scene, Skeleton, Rigging, Timeline, Pose, Keyframe, AutoPosing, AutoPhysics, Unbaking

_state = globals().get('_state')


def begin(kind='rig'):
    global _state
    if _state is not None:
        raise RuntimeError('Finish the existing test before starting another')
    root = _core.install_root()
    sources = {'rig': root/'resources/scripts/test_data/casc/Feldsher_without_rig_rotated.casc',
               'motion': root/'samples/Backflip_animation.casc', 'posing': root/'samples/Cascy.casc',
               'ue4': root/'samples/UE4_Mannequin.casc', 'ue5': root/'samples/UE5_Quinn.casc',
               'cat': root/'samples/Sabertooth.casc', 'rokoko': root/'samples/Rokoko.casc'}
    if kind=='ik':
        if not (Path(__file__).parent/'live_ik_sample.py').is_file():
            raise RuntimeError('The archived experimental IK fixture is not distributed')
        from .live_ik_sample import verified_sample
        sources['ik']=verified_sample()
    source = sources[kind]
    folder = Path(__file__).parent/'artifacts'/('character_'+kind+'_'+str(time.time_ns()))
    folder.mkdir(parents=True)
    target = folder/'fixture.casc'
    shutil.copy2(source, target)
    manager = _core.app().get_scene_manager()
    _state = {'original': manager.current_scene(), 'tabs': list(manager.scenes()),
              'folder': folder, 'source': str(source), 'kind': kind, 'events': []}
    # load_scene reuses the active empty tab. Give it a test-owned tab first.
    try:
        Scene.new()
        blank = manager.current_scene()
        if blank in _state['tabs']:
            raise RuntimeError('No new tab created')
        _state['blank'] = blank
        loaded = Scene.open_file(target.as_posix())
        test = manager.current_scene()
        if test in _state['tabs'] or Path(test.get_path_name()).resolve() != target.resolve():
            raise RuntimeError('Fixture did not open in its own tab')
        _state['test'] = test
        record('load_memory',loaded['memory'])
        return record('begin', inspect())
    except Exception:
        finish()
        raise


def guard():
    if (_state is None or _state.get('test') is None or _core.app().current_scene() != _state['test']
            or _state['test'] in _state['tabs']
            or Path(_state['test'].get_path_name()).resolve() not in _owned_paths()):
        raise RuntimeError('Test-owned scene is not active')


def _owned_paths():
    names=['fixture.casc','saved.casc','workspace.casc','rig_backup.working.casc']
    if _state.get('version_test'):
        names.append('fixture_001.casc')
    paths = {(_state['folder']/name).resolve() for name in names}
    if _state.get('recovery'):
        from .live_recovery import owned
        paths.update(owned())
    return paths


def reopen_saved(name='saved.casc'):
    """Close a saved test tab and reload the actual file in a dedicated empty tab."""
    guard()
    path = (_state['folder']/name).resolve()
    if path not in _owned_paths() or path != Path(_state['test'].get_path_name()).resolve():
        raise RuntimeError('Not the saved test file')
    record('reopen_memory',Scene._before_load())
    manager = _core.app().get_scene_manager()
    Scene.close(_state['test'],discard=True)
    if _state['test'] in manager.scenes():
        raise RuntimeError('Saved fixture is still open')
    _state.pop('test')
    _state.pop('blank',None)
    tabs = list(manager.scenes())
    Scene.new()
    blank = manager.current_scene()
    if blank in tabs:
        raise RuntimeError('Missing new test tab')
    _state['blank'] = blank
    from .. import Menu
    Menu.perform('File.Open...',path=path.as_posix())
    active = manager.current_scene()
    if active in tabs or Path(active.get_path_name()).resolve()!=path:
        raise RuntimeError('Wrong reopened scene')
    _state['test'] = active
    return record('reopened',Scene.current())


def record(operation, result):
    _state['events'].append({'operation': operation, 'result': _core.jsonable(result)})
    payload = {k: _state[k] for k in ('source','kind','events')}
    (_state['folder']/'report.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


def inspect():
    guard()
    ds = _core.domain_scene()
    bv = ds.behaviour_viewer()
    names = ['Joint','Point','RigidBody','CenterOfMass','RigInfo','AutoPosingLink']
    return {'scene': Scene.current(), 'rig': Rigging.status(), 'timeline': Timeline.info(),
            'behaviour_counts': {n:len(bv.get_behaviours(n)) for n in names},
            'keys': Keyframe.list_keys(), 'artifact_dir': str(_state['folder'])}


def build():
    guard()
    if _state['kind'] != 'rig':
        raise ValueError('Requires the unrigged fixture')
    path = _core.install_root()/'resources/scripts/test_data/rig/Feldsher.json'
    before = inspect()
    try:
        from test.utils import get_global_positions
        from test.test_cases.rig_load import check_point_positions
        ds = _core.domain_scene()
        joints = get_global_positions(ds, 10, 'Joint')
        result = Rigging.build_from_json(path.as_posix())
        check_point_positions(joints, get_global_positions(ds, 10, 'Point'), 22)
        return record('build', {'before': before, 'result': result, 'after': inspect(), 'matched': 22})
    except Exception as exc:
        record('build_error', {'type':type(exc).__name__,'error':str(exc), 'after':inspect()})
        raise


def positions(behaviour='Point', frame=0):
    guard()
    from test.utils import get_global_positions
    return {k: _core.jsonable(v) for k, v in get_global_positions(_core.domain_scene(), frame, behaviour).items()}


def posing_update():
    guard()
    if _state['kind'] != 'posing':
        raise ValueError('Requires the posing fixture')
    before = positions()
    name = 'hand_MainPoint_l'
    target = list(before[name])
    target[1] += 20.0
    Scene.select([name])
    Pose.set_transform(name, position=target)
    moved = positions()
    result = AutoPosing.update()
    after = positions()
    changed = {n: sum((a-b)**2 for a,b in zip(after[n], moved[n]))**.5 for n in moved}
    report = record('posing_update', {'result':result, 'before':before,'moved':moved,'after':after,
                                      'update_changed':{k:v for k,v in changed.items() if v>1e-4}})
    if (not math.dist(moved[name], target) < 0.01 or
            not changed['forearm_MainPoint_l'] > 1e-4 or not all(map(math.isfinite, changed.values()))):
        raise AssertionError('Hand input or forearm response missing')
    return report


def _sample():
    # One guarded scan per idle request. Avoid resolving every fixture path and
    # enumerating every transform channel again for each frame on slow volumes.
    from .. import Sampling
    first = positions(frame=0)
    if not first:
        raise AssertionError('Missing character points')
    data = Sampling.capture(list(first), space='global', channels=['position'])
    samples = [{} for _ in data['frames']]
    for track in data['tracks'].values():
        for row, xyz in zip(samples, track['values']['position']):
            row[track['name']] = xyz
    if (not samples or samples[0] != first or samples[-1] != positions(frame=len(samples)-1)
            or any(row.keys() != first.keys() for row in samples)):
        raise AssertionError('Point samples differ from native reference')
    return samples


def prepare_motion(bake=False):
    guard()
    if _state['kind'] != 'motion':
        raise ValueError('Requires the motion fixture')
    AutoPhysics.turn_off()
    ids = [l['id'] for l in Timeline.layers() if l['kind']=='layer' and l['name']!='Box']
    if len(ids) != 13 or Timeline.info()['frame_count'] != 124:
        raise AssertionError('Unexpected Backflip fixture')
    if bake:
        Keyframe.bake(0, 123, layer_ids=ids)
    Scene.select(list(positions()))
    # The fixture's collapsed Standard_model includes Box. The native actions
    # target the selected character; compare the Box track separately.
    selection = Timeline.select(0, 123)
    keys = Keyframe.list_keys(layer_ids=ids)
    if bake and any(k['frames'] != list(range(124)) for k in keys):
        raise AssertionError('Incomplete bake')
    _state['ids'] = ids
    _state['keys'] = keys
    _state['samples'] = _sample()
    _state['box'] = Keyframe.list_keys(layer_ids=['Box'])[0]['frames']
    return record('prepare', {'selection':selection, 'scene':Scene.current(), 'keys':keys,
                              'settings':Unbaking.settings(), 'baked':bake})['scene']


def dispatch(operation):
    guard()
    if 'samples' not in _state:
        raise RuntimeError('Run prepare_motion first')
    fn = {'on':AutoPhysics.toggle, 'snap':AutoPhysics.snap, 'off':AutoPhysics.turn_off,
          'full':Unbaking.run, 'keys':lambda:Unbaking.run('keys'),
          'interpolation':lambda:Unbaking.run('interpolation')}[operation]
    return record(operation, fn())


def compare(label):
    guard()
    before, after = _state['samples'], _sample()
    if len(before) != len(after) or before[0].keys() != after[0].keys():
        raise AssertionError('Frame or controller set changed')
    changes = [[math.dist(a[n], b[n]) for n in a] for a,b in zip(before,after)]
    keys = Keyframe.list_keys(layer_ids=_state['ids'])
    counts = [sum(len(k['frames']) for k in group) for group in (_state['keys'],keys)]
    summary = {'keys':counts,'frames':len(after),'points':len(after[0]),
               'endpoints':all(0 in k['frames'] and 123 in k['frames'] for k in keys),
               'changed_frames':sum(max(row)>1e-4 for row in changes),
               'changed_samples':sum(d>1e-4 for row in changes for d in row),
               'max_distance':max(map(max,changes)), 'box':Keyframe.list_keys(layer_ids=['Box'])[0]['frames']}
    summary['worst'] = max((math.dist(a[n], b[n]), i, n)
                           for i,(a,b) in enumerate(zip(before,after)) for n in a)
    summary['worst_main'] = max((math.dist(a[n], b[n]), i, n)
                                for i,(a,b) in enumerate(zip(before,after)) for n in a if 'MainPoint' in n)
    record(label, {'summary':summary, 'keys':keys, 'max_by_frame':list(map(max,changes))})
    if not summary['endpoints'] or summary['box'] != _state['box']:
        raise AssertionError('Character endpoints or Box keys changed')
    return summary


def check_only_keys():
    """After Only keys and turn_off, compare every track and both kinds of sample."""
    guard()
    keys = Keyframe.list_keys(layer_ids=_state['ids'])
    if keys != _state['keys']:
        raise AssertionError('Only keys changed the key layout')
    ds = _core.domain_scene()
    lv, mv = ds.layers_viewer(), ds.model_viewer()
    frames = {mv.get_object_name(obj): set(lv.layer(i).key_frame_indices())
              for i in lv.all_layer_ids() for obj in lv.layer(i).obj_ids}
    counts = {'key': [0, 0], 'between': [0, 0]}
    for i, (a, b) in enumerate(zip(_state['samples'], _sample())):
        for name in a:
            row = counts['key' if i in frames[name] else 'between']
            row[0] += int(math.dist(a[name], b[name]) > 1e-4)
            row[1] += 1
    if not counts['key'][0] or not counts['between'][1]:
        raise AssertionError('Need changed keys and a sparse track')
    return record('only_keys_check', {'layout_unchanged': True, 'changed_and_total': counts})


def glb_roundtrip(options=None, file='motion.glb'):
    """Export animation and import in a fresh tab. Leave it open for Quick Rig."""
    from CascadeurTools import FBX
    import struct
    guard()
    if _state['kind'] != 'motion' or _state.get('import_tab') is not None:
        raise RuntimeError('Start a fresh motion fixture')
    if Path(file).name != file or not file.endswith('.glb'):
        raise ValueError('Expected a local .glb filename')
    path = _state['folder']/file
    opts = {'include_animation': True, 'fps': 30.0, **(options or {})}
    record('export', FBX.export_glb(path, opts))
    data = path.read_bytes()
    magic, version, size, n, kind = struct.unpack_from('<4sIII4s', data)
    if (magic, version, size, kind) != (b'glTF', 2, len(data), b'JSON'):
        raise AssertionError('Invalid GLB header')
    doc = json.loads(data[20:20+n])
    stats = {k: len(doc[k]) for k in ('nodes', 'meshes', 'skins', 'animations')}
    stats['samples'] = sorted({doc['accessors'][s['input']]['count']
                               for a in doc['animations'] for s in a['samplers']})
    record('glb_header', stats)
    _state['reference'] = [positions('Joint', i) for i in range(Timeline.info()['frame_count'])]
    return _import(path,opts)


def _import(path,opts):
    from CascadeurTools import FBX
    guard()
    if _state.get('import_tab') is not None:
        raise RuntimeError('An import tab is already active')
    manager = _core.app().get_scene_manager()
    tabs = list(manager.scenes())
    Scene.new()
    tab = manager.current_scene()
    if tab in tabs or tab.get_path_name() or Scene.current()['object_count']:
        raise RuntimeError('Missing empty import tab')
    _state['import_tab'] = tab
    return record('import', FBX.import_glb(path, opts))


def _rotations():
    ds = _core.domain_scene()
    mv,bv = ds.model_viewer(),ds.behaviour_viewer()
    frames = range(Timeline.info()['frame_count'])
    result = {}
    for j in bv.get_behaviours('Joint'):
        obj = bv.get_behaviour_owner(j)
        name = mv.get_object_name(obj)
        if name in result:
            raise AssertionError('Duplicate joint name '+name)
        data = Pose._data_id(ds,obj,'Transform','global_rotation')
        result[name] = [Pose._quaternion(Pose._read_value(ds,data,i)) for i in frames]
    return result


def text_roundtrip(external=False):
    """Export a fresh text asset. Optionally move embedded buffers to sibling BIN files."""
    import base64
    from CascadeurTools import FBX
    guard()
    path = _state['folder']/'character.gltf'
    opts = {'include_animation':True, 'fps':30.0}
    record('export_text',FBX.export_glb(path,opts))
    if external:
        doc = json.loads(path.read_text(encoding='utf-8'))
        for i,b in enumerate(doc.get('buffers',[])):
            if b['uri'].startswith('data:'):
                target = path.with_name(f'buffer{i}.bin')
                with target.open('xb') as fp:
                    fp.write(base64.b64decode(b['uri'].split(',',1)[1],validate=True))
                b['uri'] = target.name
        path = path.with_name('external.gltf')
        with path.open('x',encoding='utf-8') as fp:
            json.dump(doc,fp)
        record('external',FBX.inspect_gltf(path))
    _state['reference'] = [positions('Joint',i) for i in range(Timeline.info()['frame_count'])]
    _state['rotations'] = _rotations()
    _state['meshes'] = sum(x['type']=='Mesh Object' for x in Skeleton.objects(limit=2000)['items'])
    return _import(path,opts)


def _rotation_error(before,after):
    if before.keys()!=after.keys() or not before:
        raise AssertionError('Changed joint set: '+str(before.keys() ^ after.keys()))
    def angle(a,b):
        dot = sum(u*v for u,v in zip(a,b))/(math.hypot(*a)*math.hypot(*b))
        if not math.isfinite(dot):
            raise AssertionError('Invalid rotation')
        return math.degrees(2*math.acos(min(1,abs(dot))))
    if any(len(before[k]) != len(after[k]) for k in before):
        raise AssertionError('Changed rotation sample count')
    return max((angle(a,b),k,i) for k in before for i,(a,b) in enumerate(zip(before[k],after[k])))


def compare_text():
    """Compare world rotations (quaternion sign invariant) and joint positions."""
    import_guard()
    worst = _rotation_error(_state['rotations'],_rotations())
    record('max_degrees',worst)
    result = compare_glb()
    if worst[0] > .01:
        raise AssertionError(worst)
    return result,worst


def import_guard():
    tab = _state['import_tab']
    if _core.app().current_scene() != tab or tab in _state['tabs'] or tab.get_path_name():
        raise RuntimeError('Expected temporary unsaved import tab')


def compare_glb():
    import_guard()
    from test.utils import get_global_positions
    ds = _core.domain_scene()
    before = _state['reference']
    frames = Timeline.info()['frame_count']
    meshes = [o['name'] for o in Skeleton.objects(limit=1000)['items'] if o['type']=='Mesh Object']
    diffs = []
    for i in range(min(frames, len(before))):
        row = get_global_positions(ds, i, 'Joint')
        if before[i].keys() - row.keys():
            raise AssertionError('Missing joints: ' + str(before[i].keys() - row.keys()))
        diffs.extend((math.dist(v, _core.jsonable(row[k])), i, k) for k,v in before[i].items())
    result = record('roundtrip', {'frames':frames, 'meshes':meshes, 'joints':Skeleton.joints()['total'],
                                  'samples':len(diffs), 'max_error':max(diffs)})
    if (frames != len(before) or len(meshes) != _state.get('meshes',5) or not all(math.isfinite(d[0]) for d in diffs)
            or result['max_error'][0] > .01):
        raise AssertionError(str(result))
    return result


def quick_start():
    """Verify positive/negative matches on the unrigged GLB import and start QRT."""
    import_guard()
    folder = _core.install_root()/'resources/autorig_templates'
    path = folder/'standard.qrigcasc'
    other = folder/'Cascy.qrigcasc'
    if Rigging.status()['rig_mode'] or Rigging.status()['rigs']:
        raise RuntimeError('Requires an unrigged import')
    match = record('standard', Rigging.match_template(path))
    if match['matched'] != match['total'] or match['total'] != 45:
        raise AssertionError(match)
    try:
        Rigging.create_from_template(path)
    except ValueError as exc:
        if 'rig mode' not in str(exc):
            raise
        record('outside_mode_rejected', str(exc))
    else:
        raise AssertionError('Expected rig mode check')
    record('enter', Rigging.enter())
    mismatch = record('cascy', Rigging.match_template(other))
    if not mismatch['missing']:
        raise AssertionError('Expected missing joints')
    try:
        Rigging.create_from_template(other)
    except ValueError as exc:
        if 'path mismatch' not in str(exc):
            raise
        record('mismatch_rejected', True)
    else:
        raise AssertionError('Expected template rejection')
    record('load_template', Rigging.load_template(path))
    saved = _state['folder']/'matched.qrigcasc'
    Rigging.save_template(saved)
    def slots(data):
        return {(g['Title'], s['Section'], r['Bone name']): (r['Joint name'], r.get('Joint path', []))
                for g in data['Document'] for s in g['Sections'] for r in s['Names']}
    expected = slots(json.loads(path.read_text(encoding='utf-8-sig')))
    if len(expected) != 45 or slots(json.loads(saved.read_text(encoding='utf-8'))) != expected:
        raise AssertionError('Quick Rig assignments changed')
    record('slots_preserved', len(expected))
    return record('quick_create', Rigging.create_from_template(saved))


def quick_finish():
    """Call only after addressing the native warnings, then check the generated rig."""
    import_guard()
    observed = record('prototypes', Rigging.status())
    if observed['prototype_count'] != 45:
        raise RuntimeError('Expected 45 prototypes; check native warnings before finishing')
    rig = record('finish_rig', Rigging.finish())
    counts = {n: Skeleton.objects(n)['total'] for n in ('Joint','Point','RigidBody','AutoPosingLink')}
    counts['frames'] = Timeline.info()['frame_count']
    record('post_rig', counts)
    if (rig['rig_mode'] or len(rig['rigs']) != 1 or not all(counts.values())
            or counts['Joint'] != 58 or counts['frames'] != 124):
        raise AssertionError((rig, counts))
    return counts


def _quick_samples():
    """Read evaluated motion and copy native vertices before the next host edit."""
    from .. import Sampling
    import numpy as np
    ds = _core.domain_scene()
    bv,mv,lv = ds.behaviour_viewer(),ds.model_viewer(),ds.layers_viewer()
    timeline = Timeline.info()
    joints = {}
    for space in ('local','global'):
        sample = Sampling.capture(space=space,channels=['position','rotation','scale'])
        # Quick Rig can rebuild channels. Align this known fixture by unique joint name.
        named = {row['name']:row for row in sample['tracks'].values()}
        if len(named)!=len(sample['tracks']) or not {'foot_l','foot_r'}<=named.keys():
            raise AssertionError('Expected unique Backflip joints including both feet')
        joints[space] = dict(sample,tracks=named)
    layers,skin = {},{}
    for bh in bv.get_behaviours('MeshObject'):
        obj = bv.get_behaviour_owner(bh)
        name = mv.get_object_name(obj)
        if name in layers:
            raise AssertionError('Duplicate mesh '+name)
        layers[name] = lv.layer(lv.layer_id_by_obj_id(obj)).header.name
        links = list(bv.get_behaviour_objects_range(bh,'linked_objects'))
        if not links or links==[obj]:
            continue  # Unskinned props can link to themselves on GLB import.
        if any(bv.get_behaviour_by_name(o,'Joint').is_null() for o in links):
            raise AssertionError('Unexpected mesh links on '+name)
        calc = _core.csc().domain.calc_skinned_mesh
        vertices = np.stack([np.array(calc(ds,obj,f).positions,dtype=float,copy=True)
                             for f in joints['global']['frames']])
        if vertices.ndim!=3 or vertices.shape[2]!=3 or not np.isfinite(vertices).all():
            raise AssertionError('Invalid evaluated vertices on '+name)
        skin[name] = vertices
    return dict(timeline=timeline,joints=joints,layers=layers,skin=skin)


def quick_bind_prepare():
    """Import a fresh animated GLB and retain independent, pre-rig samples."""
    from .. import FBX
    guard()
    if _state['kind']!='motion' or _state.get('import_tab') is not None:
        raise RuntimeError('Start a fresh motion fixture')
    path = _state['folder']/'rig_source.glb'
    opts = dict(include_animation=True,fps=30.)
    record('export',FBX.export_glb(path,opts))
    _import(path,opts)
    import_guard()
    # A fresh GLB tab may default to playback 0..100 despite a longer take.
    Timeline.set_range(0,Timeline.info()['frame_count']-1)
    s = _quick_samples()
    result = record('quick_bind_prepare',dict(timeline=s['timeline'],layers=s['layers'],
                    joints=len(s['joints']['local']['tracks']),
                    vertices={n:v.shape[1] for n,v in s['skin'].items()}))
    if (result['joints']!=58 or s['timeline']['frame_count']!=124 or len(s['layers'])!=5
            or len(s['skin'])!=3 or sum(result['vertices'].values())!=3484):
        raise AssertionError(result)
    _state['quick_bind'] = s
    return result


def quick_twist(sides='both'):
    """Introduce small non-hinge turns on the specified legs of the test import."""
    from .. import Pose
    from ..SkinRelay import _multiply
    import_guard()
    if _state.get('quick_bind_started') or _state.get('twist'):
        raise RuntimeError('Expected a fresh GLB fixture')
    tracks = _state['quick_bind']['joints']['local']['tracks']
    _state['twist'] = Rigging._hinge_sides(sides)
    for f in range(45,61):
        t = (f-52.5)/7.5
        specs = []
        for side,sign in (('l',1),('r',-1)):
            if side not in _state['twist']:
                continue
            for bone,angle in (('thigh',t*.05),('calf',math.sin(2*t)*.002)):
                key = bone+'_'+side
                q = tracks[key]['values']['rotation'][51]
                turn = [math.cos(angle),0,sign*math.sin(angle),0]
                specs.append(dict(object=key,space='local',rotation=_multiply(q,turn)))
        Pose.set_transforms(specs,frame=f)
    _state['quick_bind'] = _quick_samples()


def quick_bind_run(independent=False,elbow='hinge'):
    """Build the imported fixture without accepting hinge warnings."""
    import_guard()
    if 'quick_bind' not in _state or _state.get('quick_bind_started'):
        raise RuntimeError('Expected a fresh prepared import')
    path = _core.install_root()/'resources/autorig_templates/standard.qrigcasc'
    plan = record('quick_bind_plan',Rigging.bind_plan(path=path))
    assert len(plan['props'])==2 and len(plan['meshes'])==3
    twist = _state.get('twist','')
    if 'l' not in twist:
        assert plan['leg_calibration']['calf_l']['frame']==51
    assert all(plan['hinges_bind'][leg]['safe'] and not plan['hinges_before'][leg]['safe']
               for leg in ('calf_l','calf_r'))
    _state['quick_bind_started'] = True
    knees = 'both' if independent and not twist else {'':'hinge','r':'right','l':'left','lr':'both'}[twist]
    _state['free_knees'] = Rigging._hinge_sides(knees)
    _state['independent'] = independent
    elbow = 'both' if independent else elbow
    _state['free_elbows'] = Rigging._hinge_sides(elbow)
    result = record('quick_bind_run',Rigging.auto_rig(path=path,use_bind_pose=True,free_knees=knees,
                    free_elbows=elbow))
    if (result['status']!='completed' or result.get('warning')
            or result['matched']!=45 or result['prototypes']!=45):
        raise AssertionError(result)
    changes = result['bind']['arm_corrections']
    if twist or independent:
        assert set(result['bind']['free_knees'])==set(Rigging._hinge_sides(knees))
        assert all(t['side'] not in result['bind']['free_knees'] for t in result['bind']['knee_corrections'])
    if _state['free_elbows']:
        assert set(result['bind']['free_elbows'])==set(_state['free_elbows'])
        assert all(t['side'] not in _state['free_elbows'] for t in changes)
        assert {t['side'] for t in changes}==set('lr')-set(_state['free_elbows'])
        return result
    assert any(t['side']=='r' and t['frame']==56 and t['ok'] and
               t['observed'][0]<.001 and t['observed'][1]<.003 for t in changes)
    assert any(t['side']=='l' and t['frame']==56 and t['ok'] and t['offset']<0 and
               t['observed'][0]<.005 and t['observed'][1]<.012 for t in changes)
    return result


def quick_bind_save():
    """Transfer ownership to the saved GLB import before reopening it."""
    import_guard()
    tab = _state['import_tab']
    path = (_state['folder']/'saved.casc').resolve()
    if path.exists() or not _state.get('quick_bind_started') or Rigging.status()['rig_mode']:
        raise RuntimeError('Need a freshly generated test rig')
    saved = Scene.save_as(path.as_posix())
    if saved['status']!='saved' or Path(tab.get_path_name()).resolve()!=path:
        raise RuntimeError('Unexpected rig save target')
    Scene.activate(_state['test'])
    guard()
    if Path(_state['test'].get_path_name()).resolve()!=(_state['folder']/'fixture.casc').resolve():
        raise RuntimeError('Unexpected source tab')
    Scene.close(_state['test'],discard=True)
    _state['test'] = _state.pop('import_tab')
    Scene.activate(tab)
    guard()
    return record('quick_bind_save',saved)


def quick_bind_check(reopened=False):
    """Compare all joints and posed vertices on the import and its saved copy."""
    from .. import AnimationDiff
    import numpy as np
    if reopened:
        guard()
        assert Path(_state['test'].get_path_name()).resolve()==(_state['folder']/'saved.casc').resolve()
    else:
        import_guard()
    try:
        before,after = _state['quick_bind'],_quick_samples()
        rig = Rigging.status()
        limits = dict(position=.1,scale=.0001)
        report = dict(timeline=after['timeline'],layers=after['layers'],vertices={},feet={})
        if (before['skin'].keys()!=after['skin'].keys() or before['layers'].keys()!=after['layers'].keys()
                or any(before['skin'][k].shape!=v.shape for k,v in after['skin'].items())):
            raise AssertionError(record('quick_bind_structure',report))
        ok = (not rig['rig_mode'] and len(rig['rigs'])==1 and
              all(after['timeline'][k]==before['timeline'][k]==expected
                  for k,expected in [('first',0),('last',123),('frame_count',124)]) and
              all(layer==('Torso' if name in after['skin'] else 'Props')
                  for name,layer in after['layers'].items()))
        for space in ('local','global'):
            a,b = before['joints'][space],after['joints'][space]
            if a['tracks'].keys()!=b['tracks'].keys() or a['frames']!=b['frames']:
                raise AssertionError(record('quick_bind_structure',report))
            metric = AnimationDiff._compare(a,b,rotation=.2 if space=='local' else .1,limit=1,**limits)
            report[space] = metric
            ok &= metric['ok']
            report['feet'][space] = {}
            for foot in ('foot_l','foot_r'):
                pair = [dict(s,tracks={foot:s['tracks'][foot]}) for s in (a,b)]
                metric = AnimationDiff._compare(*pair,rotation=.01,
                                                limit=1,**limits)
                report['feet'][space][foot] = metric['metrics']
                ok &= metric['ok']
        for side in ('l','r'):
            key = 'calf_'+side
            pair = [dict(s,tracks={key:s['tracks'][key]}) for s in (before['joints']['global'],after['joints']['global'])]
            free = side in _state['free_knees']
            tol = .002 if free else .02
            metric = AnimationDiff._compare(*pair,position=.01,rotation=tol,scale=.0001,limit=1)
            report[key] = metric['metrics']
            ok &= metric['ok']
            if free:
                ok &= metric['metrics']['position']['max']<.0004 and metric['metrics']['rotation']['max']<.002
        for key,pos,rot in [('forearm_r',.009,.022),('forearm_l',.009,.022),
                            ('hand_r',.001,.005),('hand_l',.001,.005)]:
            pair = [dict(s,tracks={key:s['tracks'][key]}) for s in
                    (before['joints']['global'],after['joints']['global'])]
            if key[-1] in _state.get('free_elbows',''):
                pos,rot = .0004,.002
            elif key.startswith('forearm_') and not _state.get('twist') and not _state.get('free_elbows'):
                pos,rot = (.003,.007) if key=='forearm_r' else (.0036,.0085)
            metric = AnimationDiff._compare(*pair,position=pos,rotation=rot,scale=.0001,limit=1)
            report[key] = metric['metrics']
            ok &= metric['ok']
        for name,current in after['skin'].items():
            errors = np.linalg.norm(current-before['skin'][name],axis=2)
            frame,vertex = np.unravel_index(errors.argmax(),errors.shape)
            peak = float(errors.max())
            threshold = .025
            if _state.get('independent'):
                threshold = .001 if len(_state['free_knees'])==2 else .004
            elif not _state.get('twist') and not _state.get('free_elbows'):
                threshold = .0038
            report['vertices'][name] = dict(samples=errors.size,max=peak,threshold=threshold,
                                            frame=int(frame),vertex=int(vertex))
            ok &= peak<=threshold
        record('quick_bind_reopened' if reopened else 'quick_bind_check',dict(report,ok=ok))
        if not ok:
            raise AssertionError('Quick Rig fidelity exceeded limits, inspect quick_bind_check')
        return dict(ok=ok,vertices=max(v['max'] for v in report['vertices'].values()),
                    feet={space:{name:m['rotation']['max'] for name,m in group.items()}
                          for space,group in report['feet'].items()})
    except Exception:
        if not reopened:
            Scene.activate(_state['test'])
        raise


def rename_biped():
    """Force inference on a copied GLB skeleton with mixed naming conventions."""
    import_guard()
    if Rigging.status()['rigs'] or _state['kind'] != 'motion':
        raise AssertionError('Expected unrigged motion import')
    names = dict(pelvis='Hips', stomach='Spine', chest='Thorax', neck='Neck', head='Skull')
    for side,prefix in [('l','Left'),('r','Right')]:
        for slot,label in zip(('clavicle','arm','forearm','hand','thigh','calf','foot','toe'),
                              ('Shoulder','UpperArm','LowerArm','Hand','UpLeg','Shin','Foot','ToeBase')):
            names[slot+'_'+side] = prefix+label
    changes = {Skeleton.resolve(k):'Hero:'+name for k,name in names.items()}
    def rename(model, update, su):
        for obj,name in changes.items():
            model.set_object_name(obj,name)
    _core.edit('Test alias inference',rename)
    result = record('inferred',Rigging.infer_template())
    if (not result['ready'] or result['source'] != 'biped_aliases' or
            any(result['mapping'][k] != str(Skeleton.resolve('Hero:'+v)) for k,v in names.items())):
        raise AssertionError('Incorrect inferred mapping')
    return len(result['mapping'])


def save_workspace(overwrite=False):
    """Seed transient state on the Backflip copy and retain animation reference data."""
    guard()
    if _state['kind'] != 'motion':
        raise ValueError('Use a motion fixture')
    Scene.set_viewport_mode('PointController')
    Scene.set_camera([400,310,900],[0,120,0])
    Scene.select(['hand_MainPoint_l','pelvis_MainPoint'])
    Timeline.set_range(3,112)
    Timeline.set_frame(41)
    Timeline.select(12,29)
    Unbaking.configure(interpolation_difference=7.5)
    _state['reference'] = _sample()
    _state['reference_keys'] = Keyframe.list_keys(details=True)
    _state['reference_rot'] = _rotations()
    return record('workspace_save', Scene.save_workspace(_state['folder']/'workspace.casc',overwrite))


def verify_workspace():
    """Audit independently on the next host tick, including keys, positions and rotations."""
    guard()
    audit = Scene.restore_workspace(check_only=True)
    samples, keys, rotations = _sample(), Keyframe.list_keys(details=True), _rotations()
    before = _state['reference']
    if len(samples)!=len(before) or samples[0].keys()!=before[0].keys():
        raise AssertionError('Point/frame mismatch')
    changed = max(math.dist(s[k],b[k]) for s,b in zip(samples,before) for k in s)
    def ordered(rows):
        return sorted(rows,key=lambda row:row['layer_id'])
    angle = _rotation_error(_state['reference_rot'], rotations)
    result = record('workspace_verify',dict(audit=audit, keys=sum(len(r['frames']) for r in keys),
        keys_match=ordered(keys)==ordered(_state['reference_keys']),
        samples=len(samples)*len(samples[0]), max_distance=changed,
        max_degrees=angle, rotations=sum(map(len,rotations.values()))))
    if audit['remaining'] or not result['keys_match'] or changed > .01 or angle[0] > .01:
        raise AssertionError(result)
    return result


def finish():
    global _state
    if _state is None:
        return {'active_test':False}
    manager = _core.app().get_scene_manager()
    test = _state.get('test')
    tab = _state.get('import_tab')
    if tab is not None and tab in manager.scenes() and tab not in _state['tabs'] and not tab.get_path_name():
        Scene.close(tab, discard=True)
    if (test is not None and test not in _state['tabs'] and test in manager.scenes()
            and Path(test.get_path_name()).resolve() in _owned_paths()):
        Scene.close(test,discard=True)
    blank = _state.get('blank')
    if (blank is not None and blank != test and blank in manager.scenes()
            and not blank.get_path_name() and not Scene.current(blank)['object_count']):
        manager.remove_application_scene(blank)
    original = _state['original']
    if original in manager.scenes():
        manager.set_current_scene(original)
    result = {'restored':manager.current_scene()==original and list(manager.scenes())==_state['tabs'],
              'artifact_dir':str(_state['folder'])}
    try:
        record('finish', result)
    finally:
        if result['restored']:
            _state = None
    return result
