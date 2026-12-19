"""Opt-in retarget checks. Requires a dedicated live_character fixture and saved JSON source."""
from . import live_character as h
from CascadeurTools import Retarget as t, Pose, Scene, Timeline, Keyframe, _core
import shutil


def source():
    h.guard()
    if h._state['kind']!='motion':
        raise RuntimeError('Use a Backflip fixture')
    return h.record('capture',t.save_clip(h._state['folder']/'motion.json',20,65))


def reject(clip,wrong_map=None):
    h.guard()
    before = Timeline.info(),Keyframe.list_keys()
    results = {}
    for name,opts in [('occupied',dict(first=0)),('crossed',dict(first=5,overrides={'hand_l':'hand_r'})),
                      ('missing',dict(first=5,overrides={'head':None})),
                      ('wrong_map',dict(first=5,mapping=wrong_map))]:
        if name=='wrong_map' and wrong_map is None:
            continue
        try:
            t.transfer(clip,**opts)
        except ValueError as exc:
            results[name] = str(exc)[:140]
        else:
            raise AssertionError('Unsafe transfer '+name)
    assert before==(Timeline.info(),Keyframe.list_keys())
    return h.record('rejected',results)


def run(clip,first=5,root='relative'):
    h.guard()
    folder = h._state['folder']
    before = Pose.capture_character(frame=0)
    path = folder/('map_'+str(first)+'.json')
    profile = t.profile()
    assert profile['ready']
    h.record('map',t.save_map(path,clip,overrides={'head':profile['bones']['head']['path']}))
    state = Timeline.info(),Keyframe.list_keys()
    preview = t.transfer(clip,first,mapping=path,root=root,preview=True)
    assert not preview['occupied'] and state==(Timeline.info(),Keyframe.list_keys())
    report = t.transfer(clip,first,mapping=path,root=root)
    report['outside'] = Pose.compare_character(before,0)
    report['source'] = str(clip)
    h.record('transfer',report)
    h._state['verify'] = (clip,first,path,root)
    return summary(report)


def summary(report):
    return {k:report[k] for k in ('frames','pairs','samples','root_error','rotation_max','rotation_rms')} | {
        k:report['geometry'][k] for k in ('direction_max','direction_rms','length_max')} | {
        'frame0':report.get('outside',{}).get('matched')}


def check():
    h.guard()
    clip,first,path,root = h._state['verify']
    report = t.verify(clip,first,mapping=path,root=root)
    assert all(set(range(first,first+report['frames'])).issubset(k['frames'])
               for k in Keyframe.list_keys() if k['name']!='Box')
    h.record('checked',report)
    if report['root_error']>1 or report['geometry']['direction_rms']>5:
        raise AssertionError(summary(report))
    return summary(report)


def save():
    h.guard()
    return h.record('saved',Scene.save_as(h._state['folder']/'saved.casc'))


def open_source():
    h.guard()
    state = h._state
    if state.get('source_tab') is not None:
        raise RuntimeError('Source already open')
    dest = state['folder']/'source.casc'
    if dest.exists():
        raise FileExistsError(dest)
    shutil.copy2(_core.install_root()/'samples/Backflip_animation.casc',dest)
    manager = _core.app().get_scene_manager()
    Scene.new()
    blank = manager.current_scene()
    if blank in state['tabs'] or blank==state['test']:
        raise RuntimeError('No temporary source tab')
    Scene.open_file(dest.as_posix())
    tab = manager.current_scene()
    if tab in state['tabs'] or tab==state['test'] or tab.get_path_name()!=dest.as_posix():
        raise RuntimeError('Source not isolated')
    state['source_tab'] = tab
    state['source_blank'] = blank
    return Scene.list_scenes()


def activate_target():
    state = h._state
    if _core.app().current_scene()!=state['source_tab']:
        raise RuntimeError('Unexpected source')
    Scene.activate(state['test'])
    h.guard()


def tab_run(first):
    h.guard()
    state = h._state
    src = state['source_tab']
    tabs = list(_core.app().get_scene_manager().scenes())
    index = tabs.index(src)
    snapshot = t.capture(20,25,scene=src)
    report = t.transfer_from_tab(index,20,25,first,root='in_place',offset=(2,0,1))
    h.guard()
    report['unchanged'] = snapshot==t.capture(20,25,scene=src)
    h.record('tab',report)
    assert report['unchanged']
    return summary(report)


def close_source():
    h.guard()
    manager = _core.app().get_scene_manager()
    state = h._state
    src = state['source_tab']
    if src in state['tabs'] or src.get_path_name()!=(state['folder']/'source.casc').as_posix():
        raise RuntimeError('Unexpected source')
    manager.remove_application_scene(src)
    blank = state['source_blank']
    if blank!=src and blank in manager.scenes() and blank not in state['tabs'] and not blank.get_path_name():
        manager.remove_application_scene(blank)
    return Scene.list_scenes()
