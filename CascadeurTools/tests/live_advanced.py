"""Opt-in integration stages. Use only on guarded live_character fixtures."""
import math
from . import live_character as h
from CascadeurTools import Timeline as T, Keyframe as K, Rigging as R, Animation as A, Scene


def tracks():
    h.guard()
    old = K.list_keys(details=True)
    top = T.create_folder('CT test')['id']
    sub = T.create_folder('CT sub',top)['id']
    track = T.create_layer('CT leaf',sub)['id']
    T.configure_layer(track,'CT target',locked=True,visible=False)
    try:
        K.insert(2,[track])
    except ValueError:
        pass
    else:
        raise AssertionError('Locked track accepted keys')
    hierarchy = T.configure_folder(top,name='CT renamed',locked=True,visible=False)
    T.configure_folder(top,locked=False,visible=True)
    move = T.move_item(track,top,0)
    T.delete_layer(track)
    removed = T.delete_folder(top)
    assert K.list_keys(details=True)==old
    return h.record('tracks',dict(folder=hierarchy,move=move,removed=removed,keys_match=True))


def navigation():
    h.guard()
    selection = T.select_exact(2,8,['Hand_L','Foot_R'])
    assert len(selection['layer_ids'])==2
    T.select_exact(2,8,['Hand_L'])
    T.set_frame(2)
    T.navigate('next_key')
    assert T.current_frame()==8
    T.navigate('previous_key')
    assert T.current_frame()==2
    steps = [T.jump_key(k,['Hand_L'],wrap=True)['frame']
             for k in ('next','last','next','previous','first')]
    assert steps==[8,123,0,123,0]
    old = T.playback()
    try:
        changed = T.playback(loop=not old['loop'],keys_only=not old['keys_only'])
    finally:
        T.playback(loop=old['loop'],keys_only=old['keys_only'])
    return h.record('navigation',dict(selection=selection,steps=steps,player=old,changed=changed))


def keys():
    h.guard()
    ids = ['Hand_L','Fingers_L']
    before = K.list_keys()
    changes = dict(key_ik_fk='FK',interval_ik_fk='GR',key_fixation='Fulcrum',
                   interval_fixation='Free',description='sample',label=2,
                   tangents='UserDefined',left_weight_velocity=.2,right_weight_velocity=.45)
    result = K.edit_sections(2,10,changes,ids)
    custom = K.list_keys(ids,2,10,True)
    K.reset_tangents(8,layer_ids=['Hand_L'])
    one = K.list_keys(ids,2,10,True)
    assert one[0]['sections']['8']['tangents']=='Continuous' and one[1]==custom[1]
    K.reset_tangents(2,10,ids)
    final = K.list_keys(ids,2,10,True)
    assert before==K.list_keys()
    assert all(s['tangents']=='Continuous' and abs(s['left_weight_velocity']-1/3)<.0001
               for row in final for s in row['sections'].values())
    h.record('metadata',dict(result=result,custom=custom,one=one,final=final))
    return result


def curves():
    h.guard()
    track = ['Hand_L']
    point = 'hand_MainPoint_l'
    before = K.list_keys()
    data = {}
    for mode in ('FIXED','STEP','LINEAR','BEZIER','LOW_AMPLITUDE_BEZIER','CLAMPED_BEZIER','AI'):
        A.interpolate(2,8,mode,track)
        data[mode] = K.curve(point,2,8)
    assert before==K.list_keys()
    h.record('curves',dict(data=data,rotation=K.curve('Center of mass',2,8)))
    return {k:round(math.dist(v['samples'][3]['position'],data['STEP']['samples'][3]['position']),5)
            for k,v in data.items()}


def rig_edit(mode):
    h.guard()
    path = h._state['folder']/'rig_backup.casc'
    plan = h.record('plan',R.removal_plan())
    assert plan['ready']
    fn = {'remove':R.remove_rig,'rebuild':R.rebuild_rig}[mode]
    result = fn(path)
    h.guard()
    return h.record(mode,result)


def recover(verify_only=False):
    h.guard()
    result = R.restore_rig(h._state['folder']/'rig_backup.rig.json',allow_warnings=True,
                           verify_only=verify_only)
    return h.record('verify' if verify_only else 'recovery',result)


def blockers():
    h.guard()
    old = K.list_keys(details=True)
    T.configure_layer('Hand_L',locked=True)
    try:
        plan = R.removal_plan()
        assert not plan['ready'] and 'Locked or cyclic tracks' in plan['blockers']
        try:
            R.remove_rig(h._state['folder']/'should_not_exist.casc')
        except ValueError:
            pass
        else:
            raise AssertionError('Locked rig was accepted')
    finally:
        T.configure_layer('Hand_L',locked=False)
    assert not any(h._state['folder'].glob('should_not_exist*')) and K.list_keys(details=True)==old
    return h.record('blocked',dict(issues=plan['blockers'],unchanged=True))
