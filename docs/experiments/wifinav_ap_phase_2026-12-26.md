# 以 AP 位置误差检验双天线相位，并复查频域起伏

2026-12-26，基线 `c8b5d0e`。本次对[项目版千题](wifinav_supplement56_2026-12-26.md)做离线定位诊断，对[WSR](wifinav_wsr_2026-12-26.md)做两组独立消融。原始信道、任务划分、求解器和正式标签均保持不变。论文或公开材料使用场景派生信息时附 [Matterport 学术数据使用协议](https://matterport.com/legal/matterport-end-user-license-agreement-academic-use-model-data)。这里使用 HM3D 和 HM3DSemantics v0.2 的室内几何及 ObjectNav v2 任务模拟路径和信道。

## 定位实验

**结论**　同包双天线共同选取较早的信号峰，再降低与多姿态观测不符的点的权重，能改善典型定位误差。远距离错误仍大，当前结果无法验收实机定位。相位重复性与定位准确度必须分别报告。

项目版 1,000 题包含 534,665 条有效链路。每题沿原几何最短路线，分别估计每台 AP 的水平位置，共 1,847 个任务与 AP 组合。多个任务可能共享 AP。数据仅来自仿真，采用理想位姿、切线朝向、接收天线间距 2.7 cm、名义收发高度差 1 m。使用完整轨迹，未验证在线历史前缀、实际机身偏航误差和射频链偏置。估计器不读取 AP 位置、候选列表、直达标签、逐径真值和发射电平。按已知的 AP 身份分组，真实坐标只在评分时使用。

| 离线对照 | 位置误差中位数 | P90 | ≤1 m | ≤2 m |
| --- | ---: | ---: | ---: | ---: |
| 轨迹中心 | 6.27 m | 11.58 m | 18 | 76 |
| 每 20 cm 平均后最强接收位置 | 5.45 m | 11.10 m | 143 | 284 |
| 全频相位、平均余弦评分 | 3.98 m | 56.36 m | 319 | 578 |
| 全频相位、稳健评分 | 3.03 m | 47.85 m | 455 | 718 |
| 较早峰、平均余弦评分 | 3.75 m | 57.09 m | 347 | 604 |
| **较早峰、稳健评分** | **2.60 m** | **45.37 m** | **513** | **784** |
| 上一行再加相对功率评分 | 2.95 m | 43.51 m | 455 | 699 |

首两行限制估计点在轨迹上或其中心，长尾更小。其余各行在轨迹中心两侧各 60 m 的正方形搜索，不限制墙、楼栋外轮廓或候选点。最终网格步长 5 cm，不表示达到厘米级精度。表中 2 m 只衡量位置误差，不用于通信判定。完整记录保存每题每台 AP 的误差，统计包含所有失败和边界解。

- 原 Val 944 题、1,744 组，全频基础方法与较早峰稳健方法中位数 3.98 → 2.60 m，2 m 内 536 → 742 组。Train 整楼留出 56 题、103 组，中位数 4.18 → 2.65 m，2 m 内均 42 组。合并后中位数下降 34.8%，2 m 内 31.3% → 42.4%。301 组进入、95 组退出 2 m 范围，1,128 组误差下降、685 组上升、34 组相同。该批包含先导涉及的场景，结果为探索性诊断。
- 最初使用中心两侧各 15 m，47 个真实 AP 超出搜索框，仍全部计分。中位数 3.80 → 2.48 m，P90 11.59 → 10.06 m。发现截断后扩大到各 60 m，所有真值均在框内，较早峰稳健方法仍有 133 个结果贴搜索边界。方向近似相同的远点很难用相位区分，真实定位不能强行输出唯一坐标。扩大范围的对照揭示这种不确定性。
- 功率对照从同包 CSI 线性均方幅度提取，每 20 cm 先线性平均。实测式输入与候选距离平方反比预测分别减掉整条路线均值，以 6 dB 半权重做有界评分，和相位得分等权。此为看到长尾后的探索性检验，未使用发射功率或 RSSI 地图。相对相位法 719 组改善、942 组退化，暂不采用。只选两种坐标相差 ≤2 m 的 1,263 组时，中位误差仍有 2.14 m，P90 为 10.11 m。

## 相位计算、风险与转向实验

[原公式](../../scripts/wifinav_ax210.py)已让两个阵元共用中心路径，对不同天线根据到达方向和实际频率加时延。功率对齐对所有阵元和频点使用同一正实增益。改动位于定位读取端，保留原 CSI。双天线单次相位反映来向在基线上的投影，不能直接给出唯一 AP 坐标。参考 [Ubicarse](https://www.witechlab.com/papers/ubicarse-mobicom2014.pdf) 的相对相位思路和 [LocAP](https://roshan-as.github.io/assets/pdf/LocAP_paper.pdf) 的多位姿、较早到达路径思路。本实验使用简化的两阵元方案。

1. 基础相位取各子载波 H1 × conj(H0) 之和的幅角。共同相位可抵消，两路自身的相位偏差仍会保留。
2. 较早峰方案对 242 个子载波加 Kaiser 窗、补零做 1,024 点逆变换。在两天线总能量最强峰之前 100 ns 内，取不低于峰值功率 10% 的首个局部峰，两根天线取同一延迟再算相位差。该峰可能为反射。补零只加密采样，不能消除路径分辨率限制。
3. 用每个位姿的天线轴和假设方向的点积预测相位。比较平均余弦与有界评分 s/(s+1−cos(残差))，s=1−cos(30°)。所有角度按圆周计算。两种评分都遍历整条轨迹。坐标搜索先在近区按 30 cm、远区按 1.5 m 搜索，再局部细化。

[十题先导](wifinav_csi_paths_2026-12-26.md)包含两条旧路线共 30 组路线与 AP，7,205 个点，种子 86 和 187 分别合成。在原 ±15 m 范围，换种子所得定位坐标间距中位数 1.14 → 0.47 m。**单点相位偏差 P95 却由 96.11° 升到 105.35°**，超过 90° 的从 423 增至 503 个。较早峰选择也会跳变，不能用于替换原始 CSI。此前 423 个大偏差中有 357 个涉及非直线强径在另一次寻径中无匹配，仍需从物理路径生成端解决。

额外用同一阵列中心的已存路径虚拟旋转接收基线，保持总共十帧。较早峰稳健法在五处同向重复、五处各转 90° 和十处沿途采样时，位置误差中位数分别为 3.76、3.16、2.44 m。假设绕阵列中心原地无噪声转向，未重算机身遮挡。暂不要求机器人固定停转。

## 频率选择性

频域起伏为每个接收链在单包内各频点幅度 dB 标准差的中位数。WSR 的 Intel 5300、5.54 GHz、20 MHz 单链与项目 5.21 GHz、80 MHz 双链的特性不同。所谓“只有一半”限定在 WSR 的一个近似室内几何对照。项目十题双链 242 频点起伏中位数为 1.666 dB，功率对齐改变最多 1.86×10⁻⁷ dB。按 RMS 时延扩展小于 1、1 至 3、3 至 10、至少 10 ns 分组，起伏依次为 0.088、0.995、2.235、4.153 dB。这一相关性不能确定缺失了哪些真实路径。

| WSR 留出集，1,440 包 | 起伏中位数 | 归一化幅度 MAE |
| --- | ---: | ---: |
| 实测 | 2.331 dB | — |
| Sionna，至多二次镜面反射 | 1.169 dB | 2.683 dB |
| Sionna 加固定频响校正 | 1.345 dB | 2.632 dB |
| CPU 镜像精算，至多一次反射 | 0.753 dB | 2.472 dB |
| CPU 镜像精算，至多二次反射 | 1.169 dB | 2.682 dB |
| CPU 镜像精算，至多三次反射 | 1.356 dB | 2.776 dB |

- 固定频响只用六个发射位置 L1–L5 的实测与模拟幅度残差，拟合所有发射点共用的 30 个频率增益。L6–L10 上收窄约 15% 的起伏差距，六个位置的幅度 MAE 均小幅下降。只用布局 A 的前五段拟合并在 B 后五段评分时，幅度 MAE 为 2.922 → 2.875 dB。保持包总功率及各频点相位，但跨频率加权的合成相位可能改变。该校正可能吸收场地偏差，不能移植到 AX210。
- 反射阶数另作物理消融，未叠加频响校正。三次反射新增 96,272 条路径，六个位置的逐频点幅度 MAE 均变差。减到一次虽然幅度 MAE 更低，却进一步低估起伏。当前维持原配置，不用独立随机扰动强行匹配。

## 下一步与复现

1. 按[射频链校准研究](https://arxiv.org/pdf/2206.09532#page=19)，使用已知相对延迟的共同参考信号，测两条接收链的逐频复增益和固定相差，复测重启、换信道、天线朝向的影响。再以已知方向和位置的真实 AP 验证相位符号、基线和偏航。已有[不同网卡的预印本](https://arxiv.org/pdf/2605.26836#page=11)观察到 AX210 的频率平滑，实验条件为 20 MHz，不能直接代入目标双链 80 MHz。
2. 独立留出 AP 位置、功率和轨迹，用真实时间同步的机身位姿和同包双链 CSI、RSSI 验收。分别报告仅历史轨迹的在线误差、拒绝定位比例、全样本 P90 和误差随轨迹长度变化。物理侧优先核验高阶强径和空间连续的迟到散射，同时检查幅度误差及双链定位。
3. 服务器主树 `96bdaab`，工作目录 `~/WiFiNav/runtime/diagnostics/wifinav_ap_phase_20261226.eU7YdzUv/` 保存千题结果和运行记录，WSR 目录为 `~/WiFiNav/runtime/diagnostics/wifinav_three_rt_20261226.H5TrWT9e/spectral_ap/`。Mac 对照在 `runtime/reports/wifinav_stage1_20261226/`、`runtime/reports/wifinav_wsr_20261226/`。使用固定输入与本次提交中的脚本，训练标签未写入任何实验。先导与频域脚本运行在已有报告目录；千题和 WSR 运行在服务器。

```bash
export PYTHONPATH=tools:scripts:src:tests OPENBLAS_NUM_THREADS=1
J=runtime/reports/wifinav_joint_20261226
P=runtime/reports/wifinav_stage1_20261226
python -B tools/wifinav_ap_phase_pilot.py "$J" "$P" "$P/ap_phase_pilot.json"
python -B tools/wifinav_ap_phase_turn.py "$J" "$P" "$P/ap_phase_turn.json"
python -B tools/wifinav_spectral_pilot.py "$J" "$P/spectral_pilot.json"
X=runtime/diagnostics/wifinav_stage1_20261226.0JMYED8s
Y=runtime/diagnostics/wifinav_supplement56_20261226.aZiHhBgI
Z=runtime/diagnostics/wifinav_ap_phase_20261226.eU7YdzUv
V=runtime/diagnostics/wifinav_three_rt_20261226.H5TrWT9e
python -B tools/wifinav_ap_phase_eval.py "$X" "$Y" "$Z/full.json" --workers 4 --half 15
python -B tools/wifinav_ap_phase_eval.py "$X" "$Y" "$Z/full60.json" --workers 6 --half 60
python -B tools/wifinav_ap_phase_power.py "$X" "$Y" "$Z/full60.json" "$Z/phase_power.json" --workers 6
python -B tools/wifinav_ap_phase_controls.py "$X" "$Y" "$Z/controls.json"
python -B tools/wifinav_wsr_spectral.py "$V" "$V/spectral_ap/spectral_ap.json"
python -B tools/wifinav_wsr_reflections.py "$V" "$V/spectral_ap/reflections.json"
python -B -m unittest test_wifinav_ap_phase test_wifinav_wsr_spectral test_wifinav_spectral_pilot test_wifinav_cone_probe test_wifinav_wsr_probe
```
