# 常驻 IK 和连续动画求解

[接口实现](IKConstraints.py) · [七种基础求解器](IK.md)

`IKConstraints.start` 在当前场景中监听换帧和位置变化。编辑后松开鼠标，定时器在宿主 GUI 线程上求解。MCP 请求结束后仍然有效，无须持续发送请求。要让一段动画逐帧满足约束，用 `solve_range` 提前写入，然后正常播放。

## 先预览再写入

下例取自 Cascy 实机回归，要求动画已有第 0 至 32 帧。静态样例只有第 0 帧，如需扩展，请先确认允许修改时间轴，按需调用 `Timeline.extend(32, [r["layer_id"] for r in Keyframe.list_keys()])`。其他人物先通过 `IK.describe()` 查询控制器名称。

```python
from CascadeurTools import IKConstraints as L

hand = dict(kind="chain", args=dict(points=["arm_Box_l", "forearm_Box_l"]),
            curves={"target": {1:[28,102,6], 16:[38,118,11], 31:[30,106,2]}})
knee = dict(kind="rotation_limit", args=dict(
    parent="thigh_Box_l", child="calf_Box_l", minimum=[-6,-.1,-.1],
    maximum=[6,.1,.1], follow=["foot_Box_l","toe_Box_l"]))
constraints = [hand, knee]
preview = L.solve_range(constraints, 1, 31)
print(preview["within_tolerance"], len(preview["results"]))
```

以下两种用法分别执行。跨 MCP 请求请重传所需参数。只有授权修改后才使用 `apply=True`，只有允许在驱动轨道补键时才用 `insert_keys=True`。

### 常驻

```python
L.start(constraints, first=1, last=31, reference=1, insert_keys=True, apply=True)
```

启动请求返回 `armed` 时尚未验证首帧的实际效果。等待下一个 GUI 事件后，在另一次请求查询。

```python
__import__('CascadeurTools').call('IKConstraints.status')
```

- 查看 `state`、`last.status`、`last.results`、`writes` 和 `evaluations`。只有写入和回读成功才能报告 `matched`。输入未变时不重复求解。遇到播放、拖动、模态窗口、已登记任务、渲染或超出约束范围时等待。停止播放后重新检查停留帧。
- `L.pause()` 暂停，`L.resume()` 再次检查当前帧，`L.stop()` 停止并释放本模块的定时器和订阅。停止不会撤销已写入姿势。切换或关闭场景、`ct.reload_tools()` 也会停止。一次运行一组约束，可含多条独立约束。
- 同一帧的采样位置回到最近一次写入前的状态时，自动暂停并报告 `undo_or_revert`。这是位置比对，不能识别所有撤销历史。需要连续撤销或改绑定时先暂停或停止。若为 `error`、`unmet`、`partial`，自动暂停并保留诊断。检查当前姿势后再决定是否恢复，不能盲目重发。
- 默认每 50 毫秒检查一次，范围为 16 至 2000 毫秒。实际延迟还包括 GUI 调度和求解时间。鼠标按住期间和播放过程中不写入，不保证每秒 30 或 60 次更新。快速拖过的中间帧可能没有求解。
- `config = L.definition()` 导出 JSON 兼容参数，包含解析后的 ID、基准长度、几何、曲线和区间，不含写入许可。停止后，在同一活动场景用 `L.start(**config, apply=True)` 重新启用。配置不会作为原生行为自动保存在 .casc 内，重开或换场景后重新解析控制器和绑定。

### 连续动画

```python
result = L.solve_range(constraints, 1, 31, reference=1, apply=True, insert_keys=True)
print(result["status"], result["added_keys"])
```

闭区间内每帧、每条约束均用编辑前的输入计算。默认只预览。应用前先暂停或停止常驻会话。会先核对整段的轨道、锁定、循环、驱动冲突和可达性。缺键时默认拒绝，显式允许后只补缺少的驱动轨道键，并采样保留这些轨道的其他动画数据。整段通过一次场景修改提交，最后重新读取每一帧的残差和键布局。宿主修改异常不能保证自动回滚。较长区间占用更多内存和 GUI 时间，MCP 超时先检查结果，禁止自动重发。

`preview` 是几何计划，写权限在提交时检查。`unchanged` 表示无需写入。`unmet` 表示预测未达标且没有写入。`partial` 表示回读未达标，先看 `applied` 和各帧的 `observed`。即使不移动点，显式补键也计为场景写入。开启 `reach="clamp"` 时查 `clamped` 与 `goal`，容差以可达边界为准。轨道插值可能影响未打键邻帧。

## 约束参数

单条使用 `dict(kind=..., args=...)`，多条用列表。可选 `name` 用于区分同类约束，名称须唯一。不同约束不得驱动同一个控制点。目标或导向对象须独立，若被绑定间接带动，应选用独立目标或世界位置曲线。每次取样读取世界坐标，默认段长和框架尺寸从 `reference` 固定。区间默认第一帧，常驻默认当前帧，当前帧超界时采用最近端点。

| kind | args 对应的基础接口 | 可随帧变化的字段 |
| --- | --- | --- |
| chain | IK.chain | target |
| frames | IK.frames | guide、direction |
| jacobian | IK.jacobian | target |
| point_on_frame | IK.point_on_frame，可直接传 IK.bind 的结果 | local_position |
| pole | IK.pole | target、guide |
| rotation_limit | IK.rotation_limit | minimum、maximum |
| connection | IK.connection，可直接传 IK.bind_connection 的结果 | parent_local、child_local |

`args` 使用[单帧接口](IK.md)的参数，不传 `frame` 或 `apply`。目标、方向和导向可用具有世界位置的对象名称或 UUID。可选 `curves` 按字段传入帧号到三维向量的映射，支持 JSON 字符串帧号。中间线性插值，区间外保持端值。同一字段不能同时放进 `args` 和 `curves`。所有求解都沿用普通 Point 和单帧安全检查，无需实验性松弛行为。

## 2026-12-19 实机验收

Cascadeur 2026.2.3，官方本机 MCP 0.3.1。Cascy、UE5 Quinn、Rokoko 的临时副本扩展到 7 帧，连续求解第 2 至 4 帧，常驻检查第 1 和 5 帧。Backflip_animation 使用原动画第 31 至 33 帧，常驻检查第 30 和 34 帧。首轮 Cascy 膝关节第 5 帧已受相邻插值影响，仅发生补键。正式验证提前给膝和足部对照姿势打键，并要求每次都有实际关节旋转和独立的求解前误差。

| 项目 | 4 个样例共 20 个帧读数中的最大主要误差 | 结果 |
| --- | ---: | --- |
| 链末端 | 0.0005544 | 通过 |
| 框架目标 | 0.0001179 | 通过 |
| 雅可比末端 | 0.0003526 | 通过 |
| 点附着 | 0.0095907 | 通过 |
| 极点角 | 0.0008282° | 通过 |
| 旋转越界 | 0.0127648° | 通过 |
| 锚点连接间距 | 0.0040689 | 通过 |

28 组独立副本，84 个连续帧和 56 次常驻求解全部达标。最大驱动点误差 0.008537，距离阈值 0.01，角度阈值 0.1°。常驻单次求解耗时 61.687 至 107.822 毫秒，中位数 75.336 毫秒，不含定时器等待。对照静态样例第 0、6 帧和后空翻第 0、25、38、123 帧，最大位置变化约 0.000143。常驻处理后回读已求解的三帧，最大关节旋转变化约 0.000204°。未评价全部中间姿势的视觉质量。

- 长动画及生命周期验证 31 帧共 62 个手臂、膝盖约束结果，一次撤销恢复 6 条轨道新增的 186 个键，姿势差不超过 0.000064。还验证了末帧不可达时全段拒绝、重叠驱动拒绝、缺键保护、同帧独立目标跟随、暂停恢复、撤销暂停、锁定和清理。
- 播放保护记录 10 次播放中检查，仅在暂停后的第 12 帧发生一次写入。配置重启验证 JSON 往返和热重载释放订阅。


在仓库根目录运行 `python -m unittest CascadeurTools.tests.test_ik_constraints`。离线测试使用模拟宿主，实机测试需自备临时人物场景。
