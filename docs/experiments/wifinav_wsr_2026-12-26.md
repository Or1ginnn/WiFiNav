# 室内 5.54 GHz 走行数据上的三种寻径方法

2026-12-26 · 第一阶段独立实验 · 代码基线 `53e41bc` · 服务器主树 `96bdaab`

**结论**　统一天线和传播条件后，三种实现的 RSSI 误差均约 3.79 dB。跨布局沿用校准值，误差升至 7.51 dB。此轮不更换项目求解器，保留千题原数据。没有核实到同时满足已知 AP 发射功率、完整室内几何、移动接收端和 5 GHz 同步 RSSI、CSI 的可直接使用数据集。以下是一间真实实验室的直视对照，无法据此验收已知发射功率下的绝对链路预算。

## 样本与约束

- [Harvard WSR 数据集](https://github.com/Harvard-REACT/WSR-Toolbox-Dataset/tree/7c8cb67c8dff9553e39f65552c0de4bf427ba42c) 提供场地照片和俯视图、三维发射位置、OptiTrack 轨迹、同包 RSSI、AGC、复数 CSI 和接收时刻。[原始配置](https://github.com/Harvard-REACT/WSR-Toolbox-Dataset/blob/7c8cb67c8dff9553e39f65552c0de4bf427ba42c/config_files/dataset.json) 标明信道 108。[论文](https://swarunkumar.com/papers/wsr-iros2022.pdf) 的 2 dBi 是天线增益。发射端为固定机器人无线节点，发射功率、实际方向图和射频链增益未核实。5.54 GHz、20 MHz、Intel 5300 与项目目标 5.21 GHz、80 MHz、AX210 有差异。
- [P2SLAM](https://wcsng.ucsd.edu/p2slam/) 更接近导航设备，提供路由器坐标、同步接收功率、复信道、定位和激光数据。[论文](https://dineshb.ucsd.edu/files/p2slam.pdf) 报告信道 36 和 80 MHz。需个人登记同意使用条款，未代填，公开资料未核实逐台发射功率。官网 6.5 W 是设备耗电。[ETH CAEZ-WIFI](https://iip.ethz.ch/datasets/caez.html) 明确没有记录终端发射功率。
- [固定输入清单](../../configs/data/wifinav_wsr_5g.tsv) 覆盖 LOS Set A、B 各十个接收位置，每处按文件名取第一对同时间的接收记录和轨迹，另核验相应坐标文件。60 个上游 Git 对象全部逐个校验。核对作者两套默认真值输出的 294 条记录，TX2、3、4 的地址与位置对应一致。主实验不使用 NLOS、反向包或任何正式千题标签。

| 发射节点 | 布局 A 的三维位置（m） | 布局 B 的三维位置（m） |
| --- | --- | --- |
| TX2 | −2.42, 2.65, 0.72 | 2.60, 2.33, 0.66 |
| TX3 | 2.53, −2.65, 0.85 | −0.066, −3.12, 0.98 |
| TX4 | −3.73, −1.49, 0.35 | −3.61, 0.413, 0.39 |

## 怎样从记录得到可比数据

1. 对照 [WSR 的收包代码](https://github.com/Harvard-REACT/WSR-Toolbox-cpp/blob/main/src/WSR_Util.cpp) 解包。共 93,986 个完整包，末尾不足一包的字节共 2,574 个。90,043 包落在相应轨迹时间范围内。排序修正一次时间倒序，限定相邻定位记录间隔不超过 20 ms 后保留 20,729 包。该限制只约束插值跨度，设备实际同步误差未知。每个发射节点、布局、轨迹按时间顺序等序号间距取 48 包，共 2,880 包。每组最接近的校准和测试位置相距至少 22.78 cm。
2. [Intel 5300 接收功率](https://github.com/dhalperi/linux-80211n-csitool-supplementary/blob/master/matlab/get_total_rss.m) 对非零链的线性功率求和，转 dB 后减去 44 和 AGC。所有完整包的链 A 都处于最强档，首路排列均指向 A。CSI 取 A 链 30 个频点，按 [802.11n 20 MHz 分组](https://github.com/citysu/csiread/blob/master/csiread/utils.py) 取子载波索引乘 312.5 kHz。不对其他接收链做阵列相位断言。
3. 对照[原场地图](https://github.com/Harvard-REACT/WSR-Toolbox-Dataset/blob/7c8cb67c8dff9553e39f65552c0de4bf427ba42c/figs/Dataset-1.png) 的六个发射标记拟合平面坐标。六点最大配准残差约 0.34 m，仅反映标记配准。用轴对齐的七片墙、地面和顶面近似实验室，保留通道。层高 3 m、板厚 0.12 m、相对介电常数 5.31、电导率 0.1 S/m 均为假设。家具和精细散射体未复原。额外只将 y 正向外墙移远 5 cm，复用原校准值。
4. 统一计算直达和至多二次镜面反射，关闭折射、漫反射和绕射。各向同性单阵元，单位竖直极化。输出无量纲复信道，参考发射功率取 0 dBm，仅用于定义单位，真实功率未知。按频率对 |H|² 求均值再转 dB。每种方法每个发射位置只用 L1–L5 的 240 包拟合一个实测减预测的中位偏移，吸收功率、设备、天线和模型偏差。保持该偏移，在 L6–L10 共 1,440 个独立留出包上评分。相邻包有相关性。跨布局对照只用 A 的 L1–L5 估计三个偏移，直接测试 B 的 L6–L10，共 720 包。
5. CSI 幅度按每包自身均方根归一化。两处实测零值不参与幅度和相应相位比较，保留 43,198 个有效幅度值。取两侧间隔各 2.5 MHz 的三频点，用复乘和共轭消除公共相位和线性时延，比较 18,718 个二阶相位差的最小圆周角误差。该项不衡量绝对相位、到达时刻或天线间相位。频域起伏为各包有效频点幅度 dB 标准差的中位数。

## 结果

| 方法 | 逐包 RSSI MAE | 逐段均值 MAE | 相对幅度 MAE | 相位二阶差 MAE | 频域起伏 | 跨布局 RSSI MAE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 固定功率预测 | 3.123 | 2.000 | 2.288 | 28.537° | 0.000 | 7.739 |
| Friis 直达 | 2.934 | 1.495 | 2.288 | 28.537° | 0.000 | 8.770 |
| Sionna RT 2.2.0 | 3.787 | 2.276 | 2.683 | 28.951° | 1.169 | 7.512 |
| WiTwin Channel 0.6.0 统一极化 | 3.788 | 2.277 | 2.682 | 28.946° | 1.168 | 7.510 |
| 官方锥体相交函数加项目镜像精算 | 3.788 | 2.277 | 2.682 | 28.946° | 1.169 | 7.510 |
| WiTwin 原始竖直投影，单列 | 3.699 | 2.269 | 2.668 | 28.929° | 1.209 | 7.428 |

除角度外均为 dB。30 组发射点与测试轨迹分别求均值，再计算绝对误差的平均值。原版 WiTwin 对全局竖直向量做横向投影，高差会改变幅度。主对照逐径去除两端的投影长度，不使用实测信号调整角度。原始版的微小优势不能归因为寻径算法。

- **RSSI**　轮流整段留一、用另外九段重估偏移时，2,880 包上直达为 2.796 dB，统一极化的三路均为 3.465 dB。跨布局时三路在 TX2、TX3、TX4 分别约 3.77、3.63、15.13 dB。TX4 的 Sionna 校准偏移从 +0.91 降至 −17.07 dB。功率设置、接收状态或未复原遮挡均可能参与，无法由这一差值倒推实际调功。
- **CSI**　实测频域起伏为 2.331 dB。三路均低估起伏，直达模型则完全没有幅度起伏。平坦曲线的逐频点误差虽然较小，仍无法重建真实频率选择性。现有单链测量也不能验证项目双链相位。
- **数值稳定性**　同一简化场景，Sionna 每次 20 万采样，种子 86 与 731 在 2,880 点上的径数全部相同，最大复系数差小于 2×10⁻¹⁸。与体素锥原型比较，Sionna 有 30 点径数不同，逐点宽带功率平均绝对差 0.0042 dB。移动一面墙 5 cm 后，三路功率改变量绝对值的均值约 1.73 dB，P95 约 4.85 dB。不能把简化场景结论外推到启用绕射和高阶反射的 HM3D。
- **第三路的范围**　使用 [NimbusRT vct 分支的 Cone::Intersect](https://github.com/nvaara/NimbusRT/blob/689e721a09b74c1b7f22ff37801373e8edb4d570/_C/VCT/VCT-Common/VCT/Intersection.hpp) 在 GPU 上筛选候选，项目代码求镜面反射点、可见性、极化与有限厚度介质反射。主场和扰动场共 5,760 个位置实例，精算后 132,716 条路径。官方相交函数与纯 Python 筛选得到的有效路径几何哈希和复信道均一致。完整点云求解器配置遇到缺少 OptiX 8 SDK，未运行该部分。结果文件中 `vct_kernel` 是官方核组合，`nimbus` 是纯 Python 自检。
- **决定**　先核查 TX4 两组的发射与接收记录。下一次正式选择应实测确认 AP 固定发射电平与天线方向、材料和遮挡，按位置和功率独立留出，同时覆盖门口、转角和穿墙。把实测硬件的频率响应、噪声底与传播多径分开比较。本轮不调整正式数据，不把 3.79 dB 当成目标设备精度。

## 复现

服务器目录 `~/WiFiNav/runtime/diagnostics/wifinav_three_rt_20261226.H5TrWT9e/`。本机离线报告及摘要在 `runtime/reports/wifinav_wsr_20261226/`。服务器保留原始输入、文件清单、每个场景的坐标与哈希、校准及评分、CUDA 验证和隔离依赖清单。结果摘要 SHA-256 为 `d98848e2ed947ab019d89163b24189b5842ebfd98f4b459f6a34ec517622556b`。提交标识见服务器 `run_record.json`。

在项目根目录将 `V` 设为独立实验目录。按清单将 WSR 固定版本的各输入保存到 `$V/raw/<清单路径>`，运行准备和验收。下列命令分别在对应环境执行，GPU 作业须先检查空闲情况并使用项目锁。Sionna 使用 cuda_ad_mono_polarized、Mitsuba 3.9.1、Dr.Jit 1.5.0。WiTwin 使用 witwin 0.4.7 和 torch 2.10.0+cu128。VCT 指向上述官方 vct 源码，CUDA 12.4、RTX 4090。

```bash
cp configs/data/wifinav_wsr_5g.tsv "$V/files.tsv"
python -B tools/wifinav_wsr_probe.py prepare "$V"
export WIFINAV_RAY_VARIANT=cuda_ad_mono_polarized
python -B tools/wifinav_sionna_probe.py "$V"/scenes/*[234].json --out "$V/sionna"
python -B tools/wifinav_sionna_probe.py "$V"/scenes/[AB][234].json --out "$V/seed731" --seed 731
python -B tools/wifinav_witwin_probe.py "$V"/scenes/*[234].json --out "$V/witwin"
python -B tools/wifinav_witwin_probe.py "$V"/scenes/*[234].json --out "$V/witwin_iso" --normalize-vertical
python -B tools/wifinav_cone_probe.py "$V"/scenes/*[234].json --out "$V/nimbus" --verify
nvcc -std=c++17 -arch=sm_89 --shared -Xcompiler=-fPIC -I"$VCT/Dependencies/glm" -I"$VCT/_C/VCT/VCT-Common/VCT" tools/wifinav_vct_kernel.cu -o "$V/vct_kernel.so"
python -B tools/wifinav_vct_probe.py "$V"/scenes/*[234].json --kernel "$V/vct_kernel.so" --out "$V/vct_kernel" --verify --reference "$V/nimbus"
python -B tools/wifinav_wsr_probe.py score "$V"
python -B tools/wifinav_wsr_view.py "$V" "$V/compare.html"
PYTHONPATH=tools python -B -m unittest discover -s tests -p 'test_wifinav_*probe.py'
```
