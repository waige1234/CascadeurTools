# 函数速查

由 ct.catalog(details=True) 生成。先给 `ct.catalog` 传入 `names_only=True` 筛选名称，再用 `ct.help` 看参数。提交请求前可用 `ct.validate` [离线预检](README.md#离线预检与精简查询)。

[Live Link 独立接口](LiveLinkPreview.md)需直接导入。短片用 `LiveLinkPlayback.play` 的 `paced=True`，同机姿势编辑用 `listen_edits` 和 `send_edits`，外部端口检查用 `LiveLinkHost.audit`。这些操作不进入通用批处理目录。

## Scene

- `Scene.actions(query=None, limit=100, offset=0)` — Search the source-backed action catalog without dumping every action.
- `Scene.activate(scene)` — Activate a scene by tab index or native view/domain scene.
- `Scene.activate_camera(reference, viewport=None, scene=None)` — Activate a scene camera by unique name or ID.
- `Scene.assets(limit=50, offset=0, scene=None)` — Page asset IDs, native type, external link flags and mesh vertex counts.
- `Scene.cameras(scene=None, viewport=None)` — List scene cameras with active status for the requested viewport.
- `Scene.clear_selection(scene=None)` — Clear object selection.
- `Scene.close(scene=None, discard=False)` — Close one tab. discard=False preserves Cascadeur's unsaved-work prompt.
- `Scene.copy(scene=None)` — Copy selected scene objects to Cascadeur's scene clipboard.
- `Scene.current(scene=None)` — Return compact information about the active or supplied scene.
- `Scene.delete(references, scene=None)` — Delete explicitly identified model objects and regenerate the update graph.
- `Scene.environment()` — Report native build, licenses and runtime tool names.
- `Scene.frame_points(points, viewport=None, scene=None)` — Fit viewport camera to a nonempty list of world-space XYZ points.
- `Scene.info(scene=None)` — Return the compact scene overview (alias of current).
- `Scene.list_scenes()` — List open scene tabs with zero-based indices for activate/close.
- `Scene.memory_guard(*, limit_mib=6000, reserve_mib=1536, apply=False, private_limit_mib=12288, compact=False, menus=False)` — Check resident and private budgets. Opt in to idle collection and process heap compaction.
- `Scene.mesh_points(reference, frame=None, offset=0, limit=0, scene=None)` — Evaluate skinned mesh positions, bounds and optional vertex page at one frame.
- `Scene.new(activate=True)` — Create a new scene tab, optionally making it active.
- `Scene.objects(type_name=None, name=None, selected=False, limit=100, offset=0, scene=None)` — List objects; name is a case-sensitive glob, type_name is an exact type.
- `Scene.open_file(path, *, private_limit_mib=12288)` — Load a .casc file through DataSourceManager, including auxiliary data.
- `Scene.paste(scene=None)` — Paste Cascadeur's scene clipboard into this scene.
- `Scene.redo()` — Dispatch Redo in the active scene.
- `Scene.rename(reference, name, scene=None)` — Rename an object in one undoable edit.
- `Scene.reset_camera(viewport=None, scene=None)` — Reset the selected viewport's camera.
- `Scene.resolve_object(reference, scene=None)` — Resolve an existing object ID or unique exact name to a native ObjectId.
- `Scene.restore_workspace(check_only=False, preferences=False)` — Audit or restore the active scene from a trusted workspace sidecar after opening.
- `Scene.run_action(action_id)` — Dispatch a documented menu action ID in the active scene.
- `Scene.save(scene=None)` — Save an already named scene; use save_as for an unnamed scene.
- `Scene.save_as(path, overwrite=False, scene=None, backend='direct')` — Save to an explicit .casc path, checking the resulting file.
- `Scene.save_workspace(path, overwrite=False)` — Save the active .casc plus a SHA-256-bound .casc.tools.json of observable state.
- `Scene.select(references, mode='replace', scene=None)` — Select object IDs/names; mode is replace/add/remove/toggle/single.
- `Scene.select_all(scene=None)` — Select every model object in this scene.
- `Scene.selection(scene=None)` — Describe current selection, including tool objects when present.
- `Scene.set_camera(position=None, target=None, camera_type=None, viewport=None, scene=None)` — Set viewport camera world position/target and PERSPECTIVE/ISOMETRIC type.
- `Scene.set_viewport_mode(mode, viewport=None, scene=None)` — Set View/AutoPosing/PointController/Controller/Joint/Mesh/Rigging mode.
- `Scene.setting(key, value_type='float', scene=None)` — Read application settings, or per-scene settings using a [section, key] pair.
- `Scene.tools()` — List tools actually registered in the running application.
- `Scene.undo()` — Dispatch Undo in the active scene; action dispatch is not proof of change.
- `Scene.viewports(scene=None)` — Inspect viewport modes and camera positions without changing them.
- `Scene.workspace_state()` — Read scene settings, viewport, tracks, playback, selection and tool state.

## Skeleton

- `Skeleton.bone_ids()` — Read the actual Sf3Joint index and import/export flags by owner UUID.
- `Skeleton.create_joint(name, position=(0, 0, 0), parent=None, scene=None)` — Create a real joint with Transform/Joint/FBX behaviours at world position.
- `Skeleton.delete(references, include_descendants=False, scene=None)` — Delete explicitly resolved objects. Existing child links must be handled first.
- `Skeleton.hierarchy(root=None, scene=None)` — Return flat parent links (all objects or one inclusive subtree).
- `Skeleton.import_bone_ids(path, *, confirm=False)` — Load a CascadeurTools JSON list into unassigned Sf3Joint slots. Never replace existing IDs.
- `Skeleton.info(reference, scene=None)` — Return identity, parent, direct children and behaviour names.
- `Skeleton.joints(name_contains=None, limit=100, offset=0, scene=None)` — List joints by Joint behaviour, including imported joints of other types.
- `Skeleton.objects(behaviour=None, name_contains=None, limit=100, offset=0, scene=None)` — Page through model objects, optionally filtered by behaviour and name.
- `Skeleton.rename(reference, name, scene=None)` — Rename one object in an undoable edit.
- `Skeleton.reparent(children, parent=None, scene=None)` — Reparent using the bundled hierarchy implementation and scale compensation.
- `Skeleton.resolve(reference, scene=None)` — Resolve an object; duplicate names are errors, never arbitrary matches.
- `Skeleton.resolve_many(references, scene=None)` — Resolve a sequence; None means selected model objects, not tool handles.

## Rigging

- `Rigging.add_elements(joint_pairs, options=None, allow_warnings=False, scene=None)` — Build prototype elements from explicit [[start_joint,end_joint_or_null]].
- `Rigging.auto_rig(path=None, content=None, overrides=None, allow_hinge_warnings=False, create_autoposing=None, use_bind_pose=False, *, free_knees='hinge', free_elbows='hinge')` — Build a rig, optionally using a skinned biped's rest pose and checking its motion.
- `Rigging.bind_plan(path=None, content=None, overrides=None)` — Preview biped skin, hinge directions and static props for use_bind_pose=True.
- `Rigging.build_from_json(path=None, data=None, allow_warnings=False, scene=None)` — Build a final rig using the installed RigBuilder JSON schema.
- `Rigging.configure(mirror_plane=None, create_autoposing=None, axis_after_qrt=None, scene=None)` — Set documented Quick Rig options; plane/axis use native integer enums.
- `Rigging.create_from_template(path=None, content=None, scene=None)` — Dispatch Quick Rig creation in rig mode after checking all assignments.
- `Rigging.enter(rig=None, point_color=(0, 0.5, 0), scene=None)` — Enter rig mode for an explicit rig, or the sole rig/skeleton in scene.
- `Rigging.finish(functions_enabled=True, change_view_mode=False, scene=None)` — Generate the finished rig and leave rig mode in one checked edit.
- `Rigging.infer_template(overrides=None, scene=None)` — Choose a matching installed rig, else infer 21 biped slots by alias and hierarchy.
- `Rigging.load_template(path=None, content=None, scene=None)` — Load Quick Rig assignments into the editor; use match_template to check paths.
- `Rigging.match_template(path=None, content=None, scene=None)` — Read-only Quick Rig check: unique joint name and parent path suffix per slot.
- `Rigging.open_quick_rigging(scene=None)` — Show the native Quick Rigging editor.
- `Rigging.rebuild_rig(backup_path, rig=None, tolerance=0.01)` — Regenerate one existing rig through native rig mode, preserving an independent pre-edit backup.
- `Rigging.removal_plan(rig=None, scene=None)` — Inspect rig ownership, links to surviving objects and unsafe deletion conditions without editing.
- `Rigging.remove_rig(backup_path, rig=None, tolerance=0.01)` — Back up to new files, remove only the audited rig on a working copy and verify all joint frames.
- `Rigging.restore_rig(definition, allow_warnings=False, tolerance=0.01, verify_only=False)` — Restore a trusted .rig.json on its matching unrigged copy, or verify a rebuilt copy.
- `Rigging.save_template(path, overwrite=False, scene=None)` — Write the current Quick Rig template to disk.
- `Rigging.status(scene=None)` — Inspect rig-mode state and available rig/prototype objects.
- `Rigging.template(scene=None)` — Read current Quick Rig template as JSON if available, otherwise raw text.

## Controller

- `Controller.bind_group(index, references=None, pivot=None, replace=False)` — Save selected or named model objects to a native slot. Occupied slots require replace=True.
- `Controller.clear_group(index)` — Remove a single selection group and verify all other memberships and pivots.
- `Controller.configure(references, visible=None, selectable=None, translate=None, rotate=None, scale=None, frame=None, scene=None)` — Batch edit display and manipulator locks in one undo step, creating missing XYZ bindings.
- `Controller.constrain(driver, target, kind='transform')` — Create a transform or look_at constraint on two independent, unparented transform helpers.
- `Controller.constraint(target, active=None, frame=None, update_on_frame=None)` — Read or set native constraint activation and optional static frame-update flag.
- `Controller.groups()` — Read native selection groups. Slots 10..19 and 20..29 are the two additional banks.
- `Controller.kinematics(references, mode=None, frame=None, scene=None)` — Read or set IK/FK/GR on the owning tracks' existing keys and following intervals.
- `Controller.list_controllers(kind=None, name_contains=None, limit=100, offset=0, scene=None)` — List controllers by observed behaviours; kind may also be a behaviour name.
- `Controller.locks(reference, frame=None, scene=None)` — Read manipulator XYZ flags. None denotes an unbound channel.
- `Controller.point_constraint(point, driver, operation='add', spherical=False)` — Add or remove a named point constraint. Legacy enable/disable edits only the current key.
- `Controller.point_constraints(point)` — List actual named constraint drivers. Legacy rigs also expose a current key index.
- `Controller.properties(reference, behaviour=None, frame=None, scene=None)` — Inspect actual properties with types, IDs and values for every behaviour.
- `Controller.recall_group(index, multi=False)` — Use native SingleSelect or MultiSelect. Return the actual model selection.
- `Controller.select(references, mode='replace', scene=None)` — Select existing controllers/objects, with replace/add/remove mode.
- `Controller.select_boxes(references)` — Convert explicit rig selections to related box controllers using the installed command.
- `Controller.set_locks(reference, translate=None, rotate=None, scale=None, frame=None, scene=None)` — Set ManipulatorLocker channels; supply booleans or native XYZ flags.
- `Controller.set_mode(mode)` — Set and read back the active viewport mode without entering rig editing.
- `Controller.set_property(reference, behaviour, property_name, value, frame=None, scene=None)` — Set bound Data, Setting or String properties; structural links are read-only here.
- `Controller.set_selectable(reference, selectable, frame=None, scene=None)` — Set Basic.selectable boolean; custom_selectable is a separate policy enum.
- `Controller.set_visible(reference, visible, frame=None, scene=None)` — Set Basic.visibility: False=0 hidden, True=2 normal/default visibility.

## Pose

- `Pose.apply(snapshot, frame=None, mapping=None, match='id', scene=None)` — Apply a snapshot; mapping maps original ID/name to target object refs.
- `Pose.capture(references=None, frame=None, space='local', scene=None)` — Capture actual channels. Controls without local transforms use labelled global space.
- `Pose.capture_character(rig=None, frame=None, scene=None)` — Capture all bound transforms of one RigInfo and its joints, independent of selection.
- `Pose.check_position(reference, target, frame=None, space='global', tolerance=0.0001, scene=None)` — Read the evaluated position and check Euclidean distance in scene units without writing.
- `Pose.compare_character(snapshot, frame=None, tolerance=0.01, scene=None)` — Compare every channel against this rig. Rotation errors are sign-invariant degrees.
- `Pose.get_transform(reference, frame=None, space='global', scene=None)` — Read bound transforms in requested space. Omit absent channels on partial controls.
- `Pose.load(path, frame=None, mapping=None, match='name', scene=None)` — Load a previously saved pose file and apply it.
- `Pose.load_character(path, frame=None, insert_keys=False, tolerance=0.01, scene=None)` — Validate identity, apply the saved character pose and return measured errors.
- `Pose.mirror(references=None, interval=False)` — Mirror selected objects on the current frame or selected interval and measure transform changes.
- `Pose.mirror_plane(normal=None, point=None, through=None)` — Read or set native mirror plane by normal and point, or three world-space points.
- `Pose.read_data(reference, behaviour, property_name, frame=None, scene=None)` — Read bound data in its declared Static/Animation mode, retaining rotation metadata.
- `Pose.restore_character(snapshot, frame=None, insert_keys=False, tolerance=0.01, scene=None)` — Restore a full pose on the same rig and verify all channels. Missing keys require opt-in.
- `Pose.save(path, references=None, frame=None, space='local', overwrite=False, scene=None)` — Save a JSON pose file; refuse existing files unless overwrite=True.
- `Pose.save_character(path, rig=None, frame=None, overwrite=False, scene=None)` — Write a full JSON pose. Use load_character for the same persisted rig.
- `Pose.set_transform(reference, position=None, rotation=None, scale=None, euler=None, frame=None, space='global', scene=None, scale_space='local')` — Set position/rotation in space; scale in scale_space='local' only.
- `Pose.set_transforms(transforms, frame=None, scene=None)` — Apply [{object,space,position?,rotation?,scale?,euler?}] in one undo step.
- `Pose.place_point(reference, target, frame=None, *, tolerance=0.0001, passes=12, apply=False)` — 预览或在单次撤销事务中迭代定位已打键的人物 Point，返回最终世界坐标及残差。
- `Pose.translate(references, offset, frame=None, space='global', scene=None)` — Offset several objects' positions in one edit.
- `Pose.write_data(reference, behaviour, property_name, value, frame=None, scene=None)` — Write a bound data channel with native-type/storage validation.

## Keyframe

- `Keyframe.bake(first, last, step=1, layer_ids=None, scene=None)` — 在范围内按步长添加关键帧；以当前已求值的逐帧动画为输入。
- `Keyframe.clear_custom_tangents(selected_interval=False)` — 派发 UI 清除动作。要确认各轨道切线及权重，请使用 reset_tangents。
- `Keyframe.configure(frame, layer_ids=None, interpolation=None, ik_fk=None, fixation=None, tangents=None, left_weight=None, right_weight=None, scene=None)` — 修改已有关键帧及其后区间。枚举使用原生名称，例如 BEZIER、IK、Free。
- `Keyframe.curve(reference, first, last, space='global', scene=None)` — Sample evaluated positions, rotations, one-frame displacement and angular step in degrees.
- `Keyframe.edit_sections(first, last, changes, layer_ids=None, scene=None)` — Patch existing keys in [first,last] and/or their outgoing intervals, verifying metadata.
- `Keyframe.graph_tangents(first, last, reset=False, channels=None)` — Inspect or clear custom graph velocities for the selected object's named scalar channels.
- `Keyframe.insert(frames, layer_ids=None, scene=None)` — 在选定轨道插入关键帧并保留已有插值；帧必须处于已有动画内。
- `Keyframe.list_keys(layer_ids=None, first=None, last=None, details=False, scene=None, *, summary=False)` — 读取轨道关键帧。details 含插值和切线，summary 只返回各轨道键数和首尾帧。
- `Keyframe.menu_section(field, value, layer_ids, first, last=None)` — Apply an explicit native timeline menu choice to keys, inclusive. Leaves the new selection active.
- `Keyframe.remove(frames, layer_ids=None, scene=None)` — 删除关键帧 section，保留 0 帧；不压缩时间轴。
- `Keyframe.reset_tangents(first, last=None, layer_ids=None, scene=None)` — Reset key tangent mode and both velocity weights to native defaults, with readback.
- `Keyframe.set_interpolation(first, last, interpolation, layer_ids=None, scene=None)` — 修改 [first,last) 中已有 section 的插值，区间两端需已存在关键帧。

## Timeline

- `Timeline.configure_folder(folder_id, name=None, locked=None, visible=None, scene=None)` — Rename a folder and set the lock and visibility of all its tracks.
- `Timeline.configure_layer(layer_id, name=None, locked=None, visible=None, scene=None)` — 修改轨道名称、锁定及可见性。
- `Timeline.create_folder(name, parent_id=None, with_default_layer=True, scene=None)` — 创建轨道文件夹。
- `Timeline.create_layer(name, parent_id=None, position=None, scene=None)` — 创建动画轨道。parent_id 默认根文件夹 ID。
- `Timeline.current_frame(scene=None)` — 读取当前帧。
- `Timeline.delete_folder(folder_id, scene=None)` — Remove only non-root folders whose descendant tracks are empty, unlocked and unanimated.
- `Timeline.delete_layer(layer_id, require_empty=True, scene=None)` — 删除轨道；默认要求轨道内没有对象。
- `Timeline.expand_folder(folder_id, expanded=True)` — Expand ancestors and set folder expansion by ID in the active timeline.
- `Timeline.extend(last_frame, layer_ids=None, scene=None)` — 通过末端关键帧扩展动画长度；已有末端帧保持原状。
- `Timeline.folder_info(folder_id, scene=None)` — Read a folder's ordered children and all descendant track IDs.
- `Timeline.info(scene=None)` — 读取当前帧、数据长度、播放/可视范围及轨道数量。
- `Timeline.jump_key(direction, layer_ids=None, wrap=False, scene=None)` — Jump to previous/next/first/last key in the union of supplied or selected tracks.
- `Timeline.layers(scene=None)` — 列出轨道和文件夹，返回稳定 ID，供后续精确选择使用。
- `Timeline.move_item(item_id, parent_id, position=None, scene=None)` — Move a track or folder by UUID. Reject cycles and moves leaving an empty folder.
- `Timeline.navigate(destination)` — 导航：first / last / next / previous / next_key / previous_key。
- `Timeline.playback(playing=None, loop=None, keys_only=None, seconds=3)` — Read or set native playback. Starting schedules a pause after 0.1–20 seconds for MCP.
- `Timeline.playback_report()` — Return sampled frame numbers and stop reason of the most recent timed preview.
- `Timeline.select(first, last, layer_ids=None, scene=None)` — 选择闭区间；省略 layer_ids 时选择全部轨道。宿主扩大选区时恢复并报错。
- `Timeline.select_exact(first, last, layer_ids)` — Expand only required folder paths and verify exact active timeline tracks and frames.
- `Timeline.selection(scene=None)` — 读取时间轴选择；frames 为逐帧列表。
- `Timeline.set_frame(frame, scene=None)` — 设置当前帧；不隐式扩展动画数据。
- `Timeline.set_range(first, last, visible=True, scene=None)` — 设置闭区间播放范围，可同时调整显示范围；不增删关键帧。
- `Timeline.toggle_loop()` — 切换循环播放。
- `Timeline.toggle_playback()` — 原始播放菜单动作。循环会阻塞后续 MCP 请求，自动化请用 playback(playing=True)。

## AutoPosing

- `AutoPosing.state()` — 返回自动姿势开关、两种显示状态及单个已选手柄的锁。
- `AutoPosing.enabled()` / `AutoPosing.set_enabled(value)` — 查询或明确设定开关。
- `AutoPosing.configure(enabled=None, fingers=None, additional_points=None)` — 批量设置及回读。
- `AutoPosing.handles()` — 发现当前手柄及唯一可匹配的模型点。
- `AutoPosing.locks(references=None, first=None, last=None)` — 逐手柄逐帧检查锁。
- `AutoPosing.set_locked(references, locked, first=None, last=None, insert_keys=False)` — 只改变目标不同的帧。
- `AutoPosing.solve(targets, tolerance=0.01)` — 锁定多点、求解并返回世界位置残差。

- `AutoPosing.activate(mapping, scene=None)` — Restore tool state with explicit old->new model object mapping.
- `AutoPosing.add(references=None, scene=None)` — Create AutoPosing for explicit/current rig selection using a Session.
- `AutoPosing.auto_unlock(mute_certain_errors=False)` — 原生自动判断锁定，强制解锁请用 set_locked。
- `AutoPosing.deactivate(references, scene=None)` — Deactivate AutoPosing state associated with explicit model objects.
- `AutoPosing.links(limit=100, offset=0, scene=None)` — List underlying objects carrying AutoPosingLink; these are model objects.
- `AutoPosing.toggle()` — Dispatch the AutoPosing menu toggle; not an idempotent enable call.
- `AutoPosing.toggle_additional_points()` — Toggle display of additional AutoPosing points.
- `AutoPosing.toggle_fingers()` — Toggle display of finger controls.
- `AutoPosing.toggle_lock(interval=False)` — Toggle lock on selected AutoPosing handles, optionally across interval.
- `AutoPosing.update(scene=None)` — 对当前选择运行原生自动姿势求解，输入点也可能移动。

## AutoPhysics

- `AutoPhysics.apply(mode='all')` — Apply a ready physics preview ('all' or 'keys') without coordinate clicks.
- `AutoPhysics.apply_ballistic(handle, orientation=False, fixation=None, snap_centers=True)` — Apply the selected native ballistic, measuring COM error and point motion before/after.
- `AutoPhysics.ballistic(operation='add', *, solver=None, first=None, last=None, fixation=None, center=None, insert_keys=False)` — Dispatch a native ballistic command or explicitly solve a fixed pose with solver='point_masses'.
- `AutoPhysics.bodies(center=None, frame=None, scene=None)` — List linked bodies, masses, ellipsoid dimensions and measured world transforms.
- `AutoPhysics.capabilities()` — 报告 native API 与菜单命令的区别。
- `AutoPhysics.clear_fulcrum_points(scene=None)` — 关闭支撑点可视化。逐帧排除支撑请用 set_fulcrum(...,'NotFulcrum')。
- `AutoPhysics.configure(changes)` — Prevalidate settings, write with readback and restore on failure. Pass result['before'] to undo.
- `AutoPhysics.configure_bodies(references, changes, scene=None)` — Set static mass, positive ellipsoid radii, friction or bounciness for specified bodies.
- `AutoPhysics.configure_frames(changes, first=None, last=None, center=None, scene=None)` — Set per-frame solver controls including priority_frame without toggling the preview.
- `AutoPhysics.configure_points(references, changes, first=None, last=None, allow_static=False, scene=None)` — Write per-point controls on an inclusive range, including nonkeys, and check every value.
- `AutoPhysics.create_ballistic(first, last, center=None, layer_ids=None)` — Create a native ballistic on a selected COM and interval. Confirm the command via the host log.
- `AutoPhysics.display(component, visible=None, selectable=None)` — Query or set visible/selectable for one component in the active viewport mode.
- `AutoPhysics.enabled()` — Read the active scene's AutoPhysics toolbar switch (not solver completion).
- `AutoPhysics.fit_ballistic(first, last, center=None, insert_keys=False)` — Fit all intermediate COM samples to gravity with fixed endpoints. Optional bake of missing rig keys.
- `AutoPhysics.frame_settings(first=None, last=None, center=None, scene=None)` — Read priority, frame weight, rotation blending and jerk channels on each frame.
- `AutoPhysics.free_rotation(first, last, fixation, center=None, insert_keys=False)` — Approximate torque-free rotation about the COM with point masses, holding the fixation pose.
- `AutoPhysics.freeze(value=True)` — Freeze or resume an active preview, idempotently.
- `AutoPhysics.fulcrum_keys(first, last, enabled=True, layer_ids=None, scope='both', scene=None)` — Change existing key and/or following interval fixation. Scope is key, interval or both.
- `AutoPhysics.inertia_tensor(masses, positions, center)` — 使用原生质量/位置惯性张量计算；长度单位沿用场景单位。
- `AutoPhysics.mass_properties(frame=None, center=None, scene=None)` — Compute weighted COM and point-mass inertia, plus a uniform-ellipsoid estimate when available.
- `AutoPhysics.momentum(first, last, center=None, scene=None)` — Sample linear and orbital angular momentum, point kinetic energy and COM velocity per frame.
- `AutoPhysics.move_center(position=None, rotation=None, frame=None, center=None, insert_keys=False)` — Drive the whole character via the COM controller. Rotation is global quaternion [w,x,y,z].
- `AutoPhysics.point_settings(references=None, frame=None, scene=None)` — Read support groups and per-point physical controls. Default lists all fulcrum points.
- `AutoPhysics.set_enabled(value)` — Set the visible switch idempotently, checking its observed state.
- `AutoPhysics.set_fulcrum(references, mode, first=None, last=None, scene=None)` — Set exact point state Fulcrum / Enforce / NotFulcrum independently of track fixation.
- `AutoPhysics.set_priority_frame()` — 将当前帧设为自动物理优先帧。
- `AutoPhysics.settings(group=None, details=False)` — Read physics settings by group. details=True includes types, paths and limits.
- `AutoPhysics.show_fulcrum_points()` — 执行官方 Show all fucrum points（官方 ID 保留拼写）动作。
- `AutoPhysics.snap()` — 请求应用物理结果；弹窗确认后回读。Only keys 也可能改变中间帧位置。
- `AutoPhysics.state()` — Read preview, freeze, fulcrum visualization, gravity per frame and Pro availability.
- `AutoPhysics.support(first, last, references=None, center=None, floor=0.0, tolerance=0.1, scene=None)` — Estimate floor support from sphere height, speed and point state. No solver contact claims.
- `AutoPhysics.toggle()` — 切换自动物理；优先用 set_enabled 设定明确目标。
- `AutoPhysics.toggle_display(component)` — 切换自动物理显示：ghosts / fulcrum_points / trajectories。
- `AutoPhysics.toggle_frozen()` — 切换自动物理冻结。
- `AutoPhysics.trajectory(first, last, center=None, scene=None)` — Compare evaluated COM to an endpoint-constrained Y-up parabola in scene units per frame.
- `AutoPhysics.turn_off(scene=None)` — Active scene: verify toolbar switch; background tabs use native editor only.
- `AutoPhysics.visualize_fulcrums(value=True)` — Set the independent all-fulcrum visualizer while physics is off.

## Unbaking

- `Unbaking.capabilities()` — 说明此版本公开接口的边界；不伪造阈值写入或同步完成状态。
- `Unbaking.run(mode='full')` — 选中人物轨道及至少两帧，执行 full / keys / interpolation。
- `Unbaking.configure(interpolation_difference=None, fingers_difference=None, ik_preference=None, clamp_preference=None)` — 写入并回读，后三项为应用偏好。

- `Unbaking.settings(scene=None)` — 读取反烘焙误差、手指误差、IK 偏好和插值偏好。
- `Unbaking.reduce(layer_ids, first, last, *, mode='preserve', position=None, rotation=None, scale=0.0001, scalar=0.001, protected=None, max_gap=None, apply=False, bezier_fk=False, repair_passes=0)` — 可选混合贝塞尔减键和 1–4 轮超差区间修复，每轮核验整段。

## Jobs

- `Jobs.active()` — Inspect without advancing a solver or dispatching an operation.
- `Jobs.cancel(job_id)` — Stop monitoring only; does not undo dispatched native work.
- `Jobs.history(limit=10)` — Recent terminal receipts, newest first. Retained in this host process only.
- `Jobs.start(kind, mode=None, timeout=120, **options)` — Start physics or ragdoll (all/keys), unbaking or rig. Poll status(job_id).
- `Jobs.status(job_id)` — Advance one phase on a separate idle call; only report observed changes as completed.
- `Jobs.submit(op, checks, args=None, stable=2, timeout=120)` — Dispatch one catalog operation once. Verify all check paths over consecutive idle polls.

## Animation

- `Animation.add_additive_layer(scene=None)` — 添加叠加动画层。
- `Animation.additive_layers(scene=None)` — 读取叠加动画层数量和当前索引。
- `Animation.additive_state()` — Active scene layers in native order, base -1. Weight and enabled come from Qt.
- `Animation.apply_tween(target='average', factor=0.5, selected_interval=False, hard=False, only_keys=True, settings=None)` — Run native Tween Machine on selected objects and measure evaluated transforms.
- `Animation.channels(object_id, scene=None)` — 读取对象所有数据通道的 ID、名称及静态/动画模式。
- `Animation.configure_additive_layer(index, weight=None, enabled=None, make_current=False, scene=None)` — 用 0 到 1 的权重配置叠加层，索引 -1 只用于切回基础层。
- `Animation.copy_frames(first, last, target_first, layer_ids=None, move=False, overwrite=False, scene=None)` — 复制逐帧数据及 section 元数据；move=True 同时移除源 section。
- `Animation.cycle(first, last, mode='plain', layer_ids=None)` — Create plain/position/position_rotation cycles or remove intersecting cycles.
- `Animation.cycle_zones(first, last, layer_ids)` — Read active and inactive frame numbers using layer-scoped viewers, without borrowing cycle records.
- `Animation.cycles(first, last, layer_ids=None)` — Query native cycle intersections per track without retaining borrowed cycle objects.
- `Animation.edit_selection(operation)` — 对当前 UI 选区执行已核实的动画编辑命令，返回 dispatched。
- `Animation.fix_foot(references, first, last, mode='native', layer_ids=None, tolerance=0.01)` — Native cleaning, keep_keys or pin. Pin aligns XZ at existing keys to the first frame.
- `Animation.foot_slide(references, first, last)` — Measure horizontal drift, longest path and peak step over an explicit contact interval.
- `Animation.inbetween_cleanup(enabled=None)` — Read or set the active scene's Use Fulcrum Motion Clearing option for inbetweening.
- `Animation.inbetweening(enabled=None, scene=None)` — 读取或明确设置自动补间更新，避免状态未知时反复 toggle。
- `Animation.interpolate(first, last, method='AI', layer_ids=None)` — Set automatic interpolation and verify section modes without inserting extra keys.
- `Animation.merge_additive_layers(backup_path=None)` — Flatten the stack into the active base. Optional new .casc backup, undo is unreliable.
- `Animation.merge_tracks(layer_ids)` — Merge explicitly named whole tracks, verifying object membership and key coverage.
- `Animation.move_additive_layer(index, direction)` — Move a stacked layer one row up/down in the UI. Native indices change.
- `Animation.move_frames(first, last, direction, layer_ids=None)` — Move a keyed block one frame left or right without replacing adjacent keys.
- `Animation.remove_additive_layer(index)` — Remove one specified stacked layer (including its edits), never the base.
- `Animation.remove_frame_after(frame, layer_ids=None)` — Compress the interval following frame by one tick. Refuse adjacent key collisions.
- `Animation.rename_additive_layer(index, name)` — Rename a stacked layer by native index, keeping the base protected.
- `Animation.resize_interval(first, last, length, layer_ids=None)` — Resize a keyed selection from its left edge, length includes both endpoints.
- `Animation.reverse(first, last, layer_ids=None)` — Reverse a contiguous selection using the installed script, then check each reflected key.
- `Animation.sample(data_ids, first, last, step=1, scene=None)` — 读取通道求值结果；静态值重复到请求的各帧，不移动播放头。
- `Animation.set_channel(data_id, value, frames=None, scene=None)` — 设置原生通道数据并运行更新。向量/矩阵列表按现有 numpy dtype 转换。
- `Animation.tween(target='average', selected_interval=False, hard=False)` — 执行 Tween Machine：average/inertial/interpolation/inverse_inertial/next/previous。
- `Animation.tween_settings()` — Read current Tween Machine defaults. Per-call overrides do not change UI preferences.

## Retarget

- `Retarget.bone_map(clip, rig=None, overrides=None, reference_frame=None, scene=None)` — Build and validate portable source/target joint pairs. Override target slots by path/name/UUID.
- `Retarget.capture(first, last, rig=None, overrides=None, reference_frame=None, scene=None)` — Sample a portable clip of evaluated world-space joints, inclusive, without changing selection.
- `Retarget.native(operation)` — Dispatch original copy or paste for the selection. Report visible licensing errors.
- `Retarget.profile(rig=None, overrides=None, reference_frame=None, scene=None)` — Inspect a RigInfo or bare joint tree. Use reference_frame for custom rest poses, default 0 without bind.
- `Retarget.save_clip(path, first, last, rig=None, overrides=None, reference_frame=None, overwrite=False, scene=None)` — Write a portable JSON clip and return a small receipt for the MCP caller.
- `Retarget.save_map(path, clip, rig=None, overrides=None, reference_frame=None, overwrite=False, scene=None)` — Persist a validated mapping as paths, never temporary scene IDs.
- `Retarget.transfer(clip, first, rig=None, mapping=None, overrides=None, reference_frame=None, root='relative', scale=None, offset=(0, 0, 0), overwrite=False, preview=False)` — Bake a clip to an active target rig. Inspect preview first. Existing destination keys protected.
- `Retarget.transfer_from_tab(source_tab, source_first, source_last, first, source_rig=None, source_overrides=None, source_reference_frame=None, **options)` — Read a different open source tab by index, bake into the active tab without switching tabs.
- `Retarget.verify(clip, first, rig=None, mapping=None, overrides=None, reference_frame=None, root='relative', scale=None, offset=(0, 0, 0), scene=None)` — Read back every frame against the plan, plus segment directions against the original clip.

## FBX

- `FBX.add_model(path, selected=False, settings=None, scene=None)` — Add model without replacing existing scene objects.
- `FBX.calibrate(path, output, target_fps, *, expected_fps=None, apply=False)` — Preview or create a new clock-adjusted FBX. Preserve key order and values, not duration.
- `FBX.export(path, kind='scene', settings=None, overwrite=False, scene=None)` — Export FBX with explicit kind and verify a nonempty file was written.
- `FBX.export_animation(path, target='all', settings=None, overwrite=False, scene=None)` — Export joint animation with optional object/frame selection.
- `FBX.export_calibrated(path, target_fps, *, expected_count=None, apply=False)` — Export all joint samples on a new FBX grid. Require a full one-key-per-frame file.
- `FBX.export_glb(path, options=None, overwrite=False, scene=None)` — Export GLB/glTF. Animation defaults off; set include_animation=True on both ends.
- `FBX.export_model(path, settings=None, overwrite=False, scene=None)` — Export the model using the native model-only export path.
- `FBX.export_scene(path, target='all', settings=None, overwrite=False, scene=None, include_parents=False)` — Export an FBX scene. For selected_objects optionally add missing ancestors for this export.
- `FBX.import_animation(path, take=-1, target='all', settings=None, scene=None)` — Import animation into all, selected_frames, or selected_objects.
- `FBX.import_calibrated(path, proxy, *, expected_fps=None, apply=False)` — Stage a sample-preserving proxy at the empty tab's fps. Verify in a later request.
- `FBX.import_glb(path, options=None, scene=None)` — Import GLB/glTF. Set include_animation=True and matching fps for animation.
- `FBX.import_model(path, add=False, selected=False, settings=None, scene=None)` — Import model, add model, or add model to selected joints (add=True).
- `FBX.import_scene(path, take=-1, set_offset=True, settings=None, scene=None)` — Import scene/model/animation into the supplied/current tab.
- `FBX.inspect_gltf(path)` — Check text glTF 2.0 JSON, embedded/local buffer sizes, images and view bounds.
- `FBX.inspect_timing(path)` — Check binary FBX time mode, take span and all baked curve timestamps.
- `FBX.make_settings(mode=None, up_axis=None, bake_animation=None, apply_euler_filter=None)` — Construct native FbxSettings, leaving unspecified fields at host defaults.
- `FBX.restore_timing(reference, path, proxy, output, *, mapping=None, position=0.001, rotation=0.001, scale=0.0001, apply=False)` — Verify a proxy scene against approved poses and export its samples on the original grid.
- `FBX.selection_parents(scene=None)` — Return missing exportable transform ancestors of the selected FBX objects.
- `FBX.set_settings(settings, scene=None)` — Set persistent loader FBX settings; unspecified dict fields use host defaults.
- `FBX.takes(path, scene=None)` — List animation takes with the zero-based indices accepted by import methods.
- `FBX.verify_import(reference, path, *, proxy=None, mapping=None, position=0.001, rotation=0.001, scale=0.0001, seconds=1e-06, limit=5)` — Read all imported joints, verify sample coverage, duration and pose against a source capture.

## API

- `API.action(action_id)` — Dispatch a documented menu action; check scene after asynchronous actions.
- `API.actions(query='', limit=50, offset=0)` — Search documented action IDs; catalog presence is not runtime verification.
- `API.build_stub_index(stub_root=None, output=None)` — Rebuild API index from the installed .pyi files after a Cascadeur upgrade.
- `API.diagnostics()` — Read-only runtime information and scene/tool counts; no scene mutation.
- `API.get(target, attribute, scene=None)` — Read a public native attribute (methods are not invoked).
- `API.invoke(target, method, args=None, kwargs=None, scene=None)` — Call public API using structured args. Editors require pipeline(edit=True).
- `API.members(target='app', query='', details=False, scene=None)` — Inspect public runtime members without invoking methods or properties.
- `API.pipeline(steps, edit=False, label='CascadeurTools API pipeline', scene=None, update=True, session=False)` — Chain native calls without writing Python. Steps use target, call/get/set.
- `API.stub_index(query='', limit=30, offset=0)` — Search full local csc signature index offline, without importing csc.
- `API.tools(details=False, scene=None)` — List tools registered in this running build; optionally inspect editors.

## Menu

- `Menu.checked(action_id, value=None)` — Read a checkable menu item. Set supported toggles with immediate native readback.
- `Menu.create(kind)` — Create a primitive, transform, locator, ruler, joint, light or camera. Read back all new IDs.
- `Menu.describe(action_id)` — Resolve one exact ID, including duplicate menu paths and source-only actions.
- `Menu.dispatch(action_id, allow_special=False, allow_unlisted=False)` — Dispatch once. Special and non-menu actions require explicit opt-in; use Jobs for verification.
- `Menu.items(query='', limit=40, offset=0)` — Read current translated menu paths, IDs, hotkeys and check states without clicking.
- `Menu.perform(action_id, **parameters)` — Resolve a catalog ID to a guarded operation. Fixed route arguments cannot be overridden.
- `Menu.restriction(action_id)` — Explain an excluded action without executing it, including unsafe host commands.
- `Menu.routes(query='', limit=40, offset=0, operation=None)` — Search dedicated menu IDs offline. Returns fixed arguments, required inputs and exclusions.
- `Menu.scripts(query='', limit=20, offset=0)` — Search installed command/script descriptions and source lines without importing vendor code.

## Viewport

- `Viewport.components()` — Query all catalogued visibility and selectability keys in the active viewport mode.
- `Viewport.configure(**changes)` — Set named toolbar modes explicitly. Returns prior values and verifies each transition.
- `Viewport.controls()` — Read toolbar options and camera tracking. The raw grid indicator does not prove grid visibility.
- `Viewport.display(changes)` — Set a mapping of component names to visible/selectable flags with readback and rollback.
- `Viewport.layout(count=None)` — Read or change native viewport count to 1, 2 or 4. Removing views loses their cameras.
- `Viewport.orient(direction, distance=None, viewport=None)` — Align a camera to a world axis about its current target and verify the actual eye.
- `Viewport.render(path, width=1280, height=720, samples=1)` — Render one PNG. For a sequence or video use Bridge.render_range in external Python.
- `Viewport.render_state(recover=False)` — Check a pending frame sequence. Recover a stopped external client in the original tab only.
- `Viewport.tracking(enabled=None, mode=None)` — Track the selected objects or follow the current selection. Select subjects before enabling.

## Audit

- `Audit.lookup(query, limit=15, offset=0)` — Look up native live receivers, argument signatures and invocation routes for one topic.
- `Audit.menus(details=False)` — Compare all source IDs with menu-bar items. Presence is separate from action execution.
- `Audit.native(details=False)` — Resolve every indexed declaration against the running host, including overloads.
- `Audit.save(folder)` — Write new full audit files to an unused directory. Existing results are never overwritten.

## Actions

- `Actions.add_keys(scope, first, last=None, layer_ids=None)` — Safe add-only variants of frame, interval and all-track key toggles.
- `Actions.additional_parent(child, parent)` — Add a second parent, checking both hierarchy graphs for cycles and existing links.
- `Actions.all_tracks(first, last)` — Select a specified inclusive range across all tracks and verify the selection.
- `Actions.application(item, confirm=False, *, first=None, last=None, layer_ids=None)` — Open application tools. The motion_generation alias requires explicit tracks and boundaries.
- `Actions.assign_track(references, layer)` — Move explicit unlocked objects to a track and verify every membership.
- `Actions.bind_image(reference, path, *, confirm=False)` — Attach a single local image to an unbound mesh at frame zero. Existing materials are untouched.
- `Actions.camera_tool(command, camera=None, value=None, *, reference=None)` — Control camera alignment, FOV or textures. A mesh reference sets its Always Show Textures flag.
- `Actions.center(references)` — Fit the active camera to explicit object positions.
- `Actions.clipboard(operation, confirm=False)` — Copy or paste selected controls, intervals, timeline data or hierarchy in the application clipboard.
- `Actions.collider(shape, references)` — Add box, capsule or kinematic mesh collision data. Does not run a collision solver.
- `Actions.composition(visible)` — Set composition guide visibility on the current scene and verify it.
- `Actions.cycle_dialog(item, first, last, layer_ids, confirm=False)` — Request cycle resizing. Inactive-frame edits are quarantined on this build.
- `Actions.display_flag(option, value=None)` — Read or set ghost, manipulator, fixation and trajectory switches with QML readback.
- `Actions.euler_filter(references, enabled)` — Set the Euler filter on global and local rotation nodes and read back all switches.
- `Actions.export_path()` — Read the installed quick-export preference without invoking export or changing defaults.
- `Actions.file_dialog(item, confirm=False, *, reference=None, path=None)` — Open a chooser, or use an explicit path for bone JSON or a mesh image. save_version writes immediately.
- `Actions.grid(value=None)` — Read the indicator or send an explicit 'toggle' in axis-aligned isometric view.
- `Actions.help_page(item, confirm=False)` — Open a named help page, attribution, license dialog or external website after explicit opt-in.
- `Actions.ik(kind, references, *, frame_order=None)` — Use existing relaxation points only. For connection, frame_order is [parent, child] when ambiguous.
- `Actions.ik_settings()` — Read global Equilibrate switches. Behaviour activation alone does not enable the solver.
- `Actions.image_binding(reference)` — Inspect mesh image paths and the per-mesh Always Show Textures flag.
- `Actions.inbetween(first, last, layer_ids)` — Run native inbetweening on a keyed track range. Inspect the motion after the host returns.
- `Actions.insert_frames(after, count, layer_ids)` — Insert time after one frame. Each native tick is checked and separately undoable.
- `Actions.interval_curve(value=None)` — Read or set the three native interval edit curve modes by index.
- `Actions.live_link_preflight(first, last)` — Inspect a single local skeleton and its endpoint motion without opening a connection.
- `Actions.lock_current(references, locked, insert_keys=False)` — Set AutoPosing lock on the current frame without inheriting an interval selection.
- `Actions.manipulator(command)` — Set a manipulator axis, adjust radius/sensitivity or nudge selected controls.
- `Actions.media(item, references, confirm=False)` — Unlink mesh images with readback, or select explicit subjects for interactive media operations.
- `Actions.mesh_summary()` — Count mesh vertices, triangles and quads including unskinned props.
- `Actions.metadata(field, value, first, layer_ids, last=None)` — Explicitly edit IK/FK, fixation, interpolation or label on existing keys in range.
- `Actions.mode(name, value)` — Set coordinates, edit scope or pivot explicitly via the active toolbar.
- `Actions.mode_group(group)` — Switch edit, extra, node or view/edit group and report actual mode transition.
- `Actions.motion_generation(first, last, layer_ids, confirm=False)` — Generate motion on a full character range, including boundary poses. May replace existing animation.
- `Actions.motion_tracks()` — List writable motion generation track IDs for the single completed character, excluding props.
- `Actions.move_track(layer, direction)` — Move a track one sibling up or down without changing its parent.
- `Actions.namespace(references, prefix)` — Replace a namespace, or strip it with an empty prefix, on explicit objects.
- `Actions.navigate(destination, layer_ids=None)` — Navigate frame-by-frame within data bounds or find a key on named tracks.
- `Actions.open_settings(item, confirm=False)` — Request a settings, hotkey or rigging window without changing preferences.
- `Actions.panel(panel, visible=None)` — Read or change one checkable workspace pane, preserving an already matching state.
- `Actions.priority(value)` — Set the current frame's priority channel on a single character and verify it.
- `Actions.projection(mode)` — Set PERSPECTIVE or ISOMETRIC on the active viewport with native readback.
- `Actions.range_from_selection()` — Set playback and visible bounds from a nonempty rectangular timeline selection.
- `Actions.rename_batch(names)` — Rename a mapping of explicit references to unique new names in one undoable edit.
- `Actions.save_rig(path, rig=None)` — Save an existing rig's proto JSON to a new .rigcasc file and verify it.
- `Actions.save_tracks(path, everything=True)` — Export the native .trackscasc hierarchy and object paths without opening a chooser.
- `Actions.scroll_limit(direction)` — Step the native scrollbar maximum and report both playback and visible ranges.
- `Actions.select_id(reference)` — Select an object by unique name or UUID and verify the selected ID.
- `Actions.selected(command, references, confirm=False)` — Run a named rig, pose, collision or animation command with checked ordered subjects.
- `Actions.selection_edge(edge, steps=1)` — Expand or contract one edge of a rectangular track selection, retaining its layers.
- `Actions.service(item, confirm=False)` — Start or stop a named integration. Never disconnect the active MCP from inside itself.
- `Actions.tab(direction)` — Activate the next or previous tab with wraparound and verify the active index.
- `Actions.timeline_tool(tool, layer_ids, first, last)` — Run an iterative pose pass or request stretching mode for exact unlocked tracks.
- `Actions.total_mass(references, total)` — Scale a selection of rigid bodies proportionally in one undoable transaction.
- `Actions.trajectory_axis(mode, enabled=None)` — Set a fixed plane, rotated axis, display reference or hierarchy through typed settings.
- `Actions.trajectory_tangents(references, *, current_key=False)` — Reset the selected object's XYZ global position graph velocities at the current key only.
- `Actions.trajectory_view(mode=None)` — Choose translate, rotate or direction display for active trajectory editing.
- `Actions.video(folder, first, last, width=1280, height=720, samples=1, fps=30)` — External Python only. Export frames and verified MP4 without native playback.
- `Actions.viewport_mode(mode)` — Set a named native viewport mode and check it on the active view.
- `Actions.visibility(operation, references=None)` — Hide explicit subjects, isolate them or restore visibility via native view commands.

## IK

- `IK.bind(point, triangle, *, frame=None)` — Capture a point's static frame-local anchor. Returns JSON data without modifying the scene.
- `IK.bind_connection(point, parent, child, *, frame=None)` — Capture two local anchors at one world point for IK.connection. The point can be an XYZ triple.
- `IK.chain(points, target, *, lengths=None, reach='error', iterations=512, frame=None, apply=False, tolerance=0.01)` — Fixed-root IK on ordered points or consecutive boxes. Analytic for two links, FABRIK for longer chains.
- `IK.connection(parent, child, parent_local, child_local, *, point=None, follow=None, frame=None, apply=False, tolerance=0.01)` — Close an anchor gap by rotating about a shared edge/pivot or translating an independent child.
- `IK.describe(rig=None, frame=None)` — List valid box triangles and point IDs for a rig. Supply its RigInfo owner in multi-rig scenes.
- `IK.frames(triangle, guide, *, direction=None, geometry=None, follow=None, frame=None, apply=False, tolerance=0.01)` — Orient a triangle towards a guide, preserving its dimensions. Co-rotate explicit follow points or boxes.
- `IK.jacobian(points, target, *, lengths=None, reach='error', iterations=96, damping=0.1, frame=None, apply=False, tolerance=0.01)` — Damped least-squares IK for two or more segments with a fixed root.
- `IK.point_on_frame(point, triangle, local_position, *, frame=None, apply=False, tolerance=0.01, passes=6)` — Place a point at a local anchor, e.g. IK.point_on_frame(**IK.bind(...)) after moving the frame.
- `IK.pole(points, target, guide, *, lengths=None, frame=None, apply=False, tolerance=0.01, angle_tolerance=0.1)` — Solve a two-link chain in the plane of a world position or a guide sampled at this frame.
- `IK.rotation_limit(parent, child, minimum, maximum, *, offset=(1, 0, 0, 0), follow=None, frame=None, apply=False, tolerance=0.01, angle_tolerance=0.1)` — Clamp child relative to parent and quaternion offset, in extrinsic XYZ degrees. Preserve shared pivots.
- `IK.triangle(triangle, *, frame=None)` — Resolve a box, existing frame or point triple. Return positions, X/Y/Z axes and rest dimensions.

## IKConstraints

- `IKConstraints.definition()` — Export normalized constraints, sampled dimensions and range. Re-arming requires apply=True.
- `IKConstraints.pause()` — Suspend automatic edits, keeping the constraints and range in memory.
- `IKConstraints.resume()` — Revalidate and request a fresh evaluation after an explicit pause or a resolved error.
- `IKConstraints.solve_range(constraints, first, last, *, reference=None, apply=False, insert_keys=False)` — Preview or bake every frame of an inclusive span in one edit. Optional explicit key insertion.
- `IKConstraints.start(constraints, *, first=None, last=None, reference=None, interval_ms=50, insert_keys=False, apply=False)` — Arm active-scene IK on the GUI thread. Requires apply=True. Stop before editing rig topology.
- `IKConstraints.status()` — Read the resident solver state and last measurements without triggering an evaluation.
- `IKConstraints.stop()` — Stop the timer and remove only this session's subscriptions. Previously solved poses remain.

## Sampling

- `Sampling.capture(references=None, first=None, last=None, *, frames=None, step=1, space='local', channels=('position', 'rotation'), scene=None)` — Sample UUIDs or unique names, default all joints and data frames. Scale is always local.
- `Sampling.capture_file(path, references=None, first=None, last=None, *, frames=None, step=1, space='local', channels=('position', 'rotation'), private_limit_mib=12288)` — 从独立的非界面场景读取磁盘 .casc 的变换，不加载选择组或控制器面板。
- `Sampling.resample(sample, references=None, frames=None, scene=None)` — Read only requested baseline objects and frames again. Never merge unverified values.
- `Sampling.select(sample, references=None, frames=None)` — Extract an independent subset of an existing sample without reading the host.

## AnimationDiff

- `AnimationDiff.check(sample, references=None, frames=None, *, position=0.0001, rotation=0.0001, scale=0.0001, limit=10, scene=None)` — Resample a baseline or subset. full_baseline only covers the original sampled scope.
- `AnimationDiff.compare(before, after, *, position=0.0001, rotation=0.0001, scale=0.0001, limit=10)` — Compare aligned samples with absolute tolerances. Rotation in degrees, examples per channel.

## Workflow

- `Workflow.abandon(job_id)` — Discard remaining steps. Does not cancel native work or erase the Jobs receipt.
- `Workflow.active()` — Return the job ID of the pending workflow without advancing it.
- `Workflow.advance(job_id)` — Poll the owned job once and continue only after observed completion in the same scene.
- `Workflow.load(path)` — Load and validate a trusted JSON plan. Does not execute the plan.
- `Workflow.run(steps)` — Run once. On pending, call advance(job_id) on later host requests. No rollback.
- `Workflow.save(steps, path)` — Save a validated JSON workflow to a new file. Never overwrite an existing file.
- `Workflow.validate(steps)` — Check all signatures, references and condition syntax without calling any operation.

## AnimationQuality

- `AnimationQuality.analyze(sample, fps, *, limits=None, loop=False, pairs=None, joints=None, limit=10)` — Check contiguous transforms. Pairs compare bone lengths. Joint limits use local degrees.
- `AnimationQuality.compare(before, after)` — Compare like-for-like reports and flag categories with increased counts or peaks.
- `AnimationQuality.scan(first, last, references=None, *, space='global', channels=('position', 'rotation'), fps=None, limits=None, loop=False, pairs=None, joints=None, limit=10)` — Sample the active scene and audit motion without moving the playhead.
- `AnimationQuality.support(first, last, references=None, *, floor=0.0, center=None, contacts=None, grounded=None, limits=None, limit=10)` — Audit estimated support, penetration and COM. Contacts are [point, first, last] rows.
- `AnimationQuality.thresholds()` — Return the default scene-unit, second and degree review thresholds.

## CurveOptimization

- `CurveOptimization.denoise(references, first, last, *, channel='position', space='global', strength=0.5, passes=1, protected=None, position=0.1, rotation=1.0, scale=0.001, apply=False)` — Preview or filter baked point positions or unrigged local joint channels in one edit.
- `CurveOptimization.reduce_keys(layer_ids, first, last, *, position=0.1, rotation=1.0, scale=0.001, protected=None, max_gap=None, scalar=0.0, apply=False)` — Preview or reduce baked tracks together. Verify actual whole-clip joints, points and key layout.
- `CurveOptimization.simplify(sample, *, position=0.1, rotation=1.0, scale=0.001, protected=None, max_gap=None)` — Plan shared keys by iterative worst-error splitting. Linear vectors and shortest-arc SLERP.
- `CurveOptimization.smooth(sample, *, strength=0.5, passes=1, protected=None, position=0.1, rotation=1.0, scale=0.001)` — Filter contiguous position, rotation and scale samples, capping total deviation from input.

## Contact

- `Contact.detect(model, first, last, *, ground=None, height=0.5, speed=0.5, release=1.5, minimum=2)` — Return calibrated contact intervals. Speed is relative scene units per data frame.
- `Contact.measure(model, first, last, segments, *, ground=None, limit=10)` — Measure platform-relative slip, contact offset, normal gap and deepest penetration.
- `Contact.platform(reference, first, last, *, offset=(0, 0, 0), normal=(0, 1, 0), forward=(0, 0, 1))` — Read animated world transforms of a rigid platform. Offset is in unscaled local units.
- `Contact.profile(reference=0, *, rig=None, mapping=None, floor=0.0)` — Resolve one biped and measure point heights at a trusted level standing frame.
- `Contact.surface(origin=(0, 0, 0), normal=(0, 1, 0), forward=(0, 0, 1))` — Build a rigid right-handed support frame from a world origin, upward normal and heading.

## FootIK

- `FootIK.solve(model, first, last, segments=None, *, ground=None, detection=None, blend=0, pelvis_limit=10.0, reserve=0.0, tolerance=0.05, passes=5, insert_keys=False, apply=False, details=False)` — Preview or apply a biped contact solve, then remeasure original anchors, reach and neighbours.
- `FootIK.two_leg(legs, *, pelvis_limit=10.0, reserve=0.0)` — Solve one or two hip/knee/ankle/pole/target rows with one bounded vertical shift.

## AnimationTiming

- `AnimationTiming.clock(fps, count, *, start=0)` — Describe inclusive sample endpoints as exact fractions. Decimals are literal.
- `AnimationTiming.compare(source, observed, source_fps, observed_fps, *, mode='time', mapping=None, position=0.001, rotation=0.001, scale=0.0001, seconds=1e-06, limit=5)` — Verify every source and observed pose, aligned by elapsed time or explicit proxy index.
- `AnimationTiming.plan(count, source_fps, target_fps, *, end='nearest', details=False)` — Plan a duration-based conversion, including source-key collisions and end drift.
- `AnimationTiming.resample(sample, source_fps, target_fps, *, end='nearest')` — Resample a dense clip from its first pose. Linear vectors, SLERP rotations, endpoint hold.

## AdvancedRetarget

- `AdvancedRetarget.bone_map(clip, *, pairs=None, **target)` — Pair semantic roles and exact helper paths. Overrides map destination roles to source roles.
- `AdvancedRetarget.capture(first, last, *, rig=None, kind='auto', overrides=None, reference=0, feet=None, scene=None)` — Capture all descendants of the motion root and evaluated world poses on inclusive frames.
- `AdvancedRetarget.profile(*, rig=None, kind='auto', overrides=None, reference=0, feet=None, scene=None)` — Inspect a standing reference, hierarchy and supports. Custom roles must include pelvis.
- `AdvancedRetarget.save_clip(path, first, last, **options)` — Write a new portable advanced clip without overwriting existing files.
- `AdvancedRetarget.save_map(path, clip, **options)` — Persist a new mapping with both skeleton path sets for subsequent validation.
- `AdvancedRetarget.transfer(clip, first, *, rig=None, kind='auto', overrides=None, reference=0, feet=None, pairs=None, mapping=None, scale=None, root='relative', offset=(0, 0, 0), yaw=None, ground='skin', floor=0.0, flight=0.5, limit=30.0, meshes=None, skin=True, position=0.05, rotation=0.1, skin_tolerance=0.001, overwrite=False, apply=False)` — Preview or bake reference-relative world rotations, scaled root and automatic support height.
- `AdvancedRetarget.transfer_from_tab(source_tab, source_first, source_last, first, *, source_options=None, **options)` — Read a different open tab without switching it. Apply only to the active target.
- `AdvancedRetarget.verify(clip, first, *, rig=None, kind='auto', overrides=None, reference=0, feet=None, pairs=None, mapping=None, scale=None, root='relative', offset=(0, 0, 0), yaw=None, ground='skin', floor=0.0, flight=0.5, limit=30.0, meshes=None, skin=True, position=0.05, rotation=0.1, skin_tolerance=0.001)` — Recompute targets from the protected reference and independently read bones, feet and skin.
- `AdvancedRetarget.verify_skin(first, last, *, rig=None, meshes=None, tolerance=0.001, weight_tolerance=0.0001)` — Compare all evaluated vertices against weights, inverse binds and current joint matrices.

## Checkpoint

- `Checkpoint.create(path, stages=None, *, apply=False)` — Preview or save a baseline and optional verified stages. Saving changes the active path.
- `Checkpoint.history(path, limit=20, before=None)` — List recent intents, saves and interruptions, optionally before a sequence number.
- `Checkpoint.inspect(path, stage=None)` — Inspect stage IDs or one complete trusted stage offline before approving execution.
- `Checkpoint.status(path)` — Read the last durable event and concurrency token offline, without running the plan.
- `Checkpoint.verify(path, generation=None)` — Offline integrity check of the journal and selected committed scene, tools and samples.

## Recovery

- `Recovery.advance(path, token)` — Execute one ready stage OR confirm a provisional save/checkout on a later idle request.
- `Recovery.audit(path)` — Compare the active work page to the durable sample, key layout and observable tools.
- `Recovery.checkout(path, token, generation=None, *, apply=False)` — Preview or extract a fresh work pair from the last accepted or an earlier generation.
- `Recovery.control(path, token, action)` — Pause/resume at ready boundaries or cancel future stages, preserving all snapshots.
- `Recovery.open_checkout(path, token)` — Open a verified checkout in a new tab. Keep previous tabs and wait for host idle.
- `Recovery.restore(path, token, *, apply=False)` — Audit checkout motion first, optionally restore observable workspace. Confirm separately.
- `Recovery.validate(stages)` — Validate all scene-local workflow stages and their independent final observations offline.

## LiveIK

- `LiveIK.driven_layers(constraints, *, reference=None)` — List only the writable driver layers for an IK plan at one existing frame, without editing.
- `LiveIK.pause()` — Suspend this live session without resetting its timeout.
- `LiveIK.resume()` — Resume on the original idle page without skipping pending frames or acknowledgments.
- `LiveIK.start(constraints, first, last, *, mode='preview', fps=30, timeout=60, reference=None, channel=None, session=None, block_size=1, apply=False)` — Start read-only live preview, idle follow or an ordered keyed sequence with optional peer.
- `LiveIK.status()` — Return the shared IK timer state, last measured residuals and deadline statistics.
- `LiveIK.stop()` — Remove the LiveIK timer and subscriptions. Leave already applied animation intact.
- `LiveIK.update(targets, *, apply=False)` — Preview or replace named world targets in a live preview/follow session without rearming.

## MotionRelay

- `MotionRelay.acknowledge(path, session, frame, digest, observed)` — Check peer readback in peer axes. Only publish a receipt within .01 units and .01 degrees.
- `MotionRelay.convert(position, rotation=None, *, peer, inverse=False)` — Convert global XYZ and optional WXYZ from Cascadeur to the peer basis or back.
- `MotionRelay.create(path, peer, joints, *, targets=None, fps=30, first=0, last=0)` — Create a fresh local channel with joint names and optional name.field target slots.
- `MotionRelay.info(path)` — Read the channel contract. Session IDs must match on both sides.
- `MotionRelay.receive(path, session, frame)` — Read one solved global pose in peer coordinates, or report pending.
- `MotionRelay.report(path, session)` — Verify sequential receipts on disk, with worst peer error and turnaround.
- `MotionRelay.submit(path, session, frame, targets)` — Peer submits one ordered set of world positions, expressed in peer coordinates.

## FastIK

- `FastIK.channel(path, peer, joints, first, last, *, reference=0, fps=30, targets=None, mesh=None)` — Prepare a fresh Windows local skin stream with a matched reference pose.
- `FastIK.stream(constraints, first, last, *, fps=30, reference=None, channel=None, session=None, apply=False)` — Write, evaluate and read keyed poses on a paced clock in one blocking edit. Opt in to apply.

## InteractiveIK

- `InteractiveIK.commit(token, first, *, interpolate=False, apply=False)` — Re-solve a finished take on existing destination keys. Preview unless explicitly applied.
- `InteractiveIK.discard(token)` — Release the recorded target samples without writing keys.
- `InteractiveIK.drag(points, *, horizontal=(1, 0, 0), vertical=(0, 1, 0), scale=0.02, fps=30, timeout=60, apply=False, depth_step=0.0, plain_proxy=False)` — Own one Alt+left gesture on the current keyed chain. Each accepted move edits one key.
- `InteractiveIK.idle_probe(*, seconds=15, fps=30)` — Measure GUI timer gaps and main-thread CPU on the current visible page without moving its playhead.
- `InteractiveIK.joint_ik(joints, *, targets=None, first=None, horizontal=(1, 0, 0), vertical=(0, 1, 0), scale=0.01, depth_step=0.35, fps=30, timeout=60, pace_display=True, apply=False)` — Preview or start two-bone drag or ordered world targets on a keyed FK skeleton without a control rig.
- `InteractiveIK.level_channel(path, joints, first, last, *, cycles=1, fps=30)` — Prepare a single-use Windows UE level channel for an ordered display loop.
- `InteractiveIK.native_point(control, *, targets=None, first=None, horizontal=(1, 0, 0), vertical=(0, 1, 0), scale=0.025, depth_step=0.35, fps=30, timeout=60, pace_display=True, prepare_ui=True, autosave_period=None, quiet_outliner=False, timeline_window=0, pipeline=False, render_clock=False, parallel_limit=0, apply=False)` — Move a selected rig point with view restoration. A timeline window reverses sequences. Pipeline overlaps rendering.
- `InteractiveIK.pending()` — Return the in-memory take token, state and sample count, or None.
- `InteractiveIK.proxy_capture(token)` — Freeze changed proxy keys in memory. Does not switch tabs or write to the character.
- `InteractiveIK.proxy_commit(token, *, apply=False)` — Preflight captured chain positions or submit them together on the unchanged source.
- `InteractiveIK.proxy_create(points, first, last, *, landmarks=(), confirm=False)` — Copy keyed controller positions to a new lightweight scene for independent edits.
- `InteractiveIK.proxy_forget(token)` — Release only the in-memory link. Never discard or close a page.
- `InteractiveIK.proxy_status()` — Identify a temporary lightweight chain and its original tab without activating either.
- `InteractiveIK.record(points, first, last, *, fps=30, limit=900, timeout=120)` — Sample a continuous chain target along an existing tip path during one Alt+left drag.
- `InteractiveIK.start(first, last, *, cycles=1, fps=30, scrub=False, timeout=120, channel=None, session=None, realtime=False)` — Display existing evaluated frames in order or scrub via Alt+left drag. No key writes.
- `InteractiveIK.status()` — Inspect the shared timer and the number of seeks followed by a Qt swap notification.
- `InteractiveIK.stop()` — End only this display session, leaving the playhead at the last inspected pose.
