# WiFiNav 室内覆盖、弱区和同包 CSI 的仿真方案

2026-12-25，代码 `96a0d3801f65d163883f5785cd93cf7d0ef745c6`。关联[硬件与仿真方法调研](../references/wifinav_go2_wireless_2026-12-25.md)、[同包字段和双链试算](wifinav_ax210_pilot_2026-12-25.md)、[早期载频复算](wifinav_fc_scene_2026-12-24.md)。

**结论**　建议把整层的典型覆盖、空间波动、逐包信道分开算，用同一场景、频段、增益和接收机把它们联系起来。已验证第一层的数值连续性，第二层在公开办公室做过留出试验，第三层仍有数值不稳定。可以用第一层做可视化和候选路线初筛。正式弱区、实际丢包与 CSI 定位尚不能验收。AP47、原几何最短路、正式标签及服务器任务均未改动。这次没有重估 47% 或千题有效率。

## 一、整层覆盖

实验用 HM3D 小楼层 `bCPU9suPUw9.L1` 的 AP 42。与载频复算的独立小楼层一致，另一个场景的第 08 题路线不在本试验内。AP 高 1.60 m，接收高 0.60 m，发射功率暂定 15 dBm。[目标波形](../../configs/wireless/go2_ax210_vht80_pilot.json)中心频率 5.210 GHz。AP 位置、所有 29,262 个可走点和 2 cm 间距固定，接收点是三维坐标，二维图只用于展示。仅使用语义结构网格，未建立家具、人体或机器人外壳的完整电磁模型。

### 如何处理墙边和门口

[多墙模型](https://help.altair.com/winprop/topics/winprop/user_guide/proman/propagation_models/indoor_empirical_models_cost_multiwall.htm)提供按穿越的隔断估计损耗的思路。[ITU-R P.526](https://www.itu.int/rec/R-REC-P.526-16-202511-I)给出菲涅耳区和绕射背景。本次自定义部分遮挡近似，标准没有规定以下采样权重、合并距离或求平均方法。

1. 在长度 D 的每条收发链路上，令 t 为距发端的相对距离。用第一菲涅耳区近似半径 `R(t) = sqrt(λ D t(1−t))` 设横截面尺度，两端为零。以 10 m 为例，5.21 GHz 中点 R 约 0.38 m。
2. 在单位盘内取 192 个固定的斐波那契螺旋样本，截断二维高斯权重对应 σ=R/2。沿 t=0、0.2、0.5、0.8、1 连接各自的偏移点。每条折线只检测结构遮挡。以直线为独立对照，不参加平均。每个位置独立计算，未在栅格上模糊、插值或跨墙传播邻点数值。
3. [三维求交程序](../../tools/wifinav_screen_probes.py)合并沿折线间隔 ≤20 cm 的连续交点，跨线段保留同组。组内由墙、门、窗顺序确定类型，可能把两片近邻隔断合为一片。该层 192 组样本中最多穿过 3 组墙和 2 组门，未检出单独的窗组。窗材在此没有得到验证。
4. [损耗与整图程序](../../tools/wifinav_coverage.py)以 [ITU-R P.2040](https://www.itu.int/rec/R-REC-P.2040/en)材料模型为参考，按服务器 Sionna RT 2.2.0 材料参数和空气、介质、空气的法向平板透射计算。可对照 [Sionna 电磁学公式](https://nvlabs.github.io/sionna/_modules/sionna/rt/utils/electromagnetics.html)。12 cm 混凝土、4 cm 木门、6 mm 玻璃对应 15.885、1.344、3.331 dB。厚度和材质是先验假设。实际 AP 天线、增益、入射角、室内反射及墙体构成仍会影响结果。

```text
μ(x) = Pt − 20 log10(4π D / λ) − ∑c Lc · mean_probe Nc(x)
```

Nc 是每个探针穿过的 c 类隔断组数，μ 是 dB 域的典型趋势。探针不代表独立到达路径，不能当作复振幅叠加。另做了先换算成线性透射率、平均后转回 dB 的对照。两种都是近似，选择 dB 趋势用来描述场地平均损耗，未根据有效题比例调参。

### 同一楼层的结果

固定 57,047 对横竖相邻点，只统计双方有值的位置。各项单位为 dB，弱点严格小于 −75 dBm。

| 模型 | 相邻绝对差 P95 | 最大值 | 差 ≥10 dB 的对数 | 弱点数 |
|---|---:|---:|---:|---:|
| 此前 5.54 GHz 载频修正后四天线相干功率 | 6.55 | 25.19 | 1,063 | 658 |
| 5.21 GHz 单线多墙 | 0.08 | 15.94 | 433 | 2,806 |
| 5.21 GHz 部分遮挡，192 次 | 0.57 | 2.91 | 0 | 1,572 |
| 5.21 GHz 部分遮挡，768 次 | 0.53 | 2.78 | 0 | 1,575 |
| 5.21 GHz 平均线性透射率，192 次 | 0.52 | 6.71 | 0 | 1,170 |

第一行频率、阵列和观测量都变了，只作直观对照。第二、三行隔离了遮挡处理的影响。突变分摊到较宽的过渡带，P95 因此有所增加。真实多径可以带来厘米级衰落，不以消除所有相邻差异为优化目标。

- 与独立直线遮挡检测相比，直达可见性分歧为 0。场景、AP、接收点共同旋转 90° 或 37°，全部探针计数逐项一致，趋势值最大变化低于 3×10⁻¹⁴ dB。192 与 768 次相差 P95 0.150 dB、最大 0.396 dB，弱点标签变化 33 个，交并比 97.92%。
- 假定混凝土厚度分别为 10、12、15 cm 时，弱点数为 **0、1,572、4,240**。当前最需要的是现场标定。没有现场参数时可公开报告多个材料假设下的判定区间，不能选一个最有利于改线比例的厚度。
- 服务器 LLVM CPU，3 个线程，原方向 192、768 次分别用时 8.54 和 27.94 秒，从求交循环开始计到压缩文件写完。未计加载结构、后处理、逐点多径、轨迹求解和标定。无法由此推算相同精度 CSI 的提速倍数。

## 二、用真实数据检查平滑度和弱区

### 办公室的几何与空间波动

[CampusRSSI](https://github.com/jinyi-yoon/CampusRSSI/tree/ebec1ee0c5662d95f37d073101cedbd82b57f568) 的 High-Obs，参考 Yoon 等 GAN-Loc（SECON 2024）与 You 等 CollageMap（PerCom 2025）。2.4 GHz，30 cm 网格，10 台 AP，平板测量。按平面图近似描出走廊边界与隔间，将横截面投影到水平面，假设墙为竖直薄面。真实高度和家具位置未知。没有将 HM3D 的材料系数搬到这里。

[评测程序](../../tools/wifinav_campus_holdout.py)从 195,453 行去除 32 行越界坐标。每位置至少 10 条读数，保留 908 个位置，按 AP 和位置取中位数，距离须大于 1 m。依次整台留出，用另外 9 台最小二乘拟合截距、距离指数及适用的两类穿墙损耗。共同测试 8,761 个 AP 与位置组合。不同折共享同一办公区，不能据此声称能跨楼迁移。

| 模型 | MAE / dB | RMSE / dB | 678 个弱点中命中 | 误报 |
|---|---:|---:|---:|---:|
| 仅距离 | 5.118 | 6.471 | 0 | 0 |
| 单线多墙 | 4.549 | 5.777 | 83 | 7 |
| 部分遮挡 | 4.528 | 5.758 | 109 | 10 |

加入隔断带来主要收益。部分遮挡相对单线的 MAE 仅低 0.021 dB，不能宣称显著提高准确性。进一步按横竖相邻的 16,266 对 30 cm 点比较，位置相邻不保证能直接走通。测量混合了设备、时间与传播差异，不能把所有起伏归为多径。

每折只在另外 9 台上计算拟合残差 e 的总体均方 v 与相邻半方差 γ。令 `ρ=clip(1−γ/v,0.01,0.99)`，`ℓ=−0.30/log(ρ)`，用 `K(d)=v·exp(−d/ℓ)` 做空间相关高斯残差模型。对每个 AP 在整张图上联合采样，固定随机种子 86，重复 64 次。每次生成的场应在同一场景中固定。实测分辨率不足以外推到 2 cm，更不能每走一步独立加噪。

| 30 cm 邻点绝对差 | 中位数 / dB | P95 / dB | ≥10 dB |
|---|---:|---:|---:|
| 实测 | 4.00 | 12.00 | 1,563 / 16,266 |
| 仅覆盖趋势 | 0.36 | 1.65 | 0 / 16,266 |
| 趋势加相关残差 | 3.95 | 11.48 | 90,961 / 1,041,024 |

训练时使用了相邻二阶统计量，因此这项验证衡量相邻波动分布在留出 AP 上的再现性。单次随机图无法恢复某个具体房间的真实弱点。64 次模拟弱点总数中位数 610.5，5%～95% 分位约 545～670，仍低于实测 678。未经现场校正时，模型给出低于阈值的概率，二元 Brier 分数由直接阈值的 0.0661 降至 0.0546，越低越好。若将概率 ≥10% 都当风险提示，命中 471 个，同时误报 1,436 个。低阈值不宜直接用于路线验收。

**现场校正单独评估。** 每个目标 AP 额外提供横纵网格编号均为偶数的测点，间距 0.60 m，合计 2,252 个 AP 位置组合。根据相同的协方差条件化残差，仅在另 6,509 个位置上比较，503 个弱点。原始拟合和协方差仍不使用留出 AP。两行均以预测中位数 <−75 dBm 判弱，Brier 使用预测概率。

| 相同测试位置 | MAE / dB | 真阳性 | 假阳性 | 漏报 | Brier |
|---|---:|---:|---:|---:|---:|
| 未用本 AP 实测 | 4.54 | 80 | 8 | 423 | 0.0544 |
| 已用本 AP 的部分实测 | 3.68 | 242 | 85 | 261 | 0.0387 |

### 另一组 5 GHz、80 MHz 实测

[Sugandha、Debnath、Mostofa 的 Mendeley Data v1](https://data.mendeley.com/datasets/6x9xnbn6yr/1)，DOI 10.17632/6x9xnbn6yr.1，CC BY 4.0。[复算程序](../../tools/wifinav_rss_holdout.py)校验两份原始表的 SHA-256，提取数值、重新划分并汇总。两台 AP 共 1,628 条，距离大于 1 m 的 1,618 条参与测试。0.80×0.74 m 网格。没有对应的三维场景，此处只测对数距离模型加局部残差校正。利用训练集内各 AP 的半方差函数拟合公共指数协方差和独立噪声项，分 AP 预测残差，两台 AP 使用相同的空间留出规则。

| 位置划分 | 训练 / 测试 | 距离模型 MAE | 加残差校正 MAE |
|---|---:|---:|---:|
| 横纵网格编号均为偶数的位置作锚点 | 407 / 1,211 | 3.38 dB | 1.35 dB |
| 整块留出 x≤22.4 且 y≥9.62 m | 1,164 / 454 | 2.77 dB | 2.60 dB |

分散布点对附近预测帮助明显，整块未测区域收益小。两组公开实验均未证明本项目 5.21 GHz 的同点功率或 2 cm 弱区准确性。

## 三、与同包 CSI 对齐的实现边界

采用 [AX210 试算](wifinav_ax210_pilot_2026-12-25.md)的 5.210 GHz VHT80 波形。目标设备为一台 x86-64 主机接 AX210NGW 和两根同极化天线，先检查普通关联 AP 的下行数据。[PicoScenes 帧结构](https://ps.zpj.io/manual/matlab.html)允许在同一条记录中寻找强度与 CSI。原始网卡 CSI 可能带自动增益、量化及驱动缩放，不直接用其模平方充当绝对 dBm。

1. **整层与路线候选。** 用三维部分遮挡获得 μ。实测后拟合发射功率与天线合并偏置、距离和材质损耗，避免把包含穿墙影响的经验距离指数与完整墙损重复相加。按设备、频段和环境标定空间慢变化。若要随机化，按一次部署抽取并记录 AP 发射设定，同一布局内固定。实际功控和波束赋形另记。禁止逐点调整功率来消除条纹。
2. **轨迹逐包。** 对实际要用的路线和对照区域运行 [Sionna RT PathSolver](https://nvlabs.github.io/sionna/rt/tech-report/S3.html)。处理绝对时延、载频相位一次、双天线位置和实际子载波。若路径解可靠，可将大尺度增益与归一化多径分开。实测拟合慢变化时，先扣除已被多径模型解释的部分。办公室 30 cm 的总残差不能叠加到现有 CSI 上，否则容易重复计算衰落。
3. **接收机。** 从同一个复信道出发，分别生成带设备偏置的强度和含接收机误差的 CSI。逐链平均线性功率后换算 dBm。校准网卡的跨链合成方式、噪声底、相位偏置、时钟、量化和收包概率。按发送序号与接收时刻对齐位姿。未收到、驱动漏采或元数据异常分开记录，不能补成正常包。全知地图只用于离线评估，模型在线只能用已走过的历史观测。
4. **正式验收。** 在有实测几何的房间选择直视、门口、拐角与隔墙剖面，标出真实 AP 和天线位置。先在静止点重复采集，再沿同一路线多次走行，含重启和转向。用整间房、一台 AP 及整条轨迹做独立留出。报告平均误差、P95、相邻差分布、弱区命中和误报、最长弱段、包丢失、双链相位误差与方位歧义。实测重复走行给出容许误差基线。确认收发时间可对齐和数值稳定，再固定版本复算小批新楼层。保留既有 −75 dBm、最长连续 2 m 的判据作对照，不用平滑图直接替换逐包或原版判定。

### 已做的双天线幅度校正试验

在两段特选剖面共 78 个位置，使用同一个位置的非相干路径功率归一，再施加趋势增益。干净接收功率和 CSI 共享同一增益，未强制单包强度等于趋势。仅在有路径的位置适用。

```text
G(x) = 10^((μ(x) − Pt)/10)
H′(x) = H(x) sqrt(G(x)/∑p |a_p(x)|²)
Pclean = Pt + 10 log10(mean_RX,tone |H′|²)
```

场景、收发位置与阵列共转 90°，同点绝对差超过 3 dB 的点由 29/78 变为 14/78，P95 从 11.59 降到 5.24 dB，最大差从 19.21 降到 9.73 dB。标量缩放只改振幅，保留相对相位，无法修正漏径、错误角度与不稳定干涉。强度图的旋转一致性不能替代 CSI 的旋转验证。该试验不提供真机精度或收益证明。

## 四、复算与产物

本机 Python 3.9.6、NumPy 2.0.2，服务器基础提交 `96bdaab`，Sionna RT 2.2.0、Mitsuba LLVM。没有训练模型，模型 revision 不适用。原场 SHA-256 标识 `97ee603975ecc850ce8dd18d409eedd54000799522ea30028cbfc6324e891b11`。本地 `runtime` 和服务器原始产物均不提交。

**已有整层输入的服务器。** 复用[前一轮环境](wifinav_ax210_pilot_2026-12-25.md)中的 R、D、AP47 PYTHONPATH。D 是 `~/WiFiNav/runtime/diagnostics/wifinav_fc_scene08_20261224_run01`，T 是本次代码根目录。可顺序复算到新目录，turn=0、1、2 分别为原方向、90°、37°。本次归档的脚本与提交版仅注释有差异。

```bash
J=$(mktemp -d /dev/shm/wn-cover.XXXXXXXX)
cp "$T/tools/wifinav_screen_probes.py" "$J/screens.py"
export CUDA_VISIBLE_DEVICES='' WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for spec in '0 192' '1 192' '2 192' '0 768'
do
  read -r turn count <<< "$spec"
  nice -n 19 "$R" -P -B -u "$J/screens.py" "$D/floor" "$J" "$turn" "$count" > "$J/s$turn-$count.log"
done
```

本次 `D/screen_probes_1225.zip` 共 9 项，含 4 份计数、4 份日志及脚本，SHA-256 `d8c3697af43b802b7edabe3fe28f4f0e3951bc7bb72aa47ef017e1b6dd7c9f03`。本机与服务器校验一致，逐项核验后已清理服务器本次临时目录。

**本机复算。** 以下在项目根目录执行。需要已有的 `carrier_scene08` 下 `scene/signals.npz`、`signal/lines.npz`、`ax210/` 的原向与 90° 逐径 JSON 及 pilot0/1.npz，另将上述 ZIP 放入 `coverage/`。两个公开数据评测可独立运行。仅在本机生成含实测位置汇总的离线对照页。

```bash
C=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/coverage
mkdir -p "$C"
T=$(mktemp -d)
curl -fLsS https://data.mendeley.com/public-api/zip/6x9xnbn6yr/download/1 -o "$T/men-data.zip"
unzip -j "$T/men-data.zip" '*.xlsx' -d "$T"
git clone https://github.com/jinyi-yoon/CampusRSSI.git "$T/CampusRSSI"
git -C "$T/CampusRSSI" checkout --detach ebec1ee0c5662d95f37d073101cedbd82b57f568
export OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python3 -B tools/wifinav_rss_holdout.py "$T" > "$C/holdout.json"
python3 -B tools/wifinav_campus_holdout.py "$T/CampusRSSI" "$C/campus-view.json" > "$C/campus.json"
unzip -n "$C/screen_probes_1225.zip" -d "$C"
PYTHONPATH=scripts:tools python3 -B tools/wifinav_coverage.py "$C"
PYTHONPATH=tools:scripts:tests python3 -B -m unittest test_wifinav_coverage test_wifinav_ax210 test_wifinav_rotation test_wifinav_ray_union test_wifinav_channel
```

已从独立工作树复算，`campus.json`、`campus-view.json`、`holdout.json` 及 `results.json` 逐字节一致。26 项测试通过。另有 `coverage.npz`、`sensitivity0.npz`、`sensitivity1.npz`、`index.html`。离线 Chromium 检查六种对照、三种视野、弱区显示、剖面、10 个留出 AP 和 390 像素窄屏。

## 五、能否直接用来判路线及后续用时

2026-12-25 追加，代码 `098f48b3a1864278c80922291cce61d6a60519b8`。沿用上文的公开办公室数据、AP 留出划分与旧日志，仅作本机复核，没有新增服务器任务。

**绝对值接近程度。** 公开 2.4 GHz 办公室的 8,761 个 AP 和位置组合中，未使用目标 AP 读数时，5,536 个误差不超过 5 dB（63.2%），8,006 个不超过 10 dB（91.4%）。各 AP 的 MAE 从 3.69 到 7.48 dB。相同 6,509 个留出位置上，加入目标 AP 的部分现场测点后，误差不超过 5 dB 的比例从 63.4% 升到 73.3%，绝对误差 P95 从 11.61 降至 9.39 dB。这里的办公室几何来自人工近似的平面图，墙损由其他 AP 拟合。不能将该误差当作 HM3D 5.21 GHz 默认参数的精度。

**连续弱段。** 在每台 AP 的测试网格按横竖方向取完整直线。移除落在近似隔断上的中心点，在缺测或穿过隔断处断开，只保留至少 8 个点的极大连续剖面。连续 8 个中心点严格低于 −75 dBm 时，首尾跨度至少 2.1 m。横纵剖面可共享位置，不能视为独立机器人轨迹。这里没有 2 cm 走行数据，也无法验证项目的 5 cm 恢复规则。

| 剖面范围 | 剖面数 | 实测超过 2 m | 命中 | 漏报 | 误报 |
|---|---:|---:|---:|---:|---:|
| 全部，未使用目标 AP 读数 | 1,014 | 36 | 7 | 29 | 2 |
| 剔除含任何校准点的整条剖面，校准前 | 482 | 15 | 3 | 12 | 1 |
| 同上，使用其他位置的现场测点校准 | 482 | 15 | 12 | 3 | 10 |

校准后命中的 12 条仅来自 AP 0 和 1，AP 4 的 3 条仍全部漏掉。阳性少、环境相同，不能把检出比例外推为新房间的性能。建议保持 AP47 和既有判分不变，先在有真实几何的 5 GHz 房间做留出路线重复走行，比较误报、漏报和路线优劣排序，尤其要测未参与标定的 AP 与房间。

**分步时间。** 同一小层 AP 42 的旧 CPU 多径任务日志含 183 块共 29,262 点，最长工作进程累计 728.4 秒（先 8 后 12 个进程，每进程 2 线程）。新 CPU 3 线程覆盖探针为 8.54 秒，约为前一数值的 1.17%。工作量、频率、并行度和起止口径不同，新方法省去了整图逐径输出。两数之比约 85，只用于比较两条处理流程的数量级，不能作等价仿真、GPU 或千题端到端加速比。已有多径缓存时重合成也很快，见[同层缓存复算](wifinav_fc_scene_2026-12-24.md)。

固定传播几何、频率和高度后，缓存每个接收点的平均穿墙计数和自由空间项。仅重算三种假定墙厚的损耗、整层向量与阈值计数，本机 Python 3.9.6、NumPy 2.0.2，预热 99 次，随后 10 组各 99 次，每张图的组均值中位数约 0.040 ms。已核对三张图逐点误差小于 1e−9 dB 及弱点数一致。此微基准不含读盘、特征提取、出图、优化路线、CSI 与轨迹采集。仅改变发射功率可直接对 dBm 向量加常数。移动 AP、改变网格、频率或实际墙体几何需要重算相关几何特征。

[检查程序](../../tools/wifinav_coverage_checks.py)读取上文生成的 `campus-view.json` 与 `campus.json`，核对四位小数舍入对阈值的影响。附加 `--timing` 时要求保留同层的旧 worker 日志、探针日志和缓存。输入 `campus-view.json` SHA-256 为 `4997527ec9bf7107b01da61bf3f62c965344dfe25db31232aa1c6896efa9e69a`。30 项测试通过。

```bash
C=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/coverage
PYTHONPATH=tools:scripts OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 python3 -B tools/wifinav_coverage_checks.py "$C" --timing > "$C/office-checks.json"
PYTHONPATH=tools:scripts:tests python3 -B -m unittest test_wifinav_coverage_checks test_wifinav_coverage test_wifinav_ax210 test_wifinav_rotation test_wifinav_ray_union test_wifinav_channel
```

## 六、同点读数波动与模型偏差

2026-12-25 复核，代码 `5b6a1a956212f4721294c355ea5a6339a79167f4`。本机[复算入口](../../tools/wifinav_repeatability.py)。沿用第二节 [CampusRSSI High-Obs](https://github.com/jinyi-yoon/CampusRSSI/tree/ebec1ee0c5662d95f37d073101cedbd82b57f568) 公开数据。第 2、5 节为按原文件行数汇总的版本。本节优先用于判断重复测量波动。

原文件共 195,453 行，有效坐标 195,421 行。按时间字段、坐标及十台 AP 的全部测量字段精确去重，保留首次出现的 38,443 行。同点不同时刻的相同功率值仍保留。不能把保留下来的读数视为相互独立的物理采样。每位置至少 10 行，保留 907 个位置，每个位置的记录数中位数为 44。沿用距离超过 1 m 的条件，重新进行逐 AP 留出拟合，得到 8,752 个 AP 与位置组合。以下对每个组合等权。

| 平均绝对差 | 数值 |
|---|---:|
| 同点所有不同行两两配对 | 3.76 dB |
| 单次读数与同点全部读数中位数 | 2.56 dB |
| 按文件顺序分两半，各取中位数再比较 | 2.29 dB |
| 未见目标 AP 的预测与两组中位数分别比较后平均 | 4.71 dB |
| 同一预测与全组中位数 | 4.53 dB |

文件顺序无独立时段保证，数据集混合了设备、行人及环境差异。上述统计不用于估计纯电子噪声，也不能将几个平均绝对差相减来分解噪声。2,468/8,752 个组合的预测同时比两组中位数高出 5 dB 以上，或同时低 5 dB 以上。相同 6,500 个未作校准的位置上，加入目标 AP 的其他测点后，这一数量从 1,815 降至 1,229，预测与全组中位数的平均绝对差从 4.54 降至 3.68 dB。需区分持久的地点残差与每次经过时变化的读数。

去重后按第五节重算。全部 997 条剖面中实测超限 36 条，预测命中 7 条、误报 2 条。排除校准点后剩余 465 条，校准前后均对照这 465 条。实测超限 15 条，命中仍从 3 增至 12，误报从 1 增至 10。另见[原四天线整屋旋转复核](wifinav_rotation_2026-12-24.md)，6,721/29,262 点相差超过 3 dB，表明旧解有数值敏感性。两种模型的最终优劣需要同场地、同设备和相同观测口径的独立实测。

```bash
# T 沿用第四节的公开数据目录，原表只读
C=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/coverage
OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 python3 -B tools/wifinav_repeatability.py "$T/CampusRSSI" > "$C/repeat.json"
PYTHONPATH=tools:scripts:tests python3 -B -m unittest test_wifinav_coverage_checks test_wifinav_coverage test_wifinav_ax210 test_wifinav_rotation test_wifinav_ray_union test_wifinav_channel test_wifinav_repeatability
```

两个工作目录复算 JSON 逐字节一致，32 项测试通过。未调整 AP、传播或正式计分。
