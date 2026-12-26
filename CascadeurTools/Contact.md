# 接触与足部 IK

适用于有普通 Point 控制器的双足绑定。先用 Contact 识别支撑，再让 FootIK 在一个闭区间内求解。长度使用场景单位，Y 向上，帧号是从 0 开始的数据帧。每次编辑前保存独立副本，暂停播放、实时约束、自动物理预览和实验 IK，退出绑定模式，处理完叠加层与异步任务。几何计算需要 NumPy。

## 在人物副本上预览

以下示例假设 0–10 帧已有数据，第 0 帧是可信的水平站姿，双脚都贴地，驱动轨道逐帧有键。请替换成自己的范围和站姿。足部控制器中心可能高于地面，标定会分别记录脚跟、前脚掌和脚尖的高度偏移。编辑后保留原标定，避免把新误差当作零点。

```python
import CascadeurTools as ct

C, F = ct.Contact, ct.FootIK
model = C.profile(reference=0, floor=0)
ground = C.surface()
segments = C.detect(model, 0, 10, ground=ground, height=.5, speed=.5)
print(segments)
if segments:
    preview = F.solve(model, 0, 10, segments, ground=ground)
    print(preview["status"], preview.get("reason"))
    print(preview.get("before"), preview.get("predicted"))
```

- 多角色场景用 `rig=` 指定 RigInfo 所属对象。默认尝试 Cascy 和 Mannequin 的命名。用 `mapping={"l":{"toe":"LeftToeTip"}}` 这样的局部覆盖指定绑定内的唯一对象名或 ID 字符串。左右脚各有 hip、knee、ankle、heel、ball、toe、edge、side、pole，pelvis 有 center、front、spine。所有点必须互异且归同一绑定。换场景、换绑定或重开后重新标定。
- `height` 是相对支撑面的绝对高度阈值。`speed` 是相邻帧中较小的相对三维位移，单位为场景单位/数据帧。已有接触乘 `release` 放宽退出阈值。短于 `minimum` 帧的单点接触被过滤，组合后的阶段仍可只有一帧。未标出的区间是腾空或未能识别的部分。快速滑移可能漏检，检查动作意图后手动指定区间。
- 省略 `segments` 时求解器自动检测，可传 `detection={"height":.1,"minimum":1}`。不能同时传两个选项。缺键时默认拒绝，若接受按需补键，预览和应用都传 `insert_keys=True`。锁定、静态和循环内的驱动轨道应先处理。

## 写入并核验

仅在核准区间、预览和目标副本后执行。复用同一次标定和支撑面。下例固定预览得到的支点。分次请求时显式保留并传递变量，确认场景和姿势未变。

```python
if segments and preview["status"] == "preview" and preview["within_tolerance"]:
    result = F.solve(model, 0, 10, preview["anchors"], ground=ground, apply=True)
    if not result["ok"]:
        raise RuntimeError(result)
    actual = C.measure(model, 0, 10, result["anchors"], ground=ground)
    print(actual, result["outside"], result["added_keys"])
```

`predicted` 只反映计划。一次原生编辑后，求解器重新读取控制器、腿长和接触区间，检查新增穿透以及求解范围外全部数据帧的 Point 位置和 Joint 世界变换。长片段复核可能很慢。用 `details=True` 查看逐帧结果。`unmet` 表示目标未达成，检查原因和 `applied`。`partial` 可能已写入，立即停下复查或恢复副本，工具不自动回滚。区间内其他身体部位仍可能受绑定联动影响，可另用 [AnimationDiff](Workflow.md) 对指定对象进行比较。

| 指标 | 含义 |
| --- | --- |
| max_drift | 各接触点相对该段首帧的最大平面漂移。全是单帧时为 None |
| max_anchor_error | 支点相对指定平面坐标的最大偏差。未指定时使用段首实测位置，flat 的指定支点为 ball，其余两点检查段内漂移 |
| max_handoff | 相邻阶段切换时，新支点跨帧的平面位移。无相邻阶段时为 None |
| max_height / max_penetration | 支撑点的最大绝对高度误差，以及该脚接触期间三个点的最深穿透 |
| extra_penetration | 整段两脚所有标记相对原动作新增的最大穿透 |
| max_driver_error / max_pelvis_shift | 控制器相对计划的最大位置误差，以及计划的最大骨盆升降绝对值 |

## 斜坡、移动平台和台阶

```python
slope = C.surface(origin=[0, 0, 0], normal=[0, 1, -.06], forward=[0, 0, 1])
stairs = {"l": C.surface([0, -2, 0]), "r": C.surface([0, -3, 0])}
both = [dict(side=s, phase="flat", first=0, last=10) for s in "lr"]
plan = F.solve(model, 0, 10, both, ground=stairs, pelvis_limit=6, reserve=.6)

# 场景中另有名为 Platform 的独立刚性物体时
platform = C.platform("Platform", 0, 10, offset=[0, 0, 0])
moving = F.solve(model, 0, 10, both, ground=platform)
```

支撑面可共用、分脚指定或用每帧字符串帧号映射到 `C.surface(...)`。法线须朝上，前向不能与法线共线。平台采样使用世界位置和旋转，偏移、法线和前向取自平台局部坐标，忽略缩放。平台应独立于被驱动的绑定。传入的轨迹是快照，平台改变后要重新采样。这里检测的是标定点与指定平面的关系，不含网格射线检测、碰撞模拟或鞋底形状推断。

## 脚跟、前脚掌、脚尖与过渡

```python
steps = [
    dict(side="l", phase="heel", first=0, last=2, roll=[-5, 0]),
    dict(side="l", phase="flat", first=3, last=4),
    dict(side="l", phase="ball", first=5, last=6, roll=[0, 3]),
    dict(side="l", phase="toe", first=7, last=10, roll=[3, 7]),
    dict(side="r", phase="flat", first=0, last=10),
]
roll = F.solve(model, 0, 10, steps)
```

同一只脚的阶段不可重叠。`anchor=[x,z]` 可指定支撑面局部坐标。连续阶段默认继承上一个已修正姿势中新支点的位置。flat 贴合支撑面，其余阶段可保持采样朝向，或用 `roll=[起始角,结束角]` 线性插值，单位为度，绝对值小于 90。负角绕脚跟抬脚尖，正角绕脚尖抬脚跟，绕前脚掌正向滚动时脚尖保持贴地。`blend=2` 在范围内向相邻非支撑帧平滑扩展两帧，不削弱锁定帧。范围应包含所需过渡。

骨盆只沿世界 Y 移动。两条腿共同约束可达高度，选择绝对值最小的升降，受 `pelvis_limit` 限制。`reserve` 从完全伸展和完全折叠两端留出距离。膝盖沿用原弯曲方向，直腿时借助 pole。水平距离超限或没有共同高度时拒绝求解。只需离线计算时，`F.two_leg([row], pelvis_limit=10)` 接受一或两行，每行包含 hip、knee、ankle、pole 和 target 五个世界坐标，返回升降量及解算后的髋、膝、踝位置。

## 复现实测

在空闲测试宿主内按顺序分次调用 `tests.live_character.begin(kind)`、`tests.live_contact` 的 `prepare(kind)`、`plant(kind)`、`slope(kind)`、`stairs(kind)`、`roll(kind)`。这里的 tests 是 CascadeurTools.tests，kind 分别为 `"posing"` 和 `"ue4"`。确认仍在本次副本后调用 `tests.live_precision.park()`，下一请求调用 `tests.live_character.finish()` 并核验 restored。样例由本地 Cascadeur 提供，不随库分发。

Cascadeur 2026.2.3 上的 11 帧副本实测，表内为写后最大相对平面漂移，单位为场景单位。平地测试在第 5 帧人为引入约 0.4 的滑移。数字仅代表本次样例。

| 人物 | 平地 | 移动斜坡 | 左右台阶 | 四阶段滚动 |
| --- | ---: | ---: | ---: | ---: |
| Cascy | 0.000248 | 0.000220 | 0.001123 | 0.000976 |
| UE4 Mannequin | 0.00000393 | 0.00000598 | 0.0000649 | 0.00000286 |
