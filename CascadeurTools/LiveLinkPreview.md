# Live Link 后台预览与组播管理

2026-12-19，在 Windows x64 的 Cascadeur 2026.2.3 和 Unreal Editor 5.8.4 上，用临时 Quinn 和 Manny、两套独立动画、同一个 Level Sequence 实测。仅限同机。厂商插件、程序、设置文件和用户资产均未编辑。

## 选择预览方式

| 用途 | 模式 | 第 0 到 60 帧 | 最长相邻采样间隔 | 源端改帧到 UE 姿势确认 |
|---|---|---|---|---|
| 平稳看已传好的动画 | `cached` | 两轮 61/61，2.004、2.005 秒 | 41.59、39.33 ms | UE 独立计时，无逐帧发送 |
| 两端逐帧核实原生传输 | `native` | 恢复组播后 3 轮均 61/61，3.087–3.120 秒 | 346–362 ms | 各轮中位数 15.73–17.40 ms |
| 断开原生源后，联动两端已有的动画 | `local` | 61/61，2.088 秒 | 346.42 ms | 中位数 7.69 ms |

原生模式只让官方插件驱动 UE 游标。Cascadeur 用 Qt 定时器推进暂停的时间轴，UE 验证当前整数帧、绑定和指定骨骼的局部旋转，再通过 Windows 命名共享内存确认。每次最多一帧在等待，不能跳过未确认帧。最早一轮 20 秒只到 58/61，按超时处理。延长等待后收齐 61 帧，但耗时 20.953 秒。重新连接后有明显改善，未隔离影响调度的全部因素。发送端仍有数百毫秒停顿。需要流畅的 30 fps 预览优先用 cached。

同机模式传帧号与确认，要求两边的动画事先一致。缓存模式仅在 UE 推进，测试时 Cascadeur 游标留在起点。两者都不会传送新的姿势编辑。三种方式均不触发 Cascadeur 原生 Play。默认 Play 的行为未改。使用 2026.2.3 的原生路径 时，UE 后台上轮只观察到 16 帧，已观察到的 15 次变化延迟中位数 443.37 ms，姿势冻结。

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
preview.play(ticket, 0, 60, mode="native", timeout=30)
```

两侧分别用 `preview["status"]()` 与 `preview.status()` 读取，提前中止用各自的 stop。仅当两侧均 complete、无 error 或 cleanup_errors、帧号完整、读回姿势达标时算通过。缓存模式仅检查 UE。预览会把游标留在最后确认或尝试的位置，绝不自动改写动画。发送侧禁止与原生播放、常驻 IK 或切页同时操作。两端按本机时间独立超时，阻塞中的编辑器需等事件循环恢复才能清理。不要在超时后重复发送修改命令。

UE 5.8 的 EditorEngine.cpp 中，后台节流会压低 tick 频率至约 3 fps 且影响实时视口。CascLiveLinkTimelineModule.cpp 的时间同步请求重新求值。LevelSequenceEditorBlueprintLibrary.cpp 中同帧 set_global_position 会调用 ForceEvaluate。工具只在读回的姿势误差超过默认 0.05° 时要求同帧重新求值，仍错误就等待，最终超时。本轮实机均未触发此分支，分支仅做模拟回归。

`boost=True` 仅在会话内临时关闭 UE 的 bThrottleCPUWhenNotForeground，使用 NEVER 通知模式，不调用保存。完成、取消、异常或超时后恢复。不要同时手动修改该设置。工具对整个编辑器有效，期间资源占用可能增大。保持 UE 非最小化。需要短时间观察编辑而不播放时，在 UE 执行 `preview["edit_window"](seq, seconds=15, confirm=True)`，可提前 stop。

## 编辑延迟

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

同一进程实测回环接口 230.0.0.1 的引用数从基线 1 到激活 2，Unlink、关窗口和移除源后仍为 2。第一次退组回到 1，恢复为 2，UE 再次找到并接收两个角色。第二次退组和关闭临时页后均为 1。本次实测结束时 `joined=False`，两个端口仍绑定，单播和后台服务可能仍在，不能据此宣称端口释放或彻底停止网络活动。要求端口始终空闲可从未激活原生发送器的进程使用已有动画和 local。彻底释放仍只验证过专用宿主正常退出。

## 两次异常与复核

脱敏转储栈 来自本机 Windows 崩溃转储，依靠匹配版本的 PE 展开表和导出名，不包含转储原件。两次异常的线程栈均无 Python 或 Live Link 直接调用帧，缺少私有符号，不能据此排除其他线程、早先写坏内存或确认具体根因。

- 第一次的 0xc0000374 在 Windows UIAutomationCore 查询 Qt Quick 窗口子项、释放堆内存时检出。无法反推谁最先破坏了堆。播放期间不抓取 Cascadeur 无障碍树，不重放原生 Play 加后台设置切换的组合。
- 第二次的 0xc0000005 在 Qt 分发排队调用时进入 presenter_lib.dll+0x168b78，读取非空地址故障。关页后残留回调是待证假设。禁止从内置控制台关闭正在执行脚本的场景。先通过独立 MCP 请求切回空白页，确认临时页未变化并等待事件循环后再移除已不活动的测试副本。MCP 失联时禁止补发。


[性能与精度](../README.md#性能与精度)包含测量方法与边界。离线检查可运行 `python -m unittest CascadeurTools.tests.test_live_link_preview`，不会启用服务。
