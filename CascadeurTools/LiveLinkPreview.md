# Live Link 播放、同机姿势编辑与端口管理

2026-12-19，在 Windows x64 的 Cascadeur 2026.2.3 和 Unreal Editor 5.8.4 上，用临时 Quinn 和 Manny、两套独立动画、同一个 Level Sequence 实测。仅限同机。厂商插件、程序、设置文件和用户资产均未编辑。

## 选择预览方式

| 用途 | 模式 | 第 0 到 60 帧 | 最长相邻采样间隔 | 源端改帧到 UE 姿势确认 |
|---|---|---|---|---|
| 平稳看已传好的动画 | `cached` | 两轮 61/61，2.004、2.005 秒 | 41.59、39.33 ms | UE 独立计时，无逐帧发送 |
| 两端逐帧核实原生传输 | `native` + `paced=True` | 3 轮均 61/61，2.018、2.014、2.008 秒 | 42.30、42.34、38.41 ms | 各轮中位数 16.44、16.01、15.75 ms |
| 不启动原生源，联动已有动画 | `local` + `paced=True` | 2 轮均 61/61，1.995、2.005 秒 | 37.59、42.37 ms | 各轮中位数 6.98、5.20 ms |

`native` 只让官方插件驱动 UE 游标。UE 验证整数帧、绑定和指定骨骼的局部旋转，通过 Windows 命名共享内存逐帧确认。发送端只在上一帧已确认后才前进。表中五轮双端播放均为 Cascadeur 前台、UE 后台，无漏帧、无强制重求值。最大间隔取相邻两次 UE 验证完成的时间差。测试区间只有 2 秒，个别间隔仍长于 33.33 ms。

`paced=True` 在 Cascadeur 主线程按绝对时刻推进，短暂休眠，避免每帧依赖 Qt 定时器重新获得执行机会。**期间 Cascadeur 界面会暂时无响应**。每段最多 3 秒，等待单帧确认约 500 ms，整个发送循环预算最多 4 秒。已进入的宿主调用无法抢占，停滞时可超过预算。接收端须先在另一个进程就绪。默认 `paced=False` 保留异步 Qt 定时器，适合需要交互的会话。旧的异步原生测试曾超时到 58/61、延长等待后 20.953 秒收齐，重连后三轮缩短至 3.087–3.120 秒，仍有 346–362 ms 间隔。异步 local 也曾出现 346.42 ms 间隔，无法只归因于网络。

`local` 只传帧号与确认，要求两边的动画事先一致。`cached` 仅在 UE 推进，测试时 Cascadeur 游标留在起点。两者都不会传送新的姿势编辑。三种方式均不触发或修改 Cascadeur 自带的 Play。长片优先用 `cached`。需要同步新姿势时使用下文的映射编辑或官方连接。

## 操作

在 UE 创建并打开已授权的根序列，暂停，保持窗口可见，勿运行 PIE。每个角色用明确绑定、独立 AnimSequence、与序列同速同起点的动画段。避免控制绑定覆盖骨骼动画。仅对已确认属于测试的临时序列，才可停用其自动生成的 Control Rig 段。目标骨骼要能代表实际运动。工具仅核对指定骨骼的局部旋转，不覆盖位置、缩放或全部骨骼。

在 UE Python 中加载 [LiveLinkPlayback.py](LiveLinkPlayback.py)。示例中的 binding 和 clip 由调用者按角色确定。序列播放结束位置须大于 60，素材至少 61 个采样点。

```python
import runpy
import unreal as u

preview = runpy.run_path("D:/tools/CascadeurTools/CascadeurTools/LiveLinkPlayback.py")
seq = u.LevelSequenceEditorBlueprintLibrary.get_current_level_sequence()
targets = [(binding, clip, ["lowerarm_l", "lowerarm_r"])]
result = preview["listen"](seq, targets, 0, 60, mode="cached", boost=True, timeout=10)
```

- `cached` 只需上一步。约半秒预热后由 UE 的 Slate 回调按序列时钟逐帧求值。保持源端静止。慢机可能延长总时间。
- `native` 要先启动官方源、匹配所有角色并确认 UE 动画已更新，双方停在起始帧。将上例改为 `mode="native", timeout=45`，返回一次性票据。再在 Cascadeur 通过 MCP 执行下例。若当前进程已退组，先按下文恢复。
- `local` 先解除全部原生主体并移除本次 UE 源，保留已有动画。上例和下例同时改为 `mode="local"`。不要并行启动原生跟随。

```python
from CascadeurTools import LiveLinkPlayback as preview
report = preview.play(ticket, 0, 60, mode="native", paced=True)
print(report["reason"], len(report["events"]))
```

两侧分别用 `preview["status"]()` 与 `preview.status()` 读取，提前中止用各自的 stop。仅当两侧均 complete、无 error 或 cleanup_errors、帧号完整、读回姿势达标时算通过。缓存模式仅检查 UE。预览会把游标留在最后确认或尝试的位置，绝不自动改写动画。发送侧禁止与原生播放、常驻 IK 或切页同时操作。两端按本机时间独立超时，阻塞中的编辑器需等事件循环恢复才能清理。不要在超时后重复发送修改命令。

UE 5.8 的 EditorEngine.cpp 中，后台节流会压低 tick 频率至约 3 fps 且影响实时视口。CascLiveLinkTimelineModule.cpp 的时间同步请求重新求值。LevelSequenceEditorBlueprintLibrary.cpp 中同帧 set_global_position 会调用 ForceEvaluate。工具只在读回的姿势误差超过默认 0.05° 时要求同帧重新求值，仍错误就等待，最终超时。本轮实机均未触发此分支，分支仅做模拟回归。

`boost=True` 仅在会话内临时关闭 UE 的 bThrottleCPUWhenNotForeground，使用 NEVER 通知模式，不调用保存。完成、取消、异常或超时后恢复。不要同时手动修改该设置。工具对整个编辑器有效，期间资源占用可能增大。保持 UE 非最小化。需要短时间观察编辑而不播放时，在 UE 执行 `preview["edit_window"](seq, seconds=15, confirm=True)`，可提前 stop。

## 同机映射编辑

此模式无需原生发送器或组播。使用两个独立的 Windows x64 编辑器进程。先解除原生链接，确认 UE 无活动主体。两侧暂停在同一帧，关闭常驻 IK。每个角色绑定独立、可丢弃的 **普通 AnimSequence 副本**。素材从 0 帧开始、与序列同速，无偏移、倒放、叠加、时间变换或覆盖。骨架局部坐标轴、比例和单位须匹配，实测为 UE5 人偶。位置映射为 `(x,-y,z)`，四元数从 `(w,i,j,k)` 转为 `(-i,j,-k,w)`。不做骨架重定向。

UE 端先用前文的 `runpy` 加载文件，选定绑定与片段。在 UE 暂停于第 30 帧时执行下例。字典从 UE 骨名映射到 Cascadeur 唯一名称或 UUID。多个人物用多个三元组，源骨骼不可重复。只把本次返回的 `options` 传给本机发送端，顺序必须保留。

```python
links = {name: name for name in ("upperarm_l", "lowerarm_l", "hand_l")}
options = preview["listen_edits"](
    seq, [(binding, clip, links)], 30, timeout=45, boost=True, confirm=True
)
```

在 Cascadeur 直接调用模块。`target_xyz` 是调用者已核实的手部控制点绝对世界坐标。传多个步骤可比较同一帧的候选姿势。若仅发送当前姿势，省略 `steps`。

```python
from CascadeurTools import LiveLinkPlayback as link

result = link.send_edits(
    **options, steps=[[{"object": "hand_MainPoint_l", "position": target_xyz}]],
    confirm=True
)
print(result["reason"], result["events"])
```

- 每次接收仅对应一个帧号和一次发送。总计 1–256 根映射骨骼，总缓存上限为各片段采样数乘所选骨骼数之和 65,536。每次发送可含 1–32 步，源端共用一次编辑事务。单步确认预算 750 ms，发送会话预算 4 秒。大场景可减少步数。切页、覆盖骨骼或并行编辑均不受支持。
- **UE 无撤销，也不自动保存**。控制器会重写发生变化的整条骨骼轨道，可能重新量化其他帧。仅同步选中关节在该帧的局部变换。相邻帧插值、其他关节和全身动作需另行同步。UE 回读轨道的位置、旋转和缩放，另对实际角色核验父骨骼空间旋转，容差 0.05°。无法保证角色的最终世界位移。接收端检测到外部素材修改时停止。
- 发送返回后，须在 UE 再查 `preview["status"]()`。两端 `reason == "complete"`、无错误、事件数吻合才算完成。提交前姿势为预览。取消、出错或超时后可能有部分写入，先核实两侧，再决定是否丢弃副本，禁止自动重试。

### 同场对照

同一双人场景第 30 帧，单人和双人各独立编辑 4 次，单位为毫秒，取中位数。原生对照从源端开始修改到 UE 观察到目标前臂转角变化超过 10°。映射编辑从进入 `send_edits` 到 UE 验证全部指定关节。后者的接收端先完成一次缓存，表中单列。两条路径的同步范围和确认条件不同。以下是双端试验时的结果，后续调整了共享内存控制字写入、超时保护和 UE 源采样，未重新运行整组计时。

| 编辑范围 | 原生连接 | 映射编辑至 UE 确认 | 映射编辑含源端提交返回 | UE 预缓存 |
|---|---:|---:|---:|---:|
| 单人，映射 3 骨 | 306.94 | 142.86 | 202.15 | 28.20 |
| 双人，映射 6 骨 | 416.64 | 147.92 | 208.09 | 56.32 |

同一事务内连续 8 步，单人和双人每步到 UE 确认的中位数为 27.22、31.55 ms，整次发送含事务开销为 400.69、453.29 ms。另在从未启用发送器的新进程中，双人 4 步每步 28.53–30.57 ms，合计 297.14 ms。这里不含外围 MCP 往返。精度检查比较两个片段各 6 根骨骼、各 61 帧。6 个目标旋转变化 9.96–63.22°，其余 726 个采样点最大角差 0.000046°，位置、缩放读回一致。改回后目标角差最大 0.00137°。这些数字仅描述本次样例的求值结果。

### 整轨写入验证

最终版本使用 `AnimDataEvalType.SOURCE`，关闭骨架重定向，拒绝叠加动画。避免把预览时应用的骨架位移写入整轨。在独立 UE 5.8.4 工程中对 56 帧行走动画副本的第 16 帧做 3 骨写入和还原。两次核查其余 165 个采样点，最大旋转偏差低于 0.000042°，位置和缩放一致。目标还原角差低于 0.000024°。这项检查验证了源采样和轨道写入，未计入上表。

### 早期原生编辑基线

第 30 帧实测从开始修改到 UE 角色局部旋转变化超过 10°。UE 动画数据和角色在同一个采样周期变化。

- 两角色在线，分开编辑用了 403.34、396.07 ms。推迟全量读回并未改善，反向改回用了 447.41、403.57 ms。
- 两人同帧都要改，合成一次 `Pose.set_transforms(specs, frame=30)`。本轮两次双人更新各用 394.37、398.41 ms，只产生一次源端事务。
- 只保留正在编辑的 Quinn 在线，场景仍有两个人。四次 286.59–307.87 ms，中位 300.75 ms，源端事务占 168.76–174.91 ms。单次编辑仍有明显延迟，不应把游标延迟当作编辑延迟。

同机 perf_counter_ns 测量。逐帧延迟从调用 set_current_frame 前到 UE 读回角色姿势后计，排除起点。上一轮连续播放起点为观察到帧变化时，路径和采样方式不同。计时均不含外层 MCP 请求，不代表显示器出光时间或纯网络传输。后台复核三轮分别有 755、238、652 次前台进程检查，UE 前台次数均为零。逐帧核对两人的双前臂，最大实际旋转与 UE 动画偏差 0.00422°，相对首帧的转角与 Cascadeur 原始读数最大差 0.00423°。

## 不退出 Cascadeur 暂停组播

[LiveLinkMulticast.py](LiveLinkMulticast.py) 是当前 Windows x64 安装版的实验接口。使用 Windows 进程快照筛选本进程句柄，只核对预期回环 UDP 端点，读取 IPv4 源过滤器，使用 [Winsock 的 IP_DROP_MEMBERSHIP 和 IP_ADD_MEMBERSHIP](https://learn.microsoft.com/en-us/windows/win32/winsock/ipproto-ip-socket-options) 退组和重新加入。无需注入或关闭套接字，不调用 UE 全部移除。厂商未公开发送器停服 API。句柄筛选依赖本机构建和 Windows 行为，不具备通用兼容性。无法确认唯一端点、构建、组播状态或有并发切换时不要使用。

1. 先停止预览，逐角色 Unlink，核对 UE 主体清空，关闭 Cascadeur 链接窗口，再在 UE 仅移除明确属于本次的源。既有 ARKit 等源须保留。本机 UE 插件处理来自发送端的 Shutdown 时存在 RemoveAllSources 路径，严禁伪造消息。菜单未选中不能单独证明已断开。
2. 外部 Windows Python 用 `LiveLinkHost.inspect(pid)` 核对安装路径、MCP 所有者与启动时间。检查独占的回环 5454 和 6666。Cascadeur 内执行下例。仅对本轮已获授权的连接使用。不要通过批量回放启用或改变网络。
3. 核对 `netsh interface ipv4 show joins` 和 `Get-NetUDPEndpoint -OwningProcess <PID>`。界面计数是全系统该接口的引用数，必须与套接字状态一起看。要重新连接，先恢复同一对端点的成员关系，再正常启动和选源。若状态不明、端点发生变化、重启或更换版本，不要猜测句柄，也不要重放。

```python
from CascadeurTools import LiveLinkMulticast as multicast
info = multicast.status()  # 须已启动过原生源且两端口仍在
# 在另一次请求中使用刚才核实的 PID，并确认 UE 源已移除
multicast.set_joined(False, expected_pid=verified_pid, receiver_removed=True, confirm=True)
# 下次明确需要重新连接时才执行
# multicast.set_joined(True, expected_pid=verified_pid, receiver_removed=True, confirm=True)
```

同一进程实测回环接口 230.0.0.1 的引用数从基线 1 到激活 2，Unlink、关窗口和移除源后仍为 2。第一次退组回到 1，恢复为 2，UE 再次找到并接收两个角色。第二次退组和关闭临时页后均为 1。此时 `joined=False`，两个端口仍绑定，单播和后台服务可能仍在。

## 核查端口与退出

使用外部 Windows Python，传入本次已核实的 Cascadeur MCP 进程号。`audit` 会核对安装位置和官方 MCP 回环监听归属，只查询该进程的 UDP。

```python
from CascadeurTools import LiveLinkHost as host
before = host.audit(pid)
print(before["state"], before["bound_ports"])
# 在同一进程中预览后再次核实，防止进程号被复用
after = host.audit(pid, expected_born=before["born"])
```

- `clean` 表示此进程无 UDP 绑定。`native_bound` 表示恰好绑定 127.0.0.1 的 5454、6666，退组后也会出现。`unexpected` 表示还有其他情况，应先检查。UE 自己可能仍在监听 6666。要排查整台电脑，可在 PowerShell 运行 `Get-NetUDPEndpoint -LocalPort 5454,6666 -ErrorAction SilentlyContinue` 并核对 OwningProcess。
- 要保持 Cascadeur 无 UDP，直接从未启用原生服务的宿主使用 `local`、`cached` 或同机映射编辑。实测重开后、双角色测试期间和清场后同一新进程均为 `clean`。上述模式不会关闭先前启动的原生服务。
- 当前构建未找到已验证的安全进程内停服接口。不要强关句柄、伪造网络消息或自动重启。仅在明确授权并拥有专用空白实例、UE 对应源已移除、没有编辑或后台任务时，才可考虑请求正常退出。`retire_test_host` 还要求独占、同一启动时间、窗口、MCP 空闲和预览已清理。它不会自动重启。退出后必须同时核对系统退出码和端点。此次空白实例通过界面请求正常关闭后两个绑定消失，UE 的 6666 保留，但 Windows 记录析构时访问异常。不能把该次操作视为正常退出。

## 异常与复核

早期两次异常的线程栈均无 Python 或 Live Link 直接调用帧。缺少私有符号，不能据此排除其他线程、早先写坏内存或确认具体根因。

- 第一次的 0xc0000374 在 Windows UIAutomationCore 查询 Qt Quick 窗口子项、释放堆内存时检出。无法反推谁最先破坏了堆。播放期间不抓取 Cascadeur 无障碍树，不重放原生 Play 加后台设置切换的组合。
- 第二次的 0xc0000005 在 Qt 分发排队调用时进入 presenter_lib.dll+0x168b78，读取非空地址故障。关页后残留回调是待证假设。禁止从内置控制台关闭正在执行脚本的场景。先通过独立 MCP 请求切回空白页，确认临时页未变化并等待事件循环后再移除已不活动的测试副本。MCP 失联时禁止补发。
- 后续测试中，直接探查原生 QML 的 roots 模型时，在 Python 字典写入和 Qt 类型转换路径出现访问异常。不要读取或转换这个内部模型。使用受支持的场景接口与 UE 接收结果核对。
- 后续空白测试进程通过界面关闭时，应用日志显示 0，Windows 报告 0xc0000005，栈位于 Qt 和 Cascadeur 的应用析构阶段。端口释放与正常退出分开核实。此记录不能证明故障由 Live Link 引起。


[性能与精度](../README.md#性能与精度)包含测量方法与边界。离线检查可运行 `python -m unittest CascadeurTools.tests.test_live_link_preview`，不会启用服务。
