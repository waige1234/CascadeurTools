"""Typed commands for the Cascadeur 2026.2.3 menu. No arbitrary ID entry point."""
import math
import json
from contextlib import contextmanager as _contextmanager
from pathlib import Path
import sys
from . import (_core, _host, _state, Menu, Scene, Skeleton, Pose, Timeline, Keyframe,
               Animation, AutoPosing, Viewport)



def rename_batch(names):
    """Rename a mapping of explicit references to unique new names in one undoable edit."""
    if not isinstance(names,dict) or not names or any(not isinstance(n,str) or not n.strip() or
            any(ord(ch)<32 for ch in n) for n in names.values()):
        raise ValueError('Provide a mapping of object references to nonempty names')
    ids=_selection(list(names))
    ds=_core.domain_scene()
    mv=ds.model_viewer()
    occupied={mv.get_object_name(i) for i in mv.get_objects() if i not in ids}
    if len(set(names.values()))!=len(ids) or occupied.intersection(names.values()):
        raise ValueError('Object name conflict')
    before=[mv.get_object_name(i) for i in ids]
    def edit(model,update,domain):
        for i,name in zip(ids,names.values()):
            model.set_object_name(i,name)
    _core.edit('Batch rename',edit,ds,update=False)
    after=[mv.get_object_name(i) for i in ids]
    if after!=list(names.values()):
        raise _core.CascadeurError('Object names not confirmed')
    return dict(before=before,observed=after)


def namespace(references,prefix):
    """Replace a namespace, or strip it with an empty prefix, on explicit objects."""
    import re
    if not isinstance(prefix,str) or prefix and not re.fullmatch(r'[\w()\[\]]+',prefix):
        raise ValueError('Invalid namespace')
    mv=_core.domain_scene().model_viewer()
    return rename_batch({str(i):(prefix+':' if prefix else '')+mv.get_object_name(i).split(':',1)[-1]
                         for i in _selection(references)})


def euler_filter(references,enabled):
    """Set the Euler filter on global and local rotation nodes and read back all switches."""
    if type(enabled)!=bool:
        raise ValueError('Expected a boolean')
    ids=_selection(references)
    result={}
    def change(model,update,domain):
        nodes={}
        for obj in ids:
            group=update.get_object_by_id(obj).root_group()
            nodes[obj]=[n for n in (group.node_deep('Rotation'),group.node_deep('Local Rotation')) if n is not None]
            if not nodes[obj] or not all(hasattr(n,'get_apply_euler_filter') for n in nodes[obj]):
                raise ValueError('No filterable rotation')
        for obj,values in nodes.items():
            before=[n.get_apply_euler_filter() for n in values]
            for n in values:
                n.set_apply_euler_filter(enabled)
            result[str(obj)]=dict(before=before,observed=[n.get_apply_euler_filter() for n in values])
            if any(v!=enabled for v in result[str(obj)]['observed']):
                raise _core.CascadeurError('Filter setting not confirmed')
    _core.edit('Configure Euler filters',change,update=False)
    return result


def additional_parent(child,parent):
    """Add a second parent, checking both hierarchy graphs for cycles and existing links."""
    from add_function.topology_add import add_extended_hierarchy
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    target,driver=_selection([child,parent],2,2)
    def link(i,kind,attribute):
        bh=bv.get_behaviour_by_name(i,kind)
        if not bh.is_null():
            value=bv.get_behaviour_object(bh,attribute)
            if not value.is_null():
                return value
    def extra(i):
        return link(i,'ExtendedHierarchy','additional_parent')
    primary=link(target,'Basic','parent')
    if extra(target) is not None or primary is not None and primary==driver:
        raise ValueError('Existing parent link')
    seen=set()
    pending=[driver]
    while pending:
        obj=pending.pop()
        if obj==target:
            raise ValueError('Hierarchy cycle')
        if obj in seen:
            continue
        seen.add(obj)
        pending.extend(i for i in (link(obj,'Basic','parent'),extra(obj)) if i is not None)
    _core.edit('Add secondary parent',lambda m,u,d:add_extended_hierarchy(d,m,u,driver,target),ds,update=False)
    if extra(target) is None or extra(target)!=driver:
        raise _core.CascadeurError('Additional parent not confirmed')
    return dict(child=str(target),parent=str(driver))


def _write_json(path,suffix,data):
    import json
    path=Path(path).expanduser().absolute()
    if path.suffix.lower()!=suffix or not path.parent.is_dir():
        raise ValueError('Choose a new '+suffix+' file in an existing directory')
    content=json.dumps(data,ensure_ascii=True,allow_nan=False,indent=2)
    with path.open('x',encoding='utf8') as f:
        f.write(content)
    if json.loads(path.read_text(encoding='utf8'))!=data:
        raise _core.CascadeurError('Export readback mismatch')
    return dict(path=str(path),bytes=path.stat().st_size)


def save_rig(path,rig=None):
    """Save an existing rig's proto JSON to a new .rigcasc file and verify it."""
    import json
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    items=list(bv.get_behaviours('RigInfo')) if rig is None else [
        bv.get_behaviour_by_name(Skeleton.resolve(rig,ds),'RigInfo')]
    if len(items)!=1 or items[0].is_null():
        raise ValueError('Specify exactly one RigInfo')
    data=json.loads(bv.get_behaviour_string(items[0],'proto_json'))
    if not data:
        raise ValueError('Missing rig definition')
    return _write_json(path,'.rigcasc',data)


def save_tracks(path,everything=True):
    """Export the native .trackscasc hierarchy and object paths without opening a chooser."""
    from commands.custom_export.tracks_hierarchy import export_track_hierarchy as vendor
    if type(everything)!=bool:
        raise ValueError('Expected boolean everything')
    ds=_core.domain_scene()
    lv=ds.layers_viewer()
    root=lv.root_id()
    roots=list(lv.folder(root).children_ordered())
    if len(roots)!=1 or roots[0] not in lv.folders_map():
        raise ValueError('Expected a single scene folder')
    for folder in lv.folders_map().values():
        names=[lv.header(i).name for i in folder.children_ordered()]
        if len(names)!=len(set(names)):
            raise ValueError('Duplicate sibling names cannot round-trip')
    data={roots[0]:{}}
    vendor.sort_hierarchy(ds,ds.model_viewer(),ds.behaviour_viewer(),ds.data_viewer(),lv,
                          _core.csc().layers.ItemVariant,data,parent_id=roots[0],export_everything=everything)
    return _write_json(path,'.trackscasc',vendor.replace_ids_with_names(lv,data))

def _choices(function,field):
    return {v['args'][field]:k for k,v in Menu._ROUTES.items()
            if v['op']=='Actions.'+function and field in v.get('args',{})}


def _choose(function,field,key):
    choices=_choices(function,field)
    if key not in choices:
        raise ValueError('Choose '+str(list(choices)))
    return choices[key]


def _ready():
    from . import Jobs
    if _host.dialog() or Jobs.active() or Viewport.render_state()['active'] or Timeline.playback()['playing']:
        raise RuntimeError('Close dialogs and stop playback, renders and pending tasks')


def _confirmed(flag):
    if flag is not True:
        raise ValueError('Explicit confirm=True required for this operation')


def _selection(refs,minimum=1,maximum=None,writable=True):
    if refs is None or not isinstance(refs,(list,tuple,str)):
        raise ValueError('Use explicit names or UUIDs in order')
    refs=[refs] if isinstance(refs,str) else refs
    ids=Skeleton.resolve_many(refs)
    if len(ids)!=len(refs) or len(ids)<minimum or maximum is not None and len(ids)>maximum:
        raise ValueError('Invalid count or duplicate references')
    if writable:
        lv=_core.domain_scene().layers_viewer()
        if any(lv.layer(lv.layer_id_by_obj_id(i)).is_locked for i in ids):
            raise ValueError('Locked object layer')
    return ids


def _select(ids):
    _state._ordered_select(ids)
    if [r['id'] for r in Scene.selection()]!=list(map(str,ids)):
        raise _core.CascadeurError('Unexpected selection order or object filter')


def _menu(name,*,interactive=False):
    rows=[x for x in Menu._live() if x['id']==name]
    if not rows or not all(r['enabled'] for r in rows):
        raise _core.CapabilityError('Not present or disabled in this build: '+name)
    _ready()
    sent=_core.action(name)
    return dict(sent,interactive=interactive)


def _dialog(function,item,confirm):
    _confirmed(confirm)
    name=_choose(function,'item',item)
    return _menu(name,interactive=True)


def _toolbar_action(name):
    """Resolve a toolbar-only action by exact ID on the active visible control."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickWindow
    _ready()
    matches=[item for win in QGuiApplication.topLevelWindows()
             if isinstance(win,QQuickWindow) and win.isVisible()
             for item in _host._items(win.contentItem())
             if item.isVisible() and item.metaObject().indexOfProperty('actionId')>=0
             and _host._eval('actionId',item)==name]
    if len(matches)!=1 or not matches[0].isEnabled():
        raise _core.CapabilityError('No unique enabled toolbar control: '+name)
    item=matches[0]
    before=_host._eval('active',item)
    result=_core.action(name)
    return dict(result,before=before,active=_host._eval('active',item),interactive=True)


def help_page(item,confirm=False):
    """Open a named help page, attribution, license dialog or external website after explicit opt-in."""
    return _dialog('help_page',item,confirm)


def application(item,confirm=False,*,first=None,last=None,layer_ids=None):
    """Open application tools. The motion_generation alias requires explicit tracks and boundaries."""
    if item=='motion_generation':
        return motion_generation(first,last,layer_ids,confirm=confirm)
    if any(x is not None for x in (first,last,layer_ids)):
        raise ValueError('Only motion_generation takes a frame interval and tracks')
    if item in ('invert_hotkeys','mocap'):
        _confirmed(confirm)
        return _toolbar_action(_choose('application','item',item))
    return _dialog('application',item,confirm)


def service(item,confirm=False):
    """Start or stop a named integration. Never disconnect the active MCP from inside itself."""
    if item in ('start_mcp','stop_mcp') and any('script_server.server' in k for k in sys.modules):
        raise RuntimeError('Manage the active MCP from Cascadeur Scripts')
    result=_dialog('service',item,confirm)
    if item=='live_link':
        # This command only starts a source. Its unchecked menu item is not a disconnect signal.
        return dict(result,activation_only=True,connection_verified=False,dialog=_host.dialog())
    return result


def live_link_preflight(first,last):
    """Inspect a single local skeleton and its endpoint motion without opening a connection."""
    Timeline._range(first,last)
    _ready()
    ds=_core.domain_scene()
    Pose._frame(last,ds)
    rows=[r for r in Skeleton.hierarchy(scene=ds)['objects'] if 'Joint' in r['behaviours']]
    by_id={r['id']:r['name'] for r in rows}
    if not rows or len(set(by_id.values()))!=len(rows):
        raise ValueError('Expected a skeleton with unique joint names')
    parents={r['name']:by_id.get(r['parent']) for r in rows}
    roots=[k for k,v in parents.items() if v is None]
    if len(roots)!=1:
        raise ValueError('Expected exactly one skeleton root')
    changed=[]
    for obj,name in by_id.items():
        a,z=[Pose.get_transform(obj,frame=f,space='local',scene=ds) for f in (first,last)]
        if not all(k in row and all(map(math.isfinite,row[k]))
                   for row in (a,z) for k in ('position','rotation','scale')):
            raise ValueError('Missing or nonfinite local transform on '+name)
        if (math.dist(a['position'],z['position'])>1e-4 or math.dist(a['scale'],z['scale'])>1e-5
                or min(math.dist(a['rotation'],[s*x for x in z['rotation']]) for s in (-1,1))>1e-5):
            changed.append(name)
    sources=[r for r in Menu._live() if r['id']=='View.Live Link (Start UE connection)']
    return dict(root=roots[0],joints=len(rows),parents=parents,first=first,last=last,
                changed=changed,source_enabled=len(sources)==1 and sources[0]['enabled'],
                connection_verified=False,scope='local_skeleton')


def file_dialog(item,confirm=False,*,reference=None,path=None):
    """Open a chooser, or use an explicit path for bone JSON or a mesh image. save_version writes immediately."""
    if item=='import_bone_ids' and path is not None and reference is None:
        return Skeleton.import_bone_ids(path,confirm=confirm)
    if reference is not None or path is not None:
        if item not in ('bind_images','bind_texture') or reference is None or path is None:
            raise ValueError('Supply reference and local path together for image binding only')
        return bind_image(reference,path,confirm=confirm)
    if item=='save_version':
        _confirmed(confirm)
        before=Scene.current()['path']
        if not before:
            raise ValueError('Save the scene to a known location first')
        result=_dialog('file_dialog',item,confirm)
        path=Scene.current()['path']
        return dict(result,before=before,path=path,changed=bool(path and before!=path))
    if item=='roblox':
        _confirmed(confirm)
        from common import selection_operations, behavior_operations
        ds=_core.domain_scene()
        bv,dv=ds.behaviour_viewer(),ds.data_viewer()
        controls={'Center of Mass','Point','Box','Rigid Body','Limb Direction'}
        if (not any(behavior_operations.get_type_selectable(bv,dv,obj) in controls
                    for obj in selection_operations.selected_obj_ids(ds))
                or len(selection_operations.get_rig_info(ds))!=1):
            raise ValueError('Select a controller from exactly one character rig for Roblox export')
    return _dialog('file_dialog',item,confirm)


def open_settings(item,confirm=False):
    """Request a settings, hotkey or rigging window without changing preferences."""
    if item=='rigging':
        _confirmed(confirm)
        _ready()
        if _host._component('RiggingTool','true',optional=True):
            return dict(status='visible',interactive=True,already_open=True)
        if not _core.domain_scene().behaviour_viewer().get_behaviours('AnimationInfo'):
            raise ValueError('Enter rig mode explicitly with Rigging.enter() first')
    return _dialog('open_settings',item,confirm)


def _mesh_binding(ds,obj):
    viewer=ds.behaviour_viewer()
    mesh=viewer.get_behaviour_by_name(obj,'MeshObject')
    if mesh.is_null():
        raise ValueError('Select a mesh object by UUID')
    link=viewer.get_behaviour_reference(mesh,'textures')
    if not link.is_null() and (viewer.get_behaviour_name(link)!='TextureContainer'
                              or viewer.get_behaviour_owner(link)!=obj):
        raise _core.CapabilityError('Expected a mesh-owned texture container')
    return mesh,link


def image_binding(reference):
    """Inspect mesh image paths and the per-mesh Always Show Textures flag."""
    ds=_core.domain_scene()
    obj=Skeleton.resolve(reference,ds)
    _,link=_mesh_binding(ds,obj)
    bv=ds.behaviour_viewer()
    paths=[]
    first=None
    if not link.is_null():
        paths=[str(Pose._read_value(ds,i,0)) for i in bv.get_behaviour_data_range(link,'texture_paths')]
        first=Pose._read_value(ds,bv.get_behaviour_data(link,'start_frame'),0)
    return dict(object=str(obj),container=None if link.is_null() else str(link),
                paths=paths,start_frame=first,always_show=Pose.read_data(obj,'MeshObject','always_show_textures'))


def bind_image(reference,path,*,confirm=False):
    """Attach a single local image to an unbound mesh at frame zero. Existing materials are untouched."""
    _confirmed(confirm)
    _ready()
    if not isinstance(path,(str,Path)) or str(path).replace('\\','/').startswith('//'):
        raise ValueError('Provide a local image file')
    src=Path(path).resolve(strict=True)
    if not src.is_file() or src.suffix.lower() not in ('.png','.jpg','.jpeg','.bmp','.tga'):
        raise ValueError('Expected a supported image file')
    from PySide6.QtGui import QImageReader
    if QImageReader(str(src)).read().isNull():
        raise ValueError('Image cannot be decoded')
    obj,=_selection([reference],1,1)
    ds=_core.domain_scene()
    mesh,link=_mesh_binding(ds,obj)
    if not link.is_null() or _has(ds.behaviour_viewer(),obj,'TextureContainer'):
        raise ValueError('Mesh already has an image binding')
    mode=_core.csc().model.DataMode.Static
    def change(model,update,domain):
        be,de=model.behaviour_editor(),model.data_editor()
        container=be.add_behaviour(obj,'TextureContainer')
        start=de.add_data(obj,'Start frame',mode,0).id
        image=de.add_data(obj,'texture 0',mode,src.as_posix()).id
        if (be.set_behaviour_data(container,'start_frame',start) is False
                or be.set_behaviour_data_to_range(container,'texture_paths',[image]) is False
                or be.set_behaviour_reference(mesh,'textures',container) is False):
            raise RuntimeError('Rejected texture binding')
    _core.edit('Bind mesh image',change,ds,update=False)
    result=image_binding(obj)
    if result['paths']!=[src.as_posix()] or result['start_frame']!=0:
        raise _core.CascadeurError('Image binding readback failed')
    return dict(result,status='verified',scope='mesh_image',native_menu=False)


def media(item,references,confirm=False):
    """Unlink mesh images with readback, or select explicit subjects for interactive media operations."""
    _confirmed(confirm)
    name=_choose('media','item',item)
    ids=_selection(references)
    if item in ('unbind_images','unbind_texture'):
        before=[image_binding(i) for i in ids]
        if any(not row['container'] for row in before):
            raise ValueError('Each mesh must have an image binding')
        _ready()
        _select(ids)
        _menu('View.Unbind images')
        after=[image_binding(i) for i in ids]
        if any(row['container'] for row in after):
            raise _core.CascadeurError('Mesh still has a texture container')
        return dict(status='verified',scope='mesh_image',before=before,after=after,
                    action='View.Unbind images')
    if item=='in_place':
        bv=_core.domain_scene().behaviour_viewer()
        if not all(_has(bv,i,'Joint') for i in ids):
            raise ValueError('Select joints for in-place export')
        _span()
    _ready()
    _select(ids)
    return _menu(name,interactive=True)


def video(folder,first,last,width=1280,height=720,samples=1,fps=30):
    """External Python only. Export frames and verified MP4 without native playback."""
    if 'csc' in sys.modules:
        raise RuntimeError('Run Actions.video from external Python, never the host')
    from . import Bridge
    return Bridge.render_range(folder,first,last,width,height,samples,True,fps)


def export_path():
    """Read the installed quick-export preference without invoking export or changing defaults."""
    path=Path.cwd()/'export_path.txt'
    return dict(configured=path.is_file(),path=path.read_text().strip() if path.is_file() else None)


def tab(direction):
    """Activate the next or previous tab with wraparound and verify the active index."""
    if direction not in ('next','previous'):
        raise ValueError('Expected next or previous')
    _ready()
    tabs=Scene.list_scenes()
    if any(ds==_core.domain_scene() for _,ds in Scene._pending_imports):
        raise RuntimeError('Let Cascadeur idle after loading before switching tabs')
    index=next(t['index'] for t in tabs if t['active'])
    target=(index+(1 if direction=='next' else -1))%len(tabs)
    if target!=index:
        Scene.activate(target)
    active=next(t for t in Scene.list_scenes() if t['active'])
    if active['index']!=target:
        raise _core.CascadeurError('Tab not confirmed')
    return active


def select_id(reference):
    """Select an object by unique name or UUID and verify the selected ID."""
    _select(_selection(reference,1,1,False))
    return Scene.selection()[0]


def mesh_summary():
    """Count mesh vertices, triangles and quads including unskinned props."""
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    data=[]
    for bh in bv.get_behaviours('MeshObject'):
        asset=ds.assets_manager().at(bv.get_behaviour_asset(bh,'mesh'))
        obj=bv.get_behaviour_owner(bh)
        n=asset.vertices_in_polygon()
        indices=len(asset.vertices())
        data.append(dict(id=str(obj),name=ds.model_viewer().get_object_name(obj),
                         vertices=len(asset.positions()),triangles=indices//3 if n==3 else 0,
                         quads=indices//4 if n==4 else 0))
    return dict(meshes=data,**{k:sum(r[k] for r in data) for k in ('vertices','triangles','quads')})


def projection(mode):
    """Set PERSPECTIVE or ISOMETRIC on the active viewport with native readback."""
    if mode not in ('PERSPECTIVE','ISOMETRIC'):
        raise ValueError('Expected PERSPECTIVE or ISOMETRIC')
    Scene.set_camera(camera_type=mode)
    observed=Scene._viewport(None,None).domain_viewport().camera_struct().type.name
    if observed!=mode:
        raise _core.CascadeurError('Projection not confirmed')
    return observed


def viewport_mode(mode):
    """Set a named native viewport mode and check it on the active view."""
    Scene.set_viewport_mode(mode)
    actual=Scene._viewport(None,None).domain_viewport().mode_visualizers().name
    if actual!=mode:
        raise _core.CascadeurError('Viewport mode not confirmed')
    return actual


def mode_group(group):
    """Switch edit, extra, node or view/edit group and report actual mode transition."""
    action=_choose('mode_group','group',group)
    def read():
        return Scene._viewport(None,None).domain_viewport().mode_visualizers().name
    before=read()
    _menu(action)
    after=read()
    return dict(before=before,observed=after,status='changed' if before!=after else 'unchanged')


def mode(name,value):
    """Set coordinates, edit scope or pivot explicitly via the active toolbar."""
    if name not in ('coordinates','edit','pivot'):
        raise ValueError('Expected coordinates, edit or pivot')
    return Viewport.configure(**{name:value})


def center(references):
    """Fit the active camera to explicit object positions."""
    ids=_selection(references,writable=False)
    return Scene.frame_points([Pose.get_transform(i)['position'] for i in ids])


def panel(panel,visible=None):
    """Read or change one checkable workspace pane, preserving an already matching state."""
    key='Window.Tween machine' if panel=='tween' else _choose('panel','panel',panel)
    if visible is not None and type(visible)!=bool:
        raise ValueError('Expected boolean visible')
    before=Menu.checked(key)['checked']
    if visible is not None and visible!=before:
        _menu(key)
    after=Menu.checked(key)['checked']
    return dict(panel=panel,before=before,visible=after,
                status='observed' if visible is None or after==visible else 'pending')


_FLAGS={
    'outline':('GhostTool','isOutlined'),
    'ghost_keys':('GhostTool','isKeysModeSelection'),
    'relative':('ToolBarManipulators','isRelativeToPivot'),
    'tail_enabled':('ToolBarManipulators','isTailModeEnabled'),
    'fix_interval':('ToolBarManipulators','domainState.isFixingOnChangeInterval'),
    'trajectory_keys':('TrajectoryTool','isOnlyKeyFrames')}


def display_flag(option,value=None):
    """Read or set ghost, manipulator, fixation and trajectory switches with QML readback."""
    action=_choose('display_flag','option',option)
    component,prop=_FLAGS[option]
    def read():
        return _host._component(component,'toolManager.'+prop)
    before=read()
    if type(before)!=bool or value is not None and type(value)!=bool:
        raise ValueError('Expected boolean flag')
    if value is not None and before!=value:
        _core.action(action)
        if read()!=value:
            raise _core.CascadeurError('Switch did not change: '+option)
    return dict(option=option,before=before,value=read())


def interval_curve(value=None):
    """Read or set the three native interval edit curve modes by index."""
    prefix='viewModel.currentSceneView.toolbarManager.domainState.'
    before=_host._eval(prefix+'intervalEditCurve')
    if value is not None:
        if type(value)!=int or value not in range(3) or before not in range(3):
            raise ValueError('Use curve index 0, 1 or 2')
        for _ in range((value-before)%3):
            _host._eval(prefix+'changeIntervalEditCurve()')
    observed=_host._eval(prefix+'intervalEditCurve')
    if value is not None and observed!=value:
        raise _core.CascadeurError('Curve update not confirmed')
    return dict(before=before,value=observed)


def trajectory_view(mode=None):
    """Choose translate, rotate or direction display for active trajectory editing."""
    options=['translate','rotate','direction']
    def read():
        return options[_host._component('TrajectoryTool','toolManager.trajectoryViewMode')]
    before=read()
    if mode is not None and mode!=before:
        action=_choose('trajectory_view','mode',mode)
        if not Viewport.controls()['trajectory_edit']:
            raise ValueError('Enable trajectory editing first')
        _core.action(action)
        if read()!=mode:
            raise _core.CascadeurError('Trajectory display not confirmed')
    return dict(before=before,mode=read())


def _setting(key,value):
    def read():
        return json.loads(_host._eval(_state._SCAN))[0][key]
    old=read()
    if type(value)!=type(old) or not _state._unit(key,value,False):
        raise ValueError('Invalid setting for '+key)
    if value!=old:
        if not _state._unit(key,value,True) or read()!=value:
            raise _core.CascadeurError('Setting readback failed: '+key)
    return dict(before=old,value=read(),key=key)


def trajectory_axis(mode,enabled=None):
    """Set a fixed plane, rotated axis, display reference or hierarchy through typed settings."""
    _choose('trajectory_axis','mode',mode)
    if mode=='hierarchy':
        if type(enabled)!=bool:
            raise ValueError('Specify hierarchy enabled')
        return _setting('Trajectory/Rotate hierarchy#3:0',enabled)
    if enabled is not None:
        raise ValueError('Only hierarchy takes enabled')
    options={'Trajectory/#0:0':['translated','global','local'],
             'Trajectory/Rotated axis#1:0':['x_rotated','y_rotated','z_rotated'],
             'Trajectory/Rotation plane#2:0':['free','x_plane','y_plane','z_plane']}
    for key,values in options.items():
        if mode in values:
            return _setting(key,values.index(mode))
    raise ValueError('Unknown trajectory setting')


def composition(visible):
    """Set composition guide visibility on the current scene and verify it."""
    return _setting('Composition/Visible#0:0',visible)


def _position_channels(rows,position):
    """Accept a single unambiguous position triplet with matching world coordinates."""
    candidates=[]
    for label in ('global_position','Position'):
        names=[axis+' '+label for axis in 'XYZ']
        matches=[[v for name,v in rows if name==k] for k in names]
        if not any(matches):
            continue
        if any(len(values)!=1 for values in matches):
            raise _core.CapabilityError('Incomplete or duplicate position channels')
        if len(position)==3 and all(type(v[0]) in (float,int) and math.isfinite(v[0])
                and math.isclose(x,v[0],rel_tol=1e-6,abs_tol=1e-5) for x,v in zip(position,matches)):
            candidates.append(names)
    if len(candidates)!=1:
        raise _core.CapabilityError('Cannot identify a unique global position triplet at this key')
    return candidates[0]


def _position_graph(obj,frame):
    expected=Pose.get_transform(obj,frame=frame,space='global')
    code="""(function(f){
        let m=viewModel.currentSceneView.graphModel,root=m.index(0,0),rows=[];
        function visit(p){
            for(let n=0;n<m.rowCount(p);n++){
                let q=m.index(n,0,p);
                if(m.rowCount(q)){visit(q);continue;}
                let label=m.data(q,256);
                if(m.data(q,257)===3 && /^[XYZ] (global_position|Position)$/.test(label)){
                    let cell=m.index(n,f,p);
                    if(!cell.valid)throw Error('Invalid position index');
                    rows.push([label,m.data(cell,260)]);
                }
            }
        }
        if(m.rowCount()!==1)throw Error('Wait for a single graph object');
        visit(root);
        return JSON.stringify([m.data(root,256),rows]);
    })(FRAME)"""
    name,rows=json.loads(_host._eval(code.replace('FRAME',str(frame))))
    if name!=expected['name'] or not expected.get('position'):
        raise _core.CapabilityError('Graph selection does not match the requested transform')
    return _position_channels(rows,expected['position'])


def trajectory_tangents(references,*,current_key=False):
    """Reset the selected object's XYZ global position graph velocities at the current key only."""
    if current_key is not True:
        raise _core.CapabilityError('Native tangent selection is unavailable. Pass current_key=True only for XYZ position at the current key')
    ids=_selection(references,1,1)
    _ready()
    if not Viewport.controls()['trajectory_edit']:
        raise ValueError('Enable trajectory editing')
    _select(ids)
    frame=Timeline.current_frame()
    channels=_position_graph(ids[0],frame)
    result=Keyframe.graph_tangents(frame,frame,True,channels)
    return dict(result,frame=frame,scope='current_key_global_position',native_menu=False)


def manipulator(command):
    """Set a manipulator axis, adjust radius/sensitivity or nudge selected controls."""
    key=_choose('manipulator','command',command)
    ids=_selection([r['id'] for r in Scene.selection()])
    if command.startswith('sensitivity_'):
        field={'translate':'Translator sensitivity#2:0','rotate':'Rotator sensitivity#4:0',
               'scale':'Scaler sensitivity#5:0'}.get(Viewport.controls()['manipulator'])
        if not field:
            raise ValueError('Select a transform manipulator first')
        keyname='Manipulators/'+field
        def read():
            return json.loads(_host._eval(_state._SCAN))[0][keyname]
        before=read()
        _core.action(key)
        return dict(key=keyname,before=before,value=read())
    if command not in ('down','up','left','right'):
        return _core.action(key)
    if Viewport.controls()['manipulator']!='translate':
        raise ValueError('Use the translate manipulator')
    def snapshot():
        return [Pose.get_transform(i)['position'] for i in ids]
    before=snapshot()
    _menu(key)
    after=snapshot()
    return dict(command=command,delta=[math.dist(x,y) for x,y in zip(before,after)])


def camera_tool(command,camera=None,value=None,*,reference=None):
    """Control camera alignment, FOV or textures. A mesh reference sets its Always Show Textures flag."""
    key=_choose('camera_tool','command',command)
    if reference is not None:
        if command!='textures' or camera is not None or type(value)!=bool:
            raise ValueError('Use a mesh reference and boolean value for textures')
        _ready()
        obj,=_selection([reference],1,1)
        row=image_binding(obj)
        if not row['paths']:
            raise ValueError('Bind a mesh image first')
        if row['always_show']!=value:
            Pose.write_data(obj,'MeshObject','always_show_textures',value)
        if image_binding(obj)['always_show'] is not value:
            raise _core.CascadeurError('Texture override readback failed')
        return dict(object=str(obj),before=row['always_show'],value=value,scope='mesh_always_show',
                    native_menu=False)
    if camera is not None and command!='align' or value is not None and command!='align_lock':
        raise ValueError('Unexpected camera or lock value')
    if command=='textures':
        flag=Viewport.components()['Textures']['visible']
        if type(flag)!=bool:
            raise _core.CapabilityError('No texture visibility binding in the active viewport mode')
        return Viewport.display({'Textures':{'visible':not flag}})
    if command=='align':
        if not isinstance(camera,str) or not camera:
            raise ValueError('Supply a scene camera or use Scene.reset_camera()')
        result=Scene.activate_camera(camera)
        if not any(i['id']==result['id'] and i['active'] for i in Scene.cameras()):
            raise _core.CascadeurError('Camera alignment not confirmed')
        return dict(result,active=True)
    if command=='align_lock':
        if type(value)!=bool or not any(i['active'] for i in Scene.cameras()):
            raise ValueError('Activate a scene camera first and provide a boolean')
        if Viewport.controls()['align_lock']!=value:
            _core.action(key)
        if Viewport.controls()['align_lock']!=value:
            raise _core.CascadeurError('Camera lock not confirmed')
        return dict(locked=value)
    if 'fov' in command and (Scene._viewport(None,None).domain_viewport().camera_struct().type.name!='PERSPECTIVE'
                             or any(i['active'] for i in Scene.cameras())):
        raise ValueError('Use a free perspective view')
    return _core.action(key)


def grid(value=None):
    """Read the indicator or send an explicit 'toggle' in axis-aligned isometric view."""
    indicator=_host._component('ToolBarIsometric','children[0].active')
    if value is None:
        return dict(value=None,indicator=indicator,verified=False)
    if value!='toggle':
        raise _core.CapabilityError("Grid indicator is unreliable. Use 'toggle' and compare the viewport")
    _ready()
    camera=Scene._viewport(None,None).domain_viewport().camera_struct()
    axes=sorted(abs(float(a)-float(b)) for a,b in zip(camera.position,camera.target))
    if camera.type.name!='ISOMETRIC' or not axes[-1] or axes[-2]>axes[-1]*.0001:
        raise ValueError('Use an axis-aligned isometric view first')
    return dict(_core.action('View.Isometric Grid'),indicator=indicator,verified=False)


def lock_current(references,locked,insert_keys=False):
    """Set AutoPosing lock on the current frame without inheriting an interval selection."""
    f=Timeline.current_frame()
    return AutoPosing.set_locked(references,locked,f,f,insert_keys)


def navigate(destination,layer_ids=None):
    """Navigate frame-by-frame within data bounds or find a key on named tracks."""
    if destination in ('previous_key','next_key'):
        return Timeline.jump_key(destination.split('_')[0],layer_ids)
    state=Timeline.info()
    frame=state['frame']
    last=state['frame_count']-1
    options={'first':0,'last':last,'previous':max(0,frame-1),'next':min(last,frame+1)}
    if destination not in options or layer_ids is not None:
        raise ValueError('Specify first, last, previous, next or a key direction')
    Timeline.set_frame(options[destination])
    actual=Timeline.current_frame()
    if actual!=options[destination]:
        raise _core.CascadeurError('Frame navigation not confirmed')
    return dict(before=frame,frame=actual)


def _span():
    state=Timeline.selection()
    frames=sorted(state['frames'])
    if not frames or frames!=list(range(frames[0],frames[-1]+1)) or not state['layer_ids']:
        raise ValueError('Select a contiguous interval')
    cells=_state._cells()
    if any(sorted(row)!=frames for row in cells.values()):
        raise ValueError('Non-rectangular timeline selection')
    return frames[0],frames[-1],state['layer_ids']


def selection_edge(edge,steps=1):
    """Expand or contract one edge of a rectangular track selection, retaining its layers."""
    left,right,ids=_span()
    if type(steps)!=int or steps<1:
        raise ValueError('Choose positive integer steps')
    if edge=='expand_left':
        left-=steps
    elif edge=='expand_right':
        right+=steps
    elif edge=='narrow_left':
        left+=steps
    elif edge=='narrow_right':
        right-=steps
    else:
        raise ValueError('Expected expand_left/right or narrow_left/right')
    return Timeline.select_exact(left,right,ids)


def range_from_selection():
    """Set playback and visible bounds from a nonempty rectangular timeline selection."""
    left,right,_=_span()
    return Timeline.set_range(left,right)


def all_tracks(first,last):
    """Select a specified inclusive range across all tracks and verify the selection."""
    return Timeline.select(first,last)


def scroll_limit(direction):
    """Step the native scrollbar maximum and report both playback and visible ranges."""
    action=_choose('scroll_limit','direction',direction)
    before=Timeline.info()
    if direction=='decrease' and before['visible_first']>=before['visible_last']:
        raise ValueError('Cannot shrink a single frame')
    _menu(action)
    after=Timeline.info()
    if (after['visible_last']-before['visible_last'])*(1 if direction=='increase' else -1)<=0:
        raise _core.CascadeurError('Scrollbar limit not confirmed')
    return dict(before=before,observed=after)


def move_track(layer,direction):
    """Move a track one sibling up or down without changing its parent."""
    if direction not in ('up','down'):
        raise ValueError('Expected up or down')
    ds=_core.domain_scene()
    item,=Timeline._layer_ids([layer],ds,writable=True)
    lv=ds.layers_viewer()
    parent=lv.layer(item).header.parent
    order=list(lv.folder(parent).children_ordered())
    dest=order.index(item)+(1 if direction=='down' else -1)
    if not 0<=dest<len(order):
        raise ValueError('Track is at folder boundary')
    return Timeline.move_item(str(item),str(parent),dest)


def assign_track(references,layer):
    """Move explicit unlocked objects to a track and verify every membership."""
    ds=_core.domain_scene()
    ids=_selection(references)
    target,=Timeline._layer_ids([layer],ds,writable=True)
    lv=ds.layers_viewer()
    changed=[i for i in ids if lv.layer_id_by_obj_id(i)!=target]
    if changed:
        _core.edit('Assign objects to track',lambda m,u,s:m.move_obj_ids_in_layers(changed,target),ds)
    if any(lv.layer_id_by_obj_id(i)!=target for i in ids):
        raise _core.CascadeurError('Track membership mismatch')
    return dict(layer=str(target),moved=list(map(str,changed)))


def insert_frames(after,count,layer_ids):
    """Insert time after one frame. Each native tick is checked and separately undoable."""
    if layer_ids is None or type(count)!=int or not 1<=count<=1000:
        raise ValueError('Specify tracks and 1..1000 frames')
    ids=Animation._tracks(after,after,layer_ids,False)
    previous=Animation._layout(ids)
    if any(not any(f>after for f in row) for row in previous.values()):
        raise ValueError('Use Timeline.extend at the end of a track')
    if any(Animation.cycles(after,Timeline.info()['frame_count']-1,ids).values()):
        raise ValueError('Cannot shift active cycles')
    _ready()
    Timeline.set_frame(after)
    Timeline.select_exact(after,after,ids)
    for n in range(count):
        if Timeline.current_frame()!=after or set(Timeline.selection()['layer_ids'])!=set(map(str,ids)):
            raise RuntimeError('Insertion context changed after '+str(n)+' frames')
        _core.action('Timeline.Add frame(s)')
        expected={i:[f+n+1 if f>after else f for f in frames] for i,frames in previous.items()}
        Animation._verify_layout(ids,expected)
    return dict(after=after,inserted=count,tracks=len(ids))


def add_keys(scope,first,last=None,layer_ids=None):
    """Safe add-only variants of frame, interval and all-track key toggles."""
    if scope not in ('frame','range','all') or (scope=='all')!=(layer_ids is None) or (
            (scope=='range')!=(last is not None)):
        raise ValueError('Use explicit tracks except for all, and last only with range')
    end=first if last is None else last
    if scope=='all':
        layer_ids=[i['id'] for i in Timeline.layers() if i['kind']=='layer']
    ids=Animation._tracks(first,end,layer_ids,False)
    keys=Animation._layout(ids)
    frames=range(first,end+1)
    if all(set(frames)<=set(row) for row in keys.values()):
        return dict(inserted=0)
    Keyframe.insert(list(frames),ids)
    target={i:sorted(set(row)|set(frames)) for i,row in keys.items()}
    Animation._verify_layout(ids,target)
    return dict(inserted=sum(len(target[i])-len(row) for i,row in keys.items()))


def metadata(field,value,first,layer_ids,last=None):
    """Explicitly edit IK/FK, fixation, interpolation or label on existing keys in range."""
    if field not in ('key_ik_fk','interval_ik_fk','key_fixation','interval_fixation','interpolation','label'):
        raise ValueError('Unsupported key metadata')
    if layer_ids is None:
        raise ValueError('Select explicit tracks')
    return Keyframe.edit_sections(first,first if last is None else last,{field:value},layer_ids)


def timeline_tool(tool,layer_ids,first,last):
    """Run an iterative pose pass or request stretching mode for exact unlocked tracks."""
    key=_choose('timeline_tool','tool',tool)
    if layer_ids is None or tool=='solve_frame' and first!=last:
        raise ValueError('Provide tracks and an appropriate interval')
    ids=Animation._tracks(first,last,layer_ids,False)
    if tool=='stretch':
        if first==last:
            raise ValueError('Select a nonempty stretch interval')
        if any(Animation.cycles(first,last,ids).values()):
            raise _core.CapabilityError('Do not mix stretching and cycles in the same interval')
    _ready()
    if tool!='stretch':
        _core._check_action(key)
    Timeline.set_frame(first)
    Timeline.select_exact(first,last,ids)
    if tool=='stretch':
        return _menu(key)
    from . import Jobs, AutoPhysics
    offset=Jobs._log().stat().st_size
    result=_menu(key)
    token=b'Command: Iterative process' if tool=='solve_frame' else b'Command: Interval iterative process'
    return dict(result,command_logged=AutoPhysics._log_has(offset,token))


def cycle_dialog(item,first,last,layer_ids,confirm=False):
    """Request cycle resizing. Inactive-frame edits are quarantined on this build."""
    _confirmed(confirm)
    name=_choose('cycle_dialog','item',item)
    if item=='inactive':
        raise _core.CapabilityError('Inactive cycle edits can remove keys. Host exited during cleanup')
    ids=Animation._tracks(first,last,layer_ids,False)
    if not all(Animation.cycles(first,last,ids).values()):
        raise ValueError('Each track needs an intersecting cycle')
    Timeline.select_exact(first,last,ids)
    return _toolbar_action(name)


def inbetween(first,last,layer_ids):
    """Run native inbetweening on a keyed track range. Inspect the motion after the host returns."""
    ids=Animation._tracks(first,last,layer_ids)
    if first==last or layer_ids is None:
        raise ValueError('Specify multiple frames and explicit tracks')
    _ready()
    Timeline.select_exact(first,last,ids)
    return _menu('View.Inbetweening_Run')


def _generation_result(before,after,first,last):
    if not before or before.keys()!=after.keys():
        raise _core.CascadeurError('Character point set changed during generation')
    deltas=[max(math.dist(before[obj][i],after[obj][i]) for obj in before)
            for i in range(last-first+1)]
    changed=[first+i for i,d in enumerate(deltas) if d>1e-3]
    return dict(points=len(before),changed_frames=changed,maximum=max(deltas),
                first_delta=deltas[0],last_delta=deltas[-1])


def motion_tracks():
    """List writable motion generation track IDs for the single completed character, excluding props."""
    from . import AutoPhysics
    _ready()
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    if len(bv.get_behaviours('RigInfo'))!=1 or bv.get_behaviours('AnimationInfo') or AutoPhysics.enabled():
        raise ValueError('Use one completed character with physics preview off')
    return sorted(map(str,AutoPhysics._motion_tracks(ds,AutoPhysics._center(ds,None))))


def motion_generation(first,last,layer_ids,confirm=False):
    """Generate motion on a full character range, including boundary poses. May replace existing animation."""
    from . import AutoPhysics, Jobs
    _confirmed(confirm)
    Timeline._range(first,last)
    if first==last or not layer_ids:
        raise ValueError('Choose multiple frames and all explicit character tracks')
    required=motion_tracks()
    ds=_core.domain_scene()
    ids=Animation._tracks(first,last,layer_ids)
    if set(map(str,ids))!=set(required):
        raise ValueError('Specify the complete character track set without unrelated tracks')
    if any(Animation.cycles(first,last,ids).values()):
        raise ValueError('Do not generate across a cycle')
    frames=range(first,last+1)
    before=Jobs._capture(ds,frames)
    keys=Animation._layout(ids)
    Timeline.select_exact(first,last,ids)
    offset=Jobs._log().stat().st_size
    sent=_toolbar_action(Menu._ROUTES['View.MotionGeneration_Run']['native_action'])
    if _host.dialog():
        return dict(sent,verified=False,dialog=_host.dialog())
    observed=_generation_result(before,Jobs._capture(ds,frames),first,last)
    logged=AutoPhysics._log_has(offset,b'Root motion: done')
    verified=bool(logged and observed['changed_frames'])
    return dict(sent,**observed,first=first,last=last,tracks=len(ids),verified=verified,
                status='verified' if verified else 'unconfirmed',command_logged=logged,
                layout_unchanged=keys==Animation._layout(ids))


def clipboard(operation,confirm=False):
    """Copy or paste selected controls, intervals, timeline data or hierarchy in the application clipboard."""
    _confirmed(confirm)
    name=_choose('clipboard','operation',operation)
    if operation in ('copy','copy_object','paste_into','copy_interval') and not Scene.selection():
        raise ValueError('Select the clipboard subjects')
    if 'interval' in operation or 'timeline' in operation or 'tracks' in operation or operation=='paste_into':
        first,last,layers=_span()
        if operation.startswith('paste'):
            Animation._tracks(first,last,layers,False)
    before=Scene.info()
    result=_menu(name)
    return dict(result,object_delta=Scene.info()['object_count']-before['object_count'])


def visibility(operation,references=None):
    """Hide explicit subjects, isolate them or restore visibility via native view commands."""
    action=_choose('visibility','operation',operation)
    ds=_core.domain_scene()
    def visible():
        groups=_core.csc().domain.get_all_visible_ids_by_proc(
            ds,set(ds.model_viewer().get_objects()),ds.get_current_frame())
        return set().union(*groups)
    before=visible()
    if operation=='show_all':
        if references is not None:
            raise ValueError('Show all does not take subjects')
    else:
        ids=_selection(references,writable=False)
        _ready()
        _select(ids)
    sent=_menu(action)
    after=visible()
    return dict(sent,before=len(before),visible=len(after),hidden=len(before-after),shown=len(after-before))


def priority(value):
    """Set the current frame's priority channel on a single character and verify it."""
    from . import AutoPhysics
    if type(value)!=bool or AutoPhysics.enabled():
        raise ValueError('Stop physics preview and specify a boolean')
    f=Timeline.current_frame()
    return AutoPhysics.configure_frames({'priority_frame':value},f,f)


def total_mass(references,total):
    """Scale a selection of rigid bodies proportionally in one undoable transaction."""
    if type(total) not in (int,float) or not math.isfinite(total) or total<=0:
        raise ValueError('Expected finite positive total mass')
    ds=_core.domain_scene()
    ids=_selection(references)
    fields=[Pose._data_id(ds,obj,'RigidBody','mass') for obj in ids]
    if len(set(fields))!=len(ids) or not all(Pose._is_static(ds,d) for d in fields):
        raise ValueError('Expected separate static rigid body masses')
    def read():
        return [float(Pose._read_value(ds,d,0)) for d in fields]
    before=read()
    if not all(math.isfinite(v) and v>0 for v in before):
        raise ValueError('Nonpositive mass')
    scaled=[total*(v/sum(before)) for v in before]
    if not all(1.18e-38<=v<=3.40282346e38 for v in scaled):
        raise ValueError('Mass outside float32 range')
    def edit(model,update,su):
        for key,value in zip(fields,scaled):
            model.data_editor().set_data_value(key,value)
        su.run_update(set(fields),ds.get_current_frame())
    _core.edit('Scale total mass',edit,ds)
    after=read()
    if not all(math.isclose(x,y,rel_tol=1e-5) for x,y in zip(scaled,after)):
        raise _core.CascadeurError('Mass readback failed')
    return dict(before=before,observed=after,total=sum(after))


def _has(bv,obj,kind):
    return not bv.get_behaviour_by_name(obj,kind).is_null()


def _owners(bv,kind):
    return {bv.get_behaviour_owner(i) for i in bv.get_behaviours(kind)}


def collider(shape,references):
    """Add box, capsule or kinematic mesh collision data. Does not run a collision solver."""
    key=_choose('collider','shape',shape)
    ids=_selection(references)
    bv=_core.domain_scene().behaviour_viewer()
    kind={'box':'BoxCollision','capsule':'CapsuleCollision','kinematic':'KinematicMeshCollision'}[shape]
    for i in ids:
        if _has(bv,i,kind) or not _has(bv,i,'MeshObject' if shape=='kinematic' else 'Transform'):
            raise ValueError('Expected compatible objects without this collider')
        if shape=='kinematic':
            from common.mesh import is_mesh_skinned
            if is_mesh_skinned(bv,bv.get_behaviour_by_name(i,'MeshObject'),i):
                raise ValueError('Kinematic mesh requires an unskinned object')
    _ready()
    _select(ids)
    _menu(key)
    if not all(_has(bv,i,kind) for i in ids):
        raise _core.CascadeurError('Collider not confirmed')
    return dict(behaviour=kind,objects=list(map(str,ids)))


def _box_points(bv,box,kind='RigAdditionalInfo'):
    record=bv.get_behaviour_by_name(box,kind)
    if record.is_null():
        raise ValueError('Box has no rig triangle')
    refs=[bv.get_behaviour_reference(record,k) for k in ('main_point','direction_point','additional_point')]
    if any(i.is_null() for i in refs):
        raise ValueError('Missing triangle point')
    if kind=='TriangleRelaxationFrame' and any(bv.get_behaviour_name(i)!='RelaxationPoint' for i in refs):
        raise ValueError('Missing triangle relaxation references')
    owners=[bv.get_behaviour_owner(i) for i in refs]
    if len(set(owners))!=3:
        raise ValueError('Expected three distinct triangle points')
    return owners


def _ik_geometry(positions):
    """Resolve the perpendicular height and signed longitudinal offset used by the final rig builder."""
    main,direction,extra=positions
    length=math.dist(main,direction)
    if not math.isfinite(length) or length<=1e-6:
        raise ValueError('Degenerate triangle direction')
    axis=[(v-u)/length for u,v in zip(main,direction)]
    radial=[v-u for u,v in zip(main,extra)]
    offset=sum(x*y for x,y in zip(axis,radial))
    height=math.hypot(*(v-offset*u for v,u in zip(radial,axis)))
    if not math.isfinite(height) or height<=1e-6:
        raise ValueError('Degenerate triangle height')
    return dict(main_direction=length,main_additional=height,additional_offset=offset)


def _ik_unique_frames(bv,boxes):
    """The native relaxer cannot accept a second triangle over the same three points."""
    seen=set()
    for rec in bv.get_behaviours('TriangleRelaxationFrame'):
        refs=[bv.get_behaviour_reference(rec,key) for key in ('main_point','direction_point','additional_point')]
        if any(ref.is_null() for ref in refs):
            raise ValueError('Incomplete TriangleRelaxationFrame')
        points=[bv.get_behaviour_owner(ref) for ref in refs]
        signature=frozenset(points)
        if len(signature)!=3 or signature in seen:
            raise ValueError('Invalid or repeated TriangleRelaxationFrame in the scene')
        seen.add(signature)
    for box in boxes:
        signature=frozenset(_box_points(bv,box))
        if signature in seen:
            raise ValueError('These points already define a TriangleRelaxationFrame. Use its existing owner')
        seen.add(signature)


def _ik_connection(bv,point,order):
    links=list(bv.get_behaviours_by_name(point,'PointOnFrame'))
    get=bv.get_behaviour_reference
    if len(links)!=2 or any(get(j,'relaxation_point')!=bv.get_behaviour_by_name(point,'RelaxationPoint')
                            or get(j,'frame').is_null() for j in links):
        raise ValueError('Exactly two valid PointOnFrame links required per subject')
    frames={bv.get_behaviour_owner(get(j,'frame')):j for j in links}
    if len(frames)!=2:
        raise ValueError('Expected links to two different frames')
    if order is None:
        # The native viewer can enumerate these links in either order.
        a,b=frames
        pa,pb=[_box_points(bv,i,'TriangleRelaxationFrame') for i in (a,b)]
        if (pa[1]==pb[0])==(pb[1]==pa[0]):
            raise ValueError('Ambiguous parent. Specify frame_order=[parent,child]')
        order=[a,b] if pa[1]==pb[0] else [b,a]
    if len(order)!=2 or set(order)!=set(frames):
        raise ValueError('frame_order must be the two linked frame owners')
    return {k:frames[o] for k,o in zip(('point_parent','point_child'),order)}


def _ik_position(ds,obj):
    return Pose._read_value(ds,Pose._data_id(ds,obj,'Transform','global_position'),ds.get_current_frame())


def _ik_read(ds,record,name):
    bv=ds.behaviour_viewer()
    data=bv.get_behaviour_data(record,name)
    if data.is_null():
        raise _core.CascadeurError('Unbound IK data: '+name)
    return Pose._read_value(ds,data,ds.get_current_frame())


def _ik_complete(ds,kind,records,expected):
    """Complete only fields on newly created records, never alter pre-existing points or frames."""
    bv=ds.behaviour_viewer()
    settings=[]
    refs=[]
    values=[]
    for rec,want in zip(records,expected):
        if kind in ('chain','point_on_frame') and bv.get_behaviour_setting(rec,'is_active').is_null():
            settings.append(rec)
        if kind=='connection':
            found={k:bv.get_behaviour_reference(rec,k) for k in want}
            if set(found.values())!=set(want.values()):
                raise _core.CascadeurError('Unexpected native point pair')
            refs.extend((rec,k,v) for k,v in want.items() if found[k]!=v)
        if kind=='frames':
            for key,value in want['geometry'].items():
                if not math.isclose(_ik_read(ds,rec,key),value,abs_tol=1e-5,rel_tol=1e-6):
                    channel=bv.get_behaviour_data(rec,key)
                    if not Pose._is_static(ds,channel):
                        raise _core.CascadeurError('Expected static triangle data')
                    values.append((channel,value))
    def change(model,update,domain):
        be,de=model.behaviour_editor(),model.data_editor()
        for rec in settings:
            field=de.add_setting(bv.get_behaviour_owner(rec),'Is Active',True,_core.csc().model.SettingMode.Static)
            if be.set_behaviour_setting(rec,'is_active',field.id) is False:
                raise RuntimeError('Cannot bind IK activation')
        for rec,key,value in refs:
            if be.set_behaviour_reference(rec,key,value) is False:
                raise RuntimeError('Cannot order frame connections')
        for channel,value in values:
            de.set_data_value(channel,value)
    if settings or refs or values:
        _core.edit('Complete IK behaviour fields',change,ds,update=False)
    return dict(activations=len(settings),ordered_refs=len(refs),geometry=len(values))


def _ik_verify(ds,kind,record,want):
    bv=ds.behaviour_viewer()
    def check(ok,name):
        if not ok:
            raise _core.CascadeurError('IK readback mismatch: '+name)
    for key,value in want.items():
        if key=='frames':
            check(list(bv.get_behaviour_reference_range(record,key))==value,key)
        elif key=='geometry':
            for k,v in value.items():
                check(math.isclose(_ik_read(ds,record,k),v,abs_tol=1e-5,rel_tol=1e-6),k)
        elif key=='local_position':
            check(math.dist(_ik_read(ds,record,key),value)<1e-4,key)
        elif key=='length':
            check(math.isclose(_ik_read(ds,record,key),value,abs_tol=1e-5,rel_tol=1e-6),key)
        else:
            check(bv.get_behaviour_reference(record,key)==value,key)
    if kind not in ('frames','pole'):
        sid=bv.get_behaviour_setting(record,'is_active')
        check(not sid.is_null() and Pose._read_value(ds,sid,ds.get_current_frame(),True) is True,'is_active')
    if kind=='rotation_limit':
        for field in ('min_angles','max_angles'):
            check(math.dist(_ik_read(ds,record,field),(0,0,0))<1e-6,field)
        check(abs(Pose._quaternion(_ik_read(ds,record,'rotation_offset'))[0])>.999999,'rotation_offset')
    if kind in ('rotation_limit','connection'):
        for field in ('affected_parent','affected_child'):
            check(_ik_read(ds,record,field) is True,field)
    if kind=='chain':
        for field in ('first_affected','second_affected'):
            check(_ik_read(ds,record,field) is True,field)
        check(_ik_read(ds,record,'length_fixed') is False,'length_fixed')


_IK_SWITCHES=('ExperimentalIkSolve','SolveChainIkWithJacobian','RelaxWithChains','EquilibratePositionalUpdate')


def ik_settings():
    """Read global Equilibrate switches. Behaviour activation alone does not enable the solver."""
    manager=_core.app().get_setting_manager()
    return {k:manager.get_bool_value('Equilibrate/'+k) for k in _IK_SWITCHES}


def _ik_switches(values):
    """Only edit known boolean units in the host's settings window."""
    if set(values)!=set(_IK_SWITCHES) or any(type(v)!=bool for v in values.values()):
        raise ValueError('Expected all boolean IK switches')
    if ik_settings()==values:
        return
    if _host.preferences_open():
        raise RuntimeError('Close Settings before using scoped IK')
    code="""(function(){
        let m=viewModel.settingsModel.sourceModel, found={}, desired=VALUES;
        for(let i=0;i<m.rowCount();i++){
            let x=m.data(m.index(i,0),260);
            if(!x)continue;
            let y=x.sourceModel||x;
            for(let j=0;j<y.rowCount();j++){
                let p=y.data(y.index(j,0),258);
                if(!Object.prototype.hasOwnProperty.call(desired,p))continue;
                let u=y.data(y.index(j,0),261).getUnit(0);
                if(found[p]||typeof u.value!=='boolean'||typeof u.setValue!=='function')
                    throw Error('Unexpected IK preference '+p);
                found[p]=u;
            }
        }
        for(let p in desired)if(!found[p])throw Error('Missing '+p);
        for(let p in desired)if(found[p].value!==desired[p])found[p].setValue(desired[p]);
    })()""".replace('VALUES',json.dumps({'Equilibrate/'+k:v for k,v in values.items()}))
    _core.action('Window.Settings window')
    try:
        _host._component('SettingsWindow',code)
    finally:
        if _host.preferences_open():
            _core.action('Window.Settings window')
    if ik_settings()!=values or _host.preferences_open():
        raise RuntimeError('IK preference readback failed: '+str(ik_settings()))


@_contextmanager
def _ik_scope(values):
    """Synchronous GUI-thread calls only. Do not yield to asynchronous host work."""
    before=ik_settings()
    if values.get('ExperimentalIkSolve') is True:
        _ik_unique_frames(_core.domain_scene().behaviour_viewer(),[])
    try:
        _ik_switches(values)
        yield
    finally:
        if ik_settings()!=before:
            _ik_switches(before)


def ik(kind,references,*,frame_order=None):
    """Use existing relaxation points only. For connection, frame_order is [parent, child] when ambiguous."""
    key=_choose('ik','kind',kind)
    if kind=='relaxation':
        raise _core.CapabilityError('Native relaxation creation is unsafe even on single-frame rigs')
    if frame_order is not None and kind!='connection':
        raise ValueError('Only connection accepts frame_order')
    ids=_selection(references)
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    output={'frames':'TriangleRelaxationFrame','chain':'ClassicChain',
            'pole':'ClassicChain','jacobian':'JacobianChain','point_on_frame':'PointOnFrame',
            'rotation_limit':'LimitRotationConstraint','connection':'TwoFrameConnectionPoint'}[kind]
    types={'frames':['BoxView']*len(ids),
           'chain':['TriangleRelaxationFrame']*len(ids),'jacobian':['ClassicChain']*len(ids),
           'pole':['ClassicChain','RelaxationPoint'],'point_on_frame':['RelaxationPoint','TriangleRelaxationFrame'],
           'rotation_limit':['TriangleRelaxationFrame','TriangleRelaxationFrame','RelaxationPoint'],
           'connection':['RelaxationPoint']*len(ids)}[kind]
    if (len(ids)!=len(types) or kind=='chain' and len(ids)<2
            or not all(_has(bv,i,k) for i,k in zip(ids,types))):
        raise ValueError('Expected distinct objects in order: '+str(types))
    if kind=='frames' and any(not _has(bv,p,'RelaxationPoint') for i in ids for p in _box_points(bv,i)):
        raise ValueError('Requires pre-existing RelaxationPoint on each triangle point. Creation is unsafe on this build')
    if kind=='frames':
        _ik_unique_frames(bv,ids)
    def existing(obj):
        return set(bv.get_behaviours_by_name(obj,output))
    # add_ik.py puts ClassicChain on the actual frame's main point, which can differ from RigAdditionalInfo.
    triangles=[_box_points(bv,i,k) for i,k in zip(ids,types) if k=='TriangleRelaxationFrame']
    targets=([triangles[0][0]] if kind=='chain' else ids[-1:] if kind=='rotation_limit'
             else ids[:1] if kind in ('point_on_frame','pole') else ids)
    if kind=='chain':
        Timeline._layer_ids([ds.layers_viewer().layer_id_by_obj_id(targets[0])],ds,writable=True)
    before=[existing(i) for i in targets]
    def point(obj):
        return bv.get_behaviour_by_name(obj,'RelaxationPoint')
    def frame(obj):
        return bv.get_behaviour_by_name(obj,'TriangleRelaxationFrame')
    if kind=='point_on_frame':
        if len(before[0])>=2 or any(bv.get_behaviour_reference(j,'frame')==frame(ids[1]) for j in before[0]):
            raise ValueError('Point already linked or at capacity')
    elif kind!='pole' and any(before):
        raise ValueError('Behaviour already present')
    if kind=='chain':
        if any(left[1]!=right[0] for left,right in zip(triangles,triangles[1:])):
            raise ValueError('Expected consecutive frames from chain root to tip')
        frames=[frame(i) for i in ids]
        length=sum(_ik_read(ds,j,'main_direction') for j in frames)
        if not math.isfinite(length) or length<=0:
            raise ValueError('Invalid chain length')
        expected=[dict(first_point=point(triangles[0][0]),last_point=point(triangles[-1][1]),
                       frames=frames,length=length)]
    elif kind=='frames':
        expected=[]
        for obj in ids:
            points=_box_points(bv,obj)
            geometry=_ik_geometry([_ik_position(ds,p) for p in points])
            expected.append(dict(main_point=point(points[0]),direction_point=point(points[1]),
                                 additional_point=point(points[2]),geometry=geometry))
    elif kind=='connection':
        order=None if frame_order is None else _selection(frame_order,2,2,False)
        expected=[_ik_connection(bv,i,order) for i in ids]
    elif kind=='point_on_frame':
        api=_core.csc().math
        xyz=[_ik_position(ds,p) for p in triangles[0]]
        _ik_geometry(xyz)
        transform=api.basic_transform_from_triangle(api.Triangle(*xyz))
        local=api.inverse_transform_point(transform,_ik_position(ds,ids[0]))
        expected=[dict(frame=frame(ids[1]),relaxation_point=point(ids[0]),local_position=local.tolist())]
    elif kind=='rotation_limit':
        expected=[dict(frame_parent=frame(ids[0]),frame_child=frame(ids[1]))]
    elif kind=='jacobian':
        expected=[dict(chain=bv.get_behaviour_by_name(i,'ClassicChain')) for i in ids]
    else:
        chain,=before[0]
        previous=bv.get_behaviour_reference(chain,'pole_point')
        if not previous.is_null():
            raise ValueError('Chain already has a pole vector')
        if point(ids[1]) in (bv.get_behaviour_reference(chain,'first_point'),
                             bv.get_behaviour_reference(chain,'last_point')):
            raise ValueError('Pole vector cannot be a chain endpoint')
        expected=[dict(pole_point=point(ids[1]))]
    _ready()
    if ik_settings()['ExperimentalIkSolve']:
        raise _core.CapabilityError('Disable ExperimentalIkSolve before editing IK behaviour records')
    _select(ids)
    _menu(key)
    records=[]
    for obj,old in zip(targets,before):
        current=existing(obj)
        if not old.issubset(current) or len(current-old)!=(0 if kind=='pole' else 1):
            raise _core.CascadeurError('IK behaviour not confirmed: '+output)
        records.append(next(iter(old if kind=='pole' else current-old)))
    completed=_ik_complete(ds,kind,records,expected)
    for rec,want in zip(records,expected):
        _ik_verify(ds,kind,rec,want)
    return dict(kind=kind,behaviour=output,targets=list(map(str,targets)),verified=True,
                records=list(map(str,records)),completed=completed,scope='behaviour_fields')


def _multi_links(ds,ids,expected=None):
    """Inspect the actual update graph. Transform alone doesn't imply a rotation socket."""
    def inspect(model,update,domain):
        def group(obj):
            return update.get_object_by_id(obj).root_group()
        def source(node,channel):
            sources=[]
            for link in node.input(channel).connected_attributes():
                owner=link.node().parent_object()
                if owner is None and channel=='Enforce Global' and link.node().name()=='Constant Settings':
                    continue
                sources.append(None if owner is None else owner.object_id())
            return sources
        channels=('Position','Rotation')
        target=group(ids[-1])
        if expected is None:
            if any(not group(i).has_output(k) for i in ids for k in channels):
                return 'Independent Position and Rotation outputs required'
            if not target.has_output('Actuality') or any(not target.has_input(k) or source(target,k)
                    for k in (*channels,'Enforce Global')):
                return 'Expected an independent, unconstrained transform target last'
            return
        constraint=group(expected)
        if any(source(target,k)!=[expected] for k in (*channels,'Enforce Global')) or any(
                source(constraint,'Controller '+k+'_'+str(n))!=[obj]
                for n,obj in enumerate(ids[:-1]) for k in channels):
            raise RuntimeError('Controller or target links not confirmed')
    issue=_core.edit('Inspect transform channels',inspect,ds,update=False)
    if issue:
        raise ValueError(issue)


def _origin_target(ds,root):
    """Validate the vendor script's first Actuality destination before writing any points."""
    from scripts.animation_scripts.go_to_origin import get_root_origin_position
    bv=ds.behaviour_viewer()
    rigs=[set(bv.get_behaviour_objects_range(r,'rig_objects')) for r in bv.get_behaviours('RigInfo')]
    def inspect(model,update,domain):
        obj=update.get_object_by_id(root)
        group=obj.root_group()
        links=group.output('Actuality').connected_attributes() if group.has_output('Actuality') else []
        if not links:
            return
        owner=links[0].node().parent_object()
        if owner is None or not owner.root_group().has_input('Pelvis Position'):
            return
        if sum(owner.object_id() in rig for rig in rigs)!=1:
            return
        return list(map(float,get_root_origin_position(obj)[0]))
    target=_core.edit('Check root constraint',inspect,ds,update=False)
    if target is None:
        raise ValueError('Expected a root connected to the active pelvis constraint of one rig')
    return target


def selected(command,references,confirm=False):
    """Run a named rig, pose, collision or animation command with checked ordered subjects."""
    key=_choose('selected','command',command)
    spec=Menu._ROUTES[key]
    if 'confirm' in spec.get('required',[]):
        _confirmed(confirm)
    if command=='autorig_pro':
        raise _core.CapabilityError('Auto Rig Pro correction failed in pycsc and crashed a synthetic prototype. Do not replay.')
    ds=_core.domain_scene()
    bv=ds.behaviour_viewer()
    count={'edge':(2,2),'origin':(1,1),'autorig_pro':(1,1),'bind_joint':(2,2),'constrain_additional':(3,None),
           'multi_transform':(2,None),'center_from_bodies':(2,None),'link_directions':(2,None),
           'extend_rig':(2,None),'attach_mesh':(2,None),'duplicate':(1,1),'root_motion':(1,1)}
    ids=_selection(references,*count.get(command,(1,None)),writable=command!='invert')
    needs={'bind_pose':'Joint','t_pose':'BoxView','edge':'Point','constrain_additional':'Point','fix_objects':'Fixation',
           'composite_center':'CenterOfMass','center_from_bodies':'RigidBody','create_rig':'Joint',
           'separate_unskinned':'Joint','convex_collision':'MeshObject','model_pose':'Node3d',
           'set_model_pose':'Node3d','multi_transform':'Transform','joint_behavior':'Transform'}
    if command in needs and not all(_has(bv,i,needs[command]) for i in ids):
        raise ValueError('Expected '+needs[command]+' objects')
    def matches(kind):
        return {i for i in ids if _has(bv,i,kind)}
    if command=='bind_joint' and not (len(matches('BoxView'))==len(matches('Joint'))==1):
        raise ValueError('Expected a box and joint')
    if command=='bind_joint':
        box=next(iter(matches('BoxView')))
        joint=next(iter(matches('Joint')))
        if any(joint in bv.get_behaviour_objects_range(rig,'related_joints') for rig in bv.get_behaviours('RigInfo')):
            raise ValueError('Use an unassigned additional joint')
        from add_function.topology_add import bind_additional_joint
        def bind(model,update,domain):
            owner=update.get_object_by_id(box).root_group()
            node=update.get_object_by_id(joint).root_group()
            channels=('Position','Rotation')
            if owner.has_node('Ortho->Additional Joint') or any(node.input(k).connected_attributes() for k in channels):
                raise ValueError('Box or joint already bound')
            bind_additional_joint(update,box,joint)
            for k in channels:
                links=node.input(k).connected_attributes()
                if len(links)!=1 or links[0].node().parent_object().object_id()!=box:
                    raise RuntimeError('Additional joint binding not confirmed')
        _ready()
        _core.edit('Bind additional joint',bind,ds,update=False)
        return dict(status='verified',joint=str(joint),box=str(box))
    if command=='constrain_additional':
        from commands.constrain.constrain_additional import find_triangle,sort_objects_by_depth
        parents=[bv.get_behaviour_object(bv.get_behaviour_by_name(i,'Basic'),'parent') for i in ids]
        if any(i.is_null() for i in parents):
            raise ValueError('Additional points must have main parents')
        triangles=find_triangle(bv,sort_objects_by_depth(bv,parents))
        if len(triangles)!=len(ids) or {t[2] for t in triangles}!=set(ids) or matches('ConstraintView'):
            raise ValueError('Expected consecutive, unconstrained additional points')
        for first,second in zip(triangles,triangles[1:]):
            if bv.get_behaviour_object(bv.get_behaviour_by_name(second[0],'Basic'),'parent')!=first[0]:
                raise ValueError('Each selected triangle must follow its immediate parent')
    if command=='joint_behavior' and matches('Joint'):
        raise ValueError('Existing joint')
    if command=='extend_rig' and (len(matches('RigInfo'))!=1 or len(matches('Joint'))!=len(ids)-1):
        raise ValueError('Specify one rig and one or more joints')
    if command in ('extend_rig','create_rig'):
        for rig in bv.get_behaviours('RigInfo'):
            if matches('Joint').intersection(bv.get_behaviour_objects_range(rig,'related_joints')):
                raise ValueError('Use unassigned joints')
    if command in ('attach_mesh','link_directions') and (len(matches('CenterOfMass'))!=1 or
            command=='attach_mesh' and len(matches('MeshObject'))!=len(ids)-1 or
            command=='link_directions' and len(matches('LimbDirection'))!=len(ids)-1):
        raise ValueError('Expected one center and matching subjects')
    if command=='attach_mesh':
        center=bv.get_behaviour_by_name(next(iter(matches('CenterOfMass'))),'CenterOfMass')
        previous_meshes={bv.get_behaviour_owner(i) for i in bv.get_behaviour_reference_range(center,'mesh_objects')}
        if not previous_meshes<=matches('MeshObject'):
            raise ValueError('Include previously attached meshes to avoid detaching them')
    if command=='link_directions':
        center=next(iter(matches('CenterOfMass')))
        directions=matches('LimbDirection')
        def connect(model,update,domain):
            owner=update.get_object_by_id(center).root_group()
            nodes=[update.get_object_by_id(i).root_group() for i in directions]
            if not owner.has_output('CoM Actual') or not all(n.has_input('CM Actual') for n in nodes):
                raise ValueError('Incompatible center or limb controller')
            sockets=[n.input('CM Actual') for n in nodes]
            for socket in sockets:
                socket.disconnect()
                owner.output('CoM Actual').connect(socket)
            for socket in sockets:
                links=socket.connected_attributes()
                if len(links)!=1 or links[0].node().parent_object().object_id()!=center:
                    raise RuntimeError('Limb direction source not confirmed')
        _ready()
        _core.edit('Bind limb directions',connect,ds,update=False)
        return dict(status='verified',center=str(center),directions=sorted(map(str,directions)))
    if command in ('origin','noise','untwist'):
        first,last,layers=_span()
        if command=='origin':
            _ready()
            Timeline._layer_ids(None,ds,writable=True)
            target=_origin_target(ds,ids[0])
    if command=='multi_transform':
        _ready()
        _multi_links(ds,ids)
    if command=='extend_rig':
        # The menu filters by object type "RigInfo", but this build creates Basic objects.
        rig=bv.get_behaviour_by_name(next(iter(matches('RigInfo'))),'RigInfo')
        expected=matches('Joint')|set(bv.get_behaviour_objects_range(rig,'related_joints'))
        def extend(model,update,su):
            model.behaviour_editor().set_behaviour_model_objects_to_range(rig,'related_joints',list(expected))
        _ready()
        _core.edit('Extend rig joints',extend,ds)
        if expected!=set(bv.get_behaviour_objects_range(rig,'related_joints')):
            raise _core.CascadeurError('Rig membership not confirmed')
        return dict(status='verified',joints=len(expected))
    _ready()
    _select(ids)
    before=set(ds.model_viewer().get_objects())
    previous={i:set(bv.get_behaviours(i)) for i in ids}
    result=_menu(key,interactive=spec.get('interactive',False))
    if ds!=_core.domain_scene():
        raise RuntimeError('Unexpected scene switch')
    after=set(ds.model_viewer().get_objects())
    added=after-before
    if command=='origin':
        observed=Pose.get_transform(ids[0],frame=first)['position']
        error=math.dist(target,observed)
        result.update(target=target,position=observed,error=error,
                      status='verified' if error<.001 else 'unconfirmed')
    if command=='multi_transform':
        if len(added)!=1:
            raise _core.CascadeurError('Expected one new transform constraint')
        _multi_links(ds,ids,next(iter(added)))
        result.update(status='verified',controllers=len(ids)-1,target=str(ids[-1]))
    changed={str(i):[bv.get_behaviour_name(j) for j in set(bv.get_behaviours(i))-previous[i]]
             for i in ids if i in after}
    if command in ('duplicate','create_rig','center_from_bodies','composite_center','edge') and not added:
        raise _core.CascadeurError('No new object detected for '+command)
    if command=='joint_behavior' and len(matches('Joint'))!=len(ids):
        raise _core.CascadeurError('Joint attachment failed')
    if command=='constrain_additional' and (len(added)!=len(ids)-2 or
            any('ConstraintView' not in changed[str(t[2])] for t in triangles[1:-1])):
        raise _core.CascadeurError('Additional point constraints not confirmed')
    if command=='attach_mesh' and matches('MeshObject')!={bv.get_behaviour_owner(i)
            for i in bv.get_behaviour_reference_range(center,'mesh_objects')}:
        raise _core.CascadeurError('Mesh links not confirmed')
    return dict(result,added=sorted(map(str,added)),behaviours=changed,selected=len(Scene.selection()))
