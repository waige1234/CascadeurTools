# CascadeurTools 使用手册

可选 [Windows 线程调度](InteractiveIK.md#可选的-windows-线程调度) 仅用于独立空闲宿主。在已匹配 Qt 及 TBB 接口 11103 且自行编译两个模块的 Windows x64 混合架构机器，先预检下述参数并加 parallel_limit=6。临时更改 GUI 调度和宿主内 TBB 并行上限。默认 0。停止或中断检查 scheduler_restored，勿同时运行其他任务。900 帧有连续通过记录，长拖动仍偶发迟到。

大窗口单点可在副本试 timeline_window=16, quiet_outliner=True, pipeline=True，预热约 1 秒再拖动。仅在已用匹配 SDK 自行编译可信 CTFrameClock 时加 render_clock=True。默认不加载。分别检查 render.cadence_ok、cadence_ok 和最长间隔，Qt 时间不等于屏幕发光时间。见 [可选的 Qt 渲染线程计时](InteractiveIK.md#可选的-qt-渲染线程计时)。

长序列在场景副本先预检 InteractiveIK.native_point(..., quiet_outliner=True, timeline_window=48, pipeline=True)。目标按正序传，临时窗口使序列倒序提交，最后停在起始帧。正序依赖保持 timeline_window=0。拖动可试 32 帧窗口，等界面稳定再按 Alt 左键。结束检查 range_restored、outliner_restored、synced、swapped、commands、cadence_ok。切勿在操作中改时间轴、切页或重复发写命令。见 [多轨长序列与大窗口](InteractiveIK.md#多轨长序列与大窗口)。

长时间单点编辑可在副本预检 quiet_outliner=True。要求停靠大纲、三栏无筛选、播放和可见区间都覆盖目标。临时按随机名称筛掉所有行，结束查 outliner_restored，勿覆盖其他筛选。窗口换帧、事件延迟、超期计数分别核对。902 帧完整 Quinn 新动作只给 Hand_L 逐帧打键，一轮 900 次通过。多轨长序列、负载变化与持续交互仍可能超时。禁止删用户键来复现。

保留完整控制器和蒙皮、仅移动一个已选 Point 时，先读 InteractiveIK.md 的原生单点移动。在独立副本预检 InteractiveIK.native_point，默认不写，确认目标、键、驱动范围后才 apply=True。逐次临时调整相机和方向键步长。勿并发切页、播放或改设置。用 status 核对状态、transactions、commands、cadence_ok、misses、swapped、peak_error、outside 和 verify_skin。选填 autosave_period 需已知宿主间隔秒数。长拖动仍可能停顿，禁止盲重试。

Bridge 常规查询保留导入缓存。仅在更新代码且无活动任务时执行 ct.reload_tools()。保留完整绑定和蒙皮时，先用 LiveIK.driven_layers 查询驱动轨道，新建副本只烘焙必要轨道。禁止删减已有动画键来提速。逐帧提交用 sequence 的 block_size=1，核对 transactions、late_frames、transaction_ms、outside 和最终整段误差。drag 完成后核对 outside，partial 表示可能已写入，禁止直接重试。LiveIK 显式控制链在完整绑定上未达稳定 30 fps。

已烘焙且无控制器绑定的 FK 蒙皮副本可用 InteractiveIK.joint_ik，先预检三关节链，明确授权后 apply=True。不可为提速直接拆除用户绑定。完成后核对 transactions、misses、cadence_ok、outside 与独立蒙皮验证。用 idle_probe 测空闲回调，测量时避免并行切页和文件传输。

三维拖动显式设 depth_step。轻量链用 InteractiveIK.proxy_create → proxy_capture → 激活原页 → proxy_commit 预检，再经授权 apply=True。核对 state、peak_error、outside 与蒙皮，partial 或 unverified 先检查，禁止直接重试。proxy_forget 只解绑。每次重新查询页号，勿按旧索引关闭。分别报告独立事务、Qt 读回和换帧，不能据此推断硬件延迟。

连续视口、拖动录制和 UE 关卡渲染先读 [InteractiveIK.md](InteractiveIK.md)。授权副本保持可见，检查 status、pending 和 lost_slots。预览不写键，录制后另行预检提交，丢样默认拒绝。drag 显式确认后按住即写当前键，检查 held_writes 和 peak_error。realtime 跳帧仅限本地预览。UE 仅独立可丢弃工程，核对世界类型、渲染变化和组件清理。

短事务逐帧写入和已有蒙皮角色的跨进程验证先读 [FastIK.md](FastIK.md)。只用授权副本和独立接收进程。先检查轨道、接收就绪和唯一会话，后查 completed、accepted、misses、提交后误差与两端蒙皮变化。禁止盲目重发，勿把事务内部速度当作视口帧率。

连续 IK 和本机跨软件交换先读 [LiveIK.md](LiveIK.md)。默认只读预览，follow 与 sequence 只在授权的逐帧打键副本运行。和 IKConstraints 共用唯一计时器。两端使用全新目录及同一 session，按帧读回并核对 report 和 status。超时或中断先核实已写范围，禁止重发。结束检查回调、播放与临时接收端。

[检查点与中断恢复](Recovery.md)说明如何跨进程查询、在独立请求中验收写入、恢复部分写入前的版本和分段运行长任务。

[高级动画重定向](AdvancedRetarget.md)说明四足与异构骨架的角色映射、参考站姿、按蒙皮脚底接地和逐点核验。

[动画时序与 FBX 校准](Timing.md)说明分数帧率换算、重采样误差、按序号保留原姿势和导出时恢复源文件时长。

[接触与足部 IK](Contact.md)说明如何在可信站姿上标定双脚，测量相对滑移，并在斜坡、台阶和刚性移动平台上锁脚。

[动画质量与曲线优化](Quality.md)可定位运动突变和支撑异常，预览平滑与减键，并在编辑后复查整段人物姿势与键布局。

[工作流与采样](Workflow.md)提供步骤间传参、效果判定、异步任务接续和指定关节帧的误差报告。建议把大样本留在宿主内，按需返回摘要。

[常驻 IK 与连续帧求解](IKConstraints.md)支持七种约束、对象跟随、关键位置曲线、可选补键和整段撤销。先用 `IKConstraints.solve_range(constraints, first, last)` 预览。常驻监听需显式启用，播放时暂停写入。

[安装与入门](../README.md) · [通用 IK](IK.md) · [常驻约束](IKConstraints.md) · [Live Link](LiveLinkPreview.md) · [完整接口速查](QUICK_REFERENCE.md)

针对本机 Cascadeur 2026.2.3 / 内嵌 Python 3.11 的可复用工具库。库可以直接导入，不需要 pip 安装；真实操作必须在 Cascadeur 中执行。外部 Python 可以查询函数目录、运行离线测试，或通过 Bridge 调用已配置的本机 MCP。

## 最短调用

首次通过官方 `run_script` 执行：

```python
import sys
root = 'D:/tools/CascadeurTools'  # 改成仓库根目录，其下应有 CascadeurTools/__init__.py
if root not in sys.path:
    sys.path.insert(0, root)
import CascadeurTools as ct
print(ct.call('Scene.info'))
```

常规调用与状态轮询请保留 Python 导入缓存。全局清缓存会让宿主重读归档，实测可阻塞主线程数百毫秒。更新模块后，在无活动任务时显式调用 `ct.reload_tools()`。

后续 `run_script` 每次执行的局部变量不保留，模块会缓存。因此直接使用单表达式即可得到官方 MCP 的返回值：

```python
__import__('CascadeurTools').call('Scene.info')
```

或者写可读性更高的脚本：

```python
import CascadeurTools as ct
print(ct.call('Timeline.set_frame', frame=10))
```

查询准确参数，不必读取整套源代码：

```python
ct.catalog(module='Pose')
ct.help('Pose.set_transform')
ct.API.stub_index('DataViewer.get_data_value')
ct.API.actions('AutoPosing', limit=10)
```

`catalog()` / `help()` 在普通 Python 中也能使用。修改文件后显式执行 `ct.reload_tools()`，不需要重启 Cascadeur。

## 功能模块

| 模块 | 提供的功能 |
| --- | --- |
| Scene | 场景标签页、新建、打开、保存、对象查找、选择、撤销重做、视口、相机、设置、剪贴板 |
| Skeleton | 骨骼与层级、UUID/唯一名字解析、创建、重命名、父子关系、删除 |
| Rigging | Quick Rig 模板、绑定模式、原型生成、拆除预检、备份、直接重建和逐帧验收 |
| Controller | 控制器发现、行为属性检查、类型检查后写入、可见性、可选性、锁与显示模式 |
| Pose | 局部/全局位置旋转、局部缩放、批量变换、平移、姿势快照、重映射、姿势文件 |
| [IK](IK.md) | 两段及多段链、框架定向、雅可比、局部附着、极点、旋转限位和框架连接 |
| [IKConstraints](IKConstraints.md) | 常驻监听、连续帧求解、动画曲线、暂停恢复、配置导出和关闭 |
| Keyframe | 关键帧与后继区段独立设置、插值、IK/FK、切线权重、曲线速度、逐帧采样和烘焙 |
| Timeline | 折叠轨精确选择、嵌套目录、轨道锁定和移动、定时播放、循环及关键帧导航 |
| AutoPosing | 原生创建/更新/生命周期接口、自动解锁、锁定与显示动作 |
| AutoPhysics | 自动物理与布娃娃、支撑点和优先帧、质心与刚体、弹道、自由旋转、动量、预览和显示 |
| Unbaking | 读写设置、完整反烘焙、仅提取关键帧、单独调整插值 |
| Jobs | 通用操作与菜单的结果验证、任务历史，以及物理、反烘焙和绑定专用流程 |
| Animation | 通道采样与写入、帧编辑、轨道合并、循环、自动补间、Tween Machine、叠加层、脚滑测量和修复 |
| Retarget | 人形骨骼匹配、动作片段、跨场景重定向、根运动、逐帧核验 |
| AdvancedRetarget | 双足、四足与自定义骨架的动作迁移、支撑高度与蒙皮比较 |
| FBX | Take 查询、模型/动画/场景导入、多种导出目标、设置、GLB 导入导出 |
| Menu、Actions | 按菜单 ID 查参数、执行专用封装、回读结果和报告受限原因 |
| Viewport、Audit | 视口和渲染、菜单及本机 API 审计 |

额外的 `API.py` 提供本机接口与动作索引、运行时能力检查、公开方法调用与结构化调用链；`_core.py` 负责场景访问、修改事务错误检测和结果序列化；`Bridge.py` 调用官方 `/mcp` 的 `run_script`。

## 菜单调用

[菜单路由表](data/menu_routes.json)包含 374 项专用映射和限制。以下各行是独立示例，需要有效场景和对应对象。

```python
ct.Menu.routes("Rotation plane")
ct.Menu.perform("TrajectoryTool.Fixed axis.Rotation in X-plane")
ct.Actions.trajectory_axis("x_plane")
ct.Actions.rename_batch({"Locator(0)": "Target"})
ct.Actions.add_keys("range", 3, 5, layer_ids=["Hand_L"])
ct.Menu.perform("Timeline.Move selected tracks down", layer="Hand_L")
ct.Menu.perform("AutoPhysicsTool.Set priority frame", value=True)
ct.FBX.selection_parents()
```

可用 `ct.Menu.routes(operation="Actions.selected")` 查询绑定命令和必填参数。固定参数由路由填写，调用方不能覆盖。用 `ct.help` 查询对应函数的可选项。原有其他菜单用 `ct.Menu.describe` 查看。受限项只返回排除原因。交互入口要求显式确认，调用后仍需完成对应界面操作。收到 dispatched 或 pending 时检查状态，避免重复发送。

按对象导出 FBX 遇到未选父级会给出清单。确需自动补选时调用 `ct.FBX.export_scene(path, "selected_objects", include_parents=True)`，只用于活动场景的模型对象选区。它会检查选区恢复。追加模型若没有新增对象，先查重名及事件日志。视频用外部 Python 调用 `ct.Actions.video(folder, 30, 33)`，目录必须尚不存在。

## 高级关键帧和时间轴

已逐帧打键的角色需要减少关键帧时，先读 [人物反烘焙](Quality.md#人物反烘焙)。`Unbaking.reduce` 默认只预览。保留动作采样用 `preserve`，需要线性插值用 `editable`。高速动作中可额外预览 `mode="editable", bezier_fk=True`，比较逐轨的 `layer_plans`、`retained_layers` 及总数 `planned_sections`。原生贝塞尔切线需要写后核对 `removed_sections` 和整片误差。

在活动人物副本中使用 `import CascadeurTools as ct`。以下名称、帧号取自 Backflip。

```python
T, K = ct.Timeline, ct.Keyframe
T.select_exact(2, 10, ['Hand_L', 'Fingers_L'])
K.edit_sections(2, 10, dict(key_ik_fk='FK', interval_ik_fk='GR',
    key_fixation='Fulcrum', interval_fixation='Free', tangents='UserDefined',
    left_weight_velocity=.2, right_weight_velocity=.45, label=2, description='sample'))
K.list_keys(['Hand_L'], 2, 10, details=True)
K.reset_tangents(2, 10, ['Hand_L', 'Fingers_L'])
K.curve('hand_MainPoint_l', 2, 10)
T.jump_key('next', ['Hand_L'], wrap=True)
```

- `edit_sections` 遍历闭区间内的已有键，每条目标轨须至少有一个键。后继区段可能延伸到末帧以外。label 用非负整数，传 None 清除。description 是 AI 插值描述。对齐两端已有键的插值操作可用 `ct.Animation.interpolate(2,8,'BEZIER',['Hand_L'])`，只改起点在 [2,8) 的区段。curve 回读逐帧位置和位移，存在旋转通道时附四元数和角度变化。
- 切线分两层。键级模式和权重用 `K.reset_tangents(8,layer_ids=['Hand_L'])`。曲线编辑器自定义速度先用 `ct.Scene.select(['hand_MainPoint_l'])`，下一次调用 `K.graph_tangents(2,10,channels='X Position')`。明确传 `reset=True` 才会清除。省略 channels 涵盖当前单一对象的全部可读标量通道。查看 defined、cleared、remaining。旧 clear_custom_tangents 仅派发菜单。
- `T.folder_info('Arms')` 查有序直接子项及所有后代轨道。`create_folder` 总要保留至少一个子轨。用 `create_layer`、`configure_layer`、`configure_folder`、`move_item` 管理层级。移动用 UUID，position 从 0 开始。delete_folder 只删没有对象、非零键及锁定轨的目录。不要对人物轨使用强制删除。
- `select_exact` 会展开所需父目录，返回展开过的 ID，选中后保持展开。折叠前先选目录之外的轨道，再从最深子目录向上执行 `expand_folder(id,False)`。jump_key 在指定轨道帧号并集上跳转，方向可为 first、last、next、previous。
- `T.playback()` 读取状态，`T.playback(playing=True,loop=True,keys_only=False,seconds=2)` 预览，0.1–20 秒后定时暂停。下次调用 `T.playback_report()` 看采样和停止原因。loop 和 keys_only 保持设置。官方 MCP 依赖空闲事件，循环播放期间后续请求可能无法及时执行，优先使用定时预览。旧 toggle_playback 无定时保护。

## 拆除与重建人物绑定

先在副本上检查 `ct.Rigging.removal_plan()` 的 ready、blockers、external 和 counts。限单个已完成绑定，拒绝额外骨架、活动物理预览、锁定轨、动画循环、叠加层、可见外部对象依赖及缺少原型定义的场景。使用当前版本随附的 RigInfo 和 rig_mode 脚本。删除整套绑定请勿调用低层 Skeleton.delete 或 Scene.delete。

```python
R = ct.Rigging
plan = R.removal_plan()
if plan['ready']:
    result = R.rebuild_rig(backup_path)  # 新的绝对 .casc 路径
```

如需先得到无绑定的骨架，单独使用 `result=R.remove_rig(backup_path)`。确认 status 为 removed 后，可在匹配的无绑定副本中执行 `R.restore_rig(result['definition'])`。两条路径均会创建独立的备份、同名 .working.casc 工作文件和 .rig.json 定义与动画基线。活动路径改为工作文件，操作结果仍在内存中。只加载可信定义，勿修改绑定定义或把备份文件当作结果覆盖。

重建逐帧恢复控制器和骨骼变换。接近伸直的肢体如有微小角度偏差，会尝试小幅改变末端点输入并记录 adjusted_frames。默认 tolerance 为 0.01，位置采用场景单位，角度采用度。验收联合检查对象、关键帧布局及变换。确认 status 为 rebuilt 后再用 `ct.Scene.save_as(new_path)` 另存。重开后可用 `R.restore_rig(definition,verify_only=True)` 只读复查。review 表示存在差异，查看 audit、counts 和 control_maximum。流程含多步事务，出错时检查当前场景和备份，不要直接重跑。未保证保留所有隐藏工具状态、外部插件关系、材质或蒙皮权重。

## 高级物理控制

在活动人物副本中使用 `import CascadeurTools as ct`。以下例子针对 Backflip。选好人物控制点和连续时间段后，先读状态，确认物理预览及独立支撑点显示已关闭。区间含两个端点。

```python
p = ct.AutoPhysics
p.state()
p.settings('auto', details=True)  # 字段、类型和本机范围
p.point_settings('foot_MainPoint_l', 32)
p.frame_settings(32)
previous = p.configure({'physics.work_on_interval': True, 'auto.physics_alpha': 65,
                        'ragdoll.ragdoll': False})
p.configure_frames({'priority_frame': True, 'frame_weight': 1.25}, 32)
p.set_fulcrum('foot_MainPoint_l', 'Enforce', 30, 34)
job = ct.Jobs.start('physics', 'keys')
```

保存返回的 `job_id`，后续每次 MCP 调用用 `ct.Jobs.status(job_id)` 推进一步，直到状态离开 pending。外部 Python 可直接用 `Bridge.run_job('physics','keys')` 代替启动和轮询。布娃娃先用 `p.configure({'ragdoll.ragdoll': True, 'ragdoll.ragdoll_alpha': 35})`，再单独启动 `ragdoll`。它会跳过常规自动物理。只在一个活动人物、单个宿主中求解。期间不要切页、重载模块、改参数、帧选区或键。任务失败先检查预览和弹窗，避免重放。

- `settings()` 返回本机可用的 13 组 91 个字段。重力用场景单位每秒平方，`state()['gravity_per_frame']` 为每帧平方。配置包含物理修正、轨迹和旋转平滑、补偿、分离、次级运动、地面穿透和脚部清理。整批预检，写后回读，失败尝试恢复。结束后用 `p.configure(previous['before'])` 恢复该次面板改动。逐帧数据、刚体与动画需另行恢复。
- `configure_points` 以 `point_settings` 的完整字段名写入。静态字段必须明确 `allow_static=True`，整段动画都会变化。支撑点可取 Fulcrum、Enforce、NotFulcrum。轨道固定独立使用 `p.fulcrum_keys(25,42,True,['Foot_L'],scope='interval')`，修改区间内已有键或其后继区段，最后一个区段可能延伸至范围外。关闭显示用 `clear_fulcrum_points()`，点状态保持原值。
- 手动预览可用 `set_enabled(True)`、`freeze(True)`、`freeze(False)` 和 `turn_off()`。不要在 Jobs 求解途中手动冻结。当前视口用 `display('ghosts', visible=True)`，其他可用名称见 `capabilities()`。弹道自由旋转残影的菜单切换 `ballistic('toggle_ghosts')` 只有派发回执。
- `p.bodies()` 列出质心关联刚体。`p.configure_bodies('hand_Rigid_l',{'mass':3})` 修改全片质量，还可设置椭球尺寸、摩擦和回弹。材料可写不代表支持 Pro 碰撞。`mass_properties()` 比较实测质心与加权质心，返回原生质点惯性张量和均匀椭球估算。`momentum(25,42)` 按每帧采样速度、线动量、轨道角动量和质点动能，忽略刚体自身旋转。
- `p.support(0,10)` 根据水平地面、球半径、相邻帧速度和点状态估算支撑凸包与穿透。margin 为质心投影到凸包的有符号距离，内部为正。无支撑时返回 None。未模拟组约束、斜坡或实际接触力。多质心场景需指定 center 与 references。
- `p.move_center(position=[x,y,z],rotation=[w,x,y,z],frame=0)` 用全局质心驱动整个人物。先查 `p.trajectory(25,42)`，再用 `handle=p.create_ballistic(25,42)` 创建原生弹道。传回完整 handle，在下一次调用中执行 `p.apply_ballistic(handle,orientation=True,fixation=33)`。保持同一场景、质心与选区。创建日志不能保证能吸附，查看 RMS、位移和命令记录。中心吸附和方向是分开的操作，方向失败时需检查中心是否已改变。
- 确认一段应当腾空后，可独立用 `p.fit_ballistic(53,77,insert_keys=True)` 按端点和重力写入 Y 向上的抛物线，再用 `p.free_rotation(53,77,65)` 以第 65 帧为固定姿势近似保持轨道角动量。比较 before_rms 与 after_rms。算法不检测着地时机，不保证自动改善任意动作。默认缺键拒写，显式补键会烘焙该角色相关轨道，补键和移动质心分开撤销。

## 跨角色动作迁移

两个场景都已打开时，先用 `ct.Scene.list_scenes()` 确认索引和当前目标。源页索引可能随开关场景变化。下例假设源页索引为 1，当前页为另一个目标角色副本。

```python
rt = ct.Retarget
plan = rt.transfer_from_tab(1, 20, 65, 5, preview=True)
if not plan['occupied']:
    result = rt.transfer_from_tab(1, 20, 65, 5)
```

跨会话优先使用文件，避免通过 MCP 返回整段采样。示例中的路径应位于已有可写目录。下列各步按当前页分别调用。

```python
# 源页，含首尾帧
ct.Retarget.save_clip('E:/work/flip.json', 20, 65)

# 切到目标副本，按绑定路径保存映射
rt = ct.Retarget
clip, mapping = 'E:/work/flip.json', 'E:/work/flip_to_quinn.json'
rt.save_map(mapping, clip)
rt.transfer(clip, 5, mapping=mapping, preview=True)
result = rt.transfer(clip, 5, mapping=mapping)

# 后续调用或保存重开后，使用同样的起帧、比例和根运动选项核验
rt.verify(clip, 5, mapping=mapping)
```

- `profile()` 检查 ready、missing、ambiguous、invalid、no_reference 和 bones。优先使用 RigInfo 的 Quick Rig 和绑定数据，缺少时按名称和父链推断。裸关节树默认以第 0 帧为参考。自定义参考用 `reference_frame` 指定静止帧，应保留在写入范围之外。多绑定指定 rig 所有者，纯骨架多根指定根关节。
- `bone_map(clip)` 列出两端路径、匹配骨对、未映射槽位和比例。手工修正例为 `overrides={'arm_l':'upperarm_l'}`，也接受唯一 UUID 或完整关节名路径列表。源端在 capture 或 save_clip 修正，目标端在 save_map 或 transfer 修正。已保存的 mapping 与临时覆盖互斥。文件默认不覆盖。动作剪辑不含网格、工具锁、相机、曲线切线或原始关键帧稀疏布局。
- 自动比例取两侧髋膝踝链平均长度比。root 默认 relative，按绑定骨盆位置迁移差值。absolute 对世界位置乘比例，anchored 把源首帧落到目标参考骨盆，in_place 固定水平位置、保留垂直起伏。scale 可手动指定，offset 为额外 XYZ 位移。按帧一对一，无帧率转换。
- 目标基础层需可写。按目标人物所属轨道逐帧生成 FK 键。预览返回 occupied。已有键默认拒绝，明确覆盖才传 overwrite=True。即使原区间无键，插键也会改变附近插值。扩展、建键、求解是分步事务，失败后检查现场，勿重复盲写。先在副本验证。
- `status='measured'` 表示已读回。root_error 为骨盆最大位置误差，rotation_rms 和 rotation_max 比较目标旋转计划与回读角度。geometry 另比较原动画的 12 条肢段方向及目标参考长度。误差单位为场景单位和度。需要落脚约束时另用 Animation.foot_slide / fix_foot。原生 `native('copy')` 和 `native('paste')` 依赖许可证，本机返回 license_blocked。独立迁移调用公开数据和求解接口。

## 人物动画编辑

以下为独立示例，适用于当前激活的副本。帧从 0 开始，范围含两端。先通过 `ct.Timeline.selection()` 和 `ct.Keyframe.list_keys()` 确认选区。轨道参数省略时用时间轴当前选轨。原生菜单命令会改选区，折叠组扩大选区时会拒绝操作。

```python
a = ct.Animation
a.copy_frames(25, 38, 124, layer_ids=tracks)  # 两端都要有键，可移到新帧
a.move_frames(10, 10, 'right')               # 移动一个刻度
a.remove_frame_after(10)                    # 压缩后续时间，保留第 10 帧
a.resize_interval(5, 15, 7)                 # 左端固定，缩到 5..11
a.merge_tracks(tracks)                      # 合并整条轨道，明确给出轨道列表
a.inbetweening(True)
a.inbetween_cleanup(True)                   # 补间时清理支撑点运动
a.interpolate(5, 10, 'AI')                  # 改已有区间，另支持 LINEAR、STEP 等
a.apply_tween('average', .6, selected_interval=True, hard=True)
a.apply_tween('previous', .75, settings={'position_axis':'Y', 'rotation_axis':'Empty'})
a.cycle(5, 15, 'position_rotation')          # 也支持 plain、position、remove
a.cycles(5, 15)                             # 每轨是否与循环相交
a.cycle_zones(5, 15, tracks)                # 只读，分别列出每条轨道的活动及非活动帧
a.foot_slide(points, 5, 15)
a.fix_foot(points, 5, 15, mode='pin')
```

- Tween Machine 使用当前模型选区。可选 average、next、previous、inertial、inverse_inertial、interpolation。强度范围 (0,1]，默认只作用于关键帧。`tween_settings()` 给出空间、轴向和松弛选项。按次覆盖不会保存到面板。检查 `changed_samples`，旧的 `tween` 和 `edit_selection` 只回报派发。
- `points` 为同一只脚的 FulcrumPoint 名称或 UUID 列表。只在明确的着地区间修复。native 和 keep_keys 调用宿主，后者保留关键姿势，遇到关键帧本身滑动可能返回 not_improved。pin 按首帧 XZ 对齐已有关键帧，要求两端有键，自动定位所属轨道。读取 after.max_drift 判断残余，单位为场景单位。不会自动推断左右脚触地或坡面。
- `a.add_additive_layer()` 返回 index，新增后需 `a.configure_additive_layer(index, weight=1, enabled=True, make_current=True)` 才进入该层。编辑完成用 `a.configure_additive_layer(-1, make_current=True)` 回基础层再评估混合。用 `additive_state()` 查索引，`rename_additive_layer` 改名，`move_additive_layer` 上下排序，`remove_additive_layer` 删除。排序后重新查询。
- **压平前保留副本。** `a.merge_additive_layers(backup_path=path)` 先另存到全新的 .casc，活动路径会改为该路径。压平后须另存结果到其他文件以保留备份。省略路径时不会备份。宿主撤销曾失败。压平与合轨的 status 仅检查当前帧，pose_mismatch 时查看 poses 并检查场景。跨帧保真需另行采样。

## 动作生成、实验 IK 和 Live Link

[Live Link 预览、姿势编辑与端口管理](LiveLinkPreview.md)包含三种播放模式、`paced=True` 短片示例和 `listen_edits` / `send_edits`。同机已有对齐动画时，优先从未启用原生服务的进程使用 `local` 和临时副本映射编辑。外部 Windows Python 用 `from CascadeurTools import LiveLinkHost as H` 和 `H.audit(pid)` 核对端口。退组仍保留原生绑定。

**动作生成会改写选区首尾的姿势。** 下面的范围来自 Backflip 临时副本。生成要求单一已绑定角色、完整可写人物轨道、区间两端有键、没有相交的循环，且已关闭物理预览。若宿主响应慢，先检查任务和当前动作，禁止因超时自动重发。

```python
from CascadeurTools import Actions

tracks = Actions.motion_tracks()
result = Actions.motion_generation(25, 38, tracks, confirm=True)
print(result["status"], result.get("changed_frames"))
```

`Menu.perform("View.MotionGeneration_Run", first=25, last=38, layer_ids=tracks, confirm=True)` 走同一实现。内部核对工具栏的真实入口、完成日志和逐帧点位置。动作生成与 `Actions.inbetween` 各自独立。

**人物姿势求解优先用 [IK](IK.md)**。七项求解都可在普通绑定的 Point 上运行，默认只预览。以 Cascy 第 0 帧左臂为例，以下调用返回目标位置、控制点计划和预测误差。

```python
import CascadeurTools as ct
ct.call('IK.chain', points=['arm_Box_l', 'forearm_Box_l'], target=[28, 102, 6], frame=0)
```

用 `ct.catalog("IK", details=True)` 查 11 个接口。获准写入且确认目标后，原参数加 `apply=True`。检查实际 `observed` 和 `status`。若为 `partial`，应用已经发生，应先检查或撤销。功能为逐帧 Python 几何求解，不开启实验开关。

**原生实验 IK** 仅用于已有松弛点的专用测试副本。动作菜单通过后，封装会核对字段并在需要时补全新增行为。这可能形成多个撤销步骤。旋转限制初始角度上下限均为零。`verified` 的范围是 `behaviour_fields`。本机 28 对独立求解实验均未确认原生求解效果。`Actions.ik("frames", [box])` 仅适用于已有松弛点、尚无同组三点框架的对象。禁止在任何帧数下新建 Relaxation。开启实验求解时不要运行时间轴迭代或 Tween 松弛。旧版七项合并存档含重复框架，仅供离线查证。

**Live Link 本机预检** 可用 `Actions.live_link_preflight(0, 4)` 读取根关节、父子关系、端点局部变换变化和发送端入口状态。静态场景可查询第 0 帧到第 0 帧。该操作不连接 UE，`connection_verified` 保持为假。

**UE 5.8 收流** 仅在明确允许连接时用 `Actions.service("live_link", confirm=True)` 激活源。UE 中要选专用 Cascadeur Live Link 源，连接前逐字核对动画路径，选中的动画序列会被改写。

## 高风险操作和专用前提

本机已隔离循环非活动区写入。拉伸模式用 `Actions.timeline_tool("stretch", tracks, first, last)`，仅进入模式。等距网格要先将等距相机对准坐标轴，再用 `Actions.grid("toggle")`，按画面判断结果。

以下为独立调用示例。传入当前副本的明确对象 UUID 和本地文件路径，按需选取。绑定、解除、设置显示标志、清除速度、骨骼编号和求解都可能写入场景。

```python
from CascadeurTools import Actions, AutoPhysics, Skeleton

Actions.image_binding(mesh_id)
Actions.bind_image(mesh_id, png_path, confirm=True)
Actions.camera_tool("textures", reference=mesh_id, value=True)
Actions.media("unbind_images", [mesh_id], confirm=True)

Skeleton.bone_ids()
Skeleton.import_bone_ids(json_path, confirm=True)
Actions.trajectory_tangents([point_id], current_key=True)
AutoPhysics.ballistic("fix_rotation", solver="point_masses",
                      first=53, last=77, fixation=65, insert_keys=True)
```

- 图片入口仅在未绑定的网格上挂一张本地图片。显示参数为该网格的“始终显示纹理”，关闭后恢复常规显示规则。不会强制隐藏所有纹理。
- 骨骼映射文件示例为 `[{"joint":"head","index":0,"imported":true,"exported":true}]`。joint 可为唯一名称或 UUID，索引为非负 32 位有符号整数。禁止重复索引或覆盖已有编号。该 JSON 是本库格式。
- 清除速度要先启用轨迹编辑并定位到目标关键帧，仅处理已核对全局坐标的单对象 XYZ 位置曲线。点质量近似求解会围绕固定姿势改变其他帧，`insert_keys=True` 允许补键。单独派发原生固定帧命令只返回未确认的请求。

## 批量与 JSON 调用

```python
ct.batch([
    {'op': 'Scene.info'},
    {'op': 'Skeleton.joints', 'args': {'limit': 20}},
    {'op': 'Keyframe.list_keys'}
])
```

批处理会先核对所有函数签名，按顺序执行，默认遇到异常就停止。`completed` 包含抛出异常的那一项。请检查每项的 `ok` 以及 `result` 内的业务状态。批处理不会自动回滚，收到失败或超时后先查现状，不要重放整批写入。需要依据结果决定是否继续时，用 [Workflow 的 require 条件](Workflow.md)。

### 离线预检与精简查询

```python
import CascadeurTools as ct

request = {"batch": [
    {"op": "Scene.info"},
    {"op": "Keyframe.list_keys", "args": {"first": 0, "last": 120, "summary": True}}
]}
print(ct.validate(request))
print(ct.catalog(module="Keyframe", query="key", names_only=True))
```

`ct.validate` 可在普通 Python 中接收请求字典或 JSON 文本。它核对请求结构、签名以及内嵌工作流、`Jobs.submit` 和 `Jobs.start` 的静态条件，不执行操作。预检成功后，在编辑器中用 `ct.execute(request)`，在外部用 `ct.Bridge.run(request)`。`Bridge.script` 也会先做本地预检。场景状态、动态引用和具体操作的取值范围仍要在执行时核实。

命令行收到失败、阻塞、取消或超时等明确失败回执时返回退出码 1，包括批次中嵌套的失败结果。JSON 结果保留在标准输出。预检或连接异常写入标准错误。`pending` 仍需后续轮询，退出码 0 无法证明原生效果已达标。`Jobs.history` 是历史查询，历史失败不会使本次查询失败。

单条请求只接受 `op` 和可选的 `args` 对象。批量请求只接受非空 `batch` 数组和可选的布尔值 `stop_on_error`。仅显式 `false` 允许抛出异常后继续。两种请求混用、拼错外层字段、JSON 文本中出现重复键或非有限数都会被拒绝。`batch[1]` 指第二项。

`Keyframe.list_keys(summary=True)` 为每条轨道保留 `layer_id` 和 `name`，返回闭区间内的 `count`、`first`、`last`。区间内无键时计数为 0，首尾均为 `null`。要读帧号列表请省略 `summary`，要读插值和切线请单独用 `details=True`。

优先在长区间使用摘要。以下是后空翻人物副本的实测结果，按紧凑 UTF-8 JSON 计量，只比较关键帧查询返回体。短区间直接查列表可能更省。

| 人物轨道和范围 | 键数 | 完整列表 | 摘要 |
|---|---:|---:|---:|
| 原始 14 轨，0 至 123 帧 | 1,010 | 4,214 字节 | 1,400 字节 |
| 原始 14 轨，只查第 1 帧 | 6 | 1,123 字节 | 1,403 字节 |
| 扩展后 13 条人物轨道，0 至 899 帧逐帧打键 | 11,700 | 46,397 字节 | 1,313 字节 |

最后一项逐轨检查了每个帧号。摘要将返回体缩小了约 97.2%，不能据此推算整次任务的 token 降幅或播放帧率。

外部终端（当前目录为仓库根目录）：

```powershell
python -m CascadeurTools health
python -m CascadeurTools catalog --module Pose
python -m CascadeurTools help --query Pose.set_transform
python -m CascadeurTools Scene.info
python -m CascadeurTools --request CascadeurTools/examples/inspect.json
python -m CascadeurTools --request CascadeurTools/examples/inspect_compact.json --validate
python -m CascadeurTools --request CascadeurTools/examples/inspect_compact.json --compact
```

`--request` 读取 UTF-8 JSON，避免 Windows 命令行复杂转义。`--script` 仅生成可粘贴进 MCP 的单行表达式。Bridge 使用已经配置的 `http://127.0.0.1:8765/mcp`，绕过系统代理，不会安装新服务或自动重试写操作。

### 队列与继续等待

仅在外部 Python 中等待。确保当前是可编辑的临时副本，拥有第 8、11 帧，且当前帧不在第 8 帧。以下代码将移动时间轴。

```python
from CascadeurTools import Bridge

def move(frame):
    return dict(op="Timeline.set_frame", args={"frame": frame}, stable=2,
                checks=[dict(op="Timeline.info", path=["frame"], equals=frame)])

receipt = Bridge.run_queue([move(8), move(11)], interval=0.2, max_polls=5)
print(receipt)
```

队列先复制并检查所有任务的静态参数，再逐项派发。每项都要得到 `completed` 才会继续。执行期的场景条件仍可能失败，已完成的写入不会回滚。只在同一活动场景使用，运行期间不要切换标签页。

- `max_polls` 为可选正整数。单任务及队列的每一项按 `Jobs.status` 次数计算，工作流按 `Workflow.advance` 次数计算。首次启动不计入次数。省略时继续等待宿主给出终态。次数上限不改变任务超时或单次网络超时。
- 如果队列的最后一项 `receipt["results"][-1]` 返回 `status="pending"` 和 `stopped="poll_limit"`，保留其 `job_id`，确认原场景后用 `Bridge.wait(job_id, max_polls=5)` 继续。队列其余任务没有派发，不会自动续跑。工作流改用 `Bridge.resume_workflow(job_id)`。中断后先查 `Jobs.active`、`Jobs.history` 和 `Workflow.active`，不要重发写操作。
- 位置验证用 `Pose.check_position(reference, target, frame=0, tolerance=0.0001)`。默认世界空间，返回宿主求值后的坐标、三维欧氏距离和 `matched`。骨架约束可能改变写入值。此接口只读，误差超限时不会自动重写。要等待连续两次达标，给 `Jobs.submit` 传 `stable=2` 和 `checks=[dict(op="Pose.check_position", args=dict(reference=ref, target=xyz, frame=0), path=["matched"], equals=True)]`，其中 `ref` 和 `xyz` 需换为实际控制点和目标。目标已满足时无需派发。

在专用空白测试环境运行 `python -m CascadeurTools.Regression requests jobs --fail-fast`，可在独立后空翻样例副本上检查关键帧摘要、无效请求拦截、按异常停止或继续、连续读回及任务终态。

## 少用的原生功能

先看 `API.members(target='app')` 或 `API.stub_index(query='Camera')`，再调用 `API.invoke`。`API.pipeline` 支持保留原生中间值的调用链，不需要临时写遍历/转换代码：

```python
ct.API.pipeline([
    {'target': 'scene', 'call': 'model_viewer', 'as': 'mv'},
    {'target': 'mv', 'call': 'get_objects', 'as': 'objects'}
])
```

参数支持 `{'$ref':'引用名'}`、`{'$type':'csc.model.ObjectId','args':['UUID']}`、`{'$enum':'csc.model.DataMode.Animation'}`、`{'$set':[...]} `。编辑器只能在 `pipeline(edit=True)` 的事务内使用，其目标名为 `model_editor`、`update_editor`、`scene_updater`，`session=True` 时还可用 `session`。原生接口是高级入口，仍需遵守该接口的语义和类型。

## 一次调用并等待结果

在外部 Python 使用现有官方 MCP。以下是独立示例，按任务选择一个；先打开合适的角色副本并等工具栏稳定，动画操作前选中人物控制点及时间轴区间。

```python
from CascadeurTools import Bridge
result = Bridge.run_job("physics", "keys")  # 起始开关为关闭；全部帧改为 "all"
# result = Bridge.run_job("unbaking", "keys", point_tolerance=0.001)
# result = Bridge.run_job("rig", allow_hinge_warnings=True)  # 仅在未绑定骨架上
print(result)
```

直接使用 run_script 时，先 `ct.call("Jobs.start", kind="physics", mode="all")`，再在**后续调用**中以 `ct.call("Jobs.status", job_id=编号)` 推进求解、应用及验证。不要在宿主中循环等待，也不要批量重放。`Jobs.active()` 查询当前任务，`Jobs.history(10)` 查询最近终态，进程内最多保留 64 条。一次只有一个活动任务。`Jobs.cancel` 停止跟踪，不撤销已发出的操作。`completed` 表示观察到结果，`blocked` 需检查弹窗，`failed` 表示检查失败，`timeout` 包括未观察到变化的情况。切勿在执行期间切换场景或编辑动画。时间限制不强制中断原生调用。

### 通用任务

以下示例要求当前帧为 0 且下一帧为 1。提交后保存 job_id，单独调用 status，默认连续两次达到目标才完成。

```python
task = dict(op='Scene.run_action', args={'action_id':'Timeline.Next frame'},
            checks=[dict(op='Timeline.info', path=['frame'], equals=1),
                    dict(op='Scene.info', path=['frame'], changed=True)])
job = ct.Jobs.submit(**task)
# 在后续 MCP 请求中调用 ct.Jobs.status(job['job_id'])
```

- 每条检查可传 args。path 由字典键和非负下标组成，默认比较完整返回值。equals 可配绝对误差 tolerance，changed=True 与派发前基线比较。路径必须在基线和结果中都存在。所有条件起初已成立时拒绝派发。stable 指连续满足次数。检查只允许 Jobs.py 的 _READ 清单，双用途查询禁止传写参数。
- 外部 Python 可用 `ct.Bridge.run_verified(**task)` 或 `ct.Bridge.run_queue([task1, task2])`，队列在首个未完成任务处停止。断线后检查 active 和 history。只执行已获授权的同场景操作，避免切页、无限播放和模态菜单。物理、绑定、反烘焙优先用专用 start。任意菜单的成功标准由调用方提供，选用操作特有的结果，避免把无关变化当成成功。

### 人物自动回归

宿主开启官方脚本服务并停止播放、预览和其他任务。外部终端在仓库根目录执行 `python -m CascadeurTools.Regression`。指定用例可用 `python -m CascadeurTools.Regression jobs workspace --repeat 2 --fail-fast`。用 `--help` 查看名称。修改代码后先在宿主使用 ct.reload_tools()，已加载的测试模块需要单独重载。

运行器串行打开专用副本，按阶段记录 tests/artifacts/suite_*/report.json 与各人物目录的 report.json。只清理当前批次拥有的测试页，并核对原活动页和页签列表。出现原生弹窗、网络结果未知、未能安全清理时停止，保留现场供检查。运行期间不要操作宿主或启动第二轮。失败返回非零退出码。用例覆盖各批代表场景，不等于逐个运行全部 API。

- `Rigging.infer_template()` 优先选择完整路径匹配且槽位最多的内置模板。未命中时用双足主干 21 槽、名称别名、左右侧与父链推断。歧义、缺失、错链会停止；可用 `overrides={"arm_l": "关节 UUID"}` 修正。无法从任意匿名骨架推断全部手指或扭转骨。`Rigging.auto_rig()` 只接受未绑定的活动角色；显式允许后仅自动确认已知的反向铰链提示。遇到其他警告会保留绑定模式，检查现场而非重跑。
- `Unbaking.configure(interpolation_difference=4, fingers_difference=2.5, ik_preference=.4, clamp_preference=.6)` 返回 before / observed。第一个是场景参数（0.1–100），其余是应用偏好（手指 0–100，两个偏好用 0–1）。临时改动后用 `Unbaking.configure(**result["before"])` 恢复。
- `AutoPhysics.enabled()` 读取当前开关，`set_enabled(bool)` 设定并回读。仅在预览求解已经完成时直接 `AutoPhysics.apply("keys")`，否则优先用 Jobs。物理任务检查本机当前日志新增的求解结束标记，回读点位置，keys 模式还验证键布局。该标记不含场景 ID，按单一宿主和单任务使用。键计数包含场景所有轨道。
- 部分接口通过宿主自带 PySide6 调用 2026.2.3 的 Qt 模型，依赖可见且唯一的工具栏及匹配的弹窗文本；不是无界面模式。场景切换中、布局隐藏或升级后模型不匹配会停止。窗口设置操作只关闭自身打开的设置页。

## 人物精确控制

手部、脚部或其他已打键的 Point 需要精确定位时，使用 `Pose.place_point`。目标是世界空间 XYZ，误差是三维欧氏距离，单位与场景一致。先在可撤销的副本预览，核对角色、控制点及帧号。

```python
import CascadeurTools as ct

hand = ct.Pose.get_transform("hand_MainPoint_l", frame=0)
x, y, z = hand["position"]
goal = dict(reference=hand["id"], frame=0, target=[x + 0.5, y, z])
print(ct.Pose.place_point(**goal))
# 确认目标后执行一次
# print(ct.Pose.place_point(**goal, apply=True))
# 在下一次请求使用同一个绝对目标复核，不要再按当前位置累加偏移
# print(ct.Pose.check_position(**goal))
```

只驱动指定的控制点。绑定可能带动其他控制点。默认容差 0.0001，单事务内最多 12 次更新，达到容差就停止。预览返回 `already_matched`。实际调用返回 `matched`、`distance`、`observed` 和 `passes`，已达标时 `unchanged` 且不写入。若为 `partial`，先检查实际位置、键和撤销历史，禁止自动重试。要求可写关键帧、未锁定的平移通道、唯一人物绑定，避开循环、物理预览、常驻 IK 和播放。通用位姿和旋转仍用 `set_transform`。

外部等待可用 `Bridge.run_verified("Pose.place_point", checks, args=dict(goal, apply=True))`，其中 `checks=[dict(op="Pose.check_position", args=goal, path=["matched"], equals=True)]`。已达标就跳过提交。检查点阶段显式传入 `frame`、`apply=True`，以独立 `Pose.check_position` 和 `require` 结束。专用空白宿主上可运行 `python -m CascadeurTools.Regression placement fidelity --fail-fast` 复测。

在已绑定的活动角色上操作。下例取 Cascy 第 0 帧，使用宿主 Python。将姿势保存至文件可避免 MCP 输出整个快照。

```python
ct.AutoPosing.set_enabled(True)
hands = ['hand_MainPoint_l', 'hand_MainPoint_r']
ct.AutoPosing.locks(hands)
pose = ct.Pose.capture_character()
targets = {name: ct.Pose.get_transform(name)['position'] for name in hands}
targets[hands[0]][1] += 14
targets[hands[1]][1] += 9
result = ct.AutoPosing.solve(targets)
print(result['status'], result['maximum'])
ct.AutoPosing.set_locked(hands, False)
print(ct.Pose.restore_character(pose))
```

- 自动姿势要用工具手柄。先 `AutoPosing.handles()` 查找，按当前帧轴心与 AutoPosingLink 的世界位置匹配，优先 Point，容差 0.001。重合或无对应点时查看位置并用实时 handle ID。重建或重载后重新查询。查询会暂时改变选择和播放头，可能增加撤销记录。按名称操作须唯一，只有一个已选手柄时 `state()['selected_locked']` 才有值。
- `set_locked(hands, True, 2, 5, insert_keys=True)` 在闭区间逐帧回读，允许补齐缺键。默认不补键。未能匹配模型的手柄不能推断轨道。原生 `auto_unlock` 重新计算约束，明确解锁用 `set_locked(hands, False)`。求解需要已打键的模型控制点，结束时保留目标锁，无法达到容差返回 partial。多步操作发生错误时检查已改动的帧。
- `Controller.configure(hands, translate=[True,False,True], rotate=False, visible=True)` 操作 XYZ 轴锁和属性，缺失时新建静态通道，跨所有帧。操作器锁不限制脚本直接写数据。用 `Controller.kinematics(hands,'FK',frame=2)` 改已有关键帧和其后区间，影响对应整条轨道上的对象。省略模式即查询。视口用 `Controller.set_mode('point')`。
- `Pose.save_character(path,frame=41)` 保存 JSON，`Pose.load_character(path,frame=57,insert_keys=True)` 恢复。多角色用 rig 指定 RigInfo 所属对象。匹配同一绑定的 UUID、名称、类型与通道。覆盖关节及绑定对象的有效 Transform，包含世界和局部位置、旋转及局部缩放。不复制动画曲线、工具锁、可见性或物理设置。写入是一次撤销操作，若回读超差会报错，需检查或撤销。默认不新增键，锁定轨道拒绝操作。旧 `Pose.capture` 对无局部变换的点标明 global，只记录已绑定通道。

## 场景工作状态与补充用法

- 在活动场景调用 `ct.Scene.save_workspace(path)`，例如传入新路径 `D:/work/shot.casc`。同时生成 `shot.casc.tools.json`。两个文件均默认防覆盖，写入分两步完成，出错后检查两个文件。普通 `save_as` 不会更新配套文件。
- 用 `ct.Scene.open_file(path)` 打开保存的场景，等工具栏稳定，在下一次 MCP 调用执行 `ct.Scene.restore_workspace(check_only=True)` 只读比较。确认要恢复时用 `ct.Scene.restore_workspace()`。只用可信的配套文件，SHA-256 校验用于发现错配。重存过的场景需要重新生成配套文件。
- `Scene.workspace_state()` 读取当前快照。v2 增加状态校验和、逐轨选择、目录展开、叠加层、播放选项、自动姿势、视口显示与可选性。按场景设置的路径和控件索引恢复数值、枚举、开关及复合控件，物理设置复用专用校验。原有对象选区、视口、范围、绑定和反烘焙继续支持。v1 缺少的字段列入 legacy_missing。保存前停止播放和物理预览。可显式传 `preferences=True` 恢复反烘焙全局偏好，默认保留当前值。原生部分开关会跨场景共享。
- 恢复非原子，不重放求解、命令历史、重置按钮或受限碰撞功能。先检查 remaining、errors 和 skipped，下一次请求再只读复核。matched_observable 表示采集范围内一致。场景模型、控制器动画和绑定数据由 .casc 本身承载，快照不会回滚未保存的动作编辑。工具私有缓存、模态窗口、已失效的临时工具 ID 不保证可恢复。
- `Bridge.run_job("physics", "keys", require_pro=True)` 要求宿主允许 Pro 且日志未报告仅地面交互，否则关闭预览并拒绝应用。查看 `collision_scope`，其中 `pro_available` 只表示许可允许，实际接触还需空间位置对照。
- `Bridge.run_job("rig", create_autoposing=False)` 已用 Sabertooth 未绑定骨架测试。Quadruped 模板调用官方四足生成器。当前许可不能使用四足自动姿势。
- `ct.FBX.export_glb` 和 `ct.FBX.import_glb` 直接接受 `.gltf`。用 `ct.FBX.inspect_gltf(path)` 检查 JSON、内嵌或本目录及子目录的资源、缓冲区长度和视图边界。未提供完整 glTF 规范校验。

## 使用边界

- 位置使用场景单位；四元数顺序 `[w,x,y,z]`；Euler 是 XYZ 弧度。Cascadeur Transform 的缩放是 `local_scale`，全局姿势返回的缩放明确标注 `scale_space='local'`。
- 对象名字必须唯一，推荐使用 UUID。场景重载后重新查询 ID。
- `Timeline.extend` 增加动画长度；`set_range` 只设置播放范围。帧通常从 0 开始，复制的源区间两端必须是关键帧，复制范围包含两端。
- `dispatched` 只表示命令已发出，`pending` 表示尚未确认完成，`returned` 只表示无返回值的原生方法返回了；均不等于计算完成。
- 菜单动作依赖活动场景、当前选择、版本和许可证。597 个动作包含 483 个原有条目和 114 个新增的现场菜单 ID。逐项执行证据见验证记录。
- 当前公开 Python API 并未暴露全部 GUI 功能。工具库完整提供本机公开接口的通用访问路径与常用封装；不能把未公开功能、不同许可证能力或未测试角色生成称为已验证支持。
- `Rigging.build_from_json` 使用完整 RigBuilder JSON，要求活动场景有匹配的未绑定骨架。已在 Feldsher 副本生成绑定；Quick Rig 分配模板格式不同。返回的 warnings 仅含预检信息，原生变换警告另见 MCP 消息。
- 带动作的双足蒙皮角色优先按[参考姿势绑定流程](Quality.md#带动画的-quick-rig)执行。在未绑定副本中先查 `Rigging.bind_plan(path)`，核实预期道具、膝肘方向及近伸直腿的 `leg_calibration`，再用 `Rigging.auto_rig(path, use_bind_pose=True)`。此选项保留原动作作为验收基准，不自动接受反向铰链提示。检查 `status` 和 `bind.ok`。运行 `python -m CascadeurTools.Regression quick_bind --fail-fast` 可在专用空白宿主复测生成与保存重开后的效果。
- 手动分步绑定用 `Rigging.match_template(path)` 只读检查关节和祖先路径，查看 missing / ambiguous。通过后在活动副本调用 `Rigging.enter()`，再 `Rigging.create_from_template(path)`。先处理宿主警告、确认 `Rigging.status()['prototype_count']` 符合预期，再 `Rigging.finish()`。加载模板只设置编辑器。
- `AutoPosing.update()` 会重新求解，输入点也可能移动。`AutoPhysics.snap()` 可能弹出 APPLY AUTOPHYSICS；确认 All Frames 或 Only keys 后回读动画。Only keys 保留本次测试的键布局，但中间帧的求值位置也会变化。
- `FBX.export_glb` 和 `FBX.import_glb` 默认不带动画。动画往返两端传 `options={"include_animation": True, "fps": 30.0}`（按素材调整帧率）。导入后另一次 MCP 调用再回读和关闭，不要在同一个脚本中导入并关闭该页。
- `Timeline.select` 若发现实际帧或轨道不符会尝试恢复原选区并报错；先展开折叠轨道再重试。`Unbaking.run('full')` 会改变采样位置；仅提取用 `'keys'`；单独调整用 `'interpolation'`，它也可能新增关键帧。

## 菜单与原生接口审计

用短查询找到参数和前提。以下为宿主中的只读调用。

```python
ct.Menu.items("镜像")
ct.Menu.describe("Commands.Constrain.Points")
ct.Menu.scripts("spherical")
ct.Audit.lookup("ModelViewer.get_objects")
ct.Audit.menus()
ct.Audit.native()
```

- `Menu.describe` 给出精确 ID、实时路径、风险和建议调用方式。先检查 `route.required` 与 `requires_opt_in`。仅在明确需要执行时传入相应开关。菜单是否启用由当前场景决定。历史动作可能已失效。旧的 `Scene.run_action` 和 `API.action` 仍为底层直通。
- `Menu.scripts` 离线解析厂商命令的描述、入口、文件和行号。不会导入或执行脚本。`Audit.save(folder)` 在未使用的新目录写出两份完整 JSON。升级后先重建索引，核对 `stale`、`runtime_extra`、`receiver_errors`、`missing_from_catalog` 和 `unresolved_scripts`。
- `Audit.lookup` 中的 `present` 只确认声明与运行时成员能对上。重载共享同一路径。需要实例时先构造对象或用 `as` 保留上一步返回的对象。回调类接口可能需要宿主 Python 函数，场景编辑优先用 `API.pipeline(edit=True)`。不要跨调用保存原生引用。

```python
ct.API.pipeline([
    {"target":"layers","call":"layer","args":[{"$layer":"Hand_L"}],"as":"left","emit":False},
    {"target":"left","get":"header.name"},
    {"target":"model","call":"get_object_name","args":[{"$object":"hand_MainPoint_l"}]}
])
```

`emit=False` 跳过中间值序列化。参数支持 `$ref`、`$object`、`$layer`、`$type`、`$enum`、`$set`、`$tuple`、`$map`（键值对列表）、`$array`（有限 float32）、`$keys`、`$item`（对象和键）、`$slice`（对象、起点、终点）。编辑没有统一回滚保证。

### 在已授权副本中操作

- 创建对象前清空选择，`Menu.create('locator')` 返回新对象 ID。独立 Transform 和 Locator 之间可用 `Controller.constrain(driver,target)`。原生变换约束初始关闭，在目标关键帧用 `Controller.constraint(target,True,update_on_frame=True)` 启用。Look At 无静态帧更新选项。
- `Controller.point_constraint(point,driver,operation='add',spherical=True)` 只接受明确的点及唯一命名的根变换或定位器。通过 `point_constraints(point)` 核对。旧版绑定可在关键帧指定 `enable` 或 `disable`。删除指定驱动用 `remove`。选择组槽位为 0 到 29，替换已占用槽需显式传 `replace=True`。
- `Keyframe.menu_section('interpolation','LINEAR',['Hand_L'],2,12)` 包括两端已有的键，省略末帧则只改当前指定键。操作保留新选区。另支持 `key_ik_fk` 和 `interval_ik_fk`。镜像用 `Pose.mirror_plane` 和 `Pose.mirror`，倒放用 `Animation.reverse`，还需抽查动作数据。
- `Viewport.components()` 的空值表示不支持该开关。先存 `controls()`，再用 `configure(ghosts='neighbors')` 等更改。跟踪需先选主体，`tracking(True,'objects')` 或 `tracking(True,'selection')`。缩减视口数会丢失被移除的相机。切换工具栏模式可能改变显示状态。

### 截图与视频

确认活动视口已取景。宿主 `Viewport.render(path)` 只派发单张 PNG。外部 Python 可用下列调用。输出目录必须不存在，父目录必须存在。PNG 检查使用 Pillow，静音 H.264 还需要 PyAV 与 libx264。

```python
from CascadeurTools import Bridge
Bridge.render_range("D:/shots/flip01",30,33,width=480,height=320,video=True,fps=30)
```

不要从 MCP 调用 RenderToFile 的原生序列或视频播放接口。实测原生序列曾导致进程退出。外部流程逐帧请求、回读图像、恢复原帧并检查视频解码数量。中途不要切页或播放。断线后先查 `Viewport.render_state()`，确认外部任务已停并回到原页后才用 `recover=True`。也要目视检查构图。

可单独运行 `python -m CascadeurTools.Regression audit objects`。成功后汇总报告的 `coverage` 指向逐动作清单。空的 `dispatched_in` 表示这轮没有记录到对应派发，部分能力走原生接口。非空也只表示该通过阶段调用过此 ID。

## 依据与验证

本机依据：`resources/scripts/stubs/csc/`、`resources/scripts/python/pycsc/`、官方示例、绑定和动作脚本。在线补充：[官方 API](https://cascadeur.com/python-api/csc.html)、[官方动作 ID](https://cascadeur.com/help/category/301)、[API 覆盖说明](https://cascadeur.com/help/category/215)。

```powershell
python -m unittest discover -s CascadeurTools/tests -p 'test_*.py' -v
python -m compileall -q CascadeurTools
```

实机探针只用于专门的空白测试环境。运行生成的报告和导出物保存在 `tests/artifacts/`，可能包含本地路径、资产和场景内容。发布时请排除这些文件。
