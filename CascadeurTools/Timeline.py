"""时间轴、播放范围和动画轨道。帧编号为 Cascadeur 原生的 0-based 编号。

Sources: bundled csc/domain, csc/view and csc/layers stubs (2026.2.3).
Playback actions use https://cascadeur.com/help/category/301.
"""
from . import _core


def _frame(value, name="frame"):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _range(first, last):
    _frame(first, "first")
    _frame(last, "last")
    if first > last:
        raise ValueError("first must not exceed last (both endpoints are inclusive)")
    return first, last


def _layer_ids(refs, scene, selected=False, writable=False):
    lv = scene.layers_viewer()
    if refs is None:
        ids = (scene.get_layers_selector().all_included_layer_ids()
               if selected else lv.all_layer_ids())
    else:
        refs = [refs] if isinstance(refs, str) else list(refs)
        all_ids = lv.all_layer_ids()
        ids = []
        for ref in refs:
            matches = [item for item in all_ids if str(item) == str(ref)]
            if not matches:
                matches = [item for item in all_ids if lv.layer(item).header.name == ref]
            if len(matches) != 1:
                raise ValueError(f"Layer {ref!r} is missing or ambiguous; use its ID")
            if matches[0] not in ids:
                ids.append(matches[0])
    if writable:
        if not ids:
            raise ValueError("No target layers; provide layer_ids or select timeline layers")
        locked = [str(i) for i in ids if lv.layer(i).is_locked]
        if locked:
            raise ValueError(f"Target layers are locked: {locked}")
    return list(ids)


def current_frame(scene=None):
    """读取当前帧。"""
    return _core.domain_scene(scene).get_current_frame()


def set_frame(frame, scene=None):
    """设置当前帧；不隐式扩展动画数据。"""
    _frame(frame)
    domain = _core.domain_scene(scene)
    size = domain.data_viewer().get_animation_size()
    if frame >= size:
        raise ValueError(f"Frame {frame} is outside animation size {size}; extend it first")
    domain.set_current_frame(frame)
    return {"frame": domain.get_current_frame()}


def info(scene=None):
    """读取当前帧、数据长度、播放/可视范围及轨道数量。"""
    domain = _core.domain_scene(scene)
    bounds = _core.view_scene(scene).animation_boundary()
    return {"frame": domain.get_current_frame(),
            "frame_count": domain.data_viewer().get_animation_size(),
            "first": bounds.first_frame, "last": bounds.last_frame,
            "visible_first": bounds.first_visible_frame,
            "visible_last": bounds.last_visible_frame,
            "layer_count": len(domain.layers_viewer().all_layer_ids())}


def set_range(first, last, visible=True, scene=None):
    """设置闭区间播放范围，可同时调整显示范围；不增删关键帧。"""
    _range(first, last)
    domain = _core.domain_scene(scene)
    if last >= domain.data_viewer().get_animation_size():
        raise ValueError("Playback range exceeds animation data; use extend() first")
    bounds = _core.view_scene(scene).animation_boundary()
    # Expand first so setters never observe a reversed interval.
    bounds.last_frame = max(bounds.last_frame, last)
    bounds.first_frame = first
    bounds.last_frame = last
    if visible:
        bounds.last_visible_frame = max(bounds.last_visible_frame, last)
        bounds.first_visible_frame = first
        bounds.last_visible_frame = last
    return info(scene)


def extend(last_frame, layer_ids=None, scene=None):
    """通过末端关键帧扩展动画长度；已有末端帧保持原状。"""
    _frame(last_frame, "last_frame")
    domain = _core.domain_scene(scene)
    ids = _layer_ids(layer_ids, domain, selected=True, writable=True)
    if last_frame < domain.data_viewer().get_animation_size():
        return {"extended": False, "frame_count": domain.data_viewer().get_animation_size()}
    def change(model, update, updater):
        for item in ids:
            model.layers_editor().set_section(_core.csc().layers.layer.Section(), last_frame, item)
        model.fit_animation_size_by_layers()
    _core.edit("CascadeurTools: extend animation", change, scene=domain)
    return {"extended": True, "frame_count": domain.data_viewer().get_animation_size()}


def layers(scene=None):
    """列出轨道和文件夹，返回稳定 ID，供后续精确选择使用。"""
    domain = _core.domain_scene(scene)
    lv = domain.layers_viewer()
    result = []
    for item_id in lv.all_layer_ids():
        layer = lv.layer(item_id)
        result.append({"id": str(item_id), "name": layer.header.name,
                       "parent": str(layer.header.parent), "kind": "layer",
                       "locked": layer.is_locked, "visible": layer.is_visible,
                       "object_count": len(layer.obj_ids),
                       "keys": list(layer.key_frame_indices())})
    for item_id, folder in lv.folders_map().items():
        result.append({"id": str(item_id), "name": folder.header.name,
                       "parent": str(folder.header.parent), "kind": "folder"})
    return result


def selection(scene=None):
    """读取时间轴选择；frames 为逐帧列表。"""
    domain = _core.domain_scene(scene)
    selector = domain.get_layers_selector()
    return {"layer_ids": [str(i) for i in selector.all_included_layer_ids()],
            "frames": list(selector.selection().all_frame_indices())}


def select(first, last, layer_ids=None, scene=None):
    """选择闭区间；省略 layer_ids 时选择全部轨道。宿主扩大选区时恢复并报错。"""
    _range(first, last)
    domain = _core.domain_scene(scene)
    ids = _layer_ids(layer_ids, domain)
    if not ids:
        raise ValueError("Scene contains no target layers")
    if last >= domain.data_viewer().get_animation_size():
        raise ValueError("Selection exceeds animation data")
    selector = domain.get_layers_selector()
    previous = selector.selection()
    selector.set_full_selection_by_parts(ids, first, last)
    actual = selection(domain)
    if (set(actual['layer_ids']) != set(map(str, ids)) or
            sorted(actual['frames']) != list(range(first, last + 1))):
        selector.set_full_selection_by_parts(previous)
        raise _core.CascadeurError(
            f'Cascadeur changed the requested selection ({len(ids)} layers requested, '
            f'{len(actual["layer_ids"])} selected). Expand collapsed tracks and try again.')
    return actual


def create_layer(name, parent_id=None, position=None, scene=None):
    """创建动画轨道。parent_id 默认根文件夹 ID。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    domain = _core.domain_scene(scene)
    lv = domain.layers_viewer()
    parent = _folder(lv,parent_id)
    if position is not None and (type(position)!=int or not 0<=position<=lv.folder(parent).children_cnt()):
        raise ValueError('Invalid insert position')
    created = []
    def change(model, update, updater):
        created.append(model.layers_editor().create_layer(name, parent, position))
    _core.edit("CascadeurTools: create layer", change, scene=domain)
    return {"id": str(created[0]), "name": name}


def create_folder(name, parent_id=None, with_default_layer=True, scene=None):
    """创建轨道文件夹。"""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    domain = _core.domain_scene(scene)
    lv = domain.layers_viewer()
    parent = _folder(lv,parent_id)
    if with_default_layer is not True:
        raise ValueError('Cascadeur requires at least one track per folder')
    created = []
    def change(model, update, updater):
        created.append(model.layers_editor().create_folder(name, parent, with_default_layer))
    _core.edit("CascadeurTools: create folder", change, scene=domain)
    return {"id": str(created[0]), "name": name}


def configure_layer(layer_id, name=None, locked=None, visible=None, scene=None):
    """修改轨道名称、锁定及可见性。"""
    domain = _core.domain_scene(scene)
    item = _layer_ids([layer_id], domain)[0]
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ValueError("name must be a non-empty string")
    for value in (locked, visible):
        if value is not None and not isinstance(value, bool):
            raise ValueError("locked and visible must be bool or None")
    def change(model, update, updater):
        le = model.layers_editor()
        if name is not None:
            le.set_name(name, item)
        if locked is not None:
            le.set_locked_for_layer(locked, item)
        if visible is not None:
            le.set_visible_for_layer(visible, item)
    _core.edit("CascadeurTools: configure layer", change, scene=domain)
    layer = domain.layers_viewer().layer(item)
    if ((name is not None and layer.header.name!=name) or
            (locked is not None and layer.is_locked!=locked) or
            (visible is not None and layer.is_visible!=visible)):
        raise _core.CascadeurError('Track readback mismatch')
    return {"id": str(item), "updated": True}


def delete_layer(layer_id, require_empty=True, scene=None):
    """删除轨道；默认要求轨道内没有对象。"""
    domain = _core.domain_scene(scene)
    item = _layer_ids([layer_id], domain, writable=True)[0]
    lv = domain.layers_viewer()
    if type(require_empty)!=bool or lv.folder(lv.layer(item).header.parent).children_cnt()==1:
        raise ValueError('Expected bool and a parent with another child')
    if require_empty and (lv.layer(item).obj_ids or any(lv.layer(item).key_frame_indices())):
        raise ValueError("Layer contains objects; move objects first or set require_empty=False")
    if len(domain.layers_viewer().all_layer_ids()) <= 1:
        raise ValueError("Refusing to delete the last animation layer")
    _core.edit("CascadeurTools: delete layer",
               lambda m, u, s: m.layers_editor().delete_layer(item), scene=domain)
    if lv.has_item(item):
        raise _core.CascadeurError('Track still present')
    return {"deleted": str(item)}


def toggle_playback():
    """原始播放菜单动作。循环会阻塞后续 MCP 请求，自动化请用 playback(playing=True)。"""
    return _core.action("Timeline.Play")


def toggle_loop():
    """切换循环播放。"""
    return _core.action("Timeline.Loop mode")


def navigate(destination):
    """导航：first / last / next / previous / next_key / previous_key。"""
    actions = {"first": "To first frame", "last": "To last frame", "next": "Next frame",
               "previous": "Previous frame", "next_key": "Next key frame",
               "previous_key": "Previous key frame"}
    if destination not in actions:
        raise ValueError(f"destination must be one of {list(actions)}")
    return _core.action("Timeline." + actions[destination])


def _folder_layers(rows,folder_id):
    by_id,children = {},{}
    for row in rows:
        i = row['id']
        if i in by_id or row['kind'] not in ('folder','layer'):
            raise ValueError('Invalid track tree')
        by_id[i] = row
        children.setdefault(row.get('parent_id',row.get('parent')),[]).append(i)
    if by_id.get(folder_id,{}).get('kind')!='folder':
        raise ValueError('Unknown folder')
    seen,pending,leaves = set(),[folder_id],[]
    while pending:
        i = pending.pop()
        if i in seen:
            raise ValueError('Track folder cycle')
        seen.add(i)
        if by_id[i]['kind']=='folder':
            pending.extend(children.get(i,[]))
        else:
            leaves.append(i)
    return sorted(leaves)


def _folder(lv,reference):
    folders = lv.folders_map()
    if reference is None:
        return lv.root_id()
    ids = [i for i in folders if str(i)==str(reference)] or [
        i for i,f in folders.items() if f.header.name==reference]
    if len(ids)!=1:
        raise ValueError('Missing or ambiguous folder, use its ID')
    return ids[0]


def folder_info(folder_id,scene=None):
    """Read a folder's ordered children and all descendant track IDs."""
    ds = _core.domain_scene(scene)
    lv = ds.layers_viewer()
    i = _folder(lv,folder_id)
    f = lv.folder(i)
    rows = layers(ds)
    return dict(id=str(i),name=f.header.name,root=i==lv.root_id(),
                children=list(map(str,f.children_ordered())),layer_ids=_folder_layers(rows,str(i)))


def _tree_rows(ds,model):
    lv = ds.layers_viewer()
    folders = lv.folders_map()
    rows = {}
    def visit(i,depth):
        row = len(rows)
        if row>=model.rowCount():
            raise _core.CapabilityError('Timeline rows unavailable')
        is_folder = i in folders
        title = (folders[i] if is_folder else lv.layer(i)).header.name
        index = model.index(row,0)
        if (model.data(index,257)!=title or model.data(index,4353)!=depth
                or bool(model.data(index,4355))!=is_folder):
            raise _core.CapabilityError('Track model differs from scene. Wait for UI refresh.')
        expanded = bool(model.data(index,4352))
        rows[i] = (row,expanded)
        if expanded and is_folder:
            for child in folders[i].children_ordered():
                visit(child,depth+1)
    visit(lv.root_id(),0)
    if model.rowCount()!=len(rows):
        raise _core.CapabilityError('Timeline rows changed')
    return rows


def expand_folder(folder_id,expanded=True):
    """Expand ancestors and set folder expansion by ID in the active timeline."""
    from . import _host
    if type(expanded)!=bool:
        raise ValueError('Expected bool')
    ds = _core.domain_scene()
    lv = ds.layers_viewer()
    i = _folder(lv,folder_id)
    if i==lv.root_id():
        raise ValueError('Cannot collapse or expand the timeline root')
    if not expanded and set(selection(ds)['layer_ids']).intersection(folder_info(i,ds)['layer_ids']):
        raise ValueError('Select tracks outside the folder before collapsing it')
    path = [i]
    while lv.folder(path[-1]).header.parent!=lv.root_id():
        parent = lv.folder(path[-1]).header.parent
        if parent in path:
            raise ValueError('Invalid folder ancestry')
        path.append(parent)
    # A generated rig may reopen with just the collapsed scene root.
    # showExpanded() only reveals rows already marked as expanded.
    path.append(lv.root_id())
    model = _host._eval('viewModel.currentSceneView.timelineViewModel.layersTree.layersModel')
    hidden = model.property('isExpandedHidden')
    if hidden:
        model.showExpanded()
    changed = []
    try:
        for current in reversed(path):
            rows = _tree_rows(ds,model)
            if current not in rows:
                raise _core.CapabilityError('Folder missing after expanding parent. Check the active timeline.')
            row,old = rows[current]
            target = expanded if current==i else True
            if old!=target:
                if target:
                    model.expand(row)
                else:
                    if any(child in rows and rows[child][1] for child in lv.folder(current).children_ordered()):
                        raise ValueError('Collapse expanded child folders first')
                    _host._eval(f'viewModel.currentSceneView.timelineViewModel.layersTree.layersModel.collapse({row})')
                observed = _tree_rows(ds,model).get(current)
                if observed is None or observed[1]!=target:
                    raise _core.CascadeurError('Folder expansion failed')
                changed.append(str(current))
    finally:
        if hidden:
            model.hideExpanded()
    return dict(id=str(i),expanded=expanded,changed=changed)


def select_exact(first,last,layer_ids):
    """Expand only required folder paths and verify exact active timeline tracks and frames."""
    _range(first,last)
    ds = _core.domain_scene()
    ids = _layer_ids(layer_ids,ds)
    if not ids or layer_ids is None or last>=ds.data_viewer().get_animation_size():
        raise ValueError('Provide explicit tracks and a valid interval')
    lv = ds.layers_viewer()
    changed = []
    for i in dict.fromkeys(lv.layer(i).header.parent for i in ids):
        if i!=lv.root_id():
            changed.extend(expand_folder(i)['changed'])
    return dict(select(first,last,ids,ds),expanded=changed)


def configure_folder(folder_id,name=None,locked=None,visible=None,scene=None):
    """Rename a folder and set the lock and visibility of all its tracks."""
    ds = _core.domain_scene(scene)
    lv = ds.layers_viewer()
    i = _folder(lv,folder_id)
    if i==lv.root_id() or all(v is None for v in (name,locked,visible)):
        raise ValueError('Choose a non-root folder and at least one change')
    if name is not None and (not isinstance(name,str) or not name.strip()):
        raise ValueError('Invalid folder name')
    if any(v is not None and type(v)!=bool for v in (locked,visible)):
        raise ValueError('Expected boolean track flags')
    ids = _layer_ids(folder_info(i,ds)['layer_ids'],ds)
    def change(model,update,su):
        le = model.layers_editor()
        if name is not None:
            le.set_name(name,i)
        if locked is not None:
            le.set_locked_for_item(locked,i)
        if visible is not None:
            le.set_visible_for_item(visible,i)
    _core.edit('Configure track folder',change,ds)
    if ((name is not None and lv.folder(i).header.name!=name)
            or any((locked is not None and lv.layer(j).is_locked!=locked)
                   or (visible is not None and lv.layer(j).is_visible!=visible) for j in ids)):
        raise _core.CascadeurError('Track folder properties did not persist')
    return folder_info(i,ds)


def move_item(item_id,parent_id,position=None,scene=None):
    """Move a track or folder by UUID. Reject cycles and moves leaving an empty folder."""
    ds = _core.domain_scene(scene)
    lv = ds.layers_viewer()
    folders = lv.folders_map()
    matches = [i for i in list(folders)+list(lv.all_layer_ids()) if str(i)==str(item_id)]
    if len(matches)!=1 or matches[0]==lv.root_id():
        raise ValueError('Choose one non-root item UUID')
    i = matches[0]
    parent = _folder(lv,parent_id)
    old = (folders[i] if i in folders else lv.layer(i)).header.parent
    if i==parent or (i in folders and lv.is_deep_child(parent,i)):
        raise ValueError('Folder cycle')
    if old!=parent and folders[old].children_cnt()==1:
        raise ValueError('Move would leave an empty folder')
    ids = folder_info(i,ds)['layer_ids'] if i in folders else [str(i)]
    _layer_ids(ids,ds,writable=True)
    if position is not None and (type(position)!=int or not 0<=position<=folders[parent].children_cnt()-(old==parent)):
        raise ValueError('Invalid destination position')
    # The native insertion gap is measured before removing the original item.
    gap=position
    if position is not None and old==parent:
        original=list(folders[parent].children_ordered()).index(i)
        if original==position:
            return dict(id=str(i),parent=str(parent),position=position)
        if original<position:
            gap=position+1
    _core.edit('Move timeline item',lambda m,u,s:m.layers_editor().move_item(i,parent,gap),ds)
    children = list(lv.folder(parent).children_ordered())
    if i not in children or (position is not None and children.index(i)!=position):
        raise _core.CascadeurError('Unexpected order after moving track')
    return dict(id=str(i),parent=str(parent),position=children.index(i))


def delete_folder(folder_id,scene=None):
    """Remove only non-root folders whose descendant tracks are empty, unlocked and unanimated."""
    ds = _core.domain_scene(scene)
    lv = ds.layers_viewer()
    i = _folder(lv,folder_id)
    ids = _layer_ids(folder_info(i,ds)['layer_ids'],ds,writable=True)
    if (i==lv.root_id() or len(ids)>=len(lv.all_layer_ids()) or
            lv.folder(lv.folder(i).header.parent).children_cnt()==1 or
            any(lv.layer(j).obj_ids or any(lv.layer(j).key_frame_indices()) for j in ids)):
        raise ValueError('Would remove populated tracks or leave an empty parent')
    remaining = set(lv.all_layer_ids())-set(ids)
    folders = lv.folders_map()
    order = [i]
    for parent in order:
        order.extend(x for x in folders[parent].children_ordered() if x in folders)
    def remove(model,update,su):
        editor = model.layers_editor()
        for track in ids:
            editor.delete_layer(track)
        for folder in reversed(order):
            if lv.has_item(folder):
                editor.delete_folder(folder)
    _core.edit('Delete empty track folder',remove,ds)
    if lv.has_item(i) or set(lv.all_layer_ids())!=remaining:
        raise _core.CascadeurError('Unexpected track set after deletion')
    return dict(deleted=str(i),layer_ids=list(map(str,ids)))


def playback(playing=None,loop=None,keys_only=None,seconds=3):
    """Read or set native playback. Starting schedules a pause after 0.1–20 seconds for MCP."""
    import json
    from . import _host
    targets = {'loop':loop,'keys_only':keys_only,'playing':playing}
    if any(v is not None and type(v)!=bool for v in targets.values()):
        raise ValueError('Playback switches require bool')
    if type(seconds) not in (int,float) or not .1<=seconds<=20:
        raise ValueError('Choose 0.1–20 seconds')
    def read():
        result = json.loads(_host._eval("""(function(){
            let t=viewModel.currentSceneView.timelineViewModel.topBar.playerContext;
            return JSON.stringify({playing:t.isPlaying,loop:t.isLoopMode,keys_only:t.isKeyPlayMode,
                                   fps:t.fps,speed:t.timeFactor})
        })()"""))
        if any(type(result.get(k))!=bool for k in targets):
            raise _core.CapabilityError('Missing player flags')
        return dict(result,frame=current_frame())
    flags = read()
    for k,v in targets.items():
        if v is not None and flags[k]!=v:
            if k=='playing' and v:
                _schedule_pause(seconds)
            _core.action('Timeline.'+dict(playing='Play',loop='Loop mode',keys_only='Keyframe play')[k])
            flags = read()
            if flags[k]!=v:
                raise _core.CascadeurError('Playback switch did not change: '+k)
    return flags


_preview = globals().get('_preview',{})


def _schedule_pause(seconds):
    from PySide6.QtCore import QTimer
    from . import _host
    path = _core.view_scene().get_path_name()
    timer = QTimer(_host._window())
    timer.setInterval(40)
    import time
    end = time.monotonic()+seconds
    event = dict(status='scheduled',frames=[],seconds=seconds)
    _preview.clear()
    _preview.update(report=event)
    def sample():
        try:
            if _preview.get('report') is not event or _core.view_scene().get_path_name()!=path:
                event['status']='scene_changed'
            else:
                state = playback()
                event['frames'].append(state['frame'])
                if not state['playing']:
                    event['status']='stopped'
                elif time.monotonic()>=end:
                    event['status']='paused' if not playback(False)['playing'] else 'failed'
                else:
                    return
        except Exception as exc:
            event.update(status='failed',error=str(exc))
        timer.stop()
        timer.deleteLater()
    timer.timeout.connect(sample)
    timer.start()


def playback_report():
    """Return sampled frame numbers and stop reason of the most recent timed preview."""
    return dict(_preview.get('report',{'status':'none'}))


def jump_key(direction,layer_ids=None,wrap=False,scene=None):
    """Jump to previous/next/first/last key in the union of supplied or selected tracks."""
    ds = _core.domain_scene(scene)
    ids = _layer_ids(layer_ids,ds,selected=True)
    keys = sorted({f for i in ids for f in ds.layers_viewer().layer(i).key_frame_indices()})
    if type(wrap)!=bool or direction not in ('first','last','previous','next') or not keys:
        raise ValueError('Specify direction and nonempty tracks')
    f = current_frame(ds)
    if direction in ('first','last'):
        dest = keys[0 if direction=='first' else -1]
    elif direction=='next':
        dest = next((k for k in keys if k>f),keys[0] if wrap else f)
    else:
        dest = next((k for k in reversed(keys) if k<f),keys[-1] if wrap else f)
    actual = set_frame(dest,ds)['frame']
    if actual!=dest:
        raise _core.CascadeurError('Frame jump failed')
    return dict(before=f,frame=actual,changed=actual!=f)
