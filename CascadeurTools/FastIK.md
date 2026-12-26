# 按节拍写入 IK 与已有蒙皮角色预览

[FastIK](FastIK.py) 在一个短事务里按绝对时钟逐帧求解、修改驱动点、运行 Cascadeur 原生更新并读回。支持 [七种约束](IKConstraints.md)。一次只写当前待处理帧，无需预先生成动作。适合短段采集和检查。**宿主主线程在事务期间被占用**，无法同时操作鼠标、取消或逐帧刷新视口。要交互拖动或长时间播放请用 [LiveIK](LiveIK.md)。

## 本地使用

在临时 Quinn 副本的全部相关轨道上先逐帧打键。保存[检查点](Recovery.md)，退出播放、叠加层、物理预览、实验 IK 和其他常驻任务。下例使用第 1 至 31 帧，第 0 帧保留为参考姿势。

```python
import CascadeurTools as ct

move = dict(kind="chain", name="hand",
            args=dict(points=["upperarm_Box_l", "lowerarm_Box_l"]),
            curves=dict(target={1:[24,101,8], 31:[26,103,8]}))
print(ct.FastIK.stream(move, 1, 31))
# 仅在已获授权的副本内执行下一行
report = ct.FastIK.stream(move, 1, 31, apply=True)
print(report)
```

- fps 可取 1 至 60。每次不超过 3 秒的动画且不超过 120 帧。预检会逐帧验证初始目标和已有键，实际写入时重新读取、求解并检查。跨进程时未来目标要到对应帧才可验收。默认预检不消费接收端会话。
- 核对 state 为 completed、accepted 等于请求总数、keys_preserved 为真、outside 无越界、misses 为 0。misses 统计已确认帧超出对应时间槽的次数。partial、超时或断线可能留下已修改的帧，先检查 last_written、inspect_frame、接收端及原场景。不能自动重发或假定回滚。
- measured_fps 和 interval_ms 从首次到末次原生写入读回计算。deadline_ms 包含时间槽内等待、写入与可选的确认。ack_ms 从准备写共享内存到收到对端确认，不含本地关节采集。edit_ms 包含整个事务，不含预检和提交后核对。各自的 p95 为升序第 95 百分位。单帧没有帧间隔。
- 区间外检查沿用 LiveIK。post_commit_peak 是已确认姿势与最终关节读回之间的位置差（厘米）或角差（度）的最大数值，两种误差都须在 0.001 内。可另用 `ct.AdvancedRetarget.verify_skin(1,31)` 逐顶点核对蒙皮。

## 两端协作

同一 Windows x64 登录会话、两个独立进程、相同版本的库。通道只用本地私有的新目录，目录里有骨架、参考姿势和会话信息。不要接受陌生通道。固定长度的共享内存传输世界位置与 WXYZ 四元数，单生产者，最多一帧在途。参考帧、父子关系和角色必须匹配。不要和 JSON 版 MotionRelay 混用同一个目录。

**1. 在 Cascadeur 准备**，先选好接收端。下例双向交换。仅向外发送时省去 targets，最后用 move 代替 hand。

```python
from pathlib import Path
folder = str(Path.home() / "quinn-stream-01")
names = [v["name"] for v in ct.Sampling.capture(frames=[0])["tracks"].values()]
data = ct.FastIK.channel(folder, "unreal", names, 1, 31, targets=["hand.target"])
print(folder, data["session"])
```

要连接 Blender，建议直接改用下列通道创建方式。传入同拓扑、同顶点顺序的源网格，目录会额外保存参考姿势顶点。最多支持 90,000 个顶点，单包上限 8 MiB。

```python
check = ct.AdvancedRetarget.verify_skin(0, 0)
assert check["ok"] and len(check["meshes"]) == 1
data = ct.FastIK.channel(folder, "blender", names, 1, 31, mesh=check["meshes"][0]["id"])
```

**2. 在临时接收端启动**。让独立进程的 Python 能导入 CascadeurTools。传入上一步的 folder 和 session，确认准确无误后调用。接收器同步等待，禁止在正在工作的交互编辑器里调用。

- **Unreal Engine 5.8** 将 [CTSkinBridge](extras/CTSkinBridge/CTSkinBridge.uplugin) 所在的完整插件目录复制到临时工程的 Plugins 下，启用它及 Python Editor Script Plugin，构建该工程的 Editor 目标。使用独立 Python commandlet。需要匹配 UE Mannequin 局部轴向、骨骼名和父骨的 SkeletalMesh，LOD0 的位置和权重需可由 CPU 读取。插件仅为该资产创建临时 PoseableMeshComponent，等待相关网格编译，组件不注册到关卡，不修改或保存资产。结果验证骨骼和 LOD0 骨骼蒙皮，不包含 GPU 布料、材质和形变目标。

```python
import unreal
from CascadeurTools import SkinRelay

mesh = unreal.load_asset("/Game/Characters/Mannequins/Meshes/SKM_Quinn_Simple")
def goal(f):
    return {"hand.target":[24+.09*f, 8., 101+.08*f]}

result = SkinRelay.receive(folder, session, mesh, targets=goal,
                           stride=96, timeout=120, confirm=True)
```

- **Blender** 在工厂配置的独立后台进程中使用已有蒙皮副本。建立通道时 peer 选 blender。导入带动画的 FBX，定位到对应参考姿势，在临时副本解除动作驱动并更新视图层。实测根骨映射为骨架对象，允许外层空物体，其余骨骼应同名同层级。要求均匀正缩放，无控制约束。接收端按参考姿势校准局部轴并读取求值网格。若参考顶点不符，只对直接以骨架为父对象且无动作、无约束的临时网格试用单位父逆矩阵。每个参考顶点误差均在 0.01 厘米内才接受，结束时恢复原父逆矩阵和骨架变换。若网格带有非单位父逆矩阵且未提供对应顶点，接收器会拒绝。把 mesh 和 arm 分别设为已匹配的网格和骨架对象。下例为单向通道。

```python
from CascadeurTools import SkinRelay
result = SkinRelay.receive(folder, session, mesh, armature=arm,
                           stride=96, timeout=120, confirm=True)
```

**3. 等待 ready.json 后在 Cascadeur 调用**。目标回调接收当前数据帧号，返回对应软件的世界坐标，UE 用厘米，Blender 用米。只允许初始化为显式向量的 target、guide 或 direction。每一帧最多等待目标和确认各 200 毫秒。对端超时时换新目录和会话。

```python
hand = dict(kind="chain", name="hand",
            args=dict(points=["upperarm_Box_l","lowerarm_Box_l"],target=[24,101,8]))
print(ct.FastIK.stream(hand, 1, 31, channel=folder, session=data["session"], apply=True))
```

**4. 核对接收端 result 和目录中的 result.json**。每帧读回全部骨骼，位置差须不超过 0.01 厘米，角差不超过 0.01°。stride 指每隔多少个顶点采一个，设为 1 可全采，耗时相应增加。samples 中的 skin_step_cm 为采样顶点对上一帧的最大位移，首帧对接收端初始姿势。动作应当变化时要检查后续帧确实有位移。静止帧允许为零。接收端先确认临时求值，发送端提交后再独立核对。两端结果齐全才算成功。

## 交互拖动

LiveIK 的 preview 和 follow 都能在原生操纵器拖动期间只读求解。follow 检测到松开后等待约 35 毫秒，检查宿主并按最新输入写当前帧。原生操纵器拒绝进入编辑时退回等待空闲。参见[连续预览与新计时](InteractiveIK.md)。快速再次按下会废弃前一次的空闲通知。先选择合适目标，固定目标会把拖动的点带回目标位置。不要在拖动时同时发起 FastIK。可用 [临时副本测试探针](tests/live_fast.py) 复测，坐标必须按实际可见操纵轴重新确认。

## 实测范围

Cascadeur 2026.2.3，临时 Quinn，89 关节，13 条已打键轨道，手臂链约束，目标 30 fps。UE 5.8.4 和 Blender 5.1.2 分别逐帧提供同一路径的手部目标。每行是一次测试，负载和初始姿势不同。

| 路径 | 确认帧 | 事务内 fps | 最长写入间隔 | 确认均值 / P95 / 最慢 | 整个事务 |
|---|---:|---:|---:|---:|---:|
| 本地 | 90/90 | 30.01 | 40.92 ms | 无跨进程传输 | 3116 ms |
| UE 双向 | 31/31 | 30.02 | 35.05 ms | 2.55 / 2.87 / 3.79 ms | 1109 ms |
| Blender 双向 | 31/31 | 29.98 | 34.24 ms | 3.80 / 4.28 / 7.87 ms | 1120 ms |

三次均无帧超过各自的截止时间，键布局和区间外检查通过。相邻完成时间仍有波动。以上不代表视口持续刷新率、长时间稳定性或逐帧独立提交速度。原 JSON 路径和原生 Live Link 不使用该时钟。

- 本地 90 帧独立验证 3,927,780 个蒙皮顶点样本，最大误差 0.000051 厘米以内。
- UE 使用现有 SKM_Quinn_Simple 资产的临时组件。每帧读回全部骨骼和 480 个 LOD0 采样顶点。后续各帧最大顶点位移均超过 0.135 厘米。UE 渲染顶点与源拓扑不同，未逐顶点对齐。
- Blender 在同源 FBX 发现父逆矩阵导致模型多旋转了 90°。修正后每帧抽样 455 点，测试时另存全部求值顶点，跨进程对比 31 × 43,642 个位置，最大误差 0.000232 厘米以内。
- Qt 测试事件在可见的 Cascadeur 原生手部移动轴持续按住并移动。preview 取得 26 次拖动采样、0 次写入。follow 在 36 次移动中取得 36 个不同位置，按住时 0 次写入，空闲后 1 次，最长求解与写回 87.26 ms。未测真人硬件输入或显示延迟。
