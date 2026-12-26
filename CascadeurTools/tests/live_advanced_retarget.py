"""Opt-in. Run each step separately on live_character fixture copies only."""
from . import live_character as h
from . import live_timing as tabs
from CascadeurTools import (AdvancedRetarget as A, FBX, FootIK, Keyframe,
                            Pose, Scene, Timeline, _core)


def _check(value,detail):
    if not value:
        raise AssertionError(detail)


def prepare():
    h.guard()
    FootIK._guard()
    kind = h._state['kind']
    _check(kind in ('posing','cat') and Timeline.info()['frame_count']==1,'Use a fresh fixture')
    ids = [r['layer_id'] for r in Keyframe.list_keys()]
    Timeline.extend(6,ids)
    Keyframe.bake(0,6,layer_ids=ids)
    moves = ([(1,'Paw_F_MainPoint_l',[0,3,1]),(2,'Paw_F_MainPoint_l',[0,5,2]),
              (3,'Paw_H_MainPoint_r',[0,3,1]),(4,'Tail_4_MainPoint',[5,2,0]),
              (5,'Head_MainPoint',[3,-2,0]),(6,'Pelvis_MainPoint',[1,0,0])]
             if kind=='cat' else
             [(1,'hand_MainPoint_l',[0,4,1]),(2,'hand_MainPoint_l',[0,8,2]),
              (3,'foot_MainPoint_r',[0,3,2]),(4,'hand_MainPoint_r',[3,2,2]),
              (5,'head_MainPoint',[1,-1,0]),(6,'pelvis_MainPoint',[1,0,0])])
    for f,name,offset in moves:
        Pose.translate([name],offset,f)
    result = h.record('skin',A.verify_skin(0,6))
    _check(result['ok'] and result['max_motion']>1,result)
    return h.record('clip',A.save_clip(h._state['folder']/'source.json',0,6))


def model():
    h.guard()
    FootIK._guard()
    return FBX.export_scene(h._state['folder']/'test.fbx')['status']


def load():
    h.import_guard()
    _check(not Scene.current()['object_count'],'Use tabs.new() first')
    return FBX.import_model(h._state['folder']/'test.fbx')['status']


def _report(name,result):
    h.record(name,result)
    _check(result['ok'] and result['skin']['max_motion']>.1, str(result)[:600])
    return {k:result[k] for k in ('pairs','position_max','rotation_max','ground_error','length_max')} | {
        'samples':result['skin']['samples'],'skin':result['skin']['max_error']}


def run(clip,first=1,imported=False):
    (h.import_guard if imported else h.guard)()
    folder = h._state['folder']
    path = folder/(('import_map_' if imported else 'map_')+str(first)+'.json')
    A.save_map(path,clip)
    before = Timeline.info(),Keyframe.list_keys()
    preview = A.transfer(clip,first,mapping=path)
    _check(not preview['applied'] and before==(Timeline.info(),Keyframe.list_keys()),preview)
    h._state['transfer'] = clip,first,path,imported
    return _report('transfer',A.transfer(clip,first,mapping=path,apply=True))


def check():
    clip,first,path,imported = h._state['transfer']
    (h.import_guard if imported else h.guard)()
    return _report('verify',A.verify(clip,first,mapping=path))


def from_tab(first=8):
    h.import_guard()
    src = h._state['test']
    before = A.capture(0,6,scene=src)
    manager = _core.app().get_scene_manager()
    index = list(manager.scenes()).index(src)
    _check(not A.transfer_from_tab(index,0,6,first)['applied'],'Preview mutated target')
    result = A.transfer_from_tab(index,0,6,first,apply=True)
    _check(A.capture(0,6,scene=src)==before,'Source changed')
    return _report('from_tab',result)


def reject(clip,first):
    h.guard()
    before = Timeline.info(),Keyframe.list_keys()
    for opts in [dict(floor=500,limit=1),dict(pairs={'foot_l':'foot_r','foot_r':'foot_l'})]:
        try:
            A.transfer(clip,first,apply=True,**opts)
        except ValueError:
            continue
        raise AssertionError('Preflight should reject '+str(opts))
    _check(before==(Timeline.info(),Keyframe.list_keys()),'Unexpected change')
    return True
