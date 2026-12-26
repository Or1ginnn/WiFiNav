# 机器人轨迹、双天线相位与 RSSI 联合定位 AP

2026-12-26，基线 `16366a0`。在 [CSI 先导复核](wifinav_csi_repeat_2026-12-26.md) 的两条异常轨迹上查因，冻结定位方法，再用[项目版千题原信道](wifinav_supplement56_2026-12-26.md)复算。已保留原始信道及正式评测规则。HM3D、HM3DSemantics v0.2 和 ObjectNav v2 派生信息的使用参照 [Matterport 学术协议](https://matterport.com/legal/matterport-end-user-license-agreement-academic-use-model-data)。

## 为什么会错五六十米

两个案例均指上轮 `late_field`、种子组 1803、几何最短路线和 AP 索引 0。原算法已经用整条轨迹和朝向。双天线相位对来向的约束比对距离更直接。当轨迹较短、来向变化有限时，某些远距离点能在多数位置上得到相近的预测相位。两次极端解都落在轨迹中心 ±60 m 的搜索框边界。

| 题目 | 路长 | AP 距轨迹中心 | 旧定位误差 | 仅调相位权重宽度 | 再按 RSSI 加权 | 完整联合定位 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DYehNKdT76V.L2:4 | 2.66 m | 4.06 m | 60.42 m | 2.36 m | 1.60 m | **1.45 m** |
| 5cdEh9F2hJL.L1:15 | 4.42 m | 12.20 m | 54.63 m | 0.63 m | 1.14 m | **0.43 m** |

- DYeh 的 133 个观测点中，128 个点选中的早峰距直线时延小于 12.5 ns，近时延的绕射、反射与直线分量混叠。只在诊断中移除近时延间接径后误差变为 0.054 m，只移除迟到径仍为 60.51 m。
- 5cdE 的 222 个点中，69 个早峰比直线分量晚至少 12.5 ns。该组 RSSI 中位约 −100.5 dBm，天线间相位相对几何预测的偏差中位约 41.15°，其余 153 个点分别为 −86.1 dBm 和 0.38°。迟到组使远端解相对真址增加 0.0254 的总评分，其余点仅抵消 0.0091。仅移除迟到间接径后误差降至 3.09 m。
- 移除路径仅用来定位原因，依赖仿真真值。上表所有估计保留原 CSI，无逐径真值、精确发射功率、AP 候选表或楼层信息输入。两例参与调试，不能代表总体精度。在千题原版不同信道的同题上，误差分别为 59.80 → 2.19 m、56.32 → 1.05 m。

## 计算方法

1. 保持[基线定位器](wifinav_ap_phase_2026-12-26.md)的两根天线共同早峰、标称收发高度差 1 m、方向和搜索网格。按每个候选 AP 对轨迹上每个位姿预测相位差。采用 s/(s+1−cos 残差)，s=1−cos θ。将半权角 θ 从 30° 缩到 10°，减小异常观测的影响。半权角用于连续评分，仍保留全部有效点。
2. 按单个 AP、单条路线每 20 cm 分块，线性功率平均后再换算为 dBm。块强度达到当前可见序列的第 90 百分位时权重为 1，比该值低 20 dB 及以上时权重为 0.25，中间线性过渡，按点归一化。只使用同包 `aligned_dbm`，另由双链 CSI 回算复核，误差小于 0.0001 dB。RSSI 和 CSI 来自同一份合成信道，不能视作两份独立测量。
3. 距轨迹中心 r 米时减去 0.020 ln(1+(r/10)²)，减轻近似平局时估计漂到远端的情况。对信号较强的前 20% 分块，再根据 21 dBm 假定功率上界、5.21 GHz 自由空间损耗与候选距离检查过强读数。若观测高于该参考值 e dB，按 0.2 min((e/8)², 2) 的分块均值扣分，弱于参考值时无此项。均为软约束。假定上界来自当前 AP 配置范围，设备变化须复验。
4. 另列已知楼层范围的离线对照，仅用同层可通行坐标的外接矩形并外扩 30 cm。所有 1,847 组 AP 均在其中。无图结果始终使用原搜索范围。未接入已知地图时应采用无图指标。
5. 保留初版试验（原 30° 配 0.045 距离系数）。在两例中它仍有 2.06 m 和 9.28 m 误差。查过两个案例后确定 10° 和 0.020，于 23:51:55 固定代码、协议和哈希，先导与千题同时复算。千题全部 1,847 个旧定位误差逐一核对，先导 3 种信道的 180 次旧误差也与归档逐一相符，容差 10⁻⁷ m。

## 仿真验收

下表为项目版 1,000 题的 1,847 个任务与 AP 组合，534,665 条有效链路。无丢弃远端解。全部试验使用理想位置、路线切线推算的朝向、已分组的 AP 身份和有效链路的完整 CSI。只走前半程按每条路线前 50% 有效观测计算，窗口与分位数均只看已有观测。前缀长度由完整序列离线划分，未实测在线延迟。

| 方案 | 中位数 | P90 | 2 m 以内 | 超过 10 m | 超过 50 m |
| --- | ---: | ---: | ---: | ---: | ---: |
| 旧版，前半程 | 4.06 m | 52.73 m | 545 | 415 | 205 |
| 联合，前半程 | 2.79 m | 8.54 m | 738 | 128 | 0 |
| 旧版，全程 | 2.60 m | 45.37 m | 784 | 312 | 169 |
| 仅缩小相位半权角 | 2.27 m | 25.87 m | 868 | 277 | 135 |
| 缩小半权角并加距离约束，未用 RSSI | 2.01 m | 7.53 m | 920 | 96 | 1 |
| 缩小半权角且只用相对 RSSI 加权，无距离约束 | 1.79 m | 17.72 m | 969 | 240 | 124 |
| **联合，全程，无地图** | **1.53 m** | **6.83 m** | **1,044** | **72** | **1** |
| 旧版加楼层范围 | 1.95 m | 7.22 m | 945 | 66 | 0 |
| 联合加楼层范围 | 1.34 m | 6.05 m | 1,112 | 41 | 0 |

- 无图版全程改善 1,215 组、退化 570 组、持平 62 组。按楼栋成组有放回重抽 2,000 次，中位误差相对旧版变化的探索性 95% 区间为 [−1.40, −0.79] m，相对相同相位评分及距离约束、未用 RSSI 的版本为 [−0.64, −0.32] m。2 m 为 AP 定位误差统计，与旧的通信路线规则无关。
- 原 Val 944 题（1,744 组）中位数 2.60 → 1.53 m，P90 45.47 → 6.85 m。整楼补充 56 题（103 组）中位数 2.65 → 1.70 m，P90 22.51 → 6.44 m。剔除先导涉及的 10 栋楼后，剩余 26 栋 721 题（1,344 组）中位数 2.61 → 1.58 m，P90 40.37 → 6.80 m。这些场景使用相同仿真器，且项目此前已看过旧版总体结果。
- 剩余极端解为 VBzV5z6i1WS.L1:8 第二台 AP，距路线中心约 10.7 m。RSSI 第 90 百分位仅 −77.35 dBm，联合估计仍到达边界，误差 51.18 m。给定楼层范围后为 2.63 m。应标记这类距离证据不足的结果，后续测试何时需要新视角。

## 信道生成与硬件敏感性

- 十题的上轮分时延信道，共 30 个路线与 AP 组合、两次独立搜索。定位中位数 2.54 → 1.43 m，P90 7.98 → 4.63 m，2 m 内 22/60 → 36/60。新生成器对迟到路径利用相邻接收点的虚源位置核对，只比较同一 AP 和同一轨迹上相距不超过 2.1 cm 的前一个位置，保留当前复相位。两套搜索合计 498,217 条迟到候选中有 453,127 条通过。天线间相位偏差 P95 宽带从 48.77° 变为 49.28°，早峰从 59.02° 变为 58.69°，频域起伏从 1.728 降至 1.703 dB。相同联合定位器下中位数仍为 1.43 m，P90 4.71 m。保留为对照，当前改善主要来自定位器。
- 同一十题上，用未对齐的仿真功率替换已对齐的 RSSI，中位数 1.67 m。统一增减 3 dB 时分别为 1.41、1.43 m。在两接收链间加入 +10° 或 −10° 固定偏差时，中位数分别为 2.29、2.80 m。注入为合成压力测试，没有测量设备偏置分布。低至 −100 dBm 的合格链路仍可能有模拟 CSI，真实设备在弱区可能收不到包。目标硬件需验证相位标定、丢包和真实位姿误差。

## 结果与复算

服务器主树 `96bdaab` 保持干净，仅使用 CPU 及冻结输入。定位目录 `~/WiFiNav/runtime/diagnostics/wifinav_motion_rssi_20261226.3K4EDgyM/` 记录 `run_record.json`、方法协议、脚本、哈希和结果。逐径诊断在 `runtime/diagnostics/wifinav_csi_outlier_20261226.qIKULW1V/v2/`，相邻虚源实验在 `runtime/diagnostics/wifinav_csi_continuity_20261226.2iHkyY00/`。Mac 在 `runtime/reports/wifinav_motion_rssi_20261226/` 保留汇总、逐任务对照和 `index.html`。下列代码在服务器项目根目录运行，使用新的输出目录。脚本目录 D 使用本次提交的代码及归档依赖。

```bash
set -euo pipefail
A=runtime/diagnostics/wifinav_csi_paths_20261226.DLpmuOHW
B=runtime/diagnostics/wifinav_csi_union_20261226.0W57C30e
T=runtime/diagnostics/wifinav_csi_budget_20261226.MDbwwsql
U=$T/direct.cDtUykZM
source <(head -n 10 "$B/run.sh")
Z=runtime/diagnostics/wifinav_csi_repeat_20261226.corKJZcS
W=runtime/diagnostics/wifinav_ap_phase_20261226.eU7YdzUv
export PYTHONPATH="$Z:$W:$PYTHONPATH"
D=runtime/diagnostics/wifinav_motion_rssi_20261226.3K4EDgyM
C0=runtime/diagnostics/wifinav_csi_confirm_20261226.OAbnCi4x
Y=runtime/diagnostics/wifinav_supplement56_20261226.aZiHhBgI
export PYTHONPATH="$D:$PYTHONPATH"
BATCH=$(mktemp -d runtime/diagnostics/wifinav_motion_check.XXXXXXXX)
"$R" -B "$D/wifinav_csi_outliers.py" "$J" "$C0" "$BATCH/outliers.json"
"$R" -B "$D/wifinav_csi_continuity.py" "$J" "$C0/fit" "$BATCH/echo"
prep=("$R" -B "$D/wifinav_motion_inputs.py" "$J" "$C0" "$X" "$Y")
"${prep[@]}" "$BATCH/pilot"
"${prep[@]}" "$BATCH/variant" --variant "$BATCH/echo"
"${prep[@]}" "$BATCH/frozen" --full
fit=("$R" -B "$D/wifinav_motion_rssi.py")
"${fit[@]}" "$BATCH/pilot" "$BATCH/ten.json" --ref "$C0/fit/confirm0.json"
"${fit[@]}" "$BATCH/variant" "$BATCH/new.json"
"${fit[@]}" "$BATCH/frozen" "$BATCH/full.json" --ref "$W/full60.json"
"${fit[@]}" "$BATCH/frozen" "$BATCH/half.json" --prefix 0.5
for p in 0.25 0.50 0.75; do
    "${fit[@]}" "$BATCH/pilot" "$BATCH/prefix$p.json" --prefix "$p"
done
"$R" -B "$D/wifinav_motion_stress.py" "$BATCH/pilot" "$BATCH/stress.json"
"$R" -B "$D/wifinav_motion_report.py" "$BATCH" --features
"$R" -B "$D/wifinav_motion_report.py" "$BATCH"
"$R" -B -m unittest test_wifinav_motion_rssi test_wifinav_csi_continuity test_wifinav_csi_outliers test_wifinav_csi_repeat test_wifinav_floor_echo test_wifinav_wsr_delay_pilot test_wifinav_ap_phase test_wifinav_wsr_spectral test_wifinav_spectral_pilot test_wifinav_cone_probe test_wifinav_wsr_probe
```
