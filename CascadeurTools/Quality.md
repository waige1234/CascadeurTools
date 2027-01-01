# 动画质量与曲线优化

[接口签名](QUICK_REFERENCE.md#animationquality) · [批量采样](Workflow.md) · [实机回归入口](tests/live_quality.py)

需要 Cascadeur 中的动画副本。示例名称和区间取自测试样例，先查询本场景的 UUID、轨道、帧数和帧率。保存原始版本，确保没有播放、未完成的异步任务或常驻 IK。

## 带动画的 Quick Rig

导入带动作和蒙皮的双足人物时，先在未绑定副本中检查模板、原始动作范围和蒙皮参考姿势。关闭实验性 IK 和自动物理预览。第 0 帧可能正在倒立，原生 Quick Rig 会按这个姿势判断膝盖方向。以下路径用主蒙皮的逆绑定矩阵还原参考姿势。

```python
import CascadeurTools as ct

# 也可以传入 path 或 content，预检和正式调用要使用同一模板。
options = {}
plan = ct.Rigging.bind_plan(**options)
print(plan["matched"], plan["props"], plan["hinges_before"], plan["hinges_bind"])
print(plan["leg_calibration"])
# 在临时副本确认预检结果后，另发一次请求
# result = ct.Rigging.auto_rig(**options, use_bind_pose=True)
# print(result["status"], result.get("bind", {}).get("global", {}).get("feet"))
# print(result["bind"]["global"]["forearms"], result["bind"]["arm_corrections"])
```

- 仅用于一个连通骨架、创建图层的双足 Body 模板和完整、无反射或缩放的逆绑定矩阵。优先选能覆盖所有模板关节且链接关节数最多的网格，并列、缺失或参考姿势铰链异常时停止。不要用本选项处理四足、混合骨架或多个角色。
- 检查两侧上臂、前臂、手和大腿、小腿、足的祖先关系，允许中间骨。模板匹配率达到 100% 仍要核对左右方向。预检会检查关节和蒙皮所在轨的锁定状态，并列出同轨、无父级且无链接或仅自链接的静止道具。确认 UUID 后再执行。工具将这些道具分到新建的 Props 轨，遇到同名轨、带锁或运动的候选道具时需要先手工分轨。此模式不自动确认反向铰链警告。
- 接近伸直时，微小的腿长差会放大膝盖位置误差。`leg_calibration` 按侧列出拟校正的腿、代表帧 `frame`、近伸直帧数 `samples` 和长度修正量 `length_delta`。髋到足的距离达到两段总长的 99.99% 才参与估计。逐帧骨段长度差及修正量均须在参考总长的十万分之一和 0.001 场景单位中更小的上限内。伸缩明显、多帧校正互相冲突或修正量过小时跳过，空字典表示无校正。生成控制器时沿小腿方向平移临时参考姿势中的足及其后代，保留原动画作为验收基准，不改写蒙皮资产。已校正的膝盖另见 `bind.global.calibrated_knees` 和 `bind.local.calibrated_knees`。
- 绑定会经过多次编辑。原来的 `auto_rig()` 默认仍用原生参考姿势。传入 `use_bind_pose=True` 后，工具验收道具变换、轨道归属、时间范围以及全片关节局部和世界变换。按场景单位计的位置容差为 0.1，缩放容差 0.0001。关节旋转上限为局部 0.2°、世界 0.1°，双脚另外要求局部 0.1°、世界 0.01°。检查 `bind.ok` 和各通道峰值。超限会返回 `partial`，通过 `Jobs.start("rig", use_bind_pose=True)` 调用时对应 `failed`。遇到弹窗、异常、超时或部分完成，先检查活动副本和任务状态，勿重发。原生操作不会整组自动撤销。

**生成后的近伸直校正**　在 `use_bind_pose=True` 下，工具还会检查已生成的前臂，以及命中多帧长度校正的腿。预检返回 `arms` 和 `calibrated_legs` 的关节 ID。实际偏差要等原生绑定完成后才能测量。工具通过绑定关系定位手或脚的三个控制点，只在已打键、未锁定、非循环的轨道上尝试沿肢体方向微移这组三点。每次候选偏移以原位置为基准，上限取 0.0005 场景单位与两段总长十万分之一中的较小值。试算要求肘或膝的位置和旋转同时改善，再读回提交结果。手脚位置也会有微小变化。

查看 `bind.arm_corrections`、`bind.knee_corrections` 的 `side`、`frame`、`offset` 和 `ok`。偏移为零表示未选中改进方案。`before` 与 `observed` 分别是微调前和提交后的世界误差，依次为肘或膝位置、旋转、手或脚位置、旋转。提交后关节会重新求值，允许肘或膝相对校正前最多增加 0.001 场景单位和 0.003°，末端对原片的偏差须在 0.001 场景单位和 0.005° 内。完整动作仍须通过上述全片验收。若要保留原生生成结果，请先保留副本，不要依赖撤销历史。

在专用空白宿主执行 `python -m CascadeurTools.Regression quick_bind --fail-fast` 可复测。测试会为导入的 GLB 设定全片播放范围。日常绑定保留当前播放范围，先用 `Timeline.info()` 核对播放终点和实际帧数。下表是同一后空翻动作的独立导入副本相对绑定前的最大偏差，包含 124 帧、58 个关节，3 块蒙皮共 432,016 个顶点样本。

| 观测量 | 第 0 帧直接生成并继续处理警告 | 主蒙皮参考姿势 | 加入腿长校正 | 加入逐帧校正并重开 |
|---|---:|---:|---:|---:|
| 双脚局部旋转 | 5.0258° | 0.08872° | 0.003481° | 0.003486° |
| 双脚世界旋转 | 2.8221° | 0.00105° | 0.001012° | 0.001012° |
| 关节世界位置 | 0.47083 | 0.06361 | 0.03479 | 0.00587 |
| 蒙皮顶点位移 | 1.78278 | 0.06534 | 0.03650 | 0.00603 |

第 56 帧双臂几乎伸直。右手控制点沿肩腕连线微移约 0.000046 后，该帧右前臂位置偏差从 0.034788 降到 0.000186。左腕刚好越过可达范围时，额外利用整段刚性骨长中位数估计回缩量。对已出现单精度舍入偏差的腕部，试算会考虑三个坐标沿肩腕方向的分辨率。第 41 帧左前臂位置偏差降到 0.00162，第 56 帧为 0.00207。

保存重开后，全片左前臂位置与旋转峰值从上一版的 0.01353 和 0.03158° 降到 0.00451 和 0.01028°。右前臂峰值为 0.00587 和 0.01358°。左右手位置峰值分别为 0.000108 和 0.000157。另一个连续改变 5 帧大腿与小腿旋转的副本中，左膝位置峰值从 0.02734 降到 0.00779。多帧校正只在所有候选帧长度误差同向时采用，并限制到各帧长度误差都不扩大的范围。长度检查不保证角度通过，尤其要检查含膝关节侧向扭转的片段。

第 51 帧左腿接近伸直，临时参考长度修正约 −0.000243，左膝世界位置最大偏差从 0.06360 降到 0.002716。右腿未校正。两块道具进入 Props，人物网格进入 Torso。回归脚本在生成后和重开后都要求双膝世界位置偏差不超过 0.01、旋转不超过 0.02°，双脚局部和世界旋转偏差均不超过 0.01°。这些阈值仅适用于本样例。顶点位移由回归脚本额外测量，日常绑定只检查对象与关节。独立的 `AdvancedRetarget.verify_skin` 核对当前蒙皮与权重计算是否吻合，不能代替前后姿势对比。

另用第 45–60 帧持续改变大腿姿态、沿原有膝关节方向屈伸的副本测试 `Jobs.start("rig", use_bind_pose=True)`。16 帧均进入长度校正，任务通过通用验收。重开后左膝位置峰值 0.01289、左前臂 0.01107，均高于上表样例。默认铰链在相同区间给左小腿加入额外侧向扭转时，大腿世界旋转峰值仍达 0.2324°，超出 0.1° 预算。工具报告 `partial`，任务报告 `failed`。遇到这类动作请检查膝关节局部旋转和绑定自由度，保留输入副本。

### 膝部独立旋转

先保留未绑定的副本。只在源动作确实有侧向旋转、希望保留这种旋转时选择 `free_knees="left"`、`"right"` 或 `"both"`。默认 `"hinge"` 保留原生铰链。独立旋转要求 `use_bind_pose=True`，同样支持 `Jobs.start("rig", ...)`。

```python
result = ct.Rigging.auto_rig(path=template, use_bind_pose=True, free_knees="left")
print(result["status"], result.get("bind", {}).get("free_knees"))
```

此选项改变绑定结构，膝部后续编辑不再限于单轴屈伸。生成前按 `bind_plan` 中的 `knees` 定位原型，要求大腿和小腿各有独立、近乎重合的辅助点，将大腿辅助点沿原方向延伸 12%。两点分离后由当前版本原生绑定器生成独立旋转控制，跳过该侧的铰链微调。`bind.free_knees` 给出生成前实测间距，单位为场景单位。若模板不匹配或比例过小，可能停在绑定模式，检查副本后再处理。请另行验收后续自动姿势和物理效果。

对同一段左膝侧扭动作，通过任务接口选择左侧后保存重开，左大腿世界旋转峰值降至 0.00644°，左小腿世界位置和旋转峰值为 0.000075 和 0.00046°，蒙皮顶点峰值 0.00462。另在两侧同时加入扭转，选择 `both`，重开后左右小腿世界旋转峰值分别为 0.00046°、0.00039°，蒙皮峰值 0.00463。独立膝部模式遇到几乎共线的肘部，必要时会额外提交最多 8 次候选微调及一次回写，按提交后误差选取，增加撤销步数。双侧测试用 `python -m CascadeurTools.Regression quick_twist --fail-fast`。

### 肘部独立旋转

`free_elbows` 可独立指定 `"hinge"`、`"left"`、`"right"`、`"both"`，要求与膝部相同。为避免改变原来的单轴编辑手感，默认仍保留铰链。若要尽可能保留接近伸直时的原动作，可在全新副本中试用以下配置。

```python
result = ct.Rigging.auto_rig(path=template, use_bind_pose=True,
                             free_knees="both", free_elbows="both")
print(result["status"], result.get("bind", {}).get("free_elbows"))
```

独立肘部会分开上臂和前臂的辅助点，跳过该侧手腕的近伸直补偿。先确认返回 `completed`，再另存并重开。只放开右膝的扭转测试中，铰链前臂的位置峰值保存前为 0.00449，重开后第 56 帧升至 0.01897。再次微调后重开仍有 0.01091。需要高精度时，先在新副本上比较双肘独立的结果。

标准后空翻人物开放双肘和双膝后，保存重开的蒙皮顶点最大位移为 0.00044，保留全部铰链的对照为 0.00603。另在右膝侧扭副本中仅开放右膝和双肘，两个前臂的位置峰值分别为 0.00009、0.00018，蒙皮顶点峰值为 0.00285。用 `python -m CascadeurTools.Regression quick_independent quick_right --fail-fast` 复测。

在四肢独立的副本中，自动姿势能把右脚移到距离目标约 0.00494 的位置，同时骨盆位移约 12.55。自动物理 Only keys 在第 25–42 帧改变 841 个控制点样本，区间外位移为零，键布局不变。这仅验证了样例上的可用性，其他身体部位的运动仍需检查。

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
| editable | 0.05 场景单位 | 0.1° | 默认 LINEAR，可选混合 BEZIER |

`editable` 的 `layer_plans` 按轨道 UUID 列出 `space`、`keep`、`remove` 和 `predicted`。顶层 `keep` 为所有目标轨都保留的帧，`remove` 为至少一轨删键的帧，实际计划总数看 `planned_sections`。

- 手指等无 Point 的关节轨按局部变换拟合，局部位置预算为上限的四分之一。按父子顺序复合各关节的旋转，并根据骨段长度估算下游位置偏差，预算为上限的 85%，上游同步删键的帧收紧到 50%。
- 肘和膝的方向轨只在对应手或脚通过几何检查的完整区间内尝试额外删键。联动手指时要求选中完整的下游 FK 分支。只选部分轨道时，可能比全选时保留更多键。
- 共享 IK 的控制轨优先同步拟合。头部、足部等末端轨在满足依赖条件时可独立减键。两段 IK 还要检查端点可达性、弯曲角变化和上游关键帧边界。对局部关节及可独立拟合的轨道，用动态规划比较最多跨 16 帧的候选段，并保留原拟合中可用的更长区间。
- 含 LimbDirection 的轨道若所有采样关节和控制点相对区间首帧的位移都不超过 0.01 场景单位，会列入 `retained_layers`，保留原键并参与验收。这样可避免近静止时方向点在端点被重新求解。目标轨上的 Locator 和 Transform 也须保持静止，写后按零变换偏差验收。

传入 `position`、`rotation` 可改变上限。两种模式默认局部缩放容差 0.0001，目标轨道区间内数值标量容差 0.001。布尔值与整数要求一致。端点、标签键、离散切换及显式 `protected` 帧会保留，`max_gap` 可限制最长间隔。保护帧和区间外的变换容差逐项取指定值与 0.001 中较小的值。避免锁定轨道、循环、自定义切线、固定约束、IK/FK 切换和叠加层。使用单角色副本，场景中网格对象自身的变换必须恒定，保留锁定且验收时不得变化。此检查不测蒙皮顶点。

在高速动作中，可以分别预览线性拟合和可选的混合贝塞尔拟合。下面沿用前文的 `ids`，两次预览都不改动场景。

```python
args = dict(layer_ids=ids, first=0, last=123, mode="editable")
linear = ct.Unbaking.reduce(**args)
mixed = ct.Unbaking.reduce(**args, bezier_fk=True)
print(linear["planned_sections"], mixed["planned_sections"], mixed["bezier_sections"])
# 在副本上核实计划后再执行一次
# result = ct.Unbaking.reduce(**args, bezier_fk=True, apply=True)
```

`bezier_fk=True` 会检查相邻四个样本和曲率变化。平滑的局部关节轨内部通常尝试 2–4 帧区间。曲率逐渐降低时，允许逐步延长到 5 或 6 帧，对上游变化保留分段锚点，重新检查与线性尾段的衔接，边缘保留较密的切线锚点。算法比较长短片段的净减键数，避开保护帧、标签和上游删键帧，同时为指尖等下游位置误差留出余量。指定 `max_gap` 时先保留躯干共同区间，再细分超长间距。逐轨的 `bezier_starts` 列出原生贝塞尔区间的起点，`bezier_sections` 为此类区间总数，不能直接当作额外删键数。未选中贝塞尔区间的轨道仍使用线性插值。

完整选择人物关节和控制点，包含局部 FK、联动轨和铰链且无保留控制轨时，若未限制间距或 `max_gap >= 6`，混合模式还会尝试联动轨上的两帧区间。它对全身采样检查三次估计误差和线性中点误差，保留相邻键，并尝试在平滑的末端轨及手腕与肘部共同区间改用贝塞尔。若必须保持控制轨为线性，请关闭 `bezier_fk`。

预览的 `predicted` 是拟合估计，保留采样时为 None。`prediction_scope="linear_only"` 时只估计线性部分。原生贝塞尔切线会随邻键重新求值。写入后核对 `layout_matched`、`removed_sections`、`scalar_max` 以及 `observed` 中整段关节世界位置、旋转、局部缩放和 Point 世界位置。不能保证任意人物达到预算。`partial` 表示可能已有写入，停止后续操作，检查副本。需要退回线性拟合时请从原始副本开始。保存重开后要单独复测。

在专用空白宿主执行 `python -m CascadeurTools.Regression fidelity bezier_gaps --fail-fast`。后空翻人物副本共 13 轨、124 帧、1,612 个键。回归依次打开独立副本检查三种设置。保留采样模式保留 532 键，包括 4 条肢体方向轨道和第 18、52 帧的标签。

| 重开后的统计 | 保留采样 | 可编辑线性 | 可编辑加混合贝塞尔 |
|---|---:|---:|---:|
| 删除键数 | 1,080 | 182 | 215 |
| 剩余键数 | 532 | 1,430 | 1,397 |
| 控制点最大位置偏差 | 0.000096 | 0.04711 | 0.03669 |
| 关节最大世界位置偏差 | 0.000137 | 0.04733 | 0.03773 |
| 关节最大世界旋转偏差 | 0.000239° | 0.08198° | 0.06464° |
| 蒙皮顶点最大位移 | 0.000250 | 0.04935 | 0.03940 |
| 标量最大偏差 | 0.000025 | 0.000910 | 0.000910 |

相同上限下，上一版混合模式删 203 键，重开后关节旋转峰值为 0.07241°，关节位置和顶点峰值为 0.03918 和 0.04045。本版使用 57 段贝塞尔，净删约 13.34%，删除数增加 12，关节旋转峰值降低约 10.7%。键数按每轨独立计算。另将 `max_gap` 设为 6，保持已满足间距要求的手脚和方向轨对齐，重开后删 211 键，旋转峰值约 0.06464°。间距 2、4 的上次回归分别删 152、186 键，旋转峰值约 0.09557°、0.08191°。间距更短也可能改变切线，不能据此推断误差更小。

重开回归对比了 432,016 个蒙皮顶点样本和 1,560 条标量通道。日常调用 `reduce` 不保存或重开文件。宿主在超过自身内存阈值时可能自动清空撤销历史，大批测试请使用独占空白宿主。

## 连续加载与撤销

Windows 下 `ct.Scene.memory_guard()` 只读当前进程的驻留量和私有提交量。默认驻留预算 6,000 MiB，工具另设私有提交预算 12,288 MiB，各预留 1,536 MiB。参数仅影响这次判断，不会读写宿主设置。对内存上限不同的机器或更大的文件，先用适合的 `limit_mib` 和 `reserve_mib` 单独预检。

```python
state = ct.Scene.memory_guard()
if state["ready"] is False:
    state = ct.Scene.memory_guard(apply=True)
print(state)
```

`Scene.open_file` 和工具库的“文件 → 打开”路径会自动执行默认检查，将结果放在 `memory`。任一预算达到触发线，或通过工具库关页并返回空闲后再次加载，工具先在空闲时回收 Python 和 Qt 脚本对象，再请求 Windows [整理当前进程堆](https://learn.microsoft.com/en-us/windows/win32/api/heapapi/nf-heapapi-heapsetinformation)。只有驻留量仍然超线才修剪当前进程工作集。可用 `Scene.open_file(path, private_limit_mib=...)` 单独调整私有预算。若余量依旧不足则在加载前报错。非 Windows 返回 `unsupported`，自动加载沿用原流程。单次加载后请等待宿主空闲，再另发请求关闭该副本。

观察 `after.resident_mib` 和 `after.private_mib`。Windows [工作集修剪](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-emptyworkingset) 后常用页会重新驻留，[私有提交量](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex) 可能保持不变，下一次操作也可能变慢。该检查无法覆盖手动打开或单个场景的突发峰值，不能恢复宿主已丢弃的历史。请保留磁盘副本。

可选的 `menus=True` 针对 Windows、应用内部版本 2026.2.0.16863 和 Qt 6.5.3。反复激活标签页后，命令、脚本和时间轴菜单下可能累积已离开当前模型的子菜单。只在专用宿主、菜单关闭、任务结束后使用，先保存副本。此实验功能依赖内部界面结构，默认关闭。它核对 [menuAt](https://doc.qt.io/qt-6/qml-qtquick-controls-menu.html#menuAt-method) 返回的当前实例、Qt 父级、所有权、标题和子项数，每个列表每次最多解除 256 个旧对象的父级引用。剩余引用和实际回收时间由宿主管理，不直接销毁对象。

```python
print(ct.Scene.memory_guard(menus=True)["menus"])  # 只读
# 核对后按需调用
print(ct.Scene.memory_guard(menus=True, apply=True)["menus"])
# 等待宿主空闲，另发一次请求
print(ct.Scene.memory_guard(compact=True, apply=True)["after"])
```

在独占空白宿主执行 `python -m CascadeurTools.Regression history --fail-fast`，用手部位移作标记，连续加载和关闭 6 个临时副本后检验撤销、重做与原键布局。另一次 12 次加载测试跨约 142 秒，临时调低工具触发线两次，撤销位置误差为 0，重做约 0.00000143，日志中未见清空历史。没有故意越过宿主的清理上限。

同一宿主另做两轮各 16 次的对照。保留一个已编辑手部的 124 帧人物，反复新建空页、加载另一副本、等空闲、关闭并切回原人物。第一轮使用默认预算与关页后回收。第二轮测试时只处理命令、脚本两个菜单。先处理已有菜单积压，再在每次创建空页前额外执行一次 `ct.Scene.memory_guard(menus=True, compact=True, apply=True)`。两轮都在加载前的 `open_file` 报告中读取 `memory.after.private_mib`，用 16 个样本对加载序号做一元线性拟合。

| 实测 | 默认 | 额外回收 |
|---|---:|---:|
| 前四次均值（MiB） | 8,977.50 | 8,134.75 |
| 后四次均值（MiB） | 9,490.25 | 8,247.25 |
| 拟合增速（MiB/次） | 42.87 | 9.50 |
| 手部撤销 / 重做误差 | 0 / 0.00000143 | 0 / 0.00000143 |

两个起点的缓存状态不同，还存在分页和异步释放。第二轮观测到的增速低约 78%，仍有增长。两次都保留了原键布局，日志中没有清空历史的提示。此对照不能证明长期运行时内存恒定，也不能单独归因于某个回收步骤。

第三轮把时间轴的样式子菜单纳入同一检查。空白宿主中清理了 372 个旧样式实例，仍保留 1 个活动实例。随后用相同方法连续加载 12 次，加载前私有提交量为 6,694–6,784 MiB，前后四次均值为 6,731.5 和 6,720 MiB，本轮未观察到持续上升。手部编辑、撤销、重做和键布局检查均通过。

用专用空白宿主显式运行 `python -m CascadeurTools.Regression memory_soak --fail-fast` 可复测 60 轮，默认套件跳过此实验。每轮在独立标签加载同一份 124 帧人物副本，保留另一份已编辑人物，检查手部位置、内存预算及菜单回收，最后验证撤销、重做和键布局。测试通过表示完成并通过这些检查，不能证明内存已经稳定。

本次 60 轮累计调用约 834 秒。加载前驻留量为 2,058–2,312 MiB，私有提交量为 6,697–7,077 MiB，前后各十轮均值为 6,761.4 和 7,044.1 MiB，拟合增速为每次 5.45 MiB。刚打开后观察到的最高私有提交量为 8,235 MiB。未发现清空撤销历史的日志。长测仍有增长，不宜据短测外推。另将 Windows 内存计数器类型改为复用，连续读取 5,000 次未新增缓存类型；这项单测不能解释全部加载增量。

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
