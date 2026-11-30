# WiFiNav benchmark v1.1 单层闭环验收

2026-11-28。v1.1 是正式任务清单的执行和评分版本。正式数据仍来自已经独立验收的 HM3D ObjectNav v2 `val`，共 36 个场景、74 层、961 条任务。清单 SHA256 为 `96a7946a41d5183873125d9defc13a2b7124355827ab59fb2f52e2b6f69c5383`。验收入口按清单的哈希检验场景产物、原始分片与场景资源。原始数据的定位与规则见[全量制作验收](objectnav_val_small_2026-11-26.md#2026-11-28-全量验收)。

## 执行与评分协议

| 项目 | v1.1 |
|---|---|
| 初始条件 | 官方任务分片的起点、朝向及类别。用场景和源行号匹配官方记录 |
| 动作预算 | 最多 200 个动作。前进 0.25 m，左右转各 30°，STOP 结束 |
| 单层条件 | 检查 Habitat 实际解析出的每个动作后位姿及其导航表面，高度落在起始楼层冻结的 ±0.28 m 带内。离开时立即终止，记录实际越界动作。评分保留越界前的轨迹前缀 |
| 成功 | 同层导航后发出 STOP，距离同层任意官方合法视点的可通行距离小于 0.10 m。提前 STOP、越层、步数耗尽均计失败 |
| SPL | 优先用经过楼层验证的最短参考距离。无法证实精确值时使用可验证区间。失败的上下界均为 0，成功且区间影响 SPL 时报告上下界 |
| 无线 | 两组轨迹都使用原多墙 RSSI 模型、1.875 cm 采样及原阈值评估已执行前缀。报告弱区累计距离、最长严重弱区、累计信号缺口和缺测。路径变短或失败前缀的低暴露须结合导航结果解释 |

SPL 的参考针对当前目标类别的所有同层官方视点。若 Habitat 到其最近视点的原始最短路线通过同层表面检查，使用该距离。其他任务中，原始最短距离提供下界，v1 已验证的同层见证路线提供上界。在行进距离固定时，SPL 随参考距离单调增加，因此该范围可直接映射成 SPL 区间。界限未重合的任务保留在正式集。原报告中的蓝线用于同终点的离线选路对照。

执行检查以 Habitat 实际消解碰撞和滑动后的位姿为准。首轮曾把两帧位姿连成直线，再用离线规划的线段核验，误判了一次同层贴墙滑动。实际位姿高度偏差仅 0.003 m，线段穿过墙角，离可通行面约 0.070 m。规划参考仍使用原线段核验。

### 通信达标成功率

通信达标成功要求在合法位置 STOP，并且实际执行轨迹上低于 −75 dBm 的最长连续路段小于或等于配置上限。使用已计算的 `longest_outage_m`，与导航 SR、SPL 并列。任务失败时联合判定为失败。导航成功但信号缺测时联合判定为未知，汇总保留该任务和未知计数，达标率留空。信号齐全时，以全部任务数为分母。

在 `run_objectnav_eval.py` 的闭环评测或 `score_objectnav_trace.py --navigation` 的离线信号评分中，可传入 `--max-continuous-severe-m` 计算该指标。闭环评测把实际长度上限和信号阈值写入 `metadata.json`。省略此参数适用于复现既有批次。早期回放使用 1 m 演示值。正式口径及后续复算见下节。

以执行提交 `43f52dd` 对 VLFM 已保存的 20 条真实开发轨迹做 CPU 信号回放。使用原开发审阅的每层 `AP-01`，保持 RSSI 采样间距 1.875 cm，保留全部合法前缀和失败。20 条信号评分均有效，导航仍成功 6 条。1 m 演示上限下成功 4 条，另外两条导航成功轨迹的最长严重弱区分别约为 1.68 和 3.29 m。

| 允许连续严重弱信号长度（m） | 0 | 0.5 | 1 | 2 | 4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 通信达标成功（共 20 条） | 2 | 3 | 4 | 5 | 6 |

原合法 STOP、提前停车、越层三条导航回归的结果与摘要逐字节一致。本机 84 项测试通过。服务器 `runtime/diagnostics/objectnav_communication_success_20261128/` 保存 `replay.py`、`metadata.json`、`results.json` 与 `summary.json`。复算可把 `replay.py` 复制到同级的新目录后运行。源轨迹是 `runtime/diagnostics/objectnav_vlfm_20261128_hab030_train20/`，策略版本 `584ed56008754fde7997d904983607def8328322`，`train` 清单 SHA-256 为 `3f3034ece428556e27134aa16363b39da052e724a03b88d5757dae2219a3c7f0`。评分摘要 SHA-256 为 `85c4fa1813c1f5cce123c041e1fcaa36dc85bf4c9fabe4595b2771fa424883b8`。正式 961 条未用于选择长度上限。


### 主指标与双门槛开发复算

2026-11-30 确定主指标为通信达标成功率。首版要求导航成功，且实际轨迹中 RSSI 严格低于 −75 dBm 的最长连续路段不超过 2 m，闭环或离线评分传 `--max-continuous-severe-m 2`。候选补充口径在这两个条件上再要求连续低于 −65 dBm 最长 5 m，低于 −75 dBm 的部分也计入其所在的低于 −65 dBm 连续路段。原 −67 dBm 仍用于弱区统计与参考路线。

| 48 条冻结开发轨迹的计分口径 | 成功条数 |
| --- | ---: |
| 导航成功 | 32 |
| 导航成功且低于 −75 dBm 最长不超过 2 m | 27 |
| 再要求低于 −65 dBm 最长不超过 5 m | 27 |
| 对照，第二档改用低于 −67 dBm 最长不超过 5 m | 27 |

这 27 条里，低于 −65 dBm 的最长连续路段最大为 3.71 m。第二档在该开发批次未新增筛除，保留为补充诊断候选。使用 [5 cm 中批](objectnav_vlfm_navmesh5_medium_2026-11-29.md#版本与产物) 六个 train 场景、AP-01 和 1.875 cm 采样，同一批 RSSI 样本计算三个阈值。原 −75 dBm 轨迹指标逐条与已归档结果一致。服务器 `runtime/diagnostics/objectnav_communication_limits_20261130_verified/` 中有 CPU 复算脚本 `replay.py`、日志及 `results.json`。执行提交 `5d4634fa18f72d0664e19e4a20d2f3a10874cc51`，模型 revision `584ed56008754fde7997d904983607def8328322`，清单 SHA-256 `f574aa3a5b6c6cbcf8491acb87246e7d9ae811888534f397fc221057f7200ab7`，结果 SHA-256 `d766af66cbeeecaa2ec713f74bb529a471e96bbc97ded301cee9fd6b7e7c55ea`。初次草稿计入了清单内无本批任务的空场景，修正后复跑核验为六个场景，48 条逐条来源和达标计数一致。

明确 2 m 后，使用已冻结的 957 条轨迹及原 RSSI 路段补算 VLFM NoSignal 的正式主指标，得到 **439 / 957（45.87%）**，通信分数缺测 0。正式集只应用已确定的主指标。[正式基线复算](objectnav_vlfm_val957_2026-11-29.md#通信达标主指标补算)


### 长度门槛调研与开发对照

Cisco 的无线语音覆盖指南以 −67 dBm 和 25 dB 信噪比为参考，面向部分 Zebra 设备的设计指南用 −65 dBm 和同样的信噪比。ICRA 2015 的室内移动机器人实测在其多 AP 环境中以 −70 dBm 作为一种切换策略的触发值。将这几档用于 WiFiNav 时，−67 dBm 对应现有弱区统计，−65 dBm 可用于更严的覆盖对照。以上值与设备、场景和业务要求有关。[Cisco 无线勘测指南](https://www.cisco.com/c/en/us/support/docs/wireless/5500-series-wireless-controllers/116057-site-survey-guidelines-wlan-00.html) · [Cisco Zebra 语音部署指南](https://www.cisco.com/c/en/us/products/collateral/wireless/voice-deploy-optimi-infra-dg.html) · [Wang 等，ICRA 2015](https://www.cs.cmu.edu/~mmv/papers/15icra-WangEtAl.pdf)

Zhang 与 Zhang 在 IEEE ICC 2019 的研究将最长连续低质量时段作为轨迹约束，依据的是其蜂窝应用所需信噪比与允许的中断时间。WiFiNav 用距离度量模拟弱区暴露，真实业务的允许中断时间可结合机器人速度换算为空间距离，停车等待时仍需单独计时。2 m 和 3 m 属于当前仿真评测设定。[Zhang 与 Zhang，ICC 2019](https://arxiv.org/abs/1901.04286)

按上节同一份 48 条轨迹逐条比较已归档的连续弱区长度。若只用 −75 dBm，长度上限为 1 / 2 / 3 m 时分别达标 24 / 27 / 29 条。固定主指标的 2 m 后，叠加第二档的结果如下。

| 第二档上限 | 低于 −67 dBm | 低于 −65 dBm |
| --- | ---: | ---: |
| 3 m | 25/48 | 24/48 |
| 4 m | 27/48 | 27/48 |
| 5 m | 27/48 | 27/48 |

建议保留 −75 dBm / 2 m 为主指标。若需要一个额外的二元判分，优先考虑沿用 −67 dBm 并采用 3 m 作为开发候选，该档与现有覆盖边界一致，在这批轨迹上额外筛出来自两个场景的两条任务。−65 dBm / 3 m 作为更严格的对照会额外筛出三条。第二档的建议基于这 6 个开发场景的 VLFM 轨迹，仍需在不同策略和独立开发场景上验证，正式口径使用已定的 2 m。

首版最终采用单档判分。导航成功且连续低于 −75 dBm 的最长路段不超过 2 m，计为通信达标成功。低于 −67 dBm 的累计路长作为辅助指标。上表保留为开发对照。

## 基线与信息边界

工程基线使用第一人称深度、当前画面中目标类别的语义掩膜、相对起点的位置与朝向。语义来自仿真真值，能力边界要随结果披露。机器人依据画面找目标，自行探索和 STOP。完整对象位置、评估视点、地图和 AP 位置留在评测端。这个基线使用 96 × 128 传感器和离散动作，其分数对应本协议。

两组使用同一基线和动作预算。NoSignal 的在线 RSSI 字段为空，ObservedRSSI 每步最多收到当前位姿所在冻结网格的一个模拟 RSSI，缺测原样保留。策略只在探索时使用以前到过的格点的观测。两组的事后通信评分使用同一多墙射线模型。没有模型请求或训练。Habitat 的图像渲染使用一张 GPU，射线与参考距离验收使用 CPU。

首轮语义接入暴露了两项工程问题。HM3D 的任务类别和物体的原始语义类别名字存在映射，例如盆栽包含 `decorative plant`。基线采用固定的类别名映射，给策略的仍只是当前画面的像素掩膜。HM3D 的语义 GLB 使用顶点颜色，在当前 Habitat 0.3.0 中启用默认的语义纹理模式会产生全零画面。禁用该模式后在同一官方起点测得 45 个不同的像素 ID。评测现在会对全场景都无有效语义帧的情况报错。早期试跑保留供追溯。[Habitat-Sim 0.3.0 的 HM3D 接入说明](https://github.com/facebookresearch/habitat-sim/blob/v0.3.0/DATASETS.md#loading-semantics-for-hm3d)

## 验收结果

正式代码执行提交 `dc882236915fbc38a2ba405e9bed644d0e5f9b07`，使用 Habitat-Sim 0.3.0，未调用模型。参考审计覆盖 36 个场景的 961 条任务，951 条最短参考距离可以直接证实，10 条需要保留区间。

| 实际 Habitat 轨迹 | 成功 | SPL | 结果 |
|---|---:|---:|---|
| `GLAQ4DNUx5U` 源行 0，同层到目标 STOP | 1 | 0.97493 | 92 个动作后的合法停车，路长 14.786 m |
| 同一任务起点即 STOP | 0 | 0 | 正确识别提前停车，路长 0 m |
| `bCPU9suPUw9` 源行 0，原 33 动作跨层序列 | 0 | 0 | 第 5 个动作被判出层，保留前 4 个合法动作。原评分在跨层 STOP 时曾给成功 1 和 SPL 0.271 |

原清单的 20 条审阅任务全部按两组真实执行，40 条均有事后通信评分。15 个场景、18 个场景楼层均来自既有固定样本。

| 20 条配对结果 | NoSignal | ObservedRSSI |
|---|---:|---:|
| 成功 | 1/20 | 2/20 |
| SPL | 0.03938 | 0.05652 |
| 平均行进（m） | 4.53 | 8.33 |
| 平均弱区累计距离（m） | 2.69 | 5.72 |
| 平均严重弱区累计距离（m） | 0.66 | 2.34 |
| 平均最长连续严重弱区（m） | 0.57 | 2.02 |
| 平均信号缺口（dB·m） | 21.73 | 62.21 |
| 步数耗尽、提前 STOP、出层 | 16、2、1 | 12、4、2 |
| 总动作、碰撞 | 3,337、172 | 3,061、293 |

10 对的动作序列不同。ObservedRSSI 有 2,535 次有效在线观测、526 次缺测。在唯一共同成功的任务 `HY1NcmCgn3n` 源行 25 上，两组轨迹一致，均走 9.60 m、经历 0.71 m 弱区。**评分修复与闭环入口通过工程验收。此次基线成功率较低，ObservedRSSI 的平均弱区暴露上升，小批没有证实通信收益。** 合适的下一个研究步骤是在开发集验收更稳定的 ObjectNav 基线，然后在固定评测集跑正式对照。

| 服务器证据 | 路径 |
|---|---|
| 当前参考距离审计 | `runtime/diagnostics/objectnav_v11_20261128_references_r3/` |
| 真实动作回归 | `runtime/diagnostics/objectnav_v11_20261128_regression_r3/` |
| 小批配对与失败轨迹 | `runtime/diagnostics/objectnav_v11_20261128_paired20_r3/` |
| 小批独立复跑 | `runtime/diagnostics/objectnav_v11_20261128_paired20_replay/` |

同一执行提交独立复跑 40 次，两批 `results.json` 和 `summary.json` 逐字节一致。配对输出的 SHA256 为 `878484bf7ba03fbda070b2b6386e2ebfa3e419175f345bd0f91fa9b3fd738926`，汇总为 `040d41727477db65bd2c117044f3400eed516710468cd2d9276ba551d5293799`。本机 75 项仓库测试通过。

## 复跑入口

进入项目根目录，准备已有的授权 HM3D v0.2 场景及官方任务包，使用已经构建和独立验收的 v1 清单。其他环境可以按[数据安装说明](../DATASETS.md#当前主线hm3d-objectnav-v2)和[构建与审计入口](objectnav_val_small_2026-11-26.md#放量状态)重建输入。Habitat 和 CPU 射线 Python 使用现有版本。非项目环境可通过 `--radio-python` 指定射线解释器，按所用安装设置 `DRJIT_LIBLLVM_PATH`。

```sh
habitat_python=/opt/anaconda3/envs/habitat0.3.0/bin/python
manifest=runtime/diagnostics/objectnav_val_full_20261128_v3_checkpoint/manifest.json
"$habitat_python" scripts/run_objectnav_eval.py --manifest "$manifest" \
  --audit-references --output runtime/diagnostics/objectnav_v11_my_references
"$habitat_python" scripts/run_objectnav_eval.py --manifest "$manifest" \
  --cross-floor-probe configs/benchmark/objectnav_v11_cross_floor_probe.json \
  --output runtime/diagnostics/objectnav_v11_my_regression
"$habitat_python" scripts/run_objectnav_eval.py --manifest "$manifest" \
  --population review20 --egl-device 0 --output runtime/diagnostics/objectnav_v11_my_paired20
```

参考距离验收预期覆盖 961 条，951 条精确、10 条区间。动作回归预期同层成功、起点 STOP 失败、历史跨层序列在第 5 个动作被拒。配对评测在清单的固定 20 条样本各执行两次，写入 `metadata.json`、`results.json`、`summary.json` 和分场景轨迹。换成 `--population all` 可覆盖 961 条。第三方 Python 策略通过 `--agent module:factory` 接入，工厂对象实现 `reset()` 和 `act(observation)`，观察字段见[基线接口](../../scripts/objectnav_sensor_baseline.py)。每次使用新输出目录，已经生成的失败记录及多组轨迹便于追溯。
