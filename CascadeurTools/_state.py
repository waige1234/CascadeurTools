"""Observable state of the active scene; never infer opaque tool internals."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from . import _core, _host, Scene, Timeline, Unbaking, Rigging, AutoPhysics, AutoPosing, Animation

_SCAN = """(function(){
 let m=viewModel.currentSceneView.sceneSettingsViewManager.commonSettingsModel.sourceModel;
 let values={}, skipped=[];
 for(let i=0;i<m.rowCount();i++){
    let x=m.data(m.index(i,0),260);
    if(!x)continue;
    for(let j=0;j<x.rowCount();j++){
        let path=x.data(x.index(j,0),258), b=x.data(x.index(j,0),261);
        if(!b)continue;
        for(let l=0;l<b.count();l++){
            let u=b.getUnit(l);
            if(!u)continue;
            let key=path+'#'+j+':'+l, v=u.value;
            if(typeof v==='object'){
                if(/TweenMachine|Stretch/.test(String(u.qml)) && v){
                    for(let k of Object.keys(v)){
                        if(k!=='objectName' && ['number','string','boolean'].includes(typeof v[k]))
                            values[key+'.'+k]=v[k];
                    }
                    continue;
                }
                if(!/ColorButton|Vector3D/.test(String(u.qml))){skipped.push(key);continue;}
                v=String(v);
            }
            values[key]=v;
        }
    }
 }
 return JSON.stringify([values,skipped])
})()"""


def _cells():
    selection = _core.domain_scene().get_layers_selector().selection()
    return {str(k):sorted(v) for k,v in selection.direct_indices().items()}


def _cell_selection(cells,size):
    ds = _core.domain_scene()
    lv = ds.layers_viewer()
    ids = {str(i):i for i in [*lv.all_layer_ids(),*lv.folders_map(),lv.root_id()]}
    if not isinstance(cells,dict) or not cells.keys()<=ids.keys():
        raise ValueError('Unknown timeline items')
    idx = _core.csc().layers.index
    parts = []
    for key,frames in cells.items():
        if not frames or any(type(i)!=int or not 0<=i<size for i in frames):
            raise ValueError('Invalid selection cells')
        parts.extend(idx.CellIndex(i,ids[key]) for i in frames)
    return idx.IndicesContainer(parts) if parts else idx.IndicesContainer()


def _display():
    return {k:AutoPhysics.display(k) for k in AutoPhysics._DISPLAY}


def _selection():
    rows = Scene.selection()
    if len(rows)!=1 or rows[0]['type']!='tool_object':
        return rows
    # Resolve a single AutoPosing pivot without changing the active selection.
    from . import Pose
    ds = _core.domain_scene()
    selected = ds.selector().selected().ordered_ids
    if _core.csc().domain.get_tool_name(ds,next(iter(selected)))!='AutoPosing':
        return rows
    pivot = ds.selector().pivot().position().tolist()
    bv = ds.behaviour_viewer()
    matches = []
    for link in bv.get_behaviours('AutoPosingLink'):
        obj = bv.get_behaviour_owner(link)
        if bv.get_behaviour_by_name(obj,'Point').is_null():
            continue
        data = Pose._data_id(ds,obj,'Transform','global_position')
        if math.dist(pivot,Pose._read_value(ds,data,ds.get_current_frame()))<.001:
            matches.append(str(obj))
    if len(matches)==1:
        return [dict(id=matches[0],type='AutoPosingHandle')]
    return rows


def _handle(ref):
    ds = _core.domain_scene()
    original = list(ds.selector().selected().ordered_ids)
    try:
        found = AutoPosing._resolve_handles(ds,[ref])
        if len(found)!=1 or found[0][1]['object_id']!=ref:
            raise ValueError('Ambiguous AutoPosing selection')
        AutoPosing._pick(ds,[found[0][0]])
    except Exception:
        AutoPosing._pick(ds,original)
        raise


def _ordered_select(refs):
    ds = _core.domain_scene()
    api = _core.csc().domain
    ids = [Scene.resolve_object(ref) for ref in refs]
    if not ids:
        Scene.clear_selection()
        return
    # Passing one set loses order for some object pairs after save/reload.
    def change(model,update,domain,session):
        selector = session.take_selector()
        for n,obj in enumerate(ids):
            mode = api.SelectorMode.AdditionSelection if n else api.SelectorMode.NewSelection
            selector.select({obj},obj,api.SelectorFilter.Free,mode)
    _core.edit('Restore ordered selection',change,ds,update=False,session=True)


def _expanded():
    ds = _core.domain_scene()
    model = _host._eval('viewModel.currentSceneView.timelineViewModel.layersTree.layersModel')
    hidden = model.property('isExpandedHidden')
    if hidden:
        model.showExpanded()
    try:
        rows = Timeline._tree_rows(ds,model)
        root = ds.layers_viewer().root_id()
        return [str(i) for i,(_,on) in rows.items() if on and i!=root]
    finally:
        if hidden:
            model.hideExpanded()


def _cameras(views):
    return [next((r['id'] for r in Scene.cameras(viewport=v['index'])
                  if r['active'] and r['custom']),None) for v in views]


def capture():
    values, skipped = json.loads(_host._eval(_SCAN))
    sel = Timeline.selection()
    sel['layer_ids'].sort()
    sel['frames'].sort()
    views = Scene.viewports()
    for view in views:
        del view['id']
    settings = _core.tool('AttractorTool',editor=True).get_general_settings()
    tween = {k:str(getattr(settings,k)) for k in ('mode','factor','mode_relative_to_pivot','physic_type',
                                                  'pivot','position_axis','rotation_axis','scale_axis')}
    layers = sorted(Timeline.layers(),key=lambda row:row['id'])
    posing = AutoPosing.state()
    posing.pop('selected_locked')
    player = Timeline.playback()
    player.pop('frame')
    return {'tools':Scene.tools(), 'settings':values, 'opaque_controls':skipped,
            'playback':player,'cells':_cells(),'autoposing':posing,
            'display':_display(),'additive':Animation.additive_state(),
            'fulcrums':AutoPhysics.state()['all_fulcrums'],'expanded':_expanded(),
            'cameras':_cameras(views),
            'timeline':Timeline.info(),'interval':sel,'selection':_selection(),
            'views':views,'layers':layers,'physics':AutoPhysics.enabled(),
            'physics_frozen':_host._component('AutoPhysics','toolManager.isFrozenAutoPhysics'),
            'rig_options':Rigging.configure(), 'unbaking':Unbaking.settings(), 'tween':tween,
            'inbetweening':_core.tool('InbetweeningTool',editor=True).get_update_parameter()}


def differences(a,b,path=''):
    if isinstance(a,dict) and isinstance(b,dict):
        return [d for k in sorted(a.keys()|b.keys())
                for d in (differences(a[k],b[k],path+'/'+k) if k in a and k in b else [path+'/'+k])]
    if isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
        return [d for i,(x,y) in enumerate(zip(a,b)) for d in differences(x,y,path+'/'+str(i))]
    if type(a) in (int,float) and type(b) in (int,float):
        return [] if math.isclose(a,b,rel_tol=1e-6,abs_tol=1e-4) else [path]
    return [] if type(a) is type(b) and a==b else [path]


def _digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _checksum(state):
    return hashlib.sha256(json.dumps(state,sort_keys=True,allow_nan=False).encode()).hexdigest()


def _companion(path):
    if path.suffix.lower() != '.casc':
        raise ValueError('Expected a saved .casc scene')
    return path.with_name(path.name + '.tools.json')


def save(path, overwrite=False):
    path = Path(path).expanduser().resolve()
    companion = _companion(path)
    if companion.is_symlink() or (companion.exists() and (not overwrite or not companion.is_file())):
        raise FileExistsError(str(companion))
    state = capture()
    if state.get('physics') or state.get('physics_frozen') or state.get('playback',{}).get('playing'):
        raise ValueError('Stop preview and playback before saving a workspace')
    # Serialize before saving so unsupported values cannot strand a new scene.
    data = json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        result = Scene.save_as(path, overwrite=overwrite)
        tmp.write_text('{"version":2,"sha256":"' + _digest(path) + '","checksum":"' +
                       _checksum(state) + '","state":' + data + '}',
                       encoding='utf-8')
        if overwrite:
            tmp.replace(companion)
        elif os.name == 'nt':
            tmp.rename(companion)  # Windows rename fails if destination exists, including on exFAT.
        else:
            os.link(tmp, companion)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(result, companion=str(companion), tools=len(state['tools']),
                settings=len(state['settings']), skipped=state['opaque_controls'])


def _load(path):
    companion = _companion(path)
    doc = json.loads(companion.read_text(encoding='utf-8'))
    if doc.get('version') not in (1,2) or doc.get('sha256') != _digest(path):
        raise ValueError('Workspace version or scene SHA-256 mismatch')
    if doc['version']==2 and doc.get('checksum')!=_checksum(doc['state']):
        raise ValueError('Workspace state checksum mismatch')
    return doc['state']


# Look up by exact path, row and unit on each write. Never execute a saved expression.
_WRITE = """(function(){
 let [id,value,write]=REQUEST, m=viewModel.currentSceneView.sceneSettingsViewManager.commonSettingsModel.sourceModel;
 for(let i=0;i<m.rowCount();i++){
    let x=m.data(m.index(i,0),260);
    if(!x)continue;
    for(let j=0;j<x.rowCount();j++){
        let path=x.data(x.index(j,0),258), b=x.data(x.index(j,0),261);
        if(!b)continue;
        for(let l=0;l<b.count();l++){
            let key=path+'#'+j+':'+l;
            if(key!==id && !id.startsWith(key+'.'))continue;
            let u=b.getUnit(l), q=String(u.qml), v=u.value;
            if(/PressButton|BoolImageButton/.test(q))return false;
            if(id!==key){
                let k=id.substring(key.length+1);
                if(!/TweenMachine|Stretch/.test(q) || !Object.keys(v).includes(k)
                    || typeof v[k]!==typeof value || !['number','boolean'].includes(typeof value))return false;
                if(write)v[k]=value;
                return true;
            }
            if(/ColorButton/.test(q)){
                if(!/^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(value))return false;
                if(write)u.setValue(Qt.color(value));
            }else if(/Vector3D/.test(q)){
                let a=value.slice(10,-1).split(',').map(Number);
                if(!value.startsWith('QVector3D(')||a.length!==3||!a.every(Number.isFinite))return false;
                if(write)u.setValue(Qt.vector3d(a[0],a[1],a[2]));
            }else if(typeof v!==typeof value)return false;
            else if(typeof v==='number'){
                let a=u.extraData && u.extraData.MinMaxValue;
                let options=u.extraData && u.extraData.StringsList;
                if(/EnumButtonsGroup/.test(q) && options &&
                   (!Number.isInteger(value)||value<0||value>=options.length))return false;
                if(!isFinite(value) || (a && (value<Number(a[0]) || value>Number(a[1]))))return false;
                if(/Float/.test(q)){if(write)u.setFloatValue(value);}
                else if(!Number.isInteger(value))return false;
                else if(write)u.setValue(value);
            }else if(typeof v==='boolean'||typeof v==='string'){
                if(write)u.setValue(value);
            }else return false;
            return true;
        }
    }
 }
 return false;
})()"""


def _unit(key,value,write):
    request = json.dumps([key,value,write],allow_nan=False)
    return _host._eval(_WRITE.replace('REQUEST',request)) is True


def _setting_plan(target,current):
    if target.keys()!=current.keys():
        raise ValueError('Scene settings schema changed')
    physics = AutoPhysics.settings(details=True)
    lookup = {(r['path'],str(r['index'])):k for k,r in physics.items()}
    changes,units,skipped = {},{},[]
    for key,v in target.items():
        if not differences(v,current[key]):
            continue
        path,index = key.rsplit('#',1)
        match = lookup.get((path,index.split(':')[-1]))
        if match:
            AutoPhysics._valid_setting(match,physics[match],v)
            changes[match] = v
        elif any(x in path.lower() for x in ('dynamic collisions','kinematic collisions')):
            skipped.append(key)
        elif path=='Environment/Equirectangular Map' and v and not Path(v).is_file():
            skipped.append(key)
        elif _unit(key,v,False):
            units[key] = v
        else:
            skipped.append(key)
    return changes,units,skipped


def _shape(layers,ignore_keys=False):
    ignored = ('locked','visible','keys') if ignore_keys else ('locked','visible')
    return [{k:v for k,v in row.items() if k not in ignored} for row in layers]


def _restore_bounds(timeline):
    # A short take can have a native playback range much longer than its data.
    bounds = _core.view_scene().animation_boundary()
    for a,b,left,right in [('first_frame','last_frame','first','last'),
                           ('first_visible_frame','last_visible_frame','visible_first','visible_last')]:
        setattr(bounds,b,max(getattr(bounds,b),timeline[right]))
        setattr(bounds,a,timeline[left])
        setattr(bounds,b,timeline[right])


def _apply_stack(target,old):
    for r,previous in zip(target['layers'],old['layers']):
        if differences(r,previous):
            Animation.configure_additive_layer(r['index'],weight=r['weight'],enabled=r['enabled'])
    if target['current_index']!=old['current_index']:
        Animation.configure_additive_layer(target['current_index'],make_current=True)


def restore(check_only=False,preferences=False):
    if type(check_only) is not bool or type(preferences) is not bool:
        raise ValueError('check_only and preferences must be boolean')
    path = Path(Scene.current()['path']).resolve()
    target = _load(path)
    current = capture()
    legacy = ('cells','display','additive','fulcrums','autoposing','playback','expanded','cameras')
    missing = [k for k in legacy if k not in target and k in current]
    if missing and len(missing)!=len(legacy):
        raise ValueError('Incomplete workspace')
    for k in missing:
        current.pop(k)
    delta = differences(target, current)
    applied = []
    skipped = list(target['opaque_controls'])
    errors = {}
    if not check_only and delta:
        from . import Jobs
        if Jobs.active() or _host.dialog() or current['physics'] or Timeline.playback()['playing']:
            raise RuntimeError('Stop playback, solver and jobs and dismiss dialogs before restoring')
        switch = ('additive' in target and
                  target['additive']['current_index']!=current['additive']['current_index'])
        if target.keys()!=current.keys() or _shape(target['layers'],switch)!=_shape(current['layers'],switch):
            raise ValueError('Workspace schema or animation layers changed')
        timeline = target['timeline']
        size = current['timeline']['frame_count']
        if timeline['frame_count'] != size or Timeline._frame(timeline['frame']) >= size:
            raise ValueError('Invalid workspace frame')
        bounds = ('first','last','visible_first','visible_last')
        for first,last in (bounds[:2],bounds[2:]):
            if Timeline._range(timeline[first],timeline[last])[1]>=2**31-1:
                raise ValueError('Invalid native frame range')
        views = []
        if len(current['views']) == len(target['views']):
            for i,(v,old) in enumerate(zip(target['views'],current['views'])):
                if (v['index'] != i or v['main'] != old['main'] or
                        'Rigging' in (v['mode'],old['mode'])):
                    continue
                cam = v['camera']
                if (v['mode'] not in ('View','AutoPosing','PointController','Controller','Joint','Mesh')
                        or cam['type'] not in ('PERSPECTIVE','ISOMETRIC')):
                    raise ValueError('Unsupported viewport state')
                if differences(cam, old['camera']):
                    for key in ('position','target'):
                        Scene._vector3(cam[key],key)
                    if cam['position'] == cam['target']:
                        raise ValueError('Camera position equals target')
                views.append((i,v,old))
        interval = target['interval']
        frames, ids = interval['frames'], interval['layer_ids']
        if (any(Timeline._frame(i) >= size for i in frames)
                or not set(ids) <= {row['id'] for row in current['layers'] if row['kind']=='layer'}):
            raise ValueError('Invalid workspace interval')
        refs = [row['id'] for row in target['selection']]
        selectable = all(row['type'] != 'tool_object' for row in target['selection'])
        if selectable and any(str(Scene.resolve_object(i)) != i for i in refs):
            raise ValueError('Invalid workspace selection')
        threshold = target['unbaking']['interpolation_difference']
        if type(threshold) not in (float,int) or not .1 <= threshold <= 100:
            raise ValueError('Invalid interpolation threshold')
        selection = _cell_selection(target['cells'],size) if 'cells' in target else None
        if not set(target.get('expanded',[]))<={r['id'] for r in current['layers'] if r['kind']=='folder'}:
            raise ValueError('Invalid workspace folders')
        changes,units,ignored = _setting_plan(target['settings'],current['settings'])
        skipped.extend(ignored)
        if 'additive' in target:
            stack,old_stack = target['additive'],current['additive']
            if ([r['name'] for r in stack['layers']]!=[r['name'] for r in old_stack['layers']]
                    or not -1<=stack['current_index']<old_stack['count']
                    or any(r['index']!=i or not 0<=r['weight']<=1 or type(r['enabled'])!=bool
                           for i,r in enumerate(stack['layers']))):
                raise ValueError('Additive stack changed')
            if any(type(v)!=bool for v in target['autoposing'].values()):
                raise ValueError('Invalid AutoPosing switches')
        rig = target['rig_options']
        if (type(rig['mirror_plane']) is not int or rig['mirror_plane'] not in (0,1,2)
                or type(rig['create_autoposing']) is not bool):
            raise ValueError('Invalid rig options')
        if switch:
            Animation.configure_additive_layer(stack['current_index'],make_current=True)
            try:
                active = sorted(Timeline.layers(),key=lambda row:row['id'])
                if _shape(target['layers'])!=_shape(active):
                    raise ValueError('Target layer keys changed')
                current['layers']=active
            except Exception:
                Animation.configure_additive_layer(old_stack['current_index'],make_current=True)
                raise
            old_stack = Animation.additive_state()
            applied.append('current_index')
        if 'additive' in target and differences(stack,old_stack):
            _apply_stack(stack,old_stack)
            applied.append('additive')
        for row,old in zip(target['layers'],current['layers']):
            if row!=old:
                Timeline.configure_layer(row['id'],locked=row['locked'],visible=row['visible'])
                applied.append('layer/'+row['id'])
        if rig != current['rig_options']:
            Rigging.configure(mirror_plane=rig['mirror_plane'], create_autoposing=rig['create_autoposing'])
            applied.append('rig_options')
        if changes:
            AutoPhysics.configure(changes)
            applied.extend(changes)
        for key,v in units.items():
            try:
                if _unit(key,v,True):
                    applied.append('settings/'+key)
                else:
                    skipped.append(key)
            except _core.CapabilityError as exc:
                errors[key]=str(exc)
        if Animation.inbetweening()['enabled']!=target['inbetweening']:
            Animation.inbetweening(target['inbetweening'])
            applied.append('inbetweening')
        unbake = {k:v for k,v in target['unbaking'].items()
                  if (preferences or k=='interpolation_difference') and '/unbaking/'+k in delta}
        if unbake:
            Unbaking.configure(**unbake)
            applied.extend(unbake)
        if 'playback' in target:
            wanted = {k:target['playback'][k] for k in ('loop','keys_only')}
            if any(current['playback'][k]!=v for k,v in wanted.items()):
                Timeline.playback(**wanted)
                applied.append('playback')
            if target['fulcrums']!=current['fulcrums']:
                AutoPhysics.visualize_fulcrums(target['fulcrums'])
                applied.append('fulcrums')
        if any('/timeline/'+key in delta for key in bounds):
            _restore_bounds(timeline)
            applied.append('range')
        if Timeline.current_frame()!=timeline['frame']:
            Timeline.set_frame(timeline['frame'])
            applied.append('frame')
        if 'autoposing' in target and target['autoposing']!=current['autoposing']:
            if not current['autoposing']['enabled'] and not target['autoposing']['enabled']:
                AutoPosing.set_enabled(True)
            AutoPosing.configure(**target['autoposing'])
            applied.append('autoposing')
        for i,v,old in views:
            if 'cameras' in target and current['cameras'][i]!=target['cameras'][i]:
                if target['cameras'][i] is None:
                    Scene.reset_camera(viewport=i)
                else:
                    Scene.activate_camera(target['cameras'][i],viewport=i)
                applied.append('active_camera_'+str(i))
            if v['mode'] != Scene.viewports()[i]['mode']:
                Scene.set_viewport_mode(v['mode'], viewport=i)
                applied.append('mode_'+str(i))
            if differences(v['camera'],Scene.viewports()[i]['camera']):
                cam = v['camera']
                Scene.set_camera(cam['position'],cam['target'],cam['type'],viewport=i)
                applied.append('camera_'+str(i))
        if 'display' in target:
            for k,old in _display().items():
                row = target['display'][k]
                if row!=old:
                    AutoPhysics.display(k,row['visible'],row['selectable'])
                    applied.append('display/'+k)
        if selectable and _selection() != target['selection']:
            if len(refs)==1 and target['selection'][0]['type']=='AutoPosingHandle':
                _handle(refs[0])
            else:
                _ordered_select(refs)
            applied.append('selection')
        if selection is not None:
            if target['expanded']!=_expanded():
                for folder in reversed(_expanded()):
                    if folder not in target['expanded']:
                        try:
                            Timeline.expand_folder(folder,False)
                        except ValueError as exc:
                            errors['folder/'+folder]=str(exc)
                for folder in target['expanded']:
                    Timeline.expand_folder(folder)
                applied.append('expanded')
            if _cells()!=target['cells']:
                _core.domain_scene().get_layers_selector().set_full_selection_by_parts(selection)
                applied.append('cells')
        elif (ids and frames and frames == list(range(frames[0],frames[-1]+1))
                and (interval != current['interval'] or applied)):
            Timeline.select(frames[0], frames[-1], ids)
            applied.append('interval')
    final = capture() if not check_only and delta else current
    for k in missing:
        final.pop(k,None)
    remaining = differences(target, final)
    return dict(status='partial' if remaining else 'matched_observable', before=delta,
                applied=applied,remaining=remaining,skipped=skipped,errors=errors,
                legacy_missing=missing,preferences=preferences,
                settings=len(target['settings']), tools=len(target['tools']))
