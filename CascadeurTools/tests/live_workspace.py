"""Perturb a reopened Backflip workspace, then compare settings and sampled animation."""
from . import live_character as h
from .. import _state as w, Scene, Timeline, AutoPhysics as p, AutoPosing, Animation, Rigging, Unbaking


def save():
    h.guard()
    initial = w.capture()
    h._state['reset_state'] = initial
    result = h.save_workspace()
    return result


def perturb():
    h.guard()
    before = Scene.restore_workspace(check_only=True)
    h.record('reopen_audit',before)
    initial = w.capture()
    h._state['point_display'] = initial['display']
    # Exercise the scene panel, mode-specific visualizer flags and playback settings.
    changes = {}
    for k,r in p.settings(details=True).items():
        v = r['value']
        if r['type']=='bool':
            changes[k]=not v
        else:
            lo,hi = r['bounds'] or (-1e6,1e6)
            step = max(1,abs(v)*.1) if r['type']=='int' else max(.001,abs(v)*.1)
            change = v-step if v-step>=lo else v+step
            changes[k]=int(change) if r['type']=='int' else change
    p.configure(changes)
    for k,row in initial['display'].items():
        p.display(k,not row['visible'],None if row['selectable'] is None else not row['selectable'])
    Unbaking.configure(interpolation_difference=4.)
    Animation.inbetweening(not initial['inbetweening'])
    Animation.inbetween_cleanup(False)
    for key,value in [('Composition/Grid number#2:0',5),('Camera exposure/Aperture in f-stops#0:0',11),
                      ('Tween machine.Advanced settings/Factor#3:0',22),('Animation unbaking/AutoPosing precision#1:0',5),
                      ('Environment/Light Intensity#3:0',.7),('Trajectory/Rotator scale#4:0',60),
                      ('FPS/Time factor#2:0',.75),('Interval edit mode/Next neighbors#2:0',4),
                      ('Manipulators/Arrows step#0:0',7),('Tween machine.Main controls/#0:0.isOnlyKeyFrames',False)]:
        assert w._unit(key,value,True),key
    target = initial['playback']
    Timeline.playback(loop=not target['loop'],keys_only=not target['keys_only'])
    Timeline.configure_layer('Box',locked=True,visible=False)
    Rigging.configure(create_autoposing=not initial['rig_options']['create_autoposing'])
    Timeline.set_range(0,100)
    Timeline.set_frame(7)
    Scene.set_camera([420,200,910],[12,90,0])
    Scene.clear_selection()
    Timeline.select(7,9)
    AutoPosing.configure(enabled=True,fingers=True,additional_points=True)
    audit = Scene.restore_workspace(check_only=True)
    h.record('perturbed',audit)
    assert len(audit['remaining'])>100
    return len(audit['remaining'])


def restore():
    h.guard()
    result = h.record('restore',Scene.restore_workspace())
    if result['remaining']:
        raise AssertionError((result['remaining'][:15],result['errors']))
    again = Scene.restore_workspace()
    assert not again['remaining'] and not again['applied']
    return dict(before=len(result['before']),applied=len(result['applied']),idempotent=True)


def reset():
    h.guard()
    initial = h._state['reset_state']
    if Scene.current()['path'].endswith('workspace.casc'):
        Scene.restore_workspace()
    Timeline.playback(**{k:initial['playback'][k] for k in ('loop','keys_only')})
    Rigging.configure(**initial['rig_options'])
    if AutoPosing.state()['enabled'] or initial['autoposing']['enabled']:
        AutoPosing.configure(**initial['autoposing'])
    Animation.inbetweening(initial['inbetweening'])
    del h._state['reset_state']
    return True


def stack_save():
    from .. import _core, Keyframe, Pose
    from . import live_animation
    h.guard()
    live_animation.setup()
    Timeline.select_exact(5,10,['Hand_L','Foot_L'])
    Animation.add_additive_layer()
    Animation.configure_additive_layer(0,.65,True,True)
    Timeline.select_exact(5,10,['Hand_L','Foot_L'])
    Keyframe.insert([10])
    Pose.translate('hand_MainPoint_l',[0,6,0],10)
    Timeline.select_exact(5,10,['Hand_L','Foot_L'])
    cells = dict(zip(w._cells(),[[2,5,10],[3,9]]))
    assert len(cells)==2
    _core.domain_scene().get_layers_selector().set_full_selection_by_parts(w._cell_selection(cells,21))
    assert w._cells()==cells
    h._state['hand'] = h.positions(frame=10)['hand_MainPoint_l']
    h._state['cells'] = cells
    return h.record('stack_saved',Scene.save_workspace(h._state['folder']/'workspace.casc'))


def stack_change():
    h.guard()
    Timeline.set_range(1,18)
    Animation.configure_additive_layer(-1,make_current=True)
    Animation.configure_additive_layer(0,.25,False)
    Timeline.select(2,4)
    moved = h.positions(frame=10)['hand_MainPoint_l']
    assert h.math.dist(h._state['hand'],moved)>1
    return h.record('stack_changed',dict(hand=moved,stack=Animation.additive_state()))


def stack_check():
    h.guard()
    audit = Scene.restore_workspace(check_only=True)
    diff = h.math.dist(h.positions(frame=10)['hand_MainPoint_l'],h._state['hand'])
    result = h.record('stack_verified',dict(audit=audit,hand_error=diff,cells=w._cells(),
        stack=Animation.additive_state(),selection=len(Scene.selection()),timeline=Timeline.info()))
    assert not audit['remaining'] and diff<.01 and w._cells()==h._state['cells']
    return result
