# Go2 EDU 的同包 RSSI、CSI 采集与仿真选型

2026-12-25。适用于 WiFiNav 方案 B 的研究试验。已完成文献与工具核查、公开文件逐帧审计、单场景双天线剖面仿真。未购买或接入真机，尚未获得本项目设备的标定值。[实验代码、复算指令和结果](../experiments/wifinav_ax210_pilot_2026-12-25.md)。

## 1. 先用一张 AX210 验证一条完整链路

推荐小规模试用 Intel AX210NGW（M.2 2230、Wi-Fi 走 PCIe、2×2），两根同型号 5 GHz 天线，搭配一台可维护驱动和内核的 x86-64 采集机。首选 PicoScenes 的关联 AP 采集模式。已有 AX200 可以先用。目标是让机器人在正常连接实验 AP 时，从其下行帧同时保留接收强度、两路复数 CSI、帧标识与接收时刻。普通业务网卡的信号格、系统轮询 RSSI 和独立 CSI 文件不具备同包证据。[Intel 规格](https://www.intel.com/content/www/us/en/products/sku/204836/intel-wifi-6e-ax210-gig/specifications.html) · [PicoScenes 关联 AP 模式](https://ps.zpj.io/manual/scenarios.html) · [帧结构](https://ps.zpj.io/manual/matlab.html)

**购买前的主机检查。** 项目尚未核实这台 Go2 EDU 的机内主板、扩展坞型号、空闲插槽和配电。核实 M.2 Key E 兼容插槽引出 PCIe、固定孔位、两根天线的引线和散热。若只有 ARM/Jetson，优先外挂经验证的 x86 采集机，通过有线连接对接机器人里程计。先用现有兼容电脑做桌面验收，避免改动机器人控制主机。PicoScenes [安装说明](https://ps.zpj.io/manual/installation.html)列出 Ubuntu 22.04 系列、SSE4.2、内核更新和 Secure Boot 限制。该文档的部署路径不能直接套在 ARM 上。采购时核验实际软件版本、签名策略、内核和固件兼容性。[免费版和授权范围](https://ps.zpj.io/manual/features_pricing.html)覆盖所需的 AX210 关联采集，底层时钟等字段仍需单独核查。

| 选择 | 同一接收事件能得到什么 | 对本项目的判断 |
|---|---|---|
| AX210 / AX200 + PicoScenes | RxSBasic 的总 RSSI、分链 RSSI 和同帧 CSI。关联普通 AP 可以采集，实际可见的帧格式取决于链路 | 首选，先验证双链相位、时钟和帧率。已核验两份 AX210 历史记录 |
| AX210 / AX200 + FeitCSI | [公开帧格式](https://feitcsi.kuskosoft.com/csi_format/)含两路原始强度字段、子载波数、天线数和 CSI。工具提示部分导频数据质量差 | 开源备选。原始整数的单位和链序须另行验证。普通关联 AP 下的采集能力要实测，[相关讨论](https://github.com/KuskoSoft/FeitCSI/issues/22)本身不能证明可用 |
| ASUS RT-AC86U + Nexmon CSI / WiROS | [WiROS](https://arxiv.org/pdf/2305.13418)在移动机器人使用四接收天线、最高 80 MHz 的 CSI，包含阵列和相位标定流程 | 双链测向不足时的四链备选。体积、固件、安装和同包强度字段仍需验证。两张独立 AX210 的时钟和相位不能直接组成相干四元阵 |
| IWL5300 / QCA9300 | [PicoScenes 对旧卡的限制](https://ps.zpj.io/manual/scenarios.html)包括 5300 的特定测量固件仅能关联开放 AP，9300 依赖特定 HT sounding 帧 | 不适合作为本轮普通加密家用 AP 的默认接收端。限制仅针对该采集方案 |
| ESP32-S3 | [ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-guides/wifi-driver/wifi-vendor-features.html)可从 CSI 回调中的 rx_ctrl 获取接收强度和时间信息 | 可做低成本采集验证。[芯片规格](https://documentation.espressif.com/esp32-s3_datasheet_en.pdf)与本轮 5 GHz、双同步接收链目标不同 |

**双天线对算法的代价。** 一根水平基线只测到达方向在该轴上的投影。单径时，关于基线镜像的两个方向具有相同的阵元相位差。两根天线无法在单姿态唯一确定二维方位。建议固定在机身左右、等极化、同型号、等长馈线，保留相位中心、左右顺序和机体坐标外参。利用多姿态和已走过的轨迹联合估计，保留多峰和无解状态。移动合成孔径的思路可参照 [WSR](https://www.witechlab.com/papers/wsr-iros2022.pdf)，其收发条件与家用 AP 不完全相同。当前四元阵的定位成绩不能沿用给双天线。

## 2. 网卡采集与仿真要对齐的量

| 参数 | 本轮试算 | 接入真机的约束 |
|---|---|---|
| 发射端 | 普通 AP 的单有效空间流，以 VHT-SU、5 GHz、主信道 36、80 MHz 中心信道 42（5.210 GHz）为目标 | 先确认实验设备与当地允许的可用信道。固定 SSID 之外还须按 BSSID、方向、实际帧带宽、PHY 格式、STS 分组。固定 AP 带宽不保证每帧同带宽 |
| 接收端 | 两阵元，间距 27 mm，离地 0.60 m，竖直极化，阵列随整屋旋转 | 5.210 GHz 的半波长约 28.8 mm。27 mm 是试验设定，安装空间、互耦、机身遮挡、姿态与馈线相位需实测。收发高度及 AP 15 dBm 沿用旧假设 |
| OFDM | FFT 256，312.5 kHz 间隔，−122…−2、2…122 共 242 个占用频点，234 个数据频点 | [信道划分](https://www.mathworks.com/help/wlan/ug/valid-channel-number-and-bandwidth-combinations.html) · [VHT 子载波](https://helpfiles.keysight.com/csg/m9484/Content/WLAN/802%2011ac%20Signal%20Structure.htm) · [OFDM 参数](https://www.mathworks.com/help/wlan/ref/wlanvhtofdminfo.html)。242 是波形定义，实机用原始 SubcarrierIndex、导频与有效掩码，区分插值数据。HE 包、双流、不同带宽单独处理 |
| 通道张量 | 内部轴顺序为 RX × STS × tone，理想形状 2×1×242 | PicoScenes MATLAB 原始接口按 tone × STS × RX。不能把 2×2 网卡等同于每帧两条发射流。一个有效流可能包含 AP 的预编码、多发射天线和循环移位。记录 AP 模式并先控制波束赋形 |
| 采样来源 | 既有 HM3D 三维结构、2 cm 位置、无噪声复信道 | 真实机器人按包到达，不会恰好每 2 cm 一包。按接收时刻插值姿态，记录速度、时间误差和抖动。输出统一长度时保留缺测掩码 |

接收事件保留运行编号、帧序号、目标 AP 的本地代号、原始与主机时钟、格式、中心和主信道、帧带宽、MCS、STS、RX 数、子载波索引、复数 CSI、总 RSSI、分链 RSSI、噪声与增益字段（若有）、位姿和可用标记。原始记录仅本地保存，不向公开仓库上传 MAC、帧载荷或定位原始数据。按固定下行测试流序号核对收发和漏包，剔除无关 AP、信标或不同帧型的混杂。接收日志中缺一条记录也可能是采集漏帧，需用发送日志和驱动计数区分。RSSI 缺测不填零。

## 3. 现有仿真系统如何产生两类数据

| 体系 | 功率与 RSSI | CSI 的来源 | 对 WiFiNav 的用途 |
|---|---|---|---|
| [Sionna RT Radio Map](https://nvlabs.github.io/sionna/rt/tech-report/S4.html) | 对测量单元累计各径功率，不保留路径间干涉。可由发射功率和增益得到覆盖层 | 仅凭功率图不能还原相位、时延和天线间差异 | 候选的大尺度覆盖基线。投射样本数、格子大小、反射边界都影响结果 |
| [Sionna RT PathSolver](https://nvlabs.github.io/sionna/rt/tech-report/S3.html) 和 [Paths.cfr](https://nvlabs.github.io/sionna/rt/api/paths.html) | 同一复信道求模平方，在天线、实际频点上按已声明口径聚合 | 逐接收位置求路径系数、时延与方向，按阵列和各频率相干相加。要保存绝对增益并核对时延基准 | 本轮采用。用带通系数时仅补一次载频相位，不再对已转基带的 CIR 重复补偿 |
| WLAN Toolbox 的 [TGac](https://www.mathworks.com/help/wlan/ref/wlantgacchannel-system-object.html) / [TGax](https://www.mathworks.com/help/wlan/ref/wlantgaxchannel-system-object.html) | 可启用路径损耗、阴影和穿墙等大尺度项，需明确是否归一化路径增益和接收输出 | 统计多径信道作用于 WiFi 波形，接收端用 [VHT-LTF](https://www.mathworks.com/help/wlan/ref/wlanvhtltfchannelestimate.html) 等训练字段估计各流各子载波响应 | 可用于噪声、增益、信道估计误差和帧型对照。默认统计场景不直接等于某个 HM3D 房间 |
| [ns-3 Wi-Fi](https://www2.nsnam.org/docs/models/html/wifi-design.html) | 传播损耗、干扰、信噪比和接收错误模型结合决定逐包结果 | 默认 Yans 不做频率分解。Spectrum 具备频谱建模能力，仍须单独实现目标网卡 CSI 导出 | 适合后续验证连续弱区、真实业务丢包与时延的关系 |
| [DeepMIMO](https://deepmimo.net/docs/tutorials/1_getting_started.html) | 保存路径功率和传播参数，须明确发射功率和归一化口径 | 由路径、阵列和 OFDM 配置构造频域信道 | 适合检验信道张量构造，缺少特定网卡接收机读数的直接保证 |

同一位置的物理频响可以写成每条路径对每根接收天线和每个频率的复数贡献之和。本次代码将每个接收链在 242 个占用频点的模平方求均值，再在两链上取算术平均，用 15 dBm 加上该线性增益的 10 倍常用对数，得到无噪声功率代理。该口径既区别于两链功率之和，也区别于芯片报告的总 RSSI。真机需校准分链增益、总 RSSI 的合成方式、自动增益和 CSI 相位偏置。详见 [RSSI-CSI 联合测量实验](https://arxiv.org/abs/2203.12888) 和 [CSI 误差与处理](https://tns.thss.tsinghua.edu.cn/wst/docs/sanitization/)。

### 推荐实现顺序

1. **传播层。** 保留真实三维坐标和材料语义。先解决同布局旋转不一致、漏径与门墙建模。用校准后的距离与多墙模型或非相干射线图做覆盖候选，避免独立像素白噪声。基于已有绝对 RT 增益时不再叠加一次路径损耗。如选混合模型，仅以实测的慢变残差校正局部平均功率，在功率域拟合后对各路复数统一乘幅度系数。不能每点强制归一化，不能给缺失路径造相位。[射线校准研究](https://arxiv.org/abs/2312.12625)和 [RayLoc](https://arxiv.org/abs/2501.17881)分别提示几何相位误差和场景参数校准的重要性。
2. **接收层。** 相同的传播信道和包事件进入接收机。分别模拟设备报告的 RSSI 和 CSI 估计，校准总量与分链偏置、时间偏移、相位、量化、漏包和重启后漂移。训练时禁止把仿真器的无噪声全图、真实路径和 AP 坐标交给机器人。
3. **评测层。** 明确区分离线覆盖、同包观测和掉线风险。现有 −75 dBm、最长连续 2 m 的判据按原版本保留，待真机验证。若改为按空间窗口或中断概率计分，需要单独发布新口径并复验。用测试集的路线区分率反调传播参数会损害迁移判断。

## 4. 从桌面到 Go2 的验证顺序

| 阶段 | 试验内容 | 过关依据 |
|---|---|---|
| 先验证采集 | 一台兼容电脑、单张 AX210、两根天线、可控 AP。经有线的流量源向关联终端发送带序号的下行数据。在近、中、远位置和隔墙处重复，分别检查 20、80 MHz | 在实际采用的加密连接上核对成对 RSSI、CSI、双链非空、有效子载波、可用时间戳、包率、掉包、重试与延迟。无法配对或计时的记录不用于定位 |
| 再验证相位 | 已知 AP 位置，先直视、再门口和隔墙。转台或机器人每隔 30° 采一段，重启和重新关联后复测。固定天线顺序、线缆和装配 | 看双链相位差是否随方向可重复，在独立方位和行走轨迹比较仅 RSSI、双天线加位姿与可用的多天线参照，报告定位误差、置信度及无解率 |
| 装车后复测 | 采集机和机器人时钟映射，机身遮挡、站姿、行走、转身，和 AP 坐标一起测量 | 运动误差预算按速度乘时差计算。例如 0.5 m/s 下 20 ms 对应 1 cm 平移，另计偏航、里程与抖动。频率和对时取实测值 |
| 迁移验收 | 按房间或楼层划分拟合和盲测。用未参与拟合的房间、AP 和轨迹做直达、穿墙、门口和多次走行对照 | 比较 RSSI 偏差与 P95、弱区重合与最长连续弱段、每链频谱及相位差分布、丢包率、AP 定位与导航成功率。判断标准以真实重复走行的差异及导航需求设定 |

优先验证一套桌面硬件。若相位随重启或移动不可校正，或双天线加位姿仍无法满足定位要求，再转向四路共时钟接收端。现阶段不建议购买多张卡拼阵列，亦不建议直接替换千题真值。
