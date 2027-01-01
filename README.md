# CascadeurTools

**用一行 Python 调用 Cascadeur，或把一组操作交给官方 MCP 一次执行。** 面向动画师、技术美术和使用 Codex 等编程助手的人。适合检查角色、批量编辑关键帧、保存与还原姿势、求解 IK、迁移动作，以及在 Unreal Editor 中预览动画。

[快速开始](#快速开始) · [MCP 与 Python](#在-mcp-与-python-里使用) · [功能列表](#功能列表) · [性能与精度](#性能与精度) · [完整函数速查](CascadeurTools/QUICK_REFERENCE.md) · [进阶手册](CascadeurTools/README.md) · [MIT](LICENSE)

## 快速开始

### 1. 下载

本项目在 **Windows x64、Cascadeur 2026.2.3、内嵌 Python 3.11、官方 MCP 0.3.1** 上实测。外部命令示例使用 PowerShell 和 Python 3.12。其他构建可能有菜单、工具或参数差异。

```powershell
git clone https://github.com/waige1234/CascadeurTools.git
cd CascadeurTools
python -m CascadeurTools catalog --module Pose
python -m CascadeurTools help --query Pose.set_transforms
```

也可以[下载 main 分支 ZIP](https://github.com/waige1234/CascadeurTools/archive/refs/heads/main.zip) 并解压。打开包含本 README 和 `CascadeurTools/` 子目录的文件夹。后文所说的**仓库根目录**指的就是这里。无需把仓库复制进程序安装目录，也无需另装 MCP 服务。

```text
CascadeurTools/                 ← 从这里运行 python -m ...
├── README.md
├── LICENSE
├── AGENTS.md
└── CascadeurTools/             ← Python 包
    ├── __init__.py
    ├── Bridge.py
    ├── data/
    ├── examples/
    └── tests/
```

前两条查询离线可用。能看到函数名和参数签名，就说明 Python 找到了包。此时无需启动 Cascadeur。

查找接口时可先列出名称，选中后再用 `help` 看参数。准备执行 JSON 请求时，先用 `--validate` 离线检查结构和签名。以下两条命令都不会连接编辑器。

```powershell
python -m CascadeurTools catalog --module Pose --names-only --compact
python -m CascadeurTools --request CascadeurTools/examples/inspect_compact.json --validate
```

在 Python 中对应 `ct.catalog(module="Pose", names_only=True)` 和 `ct.validate(request)`。预检不会检查当前场景、对象是否存在、授权或实际求解结果。各项写入仍需单独验收。

### 2. 连接编辑器

1. 打开 Cascadeur，先使用空白页或作品副本。无需让助手接触原始工程。
2. 在 **Scripts → MCP → Start script server** 启动官方脚本服务。如果已经启动，直接检查健康状态。服务可执行 Python，只供可信的本机客户端使用。
3. 回到仓库根目录，运行以下只读命令。

```powershell
python -m CascadeurTools health
python -m CascadeurTools Scene.info
python -m CascadeurTools --request CascadeurTools/examples/inspect.json
```

处理长动画时，最后一条命令可以换成 `python -m CascadeurTools --request CascadeurTools/examples/inspect_compact.json --compact`。[精简示例](CascadeurTools/examples/inspect_compact.json) 读取场景、时间轴和各轨道的键数及首尾帧，省去关节列表和逐键数据。`--compact` 只省略 JSON 排版空白。

健康检查应有 `"ok": true`。第二条返回活动场景，最后一条一次读取场景概况、最多 20 个关节、时间轴和关键帧。成功时检查 `ok`、`completed` 和每项的 `result`。例如空白页可能返回以下内容。

```json
{
  "name": "untitled.casc",
  "path": "",
  "frame": 0,
  "object_count": 0,
  "selection_count": 0,
  "viewport_count": 1
}
```

默认地址为 `http://127.0.0.1:8765`。如果修改过端口，可用 `python -m CascadeurTools health --url http://127.0.0.1:8766`，其他在线命令同样加 `--url`。Bridge 直接连接本机服务，不使用系统代理，不跟随 HTTP 重定向。不要将服务端口开放到公网。

### 3. 试一次有明确结果的操作

打开包含至少 11 帧的**动画副本**，暂停播放。先确认 `frame_count` 足够。下面只移动播放头，不新增关键帧。

```powershell
python -m CascadeurTools Timeline.info
python -m CascadeurTools Timeline.set_frame --args '{"frame":10}'
python -m CascadeurTools Timeline.current_frame
```

最后应返回 `10`。帧号从 0 开始。如果终端丢失 JSON 引号，把 `{"op":"Timeline.set_frame","args":{"frame":10}}` 保存到 UTF-8 文件 `frame.json`，改用 `python -m CascadeurTools --request frame.json`。要回到原来的位置，传入最初读到的帧号。

## 在 MCP 与 Python 里使用

### 已有官方 MCP 的用户

保留原有连接。只需把仓库根目录加入 **Cascadeur 内嵌 Python** 的搜索路径。最简单的方式是在外部终端生成一条包含当前路径的表达式。

```powershell
python -m CascadeurTools Scene.info --script
```

把输出原样交给官方 `run_script` 的 `code` 参数。`--script` 本身只生成代码。编辑器进程加载后，同一进程中的后续请求只需一行。

```python
__import__("CascadeurTools").call("Timeline.info")
```

如果想手动配置，在脚本控制台或 `run_script` 里执行下面的代码。把示例路径改成你自己的解压目录，注意应当指向包的**上一级**。

```python
import sys
root = r"D:\tools\CascadeurTools"
if root not in sys.path:
    sys.path.insert(0, root)

import CascadeurTools as ct
print(ct.__file__)
print(ct.API.diagnostics())
print(ct.call("Scene.info"))
```

模块会缓存。不同的 MCP 请求之间不要依赖局部变量。仓库更新后先保存工作，暂停预览和约束，再显式调用 `ct.reload_tools()`。如果切换了安装副本，请先核对 `ct.__file__`。不要将 `resources/scripts/stubs` 加入 Python 搜索路径。

### 从外部 Python 发起批处理

在仓库根目录运行。外部使用 Bridge，真正的场景操作由编辑器执行。下面只向官方服务发送**一次**请求。

```python
from CascadeurTools import Bridge

report = Bridge.run({"batch": [
    {"op": "Scene.info"},
    {"op": "Skeleton.joints", "args": {"limit": 20}},
    {"op": "Timeline.info"},
    {"op": "Keyframe.list_keys"}
]})
for item in report["results"]:
    print(item["op"], item["ok"], item.get("result", item.get("error")))
```

批处理会先核对函数签名，再依次执行。默认遇错停止，已完成的编辑会保留。分发成功不等于异步任务完成。绑定、物理和反烘焙可用 `Jobs.start`、`Jobs.status`，或在**外部 Python** 用 `Bridge.run_job`。遇到超时，先查活动页、`Jobs.active` 和 `Jobs.history`，避免重复写入。

需要限制客户端等待次数时，可传 `max_polls`。返回 `pending` 和 `stopped="poll_limit"` 时保留原任务。单任务用 `Bridge.wait(job_id)`，多步工作流用 `Bridge.resume_workflow(job_id)` 继续。请先确认仍在原场景。详见[队列与继续等待](CascadeurTools/README.md#队列与继续等待)。

### 让工作流按结果继续

在已有动画的人物副本中运行下面的只读示例。两次采样留在宿主中，MCP 只返回步骤状态、样本数量、旋转峰值和前几个超限帧。可在两次采样间插入已核准的编辑，并按任务设置误差上限。

```python
import CascadeurTools as ct

steps = [
    {"id": "base", "op": "Sampling.capture"},
    {"id": "check", "op": "AnimationDiff.check",
     "args": {"sample": {"$ref": "base"}, "position": 0.001, "rotation": 0.01},
     "output": {"count": ["samples"], "degrees": ["metrics", "rotation", "max"],
                "frames": ["frames_over"]}}
]
print(ct.Workflow.run(steps))
```

需要自动等待物理或绑定任务时，在外部 Python 用 `ct.Bridge.run_workflow(steps)`。工作流遇到未改善、超限或核验失败会停止，已执行的修改仍会保留。详见[工作流、采样与差异验收](CascadeurTools/Workflow.md)。

### 检查动画质量与预览减键

在已打开的人物动画中，先读取帧范围再检查运动。以下代码只读，默认使用当前播放帧率。需要自定义阈值、检查接触、降噪或减键时，参阅[动画质量与曲线优化](CascadeurTools/Quality.md)。

```python
import CascadeurTools as ct

last = ct.Timeline.info()["frame_count"] - 1
if last >= 1:
    result = ct.AnimationQuality.scan(0, last, limit=5)
    print(result["score"], result["examples"], result["hints"])
if last >= 2:
    sample = ct.Sampling.capture()
    plan = ct.CurveOptimization.simplify(sample, position=0.1, rotation=0.5)
    print(len(plan["remove"]), plan["predicted"])
```

评分只描述已检查项目。减键计划按采样值估算。使用 `denoise` 和 `reduce_keys` 必须在副本上先预览，明确传入 `apply=True` 才会写入。收到 `partial` 时停止并检查现场，修改可能已生效。

### 检查脚滑并预览锁脚

在有 0–10 帧数据的双足人物副本上，先确认第 0 帧双脚在水平面站稳，驱动轨道逐帧有键。以下操作只读。移动平台、坡面、台阶、脚跟到脚尖的滚动和骨盆高度控制见[接触与足部 IK](CascadeurTools/Contact.md)。

```python
import CascadeurTools as ct

model = ct.Contact.profile(reference=0)
segments = ct.Contact.detect(model, 0, 10)
print(segments)
if segments:
    preview = ct.FootIK.solve(model, 0, 10, segments)
    print(preview["status"], preview.get("before"), preview.get("predicted"))
```

### 在交换 FBX 前检查帧率

用分数传入原始帧率，检查重采样后的实际帧数和末帧偏移。以下示例可离线运行。分数帧率导入、逐骨骼验收和导出时恢复原始时长见[动画时序与 FBX 校准](CascadeurTools/Timing.md)。

```python
import CascadeurTools as ct

plan = ct.AnimationTiming.plan(24, "24000/1001", 30)
print(plan["target"]["count"], plan["end_drift_seconds"])  # 30, 0.007375
```

### 预览双足或四足动作迁移

在源页用 `ct.AdvancedRetarget.save_clip("motion.json", 0, 6)` 保存新片段。切到目标副本后，先核对参考帧、骨骼映射和支撑点。下面的代码只读。详见[高级重定向与蒙皮验证](CascadeurTools/AdvancedRetarget.md)。

```python
import CascadeurTools as ct

A = ct.AdvancedRetarget
mapping = A.bone_map("motion.json")
print(mapping["links"], mapping["unmapped_target"])
# 在确认映射后预览，目标第 0 帧须为站姿
plan = A.transfer("motion.json", 1, mapping=mapping)
print(plan["pairs"], plan["supports"])
```

### 保存检查点与中断续作

在授权的场景副本上先预览。实际创建会另存并改变活动页路径。下面的例子只检查目录，不写文件。

```python
from pathlib import Path
import CascadeurTools as ct

root = str(Path.home() / "walk-checkpoint-01")
print(ct.Checkpoint.create(root))
```

[检查点与恢复](CascadeurTools/Recovery.md)包含可运行的阶段计划和跨进程示例。任务中断后先查 `Checkpoint.status`。若写入未完成，从最近验收通过的版本提取新副本，保留原页检查。外部客户端 `Bridge.run_recovery` 可限制请求数和调度时间。

### 连续 IK 及本机跨软件协作

**直接驱动蒙皮关节**可用 [InteractiveIK.joint_ik](CascadeurTools/InteractiveIK.md#蒙皮人物直接关节写入)。需要已烘焙、无控制器绑定的 FK 工作副本。临时 Quinn 重导入副本上，60 次独立事务在一轮中全部按时完成。12 秒斜向三维自动拖动平均换帧 30.02 fps，仍有两次换帧间隔超过 50 ms。用 `idle_probe` 测空闲间隔，用 `status()` 查看迟到、换帧和 `cadence_ok`。

**[Windows 线程调度与大窗口复测](CascadeurTools/InteractiveIK.md#可选的-windows-线程调度)**　完整 Quinn 三轨逐帧打键，2558 × 1296 前台窗口。开启可选调度后，连续两轮 900 次独立提交均通过渲染线程验收。两轮完整 120 秒自动拖动各完成 3,601 次写入，其中一轮通过渲染节奏检查，GUI 侧均有延迟。该模式仅供独立 Windows 测试宿主使用，需自行编译两个模块，会临时改变进程内 TBB 并行度和 GUI 线程调度，默认关闭。

**[大窗口渲染线程实测](CascadeurTools/InteractiveIK.md#可选的-qt-渲染线程计时)**　完整 Quinn，2558 × 1296 前台窗口。16 帧时间轴窗口、预热和可选 Qt 计时下，4 轮三轨 900 帧测试有 3 轮通过，最后两轮连续通过。3 轮完整的 120 秒自动拖动均完成 3,601 次写入，1 轮通过渲染节奏检查，GUI 侧仍有通知积压。原生计时需自行编译 [CTFrameClock](CascadeurTools/extras/CTFrameClock/clock.cpp)，默认关闭。

**[多轨长序列与大窗口](CascadeurTools/InteractiveIK.md#多轨长序列与大窗口)**　完整 Quinn 三轨各保留 902 个键，1920 × 1080 前台窗口，单点倒序写入 900 帧，一轮平均 30.034 fps，零迟到。最终两轮复测有 14 和 99 次迟到。启用临时时间轴窗口和渲染调度，120 秒自动三维拖动从 25.11 提升到 30.01 fps，仍有一次读回迟到。2558 × 1296 窗口的 900 帧平均达到 30 fps，未通过零超时检查。

**完整绑定人物的单点三维移动**可试用 [InteractiveIK.native_point](CascadeurTools/InteractiveIK.md#原生单点移动)。临时 Quinn 保留全部控制器和蒙皮，启用 `quiet_outliner=True` 暂时筛空大纲。在 980 × 682 前台窗口，单轨打键样例完成 900 次独立提交，三轨打键样例完成 120 秒连续三维自动拖动和 3,601 次独立写入。两项均有零迟到、平均换帧约 30 fps 的通过记录。另一次 120 秒复测有两次迟到，早期多轨长序列未开启时间轴窗口。见[长序列与大纲刷新](CascadeurTools/InteractiveIK.md#长序列与大纲刷新)。该实验接口逐次调整并还原相机与步长，使用宿主绑定求解。准备耗时、微调、长拖动回收停顿和自动保存冲突见实测。不能保证每个间隔都在 33.33 毫秒内。

**用 LiveIK 显式求解控制链**时，可先用 [LiveIK.driven_layers](CascadeurTools/LiveIK.md#完整绑定人物的独立事务) 查询实际驱动轨道。新建临时 Quinn 动作只给 3 条驱动轨道逐帧打键，121 次独立提交耗时 17.92 秒，全轨打键为 20.72 秒。两轮均未达到 30 fps。既有动画请保留原键。常规 Bridge 查询已去掉全局导入缓存刷新，见[停顿对照和三维拖动实测](CascadeurTools/InteractiveIK.md#完整绑定实测)。

**编辑三维目标**时，给 `InteractiveIK.drag` 传入正数 `depth_step`，可用滚轮或 Shift 加上下移动调节深度。完整角色的独立事务较慢时，可用 [轻量控制链](CascadeurTools/InteractiveIK.md#轻量控制链) 单独编辑，再预检并一次写回人物。临时 Quinn 的轻量页完成 90 次独立提交，耗时 3.019 秒，71 帧晚于计划。完整人物逐帧写入和持续拖动的视口仍无法保证稳定 30 fps。

需要连续查看动作、沿现有手部路径拖动并录制时，参见 [InteractiveIK 使用说明](CascadeurTools/InteractiveIK.md)。在已有 1–32 帧的可见临时副本中，`ct.InteractiveIK.start(1,32,cycles=5)` 会按序显示 160 帧，后续调用 `ct.InteractiveIK.status()` 查看收到的换帧通知。UE 5.8 临时关卡已验证 160 帧蒙皮与深度图同步。轨迹录制和最终提交分开进行。需要按住时就写当前帧，可用 `InteractiveIK.drag(..., apply=True)`，按 Alt + 左键沿自选平面移动。拖动会合并积压的鼠标输入。原生独立事务和高负载下的视口仍无法保证 30 fps。

需要在同一事务里按节拍写入已打键动画时，先读 [FastIK 与已有蒙皮角色](CascadeurTools/FastIK.md)。用 `ct.FastIK.stream(move, 1, 31)` 检查 31 帧的约束与轨道，确认使用临时副本后才加 `apply=True`。主界面会等待本次编辑结束。跨进程接收采用 Windows 本机共享内存，UE 端需要可选的编辑器插件。原生拖动仍用 LiveIK，按住时只读，松开后检查操纵器状态再写回。

[LiveIK 与 MotionRelay](CascadeurTools/LiveIK.md)支持预览、同帧更新目标和顺序求解。下面只读预览 Cascy 副本第 0 帧，约束会在 10 秒后自行停止。

```python
import CascadeurTools as ct

hand = dict(name="hand", kind="chain",
            args=dict(points=["arm_Box_l", "forearm_Box_l"], target=[25, 104, 0]))
print(ct.LiveIK.start(hand, 0, 0, timeout=10))
# 在后续请求中查看 ct.LiveIK.status()，提前结束用 ct.LiveIK.stop()
```

需要逐帧写入时先准备已打键的副本，使用 sequence 和显式 apply。可让 UE Control Rig 或 Blender 后台骨架发送目标，再读取实际求值姿势进行确认。该模式按完成速度推进，原生播放时只做预览。

### 从场景检查到人物操作

下列片段在编辑器内使用，适合从只读查询开始。更多可复制的例子见[使用手册](CascadeurTools/README.md)。

```python
import CascadeurTools as ct

print(ct.Scene.selection())
print(ct.Scene.objects(name="*hand*", limit=10))
print(ct.catalog(module="Pose", query="character"))
print(ct.help("Pose.restore_character"))
print(ct.Keyframe.list_keys(first=0, last=120, summary=True))
```

**预览 IK。** 在内置 Cascy 的临时副本中尝试以下代码。其他角色先用 `ct.IK.describe()` 查看自己的 Box 和 Point。多角色场景需明确绑定归属。

```python
import CascadeurTools as ct

plan = ct.IK.chain(
    points=["arm_Box_l", "forearm_Box_l"],
    target=[28, 102, 6],
    frame=0,
)
print(plan["status"], plan["planned"], plan["drivers"])
```

默认只预览。先检查目标可达性、轨道、锁定和关键帧，确定允许修改后才使用相同参数加 `apply=True`。应用后检查 `observed` 和 `max_driver_error`。若返回 `partial`，已有部分修改，应先核对或撤销。

**让编程助手使用工具库。** 可以直接提供仓库位置和以下工作要求，详见 [AGENTS.md](AGENTS.md)。

> 处理 Cascadeur 时优先使用 CascadeurTools。先读取 Scene.info 和 Timeline.info，按任务查询 catalog 或 help。对当前绑定优先用唯一 UUID。只返回需要的字段，能合并的只读查询用 batch。首次写入前说明对象、帧范围和预期效果，写入后读回结果。发生超时先检查状态，不要重发整批命令。

## 功能列表

工具库围绕官方 `run_script` 组织了 **36 个可查询模块、466 个命名接口**。通用入口支持 `ct.call("模块.函数", **参数)`、`ct.batch(...)` 和 JSON 请求。点击模块可查看对应的函数签名和简短说明。

| 模块 | 接口数 | 主要功能 | 常用入口 |
|---|---:|---|---|
| [Scene](CascadeurTools/QUICK_REFERENCE.md#scene) | 39 | 多场景、加载前内存检查、选择、相机、网格、视口、另存与工作状态恢复 | `info`、`memory_guard`、`objects`、`save_workspace`、`restore_workspace` |
| [Skeleton](CascadeurTools/QUICK_REFERENCE.md#skeleton) | 12 | 关节层级、父子关系、骨骼编号、名称和 UUID 解析 | `joints`、`hierarchy`、`resolve`、`reparent` |
| [Rigging](CascadeurTools/QUICK_REFERENCE.md#rigging) | 19 | Quick Rig 模板匹配、蒙皮参考姿势、铰链方向、道具分轨、动画验收、绑定重建 | `bind_plan`、`auto_rig`、`rebuild_rig` |
| [Controller](CascadeurTools/QUICK_REFERENCE.md#controller) | 20 | 控制器查询、轴锁、可见性、可选性、分组、运动学和点约束 | `configure`、`locks`、`kinematics`、`point_constraint` |
| [Pose](CascadeurTools/QUICK_REFERENCE.md#pose) | 19 | 局部及世界变换、控制点迭代定位与验收、批量写入、镜像、全身姿势采集、比较和恢复 | `set_transforms`、`place_point`、`check_position` |
| [Keyframe](CascadeurTools/QUICK_REFERENCE.md#keyframe) | 12 | 插键、移除、烘焙、插值、曲线切线与区段编辑 | `list_keys`、`insert`、`set_interpolation`、`graph_tangents` |
| [Timeline](CascadeurTools/QUICK_REFERENCE.md#timeline) | 24 | 帧范围、播放和循环、精确选区、轨道、文件夹及层级调整 | `info`、`set_frame`、`select_exact`、`jump_key` |
| [AutoPosing](CascadeurTools/QUICK_REFERENCE.md#autoposing) | 18 | 手柄识别、附加点、手指、逐帧锁定、自动解锁和目标求解 | `handles`、`set_locked`、`solve` |
| [AutoPhysics](CascadeurTools/QUICK_REFERENCE.md#autophysics) | 37 | 预览、物理参数、质量和惯量、弹道、质心、支撑、接触估算与应用 | `capabilities`、`settings`、`fit_ballistic`、`support` |
| [Unbaking](CascadeurTools/QUICK_REFERENCE.md#unbaking) | 5 | 反烘焙设置、原生提取和插值、保留采样或拟合可编辑区间、全片验收 | `configure`、`run`、`reduce` |
| [Animation](CascadeurTools/QUICK_REFERENCE.md#animation) | 29 | 重排帧、采样、自动补间、Tween Machine、循环、叠加层、脚滑检测与修复 | `apply_tween`、`inbetweening`、`foot_slide`、`fix_foot` |
| [InteractiveIK](CascadeurTools/QUICK_REFERENCE.md#interactiveik) | 17 | 关节 IK、三维拖动、轻量控制链、主线程诊断、姿势循环、录制、UE 渲染验收 | `native_point`、`joint_ik`、`idle_probe`、`drag`、`proxy_create`、`proxy_commit`、`record` |
| [FastIK](CascadeurTools/QUICK_REFERENCE.md#fastik) | 2 | 短事务逐帧写入，已有蒙皮角色的本机双向交换及确认计时 | `channel`、`stream` |
| [LiveIK](CascadeurTools/QUICK_REFERENCE.md#liveik) | 7 | 驱动轨道查询、播放与拖动只读预览、同帧目标更新、按顺序求解、超时停止和读回统计 | `driven_layers`、`start`、`update`、`status`、`pause`、`resume`、`stop` |
| [MotionRelay](CascadeurTools/QUICK_REFERENCE.md#motionrelay) | 7 | 本机目标与姿势交换、UE 和 Blender 坐标转换、逐帧验收及误差报告 | `create`、`submit`、`receive`、`acknowledge`、`report` |
| [Checkpoint](CascadeurTools/QUICK_REFERENCE.md#checkpoint) | 5 | 场景与工具状态快照、离线查询、事件历史、完整性校验 | `create`、`status`、`inspect`、`history`、`verify` |
| [Recovery](CascadeurTools/QUICK_REFERENCE.md#recovery) | 7 | 分阶段写入与独立验收、暂停与续作、提取历史版本、重开工作副本 | `validate`、`advance`、`control`、`checkout`、`open_checkout`、`restore`、`audit` |
| [Retarget](CascadeurTools/QUICK_REFERENCE.md#retarget) | 9 | 骨对匹配、路径映射、角色比例、根运动模式、跨场景迁移和逐帧验证 | `bone_map`、`transfer`、`transfer_from_tab`、`verify` |
| [AdvancedRetarget](CascadeurTools/QUICK_REFERENCE.md#advancedretarget) | 9 | 双足、四足与自定义骨架、异构映射、脚底接地、腾空保留、逐顶点蒙皮复核 | `profile`、`save_clip`、`bone_map`、`transfer`、`verify`、`verify_skin` |
| [FBX](CascadeurTools/QUICK_REFERENCE.md#fbx) | 21 | 场景、模型、动画、Take、GLB/glTF、FBX 分数帧率校准、代理导入和往返验收 | `import_animation`、`export_scene`、`inspect_gltf`、`import_calibrated`、`verify_import`、`restore_timing` |
| [AnimationTiming](CascadeurTools/QUICK_REFERENCE.md#animationtiming) | 4 | 有理数时钟、帧映射、重采样、跨场景双向姿势误差检查 | `clock`、`plan`、`resample`、`compare` |
| [IK](CascadeurTools/QUICK_REFERENCE.md#ik) | 11 | 两段解析与多段链、框架定向、雅可比、点附着、极点、旋转限位、框架连接 | `chain`、`jacobian`、`pole`、`connection` |
| [IKConstraints](CascadeurTools/QUICK_REFERENCE.md#ikconstraints) | 7 | 连续帧求解、常驻目标跟随、目标曲线、可选补键、暂停和导出定义 | `solve_range`、`start`、`status`、`stop` |
| [Jobs](CascadeurTools/QUICK_REFERENCE.md#jobs) | 6 | 异步任务、结果条件、超时、取消、历史和进行中任务查询 | `submit`、`start`、`status`、`history` |
| [Workflow](CascadeurTools/QUICK_REFERENCE.md#workflow) | 7 | 步骤预检、结果引用、条件执行、阈值验收、异步等待和模板 | `run`、`validate`、`advance`、`save` |
| [Sampling](CascadeurTools/QUICK_REFERENCE.md#sampling) | 4 | 多关节采样、无界面文件采样和局部复采 | `capture_file`、`capture`、`select`、`resample` |
| [AnimationDiff](CascadeurTools/QUICK_REFERENCE.md#animationdiff) | 2 | 位姿偏差、峰值、均方根、异常帧和对象定位 | `compare`、`check` |
| [AnimationQuality](CascadeurTools/QUICK_REFERENCE.md#animationquality) | 5 | 运动、旋转、骨长、循环、支撑、滑移检查与评分对比 | `scan`、`analyze`、`support`、`compare` |
| [CurveOptimization](CascadeurTools/QUICK_REFERENCE.md#curveoptimization) | 4 | 限幅降噪、四元数插值、多轨减键、保护帧和全片复核 | `smooth`、`simplify`、`denoise`、`reduce_keys` |
| [Contact](CascadeurTools/QUICK_REFERENCE.md#contact) | 5 | 双足标定、接触阶段识别、支撑面和相对滑移测量 | `profile`、`surface`、`platform`、`detect`、`measure` |
| [FootIK](CascadeurTools/QUICK_REFERENCE.md#footik) | 2 | 多帧锁脚、滚动过渡、双腿可达性与骨盆升降 | `two_leg`、`solve` |
| [Viewport](CascadeurTools/QUICK_REFERENCE.md#viewport) | 9 | 视口布局、显示组件、相机跟踪、朝向、单帧渲染和状态检查 | `layout`、`display`、`orient`、`render` |
| [Menu](CascadeurTools/QUICK_REFERENCE.md#menu) | 9 | 菜单搜索、运行条件、参数映射、专用派发和危险操作限制 | `describe`、`routes`、`perform` |
| [Actions](CascadeurTools/QUICK_REFERENCE.md#actions) | 59 | 工具栏、动作生成、轨迹、优先帧、批量改名、网格、媒体及服务操作 | `motion_tracks`、`motion_generation`、`trajectory_axis` |
| [API](CascadeurTools/QUICK_REFERENCE.md#api) | 10 | 原生符号索引、运行时成员、方法调用、调用链、动作和诊断 | `stub_index`、`members`、`pipeline`、`diagnostics` |
| [Audit](CascadeurTools/QUICK_REFERENCE.md#audit) | 4 | 菜单覆盖、原生符号可用性、交叉查询和保存审计结果 | `lookup`、`menus`、`native`、`save` |

### 配套工具

- **[Bridge](CascadeurTools/Bridge.py)** 提供本机 MCP 客户端、请求生成、批量结果检查、串行任务和逐帧导出。PNG 导出需要外部 Python 装有 Pillow，视频还需 PyAV 和可用的 libx264 编码器。
- **[Regression](CascadeurTools/Regression.py)** 提供分阶段人物回归。只在专用空白测试环境运行。先用 `python -m CascadeurTools.Regression --help` 查看用例，确认对应样例可用后再单独选择。实机测试会创建副本和报告，可能改动编辑器状态。
- **[LiveLinkPlayback](CascadeurTools/LiveLinkPlayback.py)** 提供 UE 独立缓存预览、官方源逐帧确认和本机共享内存联动。**[LiveLinkHost](CascadeurTools/LiveLinkHost.py)** 用于外部端口检查，退出操作仅限明确拥有的空白测试进程。**[LiveLinkMulticast](CascadeurTools/LiveLinkMulticast.py)** 可在已验证的 Windows 构建上暂停或恢复回环组播。退组保留 UDP 端口。[连接和清理步骤](CascadeurTools/LiveLinkPreview.md)
- **[原生索引](CascadeurTools/data/api_index.json)** 收录 29 个类型存根文件的 1,783 个符号条目。[动作索引](CascadeurTools/data/actions.json)有 597 个 ID。[菜单映射](CascadeurTools/data/menu_routes.json)单列 374 条，包含 335 条无静态排除标记的路由，以及 31 条破坏性、6 条不稳定轨迹、2 条许可限制记录。这些数字有交集，不能相加当作功能总数。运行时仍需检查活动场景、选区、工具版本及许可。

## 性能与精度

### 同一组查询，四次请求合成一次

在 Windows 上使用外部 Python 3.12、官方本机 MCP 0.3.1 和一个未保存的空白场景，读取相同的四项数据。预热一次，交替改变执行顺序，分别计时并逐项比较结果。计时包含 Python 客户端、MCP 往返和编辑器调度。

| 调用方式 | 请求数 | 第 1 轮 | 第 2 轮 | 第 3 轮 | 第 4 轮 | 中位数 |
|---|---:|---:|---:|---:|---:|---:|
| 分别调用 | 4 | 19.990 s | 17.988 s | 18.504 s | 17.007 s | 18.246 s |
| `batch` | 1 | 4.509 s | 4.997 s | 4.996 s | 3.502 s | 4.753 s |

四轮读回一致。**本次等待时间按中位数缩短约 74%，完成同一组查询约快 3.84 倍。** 这组数据受编辑器当时的空闲调度影响很大。它衡量请求合并的收益，不能推算单次求解速度、其他机器的耗时或固定的 token 节省比例。

在空白页保持场景不变，执行 `python -m CascadeurTools.examples.benchmark` 即可[复测](CascadeurTools/examples/benchmark.py)。实际工作中还可用 `limit` 和 `offset` 分页，用 `ct.help` 只读取一个签名，或用 `API.pipeline` 的 `emit=False` 让大型中间对象留在宿主内。助手只需传操作名和参数，可省去反复生成场景遍历、对象查找和事务代码。

### 动画操作的实测结果

以下为 Cascadeur 2026.2.3 上的临时样例读回。位置用场景距离单位，旋转和方向用度。RMS 为均方根误差。不同 Rig、绑定结构和目标可达性会改变结果。数值对照不评判动作的艺术效果。

| 操作 | 样本和方法 | 读回结果 |
|---|---|---|
| [单帧 IK](CascadeurTools/IK.md) | Cascy、Quinn、Rokoko、Backflip 各 9 项 | 36/36 达默认容差。驱动点最大偏差不超过 0.005574，段长最大误差低于 0.000026 |
| [常驻和连续 IK](CascadeurTools/IKConstraints.md) | 4 个样例共 28 组，84 个连续帧和 56 次常驻求解 | 最大驱动点误差 0.008537。常驻单次求解中位 75.336 ms，不含定时等待 |
| 全身姿势恢复 | Backflip 的 172 个对象、565 个通道，跨帧写入及保存重开 | 局部及世界位置最大误差低于 0.000206，旋转低于 0.00017°，局部缩放一致 |
| 脚部滑动修复 | 左脚 5 个支撑点，11 帧，向第 10 帧注入水平偏移 1.2 | 最大漂移从 1.201052 降至 native 的 0.011282 或 pin 的 0.006970。keep_keys 在该样例未改善 |
| 重定向 | Backflip → UE4 Mannequin，46 帧 × 39 对骨骼 | 根位置最大差 0.03883，旋转 RMS 0.445°，肢段方向 RMS 0.292° |
| 重定向 | Backflip → UE5 Quinn，同样 46 帧 × 39 对骨骼 | 根位置最大差 0.08855，旋转 RMS 0.896°，肢段方向 RMS 0.958° |
| 格式往返 | GLB 逐帧核对关节。FBX 的三种导入模式各核对第 32 帧的 58 个关节 | GLB 最大位置误差 0.000330，FBX 抽样最大误差 0.000156 |
| [手部位置写回](CascadeurTools/README.md#人物精确控制) | 后空翻人物，左手主点沿世界 X 移动 0.5 | 单次写入偏差约 0.00600144，单事务内 6 次更新后约 0.00000143，独立读回两次达标 |
| [带动画的 Quick Rig](CascadeurTools/Quality.md#带动画的-quick-rig) | 后空翻 GLB 副本，124 帧、45 个槽位、58 个关节、3 块蒙皮、2 个道具 | `use_bind_pose=True` 保存重开后，左前臂位置和旋转最大偏差为 0.00335、0.00781°，右前臂为 0.00263、0.00628°。蒙皮顶点最大位移约 0.00353 |
| [保留原生铰链](CascadeurTools/Quality.md#保留原生铰链) | 标准人物保留四肢铰链，重新绑定并保存重开 | 调整同帧双臂试算顺序，左前臂世界位置峰值从 0.00451 降到 0.00335，蒙皮顶点峰值从 0.00474 降到 0.00353 |
| [膝部独立旋转](CascadeurTools/Quality.md#膝部独立旋转) | 同一人物加入 16 帧左膝侧扭，另用副本启用 `free_knees="left"` | 重开后左大腿世界旋转峰值从默认铰链的 0.23237° 降至 0.00644°。改变膝部控制结构，默认关闭 |
| [肘部独立旋转](CascadeurTools/Quality.md#肘部独立旋转) | 同一人物，`use_bind_pose=True` 并将 `free_elbows` 和 `free_knees` 都设为 `"both"` | 保存重开后，蒙皮顶点最大位移从本版标准铰链的 0.00353 降到 0.00044。会改变四肢编辑自由度 |
| [反烘焙与减键](CascadeurTools/Quality.md#人物反烘焙) | 后空翻副本，13 轨共 1,612 键，逐帧检查 47 个控制点和 58 个关节 | 保留采样模式保留 532 键。可编辑线性模式删 182 键，开启 `bezier_fk=True` 后删 215 键。两者关节最大旋转偏差分别约 0.08198°、0.06464° |
| [自适应贝塞尔修复](CascadeurTools/Quality.md#自适应修复) | 位置 0.025、旋转 0.05°、标量 0.0006，开启 `repair_passes=1` 或 `4` | 一轮补回 5 键，净删 125 键。重开后旋转峰值 0.04716°，上版净删 120 键、峰值 0.04240° |
| [批量读取动作](CascadeurTools/Quality.md#批量读取磁盘动作) | `Sampling.capture_file` 在独立场景读取磁盘动作，两轮各 60 次 | 不切换标签。加载前私有提交量拟合增速分别为 +0.64、−1.02 MiB/次。未覆盖完整界面和编辑器数据 |
| [连续加载与撤销](CascadeurTools/Quality.md#连续加载与撤销) | Windows 临时人物，保留手部编辑，连续加载和关闭 60 次，启用实验性菜单回收与堆整理 | 撤销、重做与键布局检查通过。本次未复现 Qt 冲突，加载前私有提交量拟合增速 +4.22 MiB/次，末 30 次 +6.03 MiB/次，尚未稳定 |
| [复用已打开页](CascadeurTools/Quality.md#复用完整场景) | `Scene.open_file(path, reuse_open=True)` 连续访问同一活动人物页 60 次 | 保留未保存编辑，私有提交量 6,489–6,491 MiB。命中时不重新读取磁盘 |

### 可见编辑器与 PIE 彩色同步

[InteractiveIK 与 CTSkinBridge](CascadeurTools/InteractiveIK.md) 可在独立 UE 5.8.4 工程中逐帧接收已求解的姿势。临时 Quinn 在普通编辑器和 PIE 各完成 160/160 帧，两个原始材质槽均启用，独立相机读回的 160 对彩色校验值全部相同。普通窗口长测 768 帧全部确认，Cascadeur 换帧通知平均 29.99 fps，最长间隔 54.15 ms。实际可见视口另做抽查。此数据不能用来估计原生写键速度。

### UE 5.8.4 双角色预览

Quinn 和 Manny 各有 89 条轨道。对照第 0–60 帧，逐帧读取两个实际绑定角色的双前臂局部旋转，检查姿势是否跟随游标。两端用同机高精度时钟。下表中延迟从源端调用改帧前计到 UE 读回姿势后，排除起始帧。

| 模式 | 适用场景 | 实测 |
|---|---|---|
| `cached` | UE 自己播放已同步的动画，优先保证节奏 | 两轮均 61/61 帧，用时 2.004 和 2.005 秒，接近目标 30 fps |
| `native` + `paced=True` | 官方源驱动，逐帧等待 UE 姿势确认 | 三轮均 61/61 帧，2.008–2.018 秒，最长间隔 42.34 ms，延迟中位数 15.75–16.44 ms |
| `local` + `paced=True` | 两端已有相同动画，只同步帧号和确认 | 两轮均 61/61 帧，1.995–2.005 秒，最长间隔 42.37 ms，延迟中位数 5.20–6.98 ms |

**短片播放**。原生异步发送曾出现 346–362 ms 间隔。现在在 Cascadeur 调用 `play` 时加 `paced=True`，按单调时钟推进，三轮接近 30 fps。实测两人双前臂相对首帧转角最大偏差低于 0.00423°。单段最多 3 秒，期间 Cascadeur 界面会等待。默认异步路径和原生播放按钮行为保持不变，长片优先用 `cached`。

**同机姿势编辑**。新增 `listen_edits` / `send_edits`，只同步明确映射的关节。UE 准备好后，单次编辑到 UE 角色姿势确认的中位数，单人 3 根骨骼为 142.86 ms，双人 6 根为 147.92 ms。同场原生连接对照为 306.94 和 416.64 ms。含源端提交的完整调用中位数为 202.15 和 208.09 ms。双端计时不含外层 MCP 和 UE 预缓存，后续改用禁用重定向的源采样并独立验证整轨读写。仅对已对齐的临时动画副本使用，UE 会重写有变化的整条轨道，无撤销。

**端口**。从尚未启用原生服务的进程使用 `local` 和映射编辑，实测 Cascadeur 在测试前、中、后均无 UDP 绑定。原生发送器退组后仍占端口，当前构建没有已验证的安全进程内停服接口。`LiveLinkHost.audit` 按进程核实，保留 UE 自身的 6666。[示例、计时口径与清理步骤](CascadeurTools/LiveLinkPreview.md)

## 环境、测试与常见问题

| 现象 | 处理方法 |
|---|---|
| 找不到 `CascadeurTools` | 在含有 `CascadeurTools/__init__.py` 的仓库根目录运行。检查外部终端和编辑器各自的 `sys.path` 与 `ct.__file__` |
| 找不到 `csc` | 普通 Python 可查询目录或使用 Bridge。涉及场景的函数必须在 Cascadeur 内嵌 Python 执行 |
| `health` 失败 | 检查官方服务、回环地址及端口。没有脚本服务的版本可尝试在内嵌控制台直接导入 |
| 找不到模板、样例或安装文件 | 编辑器内按可执行文件定位。外部要读取安装资源时，设置 `$env:CASCADEUR_HOME = "D:\Apps\Cascadeur"`，指向含 `resources` 的实际安装目录 |
| 动作已派发但没有变化 | `dispatched` 只表示已发出。检查前提、弹窗、当前帧、轨道和 Jobs 状态。先确认是否已经写入，再决定下一步 |
| 同名骨骼或多个 Rig | 使用本次场景中的唯一 UUID、完整父链或显式 rig。重开后重新解析，避免复用旧 ID |
| 导入或导出缺少动画 | 核对格式、选区和许可。GLB 两端默认不带动画，需按素材设置 `options={"include_animation": True, "fps": 30.0}` |

外部 Python 查询和基本 Bridge 请求只需标准库。数值计算使用 NumPy。外部测试建议在虚拟环境中运行，以下命令不会启动编辑器。没有在外部配置本机 Cascadeur 时，检查安装文件的两项会跳过。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install numpy Pillow
.\.venv\Scripts\python -W error -m unittest discover -s CascadeurTools/tests -p "test_*.py"
.\.venv\Scripts\python -m compileall -q CascadeurTools
```

**使用边界**

- 首次操作用副本。打开、切换和关闭刚加载的场景应分次请求。写入前检查帧范围和锁定，操作后比较姿势、键布局和实际角色。
- 物理碰撞、导出和部分动作受 Cascadeur 版本、许可证及当前工具状态限制。地面交互与完整 Pro 碰撞分开验证。原生实验 IK 的独立效果未确认，七类通用 IK 使用本库几何求解器。
- 避免直接写入循环非活动帧、创建实验性 Relaxation 或强行执行被隔离的菜单。不要在播放时遍历 Qt 无障碍树或在内置控制台关闭当前执行脚本的场景。
- 不要执行来源不明的脚本或 JSON。正式项目请保留备份。测试历史仅公开汇总和可分发的测试代码，未随仓库提供用户场景、厂商资源、转储或原始日志。

## 许可

本项目由社区独立维护。原创代码与文档使用 [MIT 许可证](LICENSE)，允许使用、修改、分发和商用，须保留版权与许可声明。Cascadeur、Unreal Engine、各自插件、商标和样例归各权利人所有，请自行取得相应软件和许可。参考 [Cascadeur Python API](https://cascadeur.com/python-api/csc.html) 和 [动作 ID 文档](https://cascadeur.com/help/category/301)。
