"""Opt-in, test-owned character fixtures only. Assertions are evidence, not dispatch receipts."""
import math
from . import live_character as h
from .. import API, Audit, Menu, Viewport as V, Scene, Pose, Timeline, Controller, Animation, Keyframe, _core, _host


def _guard():
    h.guard()
    if not __debug__ or _host.dialog() or h._state['kind']!='motion':
        raise RuntimeError('Use a motion copy without dialogs, assertions enabled')


def trace(operation):
    """Record exact action calls only for completed fixture checks, never infer effect from dispatch."""
    from unittest.mock import patch
    _guard()
    with patch.object(_core,'action',wraps=_core.action) as spy:
        value=operation()
    sent=sorted({call.args[0] for call in spy.call_args_list})
    h.record('actions_in_passing_stage',dict(stage=operation.__name__,dispatched=sent))
    return value


def inventory():
    _guard()
    result=Audit.save(h._state['folder']/'audit')
    assert not result['native']['stale']
    assert not result['native']['receiver_errors'] and not result['native']['runtime_extra']
    assert not result['menus']['missing_from_catalog']
    assert result['menus']['scripts']==93 and not result['menus']['unresolved_scripts']
    assert Audit.lookup('csc.model.ModelViewer.get_objects')['items'][0]['route']['targets']==['model']
    assert result['native']['status']=={'present':result['native']['declarations']}
    assert result['menus']['total']==len(Menu._catalog())
    return h.record('inventory',result)


def native():
    _guard()
    steps=[{'target':'model','call':'get_objects','as':'objects','emit':False},
           {'target':'model','call':'get_object_name','args':[{'$object':'head__m_01'}]},
           {'target':'layers','call':'layer','args':[{'$layer':'Hand_L'}],'as':'layer','emit':False},
           {'target':'layer','get':'header.name'},
           {'target':'groups','call':'get_groups','as':'slots','emit':False},
           {'target':'groups','call':'get_group','args':[{'$item':[{'$keys':{'$ref':'slots'}},0]}],
            'as':'one','emit':False},{'target':'one','get':'objects'},
           {'target':'mirror','call':'plane','as':'plane','emit':False},
           {'target':'plane','call':'projection','args':[{'$array':[1,2,3]}]}]
    values=API.pipeline(steps)
    assert values[:2]==['head__m_01','Hand_L'] and values[2] and len(values[3])==3
    assert API.pipeline([{'target':{'$type':'csc.tools.RenderParameters'},'set':'width','value':480}])==[480]
    info=Scene.assets()
    assert info['total']>=5
    mesh=[Scene.mesh_points('head__m_01',frame=i,limit=2) for i in [30,33]]
    assert mesh[0]['count']==mesh[1]['count'] and mesh[0]['points']!=mesh[1]['points']
    return h.record('native',dict(assets=info,mesh=mesh,values=values))


def groups():
    _guard()
    before=Controller.groups()
    core=Controller._groups()
    old=core.get_groups()
    pair=['hand_MainPoint_l','foot_MainPoint_r']
    ids={str(Scene.resolve_object(r)) for r in pair}
    tested=[]
    try:
        for slot in range(30):
            bank,n=divmod(slot,10)
            suffix='Group '+('Additional'+str(bank)+' ' if bank else '')+str(n)
            Scene.select(pair)
            for mode in ('Bind','SingleSelection','MultiSelection'):
                action='SelectionGroups.'+mode+'.'+suffix
                if mode=='SingleSelection':
                    Scene.clear_selection()
                if mode=='MultiSelection':
                    Scene.select('hand_MainPoint_r')
                Scene.run_action(action)
                if mode=='Bind':
                    assert {str(x) for x in core.get_groups()[slot].objects}==ids,action
                else:
                    expected=ids if mode=='SingleSelection' else ids|{str(Scene.resolve_object('hand_MainPoint_r'))}
                    assert {x['id'] for x in Scene.selection()}==expected,action
                tested.append(action)
        Controller.clear_group(29)
        Controller.bind_group(29,pair,pivot=pair[1])
        assert len(Controller.recall_group(29))==2
        Scene.select('hand_MainPoint_r')
        assert len(Controller.recall_group(29,multi=True))==3
    finally:
        core.set_groups(old)
        Scene.clear_selection()
    assert Controller.groups()==before
    h.record('group_actions',dict(tested=tested,restored=True))
    return len(tested)


def create():
    _guard()
    initial=Scene.info()['object_count']
    result={}
    for kind in Menu._CREATE:
        Scene.clear_selection()
        output=Menu.create(kind)
        result[kind]=output
        assert output['created'] and not _host.dialog()
        h.record('create_'+kind,output)
    assert Scene.info()['object_count']==initial+sum(len(o['created']) for o in result.values())
    return {k:len(v['created']) for k,v in result.items()}


def constraints():
    _guard()
    Timeline.set_frame(0)
    results={}
    for kind in ['look_at','transform']:
        pair=[]
        for item in ('transform','locator'):
            Scene.clear_selection()
            pair.append(Menu.create(item)['created'][0]['id'])
        driver,target=pair
        Pose.translate(driver,[10,10,0])
        item=Controller.constrain(driver,target,kind)
        flags=Controller.constraint(target,True,update_on_frame=True if kind=='transform' else None)
        key='rotation' if kind=='look_at' else 'position'
        before=Pose.get_transform(target)[key]
        Pose.translate(driver,[0,0,20])
        after=Pose.get_transform(target)[key]
        results[kind]=dict(info=item,before=before,after=after,flags=flags)
        h.record(kind,results[kind])
        assert math.dist(before,after)>.01
        if kind=='transform':
            assert math.dist(after,[before[0],before[1],before[2]+20])<.001
    return results


def point_drivers():
    _guard()
    Timeline.set_frame(0)
    point='hand_MainPoint_l'
    assert Controller.select_boxes([point])[0]['name']=='hand_Box_l'
    Scene.clear_selection()
    driver=Menu.create('transform')['created'][0]['id']
    for sphere in (False,True):
        original=Controller.point_constraints(point)
        result=Controller.point_constraint(point,driver,spherical=sphere)
        assert len(result['observed']['drivers'])==1
        Controller.point_constraint(point,driver,'enable')
        before=Pose.get_transform(point)['position']
        Pose.translate(driver,[1,1,1])
        after=Pose.get_transform(point)['position']
        assert math.dist(before,after)>.1
        Controller.point_constraint(point,driver,'disable')
        final=Controller.point_constraint(point,driver,'remove')
        assert final['observed']==original
        h.record('point_driver',dict(spherical=sphere,result=result,before=before,after=after,final=final))
    Scene.clear_selection()
    return True


def display():
    _guard()
    Scene.clear_selection()
    Scene.set_viewport_mode('PointController')
    before=V.components()
    tested=[]
    for k,row in before.items():
        for attr,value in row.items():
            if value is None:
                continue
            try:
                V.display({k:{attr:not value}})
                assert V.components()[k][attr]!=value
                tested.append((k,attr))
            finally:
                V.display({k:{attr:value}})
    assert before==V.components()
    h.record('display',dict(flags=tested,restored=True))
    return len(tested)


def layouts():
    _guard()
    assert V.layout()['count']==1
    counts=[]
    try:
        for n in (2,4):
            counts.append(V.layout(n)['count'])
            assert len(Scene.viewports())==n
    finally:
        counts.append(V.layout(1)['count'])
    errors={k:V.orient(k,500)['error'] for k in ['front','left','right','above','below','back']}
    assert max(errors.values())<.05
    return h.record('layouts',dict(counts=counts,errors=errors))


def toolbar():
    _guard()
    Scene.set_viewport_mode('PointController')
    Scene.select('hand_MainPoint_l')
    Timeline.set_frame(32)
    Timeline.select(25,38)
    before=V.controls()
    data={}
    try:
        for k in [*V._SWITCHES,*V._DOMAIN,'silhouette','trajectory_enabled','trajectory_edit']:
            choices=V._SWITCHES[k][1] if k in V._SWITCHES else V._DOMAIN.get(k,[True,False])
            try:
                data[k]=[]
                for v in choices:
                    V.configure(**{k:v})
                    data[k].append(V.controls()[k])
                assert data[k]==choices
            finally:
                V.configure(**{k:before[k]})
    finally:
        h.record('toolbar',dict(before=before,observed=data,after=V.controls()))
    assert before==V.controls()
    return data


def mirror():
    _guard()
    Timeline.set_frame(32)
    Timeline.select(25,38)
    bv=_core.domain_scene().behaviour_viewer()
    refs=[bv.get_behaviour_owner(i) for i in bv.get_behaviours('BoxView')]
    plane=Pose.mirror_plane()
    report={}
    try:
        for key in ('XY','YZ','XZ'):
            assert Menu.checked('MirrorTool.Planes.'+key,True)['checked']
        Pose.mirror_plane(through=[[0,0,0],[0,1,0],[0,0,1]])
        for interval in [False,True]:
            before=Pose.capture_character()
            value=Pose.mirror(refs,interval)
            assert value['changed_frames']
            Scene.undo()
            restored=Pose.compare_character(before)
            report[str(interval)]=dict(value,restored=restored['matched'])
            h.record('mirror',report[str(interval)])
            assert restored['matched']
    finally:
        Pose.mirror_plane(**plane)
    return report


def reverse():
    _guard()
    ids=['Hand_L']
    frames=Keyframe.list_keys(ids)[0]['frames']
    start,end=2,12
    before=[h.positions(frame=i)['hand_MainPoint_l'] for i in (start,end)]
    result=Animation.reverse(start,end,ids)
    after=[h.positions(frame=i)['hand_MainPoint_l'] for i in (start,end)]
    error=max(math.dist(x,y) for x,y in zip(before,reversed(after)))
    Scene.undo()
    result.update(error=error,restored=frames==Keyframe.list_keys(ids)[0]['frames'])
    h.record('reverse',dict(result,before=before,after=after))
    assert error<.01 and result['restored'] and math.dist(*before)>.01
    return result


def sections():
    _guard()
    layer=['Hand_L']
    baseline=Keyframe.list_keys(layer,0,123,True)
    results=[]
    for end in (None,12):
        Timeline.set_frame(2)
        Timeline.select_exact(2,end or 2,layer)
        count=len(results)
        for field,options in Keyframe._MENUS.items():
            for value in sorted(options,key=lambda k:k in ('IK','FIXED')):
                r=Keyframe.menu_section(field,value,layer,2,end)
                assert r['changed'] and r['keys']==(1 if end is None else 4),r
                results.append(r)
                h.record('menu_section',r)
        for _ in results[count:]:
            Scene.undo()
        assert Keyframe.list_keys(layer,0,123,True)==baseline,end
    return len(results)


def options():
    _guard()
    prefix='View.AIstyle.'
    names=[i['id'] for i in Menu.items(prefix)['items']]
    selected,=[n for n in names if Menu.checked(n)['checked']]
    tracking=V.tracking()
    assert not tracking['enabled']
    Scene.select('hand_MainPoint_l')
    tested=[]
    try:
        for name in sorted(names,key=lambda k:k==selected):
            assert Menu.checked(name,True)['checked']
            tested.append(name)
        for mode in ('selection','objects'):
            assert V.tracking(True,mode)==dict(enabled=True,mode=mode)
            assert not V.tracking(False)['enabled']
        assert len(tested)==8
    finally:
        V.tracking(**tracking)
        Menu.checked(selected,True)
        Scene.clear_selection()
    return h.record('options',dict(styles=tested,tracking=tracking))
