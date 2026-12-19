"""Live menu discovery, exact actions and verified object creation."""
import ast
from copy import deepcopy
import json
from pathlib import Path
from . import _core, _host, Scene

_SCAN = """(function(){
 let bar=menuBar.children[0],rows=[];
 function walk(m,path){
   if(!m||path.length>12)return;
   path=path.concat(m.title);
   for(let i=0;i<m.count;i++){
     let x=m.itemAt(i);
     if(!x)continue;
     if(x.subMenu){walk(x.subMenu,path);continue;}
     if(x.text||x.objectName)rows.push({id:x.objectName,label:x.text,menu:path,enabled:x.enabled,checkable:x.checkable,checked:x.checked,hotkey:String(x.hotkey||'')});
   }
 }
 for(let i=0;i<bar.count;i++)walk(bar.menuAt(i),[]);
 return JSON.stringify(rows);
})()"""


def _live():
    rows = json.loads(_host._eval(_SCAN))
    if not rows or any(not row.get('id') for row in rows):
        raise _core.CapabilityError('Missing menu IDs. Check Cascadeur version and workspace.')
    return rows


def _risk(name):
    category = name.split('.')[0]
    if name in ('Scripts.IK.Add Relaxation To Selected','Scripts.Rig additional.Correct Auto Rig Pro proto rig',
                'Timeline.Set cycle inactive frames'):
        return 'unsafe_host'
    if name in ('Scene.Undo','Scene.Redo','Scene.Delete objects','Timeline.Remove track',
                'Timeline.Remove frames','Timeline.Merge tracks','Timeline.Remove cycles'):
        return 'history_or_destructive'
    if name=='View.AutoInterpolation_Interpolations':
        return 'legacy'
    if category in ('Help','HomeScreen','DefaultFbxSynchronization') or name.startswith(
            ('Scripts.MCP.','Scripts.Meshy.','View.Live Link','View.MotionGeneration','Scripts.Debug.')):
        return 'external_or_service'
    if (category in ('Settings','Application') and name!='Application.Select all'
            or name.startswith('Commands.Reload') or name=='Timeline.Invert frame indicator hotkeys'):
        return 'application'
    if category=='File' or name.startswith(('Scripts.Quick export','Commands.Export','Commands.Custom Export',
            'Commands.Import','Scripts.Rig info.Save','View.Bind','View.Unbind','View.Reference','View.Audio')):
        return 'file'
    if category=='Window' or name in ('Timeline.Play','View.MocapTool','TweenMachine.Tween machine'):
        return 'window_or_playback'
    if category in ('Commands','Scripts') or name.endswith('...'):
        return 'script_or_dialog'
    return 'context'


def _page(rows,query,limit,offset):
    if not isinstance(query,str) or type(limit)!=int or limit<1 or type(offset)!=int or offset<0:
        raise ValueError('Expected query text and positive page size with nonnegative offset')
    hits = [r for r in rows if query.casefold() in json.dumps(r,ensure_ascii=False).casefold()]
    return dict(total=len(hits),offset=offset,items=hits[offset:offset+limit])


def items(query='',limit=40,offset=0):
    """Read current translated menu paths, IDs, hotkeys and check states without clicking."""
    return _page([dict(r,risk=_risk(r['id'])) for r in _live()],query,limit,offset)


def _catalog():
    path = Path(__file__).parent/'data'/'actions.json'
    return json.loads(path.read_text(encoding='utf8'))['actions']


def _bundled():
    base=_core.install_root()/'resources/scripts/python'
    for group in ('commands','scripts'):
        for path in sorted((base/group).rglob('*.py')):
            tree=ast.parse(path.read_text(encoding='utf-8-sig'))
            functions={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
            if not {'name','run'}<=functions.keys():
                continue
            def literal(key):
                if key in functions:
                    node=functions[key].body[-1]
                    if isinstance(node,ast.Return) and isinstance(node.value,ast.Constant):
                        return node.value.value
            name=literal('name')
            run=functions['run']
            yield dict(id=group.title()+'.'+name if isinstance(name,str) else None,
                       description=literal('description'),entry='run('+ast.unparse(run.args)+')',
                       file=path.relative_to(base).as_posix(),line=run.lineno)


def scripts(query='',limit=20,offset=0):
    """Search installed command/script descriptions and source lines without importing vendor code."""
    return _page(list(_bundled()),query,limit,offset)


def describe(action_id):
    """Resolve one exact ID, including duplicate menu paths and source-only actions."""
    live = [row for row in _live() if row['id']==action_id]
    documented = next((r for r in _catalog() if r['id']==action_id),None)
    if not live and not documented:
        raise ValueError('Unknown action ID '+str(action_id))
    return dict(id=action_id,risk=_risk(action_id),live=live,catalog=documented,route=_route(action_id,bool(live)))


_ROUTES=json.loads((Path(__file__).parent/'data/menu_routes.json').read_text(encoding='utf8'))


def restriction(action_id):
    """Explain an excluded action without executing it, including unsafe host commands."""
    row=_ROUTES.get(action_id,{})
    if 'excluded' not in row:
        raise ValueError('Not an excluded action')
    return dict(status='excluded',reason=row['excluded'],action=action_id)


def routes(query='',limit=40,offset=0,operation=None):
    """Search dedicated menu IDs offline. Returns fixed arguments, required inputs and exclusions."""
    entries=[]
    for name,row in _ROUTES.items():
        if operation is None or row['op']==operation:
            entry=dict(id=name,**deepcopy(row))
            if _risk(name)=='unsafe_host':
                entry['blocked']='unsafe_host'
            entries.append(entry)
    return _page(entries,query,limit,offset)


def perform(action_id,**parameters):
    """Resolve a catalog ID to a guarded operation. Fixed route arguments cannot be overridden."""
    from . import call
    if action_id=='View.Inbetweening_RunMotionGeneration':
        action_id='View.MotionGeneration_Run'
    if not isinstance(action_id,str) or not any(x['id']==action_id for x in _catalog()):
        raise ValueError('Unknown menu ID')
    route=_route(action_id,False)
    if route['op']=='Menu.dispatch':
        raise _core.CapabilityError('No dedicated handler on this build')
    fixed=route.get('args',{})
    missing=set(route.get('required',[]))-parameters.keys()
    if missing or fixed.keys() & parameters.keys() or {'overwrite','scene'} & parameters.keys():
        raise ValueError('Missing or conflicting route arguments. Required: '+str(route.get('required',[])))
    return call(route['op'],**fixed,**parameters)


def _route(name,listed):
    if name in _ROUTES:
        return deepcopy(_ROUTES[name])
    from . import Keyframe, Viewport
    import re
    group=re.fullmatch(r'SelectionGroups\.(Bind|SingleSelection|MultiSelection)\.Group (?:Additional([12]) )?([0-9])',name)
    if group:
        mode,bank,index=group.groups()
        slot=int(bank or 0)*10+int(index)
        if mode=='Bind':
            return dict(op='Controller.bind_group',args=dict(index=slot))
        return dict(op='Controller.recall_group',args=dict(index=slot,multi=mode=='MultiSelection'))
    for count,label in [(1,'One Viewport'),(2,'Two Viewports'),(4,'Four Viewports')]:
        if name=='Viewport.'+label:
            return dict(op='Viewport.layout',args=dict(count=count))
    for key,action in Viewport._TOGGLES.items():
        if name==action:
            return dict(op='Viewport.configure',required=[key])
    if name in ('Commands.Constrain.Look at','Commands.Constrain.Transform'):
        return dict(op='Controller.constrain',args=dict(kind='transform' if name.endswith('Transform') else 'look_at'),
                    required=['driver','target'])
    if name.startswith('MirrorTool.Mirror on '):
        return dict(op='Pose.mirror',args=dict(interval=name.endswith('interval')),required=['references'])
    if name=='Timeline.Play':
        return dict(op='Timeline.playback',args=dict(playing=True))
    if name=='Commands.Select boxes from rig selection':
        return dict(op='Controller.select_boxes',required=['references'])
    if name in ('Commands.Constrain.Points','Commands.Constrain.Points with spherical position',
                'Commands.Constrain.Delete Point Constraints'):
        return dict(op='Controller.point_constraint',required=['point','driver'],
                    args=dict(operation='remove' if '.Delete' in name else 'add',spherical='spherical' in name))
    if name=='View.AutoInterpolation_Interpolations':
        return dict(op='Unbaking.run',args=dict(mode='interpolation'))
    for kind,suffix in _CREATE.items():
        if name=='Commands.Add.'+suffix:
            return dict(op='Menu.create',args=dict(kind=kind))
    for field,values in Keyframe._MENUS.items():
        for value in values:
            for interval in (True,False):
                if name==Keyframe._section_action(field,value,interval):
                    return dict(op='Keyframe.menu_section',args=dict(field=field,value=value),
                                required=['layer_ids','first']+(['last'] if interval else []))
    if name.startswith(('Visible.','Selectable.')) and name!='Visible.Textures':
        category,component=name.split('.',1)
        return dict(op='Viewport.display',component=component,flag=category.lower(),required=['changes'])
    for key,actions in Viewport._ACTIONS.items():
        if name in actions:
            options=Viewport._SWITCHES[key][1] if key in Viewport._SWITCHES else Viewport._DOMAIN[key]
            return dict(op='Viewport.configure',args={key:options[actions.index(name)]})
    if name.startswith('View.AIstyle.') or name in ['MirrorTool.Planes.'+p for p in ('XY','XZ','YZ')]:
        return dict(op='Menu.checked',args=dict(action_id=name,value=True))
    if name=='Scripts.Animation Scripts.Reverse animation':
        return dict(op='Animation.reverse',required=['first','last'])
    return dict(op='Menu.dispatch',args=dict(action_id=name),requires_opt_in=[
        key for key,needed in [('allow_special',_risk(name)!='context'),('allow_unlisted',not listed)] if needed])


def dispatch(action_id,allow_special=False,allow_unlisted=False):
    """Dispatch once. Special and non-menu actions require explicit opt-in; use Jobs for verification."""
    if 'excluded' in _ROUTES.get(action_id,{}):
        raise ValueError('Excluded action: '+_ROUTES[action_id]['excluded'])
    row = describe(action_id)
    if type(allow_special)!=bool or type(allow_unlisted)!=bool:
        raise ValueError('Flags must be boolean')
    if row['risk']!='context' and not allow_special:
        raise ValueError('Inspect the action first: '+row['risk'])
    if not row['live'] and not allow_unlisted:
        raise ValueError('Not currently listed in the menu bar')
    if row['live'] and not all(x['enabled'] for x in row['live']):
        raise ValueError('Disabled menu item')
    if _host.dialog():
        raise RuntimeError('Resolve active dialog first')
    if action_id=='Timeline.Play':
        raise ValueError('Use Timeline.playback with a timed pause')
    if row['risk']=='legacy':
        raise ValueError('Use Unbaking.run with interpolation')
    if action_id=='Commands.Constrain.Delete Point Constraints':
        raise ValueError('Use Controller.point_constraint with an explicit point and driver')
    return _core.action(action_id)


def checked(action_id,value=None):
    """Read a checkable menu item. Set supported toggles with immediate native readback."""
    def read():
        if action_id in ('MirrorTool.Planes.XY','MirrorTool.Planes.XZ','MirrorTool.Planes.YZ'):
            from . import Pose
            plane=Pose.mirror_plane()
            axis={'XY':2,'XZ':1,'YZ':0}[action_id[-2:]]
            return abs(plane['normal'][axis])>.99999 and max(map(abs,plane['point']))<.0001
        rows = [r for r in _live() if r['id']==action_id and r['checkable']]
        if len(rows)!=1:
            raise ValueError('Expected one checkable menu item')
        return rows[0]['checked']
    before = read()
    if value is not None:
        if type(value)!=bool or not (action_id in ('View.Silhouette mode','MirrorTool.Mirror pelvis position',
                'Commands.Add.Add to new track') or action_id.startswith(('View.AIstyle.','MirrorTool.Planes.'))):
            raise ValueError('Unsupported checkable control or invalid value')
        if action_id=='MirrorTool.Planes.Set by 3 objects':
            raise ValueError('Use Pose.mirror_plane with three points')
        if action_id.startswith(('View.AIstyle.','MirrorTool.Planes.')) and not value:
            raise ValueError('Choose an alternative radio option')
        if value!=before:
            if action_id=='MirrorTool.Mirror pelvis position' and not Scene.selection():
                raise ValueError('Select the rig root point first')
            dispatch(action_id,allow_special=True)
            if read()!=value:
                raise _core.CascadeurError('Menu state not confirmed for '+action_id)
    return dict(id=action_id,before=before,checked=read())


_CREATE = {'locator':'Locator','transform':'Transform','ruler':'Ruler','joint':'Joint',
           'camera':'Camera.Camera','aim_camera':'Camera.Camera with aim',
           'view_camera':'Camera.Create camera from active viewport','custom_camera':'Camera.Custom Camera',
           'point_light':'Lights.Point Light','spot_light':'Lights.Spot Light',
           'cube':'Primitives.Cube','grounded_cube':'Primitives.Grounded Cube','sphere':'Primitives.Sphere',
           'plane':'Primitives.Plane','cylinder':'Primitives.Cylinder'}


def create(kind):
    """Create a primitive, transform, locator, ruler, joint, light or camera. Read back all new IDs."""
    if kind not in _CREATE:
        raise ValueError('Choose '+str(list(_CREATE)))
    if Scene.selection():
        raise ValueError('Clear selection before creation to prevent unintended parenting')
    ds = _core.domain_scene()
    before = set(ds.model_viewer().get_objects())
    action = 'Commands.Add.'+_CREATE[kind]
    dispatch(action,allow_special=True)
    if _core.domain_scene()!=ds:
        raise RuntimeError('Active scene changed during creation')
    viewer = ds.model_viewer()
    after = set(viewer.get_objects())
    if not before<after:
        raise _core.CascadeurError('Object creation not confirmed for '+action)
    return dict(action=action,created=[dict(id=str(i),name=viewer.get_object_name(i),
                type=viewer.get_object_type_name(i)) for i in sorted(after-before,key=str)])
