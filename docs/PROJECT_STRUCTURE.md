# 项目目录结构与文档索引

> 更新于 2026-12-12。主线为 HM3D ObjectNav。以下为保留的 v1 入口。5 cm 正式集已验收 36 个 `val` 场景、75 层共 1,000 条单层任务，清单位于服务器 `runtime/diagnostics/objectnav_val_navmesh5_1000_20261201/`。本机 20 条审阅在 `runtime/reports/objectnav_val_navmesh5_1000_review_20261201/index.html`。VLFM NoSignal 已评测前一版 957 条。[正式集](experiments/objectnav_val_navmesh5_1000_2026-12-02.md) · [基线](experiments/objectnav_vlfm_val957_2026-11-29.md) · [计划](../plan.md)。

## 2026-12-27 AX210 相位与定位实测

[实测报告](experiments/wifinav_ax_calib_2026-12-27.md)。定位入口 `tools/wifinav_ap_frozen.py`、`configs/wireless/wifinav_ap_joint_v1.json`。数据提取和校准见 `tools/wifinav_4tu_splitter.py`、`wifinav_rx_calibration.py`、`wifinav_ax210_bench.py`、`wifinav_rx_injection.py`。实测迁移及报告由同目录 `wifinav_wsr_dual_check.py`、`wifinav_reverse_csi.py`、`wifinav_reverse_diagnose.py`、`wifinav_ax_report.py` 生成。

## 2026-12-26 轨迹、RSSI 与 CSI 联合定位

[报告与复算](experiments/wifinav_motion_rssi_2026-12-26.md) · [逐径查因](../tools/wifinav_csi_outliers.py) · [虚源核验](../tools/wifinav_csi_continuity.py) · [观测提取](../tools/wifinav_motion_inputs.py) · [联合定位](../tools/wifinav_motion_rssi.py) · [偏差对照](../tools/wifinav_motion_stress.py) · [分楼统计与离线案例图](../tools/wifinav_motion_report.py)

## 2026-12-26 CSI 生成器复核

[实验报告及复算步骤](experiments/wifinav_csi_repeat_2026-12-26.md) · [独立种子采集](../tools/wifinav_csi_capture.py) · [多径合成与定位](../tools/wifinav_csi_repeat.py) · [地面反射](../tools/wifinav_floor_echo.py) · [WSR 频域对照](../tools/wifinav_wsr_delay_pilot.py) · [任务配对统计](../tools/wifinav_repeat_summary.py)

## 2026-12-26 双天线 AP 定位与频域检验

- [实验与复算命令](experiments/wifinav_ap_phase_2026-12-26.md)。定位脚本为 `tools/wifinav_ap_phase_{pilot,eval,turn,power,controls}.py`，先导频谱为 `tools/wifinav_spectral_pilot.py`，实测频域与反射对照为 `tools/wifinav_wsr_{spectral,reflections}.py` 和 `tools/wifinav_cone_probe.py`。测试见 `tests/test_wifinav_{ap_phase,spectral_pilot,wsr_spectral,cone_probe}.py`。

## 2026-12-26 室内实测信道对照

[WSR 三路对照与复现命令](experiments/wifinav_wsr_2026-12-26.md) · [输入清单](../configs/data/wifinav_wsr_5g.tsv) · [解包与评分](../tools/wifinav_wsr_probe.py) · [Sionna](../tools/wifinav_sionna_probe.py) · [WiTwin](../tools/wifinav_witwin_probe.py) · [体素锥](../tools/wifinav_cone_probe.py) · [官方相交函数适配](../tools/wifinav_vct_probe.py) · [CUDA](../tools/wifinav_vct_kernel.cu) · [离线浏览器](../tools/wifinav_wsr_view.py)。此项实验与项目版千题分开存放。

## 2026-12-26 项目版千题验证集

- [真实室内 RSSI 与 CSI 联合验收](experiments/wifinav_hwild_2026-12-26.md)对应 `tools/wifinav_hwild.py`、`tests/test_wifinav_hwild.py` 和本机 `runtime/reports/wifinav_hwild_20261226/summary.json`。

- [CSI 邻点回查及寻径方法比较](experiments/wifinav_csi_neighbors_2026-12-26.md)对应 `tools/wifinav_csi_neighbors.py` 和 `tests/test_wifinav_csi_neighbors.py`。

- [CSI 强径缺失和独立合并](experiments/wifinav_csi_paths_2026-12-26.md)使用 `tools/wifinav_csi_capture.py` 保存交互序列和顶点，`tools/wifinav_csi_path_audit.py` 进行同点配对与合并，单测见 `tests/test_wifinav_csi_path_audit.py`。

- [CSI 采样量与直线路径对照](experiments/wifinav_csi_budget_2026-12-26.md)使用 `tools/wifinav_csi_budget.py` 独立重建并比较 10 题的复信道。测试见 `tests/test_wifinav_csi_budget.py`。本机摘要在 `runtime/reports/wifinav_csi_budget_20261226/full-summary.json`。

- 正式无线信道入口为补题目录的 `combined_final.json`。`tools/wifinav_stage1_alignment.py` 独立回读两条接收链，检查功率对齐前后的天线间相位差，并统计修正、穿透和单径标记的交集。

- [分区、补题和验收](experiments/wifinav_supplement56_2026-12-26.md)。`tools/wifinav_supp_select.py` 生成 944 + 56 清单并整栋留出训练场景。`tools/wifinav_supp_geo.py` 检查 2 cm 网格与几何。`tools/wifinav_supp_rssi.py` 预先分配 AP 并计算独立覆盖图。`tools/wifinav_supp_assets.py` 导出轨迹和精确支撑掩码。
- `tools/wifinav_supp_run.sh`、`tools/wifinav_supp_csi.py` 等待空闲项目卡并生成和复核补充信道。`tools/wifinav_supp_merge.py` 验证清单、检查训练集重叠、合并两批索引。单测见 `tests/test_wifinav_supp*.py`。

## 2026-12-26 第一阶段无线信道

- [范围、统计、复现与验收步骤](experiments/wifinav_stage1_2026-12-26.md)。`tools/wifinav_stage1_assets.py`、`tools/wifinav_stage1_support.py` 生成逐 AP 覆盖图、轨迹坐标与双重支撑掩码。
- `tools/wifinav_stage1_launch.py`、`tools/wifinav_stage1_compare.py`、`tools/wifinav_stage1_diagnose.py` 做转向、换种子和大幅修正诊断。
- `tools/wifinav_stage1_run.sh` 为服务器入口，`tools/wifinav_stage1_join.sh` 让 GPU 1 加入运行中的主队列，`tools/wifinav_stage1_batch.py` 逐题存盘，`tools/wifinav_stage1_verify.py` 独立复验，`tools/wifinav_stage1_read.py` 按采样点读取各台 AP。测试见 `tests/test_wifinav_stage1_*.py`，本机样例见 `runtime/reports/wifinav_stage1_20261226/example/`。

## 2026-12-26 RSSI 和 CSI 轨迹级功率对齐

- [实测走行](experiments/wifinav_joint_real_2026-12-26.md)与[网卡同帧核验](experiments/wifinav_joint_hw_2026-12-26.md)使用 `tools/wifinav_joint_{real,real_view,hw}.py`。
- [十题功率对齐及 944 题压力测试](experiments/wifinav_joint_2026-12-26.md)使用 `tools/wifinav_joint_inputs.py`、`tools/wifinav_joint_trace.py`、`tools/wifinav_joint.py` 和 `tools/wifinav_joint_audit.py`。电平偏差、预留余量与按需替换用 `tools/wifinav_joint_{sensitivity,margin,guard}.py`。
- `tools/wifinav_joint_view.py` 和同名 HTML 模板生成离线报告 `runtime/reports/wifinav_joint_20261226/index.html`。测试见 `tests/test_wifinav_joint*.py`。

## 2026-12-26 扩大候选后的单、双 AP 配对试验

- [944 题结果、方法和复现](experiments/wifinav_wide48_2026-12-26.md)。本机交互报告与 CSV 在 `runtime/reports/wifinav_wide48_20261226/`。
- `tools/wifinav_wide_{fields,screen,choose}.py` 和 `wifinav_wide_screen.cpp` 负责合格位置扩选、5 cm 初筛与分配冻结。`tools/wifinav_wide_{embree,fine,fallback}.py` 和 `wifinav_wide_embree.cpp` 负责 2 cm 增益、原三位置核对和异常楼层重算。
- `tools/wifinav_wide_{routes,queue,verify,retry,compare}.py` 负责求路、回放、补算及旧配置校验。`tools/wifinav_wide_{summary,view}.py` 与 `tools/wifinav_wide_view.html.in` 生成逐题表与离线报告。测试在 `tests/test_wifinav_wide_*.py`。

## 2026-12-26 物理模型路线复算

- [944 题与 63 种布局的比较、命令及判定规则](experiments/wifinav_physical_routes_2026-12-26.md)。`tools/wifinav_physical_graph.py` 恢复导航图，`wifinav_physical_fields.py` 生成全层增益。`wifinav_physical_routes.py` 调用 `wifinav_physical_cuts.py` 与 `wifinav_physical_search.cpp` 分段和搜索。
- 同目录下 `wifinav_physical_verify.py` 回放，`wifinav_physical_crosscheck.py` 对照原单 AP 求解器，`wifinav_physical_summary.py` 与 `wifinav_physical_selection.py` 汇总，`wifinav_physical_view.py` 和同名 HTML 模板生成离线报告。测试为 `tests/test_wifinav_physical*.py`。

## 2026-12-21 AP47 验证集

- [三维场景质检、多 AP 布局与实测 MLP](experiments/wifinav_geometry_mlp_2026-12-26.md)。`tools/wifinav_scene_quality.py`、`wifinav_wall_repair.py`、`wifinav_quality_mask.py`、`wifinav_mesh_discrepancy.py` 负责几何核对、独立补标、掩码与隔离。整图入口 `wifinav_screen_probes.py` 支持 `--quality-dir`。
- 同一 tools 目录下，`wifinav_multi_ap_field.py` 和 `wifinav_scene_sweep.py` 分别覆盖整图和多楼层最短路。`wifinav_campus_mlp.py`、`wifinav_r2lab_mlp.py`、`wifinav_5g_walk_mlp.py` 复算实测数据。`wifinav_geometry_report.py` 与同名 HTML 模板生成本机离线报告。

- [多位置、多功率实测复核](experiments/wifinav_ap_transfer_2026-12-26.md)使用 `tools/wifinav_5g_spatial_transfer.py`、`tools/wifinav_simbed_transfer.py`、`tools/wifinav_crossed_transfer.py`，分别检验走行空间隔离、功率响应和整片区域及整档留出。SIMBED+ 分段下载入口为 `tools/wifinav_simbed_fetch.py`。

- [AP 位置×功率交叉验证](experiments/wifinav_ap_power_cross_2026-12-25.md)用 `tools/wifinav_ap_power_cross_check.py` 重放 3×3 组合和公开 R2Lab 功率档。

- [多位置与功率的统一 RSSI 模型](experiments/wifinav_shared_ap_validation_2026-12-25.md)使用 `tools/wifinav_5g_shared_ap_check.py` 按 AP 留出，`tools/wifinav_screen_probes.py` 接收坐标，`tools/wifinav_coverage.py` 接收有效发射功率。

- [独立 5 GHz 转角与实走路线](experiments/wifinav_5ghz_corner_routes_2026-12-25.md)使用 `tools/wifinav_corner_loss.py` 和 `tools/wifinav_5g_corner_validation.py` 回放同端点两条弧及连续弱段。

- [RSSI 实测匹配度复核](experiments/wifinav_rss_fit_validation_2026-12-25.md)用 `tools/wifinav_rss_fit_check.py` 检查转角损耗、现场校准模型和等预算测点布置。

- [发射功率与更大规模实测验证](experiments/wifinav_rss_power_validation_2026-12-25.md)入口为 `tools/wifinav_power_sweep.py` 和 `tools/wifinav_sod_coverage_check.py`。

- [真实空间采样与机器人走行验证](experiments/wifinav_rss_measured_routes_2026-12-25.md)的复算入口为 `tools/wifinav_lidar_rss_validation.py`、`tools/wifinav_robot_rss_validation.py` 和 `tools/wifinav_nexus5_rss_validation.py`。

- [新版 RSSI 多场地实测验证](experiments/wifinav_rss_real_validation_2026-12-25.md)的入口是 `tools/wifinav_field_validation.py` 与 `tools/wifinav_kau_validation.py`，覆盖场地、区域与 AP 留出。

- `tools/wifinav_ap47_acceptance.py` 从冻结清单、报告和参考路径导出逐题 CSV 及汇总。`--partial` 用于阶段验收，默认校验千题根报告和正常退出。

- [三维部分遮挡与实测检验](experiments/wifinav_coverage_2026-12-25.md)使用 `tools/wifinav_screen_probes.py` 求交，`tools/wifinav_coverage.py` 和同名 HTML 模板生成整层对照。`tools/wifinav_campus_holdout.py` 与 `tools/wifinav_rss_holdout.py` 分别评估办公室与 5 GHz 现场数据。单测见 `tests/test_wifinav_coverage.py`。

- [Go2 接收端选型和仿真方法](references/wifinav_go2_wireless_2026-12-25.md)与[同帧核验、双链试算](experiments/wifinav_ax210_pilot_2026-12-25.md)。独立入口为 `configs/wireless/go2_ax210_vht80_pilot.json`、`scripts/wifinav_ax210.py`、`tools/wifinav_ax210_examples.py`、`tools/wifinav_ax210_report.py` 及同名模板，测试见 `tests/test_wifinav_ax210.py`。

- `tools/wifinav_jump_repeat.py` 复核旋转前后相邻位置的突变并对比同一批射线相干与非相干功率，输入与输出见[突变复核记录](experiments/wifinav_rotation_2026-12-24.md#4-相邻格点突变与相位干涉)。

- [整屋旋转与门反射对照](experiments/wifinav_rotation_2026-12-24.md)使用 `tools/wifinav_field_transect.py`、`tools/wifinav_field_mirrors.py`、`tools/wifinav_door_footprint.py`。`tools/wifinav_rotation.py` 和同名 HTML 模板生成私有离线页、指标，测试见 `tests/test_wifinav_rotation.py`。

- [同场景室内扫描与整层信号对照](experiments/wifinav_indoor_field_2026-12-24.md)由 `tools/wifinav_field_transect.py` 整层模式计算，`tools/wifinav_scene_field.py` 和同名 HTML 模板导出俯视图、斜视图和相同机位的纹理及结构视图。

- [2026-12-24 信号突变复核](experiments/wifinav_field_audit_2026-12-24.md)的 `tools/wifinav_field_*.py` 包括直线穿面、边连接关系、独立镜像求解、毫米剖面和区域复算。报告脚本及 HTML 模板只使用信号与几何，不依赖路线。

- [2026-12-24 载频修正与同路径对照](experiments/wifinav_fc_scene_2026-12-24.md)记录 2 cm 整层、截图第 08 题及 RadioMapSolver 复核。公共合成在 `scripts/wifinav_channel.py`。`tools/wifinav_fc_scene.py` 和 `wifinav_fc_replay.py` 用于固定路线，`wifinav_fc_floor.py`、`wifinav_fc_radio.py`、`wifinav_fc_evaluate.py` 用于固定 AP 整层和路线复核，`wifinav_fc_jumps.py` 复查相邻跳变，`wifinav_fc_report.py` 和同名 HTML 模板生成离线对照。

[载频相位复核与论文对照](references/wifinav_channel_review_2026-12-24.md) 由 `tools/wifinav_ap47_phase_audit.py` 调用 Sionna 官方接口与原公式做同路径对照，`tools/wifinav_ap47_phase_summary.py` 和同名 HTML 模板汇总跨阈值点及毫米级剖面。诊断入口独立于原版调度。

[信号强度与轨迹复核](experiments/wifinav_ap47_signal_2026-12-24.md) 使用 `tools/wifinav_ap47_sensitivity.py` 重放路线和功率变化，`tools/wifinav_ap47_ridges.py` 检查窄带，`tools/wifinav_ap47_stripe.py` 用 CPU 核对不同采样预算和复信道，`tools/wifinav_ap47_diagnose.py` 和同名 HTML 模板生成第 08 题诊断。仅用于复核。

[十场景离线对照](experiments/wifinav_ap47_val1000_2026-12-21.md#十场景离线对照) 使用 `tools/wifinav_ap47_gallery.py` 只读导出并重新核对已验收的 2 cm 路线，`tools/wifinav_ap47_gallery.html.in` 绘制交互式楼层图和沿途 RSSI。生成的 JSON、HTML、截图和 ZIP 位于本机 `runtime/reports/wifinav_ap47_val1000_20261221/gallery10/`，不入库。

[AP47 同卡补算测速](experiments/wifinav_ap47_speed_2026-12-22.md) 的独立入口为 `tools/wifinav_ap47_speed.py`，`tools/wifinav_ap47_calls.py` 从历史重试掩码计算调用次数，`tools/wifinav_ap47_speed_check.py` 复验三版日志和配对结果。三者均不参与千题调度。

[AP47 新场景检查与千题运行](experiments/wifinav_ap47_val1000_2026-12-21.md)。`tools/wifinav_ap47_policy.py` 固定同分、回退和放量判据，`tools/wifinav_ap47.py` 负责分批构图、计分与验收，`tools/wifinav_ap47.sh` 负责三卡调度，`tests/test_wifinav_ap47.py` 校验关键规则。

## 2026-12-19 逐任务 AP 测试集重做

[100 题验收](experiments/wifinav_ap_100_2026-12-20.md)。`tools/wifinav_ap_100.py` 固定新增五层，`wifinav_ap_100_run.py` 负责评分与核验，`wifinav_ap_100_queue.py` 负责并发，`wifinav_ap_100.sh` 和 `wifinav_ap_100_handoff.py` 仅用于本次任务调度与原队列交接。单测见 `tests/test_wifinav_ap_100.py`。已验收 pilot01 临时分块归档与恢复用 `tools/wifinav_ap_pilot_archive.py`。 `wifinav_ap_100_prefill.py` 只提前补算已入围的整图，`wifinav_ap_100_check.py` 核验 22 + 78 题、分位置上限做配对对照并导出 CSV，`wifinav_ap_100_view.py` 从精算场重建逐题图。附加检查见 `tests/test_wifinav_ap_100_check.py`。 `wifinav_ap_100_ceiling.py` 在验收后仅用已入选位置的精算图估算改分配的空间。 `tools/wifinav_ap_100_ties.py` 只读回放初筛同分时的不同选择，测试见 `tests/test_wifinav_ap_100_ties.py`。

[楼层 48 备选位置试验](experiments/wifinav_ap_floor48_2026-12-20.md)。`tools/wifinav_ap_floor48.py` 固定原路、候选和缓存对照，`wifinav_ap_floor48_run.py` 补算并冻结，`wifinav_ap_floor48_score.py` 做互补提名和回退统计，`wifinav_ap_floor48_check.py` 在本机重放核对，单测见 `tests/test_wifinav_ap_floor48.py`。 `tools/wifinav_ap_floor48_view.py` 使用复核后的 2 cm 信号场逐题生成双图对照。 `tools/wifinav_ap_floor48_assist.py` 按最后一张图辅助精算，`tools/wifinav_ap_floor48_diagnose.py` 复读存档分配并核对未决原因。

[同层最多三处 AP 的共享回放](experiments/wifinav_ap_shared3_2026-12-20.md)使用 `tools/wifinav_ap_shared3.py` 在 5 cm 锁定每题位置，`tools/wifinav_ap_shared3_report.py` 核对 2 cm 收据并单列事后回退，测试见 `tests/test_wifinav_ap_shared3.py`。

[同卡测速和选址复核](experiments/wifinav_ap_speed_2026-12-20.md)包含单 AP 确定性候选压缩、三层分块重复计时及跨场景初筛实例。`tools/wifinav_ap_speed.py` 只在隔离进程内测速，`tools/wifinav_ap_speed_check.py` 校验已固定的输入、顺序和一致性，按总秒数计算倍率。

[NVIDIA RadioMapSolver 两层试算](experiments/wifinav_ap_radiomap_2026-12-20.md)记录整图有效覆盖、与当前多径合成的 −75 dBm 判定差异及后续提速验证条件。

[跨场景 20 题批量对照](experiments/wifinav_ap_holdout_2026-12-20.md)使用 `tools/wifinav_ap_holdout_replay.py` 核查旧结果与场景排除表，`tools/wifinav_ap_holdout.py` 抽样、排序、匹配和复核，`tools/wifinav_ap_holdout.sh` 调度 GPU。

[逐任务扩池实验](experiments/wifinav_ap_expand_2026-12-20.md) · [选址方案](experiments/wifinav_ap_plan_2026-12-20.md) · [诊断](experiments/wifinav_ap_diagnosis_2026-12-20.md)。`tools/wifinav_ap_extend.py` 和同名 shell 脚本复核指定点。`wifinav_ap_pool.py`、`wifinav_ap_early.py`、`wifinav_ap_dense.py` 依次用于筛选、提前补算和整图求解。`wifinav_ap_flow.sh` 调度空闲卡，`wifinav_ap_refine.py` 做 2 cm 复核和同层匹配，`wifinav_ap_compare.py` 生成本机对照图。

tools/wifinav_task_ap_candidates.py 为固定任务提名可安装点与随机对照，tools/wifinav_task_ap.py 负责仿真、重算、冻结与导出；tools/wifinav_task_ap_random.py 生成全量不放回随机对照坐标。[方案和运行记录](experiments/wifinav_task_ap_2026-12-19.md)。

tools/wifinav_task_ap_candidates.py 的 local-geometry 和 nominate --local-probe 分别在 Habitat 和 Sionna 环境中生成合法局部备选和逐题 AP 提名。旧版不传该选项，保留原排名。

tools/wifinav_task_ap_sparse.py 用原图恢复三维最短路，对备选路线检查通行，并在冻结的完整 RSSI 场上复核少量采样点能否用于候选筛选。 tools/wifinav_task_ap_radio_rank.py 在 5 cm 原接收格上验证沿线抽算、按实际 RSSI 给 AP 排序，每题至多一处进入完整场和正式求解。

tools/wifinav_task_ap_last_screen.py 从固定候选池冻结末轮每题一个新点，核验可复用收据，并合并原 20 题的逐题报告。tools/wifinav_task_ap_fine.py 单独冻结入选点的 2 cm 信号复核和配对报告。

tools/wifinav_task_ap_fine_report.py 按清单 SHA 和楼层、源行合并 5 cm 初筛与 2 cm 独立复核，在本机生成逐任务对照 HTML。它只读取验收产物，筛选和求解由原脚本完成。

## 2026-12-19 固定最短路的 5 cm 选址试验

tools/wifinav_ap5.py、wifinav_ap5_solve.py 和 wifinav_ap5_report.py 依次做候选提名与渲染、配对求解、离线报告。本机 runtime/reports/wifinav_ap5_20261219/index.html。[记录](experiments/wifinav_ap5_2026-12-19.md)。

## 2026-12-19 按真实路线选址

tools/wifinav_route_sites.py 固定同层任务分组和共享位置，tools/wifinav_route_report.py 与模板用于离线审阅。[试验记录](experiments/wifinav_route_sites_2026-12-19.md)。

## 2026-12-19 AP 换位验收

新增 tools/wifinav_expand.py 复筛可比较楼层，tools/wifinav_swap_follow.py 审核两轮信号并冻结候选，tools/wifinav_swap_compare.py 按批次哈希校验原图和停点。[验收记录](experiments/wifinav_expand_2026-12-19.md)。

## 2026-12-18 验证集 AP 全层复核

`tools/wifinav_position*.py` 复核安装位置、独立点对、原位路径、分离距离上限与候选信号。模板为 `tools/wifinav_position_report.html.in`。[验收记录](experiments/wifinav_position_2026-12-18.md)。

## 2026-12-18 Train 全层 2 cm AP 对照

`tools/wifinav_link*.py` 处理全层仿真、独立点对选址、找物任务路线与半米内可行性复核。报告模板为 `tools/wifinav_link_report.html.in`。[验收记录](experiments/wifinav_link_2026-12-18.md)。

## 2026-12-17 Train 改道空间复核

`tools/wifinav_potential*.py` 用于2 cm 图上绕障路线搜索、上限核验及本机报告生成。[复核记录](experiments/wifinav_potential_2026-12-17.md)。

## 2026-12-17 手选 AP 训练楼层小试

`tools/wifinav_hand*.py` 用于冻结手选位置、初筛、2 cm 局部查验和本机报告生成。[复核记录](experiments/wifinav_hand_2026-12-17.md)。

## 2026-12-17 AP 候选排名复核

`tools/wifinav_branch_*.py` 用于训练楼层候选位置排名、两轮复核、2 cm 全层或局部检查和本机对照报告。[复核记录](experiments/wifinav_siting_2026-12-17.md)。

## 2026-12-17 通信参考路线与选址验收

`tools/wifinav_trade*.py` 用于训练楼层的 2 cm 选路、独立任务图、稀疏选址复核、成对验收及本机交互报告。[验收记录](experiments/wifinav_trade_2026-12-17.md)。

## 2026-12-17 训练楼层 2 cm 路线复核

`tools/wifinav_dense_*.py` 及同名报告模板用于 2 cm 信号重算、非封路几何图、沿线核验和近似等长路线检查。[复核记录](experiments/wifinav_dense_2026-12-17.md)。

## 训练楼层 AP 选址

`tools/wifinav_site.py` 按楼层几何筛选候选，`wifinav_retest_radio.py` 执行信号仿真，`wifinav_site_audit.py` 复核选址和地图通路，`wifinav_site_focus.py` 加密争议格，`wifinav_site_report.py` 导出摘要并配合同名模板在本机生成报告。[试验记录](experiments/wifinav_site_2026-12-17.md)。

## 复验与换点验收

`tools/wifinav_recovery.py` 统一搜索和重放，`wifinav_retest_routes.py` 做受限重规划，`wifinav_retest_radio.py` 与 `wifinav_retest_assess.py` 同预算比较 AP，`wifinav_retest_verify.py` 按整段独立复核。[结果及限制](experiments/wifinav_retest_2026-12-17.md)。

## 沿途恢复判定与训练场景选址

`tools/wifinav_spatial.py` 复核恢复与争议点，`wifinav_spatial_compare.py` 做独立计分，`wifinav_reference_guard.py` 和 `wifinav_guard_replay.py` 做发布检查和历史重放。同目录 `wifinav_train_{layout,check,pairs,audit}.py` 分别准备路线、筛选位置、计算独立组和核查任务。`wifinav_spatial_acceptance.py` 从归档信号独立复算两组 Train 计分。用 `wifinav_spatial_report.py` 与同名 HTML 模板生成本机报告。[结果和复核入口](experiments/wifinav_spatial_2026-12-17.md)

## AP 新旧位置对照

`tools/wifinav_ap_preview.py` 检查楼面、净空并生成候选。`tools/wifinav_ap_preview_report.py` 与同名 HTML 模板仅在本机生成交互地图和坐标表。[五层预览](experiments/wifinav_ap_preview_2026-12-17.md)

## 改道潜力初筛

`tools/wifinav_detour.py` 在服务器生成两轮楼层点对，`tools/wifinav_detour_report.py` 与同名 HTML 模板复核并在本机渲染。[筛查记录](experiments/wifinav_detour_2026-12-17.md)列出 75 层分组、试点建议、复现命令和验收边界。

## 验证集 AP 选址

[配对布局设计、候选筛查及小批验证](design/wifinav_val_ap_layout_2026-12-17.md)记录原布局与挑战布局的关系。六项选址原则见[主计划](../plan.md)，具体参数尚待试点验证。

## 验证集 2 cm 交互审阅

`tools/wifinav_val2_review.py` 与同名 HTML 空模板负责复算和可视化，测试见 `tests/test_wifinav_val2_review.py`。`diagnostic` 只读取固定的暂停批次，`export` 需要正式路线清单。含数据的报告只放本机 `runtime/reports/wifinav_val2_20261217/index.html`。见[验收和复现说明](experiments/wifinav_val2_review_2026-12-17.md)。

## 验证集并行补算

`tools/wifinav_val_parallel.py` 为 05 批次的队尾并行工具，复用显卡路线入口。`tests/test_wifinav_val_parallel.py` 检查队列间隔和拒绝覆盖。[临时并发及耗时](experiments/wifinav_routes_cuda_2026-12-16.md)

## 2 cm 显卡路线计算

`tools/wifinav_route_cuda.py` 复用信号图与 Val 优先验收流程，按 `navigation_cuda01/` 隔离结果。`tools/wifinav_chords.py` 与 `.cu` 统一正反方向并执行批量积分，`tools/wifinav_route_native.py` 与 `tools/wifinav_route_search.cpp` 加速约束检查。测试见 `tests/test_wifinav_chords.py` 和 `tests/test_wifinav_route_native.py`。[运行与验证](experiments/wifinav_routes_cuda_2026-12-16.md)

## 2 cm 极小穿透分量复核

`tools/wifinav_through.py` 对缺失的直穿分量复核有效性，复用原 pair 的计算和 Val 优先顺序。测试见 `tests/test_wifinav_through.py`。[排查与断点续算](experiments/wifinav_through_2026-12-15.md)。

## 补算扩批复验

`tools/wifinav_wide.py` 与 `tests/test_wifinav_wide.py` 复查更大批量。实验入口 `tools/wifinav_wide_run.py` 仅允许验收通过的报告。本轮两档均未通过，正式生产继续使用原 pair。[实验记录](experiments/wifinav_wide_2026-12-15.md)。

## 双网格补算加速

`tools/wifinav_batch2.py` 负责同卡配对重放及接收点分组。`tools/wifinav_batch2_run.py` 复读凭据并接入原有分区流程，`tests/test_wifinav_batch2.py` 检查精度与块来源。[加速与验收记录](experiments/wifinav_batch2_2026-12-15.md)。

## 双网格正式入口

`tools/wifinav_grid2_pipeline.py` 依次执行 Val 无线、Val 导航及放行、Train 无线、Train 导航及放行。`tools/wifinav_nav2.py` 在每层上构建 2 cm 离线参考。`tests/test_wifinav_dual_grid.py` 验证续算和放行。见[目录、日志和验收要求](experiments/wifinav_dual2_2026-12-15.md)。

## 2 cm 无线生产与导航计时

`scripts/wifinav_grid2.py` 管理无线图分块、重启和校验。`tests/test_wifinav_grid2.py` 为相应回归测试。`tests/time_wifinav_nav2.py` 独立给导航图计时。服务器 `runtime/diagnostics/wifinav_grid2_20261215/` 下的 run01 和 nav01 区分生产与计时。见[方法和结果](experiments/wifinav_grid2_2026-12-15.md)。

## 无线网格耗时评估（2026-12-15）

`scripts/wifinav_grid_timing.py` 生成五档原生切片并抽样计时，`scripts/wifinav_grid_repeat.py` 复测慢批，`tests/audit_wifinav_grid_timing.py` 核对两批输出与估时。[记录](experiments/wifinav_grid_timing_2026-12-15.md)

## 训练楼层连续弱区与信号复核（2026-12-15）

`scripts/wifinav_ray_{union,convergence,refine}.py` 复核困难点，`scripts/wifinav_continuous.py` 计算满足连续弱区上限的最短路，`scripts/wifinav_continuous_audit.py` 和 `tests/audit_wifinav_continuous.py` 负责实际规划与独立复算。[验收记录](experiments/wifinav_continuous_2026-12-15.md)

## 未解点的补算和判定（2026-12-15）

`scripts/wifinav_radio_{repair,stress,confirm}.py` 分别负责逐档补算、跨预算核验与低证据点复核。`tests/audit_wifinav_radio_repair.py` 独立检查六批产物和参考路线交集。[结果与限制](experiments/wifinav_radio_repair_2026-12-15.md)

## 训练楼层离线功率加速（2026-12-15）

`scripts/wifinav_radio_fast.py` 提供离线功率批量求解，`scripts/wifinav_radio_speed.py` 对比原程序、固定顺序对照与加速输出。`tests/test_wifinav_radio_fast.py` 检查拆分、路径顺序与判定。[运行记录](experiments/wifinav_radio_speed_2026-12-15.md)

## 训练楼层 AP 选址（2026-12-14）

`scripts/wifinav_ap160.py` 冻结位置与无线计算，`scripts/wifinav_ap160_recover.py` 复核及重算未完成块，`scripts/wifinav_ap160_routes.py` 规划与留出验证，`scripts/wifinav_ap160_review.py` 和同名 HTML 模板生成本机报告。测试见 `tests/test_wifinav_ap160.py`。[试验结果与路径](experiments/wifinav_ap160_2026-12-14.md)

## 验证集无线补算（2026-12-14）

`scripts/wifinav_val_{complete,refine,replan}.py` 补算信号与重建参考。配置 `configs/benchmark/wifinav_val_completion.json` 与 `scripts/wifinav_val_overlay.py` 读取新场。独立敏感性复查用 `scripts/wifinav_val_stress.py`，审阅用 `scripts/wifinav_val_review.py` 与同名 HTML 模板。报告仅放本机 `runtime/reports/wifinav_val_completion_20261214/index.html`。[完整记录](experiments/wifinav_val_completion_2026-12-14.md)。

## 首批 500 条 Train 轨迹（2026-12-14）

[验收记录](experiments/wifinav_train500_2026-12-14.md) · [采集器](../scripts/wifinav_collect.py) · [报告导出与渲染](../scripts/wifinav_collection_review.py) · [模板](../scripts/wifinav_collection_review.html)。本机报告 `runtime/reports/wifinav_train500_20261214/index.html` 不入库。

## 随车天线和训练样本复验（2026-12-13）

[12 条验收](experiments/wifinav_body_radio_2026-12-13.md) · [后处理入口](../scripts/wifinav_finalize_radio.sh) · [定向仿真和标签](../scripts/wifinav_body_radio.py) · [定位与权重核验](../tests/audit_wifinav_body_radio.py)。原生地图批次作为输入，当前训练区 12 条用服务器 `runtime/diagnostics/wifinav_body_radio_20261213/run01/tasks`。

## 扩采前无线复核（2026-12-13）

[采样、阵列与候选复核](experiments/wifinav_native_radio_audit_2026-12-13.md) · [训练区只读审计](../tests/audit_wifinav_native_radio.py)。

## 原生位置 CSI 复验（2026-12-13）

[逐任务记录](experiments/wifinav_native_ap20_2026-12-13.md)对应 `scripts/wifinav_native_ap20.py`、`scripts/wifinav_score_native_ap20.py`，地图和评分留在服务器，本机 HTML 在忽略目录。

## 历史位置误差复核（2026-12-13）

[影响范围与原始证据](experiments/wifinav_history_2026-12-13.md) · [只读复核脚本](../tests/audit_wifinav_history.py)。

## VLFM 共用地图（2026-12-13）

[12 条复核记录](experiments/wifinav_native_map_2026-12-13.md) · [读取同一地图和历史](../scripts/wifinav_native_inputs.py) · [验证模型输入](../tests/check_wifinav_native_features.py)。当前入口仍为 `scripts/wifinav_collect.sh`，新数据在 `runtime/diagnostics/wifinav_v2_collect_20261213/native01`。下方 12 月 12 日版供对照。

## 训练区 VLFM 样本采集（2026-12-12）

[采集记录](experiments/wifinav_v2_collect_2026-12-12.md) · [批次入口](../scripts/wifinav_collect.sh) · [单卡服务](../scripts/wifinav_collect_gpu.sh) · [采集与离线标注](../scripts/wifinav_collect.py) · [独立复核](../tests/audit_wifinav_collect.py)。服务器 `runtime/diagnostics/wifinav_v2_collect_20261212/train01`。机器人可用历史与评分标签分文件保存。

## 当前 5 cm 无线参考（2026-12-12）

[验收和复跑](experiments/wifinav_v2_route5_2026-12-12.md) · [活动索引](../configs/benchmark/wifinav_v2_references.json)。服务器入口 `scripts/wifinav_v2_references.py` 验证并读取 train01 和 val01。生成、复核、导出与本机报告分别使用 `wifinav_v2_route5.py`、`audit_wifinav_route5.py`、`export_wifinav_route5.py` 和 `render_wifinav_route5.py`。原 15 cm 产物和旧 HTML 保留原位。5 cm 对照页为本机 `runtime/reports/wifinav_v2_route5_20261212/index.html`。

## WiFiNav v2 训练任务 10,000 条（2026-12-12）

[场景切分、未解复核、路线验收和指纹](experiments/wifinav_v2_train10000_2026-12-12.md)。脚本均位于 `scripts/`。以 `wifinav_v2_unknown.py` 和 `probe_wifinav_v2_train_gaps.py` 诊断缺值，`wifinav_v2_expand.py`、`wifinav_v2_expand_radio.py` 扩充任务和信道，复用路线、审计、重放和评分入口，`package_wifinav_v2_train.py` 出分组与可用标签掩码。服务器 `runtime/diagnostics/wifinav_v2_train10000_20261212/` 下的主清单为 `audit03/manifest.json`，分区索引为 `package03/index.json`。本机 `runtime/reports/wifinav_v2_train10000_20261212/index.html` 供审阅 110 个训练场景。

## WiFiNav v2 验证集（2026-12-12）

[Val 1000 双版本对照与复评](experiments/wifinav_v2_val1000_2026-12-12.md)。以 `scripts/wifinav_v2_val.py` 固定原始任务、分配 AP 与生成无线场，复用 v2 路线、审核、重放和评分入口。服务器主清单为 `runtime/diagnostics/wifinav_v2_val1000_20261212/audit01/manifest.json`，`scripts/review_wifinav_v2_val.py` 单独读取旧版参考与 957 条轨迹。本机 `scripts/render_wifinav_val.py`、`scripts/wifinav_v2_pair.html` 与 `scripts/wifinav_val.js` 生成 `runtime/reports/wifinav_v2_val1000_20261212/index.html`。新旧版本分目录保存。

## WiFiNav v2 开发批（2026-12-12）

[Train 500 无线修订](experiments/wifinav_v2_radio_repair_2026-12-12.md) 由 `scripts/wifinav_v2_rebuild.py` 在固定 AP 上重算两档传播上限，使用 `scripts/compare_wifinav_v2_repair.py` 验证配对并复评旧路线。本机 `scripts/render_wifinav_v2_pair.py --repair` 生成三版可切换报告 `runtime/reports/wifinav_v2_train500_20261212/index.html`。

[Train 500 布局对照](experiments/wifinav_v2_ap_pair_2026-12-12.md) 使用 `scripts/wifinav_v2_layout.py` 分层放置，`scripts/compare_wifinav_v2.py` 配对核验，本机 `scripts/render_wifinav_v2_pair.py` 生成同目录 `ap-layout.html`（原布局对照，修订前的信号场）。

[首批 Train 500](experiments/wifinav_v2_train500_2026-12-12.md) 的制作入口为 `scripts/wifinav_v2_{train,radio,routes}.py`，验收与判分入口为 `scripts/{audit,replay,score}_wifinav_v2.py`。本机运行 `scripts/render_wifinav_v2.py` 生成离线报告，成品位于 `runtime/reports/wifinav_v2_train500_20261212/center.html`。与原 Val 分开存放。

## 当前目录

```text
WIFI+Nav/
├── README.md                                    # 仓库入口、当前状态和执行顺序
├── .gitignore                                   # 本机状态、认证、模型/数据和运行产物忽略规则
├── AGENTS.md                                    # 新聊天读取计划与维护进度的项目约定
├── plan.md                                      # 当前项目计划、进度、里程碑、待办
├── configs/data/server_paths.json               # 原 R2R-CE 路径及新基准配置入口
├── configs/data/objectnav_hm3d_v2.json           # HM3D ObjectNav v2 独立数据入口
├── configs/benchmark/objectnav_train_ap_review_v1.json # 首批 train 任务与 AP 审阅配置
├── configs/model/qwen35b.json                    # 固定模型revision与服务初值
├── configs/navigation/r2r_dev.json               # 固定首条任务、观察/动作和控制预算
├── configs/wireless/r2r_conn_v0.json             # 路线A信号、阈值与确定性seed
├── configs/benchmark/pilot_v0.json               # B2固定任务选择/AP布局与运行预算
├── configs/benchmark/oracle_smoke_v0.json         # B3两场景/三布局/三权重接线协议
├── configs/benchmark/oracle_full_v1.json          # 完整10任务与预先固定的验收门
├── configs/ops/four_gpu_queue.json               # 四卡等待阈值与已冻结模型恢复负载
├── configs/ops/four_gpu_queue.json               # 四卡连续空闲条件与模型恢复负载
├── configs/ops/four_gpu_queue.json               # 四卡连续空闲条件与模型恢复负载
├── scripts/
│   ├── download_model.py                        # 模型下载与镜像SHA256核验
│   ├── install_hm3d_train.py                    # 验证归档与安装官方 ObjectNav 引用的 HM3D 场景
│   ├── install_hm3d_val.py                      # 核验并安装正式 val 所引用的场景
│   ├── build_objectnav_benchmark.py             # 小批验收和全量单 AP 制作入口
│   ├── audit_objectnav_benchmark.py             # 独立核对清单、AP、参考路线和随机样本
│   ├── audit_objectnav_val_navmesh5.py          # 5 cm 正式 val 资格、SPL、AP 与路线离线复核
│   ├── rebuild_objectnav_val_navmesh5.py        # 957 条 5 cm 正式迁移、双采样路线和验收
│   ├── expand_objectnav_val_navmesh5.py         # 1,000 条正式扩容、无线产品和评分核验
│   ├── verify_objectnav_graph_partitions.py      # 按任务分区复核路径的可通行性
│   ├── run_objectnav_eval.py                   # v1.1 单层闭环、VLFM NoSignal、基线配对和真实动作回归
│   ├── run_objectnav_sim_compare.py            # 两版 Habitat 配对闭环、原始位姿共同评分
│   ├── capture_objectnav_navmesh_comparison.py # 固定动作重放，导出两种网格的 Habitat 帧
│   ├── render_objectnav_navmesh_comparison.py  # 合成同步播放的本机 MP4
│   ├── run_objectnav_navmesh_pilot.py           # 固定 train 小批的网格重建、VLFM 配对和复算
│   ├── run_objectnav_apex_pilot.py              # ApexNav 公开参数的小批 VLFM 与停车复算
│   ├── run_objectnav_navmesh_medium.py         # 5 cm 网格、48 条开发闭环与双阈值评分
│   ├── run_objectnav_dev.py                    # 冻结 train 样本的 NoSignal 闭环与失败诊断
│   ├── run_objectnav_vlfm_rssi_holdout.py      # 独立开发集 24 对 VLFM 路线信号验证
│   ├── run_objectnav_vlfm_rssi_prediction.py   # 历史 RSSI 与反推 AP 的离线比较
│   ├── audit_objectnav_ap_location.py         # 冻结轨迹前缀的 AP 定位精度比较
│   ├── audit_objectnav_ap_reproduction.py     # 10 条遮挡场景 AP 定位复现、校准和评分
│   ├── audit_objectnav_ap_grid.py             # Ma 网格搜索，复用原十条轨迹比较修正前后
│   ├── audit_objectnav_vlfm_maps.py           # 固定动作与深度回放，导出逐步建图快照
│   ├── audit_objectnav_ap_local_map.py        # 同步比对 RSSI、局部图与完整墙图估计
│   ├── audit_objectnav_ap_csi.py              # 合成 CSI 方位及冻结轨迹 AP 定位验收
│   ├── audit_objectnav_ap_receiver.py         # 用 20 条冻结轨迹验收机载多径 CSI 定位
│   ├── audit_objectnav_wireless_reception.py  # 冻结轨迹的同包 RSSI、CSI 及缺测记录
│   ├── objectnav_receiver_v2.py                # 近重合反射合并和 CSI 定位置信判定
│   ├── audit_objectnav_receiver_v2.py          # 两组开发轨迹的新旧接收器配对验收
│   ├── audit_objectnav_frontier_prediction.py # 锁定候选和仿真标签、重放原动作并逐点评分
│   ├── audit_objectnav_frontier_rssi_errors.py # 核对候选误判的历史读数、图权重与仿真损耗
│   ├── audit_objectnav_known_ap_csi.py        # 同包 RSSI/CSI 的已知 AP 候选点配对评估
│   ├── audit_objectnav_csi_false_safe.py     # 拆解已知 AP 下弱信号判成达标的逐点误差
│   ├── audit_objectnav_rssi_unknown_map.py  # 同批核验未知段禁止提升 RSSI 的规则
│   ├── audit_objectnav_rssi_unknown_transfer.py # 五场景冻结轨迹与同源接收器独立复验
│   ├── audit_objectnav_rssi_unknown_scale.py # 百条归档轨迹的候选 RSSI 规模对照
│   ├── audit_objectnav_rssi_anchor_failures.py # 百条批次的地图未知与历史读数借用归因
│   ├── audit_objectnav_rssi_anchor_proxy.py # 本机旧 RSSI 归档的最近读数对照
│   ├── audit_objectnav_rssi_anchor_reweight.py # 根据已观测遮挡和方向重加权历史 RSSI
│   ├── freeze_objectnav_rssi_anchor_holdout.py  # 按 ID 固定独立归档轨迹
│   ├── mesa_egl_software.c                   # 仅在 CPU 渲染进程选择 Mesa 软件 EGL
│   ├── audit_objectnav_known_ap_neural.py     # 固定前缀的神经网络与 NeWRF 核心小样
│   ├── audit_objectnav_frontier_gp.py         # 普通 GP、WGPPL 和固定候选步数对照
│   ├── objectnav_frontier_rssi.py            # 共用历史 RSSI 样本的候选预测和局部图权重
│   ├── objectnav_vlfm_baseline.py              # 隔离 VLFM 原版策略、映射 RGB-D 观测与离散动作
│   ├── audit_objectnav_dev_failures.py          # Habitat 重放核查越层和无效 STOP
│   ├── objectnav_progress_baseline.py          # 开发用卡住恢复与提前停车对照
│   ├── score_objectnav_trace.py                 # Habitat 导航指标和多墙 RSSI 轨迹评分
│   ├── build_objectnav_train_ap_review.py        # 先于 RSSI 固定同层任务与 AP 候选
│   ├── run_objectnav_ap_radio.py                 # CPU 重算各 AP 候选的多墙 RSSI 与纹理
│   ├── audit_objectnav_train_route_pair.py      # 固定端点的受控绕行对照
│   ├── solve_objectnav_rssi_graph.py            # 构建可通行图并求 RSSI 最优路线
│   ├── render_objectnav_ap_smoke.py             # 本机生成离线 ObjectNav AP 报告
│   ├── serve_model.py                           # 使用已有vLLM环境启动服务
│   ├── wait_for_gpus.py                         # 等四卡空闲、互斥启动模型并图文验收
│   ├── bootstrap_model.sh                       # 下载完成后启动服务
│   ├── probe_model.py                           # 文本/单图/多图服务验收
│   ├── check_habitat_task.py                    # 真实场景/RGB-D/动作验收
│   ├── run_vln_episode.py                       # 单条VLM导航与RSSI闭环入口
│   ├── generate_pilot.py                        # 运行前固定10任务/30 case清单
│   ├── run_pilot.py                             # 串行NoSignal和明确错误/超时记录
│   ├── replay_pilot.py                          # 一轨迹三AP回放与任务级汇总
│   ├── audit_pilot_signals.py                   # 可导航探针位置的信号重复性审计
│   ├── diagnose_oracle.py                       # 固定局部目标的离线绕行诊断
│   ├── build_single_floor_ap_review.py          # 全train单层范围审计与20任务AP布局数据（服务器CPU）
│   ├── render_ap_review_html.py                 # 本机生成离线交互AP校正报告，不上传报告
│   ├── compare_pilot_interfaces.py              # 同清单接口消融的配对汇总
│   ├── run_oracle_pilot.py                      # 同规划器NoSignal/StaticMap闭环检查
│   ├── evaluate_oracle.py                       # 全case/固定基线子集验收与CSV
│   ├── plot_oracle.py                           # 验收JSON生成导航—通信取舍图
│   └── plot_pilot.py                            # 报告生成独立PNG/PDF诊断图
├── src/connectivity_vln/
│   ├── navigation/                              # R2R任务、模型工具决策与局部规划
│   ├── signal_simulation/                       # 路线A确定性RSSI查询
│   └── evaluation/                              # 运行后导航指标
├── docs/
│   ├── PROJECT_STRUCTURE.md                     # 本文件：目录地图和资料索引
│   ├── DATASETS.md                              # 服务器实际数据副本、规模与来源
│   ├── LOCAL_ENVIRONMENT.md                     # 本机环境和服务器接入登记
│   ├── experiments/
│   │   ├── b3_full_2026-11-12.md                 # 70执行/90case完整No-Go与错误分组
│   │   ├── b3_controller_repair_2026-11-12.md    # 离散动作与层高边界修复
│   │   ├── b3_oracle_2026-11-11.md               # B3诊断、18case与收益门判断
│   │   ├── b2_no_review_2026-11-11.md            # 关闭复核消融与接口冻结
│   │   ├── b2_interface_v1_pair_2026-11-10.md     # 接口配对结果、回退与开销
│   │   ├── navigation_interface_v1_2026-11-10.md  # 接口修复与针对性复核
│   │   ├── b2_pilot_2026-11-09.md                # 10任务/30回放与失败/覆盖诊断
│   │   ├── b1_first_episode_2026-11-05.md          # 首条导航+RSSI闭环证据与边界
│   │   ├── project_storage_2026-11-04.md           # 资产归项目目录及迁移验收
│   │   └── server_bootstrap_2026-11-04.md          # 服务器部署与验收记录
│   ├── references/
│   │   ├── connectivity_aware_vln_project_proposal_2026-10-15.pdf
│   │   ├── wifi_aware_vln_literature_review_2026-10-15.pdf
│   │   ├── social_navigation_backbone_review_2026-11-02.md
│   │   ├── objectnav_frontier_rssi_online_review_2026-12-01.md
│   │   ├── api_cost_review_2026-11-03.md
│   │   ├── local_zero_shot_feasibility_2026-11-03.md
│   │   └── backbone_selection_report_2026-11-03.md
│   ├── archive/
│   │   ├── radionav/                             # 先前 X-NavDP/RadioNav 方案
│   │   │   ├── RadioNav-v4.md
│   │   │   └── RadioNavDP-v3.md
│   │   └── radiofrontier/                        # 更早的 ObjectNav/CSI/AP belief 方案
│   │       ├── RadioFrontier-v2.1.md
│   │       ├── RadioFrontier-v2.md
│   │       ├── project_plan.md
│   │       └── action_plan.md
│   └── design/
│       ├── r2r_conn_benchmark_plan_v0.md          # 当前任务与benchmark分阶段制作计划
│       ├── b2_pilot_protocol_v0.md               # B2执行前固定的样本/AP/信息/时间协议
│       ├── b3_oracle_protocol_v0.md              # 统一规划器及分阶段检查/扩展门槛
│       ├── b3_full_protocol_v1.md                # 完整开发集运行前冻结的收益规则
│       ├── task_benchmark_research_plan.md         # 任务选择与benchmark修改的调研任务单
│       └── radiofrontier/                        # RadioFrontier 现实/半现实演示设计
│           ├── demo_scenario.md
│           └── real_world_setup.md
├── data/                                        # 仅服务器：任务/场景实际副本，Git忽略
├── models/                                      # 仅服务器：实际模型权重，Git忽略
├── runtime/                                     # 仅服务器：日志/缓存/清单/PID，Git忽略
├── tests/test_weighted_planner.py                # 双路径、信息隔离、断图与缓存测试
├── tests/test_oracle_gate.py                     # 防止早停/错误前缀/分母变化误判收益
├── tests/test_gpu_queue.py                       # GPU条件、互斥、竞争、取消与图文验收模拟
├── tests/test_gpu_queue.py                       # 忙碌/稳定空闲/复查竞争/互斥/取消测试
└── .obsidian/                                    # Obsidian 本地工作区设置
```

根目录还可能有 `.DS_Store`，这是 macOS 自动生成文件，不属于项目资料。

## 文档索引

| 类型 | 文件 | 用途 |
|---|---|---|
| 当前交接与进度 | [plan.md](../plan.md) | 第 0 节记录 ObjectNav 主线，后续章节保留原 R2R-Conn 工作证据 |
| 当前任务数据 | [HM3D ObjectNav v2](DATASETS.md#当前主线hm3d-objectnav-v2) | 官方任务包、已安装场景及剩余资源状态 |
| 当前评测 | [v1.1 单层闭环验收](experiments/objectnav_benchmark_v11_acceptance_2026-11-28.md) | 评分协议、结果、基线及第三方复跑入口 |
| 基线开发 | [NoSignal 开发首轮](experiments/objectnav_train_nosignal_2026-11-28.md) | 固定 train 闭环、失败分解和两项策略对照 |
| 基线复核 | [NoSignal 失败复核与独立场景验证](experiments/objectnav_train_nosignal_followup_2026-11-28.md) | 越层与停车复核证据和独立样本配对结果 |
| 外部基线 | [VLFM 接入](experiments/objectnav_vlfm_2026-11-28.md) | WiFiNav 接入、正式集暂停、官方原入口 v1 小批及复跑 |
| 版本对照 | [VLFM 100 条验收](experiments/objectnav_habitat_version_acceptance_2026-11-29.md) | 两版 Habitat 的 200 次真实闭环、配对评分与轨迹复核 |
| 小批基线 | [ApexNav 参数验收](experiments/objectnav_vlfm_apexnav_pilot_2026-11-29.md) | 冻结 20 条闭环、双阈值评分和无线轨迹复算 |
| 网格中批 | [5 cm VLFM 验收](experiments/objectnav_vlfm_navmesh5_medium_2026-11-29.md) | 六场景 48 条闭环、同轨迹双阈值与无线回放 |
| 正式迁移审计 | [5 cm 资格和路线审计](experiments/objectnav_val_navmesh5_audit_2026-11-29.md) | 1,000 条资格、SPL、原 AP 和双采样无线参考 |
| 正式集 5 cm | [957 条正式迁移](experiments/objectnav_val_navmesh5_957_2026-11-29.md) | 36 场景、74 层、SPL 和 RSSI 审核、20 条本机 HTML |
| 1,000 条正式集 | [全量构建与复核](experiments/objectnav_val_navmesh5_1000_2026-12-02.md) | 43 条增量、1 个新楼层 AP、SPL 与无线参考、质量限制 |
| 当前项目复核 | [WiFiNav 全链路复核](experiments/wifinav_project_audit_2026-12-02.md) | 正式集与基线覆盖、CSI 时点复算、预测和闭环缺口 |
| CSI 到前方 RSSI | [20 条开发对照](experiments/objectnav_csi_frontier20_2026-12-02.md) | 历史 RSSI、估计 AP 和真实 AP 同候选配对与独立复跑 |
| 已知 AP 的 CSI 数值预测 | [同包对照](experiments/objectnav_known_ap_csi_2026-12-05.md) | 固定候选、同源多径真值、轻量 CSI 与神经方法对照 |
| RSSI 数值扩大验证 | [百条规模对照](experiments/objectnav_rssi_unknown_scale_2026-12-05.md) | 15 场景、固定同包 RSSI、三组配对与独立场景复核 |
| RSSI 高估归因 | [逐点与独立场景](experiments/objectnav_rssi_anchor_validation_2026-12-05.md) | 657 条漏判的地图和历史权重诊断、独立 24 条试验 |
| 可见遮挡到前方 RSSI | [20 条遮挡修正对照](experiments/objectnav_frontier_obstruction_2026-12-04.md) | 同轨迹深度恢复、候选与沿途弱信号风险 |
| 正式基线 | [VLFM NoSignal 957 条](experiments/objectnav_vlfm_val957_2026-11-29.md) | 冻结口径、预检、资源状态与正式评测产物 |
| RSSI 开发对照 | [六对 VLFM 闭环](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md) | 冻结的开发任务、离线路线见证、历史读数对照与候选点读数对照 |
| 原 benchmark 制作 | [R2R-Conn制作计划v0](design/r2r_conn_benchmark_plan_v0.md) | 原 R2R-CE 路线与冻结开发实验的制作依据 |
| 阶段任务调研范围 | [任务调研任务单](design/task_benchmark_research_plan.md) | 保留历史讨论；不作为从零重选任务方向的要求 |
| 阶段选型记录 | [基座选型简报](references/backbone_selection_report_2026-11-03.md) | 旧首选已撤销；保留候选取舍与源码审计，当前选择见 plan.md |
| 原研究方案 | [连通性感知 VLN 项目小样](references/connectivity_aware_vln_project_proposal_2026-10-15.pdf) | 在线贝叶斯信号场、连通代价注入 VLN、实验路线 |
| 文献参考 | [WiFi 信号感知 VLN 调研](references/wifi_aware_vln_literature_review_2026-10-15.pdf) | 文献版图、gap 论证、仿真和数据资源调研 |
| 新增基座调研 | [Social Navigation 基座与规划接口](references/social_navigation_backbone_review_2026-11-02.md) | 模型配置、训练路线、作者代码及对当前项目的选型建议 |
| 评测规范调研 | [Social Navigation benchmark 对照](references/social_navigation_benchmark_review_2026-11-28.md) | 原论文协议、WiFiNav v1 验收差距和最小闭环发布检查 |
| 在线信号预测调研 | [从空图开始的候选 RSSI 预测](references/objectnav_frontier_rssi_online_review_2026-12-01.md) | 冷启动文献、算法输入、可复用代码和逐步验收 |
| API费用调研 | [API费用与预算测算](references/api_cost_review_2026-11-03.md) | 官方价格、地域/上下文档位与导航运行预算 |
| 本地部署调研 | [本地zero-shot可行性](references/local_zero_shot_feasibility_2026-11-03.md) | 用户报告4×4090条件下的模型容量与导航代码可用性 |
| 部署记录 | [服务器部署现场记录](experiments/server_bootstrap_2026-11-04.md) | 四步基础设施执行、资源、复用环境及服务验收 |
| B1首条闭环 | [首条导航与RSSI记录](experiments/b1_first_episode_2026-11-05.md) | 固定episode、信息隔离、失败修复、导航/RSSI指标及产物路径 |
| B2首轮pilot | [B2记录](experiments/b2_pilot_2026-11-09.md) | 固定10任务/30回放、失败分类、信号审计与当前限制 |
| 导航接口 v1 | [修复与复核](experiments/navigation_interface_v1_2026-11-10.md) | 工具校验、STOP复核、观察与无进展处理 |
| 接口配对结果 | [v0/v1固定清单复跑](experiments/b2_interface_v1_pair_2026-11-10.md) | 10任务/30回放、全部失败、SPL回退与复核开销 |
| 无复核消融 | [v1关闭STOP复核](experiments/b2_no_review_2026-11-11.md) | 独立开关、固定任务和基线冻结依据 |
| B3首轮协议 | [Oracle诊断与闭环检查](design/b3_oracle_protocol_v0.md) | 统一栅格规划器、双路径/局部目标诊断及两场景smoke；不是完整B3验收 |
| B3实际结果 | [首轮Oracle记录](experiments/b3_oracle_2026-11-11.md) | 局部目标诊断、已知限制和真实闭环状态 |
| B3共同执行器修复 | [离散动作与单层边界](experiments/b3_controller_repair_2026-11-12.md) | 六条历史轨迹证据、最小动作校验与新批次复跑 |
| B3完整开发集协议 | [固定10任务验收v1](design/b3_full_protocol_v1.md) | 70次执行/90case、几何入口门、固定配对子集与预先冻结的收益规则 |
| B3完整运行 | [固定开发集结果](experiments/b3_full_2026-11-12.md) | 实际执行状态、原始产物与正式开发门结论 |
| 四卡资源等待 | [排队与模型恢复](experiments/gpu_queue_2026-11-16.md) | 空闲条件、后台等待、状态查询与取消；新实验未排入 |
| 服务器任务与场景 | [DATASETS.md](DATASETS.md) | 实际文件副本，无软链接；任务规模、场景覆盖、复制校验和来源 |
| 本机/服务器 | [LOCAL_ENVIRONMENT.md](LOCAL_ENVIRONMENT.md) | 本机软件信息、服务器参数登记表和接入核对项 |
| 历史 RadioNav | [RadioNav v4](archive/radionav/RadioNav-v4.md)、[RadioNavDP v3](archive/radionav/RadioNavDP-v3.md) | X-NavDP 轨迹级未来无线预测方向；不作为现主线 |
| 历史 RadioFrontier | `archive/radiofrontier/` 下的 4 份文档 | ObjectNav、frontier、CSI/AP belief 方向的历史方案 |
| 历史 demo 设计 | `design/radiofrontier/` 下的 2 份文档 | RadioFrontier 的真实与半真实场景草案，不能视为当前 VLN 实验已完成 |

## 当前源码与后续结构

当前已有模型服务、真实场景验收、VLM导航、局部navmesh/共享风险栅格控制、RSSI查询、批量回放与诊断图代码。服务器模型在 `~/WiFiNav/models/`，日志/缓存/完整运行在 `~/WiFiNav/runtime/`，旧目录保存在 `~/WiFiNav_backups`。下述结构中的belief与正式规模评估仍待后续实现。

```text
WIFI+Nav/
├── README.md
├── plan.md
├── pyproject.toml / environment.yml
├── configs/{model,navigation,wireless,experiments}/
├── docs/{references,archive,design,experiments,decisions}/
├── src/connectivity_vln/
│   ├── signal_simulation/       # RSSI/覆盖场仿真接口
│   ├── belief/                  # 时间滤波、空间外推、不确定性
│   ├── navigation/              # VLN 适配、costmap、重规划触发
│   ├── evaluation/              # VLN、通信、开销与联合指标
│   └── visualization/
├── scripts/                     # 数据生成、服务/运行、评估
├── tests/
├── data/                        # 仅服务器：任务与场景实际文件，Git忽略
└── outputs/                     # 小型结果；模型和批量日志存服务器
```

源码、配置、数据和实验产物分开管理。大文件、密码、私钥和访问令牌不提交 Git；服务器数据路径和实验版本在环境说明及实验记录中追溯。

- `docs/experiments/empty_recovery_2026-11-17.md`：空候选修订、独立三次闭环协议及CPU候选路径诊断。
- `scripts/validate_empty_recovery.py`、`configs/benchmark/empty_recovery_validation_v1.json`：独立小验证入口；`configs/benchmark/candidate_routes_diagnostic_v1.json`：固定CPU诊断选择与扫描。

- `docs/experiments/benchmark_plan_review_2026-11-18.md`：模型恢复验收与benchmark优先方案的三Agent交叉审核、待冻结质量/评测合约和实施建议。

- `docs/design/r2r_conn_benchmark_v1.md`：BM0任务卡、信息权限与benchmark/参考基线边界；`docs/experiments/bm0_task_audit_2026-11-19.md`：原10任务文本/参考高度初审；`scripts/audit_bm0_tasks.py`：CPU源字段/GT层高与hash审计，非筛样。

- `docs/design/r2r_conn_benchmark_v1.md`：BM0任务卡，区分benchmark规则、真值权限与参考导航器限制；正式清单/评分参数仍待BM1–BM3。
- `docs/experiments/bm0_task_audit_2026-11-19.md`、`scripts/audit_bm0_tasks.py`：原10任务文本/源层高初审与CPU可复现来源诊断，不作正式语义或单层资格标注。

- `docs/design/bm1_manifest_contract_v0.md`、`src/connectivity_vln/evaluation/manifest.py`、`scripts/build_bm1_development.py`：BM1仅开发schema/actor输入分离及CPU试建，未冻结正式资格/清单。
- `docs/experiments/empty_recovery_validation_2026-11-19.md`：3次工程回归已结束，定点fallback验收通过但导航方法未通过收益门。

- `docs/experiments/bm1_schema_dev_2026-11-19.md`：6180a8d开发schema在固定10任务/30case的实际CPU验证与hash；非正式资格/发布验收。

- `docs/design/bm3_radio_and_refusal_v0.md`、`src/connectivity_vln/evaluation/radio_metrics_v1.py`、`tests/test_radio_metrics_v1.py`：路线兼容AP/拒绝/跨层规范与独立latent暴露参考计算器；不替换旧评分，在线机制待实现。
- `configs/benchmark/single_floor_ap_review_v1.json`、`src/connectivity_vln/benchmark/single_floor.py`、`scripts/build_single_floor_ap_review.py`、`scripts/render_ap_review_html.py` 、`scripts/ap_review_report/` 与 `scripts/export_ap_review_topdown.py`：训练split单层资格审计、20任务/5场景候选AP布局与带 Habitat 俯视底图的本机 AP 布局校正 HTML；真实产物在本机`runtime/reports/`，不是发布清单或导航结果。
- `docs/experiments/single_floor_ap_review_2026-11-19.md`：单层审阅批次真实统计、源/配置/产物hash、选中任务和待闭合项；20条AP实际坐标详见本机报告。
- `scripts/prepare_rss_pilot.py`、`scripts/run_rss_raytrace_pilot.py` 与 `configs/wireless/rss_pilot_v{1,2}.json`：单层 RSSI / Sionna RT 对照；版本与结果见[试点记录](experiments/rss_propagation_pilot_2026-11-19.md)。
- `scripts/run_rss_multiwall_pilot.py` 与 `configs/wireless/rss_multiwall_pilot_v1.json`：语义面直达路径与穿透损耗敏感性，见[多墙试点记录](experiments/rss_multiwall_pilot_2026-11-19.md)。
- `scripts/run_single_floor_multiwall_dev.py` 与 `configs/benchmark/single_floor_multiwall_dev_v1.json`：首版多墙 RSSI 的 5 场景 20 路线开发验收。
- `scripts/prepare_ap_review_revision.py`：校验 HTML 导出的 AP 草稿和 Habitat 同层可达性，为后续多墙重算生成独立 AP 数据、审核副本和配置。命令见[单层审阅记录](experiments/single_floor_ap_review_2026-11-19.md#ap-草稿验收与重算)。
- `scripts/audit_single_floor_route_opportunities.py` 与 `configs/benchmark/single_floor_route_opportunity_v1.json`：固定 20 条 train 路线的 BM1/BM2 复验与局部绕行筛查。诊断坐标只留在 `runtime/`；[协议与验收](experiments/single_floor_route_opportunity_2026-11-20.md)。
- `scripts/recheck_single_floor_route_opportunity.py`、`scripts/audit_route_witness_semantics.py`：对选定离线见证复查等步长传播、同端点和门／地标线索，产物用于人工语义审阅。
- `scripts/export_multiwall_ap_preview.py`：为已计算的 AP 导出多墙覆盖网格，渲染器嵌入本机 v5 报告。
- `scripts/export_ap_review_scene_views.py` 与 `scripts/tools/decode_basis_ppm.cpp`：从 Matterport 原始纹理预渲染并对齐 v6 的场景俯视图。
