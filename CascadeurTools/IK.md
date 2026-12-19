# 通用 IK 求解

本文介绍单帧接口。跨请求监听目标变化、连续帧求解及可选补键见[常驻 IK 和连续动画](IKConstraints.md)。

[实现](IK.py) · [几何算法](_ik_math.py) · [参数速查](QUICK_REFERENCE.md#ik)

## 从一次预览开始

在 Cascadeur 内导入 `CascadeurTools`。以下名称取自安装目录的 Cascy 人物。其他绑定先用 `IK.describe(frame=0)` 查 `boxes` 和 `points`。多个人物同场时传入 `rig=` 指定 RigInfo 所属对象。名称必须唯一，也可直接传当前场景的对象 UUID。

```python
from CascadeurTools import IK

arm = ['arm_Box_l', 'forearm_Box_l']
args = dict(points=arm, target=[28, 102, 6], frame=0)
preview = IK.chain(**args)
print(preview['before'], preview['planned'], preview['drivers'])
```

确认预览和写入范围后，才在同一场景使用以下代码。MCP 不保证在两次请求间保存局部变量，需要再次传入参数。

```python
from CascadeurTools import IK

result = IK.chain(['arm_Box_l', 'forearm_Box_l'], [28, 102, 6], frame=0, apply=True)
print(result['status'], result.get('observed'), result.get('max_driver_error'))
```

官方 `run_script` 也可以直接返回单个表达式，以下只预览。

```python
__import__('CascadeurTools').call('IK.chain', points=['arm_Box_l','forearm_Box_l'], target=[28,102,6], frame=0)
```

## 七项求解

| 接口 | 输入与算法 | 主要验收值 |
| --- | --- | --- |
| `chain(points, target)` | 根到末端的点或连续 Box。两段用解析解，三段以上用 FABRIK | 末端、根和最大段长误差 |
| `frames(triangle, guide)` | 主点固定，朝向点决定 Z 轴，导向点在法平面的投影决定 X 轴。可指定 `direction` 和 `geometry` | 三角形尺寸和控制点目标 |
| `jacobian(points, target)` | 阻尼最小二乘，默认 `damping=0.1`，每段保持长度 | 末端、根和最大段长误差 |
| `point_on_frame(point, triangle, local_position)` | 按框架当前变换恢复局部锚点 | 附着距离与框架漂移 |
| `pole(points, target, guide)` | 两段解析 IK，用独立导向点确定肘或膝的弯曲平面 | 末端、根、段长和弯曲方向角 |
| `rotation_limit(parent, child, minimum, maximum)` | 相对父框架和可选旋转偏移，限制子框架的 XYZ 角 | 最大越界角和父框架漂移 |
| `connection(parent, child, parent_local, child_local)` | 对齐两侧锚点。共享两点按铰链旋转，共享一点绕该点旋转，无共享点时平移子框架 | 两锚点距离、父框架漂移和可选连接点误差 |

- `target`、`guide`、`direction` 可以是世界 XYZ，也可以是有世界位置的对象。对象在求解开始时取样一次。驱动点都要属于同一 RigInfo。三角形可指定 Box、已有三角框架或有序的 `[主点, 方向点, 附加点]`。不从命名规则推断左右肢体。
- 链支持 3 至 129 个不重复的控制点，或 2 至 128 个依次首尾相接的 Box。默认从输入帧量取段长。若已有基准姿态，可传入每段的正数 `lengths`。不可达目标默认抛出异常，`chain` 和 `jacobian` 可显式选择 `reach='clamp'`。此时按可达边界验收，务必查看 `details.requested`、`target`、`clamped` 和 `unreachable_distance`。极点与根末轴重合或链完全伸直时无法确定弯曲平面。
- `chain` 的 FABRIK 默认上限 512 轮，`jacobian` 默认 96 轮。可设 `iterations=1..512`。数值迭代在内存完成。未收敛时保留最小误差解用于检查，预测超出容差时不写入。等长直链先打破对称，伸展和折叠极限单独求解。
- `IK.triangle(box, frame=...)` 返回该帧的点 ID、位置、X/Y/Z 轴和 `geometry`。尺寸由主段长、垂直高度和带符号纵向偏移构成。需要一同运动的下游控制点或框架通过 `follow=[...]` 明确列出，已驱动点只写一次。可用于框架定向、旋转限制和连接。
- 旋转偏移 `offset` 使用四元数 `[w,x,y,z]`，默认单位旋转。角度采用外禀 XYZ 主值，X/Z 范围 ±180°，Y 范围 ±90°，万向节锁时 Z 取零。限位区间不能跨越主值分界。两共享点只允许绕共享边旋转，无可行投影时会报告未达标。

## 保存局部锚点和限制膝关节

```python
from CascadeurTools import IK

heel, foot, toe = 'foot_Self0Point_l', 'foot_Box_l', 'toe_Box_l'
anchor = IK.bind(heel, toe, frame=0)
link = IK.bind_connection(heel, foot, toe, frame=0)
# 在同一场景下移动脚趾后，可分别预览两种校正方式。
attached = IK.point_on_frame(**anchor, frame=0)
connected = IK.connection(**link, frame=0)
knee = IK.rotation_limit('thigh_Box_l', 'calf_Box_l', [-6,-.1,-.1], [6,.1,.1],
                         follow=[foot,toe], frame=0)
```

两个绑定函数只返回可序列化的局部坐标和对象 ID。应在参考帧提前采集，并在编辑后的帧使用。若在同一姿势立即求解，误差接近零是正常结果。重开或换场景后重新采集。附着默认允许在一次场景修改中最多校正 6 次，`passes` 可设 1 至 12。每轮使用相同目标并回读实际位置，达标就停止。

## 写入和结果判读

使用宿主自带 NumPy。所有求解默认只读，`frame` 省略时使用当前帧。写入前需要活动的已绑定人物、每条驱动轨道该帧已有键、轨道与控制器平移未锁定、无循环区、无静态位置通道。关闭播放、弹窗、渲染、异步任务、物理预览和 `ExperimentalIkSolve`。不要使用含重复松弛框架的旧档案。

| status | 已写入 | 含义 |
| --- | --- | --- |
| `preview` | 否 | `within_tolerance` 只描述计划。写权限和轨道条件在应用时检查 |
| `unchanged` | 否 | 初值已经满足条件且目标点无需移动 |
| `unmet` | 否 | 计划误差超标，检查目标、段长、导向或铰链条件 |
| `matched` | 是 | 实际各项误差和所有驱动点的位置偏差达标 |
| `partial` | 是 | 场景已变更，至少一项回读超标。检查或撤销，避免重复应用 |

`before` 是初值，`planned` 是预测值，`observed` 是实际读数。末尾为 `_deg` 的字段使用度，默认容差 0.1°。其他误差和 `max_driver_error` 使用场景距离单位，默认容差 0.01。原生修改或回读异常不能保证自动回滚，先检查当前场景。每次调用只处理指定帧，不创建关键帧、常驻约束或实验行为。原有绑定和插值仍可能影响其他控制器及邻帧。

## 2026-12-19 实测

Cascadeur 2026.2.3 和官方本机 MCP 0.3.1。每一格在新开的独立样例副本上运行。Cascy、UE5 Quinn、Rokoko 使用第 0 帧，Backflip_animation 使用第 32 帧。四个样例各有 47 个控制点和 21 个可解析 Box，关节数分别为 66、89、76、58。

| 求解后的主要误差 | Cascy | Quinn | Rokoko | Backflip |
| --- | ---: | ---: | ---: | ---: |
| 两段链末端 | 0.0000024 | 0.0000638 | 0.0002737 | 0.0000104 |
| 框架目标 | 0.0000059 | 0.0000069 | 0.0000074 | 0.0000308 |
| 两段雅可比末端 | 0.0000024 | 0.0001075 | 0.0003041 | 0.0000104 |
| 点附着 | 0.0098573 | 0.0080319 | 0.0061314 | 0.0014806 |
| 极点偏差（度） | 0.0005338 | 0.0000099 | 0.0001224 | 0.0005026 |
| 旋转越界（度） | 0.0127648 | 0 | 0 | 0 |
| 连接间距 | 0.0002886 | 0.0033282 | 0.0014054 | 0.0006034 |
| 加测三段 FABRIK 末端 | 0.0001379 | 0.0000032 | 0.0002004 | 0.0002864 |
| 加测三段雅可比末端 | 0.0001143 | 0.0001215 | 0.0000371 | 0.0000254 |

36 项全部达到默认容差。预览未改所测姿势，应用和预览的驱动计划一致，关节旋转均有实际变化。所有驱动点的最大位置偏差为 0.005574 以内，段长最大误差小于 0.000026。当前帧、选区、关键帧布局保持，测试标签页全部恢复。后空翻 9 项逐一比较其余 123 帧，点位置、关节位置和旋转的最大变化分别约 0.0000634、0.0001876、0.0001971°，均低于 0.001 的对照阈值。足部两项先扰动脚趾再校正，其他帧对照涵盖该准备动作。

单次更新时，前三个人物的足跟附着误差曾分别达到 0.03564、0.06203、0.10995。改为同一次事务中按回读校正，最终分别用了 4、5、4 轮。Backflip 只需一轮。四个样例的旋转限位和连接均实测共享边铰链，单支点与无共享点分支有离线几何测试。未验证任意非人物绑定、所有极端目标或连续动画的视觉质量。历史原生菜单的独立求解结论不变。

另用一份 Backflip 副本核验缺键、断链、三角形重复点、不可达目标、平移锁这五类拒绝，以及可达边界的只读预览。锁定测试在临时副本中设置 X 平移锁，核对被拒请求没有改变锁定后的姿势。


在仓库根目录运行 `python -m unittest CascadeurTools.tests.test_general_ik` 检查几何算法和写入保护。实测结果来自本机样例副本，仓库不含厂商样例和测试存档。
