"""Opt-in tests on a fresh live_character.begin('posing' or 'ue4') copy only."""
from CascadeurTools import Contact as C, FootIK as F, Keyframe, Timeline, Pose
from . import live_character as h


def _check(ok, data):
    if not ok:
        raise AssertionError(data)


def _guard(kind):
    h.guard()
    _check(kind in ('posing','ue4') and kind==h._state['kind'],'Unexpected fixture')
    F._guard()


def prepare(kind):
    _guard(kind)
    _check('contact' not in h._state and Timeline.info()['frame_count']==1,'Use a fresh copy')
    model = h._state['contact'] = C.profile()
    ids = [row['layer_id'] for row in Keyframe.list_keys()]
    Timeline.extend(10,ids)
    Keyframe.bake(0,10,layer_ids=ids)
    Pose.translate([model['roles']['l'][k] for k in F._FOOT],[.4,0,0],5)
    detected = C.detect(model,0,10)
    before = C.measure(model,0,10,detected)
    _check(len(detected)==2 and before['max_drift']>.3,before)
    preview = F.solve(model,0,10)
    _check(preview['ok'] and not preview['applied'] and
           C.measure(model,0,10,detected)==before,preview)
    return h.record('slip',before)['max_drift']


def _apply(name,segments=None,ground=None,**options):
    model = h._state['contact']
    result = F.solve(model,0,10,segments,ground=ground,apply=True,**options)
    h.record(name,result)
    _check(result['ok'] and result['applied'],result)
    check = C.measure(model,0,10,result['anchors'],ground=ground)
    _check(check==result['after'] and check['max_drift']<.01,check)
    return dict(drift=check['max_drift'],height=check['max_height'],
                shift=result['max_pelvis_shift'],driver=result['max_driver_error'])


def plant(kind):
    _guard(kind)
    return _apply('plant')


def slope(kind):
    _guard(kind)
    ground = {str(f):C.surface([.2*f,0,.05*f],[0,1,-.06],[.008*f,0,1]) for f in range(11)}
    return _apply('slope',[dict(first=0,last=10,phase='flat',side=s) for s in 'lr'],ground)


def stairs(kind):
    _guard(kind)
    model = h._state['contact']
    ground = {'l':C.surface([0,-2,0]),'r':C.surface([0,-3,0])}
    segments = [dict(first=0,last=10,phase='flat',side=s) for s in 'lr']
    before = C.measure(model,0,10,segments,ground=ground)
    bad = F.solve(model,0,10,segments,ground=ground,pelvis_limit=.1,reserve=.6,apply=True)
    _check(bad['status']=='unmet' and not bad['applied'] and
           before==C.measure(model,0,10,segments,ground=ground),bad)
    result = _apply('stairs',segments,ground,pelvis_limit=6,reserve=.6)
    _check(.1<result['shift']<=6,result)
    return result


def roll(kind):
    _guard(kind)
    segments = [dict(side='l',phase='heel',first=0,last=2,roll=[-5,0]),
                dict(side='l',phase='flat',first=3,last=4),
                dict(side='l',phase='ball',first=5,last=6,roll=[0,3]),
                dict(side='l',phase='toe',first=7,last=10,roll=[3,7]),
                dict(side='r',phase='flat',first=0,last=10)]
    result = _apply('roll',segments)
    detected = C.detect(h._state['contact'],0,10,height=.1,minimum=1)
    h.record('redetected',detected)
    _check([s['phase'] for s in detected if s['side']=='l']==['heel','flat','ball','toe'],detected)
    return result
