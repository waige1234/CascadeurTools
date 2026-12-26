"""Opt-in comparison on an owned UE4 or Cascy copy. One function per host request."""
from CascadeurTools import (AnimationTiming as T, FBX, FootIK, Keyframe, Pose,
                            Sampling, Scene, Timeline, _core)
from . import live_character as h


def prepare(count=24):
    h.guard()
    FootIK._guard()
    if (h._state['kind'] not in ('ue4','posing') or Timeline.info()['frame_count']!=1
            or count not in (24,30) or 'ref4' in h._state):
        raise ValueError('Expected a new standing fixture')
    ids = [row['layer_id'] for row in Keyframe.list_keys()]
    Timeline.extend(count-1,ids)
    Keyframe.bake(0,count-1,layer_ids=ids)
    for f,dy in [(1,2.),(5,9.),(6,-4.),(11,5.),(19,-3.),(count-1,1.)]:
        Pose.translate(['hand_MainPoint_l'],[0.,dy,0.],f)
    h._state['ref4'] = Sampling.capture(channels=['position','rotation','scale'])
    return len(h._state['ref4']['tracks'])


def export(rate):
    h.guard()
    path = _path(rate)
    count = len(h._state['ref4']['frames'])
    fps = str(rate*1000)+'/1001'
    preview = FBX.export_calibrated(path,fps,expected_count=count)
    if preview['applied'] or path.exists():
        raise AssertionError(preview)
    out = FBX.export_calibrated(path,fps,expected_count=count,apply=True)
    return h.record('export'+str(rate),out)['output']


def sample_check():
    h.guard()
    a = h._state['ref4']
    b = T.resample(a,30,60)['sample']
    report = T.compare(a,b,30,60)
    if not report['ok'] or len(b['frames'])!=2*len(a['frames'])-1:
        raise AssertionError(report)
    h.record('double_rate',report)
    reduced = T.resample(a,30,15,end='floor')['sample']
    loss = T.compare(a,reduced,30,15)
    h.record('half_rate',loss)
    if loss['at_source']['ok']:
        raise AssertionError('Missed a dropped pose')
    return len(b['frames']),loss['at_source']['metrics']['rotation']['max']


def _path(rate,proxy=False):
    if rate not in (24,30):
        raise ValueError('Use 24 or 30')
    return h._state['folder']/(('p' if proxy else 'f')+str(rate)+'.fbx')


def new():
    h.guard()
    FootIK._guard()
    if 'import_tab' in h._state:
        raise RuntimeError('Finish the prior import first')
    Scene.new()
    h._state['import_tab'] = _core.view_scene()
    h.import_guard()
    return Scene.current()['object_count']


def load(rate,proxy,returned=False):
    h.import_guard()
    if Scene.current()['object_count']:
        raise RuntimeError('Require empty temporary tab')
    path = _path(rate)
    if returned:
        path = path.with_name('return'+path.name)
    if proxy:
        dest = _path(rate,True) if not returned else path.with_name('again'+path.name)
        preview = FBX.import_calibrated(path,dest)
        if preview['applied'] or dest.exists():
            raise AssertionError(preview)
        return FBX.import_calibrated(path,dest,apply=True)['status']
    return FBX.import_scene(path,set_offset=False)['status']


def verify(rate,proxy,returned=False):
    h.import_guard()
    path = _path(rate)
    dest = _path(rate,True)
    if returned:
        path = path.with_name('return'+path.name)
        dest = path.with_name('again'+path.name)
    result = FBX.verify_import(h._state['ref4'],path,proxy=dest if proxy else None)
    h.record(path.stem+('_proxy' if proxy else '_direct'),result)
    if proxy and not result['ok']:
        raise AssertionError(result['at_source']['metrics'])
    return dict(ok=result['ok'],count=result['observed']['count'],fps=result['observed']['rate'],
                end_drift=result['end_drift_seconds'],grid=result['grid_ok'],
                peaks=[{ch:r['max'] for ch,r in result[d]['metrics'].items()}
                       for d in ('at_source','at_observed')])


def restore(rate):
    h.import_guard()
    path = _path(rate)
    dest = path.with_name('return'+path.name)
    result = FBX.restore_timing(h._state['ref4'],path,_path(rate,True),dest,apply=True)
    h.record('restore'+str(rate),result)
    if result['output']['clock']!=FBX.inspect_timing(path)['clock']:
        raise AssertionError('Duration not restored')
    return result['output']


def back():
    h.import_guard()
    return Scene.activate(h._state['test'])['name']


def close():
    h.guard()
    tab = h._state['import_tab']
    if tab in h._state['tabs'] or tab==h._state['test'] or tab.get_path_name():
        raise RuntimeError('Unexpected temporary tab')
    result = Scene.close(tab,discard=True)
    if result['status']=='closed':
        del h._state['import_tab']
    return result['status']
