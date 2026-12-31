# 动画质量与曲线优化

[接口签名](QUICK_REFERENCE.md#animationquality) · [批量采样](Workflow.md) · [实机回归入口](tests/live_quality.py)

需要 Cascadeur 中的动画副本。示例名称和区间取自测试样例，先查询本场景的 UUID、轨道、帧数和帧率。保存原始版本，确保没有播放、未完成的异步任务或常驻 IK。

## 人物反烘焙

在人物副本中明确指定已逐帧打键的轨道和闭区间。需要原先的动作节奏和中间采样时先试 `preserve`。需要后续修改插值时选 `editable`，该模式在高速运动上可能只删少量键。两者均不改变全局反烘焙偏好。

```python
import CascadeurTools as ct

# 仅适用于已逐帧烘焙的后空翻样例副本。Box 为独立道具。
ids = [r["layer_id"] for r in ct.Keyframe.list_keys(summary=True) if r["name"] != "Box"]
args = dict(layer_ids=ids, first=0, last=123, mode="preserve")
plan = ct.Unbaking.reduce(**args)
print(plan["status"], plan["tracks"], plan["retained_layers"], plan["keep"])
# 复核选中的轨道、保护帧、预期删键区间后执行一次
# result = ct.Unbaking.reduce(**args, apply=True)
# print(result["status"], result["removed_sections"], result.get("scalar_max"))
```

| 模式 | 默认位置上限 | 默认旋转上限 | 生成的区间 |
|---|---:|---:|---|
| preserve | 0.001 场景单位 | 0.001° | FIXED，保留中间帧采样，含 LimbDirection 的轨道保持逐帧键，列在 retained_layers |
| editable | 0.05 场景单位 | 0.1° | LINEAR，按关节、控制点和标量误差拆分区间 |

传入 `position`、`rotation` 可改变上限。两种模式默认局部缩放容差 0.0001，目标轨道区间内数值标量容差 0.001。布尔值与整数要求一致。端点、标签键、离散切换及显式 `protected` 帧会保留，`max_gap` 可限制最长间隔。保护帧和区间外的变换容差逐项取指定值与 0.001 中较小的值。避免锁定轨道、循环、自定义切线、固定约束、IK/FK 切换和叠加层。使用单角色副本，场景中网格对象自身的变换必须恒定，保留锁定且验收时不得变化。此检查不测蒙皮顶点。

预览的 `predicted` 是拟合估计，保留采样时为 None。写入后核对 `layout_matched`、`removed_sections`、`scalar_max` 以及 `observed` 中整段关节世界位置、旋转、局部缩放和 Point 世界位置。绑定约束会重新求值，不能保证任意人物达到预算。`partial` 表示可能已有写入，停止后续操作，检查副本再决定是否撤销。保存重开后要单独复测。

后空翻人物副本实测 13 轨、124 帧、1,612 个键。保留采样模式保留 532 键，包括 4 条肢体方向轨道和第 18、52 帧的标签。保存重开后最大控制点误差约 0.000096，最大关节旋转误差约 0.000238°。可编辑模式保留 1,560 键，重开后相应误差约 0.040 和 0.037°。结果依赖素材，键数变化不代表文件体积变化。

若要调用原生动作，在外部使用 `Bridge.run_job("unbaking", "keys", point_tolerance=0.001)`。也可指定 `full` 或 `interpolation`。原生回执的 `max_point_error` 仅涵盖选定区间内的控制点位置。未传容差时沿用原来的完成判定，传入后超差返回 failed，原生写入不会自动回滚。原生 keys 在样例中会丢失第 18 帧标签，full 在默认阈值下控制点最大误差约 43.31。需要保留标签和全片变换验收时使用上述 `reduce`。

## 先确定要检查的动作

```python
import CascadeurTools as ct
Q, C = ct.AnimationQuality, ct.CurveOptimization

print(Q.thresholds())
motion = Q.scan(0, 20, limit=5, limits={"speed": 800, "jitter": 0.5})
print(motion["frames_over"], motion["examples"], motion["hints"])

# 局部旋转以区间首帧为基准，可传 reference=[w,x,y,z] 指定基准
pose = Q.scan(0, 20, space="local", pairs=[["hand_l", "hand_r"]],
              joints={"hand_l": {"angle": 90, "axis": [1, 0, 0], "twist": 45}})
print(pose["metrics"]["twist"])

# 只把确认落地的片段声明为接触
feet = Q.support(0, 20, floor=0, contacts=[["foot_Self0Point_l", 5, 15]],
                 grounded=[[5, 15]], limits={"slip": 0.05})
print(feet["metrics"]["slip"])
```

- `scan` 默认全关节世界位置与旋转，使用播放帧率，也支持显式 fps。纯位置控制点用 `channels=["position"]`。处理已有数据用 `Q.analyze(sample, fps=30)`，要求至少两帧，连续、升序。按数据帧计时，速度单位为场景单位每秒，角度为度。
- 速度、加速度、加加速度按逐级差分取模，报告差分结束帧。位置抖动检查相邻步方向发生逆转时的中点偏差。角速度取四元数最短弧，旋转抖动取当前朝向与两侧中间朝向的角差。快速转向、刻意停顿和镜头切换都可能触发提示。超过半圈的帧间转动无法单靠姿势样本区分方向。
- 骨长检查要求父子同时采样。世界空间取父子距离，本地空间取局部位移长度。比较同一骨骼相对首帧的绝对变化。pairs 比较指定左右骨段长度差，不要求镜像姿势。根节点移动不作为骨长异常。局部关节检查使用参考姿势偏转角和绕指定局部轴的扭转幅度，由调用者指定合理上限。与轴垂直的半圈转动无法唯一分解，会明确报错。
- `loop=True` 适用于首尾应重合的片段。检查位置、旋转和首尾相邻段的速度向量差。带根位移的片段先确定需要检查的空间。不会自动扣除根运动。
- `support` 使用世界 Y 轴为高度，水平地面由 floor 指定。复用 AutoPhysics.support 估计支撑集合和重心投影，默认接触高度容差 0.1。检查各支撑球底部相对地面的穿透深度。漂移取点位相对接触首帧的水平距离。仅在 contacts 的点和区间检查漂移与悬空，仅在 grounded 声明的区间要求至少一个支点。balance 是重心投影到支撑区域的外偏距离。多角色显式给出 center 和 references。此处无法判定动态稳定性，未处理移动斜面、鞋底网格或真实碰撞接触。
- 各项上限相等时通过。score 为各个已测类别通过比例的算术平均乘以 100。即使高分也要看 ok、failures、最差位置和异常帧。limit 控制返回样例条数，未改变计算范围。没有适用数据的类别不会计分。使用 `Q.compare(before, after)` 对比相同对象、参数、帧序、检查数的结果。worse 列出失败数或峰值上升的类别。报告评分只用于同一组检查，不能代表动作表演质量。
- 存在超限时返回 review，Workflow 会停止后续操作。需要修复时另行确认问题和操作范围，然后在副本再次验收。

## 离线规划

```python
sample = ct.Sampling.capture(first=0, last=20, channels=["position", "rotation", "scale"])
filtered = C.smooth(sample, strength=0.25, passes=2, protected=[10],
                    position=0.1, rotation=0.5, scale=0.001)
plan = C.simplify(filtered, position=0.1, rotation=0.5, protected=[10], max_gap=6)
print(plan["keep"], plan["predicted"])
```

smooth 和 simplify 也可在外部 Python 上处理 Sampling 数据。均不写场景。平滑用前后帧中值位置和最短弧球面插值的中间朝向，每轮都对照原始曲线限制总改变量。strength 为 0 至 1，passes 为 1 至 100。首尾和 protected 帧保留原样。平滑可能削弱刻意的极值，先标记接触、击打等关键帧。

减键在相邻保留帧之间逐帧估计线性向量与四元数球面插值误差。超过阈值时按最差相对误差分段，所有目标曲线共享保留帧。max_gap 限制相邻保留键的最大间隔。误差基准是传入的样本。平滑再减键的总误差应另与原始样本比较。大区间需要更多内存和主线程时间。

## 在场景副本中应用

```python
args = dict(references="hand_MainPoint_l", first=0, last=20,
            strength=0.2, protected=[9, 11], position=0.8, rotation=5)
print(C.denoise(**args))  # 预览
# 明确要写入已检查的副本时执行
# report = C.denoise(**args, apply=True)

options = dict(layer_ids=["Hand_L","Hand_R"], first=2, last=18,
               protected=[10], max_gap=6, scalar=0.001)
print(C.reduce_keys(**options))
# report = C.reduce_keys(**options, apply=True)
```

- 两项都要求明确目标，至少三帧，每帧均有键。缺键时先评估是否能在副本烘焙。保护锁定轨道、受锁控对象、循环区、标签、自定义切线、固定及切换区间。叠加层或物理预览活动时停止。连续键之间可保留 STEP，只有新产生的间隔设为 LINEAR。
- denoise 支持绑定 Point 的世界位置及无绑定 Joint 的本地 position、rotation、scale。批量传名称或 UUID 数组。写入后对照滤波目标检查实际到达偏差，位置和角度容差 0.001，缩放 0.0001。另按给定预算检查相对原姿势的实际变化。多次操作的累计影响需另外复核。
- reduce_keys 对轨道上的关节和控制点共同规划。浮点标量默认零容差，变化时保护相邻键。可用 scalar 明确指定这组标量共用的绝对误差上限。整数和布尔量要求一致。未覆盖任意插件数据类型、网格、帧间子采样和最终渲染效果。
- 每次写入使用一次宿主编辑，随后核对全片关节世界位置、世界旋转、本地缩放、Point 世界位置及所有轨道的键和 section 元数据。区间外、边界及用户保护帧附加 0.0001 的严格检查。角色绑定可能连带改变其他控制点。读回范围包括这些点。
- preview 只预测，unchanged 表示没有计划写入，matched 才表示本次读回通过。partial 时已发生或可能发生编辑。先检查 applied、layout_matched、observed、target 和 scalar_max。不要自动重发、自动撤销或继续导出。撤销后重新核对原始样本，必要时丢弃工作副本并从未修改的原件重建。重要交付在单独请求中再用 AnimationDiff 和 AnimationQuality 验收。

## 实机记录

Cascadeur 2026.2.3，官方 MCP 0.3.1。以下使用独立人物副本。

| 样例 | 实测结果 |
|---|---|
| Cascy | 第 10 帧注入 1.2 单位的手点偏移。滤波强度 0.5 引起前臂方向点移动约 1.53，超出 0.8 的预算并触发 partial。独立副本用强度 0.2，抖动峰值约 0.96。双手第 2–18 帧共 34 个键保留 14 个，另 11 条轨道键布局和元数据一致。减键后的全片关节位置及角度峰值约 0.000125 和 0.000211°。 |
| Feldsher 无绑定骨架 | 第 5 帧的脚趾扭转约 8° 降至 2°。第 2–8 帧针对脚趾和脚掌的检查通过。再对 11 帧减键，保留 6 键，72 个关节逐帧采样未检出差异。 |
| Backflip | 58 关节、124 帧。右脚支点第 80–100 帧最大水平漂移 0.129817，与 Animation.foot_slide 一致。左腿第 75–100 帧试减 5 键，授权区间内满足预算，但区间外出现约 0.0002 的姿势残差，判为 partial。撤销后仍有残差，副本已丢弃。 |

复测步骤在宿主中分次执行。先调用 tests.live_character.begin("posing") 或 begin("rig")，再用 tests.live_quality 的 prepare、filter_spike、reduce、verify，各传入同一 kind。完成后另一次请求用 tests.live_precision.park() 切回原页，最后调用 tests.live_character.finish()。遇到失败先确认现场及副本归属。
