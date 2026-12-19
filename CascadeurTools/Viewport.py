"""Viewport, ghosting, trajectory and editing controls for Cascadeur 2026.2.3."""
import json
import math
from pathlib import Path
from . import _core, _host, Menu, Scene


def components():
    """Query all catalogued visibility and selectability keys in the active viewport mode."""
    names=sorted({x['id'].split('.',1)[1] for x in Menu._catalog()
                  if x['category'] in ('Visible','Selectable')})
    script="""(function(){
        let v=viewModel.currentSceneView.viewportManager.activeViewport,m=v.modesManager,out={};
        for(let k of NAMES){
            let visible=m.containsVisible(k)?m.isVisible(v.mode,k):null;
            let selectable=m.containsSelectable(k)?m.isSelectable(v.mode,k):null;
            out[k]={visible:visible,selectable:selectable};
        }
        return JSON.stringify(out)
    })()"""
    return json.loads(_host._eval(script.replace('NAMES',json.dumps(names))))


def display(changes):
    """Set a mapping of component names to visible/selectable flags with readback and rollback."""
    before=components()
    if not isinstance(changes,dict) or not changes:
        raise ValueError('Supply one or more components')
    for k,row in changes.items():
        if (k not in before or not isinstance(row,dict) or not row or
                any(type(v)!=bool or before[k].get(a) is None for a,v in row.items())):
            raise ValueError('Unsupported display flag for '+str(k))
    old={k:{a:before[k][a] for a in row} for k,row in changes.items()}
    def put(data):
        _host._eval("""(function(){
            let v=viewModel.currentSceneView.viewportManager.activeViewport,m=v.modesManager,d=DATA;
            for(let k of Object.keys(d)){
                if('visible' in d[k])m.setVisible(v.mode,k,d[k].visible);
                if('selectable' in d[k])m.setSelectable(v.mode,k,d[k].selectable);
            }
        })()""".replace('DATA',json.dumps(data)))
        actual=components()
        if any(actual[k][a]!=v for k,row in data.items() for a,v in row.items()):
            raise _core.CascadeurError('Viewport flags changed during readback')
    try:
        put(changes)
    except Exception:
        put(old)
        raise
    return dict(before=old,observed=changes)


_SWITCHES = {
    'manipulator':('Manipulators.ActiveManipulator',['select','translate','rotate','scale']),
    'coordinates':('Manipulators.CoordinateTool',['global','local']),
    'tail':('Manipulators.TailTool',['global','local']),
    'ghosts':('GhostTool.GhostTool',['off','previous','next','neighbors','selected']),
    'trajectories':('TrajectoryTool.TrajectoryTool',['parent','all','edge','both'])}
_DOMAIN = {'edit':['frame','selection','neighbors'],'pivot':['fixed','moving'],
           'on_change':['key','fixed','none']}
_ACTIONS = {
    'manipulator':['ManipulatorsController.'+k for k in ('Select','Translate','Rotate','Scale')],
    'coordinates':['ManipulatorsController.Global','ManipulatorsController.Local'],
    'tail':['ManipulatorsController.RotateManipulator.Tail.Global','ManipulatorsController.RotateManipulator.Tail.Local'],
    'ghosts':['GhostTool.'+k for k in ('Disable ghost','Previous frames ghosts','Next frames ghosts',
                                     'Neighbor frame ghosts','Ghosts for selected frames')],
    'trajectories':['TrajectoryTool.'+k for k in ('Parent trajectories','All trajectories',
                                                 'Edge trajectories','Object and edge trajectories')],
    'edit':['Scene.Edit mode.'+k for k in ('Current frame','Selection','Neighbors')],
    'pivot':['Scene.Pivot mode.Fixed pivot','Scene.Pivot mode.Moving pivot'],
    'on_change':['Scene.Set key on change','Scene.Set fixed interpolation on change']}


def controls():
    """Read toolbar options and camera tracking. The raw grid indicator does not prove grid visibility."""
    data=json.loads(_host._eval("""(function(){
        let c=viewModel.currentSceneView,d=c.toolbarManager.domainState,v=c.viewportManager.activeViewport;
        let out={edit:d.editMode,pivot:d.pivotMode,on_change:d.frameModificationMode,
                 tracking:v.isTracking,track_objects:v.isTrackingModeObjects,align_lock:v.isAlignCameraLocked,
                 grid:c.toolbarManager.isModeIsometricGrid,silhouette:c.toolbarManager.isModeSilhouette};
        function walk(x){
            if(!x.visible)return;
            if(x.switchButtons&&x.switchName){
                out[x.switchName]=x.activeTriggerButtonIndex();
                if(x.switchName==='TrajectoryTool.TrajectoryTool')out.trajectory_enabled=x.mainButton.active;
            }
            if(String(x).startsWith('TrajectoryEditMode_'))out.trajectory_edit=x.active;
            for(let child of x.children)walk(child);
        }
        walk(menuBar.parent);
        return JSON.stringify(out)
    })()"""))
    # A floating toolbar has its own DockWindow outside the main menu's tree.
    if 'Manipulators.ActiveManipulator' not in data:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtQuick import QQuickWindow
        for win in QGuiApplication.topLevelWindows():
            if not isinstance(win,QQuickWindow) or not win.isVisible() or win==_host._window():
                continue
            for item in _host._items(win.contentItem()):
                if not item.isVisible():
                    continue
                if item.metaObject().className().startswith('TrajectoryEditMode_'):
                    data['trajectory_edit']=_host._eval('active',item)
                if item.metaObject().indexOfProperty('switchName')<0:
                    continue
                name=_host._eval('switchName',item)
                if name in {v[0] for v in _SWITCHES.values()}:
                    data[name]=_host._eval('activeTriggerButtonIndex()',item)
                    if name=='TrajectoryTool.TrajectoryTool':
                        data['trajectory_enabled']=_host._eval('mainButton.active',item)
    result={k:data.get(k) for k in ('grid','silhouette','trajectory_enabled','trajectory_edit','tracking','track_objects','align_lock')}
    for key,(field,options) in {**_SWITCHES,**{k:(k,v) for k,v in _DOMAIN.items()}}.items():
        idx=data.get(field)
        result[key]=options[idx] if type(idx)==int and 0<=idx<len(options) else None
    return result


_TOGGLES={'silhouette':'View.Silhouette mode',
          'trajectory_enabled':'TrajectoryTool.Switch trajectory activity',
          'trajectory_edit':'TrajectoryTool.Trajectory edit mode'}


def tracking(enabled=None,mode=None):
    """Track the selected objects or follow the current selection. Select subjects before enabling."""
    def read():
        row=controls()
        if row['tracking'] is None or row['track_objects'] is None:
            raise _core.CapabilityError('Tracking state unavailable')
        return dict(enabled=row['tracking'],mode='objects' if row['track_objects'] else 'selection')
    before=read()
    if (enabled is not None and type(enabled)!=bool) or mode not in (None,'objects','selection'):
        raise ValueError('Expected enabled boolean and mode objects or selection')
    desired=dict(enabled=before['enabled'] if enabled is None else enabled,mode=mode or before['mode'])
    if desired!=before:
        if desired['enabled'] and not Scene.selection():
            raise ValueError('Select camera subjects first')
        if desired['mode']!=before['mode']:
            _core.action('ObjectWatchingTool.Switch camera mode')
        if desired['enabled']!=read()['enabled']:
            action='Track selection with camera' if desired==dict(enabled=True,mode='selection') else 'Track object with camera'
            _core.action('ObjectWatchingTool.'+action)
        if read()!=desired:
            raise _core.CascadeurError('Camera tracking not confirmed')
    return desired


def configure(**changes):
    """Set named toolbar modes explicitly. Returns prior values and verifies each transition."""
    before=controls()
    if not changes:
        raise ValueError('Specify toolbar settings')
    for k,v in changes.items():
        options=_SWITCHES[k][1] if k in _SWITCHES else _DOMAIN.get(k,[])
        if before.get(k) is None or not (k in _TOGGLES and type(v)==bool or v in options):
            raise ValueError('Unsupported or unavailable toolbar option '+k)
    for k,v in changes.items():
        current=controls()[k]
        if current==v:
            continue
        if k in _TOGGLES:
            action=_TOGGLES[k]
        else:
            options=_SWITCHES[k][1] if k in _SWITCHES else _DOMAIN[k]
            action=_ACTIONS[k][options.index(current if k=='on_change' and v=='none' else v)]
        _core.action(action)
        if controls()[k]!=v:
            raise _core.CascadeurError('Toolbar change not confirmed for '+k)
    after=controls()
    if any(after[k]!=v for k,v in changes.items()):
        raise _core.CascadeurError('Coupled toolbar options did not persist')
    return dict(before={k:before[k] for k in changes},observed={k:after[k] for k in changes})


def layout(count=None):
    """Read or change native viewport count to 1, 2 or 4. Removing views loses their cameras."""
    actions={1:'One Viewport',2:'Two Viewports',4:'Four Viewports'}
    before=len(Scene.viewports())
    if count is not None:
        if type(count)!=int or count not in actions:
            raise ValueError('Choose 1, 2 or 4')
        if count!=before:
            _core.action('Viewport.'+actions[count])
        if len(Scene.viewports())!=count:
            raise _core.CascadeurError('Layout not confirmed')
    return dict(before=before,count=len(Scene.viewports()))


def orient(direction,distance=None,viewport=None):
    """Align a camera to a world axis about its current target and verify the actual eye."""
    axes=dict(left=(-1,0,0),right=(1,0,0),above=(0,1,0),below=(0,-1,0),front=(0,0,1),back=(0,0,-1))
    if direction not in axes:
        raise ValueError('Use '+str(list(axes)))
    domain=Scene._viewport(viewport,None).domain_viewport()
    cam=domain.camera_struct()
    target=cam.target.tolist()
    if distance is None:
        distance=math.dist(cam.position,target)
    if type(distance) not in (float,int) or not .001<=distance<=1e8:
        raise ValueError('Invalid camera distance')
    eye=[t+distance*k for t,k in zip(target,axes[direction])]
    # At exactly +/-Y Cascadeur can resolve the spherical camera to the horizon.
    request=eye.copy()
    if direction in ('above','below'):
        request[2]+=distance*3e-5
    Scene.set_camera(request,target,viewport=viewport)
    actual=domain.camera_struct().position.tolist()
    error=math.dist(actual,eye)
    if not math.isfinite(error) or error>max(.001,distance*.0001):
        raise _core.CascadeurError('Camera orientation not confirmed')
    return dict(position=actual,target=target,error=error)


def render(path,width=1280,height=720,samples=1):
    """Render one PNG. For a sequence or video use Bridge.render_range in external Python."""
    target=Path(path).expanduser().absolute()
    if (any(type(n)!=int or not 16<=n<=8192 for n in (width,height))
            or type(samples)!=int or samples not in (1,2,4,8)):
        raise ValueError('Invalid render options')
    if target.suffix.lower()!='.png':
        raise ValueError('Expected .png')
    if target.exists() or target.is_symlink():
        raise FileExistsError(str(target))
    if not target.parent.is_dir():
        raise NotADirectoryError(str(target.parent))
    if _host.dialog() or not _core.app().is_export_available():
        raise _core.CapabilityError('Resolve dialog or verify export availability')
    params=_core.csc().tools.RenderParameters()
    params.width,params.height,params.samples=width,height,samples
    _core.tool('RenderToFile').take_image(_core.view_scene(),params,target.as_posix())
    return dict(status='dispatched',path=str(target),width=width,height=height)


_capture_scene=globals().get('_capture_scene')


def render_state(recover=False):
    """Check a pending frame sequence. Recover a stopped external client in the original tab only."""
    if type(recover)!=bool:
        raise ValueError('Expected boolean recover')
    if not _capture_scene:
        return dict(active=False)
    token,ds,base=_capture_scene
    same=ds==_core.domain_scene()
    if recover:
        if not same:
            raise RuntimeError('Return to the original render tab to restore its frame')
        return dict(active=False,restored_frame=_sequence(token))
    return dict(active=True,original_scene=same,initial_frame=base)


def _sequence(token,frame=None,**options):
    global _capture_scene
    from . import Timeline, Jobs
    ds=_core.domain_scene()
    if frame=='start':
        if _capture_scene or Jobs.active() or Timeline.playback()['playing'] or _host.dialog():
            raise RuntimeError('Busy scene or pending render')
        state=Timeline.info()
        _capture_scene=(token,ds,state['frame'])
        return state
    if not _capture_scene or token!=_capture_scene[0] or ds!=_capture_scene[1]:
        raise RuntimeError('Render token or active scene changed')
    if _host.dialog() or Jobs.active() or Timeline.playback()['playing']:
        raise RuntimeError('Stop playback or pending work')
    if frame is None:
        Timeline.set_frame(_capture_scene[2])
        if Timeline.current_frame()!=_capture_scene[2]:
            raise RuntimeError('Frame restoration failed')
        _capture_scene=None
        return Timeline.current_frame()
    Timeline.set_frame(frame)
    return render(**options)
