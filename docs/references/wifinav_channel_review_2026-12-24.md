# WiFiNav 无线仿真复核与论文对照

2026 年 12 月 24 日。针对 AP47 已展示的 10 个场景和第 08 题的条纹，复核原始脚本、服务器 Sionna RT 2.2.0 源码与论文。代码基线 `ed2134f`，射线诊断使用 CPU，不接入主仿真。当前 56.3% 仅表示原公式下已验收的 453/805。冻结选址规则继续保留，旧分数和最终 AP 排名在修正后都需要重新验证。

## 直接结论

1. 旧公式确实在复数域叠加多径，但用带通信道系数直接乘了子载波频偏对应的相位，缺失每条路径在载频上的传播相位。这影响复数 CSI，也可能改变相干叠加后的接收功率。历史结果之间能复现，只能确认相同计算口径。
2. 第 08 题的强反射在修正公式后仍呈窄带。相邻 1 mm 采样点能相差约 41 dB，连非相干功率相加也能重现。数据直接支持“主导反射的有无改变”这个解释，未证实实际场景也有同样宽度和落差。应检查几何、材料和边界传播。
3. 旧整图只有标量功率和诊断数组。没有逐径系数、时延和角度时，不能通过对整张 dBm 图统一平移或滤波恢复载频相位。目前将旧结果单列，未经对照不更新正式标签。

## 项目三个阶段

| 阶段 | 怎么计算 | 当时交付 |
|---|---|---|
| [早期多墙模型](../experiments/rss_multiwall_pilot_2026-11-19.md) | 直达路径的距离衰减加墙、门、窗损耗。几何求交不合成反射多径 | 标量 RSSI 近似，物体边界也可能跳变 |
| [v2 旧千题](../experiments/wifinav_v2_val1000_2026-12-12.md)及[随车采集](../experiments/wifinav_body_radio_2026-12-13.md) | v2 千题用 10 cm 信号采样、5 万条射线、最多 6 次交互。另有随车旋转的阵列重放 | 旧布局可用的无噪接收功率、收包标记及同包的带噪 RSSI、4 × 64 复数 CSI。随车重放针对训练轨迹 |
| [当前 AP47](../experiments/wifinav_ap47_val1000_2026-12-21.md) | 5 cm 初筛、2 cm 精算。主解 20 万、深度 12，困难点另行补算。5.54 GHz、80 MHz、15 dBm，固定虚拟阵列 | 无噪接收功率和诊断信息。未保留可直接用于 AP 定位的 CSI，也未为新 AP 采集随车包 |

示例图显示的是功率。CSI 是各接收天线、频点上的复数响应。单点信道、地图上的平均功率、实际机器人接收到的带噪数据包应分开定义。旧轨迹采集也调用了同一类相位表达式，须审计该先导版本，不能把所有历史工作都概括为多墙模型。

## 论文与仿真器怎么做

| 研究 | 方法和证据 | 对项目的意义 |
|---|---|---|
| [RadioUNet，开篇模型](https://arxiv.org/pdf/1911.09002#page=1) | 预测大尺度路径损耗，单独讨论散射引起的小尺度衰落 | 论文里的平滑路径损耗图不代表厘米级的瞬时信道 |
| [The First Indoor Pathloss Radio Map Prediction Challenge，§2.1](https://arxiv.org/pdf/2501.13698#page=1) | 25 个室内环境，Ranplan 射线追踪，25 cm 接收网格，区分多种材料和天线方向图，最多 8 次反射、10 次穿透、2 次绕射 | 适合参考室内大尺度覆盖图及材料建模。频段和目标量与本项目有差异，网格粗也不等于已做空间平均 |
| [DeepMIMO，§III-A、III-C](https://arxiv.org/pdf/1902.06435#page=6) | 射线追踪输出每径的功率、相位、时延和方向，通过复数叠加生成每个子载波上的阵列信道 | 需要确认系数所含相位，不能把提供路径相位的软件约定直接套到 Sionna 的带通系数上 |
| [Sionna RT Technical Report，§4.3 图 29](https://nvlabs.github.io/sionna/rt/tech-report/S4.html) | 同一场景、同一 10 cm 网格比较 Radio Map Solver、逐点非相干功率和、逐点相干复数和。前两者不包含多径之间的快衰落 | 可以分别提供覆盖图与相干信道对照。逐点功率和也受路径可见性影响，不保证连续 |
| [Popleteev，WPNC 2017 图 1](https://popleteev.com/static/pdf/2017/Wi-Fi%20butterfly%20effect%20in%20indoor%20localization%20-%20The%20impact%20of%20imprecise%20ground%20truth%20and%20small-scale%20fading_WPNC-2017.pdf#page=2) | 室内 Wi-Fi 在 14 × 14 cm 区域以 1 cm 步长实测到约 10 dB 变化 | 厘米级变化确实存在。该量级描述整个小区域，无法支撑 1 mm 内 41 dB 的硬跳变 |
| [RayLoc，校准与定位实验](https://arxiv.org/pdf/2501.17881) | 以实测 CSI 校准场景参数。5 GHz、20 MHz 设备实验；高斯核用于优化定位时的损失曲面 | 适合参考场景与实测对齐，不能以此论证应直接模糊评价图 |
| [Ruah 等，Calibrating Wireless Ray Tracing for Digital Twinning](https://arxiv.org/abs/2312.12625) | 区分功率轮廓与复信道校准，建模和估计射线追踪的相位误差 | 公式正确仍需检验几何和材料误差对相位的影响 |

[NVIDIA 绕射教程开篇](https://nvlabs.github.io/sionna/rt/tutorials/Diffraction.html)指出，纯几何光学在反射阴影边界或入射阴影边界会突然失去场分量。绕射场会影响过渡区。项目[主解](../../scripts/wifinav_radio_fast.py)启用直达、镜面反射和穿透，未启用漫反射，安装版本的绕射和自由边缘绕射默认关闭。[结构场景](../../scripts/audit_objectnav_ap_receiver.py)使用统一 12 cm 混凝土材质。因此不能只用快衰落解释所有线条，也不能承诺只开绕射就能修复。需要先确认边缘存在且适合求解，并检查扫描网格细缝、薄面、重复面及材料。几何可见性引起的跳变与[有限射线采样导致漏径](https://nvlabs.github.io/sionna/rt/tech-report/S3.html)也应分开测量。

## 载频相位的代码证据

服务器安装的 `sionna/rt/path_solvers/paths.py` SHA-256 为 `5ad56ec10f8587b39fa8db16be6b4264ebd2494ddee56b41224ee07d725b645c`。核对了[相同版本源码](https://github.com/NVlabs/sionna-rt/blob/v2.2.0/src/sionna/rt/path_solvers/paths.py)和 [Paths API](https://nvlabs.github.io/sionna/rt/api/paths.html)。`paths.a` 返回带通路径系数，`paths.cir(normalize_delays=False)` 才按各径时延转到等效基带，`paths.cfr` 再按基带频率求和。

设 $a_\ell$ 是带通系数，$\tau_\ell$ 是物理时延，$A_{m\ell}$ 是阵列响应，$\Delta f_k$ 是频偏。固定时刻的等效基带信道应按下式求和。

$$
H_{mk}=\sum_\ell A_{m\ell} a_\ell \underbrace{e^{-j2\pi f_c \tau_\ell}}_{\text{原式缺少此项}}\,e^{-j2\pi \Delta f_k \tau_\ell}.
$$

无噪功率为 $P_{tx}+10\log_{10}(\operatorname{mean}_{m,k}|H_{mk}|^2)$。若已用官方 CIR 系数就不再乘一次载频相位。模拟数据包定时偏移产生的每子载波公共相位要另外加，不能代替物理路径间相位差。单径时遗漏相位一般不改变功率，多径下会改变交叉项。

- [主解 powers](../../scripts/wifinav_radio_fast.py) 取 `paths.a` 后直接按 `FREQUENCIES` 合成，矩阵乘法 `array @ taps` 已在多径维求和，然后对 4 根天线和 64 个频点的模平方取均值。[频率定义与旧包级 simulate](../../scripts/audit_objectnav_ap_receiver.py) 的频偏为 −39.375 到 +39.375 MHz，没有 5.54 GHz 载频项。
- [困难点 power / extract](../../scripts/wifinav_ray_union.py) 用同样的带通系数和频偏。[困难点分组合并](../../scripts/wifinav_ray_convergence.py) 调用该功率函数。[旧 v2](../../scripts/wifinav_v2_rebuild.py) 调用上述 simulate，[随车重放](../../scripts/wifinav_body_radio.py) 沿用它的 taps。只修改某个 HTML 或主解函数会留下口径冲突。
- [前次复核](../experiments/wifinav_ap47_signal_2026-12-24.md)的 0.000231 dB 是旧式复算与原始数据之间的差值。此次用 Sionna 库的独立接口交叉检查，纠正对前次证据的解读。

## 同路径数值试验

Sionna RT 2.2.0，CPU LLVM。按展示页顺序中的 10 个不同场景，各用 NumPy seed 20261224 在已由主解算出有限读数的格点中抽 48 个，再从未选且原值在 −75 ± 3 dBm 内的格点抽 16 个。另用第 08 题的 13 个定向点，不合并计入这两组。每次求解只生成一组路径，在该组上比较当前公式、补全相位、官方接口与功率和。两组的绝对功率差如下。

| 采样 | 中位数 | P95 | 最大值 | >3 dB | ≥−75 变为低于门槛 | 低于门槛变为 ≥−75 |
|---|---:|---:|---:|---:|---:|---:|
| 480 个随机点 | 0.30 | 5.25 | 13.80 | 59 | 1 | 3 |
| 160 个门槛附近点 | 0.45 | 5.80 | 13.23 | 24 | 7 | 18 |

单接收阵元、不做额外去重，用未归一化的官方 CFR 为参照，修正复响应的相对二范数误差最大不足 0.00046。保持项目去重和虚拟阵列一致，用官方 CIR 加阵列、频偏作为另一条参照，修正功率最大差约 0.00150 dB。对同一 CPU 旧式求解移除包公共时偏并提升算术精度，功率最大差小于 0.00002 dB，不影响本次门槛统计。

独立比较 CPU 旧式与服务器存档，480 个随机点有 3 个偏差超过 0.1 dB，最大 7.22 dB。门槛组最大为 0.089 dB。尚未隔离后端、分批与路径发现差异。表格使用同一 CPU 路径，未将 CPU 与 GPU 差异计入公式影响。所选楼层经过挑选、困难补算点未在随机抽样范围，不能把翻转率外推为全体验证集的错误率。

## 第 08 题的两个独立反例

- **亮带。** 在 `QaLdnwvtxbs.L1:16`、AP 125、格点 (172,246) 处沿楼层 Z 轴每 1 mm 重新追踪，覆盖 −60 至 +60 mm。20 万、100 万射线两轮均只有 −15 至 +10 mm 的 26 个点达到 −75 dBm，强路径都是一次镜面反射。20 万时 +10 mm 到 +11 mm 的修正功率从 −64.73 跌至 −106.24 dBm，100 万时跌至 −105.74 dBm。20 万时原公式与修正式在整个截面上最多相差 0.122 dB，非相干功率和仍有 41.51 dB 的单步落差。可排除仅由画图、相位遗漏或相干干涉造成这条亮带。
- **恢复短段。** 仍用 20 万射线，只把原路线 B、C 两段的 6 个格点换成同批次修正功率。C 段 3 个点从 −74.47、−74.48、−74.60 降到 −79.87、−75.85、−75.14 dBm。最长连续弱段由 1.944 m 变为 2.452 m。100 万和 200 万时修正式也都使这条局部替换后的路线超限。这里只改变 6 个点，不是全图重算，不能推断固定 AP 下不存在其他达标路线。

## 下一步的验证顺序

1. 保留原始结果作为旧版对照。在隔离版本统一主解、补算和随车 CSI 接口。先做单径、两径相消与相长、包公共时偏、官方 CIR/CFR 以及 CPU/GPU 对照。主解和补算都要测。
2. 固定 AP 和几何路线，分别改变采样预算、绕射、几何清理与材料，逐点比较强径的反射面、遮挡边界、邻格变化分布、跨阈值率及恢复段。保持其他因素不变。用少量实际室内同频段轨迹校准尺度，避免只以视觉平滑作为判据。
3. 以修正复信道生成随车观测。可并行比较局部线性功率平均和路径非相干功率作为导航的稳健参考，但保留原始信道；同一路线用独立采样和偏移复核。不同功率定义必须分别校准弱区门槛。不要跨墙滤波。
4. 先在独立小批固定 AP 重算，确认路线排序。若主目标或信号公式变化，按同一冻结选址规则重评 5 cm 候选和 2 cm 精算，最后重建参考路线。几何任务和场景可复用，先导不当作独立最终验收。

## 复现与范围

服务器 `~/WiFiNav/runtime/diagnostics/wifinav_ap47_val1000_20261221_run01`，源数据 wave01、02、04、06、09 的冻结布局和 2 cm 分块。本机 `runtime/reports/wifinav_ap47_val1000_20261221/carrier_review/` 保留 `probe.jsonl`、`transect.jsonl`、`review.json`、`index.html` 和 `check.png`。采用[十场景导出时的模块路径](../experiments/wifinav_ap47_val1000_2026-12-21.md#十场景离线对照)，将本次工具目录放入模块路径或通过标准输入传输脚本及 CASES 常量。仅输出诊断文件，不改变主流程。

```bash
# 在已配置上述服务器模块路径的独立 CPU 环境分别运行，stdout 保存到本机
CUDA_VISIBLE_DEVICES="" nice -n 19 "$R" -P -B -u tools/wifinav_ap47_phase_audit.py > probe.jsonl
CUDA_VISIBLE_DEVICES="" nice -n 19 "$R" -P -B -u tools/wifinav_ap47_phase_audit.py --section > transect.jsonl
# 本机，使用同级 gallery10 与 sensitivity 中的原始导出、轨迹、13 点索引
python3 -B tools/wifinav_ap47_phase_summary.py runtime/reports/wifinav_ap47_val1000_20261221/carrier_review --html
```
