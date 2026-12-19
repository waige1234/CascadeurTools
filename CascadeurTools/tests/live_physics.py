"""Integration checks. Call one stage per MCP request on a live_character test-only tab."""
import math
from . import live_character as h
from CascadeurTools import AutoPhysics as p, Pose, Scene, Timeline, Keyframe, Jobs, _core, _host


def controls():
    h.guard()
    if p.enabled() or _host.dialog():
        raise RuntimeError('Start with preview off and no modal')
    rows = p.settings(details=True)
    baseline = p.settings()
    changes = {}
    for k,r in rows.items():
        v = r['value']
        if r['type']=='bool':
            changes[k] = not v
        else:
            lo,hi = r['bounds'] or (-1e6,1e6)
            step = max(1,abs(v)*.1) if r['type']=='int' else max(.001,abs(v)*.1)
            change = v-step if v-step>=lo else v+step
            changes[k] = int(change) if r['type']=='int' else change
    changes['physics.gravity'] = 490.
    try:
        result = p.configure(changes)
        observed = p.state()
        h.record('parameters',dict(result,state=observed))
        assert abs(observed['gravity_per_frame']-490/900)<.0001
    finally:
        p.configure(baseline)
    actual = p.settings()
    assert all(p._same(actual[k],v) for k,v in baseline.items())
    checked = []
    for k in p._DISPLAY:
        old = p.display(k)
        try:
            new = p.display(k,not old['visible'],None if old['selectable'] is None else not old['selectable'])
            checked.append(new)
        finally:
            p.display(k,old['visible'],old['selectable'])
        assert p.display(k)==old
    p.visualize_fulcrums(True)
    assert p.clear_fulcrum_points()['visualizer_off']
    return h.record('settings_roundtrip',dict(total=len(rows),changed=len(result['changed']),
                    restored=True,display=checked,state=p.state()))


def channels():
    h.guard()
    left,right = 'foot_MainPoint_l','foot_MainPoint_r'
    init = p.point_settings(left,32)[0]
    other = p.point_settings(right,32)[0]
    patch = {}
    for k,v in init['values'].items():
        if k=='FulcrumGroup.group_name':
            continue
        if k=='FulcrumPoint.fulcrum_state':
            patch[k]='Enforce'
        elif type(v)==bool:
            patch[k]=not v
        else:
            patch[k]=v+1 if v<29 else v-1
    key_layout = Keyframe.list_keys()
    before = {f:p.point_settings(left,f)[0]['values'] for f in (29,35)}
    result = p.configure_points(left,patch,30,34,allow_static=True)
    values = p.point_settings(left,32)[0]['values']
    assert all(p._same(values[k],v) for k,v in patch.items())
    assert p.point_settings(right,32)[0]==other
    for f,old in before.items():
        actual = p.point_settings(left,f)[0]['values']
        assert all(p._same(actual[k],v) for k,v in old.items() if k not in init['static'])
    p.set_fulcrum(left,'NotFulcrum',30,34)
    assert p.point_settings(left,32)[0]['values']['FulcrumPoint.fulcrum_state']=='NotFulcrum'
    p.configure_points(left,{k:init['values'][k] for k in patch},30,34,allow_static=True)
    orig = p.frame_settings(32)['32']
    changes = dict(frame_weight=1.25,rotation_blending=10.,vertical_jerk=1.,
                   horizontal_jerk=1.,priority_frame=True)
    frames = p.configure_frames(changes,30,34)
    assert p.frame_settings(32)['32']==changes
    assert Keyframe.list_keys()==key_layout
    p.configure_frames(orig,30,34)
    k = p.fulcrum_keys(25,42,True,['Foot_L'],'key')
    i = p.fulcrum_keys(25,42,True,['Foot_L'],'interval')
    p.fulcrum_keys(25,42,False,['Foot_L'])
    assert key_layout==Keyframe.list_keys()
    return h.record('channels',dict(points=result,frames=frames,key=k,interval=i,
                    values=values,other_unchanged=True,layout_unchanged=True))


def rigid():
    h.guard()
    body = 'hand_Rigid_l'
    f = Timeline.current_frame()
    a = p.mass_properties(f)
    row = next(r['values'] for r in p.bodies() if r['name']==body)
    mass = row['RigidBody.mass']
    new = mass+2.
    expected = [(x*a['mass']+2*y)/(a['mass']+2) for x,y in zip(a['weighted_center'],row['RigidBody.position'])]
    p.configure_bodies(body,dict(mass=new,ellipsoid=[4,4,6],friction=.75,bounciness=.45))
    b = p.mass_properties(f)
    err = math.dist(expected,b['observed'])
    assert err<.001 and math.dist(a['observed'],b['observed'])>.05
    p.configure_bodies(body,dict(mass=mass,ellipsoid=row['RigidBody.ellipsoid'],
                    friction=row['CollisionMaterial.friction'],bounciness=row['CollisionMaterial.bounciness']))
    after = p.mass_properties(f)
    assert math.dist(a['observed'],after['observed'])<.001
    return h.record('rigid',dict(baseline=a,changed=b,expected_error=err,restored=after['observed']))


def ballistic(first=25,last=42):
    h.guard()
    h._state['arc'] = p.create_ballistic(first,last)
    return h.record('arc',h._state['arc'])['status']


def snap():
    h.guard()
    arc = h._state['arc']
    result = p.apply_ballistic(arc,orientation=True,fixation=(arc['first']+arc['last'])//2)
    return h.record('snapped',result)


def flight(first=25,last=42):
    h.guard()
    box = Keyframe.list_keys(['Box'])
    f = (first+last)//2
    trajectory = p.fit_ballistic(first,last,insert_keys=True)
    pivot = Pose.capture_character(frame=f)
    spin = p.free_rotation(first,last,f)
    final = p.trajectory(first,last)
    check = Pose.compare_character(pivot,f)
    report = dict(trajectory=trajectory,spin=spin,arc_rms=final['rms'],pivot=check,
                  unchanged_box=box==Keyframe.list_keys(['Box']))
    h.record('flight',report)
    assert report['unchanged_box'] and final['maximum']<.01
    assert spin['after_rms']<spin['before_rms']
    return report


def preview(ragdoll=False):
    h.guard()
    h.prepare_motion()
    if ragdoll:
        h.record('ragdoll',p.configure({'ragdoll.ragdoll':True,'ragdoll.ragdoll_alpha':35.,
                  'ragdoll.floor_friction':.4,'auto.physics_alpha':75.}))
    h._state['log4'] = Jobs._log().stat().st_size
    return h.record('preview',p.set_enabled(True))


def frozen():
    h.guard()
    off = h._state['log4']
    if not Jobs._solver_report(off)[0]:
        return 'pending'
    before = h._sample()
    one = p.freeze(True)
    assert p.freeze(True)==one
    two = p.freeze(False)
    return h.record('freeze',dict(frozen=one,unfrozen=two,preview_unchanged=before==h._state['samples'],
                    scope=Jobs._solver_report(off)[1],ragdoll_log=p._log_has(off,b'Ragdoll')))


def save():
    h.guard()
    return h.record('saved',Scene.save_as(h._state['folder']/'saved.casc'))


def balance():
    """Cascy standing pose, foot exclusion and a ten-degree turn around world Y."""
    h.guard()
    if h._state['kind']!='posing':
        raise ValueError('Use the posing fixture')
    feet = [i for i in h.positions() if i.startswith(('toe_','foot_'))]
    before = p.support(0,0)['frames']['0']
    assert before['inside'] and before['margin']>0
    p.set_fulcrum(feet,'NotFulcrum',0,0)
    excluded = p.support(0,0)['frames']['0']
    Scene.undo()
    again = p.support(0,0)['frames']['0']
    assert not excluded['points'] and set(again['points'])==set(before['points'])
    assert abs(again['margin']-before['margin'])<.001
    pose = Pose.capture_character()
    hand = h.positions()['hand_MainPoint_l']
    center = Pose.get_transform('Center of mass')
    angle = math.radians(10)
    rotation = Pose._rotation([math.cos(angle/2),0,math.sin(angle/2),0])
    target = Pose._vector(center['position'])+Pose._vector([0,8,0])
    expected = target+rotation.to_rotation_matrix()@(Pose._vector(hand)-Pose._vector(center['position']))
    result = p.move_center(target,Pose._quaternion(rotation*Pose._rotation(center['rotation'])),0)
    error = math.dist(expected,h.positions()['hand_MainPoint_l'])
    Scene.undo()
    restored = Pose.compare_character(pose,0)
    assert restored['matched'] and error<.001
    return h.record('turn',dict(support=len(before['points']),excluded=len(excluded['points']),
                    margin=before['margin'],hand_error=error,center=result,undo=restored))


def prepare_job(kind,first=0,last=123):
    """Prepare a Backflip copy. Run Bridge.run_job(kind,'keys') externally next."""
    h.guard()
    if kind not in ('physics','ragdoll'):
        raise ValueError('Choose physics or ragdoll')
    h.prepare_motion()
    Timeline.select(first,last)
    changes = {'physics.work_on_interval':True,'ragdoll.ragdoll':kind=='ragdoll'}
    if kind=='physics':
        changes['auto.physics_alpha'] = 65.
    else:
        changes.update({'ragdoll.ragdoll_alpha':35.,'ragdoll.floor_friction':.4})
    return h.record('range_settings',dict(first=first,last=last,**p.configure(changes)))


def check_job(first=0,last=123):
    """Measure selected and unselected samples independently of the job's success code."""
    h.guard()
    result = h.record('solver_job',Jobs._job['result'])
    assert result['status']=='completed' and not p.enabled()
    summary = h.compare(result['operation'])
    h.check_only_keys()
    other = [math.dist(row[name],h._state['samples'][f][name])
             for f,row in enumerate(h._sample()) if not first<=f<=last for name in row]
    outside = max(other,default=0.)
    h.record('outside',dict(first=first,last=last,samples=len(other),maximum=outside))
    assert outside<=1e-4 and summary['changed_samples']==result['changed_samples']
    return dict(result,outside_max=outside)
