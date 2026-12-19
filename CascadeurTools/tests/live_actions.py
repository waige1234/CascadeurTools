"""Batch 8. Every check requires an owned character fixture and records individual outcomes."""
from pathlib import Path
from .. import AutoPosing
from . import live_character as h, live_audit as audit
from .. import (Actions as A, Scene as S, Timeline as T, Viewport as V, Keyframe as K,
                Pose, Skeleton, Menu, AutoPhysics, Animation, _core, _host)


def _check(function,expected,**kwargs):
    action=next(k for k,v in Menu._ROUTES.items() if v['op']=='Actions.'+function and
                all(kwargs.get(p)==x for p,x in v.get('args',{}).items()))
    return _test(action,expected,**{k:v for k,v in kwargs.items() if k not in Menu._ROUTES[action].get('args',{})})


def _test(action,expected,**params):
    h.guard()
    if not __debug__ or _host.dialog() or h._state['kind'] not in ('posing','motion'):
        raise RuntimeError('Require an owned character, assertions enabled and no dialog')
    result=Menu.perform(action,**params)
    passed=bool(expected(result)) and not _host.dialog()
    h.record('route',dict(id=action,passed=passed,observed=str(result)[:300]))
    if not passed:
        raise AssertionError((action,result))
    return result


def views():
    audit._guard()
    before=S.viewports()[0]['mode']
    for name in ('PointController','Joint','Controller','Mesh','View','Rigging','AutoPosing'):
        _check('viewport_mode',lambda v:v==name,mode=name)
    A.viewport_mode(before)
    old=S.viewports()[0]['camera']['type']
    for mode in ('ISOMETRIC','PERSPECTIVE',old):
        _test('CameraOrientationTool.Switch projection',lambda r:r==mode,mode=mode)
    for direction in ('above','below','left','right'):
        _test('CameraOrientationTool.Look from '+direction,lambda r:r['error']<.1,distance=500)
    S.set_viewport_mode('PointController')
    _test('Scripts.Debug.Select object by id',lambda r:r['name']=='hand_MainPoint_l',reference='hand_MainPoint_l')
    _test('Scripts.Print mesh info',lambda r:r['vertices']==3500 and r['triangles']==6418)
    _test('View.Center camera',lambda r:r['framed_points']==2,references=['hand_MainPoint_l','foot_MainPoint_r'])
    return True


def flags():
    audit._guard()
    old=V.controls()
    T.set_frame(32)
    T.select(25,38)
    S.select('hand_MainPoint_l')
    try:
        V.configure(manipulator='rotate')
        for k in A._FLAGS:
            before=A.display_flag(k)['value']
            for v in (not before,before):
                _check('display_flag',lambda r:r['value']==v,option=k,value=v)
        before=A.interval_curve()['value']
        for i in (1,2,0,before):
            _test('Scene.Inbetween interpolation switcher',lambda r:r['value']==i,value=i)
        for key,options in [('coordinates',['local','global']),('edit',['selection','neighbors','frame']),
                            ('pivot',['moving','fixed'])]:
            for value in options+[old[key]]:
                _check('mode',lambda r:r['observed'][key]==value,name=key,value=value)
        V.configure(trajectory_enabled=True,trajectory_edit=True)
        prior=A.trajectory_view()['mode']
        for mode in ['direction','rotate','translate',prior]:
            _check('trajectory_view',lambda r:r['mode']==mode,mode=mode)
        S.select('pelvis_MainPoint')
        for key in ('MirrorTool.Mirror pelvis position','Commands.Add.Add to new track'):
            before=Menu.checked(key)['checked']
            for v in (not before,before):
                _test(key,lambda r:r['checked']==v,value=v)
    finally:
        V.configure(**{k:old[k] for k in ('manipulator','coordinates','edit','pivot','trajectory_enabled','trajectory_edit')})
    return True


def tracks():
    audit._guard()
    layer=['Hand_L']
    T.select_exact(2,12,layer)
    for edge,expected in [('expand_left',[1,12]),('expand_right',[1,13]),('narrow_left',[2,13]),('narrow_right',[2,12])]:
        _check('selection_edge',lambda r:[r['frames'][0],r['frames'][-1]]==expected,edge=edge)
    _test('Timeline.Set timeline by selected',lambda r:r['first']==2 and r['last']==12)
    T.set_range(0,123)
    for k in ('increase','decrease'):
        _check('scroll_limit',lambda r:r['observed']['visible_last']!=r['before']['visible_last'],direction=k)
    T.set_range(0,123)
    T.set_frame(2)
    for d,exp in [('next_key',8),('previous_key',2),('next',3),('previous',2),('last',123),('first',0)]:
        _check('navigate',lambda r:r['frame']==exp,destination=d)
    _test('Timeline.Select all tracks',lambda r:len(r['layer_ids'])==14,first=2,last=12)
    for k,label in [('keys_only','Keyframe play'),('loop','Loop mode')]:
        old=T.playback()[k]
        for val in (not old,old):
            _test('Timeline.'+label,lambda r:r[k]==val,**{k:val})
    return True


def keys():
    audit._guard()
    layer=['Hand_L']
    def layout():
        return {r['layer_id']:r['frames'] for r in K.list_keys()}
    baseline=layout()
    _test('Timeline.Add frame(s)',lambda r:r['inserted']==2,after=12,count=2,layer_ids=layer)
    S.undo()
    S.undo()
    assert layout()==baseline
    T.set_range(0,123)
    for scope in ('frame','range','all'):
        kw={} if scope=='all' else {'layer_ids':layer}
        if scope=='range':
            kw['last']=6
        _check('add_keys',lambda r:r['inserted']>0,scope=scope,first=4,**kw)
        S.undo()
        assert layout()==baseline
    for k,r in Menu._ROUTES.items():
        if r['op']!='Actions.metadata':
            continue
        field=r['args']['field']
        val='FK' if field.endswith('ik_fk') else 'Fulcrum' if field.endswith('fixation') else 1 if field=='label' else 'LINEAR'
        kw={'last':12} if 'last' in r['required'] else {}
        _test(k,lambda out:out['verified'],first=2,value=val,layer_ids=layer,**kw)
        S.undo()
    assert layout()==baseline
    return True


def tweens():
    audit._guard()
    S.select(list(h.positions()))
    T.set_frame(32)
    before=Pose.capture_character(frame=32)
    tested=0
    for k,r in Menu._ROUTES.items():
        if r['op']!='Animation.apply_tween':
            continue
        T.select(25,38) if r['args']['selected_interval'] else T.select(32,32)
        _test(k,lambda out:out['changed_samples']>0,factor=.6)
        S.undo()
        assert Pose.compare_character(before,32)['matched']
        tested+=1
    assert tested==24
    return tested


def bodies():
    audit._guard()
    ids=[r['id'] for r in AutoPhysics.bodies()[:2]]
    _test('Scripts.Rig additional.Change rigid bodies mass',lambda r:abs(r['total']-15)<.001,references=ids,total=15)
    S.undo()
    for shape in ('box','capsule','kinematic'):
        S.clear_selection()
        obj=Menu.create('cube')['created'][0]['id']
        _check('collider',lambda r:r['objects']==[obj],shape=shape,references=[obj])
    return True


def axes():
    h.guard()
    import json
    state=json.loads(_host._eval(A._state._SCAN))[0]
    for key,modes in [('Rotation plane#2:0',['free','x_plane','y_plane','z_plane']),
                      ('Rotated axis#1:0',['x_rotated','y_rotated','z_rotated']),
                      ('#0:0',['translated','global','local'])]:
        old=state['Trajectory/'+key]
        try:
            for i in range(1,len(modes)+1):
                n=(old+i)%len(modes)
                _check('trajectory_axis',lambda r:r['value']==n and r['before']!=n,mode=modes[n])
        finally:
            A.trajectory_axis(modes[old])
    for key,action,field in [('Trajectory/Rotate hierarchy#3:0','TrajectoryTool.Rotation hierarchy mode','enabled'),
                             ('Composition/Visible#0:0','View.Composition','visible')]:
        old=state[key]
        try:
            for val in (not old,old):
                _test(action,lambda r:r['value']==val,**{field:val})
        finally:
            A._setting(key,old)
    return True


def _new(kind):
    h.guard()
    S.clear_selection()
    return Menu.create(kind)['created'][0]['id']


def structure():
    h.guard()
    assert h._state['kind']=='posing'
    folder=h._state['folder']
    for op,ext in [('save_rig','rigcasc'),('save_tracks','trackscasc')]:
        path=folder/('sample.'+ext)
        _check(op,lambda r:r['bytes']==path.stat().st_size>0,path=str(path))
    old=AutoPosing.state()
    _test('AutoPosingTool.AutoPosing',lambda r:r['enabled'],value=True)
    for field,title in [('additional_points','AdditionalPoints'),('fingers','Fingers')]:
        for val in (not old[field],old[field]):
            _test('AutoPosingTool.Switch'+title+'Drawing',lambda r:r['observed'][field]==val,**{field:val})
    _test('AutoPosingTool.AutoPosing',lambda r:not r['enabled'],value=False)
    h._state['menu_pose']=old['enabled']
    for val in (False,True):
        _check('euler_filter',lambda r:next(iter(r.values()))['observed']==[val,val],
               references=['hand_Box_l'],enabled=val)
    _check('selected',lambda r:r['selected']>1 and all(x['name']!='hand_MainPoint_l' for x in S.selection()),
           command='invert',references=['hand_MainPoint_l'])
    obj,loc,joint=map(_new,('transform','locator','joint'))
    _check('rename_batch',lambda r:r['observed']==['Driver8','Offset8'],names={obj:'Driver8',loc:'Offset8'})
    _check('namespace',lambda r:r['observed']==['test:Driver8','test:Offset8'],references=[obj,loc],prefix='test')
    _check('additional_parent',lambda r:r['parent']==obj,child=loc,parent=obj)
    rig=_check('selected',lambda r:len(r['added'])==1,command='create_rig',references=[joint])['added'][0]
    lv=_core.domain_scene().layers_viewer()
    layer=str(lv.layer_id_by_obj_id(S.resolve_object(obj)))
    _check('assign_track',lambda r:r['moved']==[loc],references=[loc],layer=layer)
    for d,n in [('up',0),('down',1)]:
        _check('move_track',lambda r:r['position']==n,direction=d,layer=layer)
    _check('selected',lambda r:'Joint' in r['behaviours'][obj],command='joint_behavior',references=[obj])
    _check('selected',lambda r:r['joints']==2,command='extend_rig',references=[rig,obj],confirm=True)
    return True


def links():
    h.guard()
    assert h._state['kind']=='posing'
    try:
        def add(cmd,refs):
            return _check('selected',lambda r:len(r['added'])==1,command=cmd,references=refs)['added'][0]
        add('edge',['hand_MainPoint_l','hand_MainPoint_r'])
        prior=Skeleton.objects('CenterOfMass')['items'][0]['id']
        center=add('center_from_bodies',[r['id'] for r in AutoPhysics.bodies()[:2]])
        add('composite_center',[prior,center])
        cube=_new('cube')
        bv=_core.domain_scene().behaviour_viewer()
        def linked(result):
            com=bv.get_behaviour_by_name(S.resolve_object(center),'CenterOfMass')
            return [str(bv.get_behaviour_owner(i)) for i in bv.get_behaviour_reference_range(com,'mesh_objects')]==[cube]
        _check('selected',linked,command='attach_mesh',references=[center,cube])
    finally:
        AutoPosing.set_enabled(h._state['menu_pose'])
    return True


def editing():
    h.guard()
    assert h._state['kind']=='posing'
    ids=[r['layer_id'] for r in K.list_keys()]
    for name in ('',' with position offset',' with position and rotation offsets'):
        _test('Timeline.Create cycle'+name,lambda r:r['after']==len(ids),first=5,last=15,layer_ids=ids)
        S.undo()
        assert not any(Animation.cycles(5,15,ids).values())
    for way,f,n in [('right',10,11),('left',11,10)]:
        _test('Timeline.Move frames '+way,lambda r:r['first']==n,first=f,last=f,layer_ids=ids)
    _test('Timeline.Resize interval',lambda r:K.list_keys()[0]['frames']==[0,5,12,19,24],
          first=5,last=15,length=15,layer_ids=ids)
    for op,end in [('Undo',20),('Redo',24),('Undo',20)]:
        _test('Scene.'+op,lambda r:K.list_keys()[0]['frames'][-1]==end)
    for label,kw in [('current frame',{}),('selected interval',{'last':15})]:
        _test('Timeline.Clear custom tangents on '+label,lambda r:r['verified'],first=5,layer_ids=ids,**kw)
    for op,kw in [('SwitchLockOnInterval',dict(first=5,last=15,insert_keys=True)),('SwitchLock',{})]:
        T.set_frame(10)
        AutoPosing.set_enabled(True)
        lock=op.endswith('Interval')
        _test('AutoPosingTool.'+op,lambda r:all(all(v==lock for v in i['locked']) for i in r['items']),
              references=['hand_MainPoint_l'],locked=lock,**kw)
    return True


def navigation():
    audit._guard()
    plane=Pose.mirror_plane()
    try:
        _test('MirrorTool.Planes.Set by 3 objects',lambda r:abs(r['normal'][2])>.999,
              through=[[0,0,0],[1,0,0],[0,1,0]])
    finally:
        Pose.mirror_plane(**plane)
    S.select('hand_MainPoint_l')
    old=V.tracking()
    try:
        for which in ['object','selection']:
            mode='objects' if which=='object' else which
            _test('ObjectWatchingTool.Switch camera mode',lambda r:r['mode']==mode,mode=mode)
            for v in (True,False):
                _test('ObjectWatchingTool.Track '+which+' with camera',lambda r:r['enabled']==v,enabled=v)
    finally:
        V.tracking(**old)
    before=S.viewports()[0]['mode']
    try:
        for group in ('edit','extra','node','view_edit'):
            _check('mode_group',lambda r:r['observed']!=r['before'],group=group)
    finally:
        A.viewport_mode(before)
    return True


def hierarchy():
    audit._guard()
    lv=_core.domain_scene().layers_viewer()
    folder=_test('Timeline.Add folder',lambda r:r['id'] in map(str,lv.folders_map()),name='SampleFolder')
    _test('Timeline.Add track',lambda r:r['id'] in map(str,lv.layers_map()),name='SampleLayer',parent_id=folder['id'])
    driver,child=_new('transform'),_new('locator')
    def parent():
        return Skeleton._record(S.resolve_object(child),_core.domain_scene())['parent']
    _test('Commands.Transform.Set parent',lambda r:parent()==driver,children=[child],parent=driver)
    _test('Commands.Transform.Remove parent',lambda r:parent() is None,children=[child])
    return True


def files():
    audit._guard()
    root=h._state['folder']
    T.select(25,38)
    S.clear_selection()
    for index,(key,route) in enumerate(Menu._ROUTES.items()):
        if not route['op'].startswith('FBX.export'):
            continue
        ext='.glb' if key.endswith('.Glb') else '.fbx'
        kwargs={}
        if route.get('args',{}).get('target')=='selected_objects':
            ids=[r['id'] for r in Skeleton.objects('Joint',limit=1000)['items']]
            S.select(ids)
            original=S.selection()
            from .. import FBX
            assert [r['name'] for r in FBX.selection_parents()]==['Armature']
            kwargs['include_parents']=True
        path=root/('clip'+str(index)+ext)
        _test(key,lambda r:r['bytes']==path.stat().st_size>64 and
              path.read_bytes().startswith(b'glTF' if ext=='.glb' else b'Kaydara FBX Binary'),
              path=str(path),**kwargs)
        if kwargs:
            assert S.selection()==original
    _test('File.Save as...',lambda r:(root/'saved.casc').stat().st_size>0,path=str(root/'saved.casc'))
    return True


def controls():
    audit._guard()
    T.set_frame(32)
    S.select('hand_MainPoint_l')
    old=V.controls()['manipulator']
    try:
        V.configure(manipulator='translate')
        for key in ['left','right','up','down']:
            _check('manipulator',lambda r:min(r['delta'])>.001,command=key)
            S.undo()
    finally:
        V.configure(manipulator=old)
    for panel in ('picker','graph','nodes','layers','python'):
        if not A.panel(panel)['visible']:
            try:
                _check('panel',lambda r:r['visible'],panel=panel,visible=True)
            finally:
                assert not A.panel(panel,False)['visible']
    return True


def imports(kind):
    audit._guard()
    from .. import FBX
    folder=h._state['folder']
    manager=_core.app().get_scene_manager()
    before=list(manager.scenes())
    assert 'import_tab' not in h._state
    opts={}
    if kind=='glb':
        name='File.Import.Glb'
        path=folder/'clip.glb'
        opts=dict(options=dict(fps=30.,include_animation=True))
        FBX.export_glb(path,**opts)
        h._state['reference']=[h.positions('Joint',f) for f in range(T.info()['frame_count'])]
    else:
        name='File.Import.'+kind+'.Fbx...'
        path=folder/'clip.fbx'
        FBX.export(path,kind.lower())
    try:
        Menu.perform('Application.New scene')
        tab=manager.current_scene()
        if tab in before or tab.get_path_name() or S.info()['object_count']:
            raise RuntimeError('Need a separate empty import tab')
        h._state['import_tab']=tab
        h.record('route',dict(id='Application.New scene',passed=True,observed='new empty tab'))
        Menu.perform(name,path=str(path),**opts)
        h.import_guard()
        if kind=='glb':
            stats=h.compare_glb()
        else:
            stats=dict(joints=Skeleton.joints()['total'],frames=T.info()['frame_count'],
                       meshes=Skeleton.objects('MeshObject')['total'])
            assert stats['joints']>=58 and stats['meshes']>0 and (kind=='Model' or stats['frames']>=124),stats
        h.record('route',dict(id=name,passed=True,observed=stats))
        return stats
    finally:
        if manager.current_scene()==h._state.get('import_tab'):
            S.activate(h._state['test'])


def feet():
    h.guard()
    assert h._state['kind']=='posing'
    points=[i for i in h.positions() if i.startswith(('foot_','toe_')) and i.endswith('_l')]
    T.select(5,15)
    Animation.interpolate(5,15,'LINEAR')
    Pose.translate(points,[1.2,0,0],10)
    for key in ('View.FixFoot_KeepKeyFrames','View.FixFoot'):
        _test(key,lambda r:r['keys_preserved'] and r['before']['max_drift']>1 and (
              key.endswith('KeepKeyFrames') or r['after']['max_drift']<.05),
              references=points,first=5,last=15,layer_ids=[r['layer_id'] for r in K.list_keys()])
        S.undo()
    return True


def solve():
    import math
    h.guard()
    assert h._state['kind']=='posing'
    S.select('hand_MainPoint_l')
    Pose.translate('hand_MainPoint_l',[0,20,0],0)
    arm='forearm_MainPoint_l'
    before=h.positions()[arm]
    _test('AutoPosingTool.Update',lambda r:math.dist(before,h.positions()[arm])>1e-4)
    return True


def arc():
    audit._guard()
    T.set_frame(32)
    for v in (True,False):
        _test('AutoPhysicsTool.Set priority frame',
              lambda r:AutoPhysics.frame_settings(32)['32']['priority_frame']==v,value=v)
    old=AutoPhysics.state()['all_fulcrums']
    try:
        for v in (not old,old):
            _test('AutoPhysicsTool.Show all fucrum points',lambda r:r['all_fulcrums']==v,value=v)
    finally:
        AutoPhysics.visualize_fulcrums(old)
    h._state['handle']=Menu.perform('BallisticTrajectoryTool.Add ballistic trajectory',first=25,last=42)
    return h._state['handle']['status']


def apply_arc():
    audit._guard()
    handle=h._state['handle']
    center=_test('BallisticTrajectoryTool.Snap centers of mass to selected trajectory',
                 lambda r:r['center_displacement']>.001,handle=handle)
    h.record('route',dict(id='BallisticTrajectoryTool.Add ballistic trajectory',passed=True,observed=center))
    _test('BallisticTrajectoryTool.Snap orientation to the ghosts of free rotation',
          lambda r:r['orientation_logged'] and r['orientation_point_delta']>1e-4
          and r['after_rms']<.001,handle=handle,fixation=33)
    return True


def preview():
    audit._guard()
    from .. import Jobs
    h.prepare_motion()
    h._state['start']=Jobs._log().stat().st_size
    _test('AutoPhysicsTool.Switch Auto Physics',lambda r:r['enabled'],value=True)
    return True


def preview_ready():
    audit._guard()
    from .. import Jobs
    if not Jobs._solver_report(h._state['start'])[0]:
        return dict(status='pending')
    try:
        for v in (True,False):
            _test('AutoPhysicsTool.Switch Frozen Auto Physics',lambda r:r['frozen']==v,value=v)
        Menu.perform('AutoPhysicsTool.Snap to Auto Physics',mode='keys')
    finally:
        if not _host.dialog() and AutoPhysics.enabled():
            AutoPhysics.turn_off()
    return dict(status='done')


def preview_result():
    audit._guard()
    result=h.check_only_keys()
    h.record('route',dict(id='AutoPhysicsTool.Snap to Auto Physics',passed=True,observed=result))
    return result


def unbake(mode):
    audit._guard()
    action='View.Animation unbaking' if mode=='full' else 'View.AutoInterpolation_Keys'
    job=Menu.perform(action)
    assert job['status']=='pending'
    h._state.update(job_id=job['job_id'],unbake_action=action)
    return job


def reduced():
    audit._guard()
    result=h.compare('menu_unbaking')
    assert result['keys'][0]>result['keys'][1]>0
    h.record('route',dict(id=h._state['unbake_action'],passed=True,observed=result))
    return result['keys']


def more_objects():
    h.guard()
    assert h._state['kind']=='posing'
    _test('Application.Select all',lambda r:len(r)==S.info()['object_count'])
    S.clear_selection()
    AutoPosing.set_enabled(False)
    obj=_new('transform')
    target=[2.,3.,4.]
    Pose.set_transform(obj,position=target)
    _check('selected',lambda r:Pose.read_data(obj,'Node3d','model_local_position')==target,
           command='set_model_pose',references=[obj])
    Pose.set_transform(obj,position=[0.,0.,0.])
    _check('selected',lambda r:Pose.get_transform(obj)['position']==target,
           command='model_pose',references=[obj])
    joint=_new('joint')
    lv=_core.domain_scene().layers_viewer()
    _check('selected',lambda r:lv.header(lv.layer_id_by_obj_id(S.resolve_object(joint))).name=='Unskinned joints',
           command='separate_unskinned',references=[joint],confirm=True)
    return True


def tabs():
    audit._guard()
    if len(h._state['tabs'])!=1 or S.info(h._state['original'])['object_count'] or h._state['original'].get_path_name():
        raise RuntimeError('Require one empty baseline tab')
    Menu.perform('File.Save as...',path=str(h._state['folder']/'saved.casc'))
    return True


def previous():
    audit._guard()
    assert T.info()['frame_count']==124 and len(S.list_scenes())==2
    h.record('route',dict(id='File.Open...',passed=True,observed=S.info()))
    Menu.perform('Application.Previous scene')
    assert _core.app().current_scene()==h._state['original']
    return True


def following():
    assert len(S.list_scenes())==2 and _core.app().current_scene()==h._state['original']
    assert not S.info()['object_count'] and not S.info()['path']
    h.record('route',dict(id='Application.Previous scene',passed=True,observed=S.info()))
    Menu.perform('Application.Next scene')
    audit._guard()
    h.record('route',dict(id='Application.Next scene',passed=True,observed=S.info()))
    return True


def limb():
    h.guard()
    assert h._state['kind']=='posing'
    AutoPosing.set_enabled(False)
    center=_check('selected',lambda r:len(r['added'])==1,command='center_from_bodies',
                  references=[r['id'] for r in AutoPhysics.bodies()[:2]])['added'][0]
    _check('selected',lambda r:r['center']==center and len(r['directions'])==1,
           command='link_directions',references=[center,'forearm_LimbDir_l'])
    return True


def binding():
    h.guard()
    assert h._state['kind']=='posing'
    AutoPosing.set_enabled(False)
    joint=_new('joint')
    _check('selected',lambda r:r['joint']==joint,command='bind_joint',references=['hand_Box_l',joint])
    return True


def tpose():
    audit._guard()
    T.set_frame(32)
    refs=[r['id'] for r in Skeleton.objects('BoxView')['items']]
    def hand():
        return Pose.get_transform('hand_Box_l')['position']
    import math
    start=hand()
    _check('selected',lambda r:math.dist(start,hand())>1,command='t_pose',references=refs)
    end=hand()
    _check('selected',lambda r:math.dist(end,hand())<.01,command='t_pose',references=refs)
    return True


def add_mesh(selected):
    audit._guard()
    from .. import FBX
    path=h._state['folder']/'model.fbx'
    # FBX addition skips existing names. Give the imported geometry unique names.
    names={r['id']:r['name'] for r in Skeleton.objects('MeshObject')['items']}
    A.rename_batch({i:'AddedMesh'+str(n) for n,i in enumerate(names)})
    try:
        FBX.export_model(path)
    finally:
        A.rename_batch(names)
    refs=[r['id'] for r in Skeleton.objects('Joint')['items']]
    if selected:
        S.select(refs)
    else:
        S.clear_selection()
    original={r['id'] for r in Skeleton.objects('MeshObject')['items']}
    def added(result):
        after={r['id'] for r in Skeleton.objects('MeshObject')['items']}
        return original<after and set(refs)<={r['id'] for r in Skeleton.objects('Joint',limit=500)['items']}
    _test('File.Import.Add model'+(' to selected' if selected else '')+'.Fbx...',added,path=str(path))
    return True


def import_motion(target):
    audit._guard()
    from .. import FBX
    from test.utils import get_global_positions
    import math
    root=h._state['folder']
    model=root/'model.fbx'
    clip=root/'animation.fbx'
    FBX.export_model(model)
    FBX.export_animation(clip)
    frame=32
    source=h.positions('Joint',frame)
    manager=_core.app().get_scene_manager()
    before=list(manager.scenes())
    assert 'import_tab' not in h._state
    try:
        S.new()
        tab=manager.current_scene()
        if tab in before or tab.get_path_name() or S.info()['object_count']:
            raise RuntimeError('Need a separate empty tab')
        h._state['import_tab']=tab
        FBX.import_model(model)
        h.import_guard()
        assert T.info()['frame_count']==1
        if target=='selected_frames':
            T.extend(123)
            T.select(0,123)
        if target=='selected_objects':
            S.select([r['id'] for r in Skeleton.objects('Joint')['items']]+['Armature'])
        label=next(k for k,v in Menu._ROUTES.items() if v['op']=='FBX.import_animation'
                   and v['args']['target']==target)
        Menu.perform(label,path=str(clip))
        assert T.info()['frame_count']>=124,T.info()
        after=get_global_positions(_core.domain_scene(),frame,'Joint')
        delta=max(math.dist(v,_core.jsonable(after[k])) for k,v in source.items())
        assert delta<.01,delta
        h.record('route',dict(id=label,passed=True,observed=dict(frame=frame,joints=len(source),max_error=delta)))
        return delta
    finally:
        S.activate(h._state['test'])


def bind_pose():
    audit._guard()
    import math
    from .. import FBX
    manager=_core.app().get_scene_manager()
    before=list(manager.scenes())
    path=h._state['folder']/'bind.fbx'
    FBX.export_model(path)
    try:
        S.new()
        tab=manager.current_scene()
        if tab in before or tab.get_path_name() or S.info()['object_count']:
            raise RuntimeError('Need a separate empty tab')
        h._state['import_tab']=tab
        FBX.import_model(path)
        h.import_guard()
        key='Commands.Go to Bind Pose'
        refs=[r['id'] for r in Skeleton.objects('Joint')['items']]
        Menu.perform(key,references=refs)
        name='pelvis'
        rest=Pose.get_transform(name)['position']
        Pose.translate(name,[10,0,0])
        assert math.dist(rest,Pose.get_transform(name)['position'])>9
        Menu.perform(key,references=refs)
        error=math.dist(rest,Pose.get_transform(name)['position'])
        assert error<.001
        h.record('route',dict(id=key,passed=True,observed=dict(pelvis_error=error)))
        return error
    finally:
        S.activate(h._state['test'])


def display():
    audit._guard()
    def read(name):
        return Pose.read_data(name,'Basic','visibility')
    a,b='hand_MainPoint_l','hand_MainPoint_r'
    before=[read(a),read(b)]
    assert 0 not in before
    for action,expected in [('hide',[1,before[1]]),('isolate',[before[0],1])]:
        _check('visibility',lambda r:r['hidden'] and [read(a),read(b)]==expected,operation=action,references=[a])
        _check('visibility',lambda r:r['shown'] and [read(a),read(b)]==before,operation='show_all')
    return True


def detail():
    audit._guard()
    S.select('hand_MainPoint_l')
    V.configure(manipulator='translate')
    key='Manipulators/Translator sensitivity#2:0'
    import json
    def read():
        return json.loads(_host._eval(A._state._SCAN))[0][key]
    old=read()
    try:
        _check('manipulator',lambda r:r['value']>r['before'],command='sensitivity_up')
        _check('manipulator',lambda r:r['value']<r['before'],command='sensitivity_down')
    finally:
        assert A._state._unit(key,old,True) and read()==old
    refs=['chest_AdditionalPoint','neck_AdditionalPoint','head_AdditionalPoint']
    neck=str(S.resolve_object(refs[1]))
    _check('selected',lambda r:len(r['added'])==1 and 'ConstraintView' in r['behaviours'][neck],
           command='constrain_additional',references=refs)
    return True


def unlock():
    h.guard()
    assert h._state['kind']=='posing'
    AutoPosing.set_enabled(True)
    points=['hand_MainPoint_l','hand_MainPoint_r']
    def read():
        return [r['locked'][0] for r in AutoPosing.locks(points,0,0)['items']]
    for key in ('AutoUnlock','AutoUnlock_MuteCertainErrors'):
        AutoPosing.set_locked(points,False,0,0)
        S.select(points)
        T.select(0,0)
        assert not any(read())
        _test('AutoPosingTool.'+key,lambda r:any(h.record('inferred_locks',read())))
    return True


def preferences():
    audit._guard()
    path=Path.cwd()/'export_path.txt'
    _test('Scripts.Quick export.Print export path',lambda r:r['configured']==path.is_file() and
          r['path']==(path.read_text().strip() if path.is_file() else None))
    for key in ('Window.Tween machine','Window.Tween Machine','TweenMachine.Tween machine'):
        before=A.panel('tween')['visible']
        try:
            _test(key,lambda r:r['visible']!=before,visible=not before)
        finally:
            assert A.panel('tween',before)['visible']==before
    return True


def video_guard():
    audit._guard()
    T.set_frame(30)
    assert not (h._state['folder']/'take').exists()
    return True


def video_result():
    audit._guard()
    path=h._state['folder']/'take'/'render.mp4'
    assert T.current_frame()==30 and path.stat().st_size>0 and not V.render_state()['active']
    h.record('route',dict(id='File.Export.Video...',passed=True,observed=dict(bytes=path.stat().st_size,decoded=4)))
    return True


def interpolator():
    h.guard()
    assert h._state['kind']=='posing'
    ids=[r['layer_id'] for r in K.list_keys()]
    Animation.inbetweening(False)
    Animation.interpolate(5,10,'LINEAR',ids)
    before=h.positions(frame=7)
    import math
    def changed(result):
        after=h.positions(frame=7)
        delta=max(math.dist(row,after[k]) for k,row in before.items())
        h.record('interior_motion',delta)
        return delta>1e-4 and not _host.dialog()
    _test('View.Inbetweening_Run',changed,first=5,last=10,layer_ids=ids)
    return True


def iterations():
    audit._guard()
    from .. import Controller
    import math
    obj='hand_MainPoint_l'
    def fixed():
        return Controller.properties(obj,'Fixation')['behaviours'][0]['properties']['fixed']['value']
    old=fixed()
    for v in (not old,old):
        _check('selected',lambda r:fixed()==v,command='fix_objects',references=[obj])
    S.select(list(h.positions()))
    layout=K.list_keys()
    ids=[r['layer_id'] for r in layout if r['name']!='Box']
    for op,first,last in [('solve_frame',32,32),('solve_interval',25,38)]:
        before=h.positions(frame=32)
        def verify(r):
            after=h.positions(frame=32)
            delta=max(math.dist(v,after[k]) for k,v in before.items())
            h.record('solver_delta',delta)
            return r['command_logged'] and 0<delta<.01 and K.list_keys()==layout
        _check('timeline_tool',verify,tool=op,layer_ids=ids,first=first,last=last)
    return True


def cameras():
    audit._guard()
    ident=_new('view_camera')
    try:
        _check('camera_tool',lambda r:r['active'] and r['id']==ident,command='align',camera=ident)
        old=V.controls()['align_lock']
        for value in (not old,old):
            _check('camera_tool',lambda r:r['locked']==value,command='align_lock',value=value)
    finally:
        S.reset_camera()
    return True


def panes():
    audit._guard()
    for name in ('events','properties','outliner','physics','scene','timeline_bar','timeline','toolbar'):
        old=A.panel(name)['visible']
        try:
            _check('panel',lambda r:r['visible']!=old,panel=name,visible=not old)
        finally:
            assert A.panel(name,old)['visible']==old
    return True


def optics(mode):
    audit._guard()
    if mode=='begin':
        A.projection('PERSPECTIVE')
        T.set_frame(32)
        A.camera_tool('default_fov')
    elif mode in ('fov_up','wider','fov_down','default_fov'):
        key=A._choose('camera_tool','command','fov_up' if mode=='wider' else mode)
        Menu.perform(key)
    elif mode=='verify':
        from PySide6.QtGui import QImage
        def pixels(name):
            data=QImage(str(h._state['folder']/(name+'.png'))).convertToFormat(QImage.Format_RGB888)
            if data.width()!=480 or data.height()!=320:
                raise ValueError('Missing test frame')
            return bytes(data.constBits())
        a,b,w,c,d=[pixels(k) for k in ('begin','fov_up','wider','fov_down','default_fov')]
        def error(x,y):
            return sum(abs(i-j) for i,j in zip(x,y))/len(x)
        stats=dict(increase=error(a,b),second=error(b,w),decrease=error(w,c),back_one=error(b,c),
                   reset_change=error(c,d),reset_error=error(a,d))
        h.record('optics',stats)
        assert min(stats[k] for k in ('increase','second','decrease','reset_change'))>2
        assert max(stats['back_one'],stats['reset_error'])<1
        for name in ('fov_up','fov_down','default_fov'):
            h.record('route',dict(id=A._choose('camera_tool','command',name),passed=True,observed=stats))
        return True
    else:
        raise ValueError(mode)
    V.render(str(h._state['folder']/(mode+'.png')),480,320)
    return True
