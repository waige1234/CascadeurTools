# 连续 IK 与本机姿势交换

[LiveIK](LiveIK.py) 复用 [IKConstraints](IKConstraints.md) 的计时器、曲线解析、冲突检查和七种 [IK](IK.md) 求解器。适合在副本上试目标、顺序求解或让另一个应用驱动目标并核对结果。两种常驻入口共享一个会话。先结束播放、已有任务、物理预览、实验 IK、叠加层和 Live Link 跟随。使用有明确授权的角色副本，写入前建议另存 [检查点](Recovery.md)。

## 选择模式

| mode | 触发方式 | 实际行为 |
|---|---|---|
| preview | 换帧、目标或受约束的点改变 | 只读计算，含原生播放及拖动期间的采样。通过 status 的 last 查看计划和误差，不绘制视口叠影 |
| follow | 当前帧输入变化、更新目标 | 在空闲时求解并写当前帧，原生播放时等待，鼠标拖动时仅求解预览，松开后预留 35 ms 再检查并写入，若原生操纵器仍占用则等空闲通知 |
| sequence | 工具从 first 到 last 推进 | 逐帧求解并读回，或按组提前写入。可等待外部目标及验收回执 |

写入时需要 apply=True，驱动轨道在整个区间必须已打键。不会自动烘焙或补键。fps 是调度上限，超时为总墙钟时间，暂停也计时。单次原生调用不能强行中断。原生播放可能跨过未采到的帧，要求逐帧验收时请使用 sequence。

### 完整绑定人物的独立事务

新建测试动作时可用 `ct.LiveIK.driven_layers(move, reference=0)` 只读列出参考帧实际驱动的可写轨道。该帧必须已存在。结果只代表此约束和参考帧，不能替代全区间检查。下面假定 move 是已经定义好的、适用于当前单帧临时副本的目标曲线。扩展和打键都会修改场景，只在已获授权的新副本上执行。

```python
plan = ct.LiveIK.driven_layers(move, reference=0)
if not plan["within_tolerance"] or ct.Timeline.info()["frame_count"] != 1:
    raise ValueError("Check the target and fresh fixture first")
ids = plan["layer_ids"]
ct.Timeline.extend(122, layer_ids=ids)
ct.Keyframe.bake(0, 122, layer_ids=ids)
print(ct.LiveIK.start(move, 1, 121, mode="sequence", fps=30, timeout=90, apply=True))
```

保留已有动画的关键帧和插值。不要为提速删除未驱动轨道上的键。后续单独取 `ct.LiveIK.status()`。

本地 `sequence` 使用 `block_size=1` 时，链求解在原生更新后检查残差，必要时在同一事务内重申目标，最多三次。未修改的帧可以不创建事务。检查 `transactions`、`corrected_transactions` 和 `late_frames`，并在序列结束后重新采样整段目标。

全身控制器可能在当前帧提交时微调未来帧。对单链、数值目标或曲线、监控点数乘帧数不超过 4096 的本地逐帧任务，每次写前严格比较未来帧输入。只接纳本次同步写入期间、相对启动快照位移不超过求解容差且不超过 0.001 场景单位的变化。逐帧复查会增加长序列的开销。查看 `native_adjustments`（按发生变化的未来帧累计，同一帧可多次计数）与 `peak_adjustment`。超限会停下，已提交的操作保留。其他输入继续使用原有检查。

结束报告中的 `transaction_ms` 按实际事务统计平均值、P95 和最大值。enter 为进入回调，editor 为首次获取数据编辑器，update 包括写入和原生求值，finish 为回调返回到事务结束，total 为以上总耗时。计划计算、事务外读回、切帧和显示另计。参见 [完整绑定实测](InteractiveIK.md#完整绑定实测)。

### 在 Cascadeur 内试用

以下例子假设 Cascy 临时副本已经逐帧打键到第 32 帧。只有一帧时先核实允许扩展和烘焙，再使用 Timeline.extend 和 Keyframe.bake。名称不同的角色先用 IK.describe、IK.triangle 核准控制器和坐标。

```python
import CascadeurTools as ct

hand = dict(kind="chain", name="hand",
            args=dict(points=["arm_Box_l", "forearm_Box_l"],
                      target=[25.436, 103.284, -.814]))
print(ct.LiveIK.start(hand, 1, 16, timeout=30))
```

在后续请求中查看 `ct.LiveIK.status()`。当前帧位于区间内才会计算。计时器已启动只表示 armed。停止用 `ct.LiveIK.stop()`。如需实际编辑，在已停止的状态下单独执行以下代码。

```python
ct.LiveIK.start(hand, 1, 16, mode="follow", apply=True)
```

切至第 1 帧并等待求解。更新的键由约束名和字段组成。只允许用固定向量初始化的 target、guide 和 direction。不可把曲线或对象引用偷偷替换成向量。每一步请在后续请求中检查结果。

```python
new_goal = {"hand.target": [25.436, 104.2, -.814]}
print(ct.LiveIK.update(new_goal))   # 只预览
# 确认后再执行 ct.LiveIK.update(new_goal, apply=True)
```

queued 表示目标已更新。另一次请求核对 last 内的 observed、max_driver_error、within_tolerance 和 writes。可用 pause、resume、stop 管理。检测到同帧撤销时会暂停。切页、关闭、重新加载、超时或出错时停止。停止后保留已经写入的帧。

### 连续动画

先结束上一个会话。需要离线预览整段时先用 `ct.IKConstraints.solve_range(move, 1, 16)`。曲线在整数帧线性采样，区间外保持端点。多个约束可传列表，驱动点不得重叠或形成反馈。

```python
move = dict(kind="chain", name="hand",
            args=dict(points=["arm_Box_l", "forearm_Box_l"]),
            curves=dict(target={1:[25.436,103.284,-.814], 16:[25.436,104.784,-.814]}))
print(ct.LiveIK.start(move, 1, 16, mode="sequence", block_size=8, apply=True))
```

- 默认 block_size=1，每个需要修改的帧独立提交。本机 sequence 采用绝对时间计划，查看 late_frames，超期仍按序执行。纯本机 sequence 可用 2 至 64 帧一组。每组一次事务，先求解整组再逐帧显示。暂停、停止或失败时，一部分后续帧可能已经写入。检查 last_written_block、transactions 和 last_accepted。组越大，单次操作越可能阻塞界面。
- 仅在 state 为 completed、accepted 等于区间长度且外部回执也齐全时接受。序列结束后自动复核区间外所有帧的关节局部位移、旋转和缩放及 Point 世界位置，容差分别为 0.001 场景单位、0.001°、0.00001 和 0.001 场景单位。outside 为 null 表示没有区间外帧或尚未完成复核。
- partial、error、timeout、scene_changed 和手动停止都需检查已写范围。不会自动撤销、重跑或改动其他页。超时和异常后使用 新的工作副本和通道。不要把中断的序列当成可无条件续作的工作流。
- 七类约束为 chain、frames、jacobian、point_on_frame、pole、rotation_limit、connection。位置单位取场景单位，角度用度。独立目标对象、关节限制、极点和跟随点沿用 [IK 参数规范](IK.md)。

## 连接 Blender 或 Unreal Engine

[MotionRelay](MotionRelay.py) 使用同机全新绝对目录，每个方向按序号在新文件中发布 JSON。采用先写临时文件再原子发布、会话编号、通道占用标记和摘要。无网络、无新增常驻服务。只使用自己创建且权限受控的本地目录。姿势和目标文件有敏感数据，摘要不能防恶意伪造。传输文件没有逐包断电持久性保证。任务结束后按需要另行归档或清理。

**第一步** 在 Cascadeur 内为临时人物建立通道。下例选择 Blender。使用 UE 时 peer 改为 unreal。两端须能导入同一版本的 CascadeurTools。

```python
from pathlib import Path
import CascadeurTools as ct

peer = "blender"
folder = str(Path.home() / "ik-preview-01")
joints = [t["name"] for t in ct.Sampling.capture(frames=[1])["tracks"].values()]
data = ct.MotionRelay.create(folder, peer, joints, targets=["hand.target"],
                             fps=30, first=1, last=4)
points = [ct.MotionRelay.convert([25.436,103.284+.45*i,-.814],peer=peer)["position"]
          for i in range(4)]
print(dict(path=folder, session=data["session"], targets=points))
```

**第二步** 在独立接收端运行。把上一步字典作为 opts。参考接收器会阻塞等待，限隔离的 Blender 工厂后台进程或启用 Python 和 Control Rig 的 UE 临时项目命令行进程。请勿在用户交互工程运行。两个进程可任一方先启动，只要调用在对方超时前到达。

```python
from CascadeurTools import RelayPeers
print(RelayPeers.run(**opts, timeout=120, confirm=True))
```

**第三步** 在 Cascadeur 的同一临时场景里启动。使用第一步的 folder 和 session，hand 见前文。通过 MCP 分次执行时重新传入参数。

```python
print(ct.LiveIK.start(hand, 1, 4, mode="sequence", fps=30, timeout=120,
                      channel=folder, session=data["session"], apply=True))
```

**第四步** 另一次请求查 `ct.LiveIK.status()` 及 `ct.MotionRelay.report(folder, data["session"])`，确认两边都完成。参考接收器只创建临时骨架，进程退出即释放。不会写入已有动画资产、Sequencer、蒙皮或用户场景。需要已有插件与序列的播放同步时见 [Live Link](LiveLinkPreview.md)。

### 自定义接收器

1. info 读会话。省略 targets 可单向接收已求解姿势。自定义接收器可提交多个具名目标，内置参考接收器支持一个或零个。
2. 使用 submit 提交当前帧在接收端坐标系下的世界目标。上帧未确认时禁止提交下一帧。
3. receive 读姿势。pending 表示尚未出现。收到后按实际骨架写入并从接收端求值结果重新采样。每个关节包含 position 和 rotation，四元数 WXYZ。按名字识别，源 UUID 及父级用于校验。未包含的父级在临时骨架中作为根处理。
4. 将实际读回字典传给 acknowledge，传入相同 frame 和 receive 的 digest。所有指定关节都要有读数，误差限位移 0.01 场景单位、旋转 0.01°。不能用发送包充当实际读回。源端还有一次姿势一致性复查，收到回执之前不推进下一帧。
5. 统一使用世界姿势，默认 Cascadeur 为厘米、Y 向上。Blender 为 (X, −Z, Y) × 0.01 米，UE 为 (X, Z, Y) 厘米。向量和四元数分别转换，支持 inverse。这里传关节世界位置、旋转和父子关系，不传比例缩放、关节静止轴校正或网格。与现有角色的局部动画轨道交换需要另外校准。

## 实机结果与限制

使用 Cascadeur 2026.2.3、Blender 5.1.2 和 Unreal Editor 5.8.4。Cascy 66 关节和 Quinn 89 关节分别验证七种约束，每种连续 2 帧。Quinn 手臂链与膝盖限位同时求解 6 帧并核对区间外 27 帧。Cascy 暂停后更新目标，恢复只写一次。模拟接收端不确认时首帧已写，后续帧未改，等待超时释放。切页自动停用。

| 已验收的四帧交换 | 最大位置差，场景单位 | 最大角差 | 平均确认耗时 |
|---|---:|---:|---:|
| Cascy → Blender | 0.000062 | 0.000034° | 10.08 ms |
| Cascy → UE | 0.000091 | 0.001973° | 502.48 ms |
| Quinn → Blender | 0.000069 | 0.000041° | 16.53 ms |
| Quinn → UE | 0.000086 | 0.000457° | 13.84 ms |

确认耗时从姿势发出至接收端形成回执，不含目标生成和 IK。不同运行负载下观察到最长约 688 ms。没有稳定 30 fps 保证。Quinn 的 16 帧单帧写入测试约 2.12 秒，区间外一帧旋转差 0.001074° 超标。保留原阈值，改在新副本上每 8 帧分组，约 1.01 秒，区间外 17 帧最大角差 0.000087°。两次初始编辑历史不同，不能直接推断加速比例。原生播放只读预览实测约 1.2 秒采到 26 次，新增 [持续拖动与蒙皮实测](FastIK.md)，采用 Qt 自动鼠标事件。参见[临时人物探针](tests/live_relay.py)和[参考接收器](RelayPeers.py)。


按组写入使用绝对时间表。检查 late_frames、last_commit_ms 和 transactions。原生更新可能引起其他帧的浮点微差，分组检查未处理帧时允许每个位置分量最多 0.0001 个场景单位，帧号仍须完全一致。区间外验收阈值保持不变。跟随模式的 detected_to_readback_ms 从检测到松开计时，包含等待与本次求解写回。只有明确在进入编辑回调前被 Manipulator 拒绝，才能等待宿主空闲后重新求解。连续预览和鼠标录制参见 [InteractiveIK](InteractiveIK.md)。
