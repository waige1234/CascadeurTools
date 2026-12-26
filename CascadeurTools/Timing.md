# 动画时序与 FBX 精度校准

当源文件使用 24000/1001 或 30000/1001 fps，而当前 Cascadeur 以 30 fps 采样时，可按目标选择两种流程。

- **按秒重采样**。用 AnimationTiming.resample 在新时间点估计姿势，再用 compare 对照两边所有采样时刻，检查有无丢失关键动作。结果是离线采样数据，不会修改场景。
- **逐样本交换**。用 FBX.import_calibrated 在独立空白页导入序号代理。每个原始样本占一个宿主帧。编辑时帧号与原样本一一对应，播放时长可能不同。用 restore_timing 在导出时恢复源帧率与时长。需要按秒同步、对口型或合成时，以源时钟或恢复后的文件为准。

## 1. 先算时间，再比较动作

```python
import CascadeurTools as ct

T = ct.AnimationTiming
print(T.clock("24000/1001", 24))  # 23 个间隔，时长为 23023/24000 秒
plan = T.plan(24, "24000/1001", 30, details=True)
print(plan["target"]["count"], plan["end_drift_seconds"])  # 30 帧，末点晚 0.007375 秒
print(plan["nearest_frames"])  # 每个源样本对应的最近目标帧
```

传入整数、分数字符串、正整数对或带 numerator 和 denominator 的字典。小数按字面值处理，23.976 和 24000/1001 有区别。clock 的 start 可记录非零起点。plan 从相对帧 0 开始，按末帧时间选择 floor、nearest（半帧向上）或 ceil。collisions 表示多个源样本挤入同一目标帧时减少的独立落点数。max_key_shift_seconds 是源样本到最近有效目标帧的最大时间差。

```python
# 在源场景逐帧采集，默认所有关节
ref = ct.Sampling.capture(channels=["position", "rotation", "scale"])
fps = ct.Timeline.playback()["fps"]
converted = T.resample(ref, fps, 60, end="nearest")
report = T.compare(ref, converted["sample"], fps, 60)
print(report["duration_ok"], report["at_source"]["metrics"]["rotation"])
```

- 每段取连续、按时间升序的密集数据，按各自首姿势对齐。平移与缩放用线性插值，旋转用最短弧 SLERP，超出末点时保持末姿势。没有低通滤波。稀疏关键帧请先采集实际求值结果。输出重新从帧 0 编号。
- 比较要求相同坐标系、单位、通道和一一对应的骨架。以唯一名称关联，核对采样范围内的父子关系。允许传 `mapping={"源名称":"目标名称"}` 指定更名。坐标轴或绑定姿势不同需事先转换。误差是两边离散样本之间的估计，不证明任意连续时刻或蒙皮一致。
- `mode="time"` 按秒对齐并检查时长。`at_source` 在原采样时刻检查目标插值，能发现降采样遗漏的动作。`at_observed` 在目标采样时刻检查源插值。分别返回位置、角度和所选缩放的峰值、均方根、最差帧与骨骼。`mode="index"` 按样本序号对齐并强制数量一致，允许时长不同，仍报告 duration_ok、same_rate 和 end_drift_seconds。
- 默认阈值为位置 0.001 场景单位、旋转 0.001 度、缩放 0.0001、时长 0.000001 秒。采样落点四舍五入也会造成时长偏差，请按交付要求明确阈值。

## 2. 检查文件与校准预览

```python
from pathlib import Path
F = ct.FBX
source = Path("source.fbx").resolve()
proxy = source.with_name("sample_proxy.fbx")
output = source.with_name("returned.fbx")
print(F.inspect_timing(source))
print(F.calibrate(source, proxy, 30, expected_fps="24000/1001"))
```

inspect_timing 检查二进制 FBX 的时间模式、有效 Take 时长、每秒刻度数、所有动画曲线的时间戳及键值个数。允许统一的额外末尾键，postroll 单独计数。calibrate 仅修改时间字段和曲线时间，按同一序号保留原值，改变每帧间隔。加 `apply=True` 单独生成代理文件。若使用下一步的自动导入，请保留预览状态并让导入函数生成新文件。

## 3. 导入、验收、恢复原始时间

以下各步分开调用。使用可信的原始关节数据作为 ref，至少包含每根骨骼的局部位置与旋转，建议同时包含缩放。对外部来源也可提供已经转换到同一坐标系的 Sampling 数据。没有独立基准时只能核验时钟，不能宣称动画保真。

```python
# 在已确认独立、空白、未保存的临时页执行
preview = F.import_calibrated(source, proxy)
print(preview["source"], preview["output"])
# 核准预览与路径后
receipt = F.import_calibrated(source, proxy, apply=True)
```

导入采用 set_offset=False。返回 unverified 表示等待复核。在另一次请求中核准当前页身份后再继续。跨请求请保存并显式传回 ref 和路径。使用 Workflow 时，未验收的导入会停止后续步骤。

```python
check = F.verify_import(ref, source, proxy=proxy)
print(check["grid_ok"], check["duration_ok"], check["at_source"]["metrics"])
if not check["ok"]:
    raise RuntimeError("停止导出，先检查时钟和姿势")
```

直接导入原文件时省略 proxy，检查宿主帧率和样本数都与文件相同。代理导入时检查代理与指定源文件按当前算法转换的内容逐字节一致，姿势按序号检查。此时 duration_ok 可为 False。若已授权修改动作，保留最初的验收报告，使用另行审核的目标姿势作新基准，不能只把当前结果自己与自己对比。

```python
preview = F.restore_timing(ref, source, proxy, output)
if preview["status"] == "preview":
    written = F.restore_timing(ref, source, proxy, output, apply=True)
    print(written["output"]["clock"])
```

restore_timing 先验收，再用原样本数与帧率导出。独立导出可调用 `F.export_calibrated(output, "30000/1001", expected_count=30, apply=True)`，它把当前每个数据帧作为一个样本。原生导出采用当前二进制动画设置，仅输出关节动画。导出后检查文件时序。完整往返还需另开空白副本，以 output 为新源、全新路径为代理重做导入与姿势检查。切页、导入、关闭分别请求。

## 4. 支持范围与验证记录

仅处理可信、已逐帧烘焙、单动画栈、时间原点为 0、至少两个样本的二进制 FBX。要求所有动画曲线共用等间距时间格，时间误差最多一个文件刻度，文件不超过 256 MiB。输入必须有明确的帧率与 Take 范围。拒绝 ASCII、不规则或稀疏曲线、多 Take、无法准确表示的自定义帧率和已有输出路径。校准针对采样点，无法恢复已被其他软件丢弃的姿势，也不保证曲线切线在采样点之间的效果。失败时检查新文件和临时页，工具不自动覆盖或撤销。

Cascadeur 2026.2.3，30 fps，使用临时副本在手部加入快速方向变化。下表为所有关节局部旋转的最大角差，单位为度。直接导入按源采样时刻比较，代理和往返按样本序号比较。两种比较的时间含义不同。

| 人物 | 源帧率 | 原样本数 | 直接导入帧数 | 直接导入 | 代理导入 |
| --- | --- | ---: | ---: | ---: | ---: |
| UE4 Mannequin，68 骨 | 24000/1001 | 24 | 30 | 23.8972 | 0.0000629 |
| UE4 Mannequin，68 骨 | 30000/1001 | 24 | 24 | 0.6327 | 0.0000629 |
| Cascy，66 骨 | 24000/1001 | 30 | 37 | 25.8064 | 0.0000527 |
| Cascy，66 骨 | 30000/1001 | 30 | 30 | 0.7021 | 0.0000527 |

四组均恢复源时长并重新导入，UE4 Mannequin 最大旋转误差约 0.0000681°，Cascy 约 0.0000815°。这些是 Cascadeur 内生成、写出并重新读入的样例，不能替代其他软件端的实测。压缩时间数组与旧版节点布局另有合成数据单测。

复现实测时，在空闲宿主分次运行 CascadeurTools.tests 下的 live_character.begin("posing")、live_timing.prepare(30)、live_timing.export(24)。每次新建临时页调用 live_timing.new()，下一请求 load(24, False)，再调用 verify(24, False)，分别 back() 和 close()。重复时把 False 改成 True 走代理路径，verify 后可用 restore(24)，返回并关闭后再用新页 load(24, True, True) 和 verify(24, True, True) 复核回传。回到原测试副本后先 live_precision.park()，下一请求 live_character.finish()。替换 24 为 30 可测试另一帧率。样例由本地安装提供。
