# AdvancedRetarget 高级动画重定向

用于有普通关节的双足、四足和显式指定的自定义骨架。适合在两张独立的场景副本之间迁移动作。需要 NumPy 和 Cascadeur 内部 Python 环境。旧 Retarget 的人物片段沿用原接口，两个模块的片段格式不同。

## 从源动作到目标副本

两个角色各自保留一帧可信站姿，默认第 0 帧。整个骨架应朝向一致，左右侧清晰，脚掌自然落地。目标写入范围必须避开目标参考帧。迁移逐帧对应，先核对两边的帧率，必要时参阅[时序校准](Timing.md)。

```python
import CascadeurTools as ct
A = ct.AdvancedRetarget

# 源页
src = A.profile(reference=0)
print(src["kind"], src["roles"], src["feet"])
A.save_clip("motion.json", 0, 6, reference=0)
```

切到目标副本，另一次请求再执行。示例路径相对于宿主工作目录，实际使用建议换成独立目录下的绝对路径。两个保存函数都拒绝覆盖已有文件。

```python
# 目标页
m = A.bone_map("motion.json", reference=0)
print(m["source_kind"], m["target_kind"], m["links"])
print(m["unmapped_source"], m["unmapped_target"], m["scale"])
# 审核对应关系后保存，后续请求可直接复用路径
A.save_map("pairs.json", "motion.json", reference=0)
preview = A.transfer("motion.json", 1, mapping="pairs.json")
print(preview["distributed"], preview["supports"])
```

确认当前页、受影响区间、比例和接地修正后，只在已授权的副本写入。需要空闲场景、可写轨道和非循环区间。已有键默认受保护。预览不改场景，写入可能扩展时间轴、逐帧建立 FK 键，再提交骨骼动作。多个原生步骤没有统一回滚。

```python
r = A.transfer("motion.json", 1, mapping="pairs.json", apply=True)
if not r["ok"]:
    raise RuntimeError((r["status"], r.get("error"), r.get("position_worst"), r.get("worst")))
print(r["position_max"], r["rotation_max"], r["ground_error"], r["skin"]["max_error"])
```

在后续请求中保持相同参数、源片段和原始站姿，独立读取结果。

```python
check = A.verify("motion.json", 1, mapping="pairs.json")
print(check["ok"], check["contacts"], check["skin"]["meshes"])
```

也可以用 `capture(0, 6)` 直接传递片段字典。两页已打开时先用 `ct.Scene.list_scenes()` 核对源页序号和活动目标页，调用 `A.transfer_from_tab(source_tab, 0, 6, 1, source_options={"reference": 0})` 预览。核对后再显式设置 apply=True。该入口不切页。源页与目标页不能相同。

## 映射与骨架差异

- `kind="auto"` 根据前后爪名称判断四足，其他骨架先按双足匹配。可指定 biped、quadruped 或 custom。多角色需用 rig 指定 RigInfo 所属对象，无控制器时指定关节树根。自动规则以本机样例为基础，导入的非标准骨名需人工核准。
- `overrides` 把本角色的部位名指向唯一骨名、UUID 字符串或完整路径数组。四足的 hand_l/r 表示前爪，foot_l/r 表示后爪，另有 carpal、tarsal、front_toe、toe 和 tail1 至 tail4。自定义骨架至少指定 pelvis 及另一个部位，使用 feet 列出支撑部位。例如 `A.profile(kind="custom", overrides={"pelvis":"Base","pad":"LegTip"}, feet=["pad"])`。保存或复用映射时保持目标参数一致。
- `pairs` 的方向为 **目标部位 → 源部位**，例如 `{"pad":"foot_l"}`。未指定的同名角色自动对应，值为 None 可取消一个直接对应。跨类型必须显式提交审核后的 pairs 或 mapping。对照源和目标的完整骨骼路径，检查同侧、一对一、祖先关系。不要把数字辅助名当成跨骨架稳定身份。
- 从骨盆向下遍历整个子树。相同相对路径可匹配额外骨骼。对应部位使用站姿到动作的世界旋转增量。相同路径结构保留逐帧局部位移变化。异构目标保留自身骨长，双足手臂根据肘部弯曲平面校正扭转。额外中间关节按链内顺序进行球面插值，未直接对应的末端沿用父级增量。distributed 列出参与插值的中间关节。分叉处不猜测多个子链的共同扭转。骨骼缩放应为正、均匀且稳定。
- 自动比例取骨盆到共同支撑部位的站姿高度比中位数，没有共同支撑时使用已配对关节的最大跨度比。可显式传 scale 和朝向校正 yaw（度）。根运动可选 relative、anchored、absolute、in_place，依次表示相对站姿、相对片段首姿势、缩放后的绝对轨迹、固定水平位置。offset 是额外世界位移，接地时竖向偏移会被接地修正。

## 接地与蒙皮

默认 `ground="skin"`。把对应脚掌及其后代的总权重至少为 0.5 的顶点划为该脚的候选支撑点。按目标姿势预测实际脚底的最低高度，整体沿 Y 调整到 floor。若所有源支撑关节相对原始站姿都抬高超过 flight（默认 0.5），保留按角色比例换算的最小抬升高度。单帧修正超过 limit（默认 30）时在写入前拒绝。写后重新读取宿主网格，contacts 返回每只脚的高度。只校准最低支撑高度，不能保证每只脚同时着地或消除水平滑移。双足锁脚和斜坡可另用 [Contact 与 FootIK](Contact.md)。

没有蒙皮时设置 `ground="joints", skin=False`，按支撑关节与站姿的高度差估算。关闭接地用 `ground="none"`。使用 skin 接地时始终检查蒙皮。指定 meshes 可限制为选定网格，必须覆盖所有支撑部位。独立检查用 `A.verify_skin(1, 7)`。它在每一帧用静态顶点、权重、逆绑定矩阵、绑定形状矩阵和实际关节世界矩阵重新计算线性混合蒙皮，逐点对比 Cascadeur 求值结果。检查接近零或无效的权重、错误索引及权重和。max_motion 表示相比片段首帧的最大实际顶点移动。静态网格也可能满足数值一致性，测试动态动作时应单独检查运动幅度。

蒙皮误差衡量目标网格对实际目标骨骼的响应，不能代替关节姿势验收，也不能证明权重设计美观、没有衣物穿插或不同网格顶点一一相同。混合形状、布料及非线性变形可能不满足线性模型。长片段耗时与帧数、关节和顶点数有关。

## 验收和实测

默认位置与接地阈值为 0.05 场景单位，旋转为 0.1°，蒙皮为 0.001 场景单位，权重和偏差为 0.0001。位置和旋转比较的是目标计划与宿主实际值。length_max 比较实际骨长与计划骨长。写入还复核原有范围外的关节、控制点和键布局。partial 可能已写入，应先检查副本，避免自动重试。独立 verify 只验当前目标区间。

Cascadeur 2026.2.3，七帧短动作。裸骨架指带蒙皮但没有控制器的模型，在独立空白页通过 FBX.import_model 加载。表中为最大误差。

| 迁移 | 直接配对 | 旋转（度） | 接地 | 蒙皮 |
| --- | ---: | ---: | ---: | ---: |
| Cascy → Cascy 绑定 | 66 | 0.00820 | 0.001825 | 0.0000445 |
| Sabertooth → Sabertooth 绑定 | 72 | 0.02604 | 0.002484 | 0.0000342 |
| Cascy → UE4 裸骨架 | 51 | 0.000146 | 0.0000211 | 0.0000375 |
| Cascy → Sabertooth 裸骨架 | 20 | 0.000198 | 0.0000268 | 0.0000379 |
| Sabertooth → Cascy 裸骨架 | 20 | 0.000140 | 0.0000270 | 0.0000378 |

**绑定限制**　带控制器的目标可能在 FK 更新后重新计算肢体。Cascy → UE4 绑定的三帧抬手片段通过，七帧混合动作的最大旋转误差 0.4831°、位置误差 0.090，未达默认阈值。跨物种直接写入控制器绑定也出现超差。高精度交换优先在独立的带蒙皮裸骨架副本验收，保留原始绑定。跨物种传递仅表达已配对动作，不会自动生成自然步态。四足实验没有使用需额外许可的自动姿势功能。

复现时在空闲宿主内使用 CascadeurTools.tests.live_character.begin("cat") 或 begin("posing")。按请求分别执行 tests.live_advanced_retarget 中的 prepare、reject、run、check。用 prepare 返回的新片段路径作为 clip，目标起帧 7。进一步验证时另次执行 model、tabs.new、load、run(另一片段, 1, True)、check 和 from_tab(8)。只在测试页身份匹配时依次 tabs.back、tabs.close，再分次 live_precision.park 和 live_character.finish。原始场景、生成的 FBX 与报告不随库发布。
