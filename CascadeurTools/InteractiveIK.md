# 连续显示、沿轨迹拖动录制和 UE 关卡验收

## 原生单点移动

`InteractiveIK.native_point` 是完整绑定人物的实验入口。适合用一个控制点的世界坐标驱动宿主求解。肘部、肩部等如何联动由原绑定决定。需要显式极向、关节旋转或多个控制点约束时仍用 LiveIK。只在可丢弃的副本操作。

1. 选中一个可写的 Point，例如 Quinn 的左手主点。单个 PointController 视口、全局平移、当前帧编辑。保留主工具栏及时间轴。停用播放、自动打键、跟踪、对齐锁定、轨迹编辑、自动物理、实验 IK、场景相机和叠加层。AutoPosing 视口也可预检，下面的数字仅对应 PointController。
2. 先准备好所有受影响轨道的键，播放范围须覆盖目标帧，设置范围后让宿主完成插值再启动。预检仅能验证所选点所在轨道的键覆盖，联动轨道需自行确认。测试副本有 13 条轨道，在 Torso、Arm_L、Hand_L 上逐帧打键。用 `LiveIK.driven_layers` 可检查已有控制链的驱动轨道。
3. 默认只预检。以下两种操作任选其一，启动后让出主线程。按预计结束时间另调 `ct.InteractiveIK.status()`，提前停止用 `stop()`，已写的姿势会保留。

```python
point = ct.Scene.selection()[0]["id"]
plan = ct.InteractiveIK.native_point(point)
# 确认副本及点位后，按 Alt + 左键拖动，滚轮或 Shift + 上下移动调深度
ct.InteractiveIK.native_point(point, horizontal=(1,1,0), vertical=(-1,1,2),
                              scale=.04, depth_step=.35, apply=True)
```

连续帧传 2 至 900 组世界坐标。下例假定已经准备第 1 至 121 帧，且起始点向各轴小幅偏移可达。目标须根据实际角色行程调整。

```python
import math
a = ct.Pose.get_transform(point, frame=1)["position"]
goals = [[a[0] + .4*math.cos(i/15), a[1] + .4*math.sin(i/15), a[2] + .2]
         for i in range(121)]
opts = dict(first=1, targets=goals, fps=30)
preview = ct.InteractiveIK.native_point(point, **opts)
# 检查 preview 和可达性后单独执行
ct.InteractiveIK.native_point(point, **opts, apply=True)
```

### 可选的 Windows 线程调度

仅在独立、空闲的测试宿主中启用。需要 Windows x64、单处理器组的混合架构 CPU、至少四个可用性能核心、普通优先级的 GUI 线程、无预设 CPU 集，以及下节的 Qt 计时模块。已实测 Cascadeur 2026.2.3、Qt 6.5.3、i7-14700K。默认 `parallel_limit=0`，不更改线程设置。不能满足条件时保持默认。

1. 按下节编译 CTFrameClock，再从 [Intel TBB 2020.3 发布页](https://github.com/uxlfoundation/oneTBB/releases/tag/v2020.3) 获取匹配的头文件和导入库。仅使用宿主已经加载的 `tbb.dll`，要求运行时接口 11103。不要复制 SDK 运行库到宿主目录。用 MSVC x64 开发者 PowerShell，在 `CascadeurTools/extras/CTFrameClock` 中执行下列命令，`TBBROOT` 指向包含 include 和 lib 的 SDK 目录。只用自己审核、编译的 DLL。
2. 在副本预检，所有受影响轨道须已逐帧打键。预检加载本地 DLL 和查询设置，未执行时不会改变调度。等待界面预热后再拖动。序列仍按帧号递增传入目标，按倒序独立提交。
3. 完成、手动停止和中断后均检查 `scheduler_restored`、`range_restored` 和 `outliner_restored`。如出现 `cleanup_failed`，先检查宿主，不要重发写入。

```powershell
$t = $env:TBBROOT
cl.exe /nologo /std:c++17 /EHsc /O2 /MD /LD /I"$t/include" parallel.cpp /link /LIBPATH:"$t/lib/intel64/vc14" tbb.lib /OUT:CTParallel.dll
```

```python
point = ct.Scene.selection()[0]["id"]
opt = dict(quiet_outliner=True, timeline_window=16, pipeline=True,
           render_clock=True, parallel_limit=6, timeout=150, fps=30)
# 序列加入下行，拖动时省略
opt.update(first=1, targets=goals)
plan = ct.InteractiveIK.native_point(point, **opt)
# 确认允许倒序写入和临时更改线程设置后
ct.InteractiveIK.native_point(point, **opt, apply=True)
# 等结束后单独查询
r = ct.InteractiveIK.status()
print(r["state"], r.get("scheduler_restored"), r.get("render"), r.get("cadence_ok"))
```

显式选 6 或 8 会通过 [TBB global_control](https://www.intel.com/content/www/us/en/docs/onetbb/developer-guide-api-reference/2023-2/global-control.html) 临时限制整个宿主的 TBB 并行度，可能影响同一进程的其他任务。GUI 线程临时使用每个可用性能核心的一个逻辑处理器，优先级调为 Above Normal。不会把进程设为实时优先级。序列还会在换帧后请求重绘，`render_requests` 单独计数。拖动保持按输入刷新。不要同时改系统调度、切页或启动其他操作。测试工具隔离自动手势与真实鼠标输入。窗口失焦、中断或读回偏差超限时请核对最后实际姿势。

**实测**　前台 2558 × 1296，视口项 1854 × 1060，完整 Quinn。Torso、Arm_L、Hand_L 各有 902 个键，单左手主点驱动原生绑定。下表为上限 6、时间轴窗口 16 帧的完整运行。自动拖动使用 Qt 斜向圆周、Shift 和滚轮事件。帧率和最长间隔取自渲染线程。

| 操作 | 命令与换帧 | fps | 最长间隔 ms | 迟到 | 编辑超预算 | 渲染节奏 | GUI 节奏 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 900 帧第 1 轮 | 900 | 30.002 | 41.19 | 0 | 0 | 通过 | 未通过 |
| 900 帧第 2 轮 | 900 | 30.009 | 42.78 | 0 | 0 | 通过 | 通过 |
| 120 秒拖动第 1 轮 | 3601 | 29.994 | 62.84 | 2 | 0 | 未通过 | 未通过 |
| 110 秒补测 | 3300 | 29.989 | 52.61 | 10 | 1 | 未通过 | 未通过 |
| 120 秒拖动第 2 轮 | 3601 | 30.003 | 42.50 | 0 | 0 | 通过 | 未通过 |

另有两轮在第 277、3242 次写入后中断，未计为完整运行。第二轮完整 120 秒拖动的事件至读回 P95 为 24.28 ms，至原生换帧 P95 为 44.52 ms，GUI 确认有 376 个间隔超过 50 ms。末轮序列撤销仅改变第 1 帧，重做误差为零，控制点最大误差小于 0.000043 cm，手关节小于 0.000217 cm。39,277,800 个蒙皮顶点样本最大残差小于 0.000053 cm。未降低操纵器求解次数。

调度对照中，上限 2 的一条命令耗时约 93 ms，其中约 53 ms 为线程切出后等待重新执行。上限 1 时整轮约 29.09 fps。短时 Windows 线程切换和就绪事件跟踪显示，部分渲染长帧主要耗在等宿主工作线程。没有足够证据定位特定互斥锁。自动保存期间还观察到约 75 ms 回调间隔。保持自动保存开启，尽可能避开已知保存窗口。没有持续零迟到保证。计时与验收口径见下节。

### 可选的 Qt 渲染线程计时

仅适用于 Windows x64、Qt 6.5.3、与宿主兼容的 MSVC 发行版。可选探针只用 [QQuickWindow 公开信号](https://doc.qt.io/qt-6.5/qquickwindow.html)，通过原生直接连接记录时间，不在渲染线程运行 Python。无需更换 Qt 或安装插件。发布源码，不分发二进制和 Qt SDK。

在已设置 MSVC x64 环境的开发者 PowerShell 中切到 `CascadeurTools/extras/CTFrameClock`，把 `QTDIR` 指向 Qt 6.5.3 MSVC x64 的 SDK 根目录。用独立构建目录也可以，仅需将编译好的 `CTFrameClock.dll` 放回 `clock.cpp` 旁。只加载自己审核并编译的库。不要替换宿主的 Qt DLL。已加载的探针要等宿主正常退出后再更换。

```powershell
$q = $env:QTDIR
cl.exe /nologo /std:c++17 /Zc:__cplusplus /permissive- /EHsc /O2 /MD /LD /DNOMINMAX /I"$q/include" /I"$q/include/QtCore" /I"$q/include/QtQuick" /I"$q/include/QtGui" /I"$q/include/QtQml" clock.cpp /link /LIBPATH:"$q/lib" Qt6Quick.lib Qt6Core.lib Qt6Gui.lib /OUT:CTFrameClock.dll
```

启用前按下节准备独立测试副本、已选控制点与全键轨道。以下选项用于替换下节示例中的同名参数。

```python
point = ct.Scene.selection()[0]["id"]
opts = dict(timeline_window=16, quiet_outliner=True, pipeline=True,
            render_clock=True, timeout=150, fps=30)
# 序列传入按帧号递增的世界坐标，执行顺序倒序。拖动则省略下一行。
opts.update(first=1, targets=goals)
plan = ct.InteractiveIK.native_point(point, **opts)
# 确认后单独执行，等待完成再查询
ct.InteractiveIK.native_point(point, **opts, apply=True)
# 稍后用以下两项对照检查
r = ct.InteractiveIK.status()
print(r.get("cadence_ok"), r.get("render"))
```

- 默认 `render_clock=False`，无原生依赖。显式开启要求 `pipeline=True`，预检会加载本地 DLL。版本不符或未编译时请关闭该选项。时间轴窗口配合 pipeline 时，约 1 秒准备期内持续请求重绘，`warmup_swaps` 单独计数。拖动请在预热后按下。错过刷新会再次请求重绘，不重发编辑。
- 每次读回后为写入编号。原生信号按编号记录同步起止、渲染结束和首次换帧。沿用 GUI 侧 `swaps`、`input_swap_ms`、`cadence_ok`，另外报告 `render.swaps`、`render.input_swap_ms` 和 `render.cadence_ok`。未按顺序配对则停止或拒绝通过。GUI 排队错序时允许核对原生记录，`polled_swaps` 为主动核对成功数，未发生时省略。两种统计均包括这些已核对的编号。
- `render` 中 `wait_ms` 为读回至同步开始，`sync_ms` 为同步区间，`draw_ms` 为同步结束至渲染结束，`present_ms` 为渲染结束至 Qt 换帧信号，`queue_ms` 为换帧信号至 GUI 确认。包括调度和等待，不能据此推算纯 GPU 时间或物理显示延迟。
- 两种节奏检查均要求完成、至少两个样本、零读回迟到、零编辑超预算、事务与换帧逐个对应、平均频率至少为目标的 99%、换帧间隔不超过 1.5 帧。30 fps 下对应 50 ms。通过仍可有间隔超过 33.33 ms。对严格逐帧需求另查 `interval_ms.maximum`。被中断的任务不能据此验收。

**大窗口复测**　前台 2558 × 1296，视口项 1854 × 1060，OpenGL。完整 Quinn 与下节相同，三条轨道各 902 键，已选左手单点驱动原绑定。16 帧显示窗口，未调整系统调度的最终测试记录如下。拖动使用合成 Qt 斜面圆周、Shift 和滚轮输入。

| 运行 | 写入及配对 | 渲染换帧 fps | 最长渲染间隔 ms | 读回迟到 | 编辑超预算 | 渲染节奏 | GUI 节奏 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 序列 1 | 900 | 30.013 | 42.01 | 0 | 0 | 通过 | 通过 |
| 序列 2 | 900 | 30.008 | 80.55 | 18 | 1 | 未通过 | 未通过 |
| 序列 3 | 900 | 30.010 | 46.87 | 0 | 0 | 通过 | 通过 |
| 序列 4 | 900 | 30.018 | 43.92 | 0 | 0 | 通过 | 通过 |
| 120 秒拖动 1 | 3601 | 29.994 | 64.24 | 3 | 1 | 未通过 | 未通过 |
| 120 秒拖动 2 | 3601 | 30.003 | 42.80 | 0 | 0 | 通过 | 未通过 |
| 120 秒拖动 3 | 3601 | 29.998 | 64.57 | 4 | 4 | 未通过 | 未通过 |

序列 2 的慢帧中原生命令耗时 68.00 ms。最后两轮序列连续通过。末轮撤销仅变动第 1 帧，重做误差为零。控制点最大误差 0.000049 cm 以内，手关节 0.000200 cm 以内，39,277,800 个蒙皮样本最大残差 0.000054 cm 以内。拖动 2 的事件至原生换帧 P95 为 39.38 ms，GUI 确认 P95 为 58.37 ms。另有一次窗口失焦中断，已写入的 2950 次操作保留在测试副本，不算完整运行。原生命令偶发长耗时和 GUI 排队延迟仍在。不能保证持续零迟到。

### 多轨长序列与大窗口

沿用上述副本、选区、键和视口要求。先让播放区间和时间轴显示范围覆盖整个目标，等待宿主完成插值。使用空筛选的大纲。以下示例接收按帧号递增排列的绝对世界坐标，先检查返回的 `order` 和 `fine_steps`。

```python
point = ct.Scene.selection()[0]["id"]
opts = dict(quiet_outliner=True, timeline_window=48, pipeline=True, timeout=90)
seq = dict(opts, first=1, targets=goals)  # goals[0] 始终对应第 1 帧
plan = ct.InteractiveIK.native_point(point, **seq)
# 确认允许倒序写入后，单独执行
ct.InteractiveIK.native_point(point, **seq, apply=True)
# 让出主线程。结束后再查
report = ct.InteractiveIK.status()
```

- `timeline_window` 默认 0，维持原来的正序。指定 8 至 900 帧会临时缩小可见范围，序列定位末帧后让出界面约 1 秒，再从高帧号向低帧号移动窗口。这样可避免向前扩展可见区时，新露出的帧尚未插值就被写入。预热计入超时。单次撤销针对最后实际写入的低帧号。需要正序依赖的动作保持默认。不会删除关键帧或缩短动画。
- 拖动时省略 `first`、`targets`，在目标帧预检并启动。建议 `timeline_window=32, timeout=150`，等界面稳定约 1 秒再按 Alt 左键，斜向移动，配合 Shift 上下移动与滚轮调深度。窗口固定在当前帧附近。结束或中断后查 `range_restored` 和 `outliner_restored`。不要切页或自行缩放时间轴。若用户已改范围，工具不会强行覆盖。遇到 `cleanup_failed` 检查原页。
- `pipeline=True` 要求 `pace_display=True`。收到 Qt Quick 的 `afterSynchronizing` 后可以准备下一次编辑，最多允许一个同步结果待换帧。最后一次仍要等 `frameSwapped`。默认关闭，逐次等换帧再写。两者均在 GUI 线程接收排队通知，计时受消息队列影响，无法证明每次实际屏幕发光时间。参见 [Qt Quick 渲染流程](https://doc.qt.io/qt-6.5/qtquick-visualcanvas-scenegraph.html)。
- 核对 `state`、`commands`、`transactions`、`shown`、`synced`、`swapped`、`outside`、`peak_error` 和 `cadence_ok`。相同目标不会强制制造撤销记录。不要在运行中密集查询或重发超时的写命令。自动保存、其他界面活动和微小位移回退都可能导致迟到。

**多轨实测**　Cascadeur 2026.2.3 前台临时 Quinn，13 轨，Torso、Arm_L、Hand_L 各有 902 个键，含两端保护帧。保留完整控制器绑定和蒙皮，PointController 视口关闭轨迹显示。用一个已选左手主点驱动原生绑定，未同时指定三个点的目标。窗口尺寸包含工具栏和面板。结果按运行记录列出，准备、收尾与离线核验另计。

| 窗口与测试 | 实际命令及换帧 | 平均换帧 fps | 编辑超预算 | 读回迟到 | 最长通知间隔 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1920 × 1080，900 帧，未等插值稳定 | 900 | 26.23 | 427 | 900 | 52.67 ms |
| 1920 × 1080，900 帧，窗口 48 帧 | 900 | 30.034 | 0 | 0 | 37.23 ms |
| 2558 × 1296，900 帧，窗口 32 帧 | 900 | 30.038 | 3 | 1 | 43.35 ms |
| 1920 × 1080，120 秒，窗口 32 帧，逐次等待换帧 | 3014 | 25.109 | 0 | 0 | 60.04 ms |
| 1920 × 1080，120 秒，窗口 32 帧，开启 pipeline | 3601 | 30.007 | 1 | 1 | 63.47 ms |

通过的 900 帧序列从 900 写到 1，平均编辑 26.33 ms，最长 28.84 ms。900 次移动、同步和换帧，读回 30.012 fps。撤销只改变第 1 帧，重做误差为零。控制点最大误差 0.000040 cm 以内，手关节 0.000201 cm 以内，39,277,800 个蒙皮顶点样本最大残差 0.000053 cm 以内。测试没有降低操纵器求解次数。改小该设置的对照出现其他控制点和关节旋转变化，未采用。

120 秒连续拖动由 Qt 自动生成斜平面圆周、Shift 和滚轮事件。启用 pipeline 的一轮有 14,780 次输入，事件至读回 P95 为 26.03 ms，至换帧通知 P95 为 61.03 ms，5 个通知间隔超过 50 ms。其余 901 帧检查通过。区别于物理鼠标或高速摄影。跨自动保存的另一轮短测有约 102 ms 间隔。请勿关闭自动保存来追求指标。

稳定性限制仍在。补齐窗口边界保护后的两轮 1920 × 1080 测试均完成 900 次编辑和换帧，平均 30.034 和 30.039 fps，分别有 14、99 次读回迟到，2、11 次编辑超预算。105 秒自动拖动也有一次迟到。序列迟到按从首帧起的绝对期限计算，一次停顿可能影响多个后续帧。拖动按被采样输入至读回计时，允许合并途中事件。上述首轮通过不代表可重复保证每帧用时小于 33.33 ms。窗口 1920 × 1080 和 2558 × 1296 的可见视口项分别测得约 1391 × 819 和 1854 × 1012。

### 长序列与大纲刷新

长时间编辑可以显式指定 `quiet_outliner=True`。仅支持已停靠且可见的大纲，名称、类型和轨道三栏须为空且不在输入中。预检不写。启动时填入一个随机名称，确认大纲代理模型没有匹配行。编辑期间大纲暂时为空，视口、对象选区、绑定和蒙皮保持工作。切勿同时使用筛选栏。完成、停止或异常时仅清除本次写入的值。出现 `cleanup_failed` 或宿主异常退出时请检查原标签的筛选条件。默认关闭这个选项。

```python
# 先选中一个已打键的 Point，检查所有联动轨道
point = ct.Scene.selection()[0]["id"]
options = dict(quiet_outliner=True, timeout=90, scale=.04,
               horizontal=(1,1,0), vertical=(-1,1,2))
preview = ct.InteractiveIK.native_point(point, **options)
# 确认预检后启动，拖动结束再分次查询 status()
ct.InteractiveIK.native_point(point, **options, apply=True)
```

对连续目标使用 `targets=goals, first=1`。目标须同时落在播放与可见范围内。切换范围后等宿主完成插值。连续键按首尾和数量精确比较，稀疏键仍比较完整集合。结束时另核对 `outliner_restored`、`commands`、`transactions` 和 `swapped`。保留原有动画键。下列新建样例只说明不同轨道负载的代价，不能据此删除已有键。

在 Cascadeur 2026.2.3 的完整 Quinn 上，单独调整并还原相机与步长 1,200 次、执行 800 轮校验均未观察到 Qt 回收。固定相机与步长、交替调用原生左右平移，在约第 394 次仍观察到回收。一次右移使大纲代理模型发出 216 次数据变更通知，按手部主点名称过滤后为 16 次，筛掉全部行后为 0 次。该值是模型信号次数，不能换算为 JS 对象数或分配字节数。用独立的 JS 所有权测试对象观察回收时点，未更换 Qt 或禁用 GC。参阅 [Qt 6.5 的 QML 性能建议](https://doc.qt.io/qt-6.5/qtquick-performance.html)。

- 902 帧副本，13 条原始轨道，单点测试只在 Hand_L 逐帧打键。980 × 682 前台窗口，1 至 900 帧各独立提交，全部收到换帧通知，读回 30.007 fps，换帧 29.998 fps，最长 39.17 ms。平均编辑 24.18 ms，读回无迟到，启动时单次回收另计 190 ms。左手控制点最大误差 0.000045 cm 以内，手关节 0.00020 cm 以内，39,277,800 个顶点样本最大残差 0.000048 cm 以内。单撤销只改变第 900 帧，重做误差为零。另一次 900 帧读回均按时，但有一次编辑超预算。保留完整 3 轨逐帧打键的 902 帧对照只达到约 22 fps。
- 123 帧副本，Torso、Arm_L、Hand_L 三轨打键，在第 53 帧用 Qt 驱动 60 秒斜向圆轨迹。980 × 682 前台窗口中，10,608 次事件包含 1,700 次 Shift 输入和 3 次滚轮。1,801 次原生命令、读回和换帧全部完成，30.006 fps，最长间隔 45.25 ms，事件至读回和换帧通知的 P95 分别为 21.96 和 30.40 ms。范围外 122 帧无偏移，当前帧蒙皮最大残差 0.000047 cm 以内。另一次 1060 × 720 运行最长 51.49 ms，一次读回迟到。两轮均未观察到基线中约 400 次后的回收尖峰。
- 修订前的 120 秒负载在约第 1,940 次编辑时遇到自动保存。3,598 次提交、3,597 次换帧，最长间隔 115.10 ms。默认 `pace_display=True` 现会等待上一次通知再写下一次，超过 500 ms 未确认会停止并返回 `unconfirmed_display`。超时不会自动撤销或重发。关闭此选项可能合并显示。
- 修订后的三轨副本，第 55 帧连续自动拖动 120 秒，共 3,601 次独立写入、3,601 次换帧，平均 30.002 fps，最长间隔 48.87 ms。回收标记保持到测试结束，随后手动回收并确认释放。事件至读回 P95 为 22.63 ms，两次迟到，最慢超出预算 6.81 ms，严格验收未通过。另测 121 帧三轨逐帧写入和换帧全部按时，30.01 fps，最长间隔 38.41 ms，单次撤销只改变第 121 帧。
- 同样配置在第 51 帧复测 120 秒。20,449 次输入中合并 16,843 次，另有 5 个小移动等待累积。3,601 次原生命令和换帧，平均 30.003 fps，最长 43.59 ms，零迟到、零编辑超预算，严格验收通过。事件至读回 P95 为 22.56 ms，至换帧通知 P95 为 32.52 ms，最大点位误差 0.000063 cm 以内。大纲恢复，范围外 122 帧无偏移，蒙皮残差不超过 0.000040 cm。回收标记在额外的结束后回收才释放。以上结果不保证跨过自动保存、后台运行或更长时间仍能按期完成。

### 命令与事务边界

[场景修改流程](https://cascadeur.com/help/category/191)把保存旧状态、处理输入、插值、记录结果分开。在临时 Quinn 视口用 Qt 按住原生平移手柄，160 次移动读到 97 个不同位置。日志只记录一条 Manipulator 命令，撤销一次恢复原点。这种连续预览无法提供每个样本独立撤销。核对 2026.2.3 的 [Python API](https://cascadeur.com/help/category/215) 和本机存根，未找到公开的通用连续编辑会话或可验证的原生 C++ 扩展入口来改变每帧提交成本。

本路径用 [原生平移](https://cascadeur.com/help/tools/animation_tools/manipulators) 的屏幕方向命令。每次按世界位移定向视口相机并设置方向键步长，检查相机实际基向量，再调用一次 Move in screen。随后还原并核对相机和步长，读取世界位置。依赖当前版本工具栏与 Qt 属性。勿切页、修改设置或并发操作。宿主若中断，检查相机、步长和已写帧。可能留下撤销历史和已修改标记。

- 位移超过 1000 个场景单位会拒绝。按住时小于 0.1 的位移先累积。序列或松手时，误差超过 0.001 且不足 0.1，或投影预测误差超过 0.0006，会在发命令前改用较慢的 Pose 写入。0.001 内不重复写。已派发命令绝不补发。不可达目标、其他联动或读回超差可能留下部分修改，保留副本检查。
- 预检返回 `fine_steps`。结束时核对 `state`、`commands`、`fine_writes`、`transactions`、`shown`、`swapped` 和 `outside`。小移动合并数见 `small_moves` 和 `merged`。核对整段末端位置及 `AdvancedRetarget.verify_skin`，范围外只核对关节局部变换和控制点世界位置。没有范围外帧时无此项。
- `prepare_ui=True` 在启动写入前调用一次 [Qt 脚本回收](https://doc.qt.io/qt-6/qjsengine.html#collectGarbage)，会同步占用整个宿主 UI 线程。可设 False。它只能推迟下一次回收。Qt 6.5.3 的试验中，三次约 200 ms 的尖峰和测试用脚本对象回收同时出现。未改宿主 GC、自动保存或厂商文件。
- `autosave_period` 默认 None，不读日志。如已确认间隔，可传秒数，例如 300。仅读取本机宿主日志最后 1 MiB 的自动保存时刻，以最近两个时间戳估计下一次。预检 `save_window` 返回估计值。间隔不符、缺少记录或预计冲突会阻止启动。按序列标称时长或拖动 timeout 外加 3 秒余量判断。时钟漂移、设置变化、提前触发和超时仍可能导致冲突。

### 未筛选大纲时的完整绑定实测

前台 1060 × 720，原始 341 个对象、250 个绑定成员、89 个关节和 43,642 个蒙皮顶点。时间轴及属性面板正常停靠。以下均逐次写入，未用代理或批量事务。统计从第一次编辑开始，另计回收准备约 167–174 ms、范围采样及最终核验。拖动用 Qt 事件驱动斜向圆轨迹、Shift 深度和三次滚轮。

| 负载 | 实际提交 / 换帧通知 | 读回 fps | 换帧 fps | 最长换帧间隔 | 读回迟到 |
|---|---:|---:|---:|---:|---:|
| 121 帧第一轮 | 121 / 121 | 30.08 | 30.02 | 37.36 ms | 0 |
| 121 帧第二轮 | 121 / 121 | 30.03 | 29.96 | 37.56 ms | 0 |
| 拖动 10 秒 | 301 / 301 | 30.02 | 30.02 | 38.90 ms | 0 |
| 拖动 20 秒 | 596 / 596 | 29.75 | 29.75 | 211.44 ms | 1 |

两轮序列命令均值 19.96 和 20.23 ms，含切帧和校验的编辑均值 23.79 和 24.11 ms。第二轮结束重新读取 121 帧，最大误差 0.000039 cm 以内。5,280,682 个顶点帧样本最大残差 0.000051 cm 以内。撤销一次仅第 121 帧改变，重做后全部点位一致。10 秒拖动收到 1,307 个事件，合并 1,001 个，另有 5 个移动等待累积。事件至读回 P95 为 26.11 ms，至换帧通知 P95 为 35.26 ms。另 122 帧无偏移。窗口换帧信号无法证明屏幕实际发光或物理鼠标延迟。

`cadence_ok` 要求正常完成、至少两次、每次都有提交和换帧通知、编辑未超预算、读回未迟到、换帧间隔不超过目标周期的 1.5 倍且平均换帧不低于目标的 99%。序列按绝对截止时间判断，拖动按最新输入到读回判断。前三行通过。20 秒在第 403 次附近仍有长停顿。一次未启用保存预检的 10 秒拖动遇到自动保存，最长间隔 129 ms。后台、长期运行和每个间隔都不超过 33.33 ms 尚无保证。

## 完整绑定实测

Cascadeur 2026.2.3，临时 Quinn 的 341 个对象、250 个绑定成员、89 个关节和 43,642 个蒙皮顶点保留。两份副本都有 13 条轨道和 123 帧。在第 1 至 121 帧用同一条左手三维目标曲线，`LiveIK.start` 设 `mode="sequence", block_size=1, fps=30`。逐帧独立提交，未跳帧。计时包含启动调度到完成检查，场景准备和另行蒙皮验证不计入。

| 逐帧打键的轨道 | 独立事务 | 总耗时 | 提交速度 | 获取编辑器 / 写入与求值 / 收尾均值 | 最终末端最大误差 |
|---|---:|---:|---:|---:|---:|
| 全部 13 条 | 121 | 20.716 s | 5.84 fps | 100.42 / 1.14 / 50.04 ms | 0.000409 cm 以内 |
| 仅 Torso、Arm_L、Hand_L | 121 | 17.920 s | 6.75 fps | 79.26 / 1.14 / 51.52 ms | 0.000396 cm 以内 |

两轮均有 121 帧超预算。每轮检查 5,280,682 个蒙皮顶点样本，最大误差均小于 0.000058 cm。两端保护帧、轨道键结构、对象及绑定成员检查通过。全轨轮另验单步撤销只回退第 121 帧，重做后重新核对目标。首次取得编辑器时，即使不写数据，也观察到明显固定开销。详见[场景修改流程](https://cascadeur.com/help/category/191)。分段计时无法把所有开销进一步归给撤销或某个内部操作。

### 当前帧三维拖动

可见窗口 1060 × 720，第 61 帧，测试工具 `tests.live_interactive.rig_drag(confirm=True, seconds=23)` 在已准备好的临时 Quinn 页向 Qt 注入斜向 Alt 拖动、滚轮与 Shift 深度输入。输入延迟从应用收到事件开始计算。回读含无需写入的输入，换帧只统计收到的窗口通知。

| 仅驱动轨道逐帧打键 | 写入 | 回读 / 换帧通知 | 回读频率 / 换帧频率 | 输入到回读均值 / P95 |
|---|---:|---:|---:|---:|
| 12 秒 | 83 | 84 / 62 | 6.81 / 5.00 fps | 141 / 166 ms |
| 23 秒 | 148 | 150 / 108 | 6.44 / 4.62 fps | 150 / 174 ms |
| 24 秒 | 132 | 133 / 117 | 5.46 / 4.80 fps | 173 / 200 ms |

三轮末端最大误差均小于 0.000173 cm，其他 122 帧及当前帧蒙皮通过，`cadence_ok` 均为 false。全轨逐帧打键时，一轮 12 秒完成 64 次写入，其他帧出现 0.002865 cm 和 0.001891° 以内的漂移，超过 0.001 cm 和 0.001° 阈值。改成 FIXED 插值仍超限。

`drag` 现在会在开始前采样其他帧，正常松开后核对关节局部变换和 Point 世界位置。大场景会增加准备和收尾时间。若超限则返回 partial，保留已提交的编辑，请检查副本。遇到 context_changed 查 context_reason。被中断时不能假定已完成复核。若一次写入超预算且尚无换帧通知，下一次按住写入最多额外等待 20 ms 的显示机会，松开时直接处理最终输入。查看 `transaction_ms`、`worst_stalls`、`outside` 和 `cadence_ok`。

### 周期性停顿对照

旧版 Bridge 在每次请求时调用全局 `importlib.invalidate_caches()`。单独执行该调用曾耗时 651.79 ms，同期 Qt 间隔 653.95 ms。交替测试中，缓存刷新最长 739.67 ms，刷新并查询最长 830.25 ms，直接查询状态为 0.05 至 0.07 ms。耗时随运行环境变化。新 Bridge 普通请求复用导入缓存，连续 18 次每秒查询一次，22 秒内 2200 次空闲回调最长间隔 12.87 ms，无超过 50 ms 的间隔。此数据只反映该轮主线程回调，不代表 MCP 往返耗时。更新模块后可在空闲时显式执行 `ct.reload_tools()`。

仍有非周期性长间隔。23 秒拖动最长换帧间隔 754 ms，24 秒对照中一次 628 ms 间隔包含 435 ms 的回调间等待。后者主线程 CPU 时间约 94 ms，同轮 Python 垃圾回收最长约 18 ms。现有证据不足以解释所有等待或保证 30 fps。

## 选择操作

| 目标 | 入口 | 影响 |
|---|---|---|
| 已有动作按顺序播放 | InteractiveIK.start | 移动播放头，逐次等待 Qt 换帧通知 |
| 用鼠标选择已有姿势 | start(..., scrub=True) | Alt + 左键水平拖动，合并尚未显示的输入 |
| 沿已有末端轨迹调整节奏 | record → pending → commit | 采样期间只读求解，确认后另行写键 |
| 按住时写入当前键 | drag(..., apply=True) | 用 Alt + 左键在给定平面内或沿法线控制末端，每次有效写入单独提交 |
| 无控制器绑定的蒙皮副本 | joint_ik | 连续三关节的当前帧拖动或世界空间目标序列 |
| 排查主线程卡顿 | idle_probe | 只观察当前页面的计时器间隔 |
| 直接拖动原生操纵器 | [LiveIK.follow 模式](LiveIK.md) | 按住期间预览，松开后写回当前帧 |
| 长动作分批求解 | LiveIK.start(..., mode="sequence", block_size=20, apply=True) | 每组提前求解并一次写入，组间允许暂停 |
| 短事务内实时接收外部目标 | [FastIK.stream](FastIK.md) | 单次最长 3 秒动画，编辑期间界面等待 |

## 蒙皮人物直接关节写入

`joint_ik` 适用于有蒙皮、无 Cascadeur 控制器绑定的 FK 工作副本。它改变上臂和前臂的局部旋转，让第三个关节到达世界坐标目标。使用初始弯曲平面随目标方向转动，保持骨长。手腕随父关节转动。每次实际修改独立提交，未变化的目标可只读回。没有跨回调保留编辑器。

1. 先准备可丢弃的已烘焙副本。原始带控制器的场景可继续使用 `drag` 或轻量控制链。此接口拒绝存在 RigInfo、绑定模式、叠加层、实验 IK、锁定、缺键或循环的驱动轨道。它不删除绑定，也不自动把改动送回原绑定。
2. 可用已烘焙的 FBX 在新空白页执行 `ct.FBX.import_scene(path)`。先查关键帧、骨骼层级和 `ct.AdvancedRetarget.verify_skin(first,last)`。交换格式可能改变权重连接、材质、辅助节点和轨道，需另行比较原件。使用原生 FK 场景也可以。
3. 选择一条略有弯曲、等比正缩放的连续三关节链，至少两帧，所有写入帧已打键。使用可见窗口，停止播放、后台导入与其他会话。保持工具和场景不变。示例基于临时 Quinn 左臂，名称及坐标按实际人物调整。

```python
import CascadeurTools as ct
ik = ct.InteractiveIK
arm = ["upperarm_l", "lowerarm_l", "hand_l"]
print(ik.joint_ik(arm))  # 检查当前帧及起点，不写入
# 确认副本后启用，按 Alt 加左键拖动，Shift 加竖移或滚轮调节深度
ik.joint_ik(arm, horizontal=(1,1,0), vertical=(-1,1,2), apply=True)
```

松开后另查 `ik.status()`。仅在上一项已结束时提交序列。下例需要至少 62 帧的同一临时样例，1–60 帧会被编辑。

```python
import math
goals = [[23.75 + math.cos(.15*i), 101 + math.sin(.12*i),
          8.5 + math.sin(.23*i)] for i in range(60)]
print(ik.joint_ik(arm, targets=goals, first=1))
# 预检成功并核实范围后另行运行
ik.joint_ik(arm, targets=goals, first=1, fps=30, apply=True)
```

一次支持 2–900 个目标，需显式给出 first。序列会先计算每帧旋转，提交时复查输入，按序逐帧写入，检测到外部修改、切页或撤销时停止。默认给上一次换帧通知最多 1.5 帧的等待时间。设 `pace_display=False` 可优先提交，此时多次提交可能共用一次换帧。停止用 `ik.stop()`，已完成的事务保留。超时、异常、partial 或 unverified 时先检查已写帧和撤销记录。完成后核对 `outside`、键结构与手臂轨迹，另跑蒙皮验证。

### 如何判断是否流畅

- `transactions` 统计实际事务。`native_ms` 统计修改回调及原生提交，`edit_ms` 包含检查、求解和读回。`over_budget` 统计单次整个编辑超过一帧预算的次数。
- `misses` 和 `late_ms` 按序列起始时刻的固定期限计算。拖动时按被采纳的 Qt 输入到读回的时长计算。合并掉的输入计入 merged。可达性预检、最终全量复核与蒙皮验证在实时段之外。
- `state="completed"` 表示工作完成。`cadence_ok` 是本库的节奏检查，需要至少两次成功读回、无迟到和超预算、每次读回对应一次 Qt 通知、平均通知频率至少为目标的 99%，且无超过 1.5 帧的换帧间隔。它无法证明屏幕逐帧显示，仍应看最长间隔。
- 空闲对照用 `ik.idle_probe(seconds=15, fps=30)`，等待完成后查 `ik.status()`。10 ms 定时器只观察当前主线程，不移动播放头。fps 设置告警阈值，timer.fps 是回调频率。`worst_stalls` 保留最长 8 条，包括回调之间、回调本身、原生事务和换帧间隔。thread_cpu_ms 低表示当时主线程消耗 CPU 较少，不能单独确定等待原因。同一次停顿可能在多处计数。避免在测量期间轮询、导入、保存或开关标签页。

### 临时 Quinn 数据

Windows、Cascadeur 2026.2.3，可见窗口。原绑定场景 341 个对象、89 根骨骼、43,642 个顶点。33 帧时仅取得编辑器和结束空写约 74 ms。去掉副本控制器后约 27–34 ms。合并轨道、重新打开原生场景均未消除开销。FBX 重导入仍有 89 根骨骼及全部顶点，网格关联关节由 89 变为 70。独立顶点验证检查当前副本的求值，未证明 FBX 与原绑定完全等价。

| 工作负载 | 结果 |
|---|---|
| 重导入副本，62 帧中的 60 帧 | 60 个独立事务，60 次换帧通知，读回 30.01 fps，通知 29.88 fps，无迟到，最长换帧间隔 42.38 ms。另一次复测有 12 帧迟到 |
| 同页斜向三维自动拖动 12 秒 | 680 个事件，357 次写入，362 次读回和换帧通知，30.02 fps，最长 57.79 ms。18 次输入至读回超过 33.33 ms，单次编辑均在预算内 |
| 5 帧短片自动拖动 15 秒 | 445 次写入，452 次读回和通知，29.99 fps，最长 60.21 ms，4 次换帧超过 50 ms |
| 122 帧中的 120 帧 | 等显示时有一轮 120 次通知、28.89 fps、117 帧迟到。开发对照中缩短等待可使 120 帧按时提交，但只收到 97 次通知 |
| 精度与撤销 | 60 帧最大链位置误差 0.000033 cm 以内，蒙皮最大误差 0.000042 cm 以内。单次撤销只还原最后一帧，重做恢复。120 帧另验 5,237,040 个顶点样本通过 |

早期 FK 对照曾出现约 650 ms 周期性停顿。后续定位到其中一种触发方式，见上方周期性停顿对照。空闲时长达 120 秒的测量最长间隔 26.2 ms。同时操作其他场景时出现过秒级主线程等待。保存副本也观察到一次约 710 ms 间隔。尚不能归因于单一来源。带完整控制器绑定、持续拖动和长序列都没有稳定 30 fps 保证。

## 当前键的三维拖动

在可见人物副本中，先停止播放并定位到已打键的帧。所有驱动轨道都必须可写，至少两帧。以下调用会写入场景，先备份。

```python
import CascadeurTools as ct
ct.InteractiveIK.drag(["upperarm_Box_l","lowerarm_Box_l"], scale=0.012,
                      horizontal=(1,0,0), vertical=(0,0,1), depth_step=0.35, apply=True)
```

在主窗口的视口内按 Alt + 鼠标左键并拖动一次。起点对应当前末端，向右和向上分别沿给定的世界空间正交方向移动。向量自动归一化，scale 为每个 Qt 逻辑像素的场景距离。默认 XY，示例为 XZ。默认 depth_step=0 时只在平面内移动。设为正数后，滚轮每格沿右向量叉乘上向量的方向移动该距离，反向滚动取负。按住 Shift 时上下位移按 scale 计入深度，松开后恢复平面移动，水平移动始终有效。示例中法线为负 Y。可自定正交轴，未做视口拾取。部分宿主会截走修饰键或滚轮，请核对 shift_events、wheel_events、depth 和 actual。此工具接管该手势，不要同时操作原生操纵器。结束前可调用 stop()，已提交的编辑保留。

同一时刻只处理最新输入。查看 status() 的 events、merged、held_writes、writes、peak_error、release_readback_ms 和 release_swap_ms。每次更新重新检查关键帧结构、链、当前帧和输入位置，超出可达范围时停止。目标和实测末端误差须在 0.001 场景单位内。最后一次读回后等待换帧通知，超时可能为 unconfirmed_display。swapped 只计收到的通知，shown 在此模式计成功读回次数。input_readback_ms 从 Qt 收到事件起算，不含硬件、系统队列和事件被阻塞的时间。input_swap_ms 从对应的最新输入计至下次 Qt 换帧回调。多次写回可对应同一次通知，不能证明该姿势已显示或测出屏幕发光时间。

## 轻量控制链

在完整人物的可丢弃副本里，先烘焙目标区间内所有驱动轨道。新页只复制控制点位置、连线及可选的首帧静态标记，不会跟随显示人物蒙皮。以下各段分次运行，等待切页和异步拖动结束。MCP 调用间请保存返回的 token，核对与本次会话一致。

```python
ik = ct.InteractiveIK
link = ik.proxy_create(["upperarm_Box_l","lowerarm_Box_l"], 1, 31, confirm=True)
token = link["token"]
```

在轻量页中选定帧。使用 Alt 加左键，或显式指定 plain_proxy=True 后在主窗左侧视口中部直接按左键。后者按窗口坐标限制起点，避开工具栏和面板。也可用 LiveIK 的 sequence 模式在该页按帧编辑，block_size=1 对每个发生变化的帧独立提交。

```python
ik.drag(link["points"], scale=.01, depth_step=.35, plain_proxy=True, apply=True)
# 松开后另查 ik.status()，核对 completed、actual 和 peak_error
```

```python
capture = ik.proxy_capture(token)
print(capture["frames"])
ct.Scene.activate(ik.proxy_status()["source"])
```

```python
preview = ik.proxy_commit(token)
print(preview)
# 核对预检、原页和写入范围后另行调用
report = ik.proxy_commit(token, apply=True)
print(report)
```

每次仅保留一条链接。支持 3–32 个有序点或对应的连续盒子，帧号 0–3599，至少两帧，最多 40 个 landmarks。保持链根和段长不变，禁止在两页上另改轨道、重绑或另存。重新激活页面可能改变标签顺序。提交前会重读两页的链位置、键布局和原页长度，发现代理位置变化需重新 capture。源链已变化时需放弃旧链接，重新建立。

原页一次提交全部变化帧的控制点，包含弯曲方向。检查 committed、peak_error 和 outside，它会检查未写帧的关节和控制点。没有变化时返回 unchanged。partial 或 unverified 表示需要核查原页和撤销记录，不能自动重试。蒙皮验证另用 AdvancedRetarget.verify_skin。结束调用 ik.proxy_forget(token) 只释放链接，保留两页。若新页构建中断，先用 proxy_status 检查 building，再解除链接。

## 预览和录制

只在有授权且已备份的临时副本操作。退出播放、渲染、物理预览和其他常驻约束。保持主窗口可见。这里用 Quinn 的 1 至 32 帧手部动作，预留一段已逐帧打键的目标区间。以下各步在 Cascadeur 中分别调用，跨 MCP 请求时重新导入库并使用返回的 token。

```python
import CascadeurTools as ct
ct.InteractiveIK.start(1,32,cycles=5,fps=30)
# 完成后检查状态，提前结束用 ct.InteractiveIK.stop()
print(ct.InteractiveIK.status())
```

循环总长度 2 至 3600 帧。默认保持顺序。只在本地查看已有动画时可选择 `start(1,32,cycles=5,realtime=True)`，主线程停顿后按时间跳到应显示的帧，保留最后一帧。跳帧时状态为 degraded，检查 skipped，不能把跳帧计入显示速度。录制和对端同步禁用此选项。每次显示会修改当前帧。结束时播放头留在最后查看的位置。读回 shown、swapped、misses、seeks、swaps 和 long_swaps。swapped 统计切帧后收到的 Qt 主窗口换帧通知，不能证明每帧像素变化或显示器端到端延迟。long_swaps 统计超过 1.5 个目标帧周期的间隔。misses 统计切帧和可选的对端确认超出本帧期限的次数。

```python
r = ct.InteractiveIK.record(["upperarm_Box_l","lowerarm_Box_l"],1,32,
                            fps=30,limit=180,timeout=60)
print(r["token"])
```

会话期间在 Cascadeur 主窗口内按住 **Alt + 鼠标左键** 水平拖动。整个窗口的横坐标映射到现有轨迹。每次采样按相邻帧的末端位置线性插值，求解该目标，视口显示最近的已有动作帧。max_preview_distance 是连续目标与预览帧末端之间的最大距离。录制只保留目标，提交时按目标区间的起始姿势重新求解，肘部方向等细节可能与预览不同。它适合沿现有动作调整节奏，任意三维目标仍用原生操纵器或 LiveIK.update。

```python
print(ct.InteractiveIK.status())
take = ct.InteractiveIK.pending()
print(take)
# 松开后等待会话停止，再检查目标区间的长度、锁和键
print(ct.InteractiveIK.commit(take["token"],33))
# 核准后才写入
print(ct.InteractiveIK.commit(take["token"],33,apply=True))
```

- 采样下限 2、上限 3600，达到 limit 或收到释放事件即结束。录制保存在进程内，同一时刻只留一段。切页、超时、关闭或中断后不得提交。放弃时用 discard(token)。
- lost_slots 记录时钟跳过的采样时隙。漏采时标为 degraded，默认拒绝提交。显式选择 interpolate=True 才会按记录的时隙线性补齐目标，先看预检返回的 interpolated 数量，写入时继续传入该参数。超过 3600 帧拒绝展开。插值分支只作离线检查，尚未在人物上验收。
- commit 需要原场景、同一条控制链以及足够的可写目标帧。目标位置、键布局和区间外都要复核。writing 或 partial 等未完成结果应保留现场，检查后再决定恢复，禁止盲目重发。edit_readback_ms 包括事务及残差测量，另有预检和区间外比对成本。
- status 与 LiveIK、IKConstraints 共享会话。录制和播放不支持暂停，使用 stop 结束。切换场景前先结束会话。高负载下主线程可能很久不能调度，超时检测也会随之延后。

## Unreal Engine 5.8 临时关卡

使用与 [FastIK](FastIK.md) 相同的 Windows x64 同机、独立临时工程和匹配 UE Mannequin 轴向的 SkeletalMesh。重新构建仓库里的 [CTSkinBridge 插件](extras/CTSkinBridge/CTSkinBridge.uplugin)。使用独立编辑器进程及空的临时编辑器世界。Python commandlet 可用 `-AllowCommandletRendering -RenderOffscreen -d3d11`，必须启用真实渲染设备。勿加 NullRHI。不要在工作工程运行，接收函数会占用该进程的主线程。

1. 在 Cascadeur 建立新的本机私有通道。单向发送已求值姿势，无网络。记录 folder 和 session。

```python
from pathlib import Path
folder = str(Path.home() / "quinn-level-preview-01")
names = [v["name"] for v in ct.Sampling.capture(frames=[1])["tracks"].values()]
data = ct.InteractiveIK.level_channel(folder,names,1,32,cycles=5)
print(folder,data["session"])
```

2. 在独立 UE 进程导入同版库，并传入上一步的 folder 和 session。

```python
import unreal as u
from CascadeurTools import SkinRelay
world = u.get_editor_subsystem(u.UnrealEditorSubsystem).get_editor_world()
mesh = u.load_asset("/Game/Characters/Mannequins/Meshes/SKM_Quinn_Simple")
result = SkinRelay.receive_level(folder,session,mesh,world,confirm=True,timeout=180)
```

3. 看到 ready.json 后，在原 Cascadeur 副本执行。范围、循环数和速度必须一致。

```python
ct.InteractiveIK.start(1,32,cycles=5,channel=folder,session=session)
```

4. 核对发送端的 confirmed、ack_ms 和最终状态。核对接收端 result.json 的 frames、removed、depth_changes、distinct_depth 和逐帧姿势误差。传输编号从 0 开始，实际帧为 first 加传输编号对单轮长度取余。交互发送端一次只保留一个未确认帧，在后续计时器回调检查结果，等待上限 2 秒，失败后改用全新通道。

插件在临时关卡生成一个暂存 Actor，注册 PoseableMeshComponent 和 SceneCaptureComponent2D。相机仅渲染该组件，使用固定厘米尺度、正面机位及 192 × 192 深度图。每个姿势先检查骨骼和 CPU 蒙皮，再从 GPU 读取深度并统计角色像素及深度校验值。角色出画或深度无效会停止。摄像机为身高约 180 厘米的站立角色设置。静止帧可有相同校验值。接收结束销毁临时 Actor，不保存关卡。此处为深度模式。普通编辑器和 PIE 请用下方的彩色模式。

## 可见编辑器和 PIE 彩色模式

先重编译 CTSkinBridge，仅限可丢弃的独立 UE 工程。在空白关卡中使用明暗处理视图，将视口相机放在 (0, 265, 90)，朝向负 Y。PIE 请先启动单人运行并安排玩家相机。每个模式均按上文第 1 步新建通道。替换上文第 2 步，保留返回值。无需接入 Live Link。

```python
import unreal as u
from CascadeurTools import SkinRelay
editor = u.get_editor_subsystem(u.UnrealEditorSubsystem)
pie = u.get_editor_subsystem(u.LevelEditorSubsystem).is_in_play_in_editor()
world = editor.get_game_world() if pie else editor.get_editor_world()
mesh = u.load_asset("/Game/Characters/Mannequins/Meshes/SKM_Quinn_Simple")
stream = SkinRelay.receive_color(folder,session,mesh,world,pie=pie,confirm=True,timeout=180)
```

首用可能等待材质编译。等 ready.json 后按第 3 步发送。接收端使用 Slate 回调，每次至多接受一帧。保持窗口刷新，不要在 UE 主线程轮询等待。单独执行 `print(stream["report"]["state"])` 查看进度，提前结束用 `stream["stop"]()`。结束后核对 result.json 中的 state、frames、removed、joints、vertices 和 samples。确认移除临时 Actor 后再结束 PIE 或切换关卡。若 check_cleanup 请检查场景，不要重新发送。

彩色模式沿用角色原始材质槽，增加临时点光源和只显示该网格的相机。每帧读回 192 × 192 的 FinalColorLDR，检查亮像素、带色像素、材质槽及 color_crc。首个动作姿势多捕获一次预热。空画面、无彩色像素或使用默认回退材质的样例可能被拒绝。延迟从源端发布到读到接收确认，包含骨骼、蒙皮与 GPU 回读，不包括显示器呈现。关卡的可见视口另外抽查，逐帧校验值来自独立相机。未测试用户关卡、打包游戏或跨机传输。

## 临时 Quinn 实测

Cascadeur 2026.2.3，1120 × 760 可见窗口，UE 5.8.4。以下为分开运行的样例。持续 30 fps 对主机负载敏感。

| 测试 | 结果 |
|---|---|
| 本地视口循环 | 480 次切帧和换帧通知，平均 30.01 fps，最长 43.14 ms |
| 分组实写 | 160 帧，8 个事务，5.39 秒，最长一组 249.22 ms，58 帧晚于计划。区间外 81 帧及蒙皮验证通过 |
| Qt 自动化 Alt 拖动 | 131 个目标，零漏采，平均求解 2.45 ms，平均换帧 30.16 fps，最长 46.81 ms，松开至换帧 8.15 ms，预览末端最大差 0.715 cm 以内 |
| 录制后写键 | 131 帧无需插值，编辑及读回 306.02 ms，目标最大误差 0.000361 cm，区间外 110 帧及蒙皮验证通过 |
| 原生操纵器 | 241 帧场景，按住时零写入。原空闲等待路径约 655 ms，调整后松开到写入读回约 165–191 ms。单帧事务仍超过 33.3 ms |
| UE 关卡 | 160/160 确认，平均 7.59 ms，P95 10.01 ms，峰值 11.93 ms。每帧 89 根骨骼及 480 个顶点采样，159 次相邻深度变化，32 种深度图，重复的 128 帧逐一匹配 |
| 压力复测 | 发生过 7.69 fps 的低速录制。加入时隙检查后，另一次 23.92 fps 录制识别出 40 个漏采时隙，还有一次超时。异常录制都已丢弃 |

这些数据没有证明任意负载下的实时逐帧独立写入、物理鼠标延迟或最终显示器帧率。测试脚本见[临时人物探针](tests/live_interactive.py)。

## 轻量链与完整人物实测

Windows，Cascadeur 2026.2.3，临时 Quinn 左臂。轻量页只显示控制点，完整场景含 341 个对象。速度受主线程和负载影响。以下两次真人拖动的距离、速度不同，无法当作严格的加速比。

| 真人输入 | Qt 事件 / 独立写入 | 输入到读回平均 / P95 | 松开到下一次换帧回调 |
|---|---|---|---|
| 完整人物 | 28 / 18 | 96.57 / 124.69 ms | 12.54 ms |
| 轻量页含 12 个标记 | 104 / 56 | 20.07 / 32.43 ms | 16.31 ms |

两次松开时均无需再写一次。真人操作未收到有效深度变化，Windows 消息未能可靠配对。以上只覆盖应用内部。完整鼠标到屏幕的延迟仍需外部同步测量。

| Qt 自动化工作负载 | 结果 |
|---|---|
| 完整人物三维拖动 | 52 个事件，5 次滚轮，50 次写入，最大末端误差 0.000281 cm |
| 轻量页 31 帧独立写入 | 31 次事务，1.027 秒，最长 16.97 ms。撤销只还原最后一帧，重做恢复 |
| 轻量页 90 帧独立写入 | 90 次事务，3.019 秒，最长 11.04 ms，71 帧晚于计划，末端误差小于 0.000004 cm |
| 轻量页 12 秒 XYZ | 927 个事件，357 次写入，362 次读回，361 次换帧通知，29.96 fps。输入至读回平均 15.04 ms，至换帧回调平均 30.42 ms，最长换帧间隔 48.56 ms |
| 轻量页 12 秒斜向轴 | 919 个事件，353 次写入，357 次换帧通知，29.62 fps。输入至读回平均 15.30 ms，最长换帧间隔 159.49 ms |
| 宿主周期性停顿期间 | 7、8 秒两轮仅 10.63、10.13 fps。空闲 Qt 计时也出现约 650 ms 间隔。新版 Bridge 已移除查询时的全局缓存刷新 |
| 31 帧合并回写完整人物 | 链控制点峰值误差 0.000939 cm。89 根骨骼、43,642 个顶点，1,352,902 个蒙皮采样通过，最大误差 0.000051 cm，键布局和区间外两帧通过 |

轻量页能缩短独立事务，原页最终回写只有一次撤销。全角色直接编辑时，即使只取得数据编辑器也测到约 47–49 ms。高负载和逐帧显示都没有稳定 30 fps 保证。

## 可见窗口复测

Windows x64，临时 Quinn，33 帧场景。UE 5.8.4、D3D11、两个原始材质槽。两端使用同一批已求解的 32 帧循环。每帧验证 89 根骨骼和 480 个 LOD0 采样点。以下 fps 为 Cascadeur 主窗换帧通知均值。

| 工作负载 | 结果 |
|---|---|
| 普通编辑器 | 160/160，29.97 fps，确认平均 13.66 ms，P95 18.16 ms |
| 单人 PIE | 160/160，29.97 fps，确认平均 13.16 ms，P95 18.49 ms，最长换帧间隔 58.33 ms |
| 图像一致性 | 两模式 160 对彩色校验值相同，各有 159 次相邻变化，128 次重复姿势全部匹配 |
| 普通窗口长测 | 768/768，29.99 fps，最长换帧间隔 54.15 ms，一次错过期限 |
| 独立事务 | 15 帧 15 次提交，1.339 秒，全部超过 33.3 ms。四种事务仅创建数据编辑器并结束就需约 65–68 ms |
| Qt 自动化 XY、XZ | 各 45 次写入，按住期间各 44 次，最大误差低于 0.00025 cm，两次释放至读回 81.95 和 91.60 ms。区间外 32 帧和当前帧蒙皮通过 |
| 停顿注入 | 7 次 75 ms 主线程停顿，实时预览 192 帧中显示 182 帧，跳过 10 帧，28.41 fps |

录制、平面拖动和有序同步是不同的工作负载。高负载下曾发生拖动超时，频繁提交时视口仍会卡顿。未达到独立事务或高负载稳定 30 fps。
