# VLFM 100 条 Habitat 版本对照验收报告

2026-11-29，**运行和评分验收通过**。在相同的 100 条 WiFiNav 开发任务上，Habitat-Sim 0.2.4 成功 32 条，0.3.0 成功 33 条。0.3.0 的成功率高 1 个百分点，按场景重抽样的 95% 区间为 −3.26 至 +5.36 个百分点。这批没有观察到 0.3.0 总体成功率下降。两版有 5 条任务的成败不同，正式方法对照需统一使用 0.3.0。

## 对照条件

- 保留原 20 条开发任务，另用固定种子从 10 个不重叠的官方 HM3D ObjectNav v2 `train` 场景各选 8 条。100 条来自 15 个物理场景，覆盖床、椅子、盆栽、沙发、马桶和电视六类。选样和同层资格检查在推理前完成。
- 两版共用 WiFiNav 的 VLFM 接入、冻结权重、RGB-D 配置和动作空间。相机为 640×480、79° 横向视野、0.88 m 高，深度剪裁区间为 0.5–5 m。前进 0.25 m、转向 30°、关闭贴墙滑动，每条最多 500 个动作。同一任务的两次运行使用同一张 RTX 4090 和同一套本地感知服务。 [运行配置](../../configs/benchmark/objectnav_vlfm_habitat024.json)
- 策略接收目标类别、RGB-D 和相对位姿。RSSI、目标真值与参考路线留在评估侧。两边都在超出楼层高度 ±0.28 m 时停止采集，再由同一个 Habitat 0.3.0 NavMesh 和 WiFiNav v1.1 单层评分器读取各自实际产生的位姿。发现首个不合格位姿即按此前的有效轨迹判分。合法停止要求在同层有效视点的 0.10 m 以内。

## 结果

| 任务 | 0.2.4 成功数与成功率 | 0.3.0 成功数与成功率 | 0.2.4 SPL | 0.3.0 SPL |
|---|---:|---:|---:|---:|
| 全部 100 条 | 32/100 · 32.00% | 33/100 · 33.00% | 0.13346 | 0.14155 |
| 原 20 条 | 6/20 · 30.00% | 6/20 · 30.00% | 0.11769 | 0.13695 |
| 新 80 条 | 26/80 · 32.50% | 27/80 · 33.75% | 0.13740 | 0.14270 |

30 条两版都成功，65 条两版都失败，2 条仅 0.2.4 成功，3 条仅 0.3.0 成功。原 20 条成功的是同一组 6 条。这个样本用于开发诊断，区间按 15 个场景做 10,000 次配对重抽样。两版的严格统计等效性仍未确定。

| 全量任务终止和轨迹指标 | 0.2.4 | 0.3.0 |
|---|---:|---:|
| STOP 位置不合格 | 47 | 56 |
| 单层规则拒绝 | 12 | 5 |
| 用完 500 步 | 9 | 6 |
| 平均有效轨迹长度 | 16.68 m | 16.51 m |
| 实际捕获动作数 | 14,507 | 13,658 |
| 纳入评估的动作数 | 13,992 | 13,653 |
| 实际捕获碰撞数 | 731 | 922 |

主要失败是机器人选择停车时还没有到达合法视点。旧版的 12 条单层拒绝中，4 条的机器人高度超限，7 条距最近同层导航表面横向超过 2.5 cm，1 条匹配到的导航表面高度超限。两个版本对后 8 个位置的表面查询结果逐字节一致。新版 5 条单层拒绝都是机器人高度超限。

100 对中只有 16 对的完整动作序列一致。首个不同动作之前，已有 33 对在执行相同动作序列时产生超过 0.10 m 的位置差，最大约 0.667 m。总体成功率接近时，这些轨迹差异仍会影响逐任务对照。

## 验收与产物

| 验收项 | 结果 |
|---|---|
| 样本及来源 | 100 个唯一任务，15 场景、6 类，原 20 与新 80 场景互斥 |
| 执行与数据边界 | 两版各 100 次真实闭环。配置、权重、任务来源及动作预算均已核验。200 条轨迹均无在线 RSSI 或模拟器语义标签 |
| 原始记录完整性 | 200 条均核对起点、动作与位姿数量、STOP 和碰撞，校验及输出齐全 |
| 评分独立复核 | 从原始记录独立核对全量轨迹长度、SPL、成败配对及汇总。共同评分器在独立目录重跑后，两份结果文件逐字节一致 |
| 运行故障复核 | 01:22 本地 YOLO 请求受残留锁影响，约两分钟后锁到期自动恢复。原进程继续完成，未调整配置、重启整批或弃用轨迹 |
| 环境与隔离 | 首次批次退出码为 0，86 项本机测试通过，本次感知服务退出，复查四卡各 15 MiB。961 条正式评测仍暂停，旧批次的 280 条结果已保留 |

服务器批次位于 `~/WiFiNav/runtime/diagnostics/objectnav_vlfm_20261129_version100/`，执行时间为北京时间 00:55–01:37。目录保存冻结元数据、任务清单、两版原始轨迹与日志、逐对结果、独立审计 `audit.json`、表面复核 `surface_probe_*.json` 和评分复跑 `verify/`。原推理入口保留在 `launch.sh` 与 `worker.sh`，评分入口为 `scripts/run_objectnav_sim_compare.py --batch <批次目录> --score`，在冻结提交上以 Habitat 0.3.0 执行。

| 复现标识 | 值 |
|---|---|
| 执行提交 | `893dcb214bfa5e6172bcb5e96c7a8d9590fdf58e` |
| VLFM 源码版本 | `584ed56008754fde7997d904983607def8328322` |
| 八项权重及配置校验收据 SHA-256 | `a0a45fdb33b4ffbc982a8152934e97b47561c148e0fc2dbfa84b5e71dc8525a2` |
| 对齐配置 SHA-256 | `9f3923a1aaa5c50f8c35c2dce43d4f4caf79fdab36630140b5f2440eb728e9a1` |
| 原 20 条清单 SHA-256 | `3f3034ece428556e27134aa16363b39da052e724a03b88d5757dae2219a3c7f0` |
| 新 80 条清单 SHA-256 | `f574aa3a5b6c6cbcf8491acb87246e7d9ae811888534f397fc221057f7200ab7` |
| 配对任务清单 SHA-256 | `1ac305389814a713985671305a06100da6a781006a24a8cc8ad00dd8dba74928` |
| `metadata.json` SHA-256 | `ab967fa7c576d241d620c8ec2d577f6cb8c6d94bb5f7d0d882545c392b3fc143` |
| `pairs.json` SHA-256 | `f6c6338bd14b3362d3869a6b051236dce3e084d2e9809a275dbdc0758990d327` |
| `summary.json` SHA-256 | `d37045ed86b9df22bea8bfac0dc1183a60698bb3dc240461e936015d0df4befe` |
| `audit.json` SHA-256 | `8440ef46564d3df81b033c03286535b70d4d10435c8310254960d1a72c3af62e` |

## 停车阈值与视点高度复核

为解释开发集成功率与文献 V2 复跑结果的差距，在 CPU 上重新读取两版共 200 条冻结轨迹。先逐条复现原判分，再分别对同一条轨迹检查 20 cm 阈值和临时对齐视点高度后的 10 cm 阈值。后一个探针只把原同层候选视点投影至导航网格，要求横向变化不超过 2 mm、垂直变化不超过 20 cm，且投影后仍在楼层高度带内。两次探针均保留原动作、停车位姿和整条轨迹的单层合规判定。

| 同一批轨迹的离线判分 | 0.2.4 | 0.3.0 |
|---|---:|---:|
| 原始视点，10 cm | 32/100 | 33/100 |
| 原始视点，20 cm | 60/100 | 61/100 |
| 视点高度与导航网格对齐，10 cm | 59/100 | 61/100 |

0.3.0 两种探针改变判定的是同一组 28 条任务。新通过任务原停车位姿到最近合法视点的三维直线距离中位数为 10.84 cm。找椅子任务 `ggNAcMh8JPT:9085` 的横向距离仅 1.16 cm，视点与导航网格高度相差约 10 cm，原始三维直线距离为 10.07 cm。临时对齐该视点高度后，同一个 STOP 通过原 10 cm 阈值。由此确认视点与机器人所走导航表面的高度错位明显影响本批评分。

0.3.0 在 20 cm 探针下仍有 28 条 STOP 不合格、5 条单层违规、6 条耗尽步数。原 56 条无效 STOP 中有 25 条距最近的合法同层视点至少 0.50 m，有 6 条曾经过可按原阈值成功停车的位置。现有轨迹不足以给每条失败确定是视觉误检、搜索选择还是停车控制所致。

RTNav 论文表 VI 将 VLFM 同步复跑的 V2 `val` 设置写为 20 cm，表 V 报告 64.0%。其当前发布代码的运行时覆盖为 10 cm，二者待对齐复核。我们的 61% 来自 `train` 开发样本离线复算和 WiFiNav 单层规则。两者的直接对照仍需同一任务清单和评测协议。本次留存原 33% 及全部轨迹，正式规则的修改需另行验证。 [RTNav 表 V、VI](https://arxiv.org/html/2608.26496v1#S6)

诊断目录为服务器 `runtime/diagnostics/objectnav_vlfm_20261129_stop_diagnosis/`，包含 `check_stop.py`、`details.json`、`summary.json` 和 `height_example.json`。`summary.json` SHA-256 为 `4edafec66a3572ce066e3563ecd342c2057e7f448714b2fc97b2c43e968f8054`，`details.json` 为 `8df82ba5a1f07bfda221fa5962c545d34f48452b1dcbbdf8425c7284a6089473`。输入的执行提交、策略版本与清单哈希同上。复算使用 Habitat 0.3.0，无 GPU 或模型调用。

## 官方推理与判分核对

- 原版 `python -m vlfm.run` 加载 `vlfm_objectnav_hm3d.yaml`，由 `VLFMTrainer` 将原生观测交给 `HabitatITMPolicyV2`，环境返回成功和 SPL。原版配置的任务路径是 HM3D ObjectNav V1。模型在估计的导航点距离小于 0.9 m 时可下发 STOP，评测另以 Habitat 原生 `DistanceToGoal` 到所有合法视点的三维测地距离和 10 cm 阈值判分。WiFiNav 100 条批次复用原策略、相机、离散动作和 500 步，使用自己的闭环入口和单层评价。 [VLFM 入口](https://github.com/rai-opensource/vlfm/blob/584ed56008754fde7997d904983607def8328322/vlfm/run.py#L33-L50) · [原生判分配置](https://github.com/facebookresearch/habitat-lab/blob/v0.2.4/habitat-lab/habitat/config/habitat/task/objectnav.yaml#L28-L34)
- 直接调用服务器 Habitat-Lab 0.2.4 的 `DistanceToGoal`、`HabitatSim.geodesic_distance` 和 `Success`，用已有导航网格给同一批 V2 轨迹的实际终点离线判分。0.3.0 采集的 100 条在原生 10 cm 下仍为 33/100，逐条与 WiFiNav 原评分一致。原生 20 cm 为 61/100。例子 `ggNAcMh8JPT:9085` 的原生测地距离是 10.067 cm。0.2.4 采集的一组在原生 10 cm、20 cm 下为 33/100、63/100。原生复算计入实际录到的 STOP，无法延续此前因高度超限已经截断的轨迹。
- 15 个开发场景的原始网格均由 `cell_height=0.20 m`、代理高度 1.50 m 和半径 0.10 m 烘焙。实测 0.3.0 无渲染入口在示例场景加载同样的网格。相机和代理运行参数本身不会改变现成网格。Habitat 2023 V2 挑战赛配置将 `cell_height` 设为 0.05 m、成功距离设为 0.10 m，机器人使用 Stretch。LightNav-0 的公开评测代码也记录 V2 视点的高度错位，并用 0.05 m 重建网格校齐。WiFiNav 仍需独立验收适配自身离散机器人尺寸的重建结果、起点、合法视点及单层参考路径。 [官方 V2 环境](https://github.com/facebookresearch/habitat-challenge/blob/main/configs/benchmark/nav/objectnav/objectnav_v2_hm3d_stretch_challenge.yaml) · [官方 V2 判分](https://github.com/facebookresearch/habitat-challenge/blob/main/configs/habitat/task/objectnav_v2_challenge.yaml) · [LightNav-0 评测实现](https://github.com/lightorigins/LightNav-0/blob/main/docs/EVAL_HABITAT.md#navmesh-alignment-hm3d-objectnav-v2)
- ApexNav 发布的 V2 配置明确使用 20 cm、500 步及 0–5 m 深度。RTNav 论文表 VI 写 V2 20 cm，但发布代码的 `_benchmark_env_config` 把 V1 和 V2 映射到同一个 10 cm 设置，`_apply_benchmark_overrides` 会写进 Habitat 的成功判分。本次只核验公开版本 `03848155ca5f393e3ae8ed3c54a46d2052f266ad`，论文 64.0% 所用的确切运行配置尚待复现。 [ApexNav V2 配置](https://github.com/Robotics-STAR-Lab/ApexNav/blob/main/config/habitat_eval_hm3dv2.yaml) · [RTNav 论文](https://arxiv.org/html/2608.26496v1#S6) · [RTNav 发布代码](https://github.com/generalroboticslab/RTNav/blob/03848155ca5f393e3ae8ed3c54a46d2052f266ad/envs/env_node.py#L158-L222)

服务器诊断目录为 `runtime/diagnostics/objectnav_vlfm_20261129_native_stop_audit/`，保存 `native_stop.py`、`details.json`、`summary.json` 和 `navmesh_config.json`。原生复算摘要 SHA-256 为 `e63e86bd59bb17eb4d3c538ed3fcc2453883adbb31e82d47519a1c7098e48245`。过程消耗 CPU，无模型调用。

[协议及此前 VLFM 实验](objectnav_vlfm_2026-11-28.md#100-条-habitat-版本对照)

## 垂直网格分辨率小批

2026-11-29，用官方 HM3D ObjectNav v2 `train` 的两个开发场景做 10 条配对。诊断场景 `ggNAcMh8JPT` 保留此前冻结的全部 8 条，源行 43586、8362、19368、44220、9085、25412、240、34611。对照场景 `hWDDQnSDMXb` 固定两个起始高度在两种网格上均与官方记录对齐的源行 12320、46717。选样在本轮推理前完成，按几何选对照。

在 Habitat-Sim 0.3.0 以相同场景几何重建 20 cm 和 5 cm 网格，保持水平分辨率 5 cm、机器人半径 18 cm、高度 88 cm、最大爬升 20 cm，以及其余烘焙参数一致。每条按其网格表面设置起始高度，原始朝向保留，水平偏移的预检上限为 2 mm，实际最大不足 0.001 mm。评估沿用单层检查和 10 cm STOP 阈值。视点来自未经投影的官方坐标，两种网格各自检查视点通行性和同层最短路。策略沿用冻结 VLFM 和原有 RGB-D、动作及 500 步配置，保持 NoSignal。

### 几何与固定动作结果

| 检查 | 20 cm | 5 cm |
| --- | ---: | ---: |
| 合法起点、存在经验证的精确同层最短参考 | 10/10 | 10/10 |
| 起点直接 STOP 被正确拒绝 | 10/10 | 10/10 |
| 找到可通过实际 STOP 探针的合法表面位置 | 8/10 | 10/10 |
| 官方视点在 2.5 cm 内贴合表面（按任务累计，可重复） | 2,576/9,251 | 9,189/9,246 |
| 9085 的旧停车位置按本组网格投到表面后，距最近合法视点 | 10.067 cm | 1.162 cm |

两个粗网格未找到合法表面 STOP 探针的源行 43586、19368 继续纳入闭环。单次投影探针的缺失本身不足以证明整层没有合法 STOP 点。8 个诊断起点在粗网格上被抬高约 10–15 cm；细网格的起始高度偏差小于 0.01 cm。两种网格的同层最短参考长度逐任务相差至多 1.32 cm。现有 20 cm 磁盘网格的机器人半径和高度为 10 cm 和 150 cm，以上两组均使用重建网格，比较以两组自身为准。独立再构建一次，四张网格和预检清单均逐字节一致。

在两张重建网格上 CPU 重放同一组 10 条旧动作，20 cm 和 5 cm 分别判成功 1 条和 2 条。源行 19368 的水平轨迹一致，终点到视点距离从 15.57 cm 降为 4.18 cm，是独立于策略选择的停车高度回归。4 条任务在相同动作前缀中水平位姿差超过 0.10 m，最大约 3.94 m，说明重建网格可能改变碰撞和执行路径。源行 9085 的固定旧终点投影验证只检验停止位置，两张新网格重放完整旧动作时均停在距视点超过 1 m 的位置。

### VLFM 真实闭环结果

20 次真实 RGB-D 闭环均完成，所有轨迹在无模型调用的 CPU 复算中与在线评分逐条一致。两组均在预算内显式 STOP，未出现越层退出、超预算或运行错误。

| 指标 | 20 cm | 5 cm |
| --- | ---: | ---: |
| 导航成功 | 2/10 | 9/10 |
| 不合格 STOP | 8/10 | 1/10 |
| 平均 SPL | 0.10405 | 0.45233 |
| 平均轨迹长度 | 12.69 m | 11.84 m |
| 总动作数 | 1,017 | 989 |
| 总碰撞数 | 37 | 28 |

| 场景 | 源行 | 20 cm 动作数 / 到视点距离 | 5 cm 动作数 / 到视点距离 | 判定 |
| --- | ---: | ---: | ---: | --- |
| hWDDQnSDMXb | 12320 | 31 / 4.12 cm | 31 / 4.12 cm | 两组成功 |
| hWDDQnSDMXb | 46717 | 89 / 1.45 cm | 86 / 5.49 cm | 两组成功 |
| ggNAcMh8JPT | 43586 | 142 / 6.15 m | 80 / 6.31 m | 两组失败 |
| ggNAcMh8JPT | 8362 | 59 / 5.59 m | 64 / 4.70 cm | 5 cm 成功 |
| ggNAcMh8JPT | 19368 | 91 / 15.45 cm | 114 / 1.44 cm | 5 cm 成功 |
| ggNAcMh8JPT | 44220 | 67 / 10.82 cm | 74 / 1.88 cm | 5 cm 成功 |
| ggNAcMh8JPT | 9085 | 114 / 10.83 cm | 155 / 1.82 cm | 5 cm 成功 |
| ggNAcMh8JPT | 25412 | 253 / 10.03 cm | 182 / 1.59 cm | 5 cm 成功 |
| ggNAcMh8JPT | 240 | 86 / 11.13 cm | 91 / 4.95 cm | 5 cm 成功 |
| ggNAcMh8JPT | 34611 | 85 / 11.16 cm | 112 / 2.60 cm | 5 cm 成功 |

细网格在诊断场景将 0/8 提升到 7/8，两条原先高度已对齐的对照任务均保持成功。7 条改善的实际动作序列全部发生变化。源行 19368 的固定动作重放证实了单独的高度判分效应，源行 8362 则表明粗网格闭环早停时仍离目标 5.59 m，闭环改善包含路线和观测变化。剩余失败 43586 在两张网格都离目标超过 6 m。两场景有意覆盖既知高度问题，并以这些案例作诊断，所以这里的 90% 不估计正式集成功率。若继续验证，先从独立 `train` 场景按几何冻结一小批。正式网格、10 cm STOP 和 961 条暂停状态均保持原样。

### 版本与产物

- 执行提交 `8ac59f9801239d3bb65135aefeb6e9f05c952fd6`。运行配置 `configs/benchmark/objectnav_vlfm_habitat024.json`，SHA-256 `9f3923a1aaa5c50f8c35c2dce43d4f4caf79fdab36630140b5f2440eb728e9a1`。
- VLFM revision `584ed56008754fde7997d904983607def8328322`，感知权重 receipt SHA-256 `a0a45fdb33b4ffbc982a8152934e97b47561c148e0fc2dbfa84b5e71dc8525a2`，PointNav SHA-256 `ecb6f217fad7abed04dea5db36f1a88cf1d49e58943be4d283ba3de64c2ac2c2`。
- 服务器批次 `runtime/diagnostics/objectnav_vlfm_20261129_navmesh_pilot/`。冻结输入、重建网格版本和逐任务预检在 `results/manifest.json`，SHA-256 `7d70498a3452c6b6e272f6e033ecb6b341f9d0f66fb1b5403c66dbcec09d3dec`。固定动作检查在 `results/fixed_action_probe.json`，其输入轨迹哈希逐条存档。
- [小批执行入口](../../scripts/run_objectnav_navmesh_pilot.py) 的 `preflight` 模式在新目录重建并检查网格，`capture --scene` 在已启动的本地 VLFM 服务上采集真实轨迹，`rescore` 用 CPU 对这 20 条保存的轨迹复算。服务器批次的 `launch.sh` 按项目锁启动，`launch_scripts.sha256` 保存两份启动脚本的哈希。
- 原始闭环轨迹和在线评分位于 `results/ch20/`、`results/ch05/`。CPU 验收 `results/rescore.json` 的 SHA-256 为 `05109c8c4fe959d35c3b1eced9fa0d1cef52fe1ed7f3c1b24fa5677233ebff69`。启动器写入 `exit_code=0`。
