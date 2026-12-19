"""Opt-in only. Use live_character.begin('motion' or 'posing') on separate calls."""
import math
from . import live_character as h
from CascadeurTools import Animation as a, Scene, Pose, Timeline, Keyframe


def _fixture(kind):
    h.guard()
    if h._state['kind']!=kind:
        raise RuntimeError('Wrong animation fixture')


def tweens():
    _fixture('motion')
    Scene.select(list(h.positions()))
    Timeline.set_frame(32)
    before = Pose.capture_character(frame=32)
    results = []
    for mode,interval,hard,keys in [
            (m,False,False,True) for m in ('average','next','previous','interpolation',
                                           'inertial','inverse_inertial')]+[
            ('average',True,True,True),('previous',True,False,False)]:
        Timeline.select(25,38) if interval else Timeline.select(32,32)
        box = Keyframe.list_keys(['Box'])
        entry = a.apply_tween(mode,.6,interval,hard,keys)
        entry['box_untouched'] = box==Keyframe.list_keys(['Box'])
        results.append(entry)
        h.record('tween',entry)
        if not entry['changed_samples'] or not entry['box_untouched']:
            raise AssertionError(entry)
        Scene.undo()
        if not Pose.compare_character(before,32)['matched']:
            raise AssertionError('Undo did not restore frame 32')
    return [(v['target'],v['samples'],v['changed_samples']) for v in results]


def copy_motion():
    _fixture('motion')
    ids = [k['layer_id'] for k in Keyframe.list_keys() if k['name']!='Box']
    box = Keyframe.list_keys(['Box'])
    snapshots = [Pose.capture_character(frame=i) for i in range(25,39)]
    results = []
    for first,last,target,move in [(25,38,124,False),(124,137,125,True)]:
        edit = a.copy_frames(first,last,target,ids,move=move)
        checks = [Pose.compare_character(p,target+i) for i,p in enumerate(snapshots)]
        edit.update(matched=sum(x['matched'] for x in checks),box_unchanged=box==Keyframe.list_keys(['Box']),
                    max_position=max(x['maximum']['global_position'] for x in checks),
                    max_rotation=max(x['maximum']['global_rotation'] for x in checks))
        results.append(h.record('move' if move else 'copy',edit))
        if edit['matched']!=14 or not edit['box_unchanged']:
            raise AssertionError(edit)
    return results


def setup():
    _fixture('posing')
    Scene.select(list(h.positions()))
    ids = [k['layer_id'] for k in Keyframe.list_keys()]
    Timeline.extend(20,ids)
    Keyframe.insert([5,10,15,20],ids)
    Timeline.set_frame(10)
    Timeline.select(5,15,ids)
    Pose.translate('hand_MainPoint_l',[0,15,0],10)
    return h.record('setup',Timeline.info())


def editing():
    _fixture('posing')
    def y(i):
        return h.positions(frame=i)['hand_MainPoint_l'][1]
    original = y(10)
    result = {}
    for mode in ('plain','position','position_rotation'):
        result[mode] = [a.cycle(5,15,mode),a.cycle(5,15,'remove')]
    result['moves'] = [a.move_frames(10,10,'right'),y(11),a.move_frames(11,11,'left')]
    assert abs(result['moves'][1]-original)<.01
    result['remove'] = [a.remove_frame_after(10),Keyframe.list_keys()[0]['frames']]
    Scene.undo()
    result['resize'] = [a.resize_interval(5,15,15),Keyframe.list_keys()[0]['frames']]
    Scene.undo()
    assert result['resize'][1]==[0,5,12,19,24]
    initial = a.inbetweening()['enabled']
    try:
        a.inbetweening(False)
        a.inbetweening(True)
        for m in ('LINEAR','AI','STEP'):
            result[m] = [a.interpolate(5,10,m),[y(i) for i in range(5,11)]]
        assert abs(result['AI'][1][2]-result['LINEAR'][1][2])>.1
        assert all(abs(result[m][1][-1]-original)<.01 for m in ('LINEAR','AI','STEP'))
    finally:
        a.inbetweening(initial)
    return h.record('editing',result)


def blend():
    _fixture('posing')
    def y():
        return h.positions(frame=10)['hand_MainPoint_l'][1]
    baseline = y()
    assert a.additive_state()['count']==0
    a.add_additive_layer()
    a.configure_additive_layer(0,1,True,True)
    Keyframe.insert([10])
    Pose.translate('hand_MainPoint_l',[0,12,0],10)
    a.configure_additive_layer(-1,make_current=True)
    values = []
    for w,e in [(1,True),(.5,True),(0,True),(1,False),(1,True)]:
        a.configure_additive_layer(0,w,e)
        values.append(y()-baseline)
        assert abs(values[-1]-12*w*e)<.01
    a.add_additive_layer()
    a.remove_additive_layer(1)
    a.remove_additive_layer(0)
    assert abs(y()-baseline)<.01
    return h.record('blend',values)


def feet():
    _fixture('posing')
    points = [i for i in h.positions() if i.startswith(('foot_','toe_')) and i.endswith('_l')]
    Timeline.select(5,15)
    a.interpolate(5,15,'LINEAR')
    clean = a.fix_foot(points,5,15,'pin',tolerance=.05)
    assert clean['status']=='within_tolerance'
    Pose.translate(points,[1.2,0,0],10)
    results = [clean]
    for mode in ('keep_keys','native','pin'):
        outside = [h.positions(frame=f) for f in (0,20)]
        item = a.fix_foot(points,5,15,mode)
        item['outside'] = max(math.dist(p[n],q[n]) for p,q in
            zip(outside,[h.positions(frame=f) for f in (0,20)]) for n in p)
        results.append(h.record(mode,item))
        if item['outside']>.01 or mode!='keep_keys' and item['after']['max_drift']>.05:
            raise AssertionError(item)
        Scene.undo()
    return results


def merge():
    _fixture('posing')
    pose = Pose.capture_character(frame=10)
    result = a.merge_tracks([k['layer_id'] for k in Keyframe.list_keys()])
    result['pose'] = Pose.compare_character(pose,10)
    assert result['pose']['matched']
    return h.record('merge',result)


def flatten():
    _fixture('posing')
    assert a.additive_state()['count']==0
    a.add_additive_layer()
    a.add_additive_layer()
    a.rename_additive_layer(1,'Lift')
    down = a.move_additive_layer(1,'down')
    up = a.move_additive_layer(0,'up')
    assert down['index']==0 and up['index']==1
    a.configure_additive_layer(1,1,True,True)
    Keyframe.insert([10])
    Pose.translate('hand_MainPoint_l',[0,8,0],10)
    a.configure_additive_layer(-1,make_current=True)
    expected = h.positions(frame=10)
    h._state['stack'] = a.additive_state()
    h._state['pose_before_merge'] = Pose.capture_character(frame=10)
    report = a.merge_additive_layers(h._state['folder']/'saved.casc')
    report['max_point_error'] = max(math.dist(expected[k],v) for k,v in h.positions(frame=10).items())
    h.record('flatten',report)
    assert report['max_point_error']<.01
    return report


def verify_backup():
    """Call after h.reopen_saved() and one host idle boundary."""
    _fixture('posing')
    report = dict(stack_matches=a.additive_state()==h._state['stack'],
                  pose=Pose.compare_character(h._state['pose_before_merge'],10))
    h.record('backup_verified',report)
    assert report['stack_matches'] and report['pose']['matched']
    return report
