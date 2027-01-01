# 使用 CascadeurTools

同一已打开的完整人物页可显式用 `Scene.open_file(path, reuse_open=True)`，命中时返回 `reused`，保留未保存编辑。需读取磁盘新版时不要复用。新建、激活、关页、回收与文件载入应分次串行，先等加载保护解除，切回保留页，再关闭临时页。完整加载仍有私有内存增长，复用测试和完整载入测试分开评估。

批量读取已保存的 .casc 动作优先用 `Sampling.capture_file`，它不含面板、选择组或未保存编辑。完整载入、关页和诊断须串行，不在空闲回调内连开文件。用专用空白宿主显式运行 `Regression file_soak`。可编辑混合贝塞尔超差时，在新副本上预览并显式选择 `repair_passes=1..4`，查看修复记录、净删键数及重开结果。禁止重放不确定的写入。

侧扭动作在未绑定副本中比较 `use_bind_pose=True, free_knees="left"`、`"right"` 或 `"both"`。手臂在接近伸直时出现重开偏差，可在新副本中加 `free_elbows="both"`。独立旋转会改变编辑自由度，默认保留铰链。务必保存重开再检查全片。私有内存预算可传 `Scene.open_file(path, private_limit_mib=12288)`。仅在已核实的专用空闲宿主检查 `Scene.memory_guard(menus=True)`，实验性菜单回收须显式加 `apply=True`，等下一次空闲后再核对私有提交量。

连续加载前读 `Scene.memory_guard()`，留意驻留量和私有提交量。`Scene.open_file` 在 Windows 上按默认阈值检查余量，必要时只回收当前进程。原生历史仍可能丢失，保留磁盘副本。见[连续加载与撤销](CascadeurTools/Quality.md#连续加载与撤销)。专用宿主仅留一个未命名空白页后再运行 `python -m CascadeurTools.Regression quick_bind quick_twist fidelity bezier_gaps placement history --fail-fast`。

参考姿势绑定前关闭实验性 IK 和物理预览。近伸直时会微调已打键的手脚控制点，检查 `bind.arm_corrections`、`bind.knee_corrections` 与全片误差。高速动作可比较 `mode="editable"` 默认线性方案和 `bezier_fk=True`，完整选轨还可能改变联动轨的插值，检查原生切线的写后误差。不要依赖撤销历史恢复副本。

带动作的单个双足蒙皮人物先看 [Quick Rig 参考姿势](CascadeurTools/Quality.md#带动画的-quick-rig)。用 `Rigging.bind_plan` 检查主网格、道具、铰链和 `leg_calibration`，核对副本后用 `Rigging.auto_rig(..., use_bind_pose=True)`，检查 `bind.ok` 和膝、足误差。可编辑减键查看 `retained_layers`、逐轨 `layer_plans` 和总量 `planned_sections`。专用空白宿主可运行 `python -m CascadeurTools.Regression quick_bind fidelity placement --fail-fast`。

已打键的人物控制点用 `Pose.place_point` 预览。确认后显式传 `apply=True`，另一次请求用同一绝对目标和 `Pose.check_position` 复核。减键先看 [人物反烘焙](CascadeurTools/Quality.md#人物反烘焙)，使用 `Unbaking.reduce`，检查保留轨道、保护帧和全片误差。实机回归仅在专用空白宿主运行 `python -m CascadeurTools.Regression placement fidelity --fail-fast`。

队列用 `Bridge.run_queue`，先校验全部任务，执行中首个未完成项会阻止后续派发。外部轮询可传 `max_polls`，到限时检查 `stopped` 与 `job_id`。单任务用 `Bridge.wait`，工作流用 `Bridge.resume_workflow`，均须确认原场景和编号。验收位置用 `Pose.check_position` 读回 `distance` 与 `matched`，不自动重放写操作。见[队列与继续等待](CascadeurTools/README.md#队列与继续等待)。

按需读取。先用 `ct.catalog(module="Pose", names_only=True)` 筛选，再用 `ct.help("Pose.capture")` 查参数。长动画先用 `ct.Keyframe.list_keys(summary=True)` 或 [精简检查示例](CascadeurTools/examples/inspect_compact.json)。可用 `ct.validate(request)` 或 `--validate` 离线检查请求。批处理遇到异常默认停止，具体效果仍要检查回执和实际场景。

可选 [Windows 线程调度](CascadeurTools/InteractiveIK.md#可选的-windows-线程调度) 仅用于独立空闲宿主。在已匹配 Qt 及 TBB 接口 11103 且自行编译两个模块的 Windows x64 混合架构机器，先预检下述参数并加 parallel_limit=6。临时更改 GUI 调度和宿主内 TBB 并行上限。默认 0。停止或中断检查 scheduler_restored，勿同时运行其他任务。900 帧有连续通过记录，长拖动仍偶发迟到。

大窗口单点可在副本试 timeline_window=16, quiet_outliner=True, pipeline=True，预热约 1 秒再拖动。仅在已用匹配 SDK 自行编译可信 CTFrameClock 时加 render_clock=True。默认不加载。分别检查 render.cadence_ok、cadence_ok 和最长间隔，Qt 时间不等于屏幕发光时间。见 [可选的 Qt 渲染线程计时](CascadeurTools/InteractiveIK.md#可选的-qt-渲染线程计时)。

长序列在场景副本先预检 InteractiveIK.native_point(..., quiet_outliner=True, timeline_window=48, pipeline=True)。目标按正序传，临时窗口使序列倒序提交，最后停在起始帧。正序依赖保持 timeline_window=0。拖动可试 32 帧窗口，等界面稳定再按 Alt 左键。结束检查 range_restored、outliner_restored、synced、swapped、commands、cadence_ok。切勿在操作中改时间轴、切页或重复发写命令。见 [多轨长序列与大窗口](CascadeurTools/InteractiveIK.md#多轨长序列与大窗口)。

长时间单点编辑可在副本预检 quiet_outliner=True。要求停靠大纲、三栏无筛选、播放和可见区间都覆盖目标。临时按随机名称筛掉所有行，结束查 outliner_restored，勿覆盖其他筛选。窗口换帧、事件延迟、超期计数分别核对。902 帧完整 Quinn 新动作只给 Hand_L 逐帧打键，一轮 900 次通过。多轨长序列、负载变化与持续交互仍可能超时。禁止删用户键来复现。

保留完整控制器和蒙皮、仅移动一个已选 Point 时，先读 InteractiveIK.md 的原生单点移动。在独立副本预检 InteractiveIK.native_point，默认不写，确认目标、键、驱动范围后才 apply=True。逐次临时调整相机和方向键步长。勿并发切页、播放或改设置。用 status 核对状态、transactions、commands、cadence_ok、misses、swapped、peak_error、outside 和 verify_skin。选填 autosave_period 需已知宿主间隔秒数。长拖动仍可能停顿，禁止盲重试。

Bridge 常规查询保留导入缓存。仅在更新代码且无活动任务时执行 ct.reload_tools()。保留完整绑定和蒙皮时，先用 LiveIK.driven_layers 查询驱动轨道，新建副本只烘焙必要轨道。禁止删减已有动画键来提速。逐帧提交用 sequence 的 block_size=1，核对 transactions、late_frames、transaction_ms、outside 和最终整段误差。drag 完成后核对 outside，partial 表示可能已写入，禁止直接重试。LiveIK 显式控制链在完整绑定上未达稳定 30 fps。

已烘焙且无控制器绑定的 FK 蒙皮副本可用 InteractiveIK.joint_ik，先预检三关节链，明确授权后 apply=True。不可为提速直接拆除用户绑定。完成后核对 transactions、misses、cadence_ok、outside 与独立蒙皮验证。用 idle_probe 测空闲回调，测量时避免并行切页和文件传输。

三维拖动显式设 depth_step。轻量链用 InteractiveIK.proxy_create → proxy_capture → 激活原页 → proxy_commit 预检，再经授权 apply=True。核对 state、peak_error、outside 与蒙皮，partial 或 unverified 先检查，禁止直接重试。proxy_forget 只解绑。每次重新查询页号，勿按旧索引关闭。分别报告独立事务、Qt 读回和换帧，不能据此推断硬件延迟。

连续视口、拖动录制和 UE 关卡渲染先读 [InteractiveIK.md](CascadeurTools/InteractiveIK.md)。授权副本保持可见，检查 status、pending 和 lost_slots。预览不写键，录制后另行预检提交，丢样默认拒绝。drag 显式确认后按住即写当前键，检查 held_writes 和 peak_error。realtime 跳帧仅限本地预览。UE 仅独立可丢弃工程，核对世界类型、渲染变化和组件清理。

短事务逐帧写入和已有蒙皮角色的跨进程验证先读 [FastIK.md](CascadeurTools/FastIK.md)。只用授权副本和独立接收进程。先检查轨道、接收就绪和唯一会话，后查 completed、accepted、misses、提交后误差与两端蒙皮变化。禁止盲目重发，勿把事务内部速度当作视口帧率。

连续 IK 和本机跨软件交换先读 [LiveIK.md](CascadeurTools/LiveIK.md)。默认只读预览，follow 与 sequence 只在授权的逐帧打键副本运行。和 IKConstraints 共用唯一计时器。两端使用全新目录及同一 session，按帧读回并核对 report 和 status。超时或中断先核实已写范围，禁止重发。结束检查回调、播放与临时接收端。

长任务或断线恢复先读 [Recovery.md](CascadeurTools/Recovery.md)。仅在授权副本使用全新绝对路径。先查 Checkpoint.status、inspect、verify，核对版本和活动页。每次用刚验收的 token，verifying 只复核。writing 或 partial 时不要重发写入，先确认无在途任务，再显式 checkout、open_checkout、restore、advance，每次独立请求。不得覆盖旧页或公开检查点。

四足、异构或蒙皮重定向先读 [AdvancedRetarget.md](CascadeurTools/AdvancedRetarget.md)。检查站姿和映射方向，保护参考帧。只在授权副本预览后写入，后续请求复核关节、接地和蒙皮。绑定求解器可能改写目标，partial 时停下。

涉及分数帧率、重采样和 FBX 交换时先看 [Timing.md](CascadeurTools/Timing.md)。原始时钟与序号代理分开，导入用独立空白临时页，下一请求逐骨核验，导出后复读。不得用代理播放时长或键数证明姿势一致。

双足锁定先读 [Contact.md](CascadeurTools/Contact.md)。站姿标定后复用同一 profile、支撑面和求解锚点。先检查接触区间和预览，写入仅限授权副本，独立复测漂移、穿透与区间外姿势。

检查动画与精简曲线时先读 [Quality.md](CascadeurTools/Quality.md)。在授权副本预览 CurveOptimization，写后独立检查实际结果，partial 时先核实已有写入。

需要传参或按实际效果停止时优先用 [Workflow](CascadeurTools/Workflow.md)，多骨骼多帧读取用 Sampling，验收用 AnimationDiff。只返回所需字段。复采子集只证明该子集。工作流等待时按 job_id 在后续请求调用 Workflow.advance，禁止重发或并发改场景。

处理 Cascadeur 工作时先查 [README](README.md) 与 [函数速查](CascadeurTools/QUICK_REFERENCE.md)，优先复用现有工具库。按当前版本查询 ct.catalog 和 ct.help，使用官方本机 MCP 的 run_script。无须安装新的服务。

- 外部 Python 先运行 `python -m CascadeurTools health`，再读 `Scene.info`。在编辑器内直接导入工具库。不要把 stubs 加入运行路径。
- 不确定场景时先读活动页、选区、帧范围和锁定状态。UUID 只在当前场景有效。优先预览和备份，修改后回读。不得把示例中的对象名或区间当作用户目标。
- `ct.batch` 不保证回滚。打开、切换和关闭场景分次请求。遇到超时或断线先核查现场，禁止自动重发写操作。异步任务用 Jobs.status。Bridge.wait 只能在外部调用。
- 通用 IK 默认为预览，应用后检查 observed。暂停或停止常驻约束后再编辑、烘焙或切换场景。不要创建原生实验性 Relaxation、设置循环非活动区、重放隔离菜单或通过底层 API 绕过限制。
- 文件、界面、服务和实时回归只在获授权的范围内操作。Live Link 原生连接可能覆盖目标动画。确认所有权并仅移除自己的源。退组仅适用于特定 Windows 构建，操作前阅读 [Live Link 说明](CascadeurTools/LiveLinkPreview.md)。
- 同机已有对齐动画时优先使用 local，短片可显式指定 paced=True。映射姿势编辑只写已授权的临时动画副本，两端均需复核完成报告。原生退组保留套接字。用 LiveLinkHost.audit 区分各进程的端口，禁止强关句柄或自动重启编辑器。
- 修改后从仓库根目录执行 `python -W error -m unittest discover -s CascadeurTools/tests -p "test_*.py"` 及 `python -m compileall -q CascadeurTools`。实机回归需要独立空白场景和本机样例。不要提交测试产物、厂商资源、用户场景或个人配置。
