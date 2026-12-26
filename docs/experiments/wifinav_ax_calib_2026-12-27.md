# 固定 AP 定位器与 AX210 双接收链实测

2026-12-27 · 第一阶段。固定 `joint v1`。新增接收链相位仿真和校准接口，保持正式千题及其信道不变。公开数据分别验证了线缆参考下的双链校准、同室反向几何定位。没有完成目标机器人端 5.21 GHz / VHT80 的实测验收。

## 一、固定的内容

[基线配置](../../configs/wireless/wifinav_ap_joint_v1.json)记录底层代码版本 `06bdcff3dc3df57a142f5d64983d83c54f071ad9`、文件指纹、仿真摘要与完整结果指纹。入口 [wifinav_ap_frozen.py](../../tools/wifinav_ap_frozen.py) 随 `c734854` 固定，先检查代码、频率、带宽、子载波顺序和阵元间距。输入单段完整轨迹的平面位置、RX0 指向 RX1 的基线方向、累计里程、包功率和两路复 CSI。共用早峰、10° 半权角、20 cm 线性功率分块、21 dBm 功率上界、弱距离先验及搜索范围都沿用[原方案](wifinav_motion_rssi_2026-12-26.md)。不向求解器传楼层边界、站位表、真值或发射功率标签。

项目版 1,000 题 1,847 组重新回放，与上版 full.json 逐字节相同。中位 1.5343 m，P90 6.8297 m，1,044 组在 2 m 内，72 组超过 10 m。这里使用仿真信道和完整的理想轨迹。

## 二、真实 AX210 接收链

[4TU 数据 v4](https://doi.org/10.4121/48e1331b-91df-4e1a-906b-b0a0e9d16c74.v4) 的 single_phases_ch44.zip 来自[同源输入实验 §VI-E](https://arxiv.org/pdf/2605.26836#page=12)。提取首尾可独立核验的记录，未下载全部信道。两天共 33 个计划、49,477 帧，双路同帧、单流、5.22 GHz、20 MHz、56 个子载波。16,493 帧是无主动扰动的预热段，另 32,984 帧为[单频点实验](https://github.com/nzqo/sensession/blob/775e722bb0fb3f8244c15cd3c784ea0eeec9b7d3/experiments/_08_single_phases.py#L16-L27)，部分目标索引在导出范围外。两类分开。未用接收链 RSSI 排序推断物理方向。

每个子载波计算 RX1 与 RX0 共轭乘积的单位向量，用独立的参考信号估计其圆均值。首批 3 个计划中，第一段前 249 帧拟合固定相位模板，合并相位约 +135.05°，各载波最低圆集中度 0.99585。假设分路输入相对相位为零，数值包含接线、分路和设备的合成偏差，不能分辨各自贡献。若实测已知差分线缆相位，用 `known_phase_rad` 去嵌。未知的空口信号不能作为零相位参考。校正只旋转第二链复数，保留幅度及 RSSI。

另一个相位簇在 −45° 附近。短时跟踪在相邻包间隔不超过 5 ms 且全载波平均相位差余弦小于 −0.90 时切换符号。此规则在首批发现翻转后设置。首批留出的 1,248 帧预热段只靠跟踪即可使 P95 从 178.72° 降至 5.13°，但这三段起始极性均一致。另一天的 30 个计划用于分段迁移检验，数据时间上早于模板日。同一数据集按记录留出，未验证跨网卡。

另一天共有 14,996 帧预热信号，6/30 段以相反极性开始，1 次段内跳变。看到起始失败后，另做每段开头保留 32 帧已知同源参考的补充实验。以下各行统一评分剩下 14,036 帧，共 786,016 个包与载波组合，均无缺值。误差为相对同源零相位的绝对环形误差。各载波并非独立样本。

| 处理 | 中位数 | P95 | 平均 |
|---|---:|---:|---:|
| 逐载波固定模板 | 2.51° | 179.23° | 41.74° |
| 加相邻包极性跟踪 | 2.41° | 179.13° | 37.34° |
| 再由每段起始的 32 帧已知输入确定极性 | 1.83° | 5.60° | 2.22° |

参考帧只用于解开半圈歧义，未用后续包选符号。每段从起点连续评分到第一个超过 5 ms 的间隔，所有 14,036 帧均覆盖。在受控实验段另做相同的段首参考，余下 29,030 帧 P95 为 5.62°。比较预热段末 32 帧与实验段首 32 帧，间隔中位 14.51 秒，12/30 对跨段极性不同。采集条件也有变化，不能从中推断随时间翻转的概率，更不能当作设备重启测试。

### 仿真侧改动

[相位模块](../../tools/wifinav_rx_calibration.py)能向干净 CSI 叠加逐载波相位响应、按整帧重采样的实测相位残差，以及显式的 ±1 状态序列。反向校准要求设备配置和会话标识一致。参考样本少于 32 或任一载波圆集中度低于 0.9 时拒绝直接应用，该门槛是保守工程选择。对同源数据的跨日复核明确使用同一实验模板并另测段首极性。

在同一极性内，249 帧模板的整帧噪声重采样得到 P95 5.08°，另一天逐包利用已知输入排除极性后的实测为 5.60°（14,996 帧）。这只检验该接线下相位噪声的边际分布，未建模时序相关、绝对增益、状态转移或室内多径。未将 20 MHz 实测模板插值套用到 80 MHz。射线寻径换种子引起的相位偏差仍是单独的问题。

对 10 题 late_field、两组种子、两条路线共 60 次定位做独立的 **合成压力测试**。假设固定 +20°、差分时延 0.5 ns、每帧高斯抖动标准差 2°。128 帧独立同源参考用于估计偏差。三组共享轨迹、功率和定位器。逐元素验证校准前后幅度不变。

| 设置 | 中位误差 | P90 | ≤2 m |
|---|---:|---:|---:|
| 原始模拟 | 1.43 m | 4.63 m | 36/60 |
| 注入假设偏差 | 3.05 m | 7.25 m | 16/60 |
| 校准后，仍含抖动 | 1.95 m | 4.77 m | 31/60 |

## 三、真实室内定位

[ESPARGOS-0005](https://espargos.net/datasets/data/espargos-0005/) 提供同步阵列、移动发射机位置、CSI、RSSI 和固定站点真值。[公开数据](https://doi.org/10.18419/DARUS-4754)频率 2.462 GHz。使用已同步的固定接收阵列，每次只取行 0 的列 1、2，按[阵元顺序](https://espargos.net/docs/_modules/espargos/algorithms/beamforming.html)和已知轴向反转基线，估计固定接收端的位置。用 6 cm 间距、40 MHz 的 117 个频点和名义高差 0.2 m 适配相位计算。RSSI 合并两链线性功率，保留原功率惩罚中的 1 m 高差假设。对照阵列中心评分，忽略轻微倾斜与所选行中心偏移。未用坐标真值选择符号或调参。该实验使用固定朝向与移动发射机，和移动双接收机的几何及硬件存在差异。

先导两条记录，前缀各 208 包时联合定位中位 5.45 m，同包数分散采样为 0.69 m，分散 512 包为 0.39 m。轨迹覆盖、间隔和时间同时改变。另一个已下载部分数据的文件 361210 不列入留出。锁定协议后评估同房间其余 9 条轨迹，固定 4 个阵列，共 36 次，站位重复。每条按记录序号均匀取 32 段、每段连续 16 包，共 4,608 个原始包，校验 TFRecord 校验码。单条观测跨约 256 至 3,424 秒，位置最大跨度约 3.18 至 5.19 m。分散采样的里程由采样位置的折线计算。完整轨迹离线求解，尚未测试在线时延。

| 同一批 36 次 | 中位误差 | P90 | 平均 | <1 m | ≤2 m | >5 m |
|---|---:|---:|---:|---:|---:|---:|
| 固定联合定位 | 0.59 m | 5.51 m | 1.39 m | 28 | 30 | 4 |
| 原纯相位对照，30° 半权角 | 0.47 m | 2.16 m | 1.06 m | 30 | 32 | 3 |
| 事后消融，10° 和距离先验保留，移除 RSSI 的权重及功率惩罚 | 0.52 m | 6.41 m | 1.60 m | 26 | 29 | 5 |

联合定位相对原纯相位基线 7 胜、3 平、26 负。对同角度同距离先验的无 RSSI 版本则为 11 胜、16 平、9 负。有 RSSI 时大误差略少，中位数略大。每条缩至 208 包的复用对照中联合定位中位 0.48 m、P90 6.07 m。以上没有证明联合定位有稳定的实测优势。

[事后诊断](../../tools/wifinav_reverse_diagnose.py) 在预测固定后检查天线轴两侧。文件 361214 的北、南阵列，361217 的南阵列和 361220 的东阵列分别误差 6.19、7.67、6.48、7.22 m。这 4 次每次全部 512 个位置上预测与真值均在轴的两边，符合双天线前后模糊。去掉 RSSI 后四次仍超过 5 m。此现象和 AX210 的电路极性跳变需要分开验证。

[WSR 论文](https://arxiv.org/pdf/2109.12205#page=4)的机器人使用单天线，项目 93,986 包虽标三接收列，20 条轨迹均缺双天线方向。[原始解析器](https://github.com/Harvard-REACT/WSR-Toolbox-cpp/blob/main/src/WSR_Util.cpp#L277)与本次独立检查都不支持用这批数据做双链位置验收。[P2SLAM](https://wcsng.ucsd.edu/p2slam/) 有申请步骤，本轮仅使用可直接获取的数据。

## 四、复现

从根目录执行。依赖和目录见[环境记录](../LOCAL_ENVIRONMENT.md)。样本文件保存在服务器，Git 只维护代码及结果摘要。先按[提取脚本开头](../../tools/wifinav_4tu_splitter.py)指定字节范围和校验值重建 F 下两份 NPZ。服务器 K 下的 run_record.json 和 reproduce.sh 记录版本、路径、指纹与完整命令。

```bash
export PYTHONPATH=tools:scripts:tests:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
D=runtime/diagnostics
F=$D/wifinav_ax210raw_20261227.WT5ZIWLg
V=$D/wifinav_reverse_20261227.NkFRSUQ0
K=$(mktemp -d "$D/check.XXXXXXXX")
python -B tools/wifinav_ap_frozen.py --reference "$D/wifinav_motion_rssi_20261226.3K4EDgyM/full.json"
python -B tools/wifinav_ax210_bench.py "$F/ax210_ch44.npz" "$K/heldout.json" --extra "$F/ax210_ch44_first.npz"
python -B tools/wifinav_rx_injection.py "$D/wifinav_joint_20261226.wG9rXYnP" "$D/wifinav_csi_confirm_20261226.OAbnCi4x" "$K/injection.json"
python -B tools/wifinav_reverse_csi.py "$V" "$K/pilot.json" --download
mkdir "$K/holdout"
python -B tools/wifinav_reverse_csi.py "$K/holdout" "$K/holdout/results.json" --holdout --download
python -B tools/wifinav_reverse_diagnose.py "$K/holdout" "$K/posthoc.json"
python -B tools/wifinav_reverse_csi.py "$K/holdout" "$K/controls.json" --holdout --controls
python -B tools/wifinav_ax_report.py "$K"
python -B -m unittest test_wifinav_ap_frozen test_wifinav_rx_calibration test_wifinav_motion_rssi test_wifinav_reverse_csi test_wifinav_wsr_dual_check test_wifinav_4tu_splitter
```

本次 K 为 `runtime/diagnostics/wifinav_ax_calib_20261227.k6fWaDCz`。基线完整结果 SHA256 为 `93176fc2808d0abbb211d33b8021719e9228cc741046f01106e302f9a446593b`。heldout.json 为 `d46a3e5defffc84f72e0d95821197f0a72cdb367d8520f78a4f31083a8f67767`，controls.json 为 `b7f553c6080ac19ab17f703dfabd0cf169c4b45cd6917c02e2366382ce6d2bc2`。Mac 本地离线页为 `runtime/reports/wifinav_ax_calib_20261227/index.html`。

## 五、下一步

在 AX210 目标信道、固件和线序固定时，独立标定逐载波差分相位。先用已知同源参考，再用已知方向的独立视距位置核验线序和相位符号。比较连续开流、重新开流、切信道与重启。移动验证用与校准隔离的 AP、轨迹及真值，包含转向和遮挡，分别报告有参考与无参考的成功率、拒绝率和定位长尾。缺少已知输入时保留两种极性假设，未消歧的包不能直接按零相位修正。此项待验，暂不把线缆系数写进正式数据。
