# 检查点、续作与部分写入恢复

适合需要多次请求、允许按阶段重做的本地动画编辑。每次创建和阶段保存都会把当前活动场景另存到新文件。请在**已授权的独立场景副本**上运行，给每个任务一个全新的本地绝对目录。只打开自己建立、能信任的检查点。目录包含角色资产、动画、工具配置、文件路径和任务参数，不要提交到仓库或云端。

## 先建立可恢复的任务

在普通 Python 中运行以下示例，先启动 Cascadeur 官方脚本服务。在编辑器打开临时 Cascy 副本，确保左右手控制点可编辑，所有相关轨道已在第 0 至 3 帧逐帧打键。停止播放、后台任务、常驻 IK 和物理预览，退出叠加层。其他角色需替换引用和验收值。

```python
from pathlib import Path
from CascadeurTools import Bridge as B, Checkpoint as C, Recovery as R

root = str(Path.home() / "walk-checkpoint-01")

def host(op, **args):
    return B.run(dict(op=op, args=args), timeout=120)

hand = "hand_MainPoint_l"
stages = []
for f in range(1, 4):
    x = host("Pose.get_transform", reference=hand, frame=f)["position"][0]
    stages.append(dict(id=f"hand_{f}", steps=[
        dict(id="edit", op="Pose.translate",
             args=dict(references=[hand], frame=f, offset=[.4, 0, 0])),
        dict(id="read", op="Pose.get_transform",
             args=dict(reference=hand, frame=f),
             require=[dict(path=["position", 0], test="ge", value=x+.399),
                      dict(path=["position", 0], test="le", value=x+.401)])
    ]))

print(R.validate(stages))
print(C.create(root, stages))  # 仅预览目录和计划格式
```

核对目标和范围后再执行下面的代码。若只需要手动保存与恢复，省略 stages 即可。没有计划的初始检查点直接进入 completed。

```python
event = host("Checkpoint.create", path=root, stages=stages, apply=True)
print(C.verify(root))
print(C.inspect(root))
print(C.inspect(root, "hand_1"))
```

每次写入需要当前事件的 token。它用于发现过期请求，不是身份认证。可先手动运行一个阶段。

```python
event = host("Recovery.advance", path=root, token=event["token"])
if event["state"] == "verifying":
    event = host("Recovery.advance", path=root, token=event["token"])
print(event)
```

第二次请求独立重读，不重复相对位移。检查结果后才运行剩余阶段。

```python
if event["state"] == "ready":
    event = B.run_recovery(root, event["token"], max_requests=12, budget=180,
                           timeout=120, progress=lambda e: print(e["state"], e["completed"]))
print(event)
```

直接使用官方 MCP 时，在独立的 run_script 请求中调用对应的 `ct.Checkpoint` 或 `ct.Recovery` 方法。Bridge 的循环只在编辑器外运行。不要把多个阶段或打开与恢复放进同一个批处理。

## 换进程或连接断开

重新导入上面的三个模块，设置同一 root 并定义 host。不要重新创建任务。普通 Python 也能在编辑器关闭期间检查磁盘状态。

```python
e = C.status(root)
print(e["run"], e["seq"], e["state"], e["completed"], e["next_id"], e["work"])
print(C.history(root, limit=5))
print(C.verify(root))
```

先核对 run、计划、活动页和在途请求。history 支持 before 指定更早的事件。verify 默认检查最近已接受版本，包含事件链和场景、工具文件、采样的联合摘要。它不证明编辑器当前页面符合预期。页面仍在时另用 `host("Recovery.audit", path=root)` 对照。内容冲突会抛出异常，工具状态差异见 remaining，未公开控件见 skipped。

| state | 建议处理 |
|---|---|
| ready | 核对页面和计划后运行下一个阶段 |
| writing | 可能正在写或中途退出。先排除请求仍在执行，再从已验收版本提取新副本 |
| partial | 步骤或保存失败，阅读 error，保留异常页。先解决失败原因再提取 |
| verifying | 已保存候选结果，下一次 advance 仅验收。丢失页面或校验失败时可退回已验收版本 |
| checkout | 打开返回的工作副本，恢复工具状态，另一次 advance 确认，不运行编辑 |
| paused | 经确认后用 control 恢复 |
| cancelled | 不再调度。仍可显式提取历史版本 |
| completed | 验收完成。需要交付文件时核对工作页后另存到新路径 |

**恢复部分写入或旧版本**。以下过程保留原页，不使用撤销栈。先检查 `R.checkout(root, e["token"])` 的预览。默认取最后已验收的版本。回到特定版本时，用 history 中 ready 或 completed 事件的 seq 作为 generation，不使用帧号或阶段计数。旧版本不会被删除。选择较早版本后，后续调度从它的完成进度开始。

```python
e = R.checkout(root, e["token"], apply=True)
print(host("Recovery.open_checkout", path=root, token=e["token"]))
```

等待新页载入并空闲。若打开后没有收到回执，先查 Scene.list_scenes 中的路径，已打开就切回对应页。若首次连接只有空白页，工具也会另外建页。

```python
print(host("Recovery.restore", path=root, token=e["token"]))
# 确认可恢复的状态差异后，按需应用
print(host("Recovery.restore", path=root, token=e["token"], apply=True))
```

再发一次独立请求确认。若仍有差异，保留副本并排查，不跳过核验。

```python
e = host("Recovery.advance", path=root, token=e["token"])
print(e["state"], e["completed"], e["next_id"])
```

遇到过期 token、超时、锁冲突或校验失败就停止。先观察，不能读取最新 token 后无条件重发。若仅候选数据损坏，checkout 仍可使用已验收版本。若某一代的资源损坏，显式 verify 更早的 generation。日志链或数据库本身损坏时应从独立备份恢复。校验和不能防止恶意改写。

## 长任务的边界

- 阶段内部使用 [Workflow](Workflow.md)。同一阶段可含多个编辑和中间读取。最后一步必须独立读取并使用固定的 require 判据，不能依赖前一步的返回值。应覆盖阶段的关键结果。后续阶段可以继续修改这些对象。整段失败时从前一个可用版本重新开始。
- 支持指定帧的 Pose 编辑、七类 IK、明确轨道的关键帧与时间轴操作、复制和移动帧、循环、曲线优化、FootIK 和高级重定向。求解操作需显式 apply=True。高级重定向的 clip 和 mapping 需内嵌 JSON 对象。完整列表见 [Recovery.py](Recovery.py) 中的 _WRITE 与 _READ。格式预检不检查将来的场景状态。
- 不调度任意 Python、通用菜单、异步任务、导入导出、跨页传输或网络操作。没有通用的外部副作用回滚。需要这些操作时可先单独保存检查点，另行核对外部结果。
- `R.control(root, e["token"], "pause")` 在 ready 暂停，返回新事件。用该事件 token 和 resume 恢复。cancel 终止未来调度，保留历史。Bridge 还可设置 stop 回调、请求次数和调度时间上限。每次请求只推进一个阶段或一次确认。预算不抢占已经开始的宿主调用。回调异常也应先查磁盘。
- 操作系统文件锁覆盖写入和验收。SQLite 使用同步事务，先记录 writing，保存候选后记录 verifying，另一次验收后才切换已接受版本。进程退出后系统释放锁。工作文件被手工覆盖也不会改写库内快照。不要手动删除锁、移动目录、同步到网络盘或并发操作同一场景。
- 所有数据帧按 Transform 已绑定通道复采，比较对象身份、父级与通道、轨道及关键帧详情。位移容差 0.001 场景单位，局部旋转 0.001°，世界旋转 0.002°，缩放 0.00001。构建版本须相同。工具状态沿用 Scene.restore_workspace，不启用全局偏好恢复。外部引用、未公开数据和撤销历史不保证还原。脚本无法证明第三方插件没有副作用。
- 每一代保留完整场景和压缩采样，磁盘和检查时间随片段长度、角色数量、阶段数增长。建议按可独立验收的片段分组，避免大型项目逐帧另存。保留工作目录和独立备份，确认不再需要后再归档。

## 实测记录

Cascadeur 2026.2.3 的 Cascy 临时副本，289 对象、13 轨、13 帧。12 个阶段各将左手一个目标帧沿世界 X 移动 0.4。客户端退出后由新进程完成验收，写后保存前中断和仅写入 0.15 的异常均从最近接受版本恢复。另一次人为移动 0.02 被拒绝。初始版本回读 13 帧完整人物姿势及关键帧均通过。12 个阶段完成时目标位移最大误差约 0.0000023。重开最终文件后全通道最大位置差约 0.000290，最大世界角差约 0.001342°。

关闭全部测试人物页并重新加载模块后，从第 11 阶段提取到新页，仅运行末阶段，目标位移误差约 0.000363。第一次完整运行含故障和多个提取副本约占 123 MiB。离线测试另用子进程在未提交事务中退出。未强杀编辑器、模拟断电或测试所有写入类型。实机探针见 [live_recovery.py](tests/live_recovery.py)，仅用于专用临时人物副本。
