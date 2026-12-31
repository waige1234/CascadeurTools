# 工作流、批量采样与动画差异验收

在 Cascadeur 中通过已有 MCP 导入 `CascadeurTools as ct`。先查看活动页和选区，写入仅用于获准的工作副本。以下脚部例子需要已确认的左脚支撑点名称和落地帧区间，请替换为场景实值。

## 修复后复测，通过后才导出

```python
import CascadeurTools as ct

def clean_and_export(points, first, last, target, mode="pin", tolerance=0.05):
    args = dict(references=points, first=first, last=last)
    steps = [
        dict(id="drift", op="Animation.foot_slide", args=args,
             output=dict(before=["max_drift"])),
        dict(id="clean", op="Animation.fix_foot",
             args=dict(args, mode=mode, tolerance=tolerance),
             when={"from":"drift", "path":["max_drift"], "test":"gt", "value":tolerance},
             require=[dict(path=["after","max_drift"], test="le", value=tolerance)]),
        dict(id="verify", op="Animation.foot_slide", args=args,
             require=[dict(path=["max_drift"], test="le", value=tolerance)],
             output=dict(after=["max_drift"])),
        dict(id="export", op="FBX.export_animation", args=dict(path=target),
             output=dict(size=["bytes"]))
    ]
    ct.Workflow.validate(steps)
    return ct.Workflow.run(steps)
```

- `pin` 只在已有键上对齐水平位置。使用 `native` 或 `keep_keys` 前先选中正确轨道。示例只检查给定接触段，导出范围为全部动画。严格项目还需检查其他区间、姿势与键布局。
- `validate` 检查全部步骤签名、前向依赖是否已定义、条件和字段路径的语法。场景、目标文件、引用的实际字段和数值由执行时检查。只运行可信计划。任何能写场景的接口仍需要相应授权。
- 每步使用唯一的 `id` 和已登记的 `op`。在 `args` 或条件值中写 `{"$ref":"base","path":["frames",0]}` 可引用前一步结果。省略路径取整份结果。路径用字符串键和非负整数下标。引用跳过的步骤会停止。
- `when` 只控制当前一步。条件不满足时跳过，不影响独立的后续步骤。要阻止后续写入请用 `require`，其全部条件都必须成立。支持 eq、ne、lt、le、gt、ge，排序仅接受有限数字。`output` 按名称选取回传字段，默认不返回大数组。
- 已知失败、`not_improved`、`partial`、未确认的派发和未知状态会停止。只有显式检查才能放行 `measured` 或 `preview`，预览本身不能证明已应用。`improved` 还需要对 after.max_drift 规定明确上限。对无状态的普通操作，务必另做读回断言。成功条件只覆盖明确核验的内容。
- 返回 `ok`、`status`、`completed`、`skipped` 和逐步摘要。失败时查 `stopped_at`、`called`、`outcome`、`failed_check` 和错误。停止不回滚。原有 `ct.batch` 仍按异常处理，不能代替效果验收。
- `ct.Workflow.save(steps, path)` 仅新建 JSON。`ct.Workflow.load(path)` 只加载和预检。保存的是步骤，不能恢复中断的进程。路径、UUID 和目标要重新核实。

## 等待异步结果

绑定、物理、布娃娃、反烘焙的 `Jobs.start` 也会静态校验类型、模式、超时和选项。绑定模板可以直接传内容，也可以指定路径，文件存在性与人物匹配只能在实际执行时确认。动态值在解析后复查。`Workflow.load` 读取 UTF-8 文件时接受 BOM，拒绝重复 JSON 键、非有限数和格式之外的顶层字段。

客户端可以用 `Bridge.run_workflow(steps, max_polls=5)` 限制本次推进次数。返回 `stopped="poll_limit"` 时，核实原场景和 `Workflow.active()` 中的编号，用 `Bridge.resume_workflow(job_id, max_polls=5)` 继续。一次推进可能让工作流转入下一个任务，始终使用最新回执中的编号。连接中断后先查状态，禁止再次启动原工作流。

需要按位置误差停止后续步骤时，在写入后调用 `Pose.check_position`，并用 `output={"distance":["distance"]}` 留下读回距离。检查失败时工作流停止，已写入的姿势仍会保留。需要等待宿主空闲后多次读回时见[队列与继续等待](README.md#队列与继续等待)。

`Workflow.validate(steps)` 会在第一步写入前校验 `Jobs.submit` 的子操作、只读观察、字段路径、稳定次数和超时。观察条件可用 `changed=True`，或 `equals` 加可选的非负数值容差。不能将 `changed` 和容差一起使用。操作与观察都使用活动场景，请不要传入 `scene`。通过 `$ref` 获取的值在解析后再次校验，届时若失败，先前已完成的步骤不会回滚。

```python
# 仅在已预先选好一个绑定人物和连续动画区间、物理预览关闭的副本上运行
steps = [
    dict(id="before", op="Sampling.capture"),
    dict(id="solve", op="Jobs.start", args=dict(kind="physics", mode="keys"),
         require=[dict(path=["layout_unchanged"], test="eq", value=True),
                  dict(path=["changed_samples"], test="gt", value=0)],
         output=dict(count=["changed_samples"], scope=["collision_scope"])),
    dict(id="check", op="AnimationDiff.check",
         args=dict(sample={"$ref":"before"}, position=2, rotation=45),
         output=dict(peak=["metrics","rotation","max"], frames=["frames_over"]))
]
report = ct.Workflow.run(steps)
```

这里的阈值用于演示停止，需按镜头和单位制定。使用 `Jobs.start` 处理 rig、physics、ragdoll、unbaking。FBX 导入可用 `Jobs.submit` 包装导入步骤并等待真实变化。例如在专属空白页导入带有多帧动画和骨骼的文件时，可用以下步骤。

```python
def import_step(path):
    return dict(id="load", op="Jobs.submit", args=dict(
        op="FBX.import_scene", args=dict(path=path),
        checks=[dict(op="Skeleton.joints", args=dict(limit=1), path=["total"], changed=True),
                dict(op="Timeline.info", path=["frame_count"], changed=True)],
        stable=2, timeout=120), output=dict(observed=["observed"]))
```

- 返回 pending 后，在**下一次** MCP 请求调用 `ct.Workflow.advance(job_id)`。每次只轮询一次，当前任务完成后才推进后续步骤。外部 Python 可直接使用 `ct.Bridge.run_workflow(steps)` 自动处理。禁止在宿主内循环等待。
- 同时只保留一个待续流程。保持同一活动页，等待时不要并发编辑、切页或重载。超时、断线先查 `Workflow.active()`、`Jobs.active()`、`Jobs.history()` 和现场，避免重发。`Workflow.abandon(job_id)` 放弃后续步骤，已交付的原生工作仍可能继续。单独检查任务和结果。
- 打开、关闭、切页、撤销、原生菜单等在独立请求中处理。工作流不接受任意 Python 表达式。异步等待的中间数据只在本次宿主进程中保留。

## 采样与误差

```python
base = ct.Sampling.capture(channels=["position", "rotation", "scale"])
first = next(iter(base["tracks"]))
frames = [base["frames"][0]]
old = ct.Sampling.select(base, [first], frames)
new = ct.Sampling.resample(base, [first], frames)
part = ct.AnimationDiff.compare(old, new)
again = ct.AnimationDiff.check(base, [first], frames, limit=3)
whole = ct.AnimationDiff.check(base, position=0.001, rotation=0.01, scale=0.0001)
```

- 默认读取所有 Joint 的本地位置和旋转。可指定 UUID、唯一名称、闭区间 first / last / step 或离散 frames。默认范围来自真实数据长度。global 使用世界位置与旋转，缩放始终是本地值。缺少所需通道会停止。只有位置的控制点请用 `space="global", channels=["position"]`。
- 采样不移动播放头。每次重新解析数据通道，在该次读取内复用存储模式。select 从已有数据提取副本，resample 只重读请求范围。全关节基线整体验收会重新枚举关节。子集检查不推断其他帧，`full_baseline` 仅指原基线范围。未自动发现所有脏帧。
- 要求来源提示、数据长度、帧序、通道、对象 ID、父级、绑定及静态模式一致。来源依据文件路径和页序号生成，只作防误用提示。重新打开、另存或换页后重建基线。比较使用相同帧索引，不重采样，不检查关键帧插值、网格或蒙皮。
- 位置与缩放用向量欧氏距离，旋转用归一化四元数最短角度，单位为度。默认各阈值 0.0001，等于上限通过。samples 统计对象与帧的组合数，failures 统计超限通道次数。每通道报告最大值、均方根和最差样本。limit 限制每通道示例及超限帧列表长度，总数始终按全部输入计算。
- 大片段用工作流传递结果，按需拆段。内存随采样量增长，长时间单次读取会占用宿主主线程。

## 2026.2.3 实测

在独立 Backflip 副本上，58 关节 × 124 帧共 7,192 个关节帧。相同的 6 关节 × 3 帧、三通道读取各做 5 次交替测试，最终一轮中位耗时为批量 0.61 ms、逐次 Pose.get_transform 4.13 ms。结果逐值一致。计时只包含宿主内读取，不含 MCP 和网络。全量基线 JSON 约 1.24 MB，三步检查的选定摘要约 429 字节，两者传递的信息量不同。

第 32 帧左手移动 1 个单位后，35 个关节、27 帧超过默认阈值。检查阻止后续时间跳转。撤销后手点恢复，部分关节仍有微小残差，严格检查保留超限报告。重新从原样例复制的基线逐值一致。Only keys 求解在地面交互范围完成，5,790 个点帧变化、1,010 个键布局不变，随后变化量超过测试上限，流程停止。

Cascy 左脚五点的 keep_keys 操作返回未改善，未生成目标文件。pin 修复后漂移从 1.200491 降至 0.009429，复查通过后生成 FBX。独立空白页导入读到 66 关节、21 帧，重复采样 1,386 个关节帧匹配。此检查只验证导入后重复读取的一致性。

[实机回归入口](tests/live_workflow.py)仅用于独立样例。各调用之间让编辑器处理事件。用 live_character.begin("motion") 开始，再依次调用 baseline、restored、edit、inspect_edit、undo_edit 和 after_undo。结束先用 live_precision.park 切回原页，随后用 live_character.finish 关闭测试副本。失败时先检查现场。
