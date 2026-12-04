# 从空地图开始预测候选点 RSSI

调研日期 2026-12-01。范围为单层 HM3D ObjectNav、单 AP、冻结 VLFM。机器人起步时没有完整平面图或信号图，边走边获得带坐标的 RSSI 和深度观测。给定一个尚未到达的候选点，估计到那里时的 RSSI，并说明测量证据有多充分。AP 位置默认未知，完整地图、AP 真值和未来 RSSI 只供离线复核。本轮为文献与实现输入核对，尚未执行对照。

## 可用于现有数据的两种方法

### Parasuraman 等的在线轨迹预测

《Rapid prediction of network quality in mobile robots》发表于 *Ad Hoc Networks* 138（2023）。只用以往轨迹的里程计和 RSS，未知环境与 AP 位置。通过距离损耗、相关阴影衰落和离散卡尔曼滤波预测前方轨迹上的 RSS，在室内办公区、室外和地下环境使用真实机器人数据评估。论文也指出，不规则移动令室内预测更难。[期刊论文](https://doi.org/10.1016/j.adhoc.2022.103014)

它与 WiFiNav 起步条件最接近。固定机器人当前状态，对每个候选分别用当下可生成的未来位置序列查询。沿预测分支产生的值只能用于预测步骤，不能当成新测量更新滤波器。若需要候选路径，路径只能由当时的局部地图提供，不能使用用于离线评分的完整 NavMesh 路线。论文中的同一路径预测不能直接证明对多个岔路、尤其未观察房间的候选有足够区分力。

作者实验室提供的链接指向包含带位置与原始 RSSI 的移动机器人数据仓库。仓库说明以 AP 定位为用途，其中 Dataset1 与原 KTH 数据相同。可作为外部历史轨迹对照，尚未核实与 2023 年论文全部数据拆分和算法代码一一对应。若复现论文算法，按方法段实现并明确适配点。[实验室论文条目](https://herolab.org/publications/) · [作者数据仓库](https://github.com/herolab-uga/indoor-rssi-mobile-robot)

### Miyagusuku 等的 WGPPL

《Precise and accurate wireless signal strength mappings using Gaussian processes and path loss models》发表于 *Robotics and Autonomous Systems* 103（2018），此前有 IROS 2016 版本。用带坐标的 RSSI 先拟合物理上的信号衰减趋势，再用高斯过程（GP）学习历史读数相对趋势的偏差，给另一个坐标预测值和不确定性。不需要预先给建筑平面图，默认距离模型把发射源坐标等参数一起拟合。[期刊论文](https://doi.org/10.1016/j.robot.2018.02.011) · [IROS 作者页面](https://www.robot.t.u-tokyo.ac.jp/~miyagusuku/IROS2016/)

已有可核对的作者实现。固定版本的 `hybrid.py` 使用 `FLog` 和 `GPRegression`，明确输出路损与 GP 两部分。仓库依赖旧版 Python 和 GPy，本项目可复用模型结构、在隔离环境核对数值后移植。此前做过的 FLog 定位精度对照只覆盖路损拟合这一步，尚未在同一批 frontier 上验收作者的混合预测。[固定版混合预测代码](https://github.com/RMiyagusuku/wifi-localization/blob/34521c3654732cafa7d3d84fa10361ad412c282f/Localization/sensormodel/hybrid.py) · [本项目 AP 定位对照](../experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#ap-定位精度验证)

它是首选可复用的**点预测**方案。查询只需要目标候选坐标。普通位置 GP 可作基础对照，分辨物理趋势能否带来增益。距离先验不会直接知道未观测墙的影响。历史轨迹太短、只沿一条走廊移动，或拟合得到多个近似同样解释历史数据的 AP 位置时，应保留这部分不确定性，避免把单个拟合点当真值。

## 局部地图和遮挡如何用

| 工作 | 论文的输入与验收 | 对 WiFiNav 的用途 |
|---|---|---|
| Qian 等，ICINCO 2017，WSS–Occupancy | 机器人一边做室内 SLAM 一边采集 Wi‑Fi 强度，普通 GP 学信号图。论文用建好的混合图支持共享控制。 | 证明边走边建立几何图和无线图已有先例。普通 GP 的输入是位置与读数，和栅格叠在一起供规划用，不等于估计 AP 到未见候选的墙损。可参考数据流，不沿用其导航成效作为我们的预测证据。[原文](https://www.scitepress.org/Papers/2017/63829/63829.pdf) |
| Gordon 等，IEEE INFOCOM 2026 NetRobiCS workshop，ROS2‑RM | 环境层支持用机器人传感器更新 3D 图，再以 Instant-RM 更新传播预测。基础设施参数含发射器位置和频率，办公室仿真配置了 3 个固定发射器。 | 最贴近「局部几何逐步更新后重算无线传播」。适合借鉴到已知 AP 离线诊断，判断当步能看到的遮挡够不够用。未知 AP、VLFM 的二维导航图都与论文的传播输入有差别，无法整套直接搬用。[原文](https://www.tkn.tu-berlin.de/bib/gordon2026communication-aware/gordon2026communication-aware.pdf) |
| Jaensch 等，2026 预印本，带噪场景和稀疏读数的无线地图预测 | 预训练 CNN 输入环境几何、发射机位置编码及稀疏读数。用单房间模型加入物体、材质和发射机位置扰动，实测验证也在单房间。训练输入的稀疏点随机抽取。 | 可借鉴显式标注未知格、检验 AP 坐标偏差和地图错误。起步时大片未扫描、采样只集中在走过的一条路线，这些与论文条件有差别。先不把该模型的单房间误差当成 HM3D 多房间预测预期。[预印本](https://arxiv.org/html/2602.11950v1) · [作者代码](https://github.com/fabja19/RML_indoor) |
| Kim 等，*Sensors* 2026，GP-ATMPC | 用连续采样的 RSSI 扣掉对已知上级通信节点的距离损耗，再用 GP 估计未到达位置的剩余波动与不确定性。实测部分验证走廊到非视距房间的一维轨迹。 | 可借鉴同时输出点估计和不确定性。原模型使用上级节点位置，真实轨迹拟合的误差不能直接用于未知 AP 的多候选对照。[论文第 3 节和第 5 节](https://pmc.ncbi.nlm.nih.gov/articles/PMC13363941/) |
| Arun 等，IEEE RA-L 2022，P²SLAM | 用 Wi‑Fi CSI 的到达方向及 RSSI 和机器人里程计，联合估计机器人轨迹和 AP。原系统采用双端信道信息，作者给出了不同走廊实测数据。 | 将来有真实 CSI 时可参考 AP 定位。现有仿真传感器输出单点标量 RSSI，CSI 的相位和到达方向没有记录。定位得到的坐标仍需配合传播模型预测候选点 RSSI。[原文](https://wcsng.ucsd.edu/files/p2slam.pdf) · [作者页面](https://wcsng.ucsd.edu/p2slam/) |

现有代码提供按坐标记录的历史信号、逐步复原的 VLFM 局部图，以及冻结的候选坐标。候选点诊断中，真实 AP 加纯距离模型对 1,411 条弱信号记录都给出不弱的数值，这是从原逐点记录加回结构损耗得到的同批对照。第 422 步案例距离项为 −68.05 dBm，仿真结构损耗额外计 40 dB。在线方法至少要表达未见遮挡造成的风险。相关工作分别解决了冷启动轨迹预测、带物理先验的空间插值、已知发射点的逐步几何传播。本次调研尚未找到同时满足「未知 AP、从空图开始、只用一路历史实测与部分深度图、多房间未到达点」且可直接迁移验收的现成系统。[WiFiNav 逐点诊断](../experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#候选点弱信号误判诊断) · [当前传感器](../../scripts/objectnav_rssi_sensor.py)

## 实验恢复时的判断口径

- 优先核验 **WGPPL vs 普通 GP** 在同一批候选坐标上的预测。将离散卡尔曼滤波列为第二个适配项，先验证所需的前方位姿序列可由当步局部图提供。原近邻平均保留为基线。
- 如果要判断局部图贡献，先用真实 AP 做离线诊断，比较纯距离、当时看到的遮挡，以及完整仿真墙图的结果。用与真值相同的完整图和传播参数只能核对模型与数据，不能证明可部署预测精度。在线版本须单独用当时估计的 AP 与可见几何验收。
- 要验证「走得越久越准」，对同一查询坐标使用第 25、50、100 步等历史前缀，优先比较直到最后一个检查点仍未到达的点。报告每个检查点仍有多少任务和点可用，并按独立采样格、离最近测点的距离以及新增可见几何分层。固定位置转圈或反复走同一条走廊，步数增加不代表获得了更能解释门后 RSSI 的观测。
- 同时看绝对误差、−75 dBm 以下被误判为达标的比例、能给出有把握结论的候选比例。在相近的判定覆盖率下比较漏判，保留样本少和信号不确定的情况。暂不接入选路。

## 已有 AP 坐标时的局部遮挡预测

2026-12-02 复查，限定已取得的估计或确认 AP、同一 AP 的历史 RSSI、截至当前动作的 RGB-D 局部图。预测输出是候选点及其沿途的 RSSI 与证据覆盖。前一轮用估计 AP 做距离修正，将平均误差降至 5.79 dB。给真实 AP 后仍把 781/1,269 个严重弱候选判为达标。此前局部图只调整历史测点到候选点的插值权重，加图后严重弱点误判 952→953。当前优先验证发射路径上的遮挡特征。[AP 距离试验](../experiments/objectnav_csi_frontier20_2026-12-02.md) · [历史插值误判](../experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#候选点弱信号误判诊断)

| 正式发表工作 | 可借鉴部分 | 在 WiFiNav 的输入与限制 |
|---|---|---|
| Clark 等，PropEM-L，RSS 2022 | 使用探索中获得的稀疏点云建立三维占用图，从发射端到接收点提取距离、可见性、障碍与未知格等特征，再做回归或在线学习。 | 最贴近当前条件。可先复用直达可见性和遮挡特征的简单回归。论文的地下多机器人实测数据、发射功率及在线汇聚条件与单机器人 HM3D 有差异。其表二的约 3.7 dB 是原场地结果，跨场地直接应用平均误差超过 10 dB，不能当作本项目目标值。[RSS 正式论文](https://www.roboticsproceedings.org/rss18/p014.html) · [表二及跨场地评估](https://www.roboticsproceedings.org/rss18/p014.pdf#page=5) |
| Obeidat 等，*Radio Science* 2018 | 对比已知 AP、墙体与距离下的室内路径损耗模型。在单楼层对 2.4 和 5.3 GHz 做 Wi-Fi 路线实测。 | 借鉴按距离及可见隔断修正的计算结构。论文材料损耗参数源于特定线路与建筑。VLFM 图只有可见导航障碍和未知区，缺少可直接采用的材料标定。[期刊论文](https://doi.org/10.1002/2018RS006536) |
| Miyagusuku 等，*Robotics and Autonomous Systems* 2018 | 物理路损给出趋势，用历史测量学习剩余偏差和不确定性。 | 可以将 GP 用在已包含可见遮挡的先验之上。先保持已有插值器，验出遮挡贡献后再单独比较残差 GP。其证据覆盖不了新房间和可靠性问题时仍需标未知。[期刊论文](https://doi.org/10.1016/j.robot.2018.02.011) |
| Li 等，TransPathNet，ICASSP 2025 | 用几何、传播特征和训练数据预测室内路径损耗图。 | 适合作为完整平面图与预训练条件下的参照。挑战训练数据具有完整材质、规则网格和指定频段，和初次探索的局部深度、轨迹式采样有差异。当前优先验证轻量方法。[正式论文](https://ieeexplore.ieee.org/document/10887939/) · [赛事训练数据定义](https://api.repository.cam.ac.uk/server/api/core/bitstreams/c041c8c0-0db9-472f-9e5a-0d59f39d3bc5/content#page=2) |

### 首个适配试验

1. 使用 AP 到查询坐标的无线连线。在同一时刻局部图，计算已观察的净空、遮挡段和未知段。对历史测量点也用这张图与这一版 AP 坐标重算连线。可复用现有深度重放与 `ObservedMap.trace`。二维图中的遮挡是代理量，家具、相机盲区及天线高度可能使判定不准，不能当墙体材质真值。[深度重放](../../scripts/audit_objectnav_vlfm_maps.py) · [局部连线实现](../../scripts/audit_objectnav_ap_local_map.py)
2. 用已测 RSSI 作锚，比较查询点相对测点多出的距离损耗和可见遮挡损耗。保持上一轮的 12 个近邻和权重，先只加遮挡这一项。在相同地图上定义 $L_t(x)=L_d(hat a_t,x)+eta b_t(hat a_t,x)$，其中 $b_t$ 是 AP 连线上的已观测遮挡段数，$eta$ 是冻结的先验或仅从既往观测估计的损耗。预测为 $sum_i w_i[R_i+L_t(x_i)-L_t(q)]$，权重和为 1。这样历史测点的原 RSSI 已带有的遮挡不会被重复扣减。
3. 未知段保留独立状态，AP 暂定时同时记录敏感性。第一轮可分层报告已有遮挡和未知区域下的误差，随后使用独立开发校准数据给预测区间。无 AP 回退到历史 RSSI。未知、高敏感或样本不足的风险预测必须同时报告可判比例与误判，避免靠大量弃答获得表面改善。
4. 固定上一轮的 20 条、候选和评分标签，对比同一时间前缀下的距离版、可见遮挡版。估计 AP 和真实 AP 诊断分别比较以定位误差来源。完整墙图只作为离线诊断。先检查信号低于 −75 dBm 的漏判和沿途连续超过 2 m 的漏判，再看误差及各场景覆盖。保持正式集、VLFM 和通信门槛冻结。本次完成文献和入口核对，适配效果待实测。

## 用 CSI 定位未知的固定 AP

2026-12-01，追加核对目标确实为发射端 AP 的工作，以及以未知 AP 为地标的室内机器人 SLAM。把 AP 坐标误差、机器人轨迹误差和天线间距误差分开。论文代码、数据入口和适配条件已经核对，本轮未执行新实验。

| 工作 | 已验证的结果 | 对 WiFiNav 的适配 |
|---|---|---|
| **LocAP，USENIX NSDI 2020** | 机器人用激光 SLAM 获取当前位置和朝向，机载多天线设备采集已部署 AP 的 CSI，无需改动原 AP。八种布置的实验中，机器人自动采样约 5 分钟，4 根接收天线和 80 MHz 初始设置下，代表 AP 位置的第一根天线中位误差 **13.5 cm**。论文另比较 20/40 MHz。标题中的毫米级对应相对天线间距，中位 3 mm。 | **最直接的 AP 坐标参照**。可复用多位置的方位交会和按质量过滤观测。它从多条传播路径中寻找可分辨的直达分量。若直达完全消失，只剩反射，最早到达的可见分量也可能指向墙面。论文精度使用专门采样，不能等同于普通找物任务的前 25/50 步。[NSDI 论文，第 3.1、3.3、5.1 节](https://wcsng.ucsd.edu/files/LocAP_paper.pdf) · [会议页面](https://www.usenix.org/conference/nsdi20/presentation/ayyalasomayajula) |
| **WAIS，ACM MobiSys 2024** | 将接收端 CSI 估计的信号方向与里程计、视觉信息结合，增量更新机器人位姿及未知 AP 地标，用 RSSI 给 AP 初值。在 TurtleBot2 实测。作者公开了无线后端代码、WiROS 采集和校准工具，以及需同意条款的约 6 GB 示例数据。论文核心定位误差是机器人轨迹，未核实到可直接作为 WiFiNav 固定 AP 精度门槛的分组统计。 | **最接近现有机器人边走边估的工程路线**。当前 VLFM 已有位姿，优先复用机载方位提取和 AP 地标更新思路。机载多天线、CSI 可提取性、相位标定和时序对齐需要另核验。作者代码依赖 ROS1 和特定 GTSAM 版本，按模块借鉴即可。[论文](https://wcsng.ucsd.edu/files/wais.pdf) · [后端与数据](https://github.com/ucsdwcsng/WAIS) · [WiROS](https://github.com/ucsdwcsng/WiROS) |
| **P²SLAM，IEEE RA-L 2022** | 在未知 AP 布置的真实室内联合估计机器人轨迹与 AP 坐标。通过机器人端和 AP 端交换包并测双边方向，评估室内走廊和办公区。作者公开数据入口，完整数据包约 19.6 GB。论文的 26.9 cm 中位精度是机器人轨迹，部分非视距测量用 RSSI 筛除。 | 适合确认双端可采时的对照价值。当前应按仿真或经授权的合作 AP 单独定义可用通道，机器人单端不能直接复用双端结果。[RA-L 论文](https://doi.org/10.1109/LRA.2022.3144796) · [作者数据](https://wcsng.ucsd.edu/p2slam/) |
| **Wang 等，IEEE TMC 2017** | 用一台设备上的 CSI 在不同位置推发射端方向，再用三角定位或逐段修正估 AP，做过室内外实验。方位测量涉及借助人体遮挡扰动信号。 | 提供独立团队的发射端定位先例，其额外观测与 VLFM 自然轨迹不匹配，保留作相关工作。[期刊论文](https://doi.org/10.1109/TMC.2016.2629473) |
| **Jadhav 等，WSR，IJRR 2022；Dijkstra 等，2024** | 机器人运动形成虚拟阵列，从 CSI 与里程计估方位。WSR 给出机载移动的实机证据；Dijkstra 仿真主要核对直达下的相位和方向。后者的直线轨迹可能左右有两个峰。 | 对应当前十任务的模拟 CSI 控制。保留运动阵列作为对照。LocAP/WAIS 用机载多天线，属于另一种输入，若仿真对照需生成相应的多天线、多子载波 CSI。[WSR 论文](https://doi.org/10.1177/02783649221097989) · [Dijkstra 论文](https://arxiv.org/abs/2410.01398) |

**结论。** 已有研究足以支撑复用 AP 定位算法，将论文主问题继续放在从局部观测预测未到达处 RSSI。WiFiNav 的 AP 定位目前仍只完成直达模型以及有墙交点时移除直达观测的对照。第 50 步带噪直达为 8/8 有输出、中位误差 0.20 m。遮挡组仅 4/8 有定位，该组还没有生成穿透或反射后的 CSI。不能以文献精度代替本项目的可用率验收。[WiFiNav 定位试验](../experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#基于模拟-csi-方位的-ap-定位)

**建议的复用顺序。** 以 LocAP 的多位置方位交会和观测拒绝、WAIS 的机器人侧在线更新为首选参考。由机器人实际收到的信号，配合同一时刻位姿生成带可信度的 AP 估计。机器人走廊直行或多解无法区分时保留候选区域。完整地图与真实 AP 留给信道生成和评分。真实或回放的遮挡验证要分开有直达成分、直达被挡但有反射、观测不足三类，同一轨迹同时报告定位覆盖率、中位及长尾误差。只有在同一批候选上带来的弱信号误判下降经验证后，才确认 AP 模块对最终任务有用。

## 2026-12-04 候选路线弱信号风险补充调研

固定 20 条开发任务的对照中，估计 AP 加距离修正将超限路线漏判由 233 降至 195／459。加固定障碍损耗后增至 232／459。估计 AP 的 4,275 条候选连线均有未知段，其中 3,162 条至少一半未知。单点预测和连续弱段判断需分别验收。[固定候选试验](../experiments/objectnav_frontier_obstruction_2026-12-04.md)

| 正式发表工作 | 论文的设定和可借鉴部分 |
|---|---|
| Visser 与 Slamet，WiOPT 2008，*Including Communication Success in the Estimation of Information Gain for Multi-Robot Exploration* | 把候选探索点的通信成功概率纳入信息增益。基站广播坐标，机器人用历史的距离、信号读数和距离衰减估计候选信号。仿真讨论明确指出，室内向前几米就可能遇到突降。是无线信息参与 frontier 选择的直接先例，使用已知基站位置，目标是多机器人共享探索信息。[作者论文](https://staff.fnwi.uva.nl/a.visser/publications/wmcnr2008.pdf) |
| Ghaffarkhah 与 Mostofi，IEEE TAC 2011，*Communication-Aware Motion Planning in Mobile Networks* | 用少量已测信号、基站距离趋势和空间相关的遮挡波动，给未访问位置估计信号分布。可复用沿路线共同建模的思路。固定站链路及追踪任务和 WiFiNav 不同，早期估计 AP 与未知墙的影响需要另验。[作者论文](https://web.ece.ucsb.edu/~ymostofi/papers/TAC11.pdf) |
| Muralidharan 与 Mostofi，*Autonomous Robots* 2020，*Statistics of the Distance Traveled until Successful Connectivity for Unmanned Vehicles* | 研究机器人沿路线走多远才能首次恢复连接，考虑遮挡相关和多径。可借鉴用距离描述连续失联的思路。论文的首次连通距离与 WiFiNav 的全路线最长连续弱段是两个量，解析结果有路径和信道模型条件。[期刊论文](https://doi.org/10.1007/s10514-019-09850-7) |
| Feng 等，IEEE *Communications Magazine* 2026，*Active Outage Mapping for Emergency Communications with Uncertainty-Aware Radio Environment Maps* | 用稀疏读数和高斯过程估计阈值边界，优先在判断不准的地方补采。论文用应急覆盖仿真验证，给出了围绕服务门槛验收的先例。主动补采需要动作，原冻结 VLFM 回放只能借鉴阈值判断部分。[IEEE 原文](https://ieeexplore.ieee.org/abstract/document/11613105) |
| Bjorndahl 等，IEEE DySPAN 2026，*PropSplat* | 用现场的带坐标信号样本拟合场地模型，无需建筑图。论文中 5.38 dB RMSE 来自室外路测划分，室内例子是 BLE。当前无相同场地的预采样点，保留为场地建模对照。[IEEE 论文](https://doi.org/10.1109/DySPAN69846.2026.11571104) |
| *Bridging Visual and Wireless Sensing via a Unified Radiation Field for 3D Radio Map Construction*，*npj Wireless Technology* 2026 | 用场地图像与阵列信道测量预建无线场，再规划避开弱区的路线。论文的零样本新发射端试验在已训练场地内，标准训练设定中一个发射端位置使用 2,560 个训练样本。与新场景的轨迹前缀条件有区别，适合用于对照预先建图假设。[期刊论文](https://www.nature.com/articles/s44459-026-00067-6) |

上一轮的两篇直接参考继续保留。Parasuraman 等用位姿及历史 RSS 做沿未来轨迹的在线预测，无需预先给定 AP 坐标，可做无坐标阶段的对照。PropEM-L 从稀疏 3D 点云、发收坐标和无线配置提取传播特征再拟合，提供局部几何的参考。当前回放只测试了按二维可见挡段扣固定损耗，尚未复现 PropEM-L 的学习模型。[在线轨迹预测](https://doi.org/10.1016/j.adhoc.2022.103014) · [PropEM-L](https://www.roboticsproceedings.org/rss18/p014.html)

**待验收的优先方案。** 保留 AP 距离版为对照，在相同候选路线估计“最长连续低于 −75 dBm 的路段超过 2 m”的风险。先检查路径预测、AP 当步置信度、历史观测离候选的距离和未知段比例是否能区分风险。用按场景隔离的开发数据校准，比较相同可判覆盖率下的误报、漏报及前 25 步表现。对证据不足的路线保留不确定。若用模型生成多条可能的沿途信号，需保留相邻位置的空间相关性。既有 GP 的名义 90% 区间在原对照上覆盖约 53%，使用新置信区间前须核查实际覆盖率。固定候选离线验证完成后再考虑导航接入。真实 AP、完整地图和未来读数继续只用于离线评分或诊断。本次只完成文献核对和方案记录。[前期 GP 试验](../experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md)

## 2026-12-05 CSI 定位精度与未到达处信号预测

固定 AP 的定位误差、到达角误差、复数 CSI 重建质量和候选点 RSSI 绝对误差分别报告。WiFiNav 的目标仍是未知场景下，从自然导航轨迹当步及之前的观测预测尚未到达的候选点 RSSI，以全部有预测输入的候选统计 ±3 dB、±5 dB 和平均绝对误差，另报缺包与证据覆盖。

| 正式发表工作 | 精度及适用条件 |
|---|---|
| **LocAP，USENIX NSDI 2020** | 固定 AP 的第一根天线作为定位参照，中位坐标误差 13.5 cm。初始结果用 4 根接收天线、80 MHz、约 5 分钟机载采样。标题的毫米级是 AP 天线间距的误差。适合作为已有 CSI 定位模块的工程对照。[论文 §5.1](https://www.usenix.org/system/files/nsdi20-paper-ayyalasomayajula.pdf) |
| **WAIS，ACM MobiSys 2024** | 机载 CSI 加里程计和视觉观测做机器人 SLAM。作者的校准实验把方位角中位误差从 115° 降到 5.3°。论文说明严重非视距下，方法依赖的直达方位和 AP 初始化都可能失败。适合借鉴机载标定和在线观测筛选。[论文 §7.3.2、§8](https://dineshb.ucsd.edu/files/wais.pdf) |
| **WiNeRF，EWSN 2026** | 从实测 Wi‑Fi CSI 重建未采样位置的复数信道，再汇总为信号强度。正文 §5.3 报告各房间 RSSI 中位误差 1.8–2.3 dB。使用标定后的 4 根接收天线、5 GHz、20 MHz、50 个子载波，在三个房间合计采集约 30,000 组 CSI 与位姿。各房间分别训练，采用 80%/20% 五折评测。数据覆盖已有采样的房间，未验证首次进入的新场景、短轨迹前缀或 70% 的 ±3 dB 命中率。正文式（9）把线性平均功率标为 dBm，复现时需核对功率标定和对数换算。[会议论文 §4–§6](https://ewsn.org/file-repository/ewsn2026/ewsn26-final38.pdf) |
| **NeRF²，ACM MobiCom 2023** | 可作为有公开实现的场地拟合参照。论文中的 RSSI 中位误差 2.6 dB、90 分位 5.7 dB 来自 §5 的 BLE 场地试验，使用 50 个固定网关。论文另有用 CSI 的 Wi‑Fi 角度与 MIMO 章节，二者口径分别保留。[论文 §4–§6](https://web.comp.polyu.edu.hk/csyanglei/data/files/nerf2-mobicom23.pdf) · [作者实现](https://github.com/XPengZhao/NeRF2) |
| **NeWRF，ICML 2024；Sun 等，IEEE TWC 2026** | NeWRF 在仿真中由已有测点的信道与到达方向学习传播场，并估计未测点的到达方向。Sun 等用少量带坐标的信道增益观测估计虚拟散射体，再预测未测点的增益，论文验证使用射线追踪仿真。两者提供利用多径结构的先例，指标和测量条件需与 WiFiNav 分开。[NeWRF 正式论文](https://proceedings.mlr.press/v235/lu24j.html) · [IEEE TWC 论文](https://ieeexplore.ieee.org/abstract/document/11494980) |

**在项目里怎么用。** 最新数值实验将多径接收包的 CSI 用来估计 AP 坐标，候选预测端读取多墙 RSSI 历史、当步可见地图及估计 AP。原始 CSI 的方向、相对时延和多径功率尚未直接参与这个预测。近点读数也可能借错遮挡条件，已复核两处约 16 dB 的差异，AP 坐标误差均低于 0.10 m。[预测入口](../../scripts/audit_objectnav_rssi_repair_transfer.py) · [逐点证据](../experiments/objectnav_frontier_obstruction_2026-12-04.md#证据不足与预测退步复核)

**拟验证。** 固定动作前缀、候选、双方共同已知的 AP 坐标和当步局部地图，先比较同一批收到包上的 RSSI-only 与 RSSI+CSI 传播特征。可从校准后的 CSI 提取主到达方向与多径功率分布，检验它们是否比二维障碍计数更能识别哪个历史测点经历了相似传播。另用仅供评分的同源仿真功率检验输入和标签口径，原多墙 benchmark 成绩保持独立。缺包单列，测试按场景隔离，重点检查前 25 步及跨墙候选。记录 ±3 dB、±5 dB、MAE 及缺证据比例。WiNeRF 用作有场地预采样的研究参照。此次为文献核对，方案待验证。


### 已知 AP 时用历史 CSI 预测候选 RSSI

本项的输入为已知 AP 坐标、此前收到的 CSI 及每包对应的机器人位姿、当前可用的局部地图，以及尚未到达的候选坐标。输出是机器人到达候选处时的 RSSI 估计。预测侧仅使用机器人到当前步骤已有的观测，目标位置的 CSI、RSSI 与完整场景留给离线评分。仿真中可以明确把真 AP 坐标作为本专项共同已知的输入，单独记录该条件。

- **直接建无线场的参照。** WiNeRF 在同一个真实房间已有预采样的条件下拟合空间信道，在未采样位置预测 CSI 再计算功率。论文正文报告 RSSI 中位误差 1.8–2.3 dB，按房间分别训练并做 80%/20% 五折。该精度对应同场地留点验证。[WiNeRF §4、§5](https://ewsn.org/file-repository/ewsn2026/ewsn26-final38.pdf)
- **用历史多径外推的参照。** NeWRF 固定一个发射端，利用已测位置的来波方向学习反射路径在空间的分布，再预测新位置的复信道。三个仿真场景分别布了 443、975 和 1,907 个接收位置，80% 用于训练，报告复信道预测指标。Jiang 等也用虚拟发射源和扩展卡尔曼滤波外推未访问位置的信道，公开摘要报告信道相似度，未给出相同口径的 ±3 dB RSSI 结果。[NeWRF 原文 §4.6、§5](https://luhaofan.github.io/assets/pdf/ICML24.pdf#page=7) · [IEEE/CIC ICCC 2025](https://ieeexplore.ieee.org/abstract/document/11149295/)

首轮对照在同一条轨迹、同一时点、同一个 AP 和候选点上使用相同的历史接收包。一组只用同包 RSSI、坐标与局部地图，另一组在同一输入上增加 CSI 的多径方向、相对时延及能量，检验这些信息能否改善功率预测。已知 AP 的旧距离修正对照为 45.8% ±3 dB，可作参考；这组没有直接使用 CSI 多径特征。按前缀长度、同房间与隔墙情况报告误差及缺测。原评分和路线流程继续沿用冻结版本，本轮只校正调研与实验口径。[既有已知 AP 对照](../experiments/objectnav_frontier_obstruction_2026-12-04.md#具体-rssi-的-3-db-命中率)
