"""Manual MCP test phases. Call begin, each phase, park and finish separately."""
import math
from . import live_character as h
from CascadeurTools import AutoPosing as ap, Controller as ctrl, Pose, Scene, Timeline, Keyframe

hands = ['hand_MainPoint_l','hand_MainPoint_r']


def controls():
    h.guard()
    modes = [ctrl.set_mode(m)['observed'] for m in ('point','box','joint','mesh','view','autoposing','point')]
    all_props = ctrl.properties(hands[0])
    modes_ik = [ctrl.kinematics(hands,m) for m in ('FK','GR','IK')]
    reference = Pose.capture_character()
    before = [ctrl.locks(x) for x in hands]
    batch = ctrl.configure(hands,visible=False,selectable=False,translate=[True,False,True],
                           rotate=False,scale=True)
    after = [ctrl.locks(x) for x in hands]
    Scene.undo()
    undo = [ctrl.locks(x) for x in hands]
    Scene.redo()
    redo = [ctrl.locks(x) for x in hands]
    assert undo==before and redo==after and undo!=after
    ctrl.configure(hands,visible=True,selectable=True,translate=False,scale=False)
    mesh = ctrl.locks('Cascy_mesh')
    ctrl.set_locks('Cascy_mesh',rotate=False)
    split = ctrl.locks('Cascy_mesh')
    assert mesh['translate']==split['translate'] and mesh['scale']==split['scale'] and not any(split['rotate'])
    ctrl.set_locks('Cascy_mesh',rotate=mesh['rotate'])
    ctrl.set_visible(hands[0],False)
    ctrl.set_visible(hands[0],True)
    ctrl.set_selectable(hands[0],False)
    ctrl.set_selectable(hands[0],True)
    drift = Pose.compare_character(reference,tolerance=.0001)
    h.record('attribute_drift',drift)
    assert drift['matched'],drift
    return h.record('controllers',dict(modes=modes,behaviours=len(all_props['behaviours']),
        kinematics=modes_ik,batch=batch,undo=undo,redo=redo,shared=[mesh,split]))


def park():
    h.guard()
    Scene.clear_selection()
    Scene.activate(h._state['original'])
    return Scene.list_scenes()


def switches():
    h.guard()
    result = {}
    for value in (False,False,True,True):
        assert ap.set_enabled(value)['enabled']==value
    result['plain'] = len(ap.handles())
    result['show'] = ap.configure(fingers=True,additional_points=True)
    result['expanded'] = len(ap.handles())
    result['hide'] = ap.configure(fingers=False,additional_points=False)
    assert result['expanded']>result['plain'] and len(ap.handles())==result['plain']
    return h.record('switches',result)


def interval():
    h.guard()
    Scene.select(hands[0])
    Timeline.extend(6)
    Keyframe.insert([1,2,3,4,5])
    Timeline.select(1,4)
    Timeline.set_frame(0)
    initial = Scene.selection()
    before = ap.locks(hands,0,6)
    ap.set_locked(hands,True,1,4)
    repeat = ap.set_locked(hands,True,1,4)
    assert all(not r['changed'] for r in repeat['items'])
    ap.set_locked(hands[0],False,2)
    observed = ap.locks(hands,0,6)
    for i,item in enumerate(observed['items']):
        expected = before['items'][i]['locked'][:]
        expected[1:5] = [True,bool(i),True,True]
        assert item['locked']==expected,(item,expected)
    assert initial==Scene.selection() and Timeline.current_frame()==0 and Timeline.selection()['frames']==[1,2,3,4]
    return h.record('interval',dict(before=before,after=observed,repeat=repeat))


def full_pose():
    h.guard()
    path = h._state['folder']/'cascy.json'
    h.record('snapshot',Pose.save_character(path))
    snapshot = Pose.capture_character()
    before = h.positions()
    targets = {k:[before[k][0],before[k][1]+(14 if i==0 else 9),before[k][2]] for i,k in enumerate(hands)}
    result = h.record('solve',ap.solve(targets))
    moved = h.positions()
    assert result['status']=='matched' and math.dist(moved['forearm_MainPoint_l'],before['forearm_MainPoint_l'])>.1
    assert not Pose.compare_character(snapshot)['matched']
    return h.record('pose_restored',Pose.load_character(path))


def verify():
    h.guard()
    snapshot = h.json.loads((h._state['folder']/'cascy.json').read_text(encoding='utf-8'))
    result = h.record('verified_later',Pose.compare_character(snapshot))
    assert result['matched']
    return result
