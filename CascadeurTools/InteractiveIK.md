# 连续显示、沿轨迹拖动录制和 UE 关卡验收

## 选择操作

| 目标 | 入口 | 影响 |
|---|---|---|
| 已有动作按顺序播放 | InteractiveIK.start | 移动播放头，逐次等待 Qt 换帧通知 |
| 用鼠标选择已有姿势 | start(..., scrub=True) | Alt + 左键水平拖动，合并尚未显示的输入 |
| 沿已有末端轨迹调整节奏 | record → pending → commit | 采样期间只读求解，确认后另行写键 |
| 按住时写入当前键 | drag(..., apply=True) | 用 Alt + 左键在给定平面内控制末端，每次有效写入单独提交 |
| 直接拖动原生操纵器 | [LiveIK.follow 模式](LiveIK.md) | 按住期间预览，松开后写回当前帧 |
| 长动作分批求解 | LiveIK.start(..., mode="sequence", block_size=20, apply=True) | 每组提前求解并一次写入，组间允许暂停 |
| 短事务内实时接收外部目标 | [FastIK.stream](FastIK.md) | 单次最长 3 秒动画，编辑期间界面等待 |

## 当前键的平面拖动

在可见人物副本中，先停止播放并定位到已打键的帧。所有驱动轨道都必须可写，至少两帧。以下调用会写入场景，先备份。

```python
import CascadeurTools as ct
ct.InteractiveIK.drag(["upperarm_Box_l","lowerarm_Box_l"], scale=0.012,
                      horizontal=(1,0,0), vertical=(0,0,1), apply=True)
```

在主窗口的视口内按 Alt + 鼠标左键并拖动一次。起点对应当前末端，向右和向上分别沿给定的世界空间正交方向移动。向量自动归一化，scale 为每个 Qt 逻辑像素的场景距离。默认 XY，示例为 XZ。单次手势只有两个自由度，没有视口射线拾取或自动深度推断。此工具接管该手势，不要同时操作原生操纵器。结束前可调用 stop()，已提交的编辑保留。

同一时刻只处理最新输入。查看 status() 的 events、merged、held_writes、writes、peak_error、release_readback_ms 和 release_swap_ms。每次更新重新检查关键帧结构、链、当前帧和输入位置，超出可达范围时停止。目标和实测末端误差须在 0.001 场景单位内。最后一次读回后等待换帧通知，超时可能为 unconfirmed_display。swapped 只计收到的通知，shown 在此模式计成功读回次数。input_readback_ms 从 Qt 收到事件起算，不含硬件、系统队列和事件被阻塞的时间。多次写回可对应同一次换帧。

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
