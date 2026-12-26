# 本机环境与服务器接入记录

**2026-12-27 [AX210 校准与公开数据定位复核](experiments/wifinav_ax_calib_2026-12-27.md)**　服务器主树 `96bdaab`，独立 CPU 运行，不改千题。项目 `runtime/diagnostics/` 下的 `wifinav_ax_calib_20261227.k6fWaDCz` 保存复现命令、脚本、锁定配置、报告和校验。4TU 提取在 `wifinav_ax210raw_20261227.WT5ZIWLg`（/opt/anaconda3/bin/python，PyArrow 14.0.2），ESPARGOS 在 `wifinav_reverse_20261227.NkFRSUQ0`，WSR 在 `wifinav_wsr_dual_20261227.k0yDo0Br`。数值评估复用项目隔离 Python 3.11.7 和 NumPy 2.4.6。Mac 在 `runtime/reports/wifinav_ax_calib_20261227/index.html` 查看离线报告。未下载需个人登记的 P2SLAM。

**2026-12-26 [AP 联合定位复算](experiments/wifinav_motion_rssi_2026-12-26.md)**　服务器主树 `96bdaab`，CPU 复用原始数据。定位结果在 `~/WiFiNav/runtime/diagnostics/wifinav_motion_rssi_20261226.3K4EDgyM/`，虚源核验在 `runtime/diagnostics/wifinav_csi_continuity_20261226.2iHkyY00/`，逐径消融在 `runtime/diagnostics/wifinav_csi_outlier_20261226.qIKULW1V/v2/`。Mac 在 `runtime/reports/wifinav_motion_rssi_20261226/` 保留分组结果与离线页面。未占用 GPU，未改正式千题。

**2026-12-26 [CSI 重复寻径与定位](experiments/wifinav_csi_repeat_2026-12-26.md)**　服务器主树 `96bdaab`。GPU 0、1、2 经项目锁和空闲检查完成两批，23:45:56 释放，GPU 3 未使用。服务器 `~/WiFiNav/runtime/diagnostics/wifinav_csi_repeat_20261226.corKJZcS/` 存探索组和 WSR 对照，`runtime/diagnostics/wifinav_csi_confirm_20261226.OAbnCi4x/` 存新种子复核，`runtime/diagnostics/wifinav_floor_echo_20261226.84qSR9hB/` 存 CPU 地面镜像。Mac 摘要在 `runtime/reports/wifinav_csi_repeat_20261226/`。正式千题未写入。

**2026-12-26 [AP 定位与频谱复核](experiments/wifinav_ap_phase_2026-12-26.md)**　服务器主树 `96bdaab`，CPU 离线处理。定位结果与运行记录保存在 `~/WiFiNav/runtime/diagnostics/wifinav_ap_phase_20261226.eU7YdzUv/`，WSR 派生结果见 `~/WiFiNav/runtime/diagnostics/wifinav_three_rt_20261226.H5TrWT9e/spectral_ap/`。Mac 摘要在 `runtime/reports/wifinav_stage1_20261226/` 及 `runtime/reports/wifinav_wsr_20261226/`，原始数据和正式信道未更改。

**2026-12-26 23:09 [WSR 联合实测](experiments/wifinav_wsr_2026-12-26.md)**　服务器 `~/WiFiNav/runtime/diagnostics/wifinav_three_rt_20261226.H5TrWT9e/`。GPU 0 跑 Sionna RT 2.2.0，隔离环境在空闲 GPU 1 和 2 运行 WiTwin Channel 0.6.0，GPU 2 用 CUDA 12.4 编译运行 NimbusRT 的锥体相交核。作业均结束。未安装 OptiX SDK，完整 vct 配置日志在 `nimbus/official/cmake.log`。项目锁、GPU 3 和共享环境保留。输入哈希、原始记录、场景和数值输出在实验目录，Mac 的 `runtime/reports/wifinav_wsr_20261226/` 只放离线对照页和结果摘要。

**2026-12-26 22:02 [CSI 路径诊断](experiments/wifinav_csi_paths_2026-12-26.md)**　GPU 0、1、2 经项目锁及空闲检查复算先导 10 题，两次作业均已退出且清单核对通过。服务器 `runtime/diagnostics/wifinav_csi_paths_20261226.DLpmuOHW` 保存种子 86、187 的交互记录，`runtime/diagnostics/wifinav_csi_union_20261226.0W57C30e` 保存独立的 288、389。首次检查因 86 旧档缺少元数据字段退出的 `wifinav_csi_paths_20261226.4xGoDiCc` 不计入结果。未修改服务器代码主树或正式数据。

**2026-12-26 20:28 [CSI 先导复核](experiments/wifinav_csi_budget_2026-12-26.md)**　GPU 0、1、2 经项目锁与空闲检查完成两次短测，未占用 GPU 3。服务器 `~/WiFiNav/runtime/diagnostics/wifinav_csi_budget_20261226.MDbwwsql/` 保存 80 万采样双种子结果，子目录 `direct.cDtUykZM/` 保存直线穿透诊断。两份作业日志均为退出码 0，清单已核对。未改服务器主树、正式千题和旧队列。本机清理 2,118 个冗余文件，保留原始包。本机清单 `runtime/reports/wifinav_mac_cleanup_20261226/manifest.json` 记录每个移除文件的大小、类型与 SHA-256。

**2026-12-26 14:18 [项目版千题验收](experiments/wifinav_supplement56_2026-12-26.md)**　原 944 题于 13:56:53 完成三卡生成，14:02:25 独立复验通过。补充 56 题于 14:02:36 取得 GPU 1，14:08:26 释放，14:08:52 复验通过。14:18:29 合并终验成功。三个队列会话均已退出，GPU 0、1、2 空闲，GPU 3 保持其他用户作业。两套部署源码清单与原脚本备份哈希均通过核验，服务器主树 `96bdaab` 未改。补题目录保存 `combined_final.json`、`logs/merge-final.log` 和 `logs/alignment-final.json`。本机下述两个摘要目录分别保留 `final.json` 和验收日志。千题定时验收至此结束，旧 AP47 保持停用。

**2026-12-26 13:36 [项目版千题补充](experiments/wifinav_supplement56_2026-12-26.md)**　服务器 `~/WiFiNav/runtime/diagnostics/wifinav_supplement56_20261226.aZiHhBgI/` 保存独立分区、质检和补题信道。主树和原 944 的输入未改，原始数据保留。几何网格用 habitat0.3.0，覆盖图用 Sionna 环境的 LLVM CPU 与 Embree。补题会话 `wifi_supp56_aZiH` 确认等待原三卡两把队列锁释放，之后在 1、0、2 中取一张无计算进程且空闲的卡，保留 GPU 3 给其他用户。日志见 `logs/queue.log`，输入绑定见 `source.sha256` 和 `csi_freeze.json`。本机只留摘要 `runtime/reports/wifinav_supplement56_20261226/`，定时验收已覆盖两批。

**2026-12-26 13:24 [新版三卡运行](experiments/wifinav_stage1_2026-12-26.md)**　旧 `ap47_val` 会话已于 13:23 停止，定时验收停用，共享代码及已存数据未移除。服务器主树未改。新版 `wifi_stage1_0JMY` 继续使用 GPU 0、2，GPU 1 由 `wifi_stage1_aux_0JMY` 协同执行，GPU 3 维持其他用户作业。沿用下方运行目录、模型和参数，新增 `tools/wifinav_stage1_join.sh` 与最终验收等待锁。新旧验收脚本版本以目录内 `source.sha256` 和 `join1/source.sha256` 区分。三卡独立回放及旧队列停算凭据在 `logs/join-sample.json`、`logs/ap47-stop.json`，本机摘要同名。

**2026-12-26 [第一阶段无线信道](experiments/wifinav_stage1_2026-12-26.md)**　服务器主树 `96bdaab` 保持不变，工具版本 `33dbcec`。新目录 `~/WiFiNav/runtime/diagnostics/wifinav_stage1_20261226.0JMYED8s/` 保存 `assets`、`support.npz`、`taps`、`packets`、`checks` 和 `logs`。沿用上轮 Sionna RT 2.2.0、Habitat、Q/C/W/J 与项目 GPU 锁。13:13 启动 tmux 会话 `wifi_stage1_0JMY`，仅使用当时空闲的 0、2，未干预 GPU 1、3。队列结束自动独立验证并写入 `final.json`，完整性以 `summary.complete` 和逐题核验为准。本机 `runtime/reports/wifinav_stage1_20261226/` 保存先导诊断、首批检查快照、几何掩码和三题样例。测试用本机 Miniconda 的 Python、NumPy 与 SciPy。

**2026-12-26 [RSSI 与 CSI 对齐](experiments/wifinav_joint_2026-12-26.md)**　主树 `96bdaab` 保持不变，工具版本 `01cab2a`，复用上轮 Q、C、W 缓存。服务器 `~/WiFiNav/runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP/` 保存输入、逐径、合成观测、偏差与余量重算、校验。独立目录调用 Sionna RT 2.2.0 Python 3.11 及既有 GPU 锁，仅使用空闲 GPU 0、2，完成后均释放。CPU 复算用 habitat0.3.0 环境和低优先级进程。旧 AP47 GPU 1 和其他用户作业均未调整。本机 `runtime/reports/wifinav_joint_20261226/`，实测复核环境见分项记录。

**2026-12-26 [最多 48 个位置的 944 题复核](experiments/wifinav_wide48_2026-12-26.md)**　服务器 `~/WiFiNav` 主树 `96bdaab` 未动。工具对应 `c644d67`，隔离目录 `runtime/diagnostics/wifinav_wide48_20261226.XKffDfaO/`。复用上轮物理场、导航图、合格位置与路线，CPU 使用 Python 3.11 的 Mitsuba/Embree 及 Python 3.9 的导航环境，最多 72 个整图计算进程、28 个求路进程。原三位置发现差异的两层已用原实现复算，求路须使用八参数绑定。最终结果在该目录 `report/`、`solved/`、`checks/`，本机 `runtime/reports/wifinav_wide48_20261226/`。北京时间 11:38 只读核查旧 AP47 的 wave03 在 GPU 1 继续运行，已保存新增点 11,828,852 / 12,435,499，千题已验收 890 题。没有接管 GPU 或调整旧任务。

**2026-12-26 [944 题物理模型复算](experiments/wifinav_physical_routes_2026-12-26.md)**　服务器 `~/WiFiNav` 主树 `96bdaab`，工具对应 `aa53a8a`，在独立目录运行。沿用质检 LLVM CPU 环境，整图 18 进程。导航图、求解和回放使用 `/opt/anaconda3/envs/habitat0.3.0/bin/python` 与 C++17，低优先级 CPU，未占用 GPU。服务器 `runtime/diagnostics/` 下缓存为 `wifinav_physical_fields_20261226.uCMdKbzz`、`wifinav_physical_graph_20261226.jKTvWKRH`，统一复跑和核查以 `wifinav_route944_20261226.gOYOUqdX/final/` 为准。本机结果在 `runtime/reports/wifinav_route944_20261226/`。未覆盖原始数据或正式标签。

**2026-12-26 [场景质检与多 AP 重放](experiments/wifinav_geometry_mlp_2026-12-26.md)**　服务器项目根目录 `~/WiFiNav`，主树 `96bdaab`。使用隔离目录 `runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F` 和 `deploy/` 下的本次工具，代码对应 `3f15625`。服务器 `runtime/envs/sionna_rt_2_2_0_py311/bin/python`，LLVM 19，4 个低优先级 CPU 进程，每进程 Dr.Jit 2 线程，禁用 CUDA。未修改共享环境、服务器跟踪文件、原数据和在跑任务。质检清单 `quality.json`、`valid_cells.json` 与 `valid_cells.npz`，差异核查 `probes.json`，70 层结果 `sweep.json` 及 `repair_effect.json`。本机 `runtime/reports/wifinav_geometry_20261226/` 保存汇总、实测预测和交互报告。运行命令及版本见实验记录。

**2026-12-25 AP 位置与功率交叉试验。** 服务器基础提交 `96bdaab`，按 `e2119f5` 同步单个探针脚本到独立目录 `~/WiFiNav/runtime/diagnostics/wifinav_ap_cross_20261225.nJmYK4Vb`。从已封存 wave06 候选固定 AP 42、46、20，串行 LLVM CPU 三线程重算三个 29,262 点探针，隐藏 CUDA。三份探针本机和服务器 SHA-256 相符，AP 42 与原档逐点逐探针一致。本机继续用九组功率回放及公开 2.4 GHz 实测评分。[实验记录](experiments/wifinav_ap_power_cross_2026-12-25.md)。

**2026-12-25 AP47 末批。** 原 SSH 入口、服务器主树 `96bdaab`。在 `ap47_val` 会话内，GPU 1 运行 wave03 精算；GPU 0、2、3 有其他作业。13:46 保存 341,787/1,784,312 点，分区可用空间约 5.7 TB、可用 inode 约 2.25 亿。只读复核 10 批收据及导出汇总。

**2026-12-25 三维覆盖。** 服务器 `96bdaab`，GPU 0–2 供 AP47 使用，GPU 3 有其他任务。使用低优先级 LLVM CPU 进程，每进程 3 线程。`runtime/diagnostics/wifinav_fc_scene08_20261224_run01/screen_probes_1225.zip` 共 9 项，核对本机与服务器 SHA-256 后清理本轮内存盘目录。原任务与 Git 工作树不变。[环境、命令和产物](experiments/wifinav_coverage_2026-12-25.md)。

**2026-12-25 Go2 双天线候选配置。** 服务器基础版本 `96bdaab`，使用私有内存盘、LLVM CPU 低优先级进程完成两组剖面，GPU 0–2 正在运行 AP47 wave10 fine，GPU 3 有其他任务。`runtime/diagnostics/wifinav_fc_scene08_20261224_run01/ax210_pilot_1225.zip` 六项已与本机校验，服务器临时目录已清理。未在本机、服务器或 Go2 安装网卡驱动。[复算说明](experiments/wifinav_ax210_pilot_2026-12-25.md)。

**2026-12-24 旋转对照。** 复用上一轮 CPU 隔离环境和 `runtime/diagnostics/wifinav_fc_scene08_20261224_run01`，在私有 `/dev/shm` 下运行整层 24 分块、384 点预算对照及 60 点剖面，不占 GPU。新增 `rotation_audit_1224.zip`，本机和服务器均核对 92 项及哈希后清理本轮专用临时目录。[复现与验收](experiments/wifinav_rotation_2026-12-24.md)。

**2026-12-24 22:37 室内扫描与整图。** 在服务器 `96bdaab` 上沿用独立诊断目录，用 LLVM CPU 低优先级进程完成 24 块整层试验，临时 HOME、TMPDIR 和 XDG_CACHE_HOME 均在独立内存盘目录下。HM3D 纹理由现有 basisu 解码器读取。归档 `runtime/diagnostics/wifinav_fc_scene08_20261224_run01/indoor_l1_field_1224.zip` 的 68 个文件与本机核验相符，服务器原仓库和正式队列未改。[复现与核验](experiments/wifinav_indoor_field_2026-12-24.md)。

**2026-12-24 22:26 信号场复核。** 在服务器上以 CPU 独立验证，沿用上一轮目录，新增 `signal_audit_1224.zip`，已核对 35 份数据的服务器与本机副本。[完整复现方法](experiments/wifinav_field_audit_2026-12-24.md)。初期只设 TMPDIR 和 XDG_CACHE_HOME 时 Dr.Jit 仍在用户主目录写入 LLVM 编译缓存。共享文件系统 22:19 的可用 inode 降至 0，旧 wave10 fine 写入遇到 SQLite 错误。对本轮时段新写入的 883 个 LLVM 编译缓存，核验归档与本机副本后移除内容一致的散件。后续探针另设临时 HOME 隔离缓存。原调度 22:21 在已空闲的 0、1、2 卡自动续算，未切换公式。两库 quick_check 均为 ok，确认 143360 与 147456 两个单元的收据，检查当时 172 块内容哈希一致。未更改其他用户、正式作业代码或主仓内容。22:26 剩约 1,189 个 inode。

**2026-12-24 22:13 独立载频复验。** 服务器 `96bdaab`，本机分支 `64a84b7` 对应实验代码位于独立目录 `runtime/diagnostics/wifinav_fc_scene08_20261224_run01/code`，仅本次进程使用该导入路径，未修改运行中仓库或已冻结队列。使用 Sionna RT 2.2.0 的 LLVM CPU 后端和 Habitat 环境。12 个整图进程正常退出。正式 wave10 fine 仍由 GPU 1 运行旧版，0、2、3 有其他使用者。可用空间约 3.5 TB，空闲 inode 约 1,354 个。下一轮写入前复核文件数，优先用分块数据库或打包存储。关键产物在本机和服务器已核对 SHA-256。[命令、结果及限制](experiments/wifinav_fc_scene_2026-12-24.md)。

**2026-12-24 21:41 AP47 载频相位检查。** 使用服务器原 Sionna RT 2.2.0，禁用 CUDA，LLVM 后端、低优先级单线程，通过标准输入运行独立模块。10 场景 640 点、额外 13 个定向点和两档每毫米剖面已导回本机，未覆盖仿真文件。主控 21:40:15 进入 wave10 fine，仍使用原公式。[复核记录和证据](references/wifinav_channel_review_2026-12-24.md)。

**2026-12-24 21:32 AP47 CPU 诊断。** 原库以只读模式打开，9 批首个精算块均无 CSI 字段。用 Habitat 环境复核固定路线，Sionna 环境显式关闭 CUDA，Mitsuba 选用 LLVM，Dr.Jit 限 2 线程，临时网格随进程清理。第 08 题 13 点复信道核对通过。未改服务器代码和调度。wave10 的 107 个 dense 块已通过验证，主控进入 freeze。见[诊断](experiments/wifinav_ap47_signal_2026-12-24.md)。

**2026-12-24 21:18 AP47 只读复查。** GPU 0、1、2 分别运行 `work 10 dense` 的 2862181、2862184、2862182 进程，三卡收据均持续更新。该阶段已完成 96/107 块，338,728/377,480 点，文件系统剩余 41,347 个 inode。仅用 CPU 读取已封存的批次，分块库使用 SQLite 只读模式，未更改运行代码、GPU 调度或正式验证集。本机导出与查看方式见[十场景离线对照](experiments/wifinav_ap47_val1000_2026-12-21.md#十场景离线对照)。

**2026-12-24 16:44 AP47 恢复三卡。** 16:42:57 GPU 0 空闲，wave10 起始阶段仅 GPU 1、2 执行。未见卡 0 启动该阶段的日志，具体原因未确定。验证代码、直达修复摘要、阶段和空闲条件后，16:43:24 通过原有卡锁入口 `gpu 0 "$P" work 10 start` 补入单个辅助进程，tmux `ap47_assist0_1224`，日志 `assist0_1224.log`，仅完成本阶段后退出。主调度 `ap47_val` 和卡 1、2 进程未改。16:44:15 三卡持有不同任务锁，GPU 0 已核验至收据 135。后续阶段仍由主调度派发。

**2026-12-24 15:26 AP47 只读检查。** `ap47_val` 正在执行 wave09 精算，三张项目卡均有进程和收据。wave05–08 的 7,969 个分块通过验收，运行代码及穿透修复哈希通过。剩余空间约 3.5 T，空闲 inode 约 1.93 万，未见总报告或最终退出码。未更改服务器作业。见[阶段验收](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-23 10:41 AP47 只读复查。** `ap47_val` 仍在执行 wave05 精算。三张项目卡均有落盘收据，代码清单和直达路径修复摘要通过。检查时剩约 3.5 T 空间和 26,352 个 inode，未见最终退出码或总报告。未修改远端仿真，见[阶段验收](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-22 18:50 验证集输入已备齐。** 原三卡调度继续执行，已停止额外测速。18:47:44 至 18:50:14 在服务器项目 `runtime/diagnostics/wifinav_ap47_val1000_20261221_run01/prepare_1222` 用原 CPU 入口、空 `CUDA_VISIBLE_DEVICES`、`nice -n 12` 预生成 wave05–10 输入，`prepare.exit` 为 0。原调度会跳过已生成的清单，仍须正常完成每个仿真阶段。11 批预检通过，三卡同时推进 wave04，剩余 44,264 个 inode。未改安装、调度代码、正式集或定时任务。详见[预检记录](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-22 18:43 AP47 同卡扩测结束。** `runtime/diagnostics/wifinav_ap47_speed_20261222_run01` 保存版本 `6a719c2` 的测速、`fd3a8e2` 的分组统计和 `8053e1a` 的复核代码。18:17:59 校验 wave04 收据 726 后暂停 GPU 0 的辅助进程，18:33:43 正常退出测速并自动归队，共 944 秒。会话 `ap47_speed` 当前仅运行原辅助命令 `0b40d3b/wifinav_ap47_repair.py assist 4`，勿按测速进程清理。PID 2081396 已持有 `wave04/side.lock` 第 59 个偏移的写锁，对应 `Dd4bFSTQ8gi.L1.271@0`。GPU 1、2 保持原 PID 2035047、1962326。交接后至 18:42:55，三卡新增 13 条收据均校验通过，GPU 0 收据 739 接续收据 726 的点序，无遗漏或重复。GPU 3 未借用。原调度 `ap47_val`、服务器主树、Sionna 及正式运行代码未改。见[配置、对照与校验证据](experiments/wifinav_ap47_speed_2026-12-22.md)。

**2026-12-22 17:56 AP47 直达路径修复生效。** GPU 0、1 在辅助进程分块校验后切至定点复算，GPU 2 原进程不停。两个失败单元于 17:54:24、17:54:54 通过复核。会话 `ap47_fix3`、`ap47_fix4` 只协助本轮 wave04 侧向计算，沿用原分块锁，完成后退出。已核验三卡新收据。原调度 `ap47_val` 保持运行，`ap47_check3` 仅执行 wave03 的 CPU 重放与冻结。服务器主树 96bdaab 和 Sionna 安装未改。当前运行目录 `code/wifinav_through.py` 来自 4ee41fa，CPU 和射线环境均已核对加载路径，需同时校验 `fix_direct_1222/through.sha256` 及原清单。可用 inode 59,926。详见[修复证据和复核命令](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-22 17:39 AP47 只读复查。** SSH 已可用，`ap47_val` 仍在运行，未见最终退出码。已复验 269 题。wave03 的 `HY1NcmCgn3n.L1.569@36864` 与 wave04 的 `BAbdmeyTvMZ.L1.211@0` 在卡 0 和 1 的日志均出现 `unresolved direct path`。当时卡 0、1 已释放，卡 2 仍在执行 wave04。磁盘可用约 3.7T，剩余 58,149 个 inode。未改动网络或作业，未另开调度。见[进度及阻塞](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-21 18:18 AP47 阶段检查。** 服务器 `ap47_val` 继续运行。wave00、wave01 共 123 题已复查，wave02 起始阶段三卡均写入，侧向试探进度为 95/150 个任务单元，本阶段仅见 GPU 0、1 的收据。GPU 2 此时占用约 4,132 MiB，未见其领取本阶段任务，具体原因未确认。下阶段调度自动重新检查卡况。服务器尚余 316,575 个可用 inode 和 3.9T 空间。无最终退出码，未启动额外进程、未恢复旧逐题任务。详见[阶段验收](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-21 03:30 AP47 先导通过。** 02:59:47 通过 gate，03:00:12 自动启动 wave01 三卡计算，已校验 160 个后续分块。会话 `ap47_val` 在运行，尚无最终退出码，不另开调度。详见[验收证据](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-21 00:47:40 AP47 已启动。** 用户决定停止旧逐题选址对照，改由三张项目卡优先执行新方法。第 1402、1403、1404 条收据分别对应旧卡 0、1、2 的 mv2H AP 376、h1ze AP 165、Nfvx AP 199，各 1,024 点。核对旧池、PID、卡号、点数和分块哈希后停止旧进程及其派发。原 `ap100_batch` 的 `transition.exit` 为 143，属于这次主动停止，百题 `run.exit` 仍为 0。保留 `stop-old-{0,1,2}.json` 及旧结果，不重启旧对照。

新会话 `ap47_val`，目录 `runtime/diagnostics/wifinav_ap47_val1000_20261221_run01`，主树 96bdaab，策略 d33e734，调度 638f6f8。GPU 0、1、2 全部实际落盘，未使用 GPU 3。00:52:25 已复读先导 49 块、44,582 点，校验通过。先导和后续各批按同一清单冻结，禁止并发重启。查看[验收条件、命令和定时安排](experiments/wifinav_ap47_val1000_2026-12-21.md)。

**2026-12-21 百题已验收并恢复原任务。** [结果、限制与离线核对](experiments/wifinav_ap_100_2026-12-20.md)。百题目录的 `run.exit` 为 0。00:10:21 输出 45/100 的精算结果。00:10:22 在原独立批次的原始 pool 下接回 GPU 0 的 mv2HUxq3B53.L1、GPU 2 的 Dd4bFSTQ8gi.L1，GPU 1 开始 h1zeeAwLh9Z.L1。旧 `screen/blocks.sqlite` 的第 1100 项为 mv2H AP 335、第 1093 项为 Dd4b AP 74，均核对卡号、哈希、接收点范围与交接前无重复。00:18:21 复读时两处已分别新增 10,240、12,231 点。Dd4b 于 00:17:54 完成初筛，卡 2 已转到 Nfvxx8J5NCo.L1。原独立任务还在跑，HY1N 和 svBb 此前报错的两层仍需关注。以 `ap100_batch` 的 `transition.log`、旧批次各卡日志和新收据为准。12 月 20 日的百题启动脚本已完成交接，不要重复运行。`review/` 和 `analysis/` 为本批结果的 CPU 复核目录，不参与后续 GPU 分配。

**12 月 20 日 22:25:54 百题冻结。** [协议与哈希](experiments/wifinav_ap_100_2026-12-20.md)。`ap100_batch` 的原位与沿线、侧向、整图已校验，`prefill0.exit`、`prefill2.exit` 都为 0。`post/` 是 7bf67a5 导出的提前补点和可视化程序。三卡转入 10 张 2 cm 图。查看 `run.log`、`card{0,1,2}.log`、`fine/blocks.sqlite`，全部完成后以 `transition.log` 及旧目录新分块核实队列交还。

**2026-12-20 100 题验收。** [实验协议和清单](experiments/wifinav_ap_100_2026-12-20.md)。同一台服务器，主树 96bdaab，独立目录 `runtime/diagnostics/wifinav_ap_floor100_20261220_run01`。GPU 1 在旧留出组的 svBb 楼层出现 CUDA_ERROR_ILLEGAL_ADDRESS 并退出之后，经空卡检查和 CUDA 自检启动原位计算。会话 ap100_anchors、ap100_batch。原独立组卡 2、0 的收据 1071、1072 分别保存并校验后按授权交接，记录见 boundary2.json、boundary0.json。最初两个进程在读取缓存路径时报错，已修正并从 ap100_line0、ap100_line2 接入，最终阶段以 run.log、run.exit、report.json 为准。transition.log 对应原未完任务恢复。不得重复启动已有调度器。

**20:25 归档与清理。** 分区可用空间仍约 3.9 TB，但可用 inode 一度只余 60。按用户要求清理本项目不用的临时文件。仅对已验收的 `runtime/diagnostics/wifinav_task_ap_20261219_pilot01` 下 screen 和 final 进行操作，保留已求解场、原始数据和记录。两个 blocks.zip 已逐文件核对，移除 2,004 个完全相同的散文件和 1,002 个对应空目录，可用 inode 回升至 3,062。screen 的 357 个块归档 SHA-256 为 `e022ac611f95e47c4c4d12fa5f071b09c475fbb6e4f25c57245ca0bd04904608`，final 的 645 个块为 `a11ca1f778453f4aa1483bfe18f8a444585e560d89e765b04c26a50593e369da`。在项目根目录用 `python3 -B runtime/diagnostics/wifinav_ap_floor100_20261220_run01/code/wifinav_ap_pilot_archive.py check` 核验，若要重读松散分块可在有足够 inode 时将 check 改成 restore。

**19:42 楼层试验完成。** [两层复核记录](experiments/wifinav_ap_floor48_2026-12-20.md)。服务器 `runtime/diagnostics/wifinav_ap_floor48_20261220_run01` 内 `run02.exit` 与 `assist.exit` 均为 0。卡 0 在 19:30:48 以 5027dc6 接入，临时 SQLite 写入保护在卡 1 完成 AP 14 后交回 AP 44。两次移交收据和 `freeze.sha256` 保留。19:42:27 起 `ap48_fine` 已按原清单续算跨场景验证，卡 0 接回 mv2H 并在原第 913 项后从第 928 项继续，AP 279 已核实 31,012 个唯一接收点。卡 1 在第 926 项起开始 svBb。卡 2 继续 Dd4b。服务器 Git 树仍干净。此会话后续退出状态对应独立验证收尾。

**独立组待处理。** 19:29 检查时，原会话卡 0 在 HY1NcmCgn3n.L1 的 AP 433 保存 28,624 个点后退出，`holdout01/screen/gpu0.log` 中为 `ValueError: unresolved direct path`。同一时段卡 1 正在执行独立目录的两层 48 候选精算。原调度会在其余楼层处理并取得协调锁后复查遗漏项。后续须跟踪此任务是否仍报错，不能据 48 候选结束认定独立验证已完成。

**19:19 楼层 2 cm 接续。** 旧 `run.exit` 为 1，原因是跨 NumPy 环境的两项浮点末位差异，详见[双环境重放](experiments/wifinav_ap_floor48_2026-12-20.md)。19:17:09 原队列在 1 号卡恢复，从第 867 项的 14,628 点增至第 913 项的 22,820 点。ca0a605 导出在 run02，5 cm 锁定摘要存于 freeze.sha256。19:19:24 由 fine-handoff.sh 在第 913 个收据保存后切换，19:19:27 起实际负责精算和原队列续算的会话为 `ap48_fine`。看 `fine-boundary.json`、`fine-transition.log`、`run02.log`、`run02.exit`、`report.json`，此前 `ap48_floor` 已交接。

**2026-12-20 48 处搜索。** 服务器主工作树 96bdaab，`runtime/diagnostics/wifinav_ap_floor48_20261220_run01` 下 code 为 3f4bb17、run 为 cf38254。输入通过两套 Python 环境校验。18:26:50 会话 `ap48_floor` 启动。`handoff.sh` 预检因参数解包失败，未切换，实际使用 `handoff02.sh`。18:27:07 GPU 1 在原跨场景批次第 867 个收据保存后切换，mv2H 的 AP 279 已累计保存 14,628 点。18:27:12 开始本批，原 0、2 号卡继续运行，3 号卡未使用。`boundary.json` 和 `transition.log` 保存交接记录，`run.log`、`run.exit`、`report.json` 对应本次 48 处，`transition.exit` 对应原独立批次收尾。`ap20_speed_resume` 的非零退出属于此次获准的保存点切换。新会话负责在 48 处退出后按原清单续算，检查收据后确认实际恢复，勿重复启动调度器。分块存入 SQLite，分区剩余 inode 不足 600 时暂停新位置。[协议与核对](experiments/wifinav_ap_floor48_2026-12-20.md)。

**2026-12-20 楼层共享回放。** 服务器主工作树 96bdaab，`runtime/diagnostics/wifinav_ap_shared3_20261220_run01` 的 code/ 由 b422735 导出。复用 expand02 的环境、holdout01 的 Python 模块、既有 5 cm 和 2 cm 信号图。会话 ap3_floor，12 个 CPU 进程，执行 `cpu "$S/code/wifinav_ap_shared3.py" "$S" --workers 12`，S 指上述目录。run-code.exit 为 0，fine.json 摘要 `3404bb2998aef166e0738210fc0664b4a4e22d8a3f0308be44455d84a138dcfc`。[结果与本机复核](experiments/wifinav_ap_shared3_2026-12-20.md)。没有修改原归档、GPU 任务或依赖。

**2026-12-20 保存点切换与恢复。** [三块同卡复测](experiments/wifinav_ap_speed_2026-12-20.md)使用原环境，基础版本 96bdaab，测速覆盖代码 5d534ea，服务器 `runtime/diagnostics/wifinav_ap_20261220_speed01` 内有 `code/`、`execute.sh`、`boundary.json`、`transition.log`、`ab.log`，`ab.exit` 为 0。16:15:06 前后在 `holdout01/screen/blocks.sqlite` 第 581 行提交并校验后，仅向项目 GPU 1 的 mv2HUxq3B53.L1 渲染进程发出 SIGINT。gpu1.log 中该次 KeyboardInterrupt 对应获准的切换。16:15:24–16:19:46 测速，之后仍用 1ed52ee 的原渲染程序和冻结池。第 585 行在同一物理卡上写入 AP 156 接下来的 1,024 个待算点，原始摘要和索引复核通过，累计 18,803 / 44,782。显卡 0、2 未中断，3 未使用。

**会话交接。** `ap20_holdout` 收尾 HY1NcmCgn3n.L1 和 Dd4bFSTQ8gi.L1 两个既有任务。新会话 `ap20_speed_resume` 沿用原分发函数，在旧会话收尾时跳过这两层，负责恢复 mv2H 及其余楼层。待分发完成并取得原协调锁后核对未完成项，再由原冻结、精算、报表逻辑收尾。观察新目录 transition.log、transition.exit 和原目录 screen、final、报告文件。旧会话退出或其 run.exit 均不足以判断整批结束。运行中不要重复启动协调器。服务器 Git 主工作树保持干净。

**2026-12-20 整层覆盖图诊断。** 14:26 查看三个本项目仿真进程，均加载 libcuda、libnvoptix、libnvidia-rtcore 和 libdrjit-core，驱动 595.112.07。当前 Sionna RT 2.2.0、Mitsuba 3.9.1、Dr.Jit 1.5.0。对照脚本仅使用 `llvm_ad_mono_polarized` 和 8 个 CPU 线程，记录见[两层回放](experiments/wifinav_ap_radiomap_2026-12-20.md)。未改共享软件和 GPU 队列。

**2026-12-20 跨场景复核。** 13:53 服务器主工作树为干净的 96bdaab，GPU 0/1/2 空闲，3 有占用。根分区约 3.9 T 可用但仅余约 3,300 个 inode。新批次使用 `runtime/diagnostics/wifinav_task_ap_20261220_holdout01`，沿用 expand02 的环境及项目卡锁，两个阶段各用一个 SQLite 保存仿真分块。每次领取任务前检查 GPU 计算进程、显存和分区 inode。 14:00:45 会话 `ap20_holdout` 以 1ed52ee 代码启动，首批使用 GPU 0、1、2。运行记录在 `run.log`、`screen/gpu*.log` 与后续 `final/gpu*.log`。14:05:42 仓库仍干净，根分区可用 inode 约 4,089，首批 3 张卡持续计算。

**空闲卡调度。** 11:42 核实四张 RTX 4090 中 0/1/2 正在跑本批次，3 仍有其他用户计算进程。本轮 `tools/wifinav_ap_flow.sh` 按实时状态和项目锁调度，只有计算进程退出并且显存低于 64 MiB 时才领取新任务。 13:43 由空出的 GPU 0 和 2 协助 GPU 1 分块计算最后一场，使用原 render 的目录互斥并保留最后五块给主进程。本机 `runtime/reports/wifinav_ap_expand_20261220/tailassist.py` 记录分块方式。13:45:36 所有队列退出，GPU 0/1/2 已释放，服务器主工作区仍为干净的 96bdaab，785 块已核实。

**12:37 存储预检。** 根分区空闲 inode 约 1,547。`tools/wifinav_ap_compact.py` 限于 expand02 下已生成最终收据的复核目录，把该次运行生成的 `done.json` 和 `rx.npz` 收入 `final/blocks.zip`，按已验收的求解收据及数组 SHA-256 逐项校验。`check` 复核归档，`restore` 以独占创建方式还原松散文件。运行中的任务、正式场和历史批次不参与。 12:37 起 f61fe3c 已将本轮已核准的 17 组分块归档，首组完成恢复再归档测试。归档检查结果在 `expand02/compactcode/checks.txt`，正式数组和求解结果不变。

**2026-12-20 逐任务扩池续。** expand01 预检停止，实际运行目录为 `runtime/diagnostics/wifinav_task_ap_20261220_expand02`，GPU 0 和 2 会话 ap20_fine0、ap20_fine2，入口 `bash $D/code/wifinav_ap_extend.sh 0` 或 `2`。新增稀疏计算使用同一环境和 GPU 1 项目锁，信号块写入 SQLite，降低 inode 消耗。

**2026-12-20 逐任务扩池。** 11:25 核实服务器主仓库为干净的 96bdaab。GPU 0、1、2 空闲，GPU 3 有其他占用。根分区约剩 3,893 个 inode，按任务分开核验，部署仅放入 runtime/diagnostics/wifinav_task_ap_20261220_expand01，不改全局环境。

> 仅记录项目运行和后续连接服务器所需的信息。最近整理：2026-11-04（服务器信息由用户提供，本机软件版本沿用先前记录）。服务器已SSH连接并盘点，未核实字段明确留空待补；请勿在此文件填写密码、私钥内容或令牌。

## 2026-12-19 逐任务 AP 重做

服务器批次 runtime/diagnostics/wifinav_task_ap_20261219_smoke01 与 wifinav_task_ap_20261219_pilot01。使用现有 Habitat 0.3.0、Sionna RT 2.2.0 py311 和项目 GPU 锁。无线进程显式设置 WIFINAV_RAY_VARIANT=cuda_ad_mono_polarized、沿用系统 libstdc++ 和现有 LLVM 19。4 条预检及 GPU 0 的首轮 20 条工程对照已完成，冻结提交 c3ba21f。全量容量清单在 runtime/diagnostics/wifinav_task_ap_20261219_full01。详见[逐任务 AP 运行记录](experiments/wifinav_task_ap_2026-12-19.md)。

独立诊断 geom01 用 37c5530 的隔离工作区保持同一份数据输入，服务器主工作区继续跑冻结小批。Habitat Python 不支持 -P；隔离入口用 runpy.run_path 并固定 GIT_DIR。GPU 2 同坐标校准 radio01 已结束；其后在同一空闲卡和独立项目锁 runtime/queue/wifinav_ap_gpu2.lock 下启动 geom01 的 5 cm 初筛。两批使用不同物理卡，GPU 0 作业和项目锁不变。状态以 tmux 会话和分块收据为准。 21:59（北京时间）按用户要求暂停 geom01，在同一 GPU 2 及项目锁启动 retry01。GPU 0 首轮照常运行。补试用隔离重试实现 21282f3 与启动脚本 f884cda，固定调用主工作区 c3ba21f 的规划器及仿真入口。

22:50 停止 retry01 第三轮，保留 77 个完整块；同卡完成 local02 的 125 个块和 19 次路线求解。23:15 复用同一 GPU 2 项目锁启动 radio_rank01（79ab7b8 隔离 checkout），通过 5 cm 抽点校准后继续新点筛选。服务器 GitHub 代理端口拒绝、直连超时，使用校验过的 bundle；主工作区仍固定在 c3ba21f，供 GPU 0 原批使用。

radio_rank02 完整 5 cm 及 radio_conflict01 单点补验均已退出。GPU 2 在 23:55:48（北京时间）使用相同环境、项目锁及隔离版本 4ae871d 启动 fine_hits01 的 7 个入选点 2 cm 复核。GPU 0 的 pilot01 此后完成并退出。服务器主 checkout 在算完前继续保持 c3ba21f，后续代码用单独 ref 同步。

last01 使用同一 Habitat、Sionna 和冻结主求解器，在服务器独立工作区加载 9abaf8a。北京时间 2026-12-20 00:42:34，pilot01 结束后获取 runtime/queue/four_gpu.lock 并开始在 GPU 0 实算。日志 runtime/diagnostics/wifinav_task_ap_20261219_last01/run.log。last01 于 01:03:18 结束，GPU 0 释放；01:07:25 同卡项目锁接续 fine_extra01，冻结隔离版本 a3177fe，只验证第 16 题新 AP 的 2 cm 场，01:16:36 结束并再次释放 GPU 0。GPU 2 同时运行独立的 fine_hits01，未修改两批脚本或依赖。

fine_hits01 第 01 题在 01:29 左右用尽文件系统可用 inode，181/213 收据已写入；文件系统仍有约 3.9 TiB 空余容量。未删除实验或共享文件，检测到 inode 恢复后于 01:32:01 按原 GPU 2 项目锁启动 resume_inode01.sh，仍用冻结计划、c3ba21f 主求解器、4ae871d 隔离报告代码和原依赖。续算日志为同目录 resume_inode01.log。

fine_hits01 于北京时间 01:37:08 完成 213/213 块和 13 个位置场记录。原故障前缀、无收据数组和续算日志均保留；第 16 题的 35 块属于独立 fine_extra01。两批 GPU 已释放，01:37:12 检查 GPU 0、2 分别只占 16、15 MiB，GPU 3 其他负载未动。无共享环境变更，没有启动正式 1,000 条。完成后才可快进服务器主工作区；归档仍按原冻结版本复现。

## 2026-12-19 固定最短路的 5 cm 选址试验

服务器 ~/WiFiNav/runtime/diagnostics/wifinav_ap5_20261219/ 的 run01、solve02、view01 已完成。GPU 0、1、2 的本批工作已退出。保留 solve01 汇总错误现场，无环境变更。[记录](experiments/wifinav_ap5_2026-12-19.md)。

## 2026-12-19 按真实路线选址

服务器 runtime/diagnostics/wifinav_route_sites_20261219/ 复用既有信号及 Habitat CPU 环境。本机报告 runtime/reports/wifinav_route_sites_20261219/index.html，未改正式数据或共享依赖。[试验记录](experiments/wifinav_route_sites_2026-12-19.md)。

## 2026-12-19 AP 换位验收

服务器 runtime/diagnostics/wifinav_swap25_20261218/ 已验收，新批次隔离在 runtime/diagnostics/wifinav_expand_20261219/。沿用 Sionna RT 2.2.0、Habitat 0.3.0 和 runtime/queue/four_gpu.lock，仅本机组装 runtime/reports/wifinav_swap25_20261219/index.html。[验收记录](experiments/wifinav_expand_2026-12-19.md)。

## 2026-12-18 验证集 AP 全层复核

服务器 `runtime/diagnostics/wifinav_position_20261218/` 复用 Habitat 0.3.0 生成通行图，Sionna RT 2.2.0 环境独立读取网格做遮挡检查。原位与候选分开，HTML 仅在本机 `runtime/reports/wifinav_position_20261218/index.html`。[验收记录](experiments/wifinav_position_2026-12-18.md)。

## 2026-12-18 Train 全层 2 cm AP 对照

仿真与路线计算、核验和数据整理放在服务器 `runtime/diagnostics/wifinav_link_20261217/`。本机交互报告为 `runtime/reports/wifinav_link_20261217/index.html`，不上传生成的 HTML。[验收记录](experiments/wifinav_link_2026-12-18.md)。

## 2026-12-17 Train 改道空间复核

服务器 `runtime/diagnostics/wifinav_potential_20261217/` 保留 run01、run02 和独立验算记录，使用 Habitat 0.3.0 与 CPU。网页仅本机 `runtime/reports/wifinav_potential_20261217/index.html`。[复核记录](experiments/wifinav_potential_2026-12-17.md)。

## 2026-12-17 手选 AP 训练楼层小试

服务器 `runtime/diagnostics/wifinav_hand_20261217/` 保留 run01、review01、fine01，GPU 0、2 已释放。网页仅本机 `runtime/reports/wifinav_hand_20261217/index.html`。[复核记录](experiments/wifinav_hand_2026-12-17.md)。

## 2026-12-17 AP 候选排名复核

服务器 `runtime/diagnostics/wifinav_siting_20261217/` 使用原有 Sionna RT、Habitat 环境和项目锁，GPU 进程已退出。对照页仅在本机 `runtime/reports/wifinav_siting_20261217/index.html`。[复核记录](experiments/wifinav_siting_2026-12-17.md)。

## 2026-12-17 通信参考路线与选址验收

服务器 `runtime/diagnostics/wifinav_trade_20261217/` 在 Habitat 0.3.0 环境用 CPU 重放并搜索，复用已有 2 cm 场，不占 GPU。交互报告仅在本机 `runtime/reports/wifinav_trade_20261217/index.html`。[验收记录](experiments/wifinav_trade_2026-12-17.md)。

## 2026-12-17 训练楼层 2 cm 路线复核

服务器 `runtime/diagnostics/wifinav_dense_20261217/` 复用 Habitat 和 Sionna RT 2.2.0，GPU 0、1、2 已释放。仅首层全场仿真，另 9 层沿线检查。网页仅在本机 `runtime/reports/wifinav_dense_20261217/index.html`。[复核记录](experiments/wifinav_dense_2026-12-17.md)。

## 2026-12-17 训练场景 AP 选址

独立 Train 10 景 488 条，服务器 `runtime/diagnostics/wifinav_site_20261217/` 保存冻结清单、28 个仿真位置、成对评分、上轮争议点加密诊断与复核。使用原 Habitat 与 Sionna 环境。交互报告仅在本机 `runtime/reports/wifinav_site_20261217/index.html`。[验收依据](experiments/wifinav_site_2026-12-17.md)。

## 2026-12-17 三项修复复验

服务器 `runtime/diagnostics/wifinav_retest_20261217/`。原两层 7 个位置和独立组 28 个位置已核验，含 fresh_retry 的三个失败重试。GPU 0、1、2 已释放。routes01 为原 1,000 条重放及 48 条局部重规划，small01 和 smallgpu01 为同一条完整图对照。复核见 recount01.json。[命令及哈希](experiments/wifinav_retest_2026-12-17.md)。未恢复旧队列或替换验证集。

## 2026-12-17 恢复计分与选址复核

服务器 `runtime/diagnostics/wifinav_spatial_20261217/`。复用 Habitat 0.3.0 与独立 Sionna RT 2.2.0，GPU 0、1、2 的 64 个成对初筛作业均结束。CPU 独立复核保存为同目录的 verify_guard_ed39/rows.json 与 acceptance9ae.json。未改暂停队列。原始信号文件留在服务器，本机只取核验摘要和必要的逐行记录。详见[实验记录](experiments/wifinav_spatial_2026-12-17.md)。

## 2026-12-17 AP 位置预览

服务器 `runtime/diagnostics/wifinav_ap_preview_20261217/run02/sites.json` 已完成五层几何检查。复用 Mitsuba CPU 环境，未占用 GPU，未更改暂停队列。run01 类型错误保留。[复现与核验](experiments/wifinav_ap_preview_2026-12-17.md)

## 2026-12-17 改道潜力初筛

服务器 `runtime/diagnostics/wifinav_detour_20261217/` 下 run01、run02 两轮 CPU 诊断已结束。evidence02.json 为复核摘要。复用已有地图与功率，未启动 GPU 仿真或修改 2 cm 暂停状态。[运行记录](experiments/wifinav_detour_2026-12-17.md)

## 2026-12-17 验证集验收暂停

`runtime/diagnostics/wifinav_grid2_20261215/run05.log` 记录末层写出和审计退出。`run01/status.json` 为 `val/halted`，`run01/val/navigation_cuda01/` 内有 75 层完成记录与 summary，无正式路线 manifest。Train 未启动，勿按旧队列状态重复拉起。本机以只读方式导出诊断数据，在 Mac 渲染 HTML。见[验收记录](experiments/wifinav_val2_review_2026-12-17.md)。

## 2026-12-16 路线并行补算

辅助会话 `wifinav-grid2-05-parallel` 23:29 启动，已交付队尾 36 层后退出。`run05_parallel.log` 仅记录这一次调度，`run05.log`、`run01/status.json` 与 `navigation_cuda01/` 仍为主验收依据。不要重复启动辅助会话。

## 2026-12-16 验证集路线计算切换

`~/WiFiNav/runtime/diagnostics/wifinav_grid2_20261215/` 下，原 `run04b.log` 已退出，参见 `run01/failure_through_452415.log`。23:21 启动 `start05.sh`，tmux `wifinav-grid2-05`，日志 `run05.log`。先看 `run01/status.json`、活进程及 `run01/val/navigation_cuda01/*.done`，避免重复启动。继续用 Habitat 0.3.0、原有 nvcc、三张 4090 和项目锁。显卡批量求交后由 CPU 搜索，显卡瞬时空闲不代表已结束。编译产物与探针记录位于 `routegpu01/`。[对照及哈希](experiments/wifinav_routes_cuda_2026-12-16.md)

## 2026-12-16 验证集显存不足后续算

服务器 `runtime/diagnostics/wifinav_grid2_20261215/` 下 `run01/val/attempt_20261215_151133/GPU-213*.log` 记录 Dr.Jit `CUDA_ERROR_OUT_OF_MEMORY`，`run01/failure_through_134379.log` 记录控制器收到退出码 −6。GPU 0 随后保存了该块，NPZ SHA-256 为 `401ec5beb137d8325c89c2b1febe5f18e4496e58d9763d951735c2164239d8cf`。显存不足的具体诱因尚未查明。

确认项目进程已退出、GPU 0/1/2 空闲后，以原 `start04.sh` 和项目锁恢复，tmux 会话 `wifinav-grid2-04b`，`run04b.log` 记录复验 3,962 个旧块通过。11:34:11 进入 `run01/val/attempt_20261216_113411/`。沿用[原配置与清单](experiments/wifinav_through_2026-12-15.md)，无模型，未改动共享环境。检查进度时使用新 attempt 路径。 已核实 GPU 2 成功保存 [67584,68608) 并继续领取新块。

## 2026-12-15 极小穿透分量修复后续算

14:21 原 03b 停止。15:11 服务器 `runtime/diagnostics/wifinav_grid2_20261215/start04.sh` 在会话 `wifinav-grid2-04` 恢复 GPU 0/1/2，保留 run01 数据。以 `run04.log` 和 `run01/val/attempt_20261215_151133/` 为准。勿再用 start01 至 start03 续算。共享环境未改。[证据及检查命令](experiments/wifinav_through_2026-12-15.md)。

## 2026-12-15 扩批复验后恢复

13:54 恢复原 pair，入口仍为 `runtime/diagnostics/wifinav_grid2_20261215/start03.sh`，tmux 会话 `wifinav-grid2-03b`，当前日志 `run03b.log`。wide01、wide02 仅为独立复验，后者有 OptiX 异常。见[恢复记录](experiments/wifinav_wide_2026-12-15.md)。

## 2026-12-15 补算加速切换

13:14 已切换到 `wifinav-grid2-03`，使用父目录 `runtime/diagnostics/wifinav_grid2_20261215/` 下的 start03.sh 和 run03.log，保留 run01 制品目录及 batch01 验收凭据。勿再通过 start01.sh 或 start02.sh 续跑。见[加速实验与检查命令](experiments/wifinav_batch2_2026-12-15.md)。

## 2026-12-15 双网格联合生产

12:58 计划内暂停旧会话，保留 run01 数据。服务器 tmux 会话改为 `wifinav-grid2-02`，父目录 `runtime/diagnostics/wifinav_grid2_20261215/`，启动脚本 start02.sh。GPU 0/1/2 每卡一个进程，导航 8 个 CPU 进程。仅验证分区信号和路线全部验收后再做训练来源。见[运行记录和检查命令](experiments/wifinav_dual2_2026-12-15.md)。

## 2026-12-15 正式无线图与导航计时

服务器 `~/WiFiNav` 的 tmux 会话 `wifinav-grid2-01` 已用 4090 第 0、1、2 卡启动 Val → Train 的分块求解。GPU 3 未使用于本项目。六个独立 CPU 进程的导航计时已经结束。见[状态检查命令和版本边界](experiments/wifinav_grid2_2026-12-15.md)。运行期间保持 scripts、src、索引及源文件不变。

## 2026-12-15 无线网格分档计时

服务器 `runtime/diagnostics/wifinav_grid_timing_20261215/` 保留 grid01、gpu01、repeat01、gpu02 及日志。使用原有 Habitat 0.3.0、Sionna RT 和物理 GPU 2，已释放。未启动全图重建。[计时清单](experiments/wifinav_grid_timing_2026-12-15.md)

## 2026-12-15 连续弱区与传播路径复核

服务器 `runtime/diagnostics/wifinav_continuous_20261215/` 保留独立无线与路线批次。使用原项目 Sionna RT 2.2.0、物理 GPU 2 和 Habitat 0.3.0，GPU 已释放，共享环境未改动。未完成的 guard01 仅保留排查记录，以 guard02 为准。[各批次与复核命令](experiments/wifinav_continuous_2026-12-15.md)

## 2026-12-15 信号图未解点复核

服务器 `runtime/diagnostics/wifinav_radio_repair_20261215/` 的 run01/02、stress01/02、confirm01/02 各自独立保存，复用项目 GPU 仿真环境。物理 GPU 1、2 已释放，未修改共享环境。[清单和脚本](experiments/wifinav_radio_repair_2026-12-15.md)

## 2026-12-15 信号图主计算加速

沿用服务器项目 Sionna RT 2.2.0 py311 与 `cuda_ad_mono_polarized`。物理 GPU 2、1 先后独立完成 `runtime/diagnostics/wifinav_radio_speed_20261215/{run01,run02}`。两卡已释放。未修改共享环境或旧数据。[计时、校验与命令](experiments/wifinav_radio_speed_2026-12-15.md)

## 2026-12-14 训练楼层 AP 选址

沿用服务器 Sionna RT 2.2 与 Habitat 0.3.0 的 CPU 环境。`runtime/diagnostics/wifinav_ap160_20261214/{radio01,cert01,routes01}` 保留初跑、恢复、路线。160 个布局已核对，本机报告 `runtime/reports/wifinav_ap160_20261214/index.html` 不进入托管与服务器。[原始异常、校验和及命令](experiments/wifinav_ap160_2026-12-14.md)

## 2026-12-14 验证集无线补算

服务器 `~/WiFiNav/runtime/diagnostics/wifinav_val_completion_20261214/`。在项目根目录设 `PYTHONPATH=scripts:src:tests`、`CUDA_VISIBLE_DEVICES=""`、`OMP_NUM_THREADS=1`、`OPENBLAS_NUM_THREADS=1`。几何和核验使用 `py=/opt/anaconda3/envs/habitat0.3.0/bin/python`，无线求解使用 `ray=runtime/envs/sionna_rt_2_2_0_py311/bin/python`。仅为无线进程设 `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6` 和 `DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so`。未修改共享环境。正式产物为 `full01`、`refine02`、`check02`、`stops01.json` 和 `stress01`。旧文件、异常退出记录保留。[实验与复现](experiments/wifinav_val_completion_2026-12-14.md)。

## 2026-12-14 首批 500 条采集

服务器 `~/WiFiNav/runtime/diagnostics/wifinav_train500_20261214/run03`，0、1、2 号卡并行 VLFM，随后 40 个 CPU 进程做随车无线，6 个进程做对照验收。导航与无线程序已结束，锁已释放。使用 `train500.3234605.radio/body` 和同级 `verification.json`。本机 HTML 仅存本机，详见[批次说明](experiments/wifinav_train500_2026-12-14.md)。

## 2026-12-13 随车天线复验

原轨迹后处理复用 Habitat 0.3.0、Sionna RT 2.2.0 py311 单线程 LLVM（12 个进程）与 Anaconda Python 3.11。未启用 GPU 或启动导航模型，未更改共享安装。项目锁已释放。[复现与验收](experiments/wifinav_body_radio_2026-12-13.md)

## 2026-12-13 原生位姿 CSI 复验

在空闲 GPU 2 上以两个分片重放深度和相对位姿，沿用项目锁及隔离的 VLFM 建图环境。评分用 `/opt/anaconda3/bin/python`，未启动视觉模型或更改共享依赖。两个进程均正常退出，锁已释放。[复现入口](experiments/wifinav_native_ap20_2026-12-13.md)

## 2026-12-13 共用地图复核

4 张空闲卡并行完成 12 条，原导航环境和独立策略环境均保留，取消采集后的第二次建图。原生坐标的特征验证复用 `/opt/anaconda3/envs/internnav_sim/bin/python` 在 CPU 上执行。服务进程均退出，项目锁已释放。未安装或升级共享依赖。[实验记录](experiments/wifinav_native_map_2026-12-13.md)

## 2026-12-12 训练区采集

沿用 `runtime/diagnostics/vlfm_setup_20261128/environment.sh` 和项目锁 `runtime/diagnostics/vlfm_val.lock`。Habitat 0.3.0 运行导航和回放，0.2.4 环境隔离运行原 VLFM 策略与建图。首轮启动时 0、1 卡已有进程，自动跳过，仅在空闲的 2、3 卡启动服务。后续以 2、3、1 卡补齐另 6 条，12 条已收齐，本批服务 PID 均已退出。每张卡分配独立本机端口，退出时回收本次启动的服务。未变更共享依赖。[批次与核验](experiments/wifinav_v2_collect_2026-12-12.md)

## 本机信息

| 项目 | 当前记录 |
|---|---|
| 设备/架构 | Apple Silicon，`arm64` |
| 系统 | macOS 15.7.9；内核 Darwin 24.6.0 |
| 项目目录 | `/Users/sqysmac/Desktop/code/WIFI+Nav` |
| Git | Apple Git 2.50.1 (`/usr/bin/git`) |
| Python | `/usr/bin/python3`，Python 3.9.6 |
| Conda | 已安装：`/Users/sqysmac/miniconda3/bin/conda`；项目环境待建立/核实 |
| SSH 客户端 | OpenSSH 9.9p2，LibreSSL 3.3.6 |
| Git 仓库 | 2026-11-04 已初始化本地 Git，分支 `main`；托管为 `https://github.com/Or1ginnn/WiFiNav`（用户确认公开） |
| 项目代码/依赖 | 当前目录未发现；待选定 VLN 基线、Habitat 与信号仿真方案后确定 |

当前按 zero-shot 方案规划，不为新增连通性任务额外训练或微调导航模型。算力主要用于预训练模型推理、仿真渲染、覆盖图生成和批量评测；具体显存与耗时取决于最终基线和场景规模，待小样例实测。Sionna RT 官方支持 LLVM CPU 后端；本机能否顺利安装运行仍需验证，批量射线追踪可安排在 Linux GPU 服务器。

## 服务器登记表（2026-11-04已连接核实）

2026-11-03 最新信息：用户报告有4×RTX4090（每卡24GB，合计96GB）。已由用户确定部署 Qwen3.5-35B-A3B 多模态MoE进行冻结推理；首选vLLM，固定权重已下载校验，图文服务验收通过，旗舰API作为后续可选对照。模型服务、Habitat仿真、感知和信号场需分配显存；GPU同机、拓扑、显存和主机内存已核实，见下表。

| 项目 | 记录 |
|---|---|
| 服务器用途 / 负责人 | 待确认 |
| 操作系统 / 版本 | Ubuntu22.04.5 LTS / Linux6.8.0-138-generic x86_64 |
| GPU / 驱动 / CUDA | 4×4090，每卡24564MiB；驱动595.99.02；vLLM环境torch2.11.0+cu130；PCIe SYS/NODE，无NVLink；开始时各卡已用约1.3GiB，保留已有进程 |
| 内存 / 磁盘 | 内存503GiB；/dev/sda2约17T、可用7.6T（盘点时） |
| SSH 主机 / HostName | `10.161.4.51`（用户提供；属于内网地址，网络可达性待核实） |
| 用户名 / 端口 | `sunqiuyi` / `22` |
| 项目远端路径 | `/mnt/data/suiqiuyi/WiFiNav`；实际家目录 `/mnt/data/suiqiuyi`（与用户名拼写不同） |
| 数据集路径 / 挂载 | 用户要求实际副本放 `~/WiFiNav/data/datasets/R2R_VLNCE_v1-3_preprocessed` 与 `~/WiFiNav/data/scene_datasets/mp3d`，不用链接；复制/盘点结果见DATASETS.md |
| checkpoints / outputs 路径 | `~/WiFiNav/models/Qwen3.5-35B-A3B`及`~/WiFiNav/runtime/{logs,manifests,hf-cache,vllm-cache}`；已完成迁移、分片SHA256复核和图文重启验收 |
| Python / Conda 环境 | /opt/anaconda3；复用现有vllm环境：Python3.10.20/vLLM0.25.0/transformers5.13.1/torch2.11.0+cu130；不改共享包 |
| 代码同步方式 | 本机提交并push至GitHub；服务器盘点后pull，服务器代码修改使用独立分支 |
| 任务提交与日志查看 | 待确认：交互式、作业调度器或容器 |
| 备份与权限 | 待确认 |

连接命令：`ssh -p 22 sunqiuyi@10.161.4.51`。用户提供的认证信息不写入项目、命令脚本或Git；SSH配置与认证保留在本机。现已登录并完成初始项目同步。旧工作目录已原样保留在下述备份目录，未覆盖旧文件。

首次同步状态：本机已合并远端初始历史（`0f6ade2`），未强制覆盖。首次push曾被自动审批拒绝；用户随后明确授权研究计划、历史文档、两份参考PDF和全部现有历史公开。现已成功推送至GitHub（首轮推送HEAD为 `d406195`），main跟踪origin/main。服务器已克隆当前main；后续按干净工作区fast-forward同步。

## 目录与同步约定

| 位置 | 用途与维护方式 |
|---|---|
| 本机 `/Users/sqysmac/Desktop/code/WIFI+Nav` | 默认编辑、文档与提交入口 |
| GitHub `Or1ginnn/WiFiNav` | 用户确认公开托管；主分支main，作为两机同步来源 |
| 服务器 `~/WiFiNav` | 运行checkout；首次同步前盘点，不覆盖已有文件 |
| 服务器任务/场景数据 | 用户要求放checkout内data/datasets与data/scene_datasets，使用独立文件，不用链接；Git忽略 |
| 服务器模型/运行产物目录 | 统一使用checkout内models/和runtime/，实际文件且Git忽略 |

本机提交后push；服务器确认工作区干净再pull。服务器需要改代码时建立分支并提交后合并。大模型、数据、认证和完整运行产物不纳入Git。任务/场景的实际文件按用户要求置于checkout内被忽略的data目录，详见[数据说明](DATASETS.md)。不要双向rsync覆盖代码，也不要在已有非空目录强行clone。

## 当前部署配置（已通过基础图文验收）

- 模型：`Qwen/Qwen3.5-35B-A3B`；模型revision、引擎版本与精度在首次部署时登记。
- 首轮：四卡分片BF16、单请求、8K上下文、限制图片预算；仅权重粗算约70GB，不代表运行峰值，需实测与仿真共存。
- 显存不足时先缩短上下文/图像预算，再核验兼容量化方案；不承诺预先可用2卡或具体吞吐。
- 模型服务与Habitat分环境，通过网络接口连接；数据、模型和运行产物统一置于项目data/、models/和runtime/；共享环境继续复用。
- 当前服务：`http://127.0.0.1:8010/v1`，模型别名`wifinav-qwen35b`；四卡BF16/8K/单请求/85%显存预留。
- 2026-11-04文本、单图、双图请求通过；详细响应/延迟与启动兼容修复见 [现场记录](experiments/server_bootstrap_2026-11-04.md)。
- 最新任务顺序与验收以根目录 `plan.md` 的T0/E0–E8为准；已确认连通性感知VLN与R2R-Conn，B0正在进行。

## 接入检查清单

- [ ] 确认服务器允许的登录方式、账号、主机名/端口和使用范围。
- [ ] 配置 SSH 主机别名；认证材料留在本机受保护位置或 SSH agent，不提交到项目。
- [x] 记录服务器系统、GPU、驱动、CUDA、存储挂载与可用空间；配额如另有限制待补。
- [ ] 确认项目远端路径、数据路径、日志/模型输出路径及备份策略。
- [x] 决定源码同步方式，并建立仓库/分支和代码版本记录。
- [x] 复用现有环境并确认导入/设备可见性；Habitat0.3.0空场景GPU渲染通过。
- [x] 模型服务文本/单图/双图请求及日志保存通过；任务JSON已盘点，真实任务场景加载与导航验收待B0后续开展。
- [x] 将实际命令、结果和限制补到本文件、部署现场记录及 `plan.md`。

## 更新记录

### 2026-11-04

- 登记用户提供的SSH主机、用户名、端口和远端 `~/WiFiNav` 路径；尚未验证连接。
- 初始化当前电脑项目的本地Git（main），新增忽略规则；远端托管为 `https://github.com/Or1ginnn/WiFiNav`（用户确认公开）。

### 2026-11-03

- 同步用户已确定的Qwen3.5-35B-A3B模型与初始部署预算，明确尚未接入或运行。

- 登记用户提供的4×4090硬件信息，明确未经服务器实测；部署方案重新评估本地开放模型，不再默认只能使用付费API。

### 2026-11-02

- 记录本机系统、架构、Git、Python、Conda 和 SSH 客户端版本。
- 确认项目目录尚无 Git 元数据、代码和依赖清单。
- 服务器字段保持待确认，避免把未核实配置写成事实。
- 检查后移除旧 X-NavDP 主线描述，环境需求改为根据当前 VLN 方案确定。

## 2026-11-04 现场盘点与备份

- 主机：ubuntu-MZF2-AC0-00；SSH现有认证可用，无需将密码写入脚本。
- 旧checkout：main=2820826，存在旧研究提交和全部tracked工作文件被删除的状态。**这些状态未被reset或合并进新研究主线。**
- 完整快照：`/mnt/data/suiqiuyi/WiFiNav_backups/pre_sync_20261103T161055Z.tar.gz`（文件名为服务器UTC时间）。SHA256：`37e9ec6d0c878c42a0fc34c5edd1c88f3d2acf82756ded6a6f05baa64874a2a7`。
- 原目录移存：`/mnt/data/suiqiuyi/WiFiNav_backups/original_checkout_20261103T161055Z`，包括.git和原工作区状态。
- 新checkout：在约定的 `~/WiFiNav` 从托管仓库重新克隆，初始HEAD=fc63bfa。
- Git原配置代理指向未监听的127.0.0.1:7894。仅本次Git命令使用 `-c http.proxy=http://127.0.0.1:7890`，未改全局配置。模型下载也需使用已存在的7890代理，HuggingFace直连超时。

### 可复用Habitat环境

| 环境 | Python | 已知版本 / 状态 |
|---|---|---|
| /opt/anaconda3/envs/habitat0.3.0 | 3.9.23 | sim/lab0.3.0；import通过；lab源码来自CFRP/third_party，不移动该来源 |
| /opt/anaconda3/envs/habitat0.2.4 | 3.9.23 | sim0.2.4/lab0.2.420230405；import通过 |
| /opt/anaconda3/envs/habitat0.1.7 | 3.10.20 | sim0.1.7已安装；完整任务兼容性未验证 |
| /opt/anaconda3/envs/habitat0.1.7_fixed | 3.8.20 | 环境存在；包与功能待核实 |

按用户最新决定，优先复用现有habitat0.3.0，sim/lab均为0.3.0，本轮重新import通过；其他环境保留作为必要时的兼容候选。真实MP3D/R2R-CE任务适配通过后冻结执行版本，不重装或升级共享包。habitat0.3.0已在scene=NONE完成GPU/EGL渲染，返回64×64×4；未运行任务场景或导航。现有vllm环境为共享环境，本次只读复用，不升级包。

2026-11-05已完成真实MP3D/R2R-CE验收与首条闭环：原navmesh、448×448 RGB-D、位姿及四动作正常；模型服务常驻时单场景在GPU0增加约304MiB显存。该Habitat-Sim没有Bullet支持，不能使用碰撞射线统计墙体；路线A暂以navmesh测地绕行量作为遮挡代理，物理保真验证后置。完整结果见[B1首条闭环](experiments/b1_first_episode_2026-11-05.md)。

### 已完成的模型下载与兼容处理

- 固定HF revision：`59d61f3ce65a6d9863b86d2e96597125219dc754`。14个权重分片，文件总量71,903,878,016字节。
- 官方ModelScope同模型的全部权重SHA256与固定HF版本逐项匹配后，采用国内直连传输；每个分片落盘后再计算SHA256，核验成功才作为有效权重使用。配置、tokenizer等小文件仍来自固定HF版本。
- 下载与服务日志分别在runtime/logs；下载完成清单在runtime/manifests/model_download.json。仅目录或分片存在不代表部署完成。
- 复用vLLM0.25.0已确认注册Qwen3_5MoeForConditionalGeneration。SSH非登录会话需在服务进程设置vLLM环境的lib目录到LD_LIBRARY_PATH，才能加载已安装的FFmpeg/torchcodec；验证帮助入口可用，未安装或升级包。

### 服务运行状态与资源边界

- 14个分片下载及完整SHA256校验完成；文本/单图/双图均返回正确的验收响应。
- 服务以nohup常驻；PID记录在 `~/WiFiNav/runtime/model_service.pid`。未设置开机自启/自动重启，重启前先检查PID与端口，避免重复实例。
- CUDA13源路径为 `~/CFRP/toolchains/cuda-13.0`，服务使用runtime/toolchains/cuda-13.0软链接布局；原工具链未更改。PATH补入现有vLLM bin以找到ninja，动态库路径也仅对服务进程设置。
- GPU显存已主要用于该四卡服务并叠加其他已有进程；不是两卡空闲的部署。后续仿真并发需重新核实和安排，不能沿用部署前空闲量。

### 最终文档同步状态

新增运维记录曾被自动审批拦截，用户随后明确允许本次内网地址、用户名、实际目录/备份路径、硬件软件版本、服务端口和验收结果公开；不含密码、私钥或令牌。收尾提交af54d92现已成功推送GitHub并快进同步服务器，服务器工作区干净，服务/health返回200；授权状态记录随本次文档提交同步，无需重启服务。

## 项目内存储整理（2026-11-04）

原始资产372文件已独立复制至data/，模型14分片已实际移动至models/并重新通过SHA256核验；日志/缓存/清单和PID统一runtime/。无旧runtime兼容链接。共享环境与旧备份保持原处；日常命令与迁移验收见[整理记录](experiments/project_storage_2026-11-04.md)。

## B2执行现场（2026-11-09）

原模型服务日志显示11月7日已关闭；本轮确认没有本项目服务且GPU空闲后，按原配置恢复，PID1315140记录在runtime/model_service.pid，新日志为runtime/logs/model_service_20261109T233803.log。B2结束时health=200，共享Conda未改动。冻结清单在data/derived/r2r_conn/pilot_v0/manifest.json，批次在runtime/batches/pilot_20261109T154150Z，约726MiB；详情见[B2记录](experiments/b2_pilot_2026-11-09.md)。

本轮服务器7890代理访问GitHub连续TLS失败，直连也未响应；本机提交已正常推送GitHub，随后将同一提交制成Git bundle传输，服务器校验并仅快进合并，未改全局代理或覆盖工作区。最终同步应核对main和origin/main的commit与本机一致。

2026-11-10，导航接口 v1 继续通过 Git bundle 快进同步。复用现有 Habitat 环境与模型服务，验证数据存放于独立 `runtime/runs/interface_v1_*`，原B2 v0批次保持只读；结果见[导航接口复核](experiments/navigation_interface_v1_2026-11-10.md)。

2026-11-11完成接口v1固定10任务复跑与30AP回放：`runtime/batches/pilot_interface_v1`，执行提交`f6ff7b5`；完整日志为`runtime/logs/pilot_interface_v1.log`，配对指标为批次内`paired_comparison.json`。沿用原模型服务、Habitat和配置，未安装或升级共享环境；原v0批次未改。结果与下一步见[配对记录](experiments/b2_interface_v1_pair_2026-11-10.md)。

同日完成关闭STOP复核消融：执行提交`1c65cd6`，批次`runtime/batches/pilot_v1_no_review`，日志`runtime/logs/pilot_v1_no_review.log`，10任务/30回放，无运行异常。离线检查已验证v0/v1默认与显式on/off行为和恢复保护；消融结束后才通过bundle快进源码至`735f52b`。现有环境4项规划器单元测试通过，B3局部诊断在`runtime/batches/oracle_local_diagnostic_v0`，真实闭环在`runtime/batches/oracle_smoke_v0`；复用原模型与共享环境，未更改依赖。

B3首轮14次执行/18case已完成，无运行异常或超时；`oracle_report.json`保存完整结果，`paired_summary.json`保存版本/清单/模型输入字段审计与汇总。原B2三版批次均保留，全部回放文件数核验通过，收尾模型服务health=200；文档继续经GitHub和bundle快进同步，收益与限制见[B3记录](experiments/b3_oracle_2026-11-11.md)。

## 2026-11-12 控制器诊断

本机与服务器HEAD均为`06ebac1`且干净，模型health=200，没有导航实验进程。历史六条near轨迹只读复核，诊断JSON放`runtime/diagnostics/b3_controller_20261112/`；已确认离散前进裁剪与越出单层高度导致的问题，见[修复记录](experiments/b3_controller_repair_2026-11-12.md)。修复先在本机提交、发布再同步；真实复跑使用新目录，不覆盖原smoke。

修复提交`1128cf1`已同步，原Habitat环境6项测试通过，`oracle_smoke_action_guard_v1`完成14执行/18case、0运行异常/超时、0单层高度越界；完整验证尚未运行。新验收器与完整协议在本机准备，累计11项单元测试通过。模型服务复核health=200，共享包和模型文件未改。

## 2026-11-13 完整B3收尾

完整批次`runtime/batches/oracle_full_action_guard_v1`使用`976bd10`，北京时间11月12日23:01至13日00:44完成70次执行/90case，实际请求636次。原始数据/模型未移动，共享环境未升级。执行器边界修复有效，所有实际位姿未越出单层；两个模型无候选输出错误作为前缀保留。验收No-Go，详见[完整结果](experiments/b3_full_2026-11-12.md)。

独立会话PID1750313已结束；只读SSH连接曾被远端关闭，重连确认批次完成，未重复启动。模型原PID1315140仍在线，4卡各约21031MiB，`curl --noproxy '*' --max-time 10 http://127.0.0.1:8010/health`返回200；未因通用curl查询失败而重启服务或更改全局代理。11项测试在正式运行前通过；70个worker的提交/模型/源码hash及636条请求输入字段审计均通过。完整CSV与审计在批次目录，本机核对副本统一在runtime/previews。

## 2026-11-16 GPU资源与等待器

只读盘点确认原四卡模型已停止；其他用户计算任务在卡间变化，显存少不等于空闲，不能沿用11月13日的在线状态。开始本轮操作时服务器main=`bf38427`且干净，未检测到`squeue`命令。按用户要求准备项目四卡等待器，全部状态/日志放runtime/queue和runtime/logs，负载仅恢复模型并验收；不更改共享依赖或其他任务。部署详情与实时入口见[排队记录](experiments/gpu_queue_2026-11-16.md)。

等待器实现提交`d07ccda`已同步，本机与复用Habitat环境23项测试通过，真实GPU检查不空闲。后台PID2400316已在独立会话启动，目录`runtime/queue/restore_qwen35b_20261116`，日志`runtime/logs/gpu_queue_20261116.log`。首次状态waiting、稳定计数0/3；仅CPU等待，模型尚未启动。排到资源后沿用原四卡BF16模型并独立图文验收，源码/配置hash冻结；后续状态以队列JSON为准。

### 2026-11-17 03:00验收

旧恢复队列在00:57四卡空闲后启动，但14分片仅加载8片即超过900秒上限，01:13失败并清理自建进程；健康与图文验收未通过。当前四卡均被其他计算负载占用。仅延长新队列冷启动上限至2400秒，沿用原模型revision、TP4/BF16/8K、共享vLLM/Habitat环境，不调整其他用户任务。独立队列与后续状态见`docs/experiments/gpu_queue_2026-11-16.md`；原B3保持No-Go，修订协议见`docs/experiments/empty_recovery_2026-11-17.md`。

03:14复核：独立新队列PID2773082 waiting/0/3，源码pin匹配、health直连拒绝；原始错误CPU回放及399条路径查询已完成，均无模型/GPU调用，真实Habitat环境29测试通过。源码8047932已push后bundle快进同步；未运行新的闭环导航。

## 2026-11-18 22:47模型恢复现场核实

新队列`runtime/queue/restore_qwen35b_20261117`于北京时间11月18日03:36:27启动模型1436455，03:41:55达到ready；`attempt_001/service_probe.json`确认文本READY、单图红方形、双图红方形/蓝圆形顺序，三项finish_reason均stop。22:47直连localhost:8010的health和v1/models均200，别名wifinav-qwen35b、root为项目models/Qwen3.5-35B-A3B、8K上下文。引擎1437485、四卡worker1437772–1437775均属sunqiuyi，每卡约20857MiB，利用率0%，无其他计算PID。四卡由本项目模型常驻待命，资源恢复阻塞已解除；本轮只核查状态，未启动导航小验证，B3 No-Go不变。

11月18日23:51审查前复核：服务器HEAD1910198、工作区干净；队列负载源码hash匹配、模型固定revision未变，health/models直连200、四卡约20857MiB/0%，历史文本/单图/双图probe真实通过。既定三次闭环目录不存在，本轮仅审核，不运行新导航或更改共享依赖。详见`experiments/benchmark_plan_review_2026-11-18.md`。

## 2026-11-19 BM0与BM4启动

从干净9245a8b开始，四卡仅本项目TP4 worker；health200、独立probe `runtime/manifests/service_probe_20261119_prevalidation.json`文本/单图/双图真实通过，既有Habitat环境29测试通过，未升级依赖。无导航重复进程后，以flock项目锁和独立会话启动三次回归PID2323871，批次`runtime/batches/empty_recovery_v1_20261119`，日志`runtime/logs/empty_recovery_v1_20261119.log`，PID清单`runtime/manifests/empty_recovery_v1_20261119.pid`。运行期间保持服务器9245a8b不变，后续文档同步等批次结束；前两次成功、第三次尚执行，最终结论另记。

11月19日04:31复核：服务器64b3901且干净，模型health/models200、仅本项目四卡worker（各约21000MiB），无导航进程；3次BM4已结束且源hash匹配。BM0源CPU审计已在64b3901生成，BM4 worker保持9245a8b不混版。BM1开发schema本机测试35通过，待安全同步后执行CPU审计，不动原资产或保留评估集。

11月19日04:35 BM1 CPU审计完成：代码6180a8d经GitHub推送后bundle快进服务器，真实Habitat环境35测试通过；原10任务/30case的开发manifest、actor输入与checks在`runtime/diagnostics/bm1_schema_dev_20261119/`，原数据hash不变，没有模型/保留集调用。04:30一次性唤醒已执行并删除；当前没有新导航批次，模型保留在线。

11月19日本轮BM3规范更新：f522403已push并在服务器干净工作区bundle快进同步，沿用原Habitat环境44测试通过（35既有+9新无线积分测试），未安装包、重启模型或运行导航。新增离线latent暴露模块不替换原route_a/旧评分；多层规划/传播和在线拒绝尚未实现或验收。

## 2026-11-19 单层20任务 AP 布局审阅

项目代码从`07037c2`到`bcb2159`均经GitHub发布后由bundle快进同步到服务器。服务器复用`/opt/anaconda3/envs/habitat0.3.0/bin/python`及Habitat-Sim 0.3.0 PathFinder，在CPU上读取项目`data/datasets`和5个MP3D navmesh；没有调用Qwen、GPU渲染、导航推理或更改共享环境。筛选/布局原始开发数据保存在服务器`runtime/diagnostics/single_floor_ap_review_20261119_retry02/`，日志`runtime/logs/single_floor_ap_review_20261119_retry02.log`；首次失败日志保留在同目录前缀无`retry01`的日志中。服务器HEAD、工作区和构建结果记录见[本轮实验记录](experiments/single_floor_ap_review_2026-11-19.md)。

保留初版与 v2 本机报告。复审改用服务器 CPU 独立产物 `runtime/diagnostics/single_floor_ap_review_20261119_reaudit/`，日志 `runtime/logs/single_floor_ap_review_20261119_reaudit.log`，执行提交 `666cc3e`。本机离线报告位于 `runtime/reports/single_floor_ap_review_20261119_v3/index.html`，已用隔离的本机 Chrome 打开并检查地图点击、覆盖和曲线更新、撤销、导入导出、审计搜索以及窄屏显示。报告和本地草稿留在本机；服务器保存 CPU 构造数据。

本机 v4 报告加入 Habitat 原生俯视图，路径为 `runtime/reports/single_floor_ap_review_20261119_v4/index.html`。服务器复用 Habitat-Sim 0.3.0 的 CPU PathFinder，独立导出 `runtime/diagnostics/single_floor_ap_review_20261119_topdown/habitat_topdown.json`。地图与 HTML 成品不入 Git；HTML 仅在本机生成。

射线追踪试点资产预查：当前五个审阅场景都有 GLB 和 navmesh。`2n8kARJN3HM` 另有 `.house` 与语义 PLY，GLB 的 148 个渲染材料条目无附加射频参数。Habitat 0.3.0 Python 当前无 Sionna、Mitsuba 和 Dr.Jit。已在独立环境 `runtime/envs/sionna_rt_2_2_0_py311` 用 Sionna RT 2.2.0 / LLVM 19.1.2 完成两批 CPU 射线追踪，试点定义见 [BM3 无线协议](design/bm3_radio_and_refusal_v0.md#5-成熟传播模型与-ap-选点试点)。

五场景多墙 RSSI 验收复用同一 Python 3.11 / LLVM 19 CPU 环境，运行在 4 个 CPU 核。结果 `runtime/diagnostics/single_floor_multiwall_dev_20261119/report.json`，日志 `runtime/logs/single_floor_multiwall_dev_20261119.log`。

本机 v5 AP 审阅报告位于 `runtime/reports/single_floor_ap_review_20261119_v5/index.html`。服务器 CPU 只导出 `runtime/diagnostics/multiwall_ap_preview_20261119/grids.json`，本机将多墙网格和曲线嵌入离线 HTML。动态切换图层直接在浏览器完成。

本机 v6 报告 `runtime/reports/single_floor_ap_review_20261119_v6/index.html`。服务器四核 CPU 从已校验的 GLB 生成纹理切片，结果为 `runtime/diagnostics/ap_scene_views_20261119_v3/views.json`，源色彩通过项目内 Basis Universal v1_60 解码器读取。浏览器直接加载嵌入图，无需服务。

2026-11-20 草稿重算验收复用 Habitat 0.3.0 与 `runtime/envs/sionna_rt_2_2_0_py311`。CPU 产物在 `runtime/diagnostics/single_floor_ap_revision_smoke_20261120/`，本机生成测试 HTML 后用 Chrome 检查。用户审阅入口仍是本机 v12。见[草稿验收及命令](experiments/single_floor_ap_review_2026-11-19.md#ap-草稿验收与重算)。

同日 BM1/BM2 单层诊断复用 Habitat 0.3.0 环境的 Python，在 CPU 读取已生成的导航图和多墙数据。执行提交 `2f337e7`，服务器结果与本机逐字节一致，见[诊断记录](experiments/single_floor_route_opportunity_2026-11-20.md#独立验证结果)。

北京时间 2026-11-20 09:12，按用户要求在 benchmark 批次完成后释放 GPU。确认等待器和导航锁空闲，向本项目服务 PID 1436455 发送 TERM。端口 8010 关闭，原四个计算 PID 均退出，复查四卡各 15 MiB、利用率 0%、无 CUDA 计算进程。前后快照和归档 PID 位于 `runtime/manifests/gpu_release_20261120_091239/`。队列的 `ready` 是历史验收，当前服务保持关闭，夜间使用由用户安排。

同日一次性唤醒执行 493 门框与地标审阅，使用 Habitat 0.3.0 环境的 NumPy 直接读取语义 PLY，模型调用 0，代码执行提交 `48aff81`。移除了本步骤对射线追踪运行时的导入依赖，见[语义审阅记录](experiments/single_floor_route_opportunity_2026-11-20.md#493-门与地标复查)。

## 2026-11-22 HM3D ObjectNav 数据接入

服务器项目路径复核为 `/mnt/data/suiqiuyi/WiFiNav`，安装前工作区干净，提交为 `e81aa0c`。服务器直连官方 episode CDN 时 DNS 超时，通过本机从同一官方地址转传到项目 `runtime/data_imports/`，校验后以实际文件放入 `data/datasets/objectnav/hm3d/v2/`。原 R2R-CE 任务资产和 90 处 MP3D 场景仍可供旧实验复现。

复用 `/opt/anaconda3/envs/habitat0.3.0/bin/python` 验证官方任务加载，以 CPU 和无渲染模拟器加载一个与官方任务匹配的公开 HM3D 场景。既有环境及模型服务未变更。其余授权场景尚未到位。产物路径、验收范围与剩余资源见 [数据记录](DATASETS.md)。

2026-11-24 三个授权的 HM3D `train` tar 从本机项目 `data/` 上传至服务器项目 `runtime/data_imports/hm3d_train_v0.2/`，逐包核对 SHA256 后导入 `data/scene_datasets/hm3d_v0.2/train/`。复用既有 Habitat 0.3.0 进行 145 个导航网格和一个带语义场景的 CPU 验收。安装产物继续由服务器管理，见 [数据记录](DATASETS.md)。

同日完成首批官方 `train` 的 20 条任务和 7 个 AP 布局。几何核验复用 Habitat 0.3.0，多墙射线和切片纹理复用项目已有的 `runtime/envs/sionna_rt_2_2_0_py311` 与 `runtime/tools/basisu_v1_60/decode_basis_ppm`。关闭 CUDA 可见设备，模型调用为 0。生成 HTML 需要从服务器取回审阅 JSON，本机生成页面。复现入口、版本和产物见 [首批 AP 审阅](experiments/objectnav_train_ap_review_2026-11-24.md)。

RSSI 优先参考在同一环境的 CPU 上完成，使用冻结几何及 AP 数据，独立产物目录为 `runtime/diagnostics/objectnav_rssi_reference_20261124_v1/`。结果用于本机离线页面。

2026-11-25 在既有 Habitat 和多墙射线环境中复算全图最优路线。最终 CPU 产物位于 `runtime/diagnostics/objectnav_rssi_graph_20261125_v2/`，见 [全图求解记录](experiments/objectnav_rssi_graph_2026-11-25.md)。

取消长度上限后的 CPU 批次位于 `runtime/diagnostics/objectnav_rssi_graph_20261125_v3/`。保留带预算版及其原始报告。新版离线 HTML 在本机验证地图点选和下拉的 AP 路线联动。

严重弱信号优先批次复用 v3 导航图与 CPU 环境，结果位于 `runtime/diagnostics/objectnav_rssi_graph_20261125_v4/`，模型调用为 0。渲染后的 HTML 留在本机。

单层边修正使用 Habitat 0.3.0 核查实际导航表面，并在原 CPU 射线环境重算结果。产物位于 `runtime/diagnostics/objectnav_rssi_graph_20261125_v5/`，原批次保留。

全量 Oracle 审计复用这两个 CPU 环境。局部补边的中间产物及异常记录保留在 `runtime/diagnostics/objectnav_rssi_graph_20261125_v6/`，加密几何检查与三档信号采样结果位于 `runtime/diagnostics/objectnav_rssi_graph_20261125_v7/`。两批均关闭 CUDA 可见设备，无模型调用。HTML 从验收产物在本机渲染，使用原本机审阅入口。[全量 Oracle 审计](experiments/objectnav_rssi_graph_2026-11-25.md#全量-oracle-审计)

2026-11-26 复用上述已有 CPU 环境完成官方 `val` 单场景工程小批。产物和复跑位于 `runtime/diagnostics/objectnav_val_small_20261126_v2/` 及其 `_replay` 副本，未启动模型服务。正式全量入口按官方分片检查资产，返回缺 35 个场景。授权档案到齐后暂存于 `runtime/data_imports/hm3d_val_v0.2/` 并用项目安装入口核验。[小批与全量状态](experiments/objectnav_val_small_2026-11-26.md)

2026-11-27 沿用同一 CPU 环境验收路径直连修复。后续全量入口使用新版小批清单 `runtime/diagnostics/objectnav_val_small_20261127_v3/manifest.json`。服务器保留两版批次及独立复跑，本机保留新旧 HTML。[新版验收](experiments/objectnav_val_small_2026-11-26.md#2026-11-27-新版验收)

2026-11-28，同一 CPU 环境验收固定直连规则和输出采样表面检查。初次放量入口使用 `runtime/diagnostics/objectnav_val_small_20261128_v5_parallel/manifest.json`。保留独立验收拒绝的 v4 小批及对应证据。[v5 小批验收](experiments/objectnav_val_small_2026-11-26.md#2026-11-28-确定性复核与最终直连修复)

2026-11-28，三个官方 `val` tar 从本机项目上传至 `runtime/data_imports/hm3d_val_v0.2/`，在已有 Habitat 0.3.0 CPU 环境安装及核验 36 个场景。放量预检记录在同目录 `full_readiness_20261128.json`。[数据安装](DATASETS.md#当前主线hm3d-objectnav-v2)

2026-11-28，执行提交 `5655f9a` 完成修复版小批和全量独立审计。服务器正式产物位于 `runtime/diagnostics/objectnav_val_full_20261128_v3_checkpoint/`，使用同提交的 `runtime/diagnostics/objectnav_val_small_anchor_ray_20261128/manifest.json` 解锁放量。过程复用现有 CPU Habitat、射线环境和项目依赖，GPU 用量及模型请求均为 0。全量 HTML 及浏览器证据位于本机 `runtime/reports/objectnav_val_full_review_20261128/`。[全量验收与哈希](experiments/objectnav_val_small_2026-11-26.md#2026-11-28-全量验收)

2026-11-28，单层评测 v1.1 复用 Habitat 0.3.0 和项目现有 CPU 射线解释器。参考审计和跨层回归用 CPU，小批闭环使用 GPU 0 的 EGL 渲染深度和语义。模型调用为 0。正式执行提交、服务器证据与复跑命令见 [v1.1 验收](experiments/objectnav_benchmark_v11_acceptance_2026-11-28.md)。

2026-11-28，NoSignal 开发首轮同样使用 Habitat 0.3.0 和 GPU 0 的 EGL 深度语义渲染。四次运行共执行 80 条轨迹，模型请求为 0，运行结束退出渲染进程。记录在服务器 `runtime/diagnostics/objectnav_train_dev_20261128_*`。[开发执行版本、产物和复跑](experiments/objectnav_train_nosignal_2026-11-28.md)

2026-11-28，NoSignal 复核在同一 Habitat 环境用 CPU 重放失败动作并核验正式判分探针，闭环配对仅使用 GPU 0 渲染，模型请求为 0。开发样本冻结件、首跑加载失败日志及第二轮轨迹在 `runtime/diagnostics/objectnav_train_dev_followup_20261128*`。[执行与证据](experiments/objectnav_train_nosignal_followup_2026-11-28.md)

2026-11-28，VLFM 冻结源码和额外运行依赖位于项目 `runtime/vendor` 与 `runtime/envs/vlfm_py39_*`，权重在 `models/vlfm`。复用现有 Torch 2.6.0+cu124，模型服务绑定 localhost 12382、12383、12384，仅使用 GPU 0。0.2.4 首场景和 0.3.0 全部 20 条均完成。确认本次服务退出、端口释放，四卡无计算进程。可复跑环境和权重指纹位于 `runtime/diagnostics/vlfm_setup_20261128/`。[评测与复跑](experiments/objectnav_vlfm_2026-11-28.md)

2026-11-28，通信达标评分复用项目 CPU 射线环境及 Habitat 0.3.0，回放保存的 20 条 VLFM 轨迹并核对原导航判分探针。GPU 与模型调用为 0。服务器默认 GitHub 代理端口拒绝连接，本轮在单条 Git 命令中关闭代理后直连成功，按原分支快进同步。[配置与回放证据](experiments/objectnav_benchmark_v11_acceptance_2026-11-28.md#通信达标成功率)

2026-11-28 21:10，正式 VLFM NoSignal 基线启动在物理 GPU 1–3。每组仅向其进程暴露一张卡，Habitat 使用对应的逻辑 EGL 设备 0，GPU 1 已通过真实 RGB-D 渲染和显卡进程核验。三组各用一套 localhost 感知服务。批次保存在 `runtime/diagnostics/objectnav_vlfm_20261128_val961/`，执行期间服务器固定在 `23b2c7b`。[执行证据和完成条件](experiments/objectnav_vlfm_2026-11-28.md#正式集-nosignal-基线)

2026-11-28，复用两套现有 Habitat 解释器，对正式批次已落盘的 196 条动作做 CPU 重放。输出在 `runtime/diagnostics/objectnav_vlfm_20261128_port_audit/`，两版本结果逐字节一致。过程使用 CPU，无模型请求。正式评测进程继续运行。[诊断证据](experiments/objectnav_vlfm_2026-11-28.md#论文结果与移植排查)

2026-11-28 22:53，按用户要求停止正式 VLFM 批次的三组运行及所属 localhost 模型进程，保留 280 条评分产物和中断日志。GPU 1–3 随后释放。官方接入配置使用独立开发输出目录。[暂停与对齐](experiments/objectnav_vlfm_2026-11-28.md#暂停正式评测与对齐配置)

2026-11-28 23:02，官方参数开发验收结束，复用 GPU 0 和原 localhost 服务，Habitat 0.3.0 跑完同一固定开发场景的 4 条，离线复验复用 CPU。模型端口关闭，复查四卡各 15 MiB。全量评测继续暂停。[结果与配置哈希](experiments/objectnav_vlfm_2026-11-28.md#暂停正式评测与对齐配置)

2026-11-28 23:44，VLFM 官方 `vlfm.run` 用现有 Habitat 0.2.4 环境，在 GPU 1–3 并行完成官方 v1 `val` 的固定 20 条。签收原生 20 条评分后，复查本次 localhost 服务已关闭，四张卡各 15 MiB。原始 v1 任务包和小批与 v2 正式集分别存放，961 条仍暂停。[结果与复跑](experiments/objectnav_vlfm_2026-11-28.md#原入口-v1-小批)

2026-11-29，复用两套 Habitat 与本地推理服务，GPU 0–1 运行原入口，GPU 2–3 运行 0.3.0 接入，完成 v2 `train` 的固定 20 条配对。CPU 复算原版动作并检查跨版本位姿，产物在 `runtime/diagnostics/objectnav_vlfm_20261129_v2_paired20/`。本次服务已退出，复查四卡均为 15 MiB，正式集继续暂停。[配对与差异](experiments/objectnav_vlfm_2026-11-28.md#v2-开发任务配对)

2026-11-29 00:55–01:37，在物理 GPU 0–3 复用 Habitat 0.2.4、0.3.0 和已冻结 VLFM 本地推理，完成 100 对开发任务。按设备注册 localhost 感知服务，端口从 12400 开始每张卡占用三个端口，组间间隔四。最后一张卡的 YOLO 请求因残留锁停顿约两分钟，到期后自动恢复并继续原批次。服务器产物在 `runtime/diagnostics/objectnav_vlfm_20261129_version100/`，独立评分复跑使用 CPU。核实本次所有服务退出、端口关闭，四卡各 15 MiB，961 条正式集处于暂停状态。[验收与复现](experiments/objectnav_habitat_version_acceptance_2026-11-29.md)

2026-11-29，使用既有 Habitat 0.3.0 在 CPU 复算两版各 100 条冻结轨迹，核对停车阈值与视点高度。独立产物在 `runtime/diagnostics/objectnav_vlfm_20261129_stop_diagnosis/`，本次无 GPU 和模型调用。正式 961 条保持暂停。[复算证据](experiments/objectnav_habitat_version_acceptance_2026-11-29.md#停车阈值与视点高度复核)

2026-11-29，复用 Habitat-Lab 0.2.4 原生成功判分在 CPU 复算 200 条冻结轨迹，用 Habitat 0.3.0 无渲染入口核对导航网格设置。结果在 `runtime/diagnostics/objectnav_vlfm_20261129_native_stop_audit/`。[原生配置与复算](experiments/objectnav_habitat_version_acceptance_2026-11-29.md#官方推理与判分核对)

2026-11-29，复用 Habitat-Sim 0.3.0 做两种导航网格的小批实测。GPU 3 运行同一组本地 VLFM 感知服务（端口 12412–12414），完成两场景的 20 次真实闭环，CPU 复算全部一致。批次位于 `runtime/diagnostics/objectnav_vlfm_20261129_navmesh_pilot/`。结束后复查端口已关闭、项目锁可用，GPU 3 为 15 MiB、0% 利用率。正式 961 条暂停标记仍在。[验收证据](experiments/objectnav_habitat_version_acceptance_2026-11-29.md#垂直网格分辨率小批)

2026-11-29 17:02–17:09，复用 Habitat-Sim 0.3.0 与现有 VLFM 推理环境，GPU 2–3 各运行一套 localhost 感知服务，完成 ApexNav 参数的小批 20 条。端口 12408–12410、12412–12414 在任务结束后均关闭，GPU 2–3 各 15 MiB，项目锁可用。CPU 完成双阈值评分和无线回放。批次 `runtime/diagnostics/objectnav_vlfm_20261129_apex20/`，正式集保持暂停。[本批验收](experiments/objectnav_vlfm_apexnav_pilot_2026-11-29.md)

2026-11-29，使用 Habitat-Sim 0.3.0 的 CPU 无渲染入口在两个独立 `train` 场景重建并回读 5 cm NavMesh，16 条起点、同层参考及 STOP 探针通过。新网格与审计均在服务器 `runtime/diagnostics/objectnav_navmesh5_transfer_20261129/`。本次无 GPU 和模型调用。961 条继续暂停。[预检证据](experiments/objectnav_habitat_version_acceptance_2026-11-29.md#5-cm-网格采用与独立预检)

2026-11-29 17:41–18:05，GPU 2–3 复用 VLFM 本地服务完成 48 条细网格闭环，端口 12408–12410、12412–12414。GPU 3 的 YOLO 请求有两次约两分钟的文件锁等待，既有超时机制到期后恢复。已核对本批服务进程退出、端口关闭及项目锁可用。CPU 完成双阈值复算与无线回放。服务器目录为 `runtime/diagnostics/objectnav_vlfm_20261129_navmesh5_medium48/`，正式 961 条继续暂停。[验收报告](experiments/objectnav_vlfm_navmesh5_medium_2026-11-29.md)

2026-11-29，正式 5 cm 离线审计复用 Habitat-Sim 0.3.0 和项目 CPU 射线环境。几何 18 个 CPU worker，无线 12 个。首次无线启动加载到 Conda 旧版 C++ 库，使用进程级 `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6` 重试成功，共核对 36 个场景。无 GPU 或模型调用，原数据留档，正式闭环保持暂停。服务器批次 `runtime/diagnostics/objectnav_val_navmesh5_audit_20261129/`。[正式审计报告](experiments/objectnav_val_navmesh5_audit_2026-11-29.md)

2026-11-29 19:13–19:45，复用 CPU Habitat 和 LLVM 射线环境完成 957 条 5 cm 网格正式集的迁移。构建最多 24 场景并行，逐场景通行校验按最多 5 个任务分区独立运行。正式目录 `runtime/diagnostics/objectnav_val_navmesh5_957_20261129/`。原 961 条清单哈希及暂停标记复核通过，本轮未使用 GPU 和模型。20 条 HTML 位于本机 `runtime/reports/objectnav_val_navmesh5_957_review_20261129/index.html`。[正式迁移](experiments/objectnav_val_navmesh5_957_2026-11-29.md)

2026-11-29，复用 Habitat-Sim 0.3.0 在服务器一张空闲 RTX 4090 上重放 20 cm 与 5 cm 网格的固定动作并采集 RGB。任务退出后项目锁和 GPU 0 均恢复空闲，原正式评测的暂停标记仍存在。MP4 和 HTML 在本机生成，本机工具依赖装在项目 `runtime/tools/navmesh_comparison_py/` 的隔离环境。[采集与验收](experiments/objectnav_val_navmesh5_957_2026-11-29.md#网格对比视频)

2026-11-29 20:24 至 2026-11-30 04:06，正式 957 条 VLFM NoSignal 评测复用 Habitat 0.3.0 和已冻结的 localhost 感知模型。首场景使用 GPU 0，另外三张卡空闲后逐张加入。模型计算设备按物理 UUID 绑定，每组用独立端口，Habitat 使用对应的逻辑 EGL 0。验收 36 场景，独立 CPU 重放 957 条。本次服务端口 12500–12502、12504–12506、12508–12510 和 12512–12514 已关闭，项目锁可用。[全量评测与产物](experiments/objectnav_vlfm_val957_2026-11-29.md#全量结果与验收)

2026-11-30，RSSI 开发小批在 GPU 1 空闲后启动。复用 Habitat 0.3.0、现有 VLFM 权重和 CPU 无线解释器，完成 6 对闭环和独立 CPU 重放。启动后约 18 分钟完成本批运行与评分，端口 12604–12606 关闭，四张卡均回到 15 MiB，项目锁释放。[小批验收](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#闭环结果)

2026-11-30，复用 Habitat 0.3.0、VLFM 感知服务与 CPU 无线环境，在 GPU 0 复跑两条开发任务并记录全部探索决策。完成独立 CPU 动作重放及按 VLFM 阶段的无线复算。监听端口 12700–12702 已关闭，项目锁可用。[诊断与产物](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#换路规则未触发的诊断)

2026-11-30，复用 GPU 0 与已冻结 VLFM 重放找电视的 34 步前缀，记录首个追踪点与同时可用的 RSSI。CPU 复核同端点的三条路线。端口 12800–12802 关闭，GPU 释放，项目锁可用。[固定目标诊断](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#找电视的固定追踪目标与-rssi-可辨性)

2026-11-30 21:14–21:35，四张空闲 RTX 4090 各运行一个独立开发场景，使用相同 VLFM 模型及 Habitat 0.3.0。完成 48 次真实闭环和独立 CPU 复算。端口 13300–13302、13304–13306、13308–13310、13312–13314 均已关闭，复查四卡各 15 MiB、项目锁可用。冻结清单和执行日志位于 `runtime/diagnostics/objectnav_vlfm_rssi_holdout_20261130/`。[配对结果](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#独立开发集配对验证)

2026-11-30，复用 Habitat-Sim 0.3.0、已有 NumPy/SciPy 与 CPU 多墙射线环境，对四场景的 24 条冻结原版轨迹逐决策复算历史 RSSI 与候选路线标签。四个 CPU 进程并行，无 GPU 或模型请求。产物 `runtime/diagnostics/objectnav_vlfm_rssi_prediction_20261130/`。[定位与信号预测诊断](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#历史读数与反推-ap-对照)

2026-12-01，在现有 Habitat-Sim 0.3.0、SciPy 1.13.1 与 CPU 多墙射线环境中验证 FLog 位置拟合。两次独立运行各并行四个场景，逐场景结果和汇总逐字节一致。产物位于 `runtime/diagnostics/objectnav_ap_location_20261201/`。 [精度报告](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#ap-定位精度验证)

2026-12-01，两种 AP 定位方法使用既有 `runtime/envs/sionna_rt_2_2_0_py311`、SciPy 1.17.1、NumPy 2.4.6，在 CPU 上复用原 Habitat 0.3.0 轨迹、导航网格和三维语义墙面。首次启动命中 Conda 旧版 C++ 库，按此前做法对单次进程设置 `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6` 后完成，原失败日志保留。两次成功结果哈希一致。本批无 GPU 与模型请求。服务器产物 `runtime/diagnostics/objectnav_ap_reproduction_20261201/`，审阅 HTML 置于本机项目 `runtime/reports/objectnav_ap_reproduction_20261201/index.html`。[复现验收](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#遮挡下两种-ap-定位方法的十条复现)

2026-12-01，Ma 定位长尾对照复用已有 CPU 射线环境，逐点复算 240 个采样格并完成统一墙损下的离线扫描。源轨迹使用既有 Habitat 0.3.0 记录和同一批模型哈希，无新推理请求。服务器产物 `runtime/diagnostics/objectnav_ap_ma_outliers_20261201/nominal_height/`；独立复跑摘要及四份扫描相同。[诊断记录](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#ma-定位长尾的成因复核)

2026-12-01，复用既有 CPU 射线环境重跑 Ma 网格搜索。四场景的 10 条原 Habitat 轨迹与 36 个检查点均通过旧定位和原 RSSI 一致性核验，两次结果逐字节相同。服务器保存 `runtime/diagnostics/objectnav_ap_ma_grid_20261201/`，审阅 HTML 保存在本机 `runtime/reports/objectnav_ap_ma_grid_20261201/index.html`。[复跑验收](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#ma-网格搜索修正与十条复跑)

2026-12-01，局部地图定位对照在物理 GPU 1 用 Habitat 0.3.0 重放 10 条原轨迹。调用冻结 VLFM 地图函数，CPU 完成 18 个检查点的定位对照，未提交模型推理请求。两次地图和定位结果逐字节相同。GPU 1 已回到 15 MiB、0% 利用率，项目锁释放。服务器保留 `runtime/diagnostics/objectnav_ap_vlfm_maps_20261201/`，HTML 留在本机同名报告目录。[复现记录](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#vlfm-局部图的早期-ap-定位对照)

2026-12-01，候选点信号预测在四张空闲卡上用 Habitat 0.3.0 回放 3,289 帧原动作，冻结 VLFM 建图和 RSSI 加权在 CPU 上执行。预测与评分阶段无新模型请求。服务器保留 `runtime/diagnostics/objectnav_frontier_rssi_compare_20261201/` 及源哈希，本机保留同名 HTML 报告。四张卡均已回到 15 MiB、0% 利用率，项目锁已释放。[逐点预测验收](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#固定候选的-frontier-rssi-预测实测)

2026-12-01，候选点误判诊断复用原批次和 CPU 语义射线环境。物理 GPU 3 用于第 422 步案例的 423 帧深度回放，已回到 15 MiB、0% 利用率。项目锁已释放，无模型推理请求。服务器诊断结果位于 `runtime/diagnostics/objectnav_frontier_rssi_errors_20261201/attempt02/`。[误判诊断](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#候选点弱信号误判诊断)

2026-12-01，普通 GP 与 WGPPL 在既有 Habitat 0.3.0 环境中用 Python 3.9.23、NumPy 1.26.4、SciPy 1.13.1 完成两次独立 CPU 预测，复用原样本及轨迹，未启动 Habitat 渲染、占用 GPU 或发送模型请求。产物 `runtime/diagnostics/objectnav_frontier_gp_20261201/`，逐点 HTML 留在本机同名报告目录。[结果和复现](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#固定候选的-gp-与-wgppl-对照)

2026-12-01，10 条轨迹的模拟 CSI 方位定位复用项目 `runtime/envs/sionna_rt_2_2_0_py311` 和既有 CPU 结构射线。两次对照逐字节一致，无 GPU、模型请求或导航服务启动。服务器产物位于 `runtime/diagnostics/objectnav_ap_csi_20261201/prefix_v2/`，交互报告留在本机。[结果和复现](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#基于模拟-csi-方位的-ap-定位)

2026-12-01，复用 `runtime/envs/sionna_rt_2_2_0_py311`，用现有 LLVM 19 和系统 C++ 库运行 20 条机载 CSI 定位离线试验。四个场景在 CPU 并行，无 GPU、模型请求或新服务。首次预检出现脚本导入 Habitat 的依赖问题，移除误依赖后从独立目录运行。批次结果和复跑分别保存在 `runtime/diagnostics/objectnav_ap_receiver_20261201/attempt02/` 和 `repeat02/`，项目锁已释放，HTML 留在本机。[实验记录](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#20-条-vlfm-开发任务的机载-csi-定位)

2026-12-01，20 条 AP 定位补算到真实结束步，在原 Sionna 环境用 CPU 并行完成，独立复跑可用性和 2 m 达标一致。产物 `runtime/diagnostics/objectnav_ap_receiver_full_20261201/`，项目锁已释放，HTML 留在本机。按用户要求，下次射线仿真有空闲卡时优先用 GPU，先用同一冻结样本核对 CPU/GPU 的观测覆盖和坐标误差。[完整轨迹复核](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#20-条任务的完整轨迹-ap-定位复核)

2026-12-01，空闲物理 GPU 1 和 CPU 分别复核两条无定位轨迹。GPU 诊断在导入 Sionna 前选择 CUDA 后端，避免 CPU 材料类在 GPU 后端复用。未升级依赖。GPU 诊断退出后显存回到 18 MiB，产物在 `runtime/diagnostics/objectnav_ap_receiver_missing_20261201/`。[逐点复核](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#两条完整轨迹无定位的逐点复核)

2026-12-01，任务 08 多次穿透诊断首批使用 CPU，物理 GPU 2 空闲后按用户指定对照五档传播深度。GPU 2 结束后显存 15 MiB，沿用项目 Sionna 环境和锁。[诊断记录](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#任务-08-的多次穿透对照)

2026-12-01，空闲 GPU 2 增量导出一个 4×64 模拟 CSI 包，复用项目锁及现有 Sionna 环境，显存复核 15 MiB，无 GPU 服务残留。逐值样例位于 `runtime/diagnostics/objectnav_ap_csi_sample_20261201/`。[样例](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#模拟-csi-接收包样例与接入范围)

2026-12-01，原 20 条统一接收批次与独立复跑使用空闲物理 GPU 1、2。复用 Sionna 环境，通过 `WIFINAV_RAY_VARIANT=cuda_ad_mono_polarized` 和 `CUDA_VISIBLE_DEVICES` 选择后端及显卡。项目锁已释放，两卡显存均回到 15 MiB。产物 `runtime/diagnostics/objectnav_wireless_reception_20261201/`，HTML 留在本机。[验收](experiments/objectnav_vlfm_rssi_pilot_2026-11-30.md#20-条完整轨迹的统一-rssi-与-csi-接收验收)

2026-12-04，复用 Habitat 0.3.0 与冻结 VLFM 地图工作进程，在空闲物理 GPU 2 重放 2,695 帧深度。结束后 GPU 2 回到 15 MiB、0%。两次评分均在 CPU 上完成，产物在 `runtime/diagnostics/objectnav_frontier_obstruction_20261204/`。[复现记录](experiments/objectnav_frontier_obstruction_2026-12-04.md)

2026-12-04，复用已归档的地图快照与 RSSI，以 Habitat 0.3.0 环境的 Python 3.9 在 CPU 上独立重算两次候选末端，产物位于 `runtime/diagnostics/objectnav_frontier_wall_fit_20261204/`。本次无需渲染、GPU 或模型服务。Python 3.9 缺少既有 CSI 单测使用的 `zip(strict=True)`，全仓测试改用项目既有 `runtime/envs/sionna_rt_2_2_0_py311/bin/python`，101 项通过。[结果及复现](experiments/objectnav_frontier_obstruction_2026-12-04.md#用历史读数拟合局部遮挡损耗)

2026-12-04，候选点不确定判断用归档 JSON 与 CSV 在 CPU 重算。本机两次与服务器项目现有 Python 3.11 环境一次复算一致，服务器产物位于 `runtime/diagnostics/objectnav_frontier_uncertainty_20261204/attempt02/`。[结果及复现](experiments/objectnav_frontier_obstruction_2026-12-04.md#证据不足时暂缓判断)

2026-12-04，PropEM 线性适配复用 Habitat 0.3.0、原 5 cm NavMesh 和归档地图快照，在 CPU 完成两次一致的回放。服务器直连 GitHub 超时，改用既有 bundle 快进流程。产物位于 `runtime/diagnostics/objectnav_frontier_propem_20261204/`。[结果及复现](experiments/objectnav_frontier_obstruction_2026-12-04.md#propem-线性适配和-frontier-坐标复核)

2026-12-04，局部图匹配历史 RSSI 两次使用 Habitat 0.3.0 环境的 CPU 复算，产物位于 `runtime/diagnostics/objectnav_frontier_neighbors_20261204/`。测试沿用项目 Python 3.11 环境，服务和 GPU 无需调用。服务器直连 GitHub 检查超时，采用 bundle 快进。[结果及复现](experiments/objectnav_frontier_obstruction_2026-12-04.md#用局部图匹配历史测点)

2026-12-04，弱信号七组对照与四场景复核均用 CPU，在 `runtime/diagnostics/objectnav_frontier_risk_accuracy_20261204/` 保存协议与报告。四场景复核沿用 Habitat 0.3.0 和项目既有 LLVM 无线后端重采样，VLFM 推理与渲染依赖均无需调用。[结果及复现](experiments/objectnav_frontier_obstruction_2026-12-04.md#弱信号判断七组对照与跨场景复核)

2026-12-04，RSSI 数值验收的开发特征在服务器 CPU 生成，独立四场景的 723 帧深度由空闲物理 GPU 3 重放，复用 Habitat 0.3.0。GPU 3 完成后回到 15 MiB、0% 利用率。拟合和评分使用本机现有 CommAI Python 3.11 及 scikit-learn 1.8.0，源特征、冻结清单和结果复制到服务器 `runtime/diagnostics/objectnav_frontier_numeric_20261204/`。[结果及复现](experiments/objectnav_frontier_obstruction_2026-12-04.md#具体-rssi-的-3-db-命中率)

2026-12-04，遮挡匹配开发复算使用 Habitat 0.3.0 的 Python 3.9 和 CPU。独立深度回放使用物理 GPU 1，开始时空余 22,052 MiB，渲染只在回放进程期间运行；沿用项目原 VLFM 地图工作进程和已有环境，无需模型服务。代码通过 GitHub 发布，服务器直连超时的一次改用 bundle 快进。产物在 `runtime/diagnostics/objectnav_rssi_wall_match_20261204/`。[结果](experiments/objectnav_frontier_obstruction_2026-12-04.md#按遮挡条件借用历史读数)

2026-12-04，RSSI 匹配退步诊断复用 Habitat 0.3.0 与归档地图，CPU 重算。五场景的 CSI 使用项目现有 LLVM 19 和 Sionna RT 环境，接收进程显式加载系统 libstdc++，保留缺库与 ABI 失败日志。原生 NavMesh 的深度回放使用启动时空闲的 GPU 3，完成后回到 15 MiB、0%。产物位于 `runtime/diagnostics/objectnav_rssi_wall_repair_20261204/`。[记录](experiments/objectnav_frontier_obstruction_2026-12-04.md#证据不足与预测退步复核)

### 2026-12-05 已知 AP 的同包 CSI 数值小试

复用项目内 Sionna RT 2.2.0 Python 3.11 环境做 CPU 多径标签和配对评分。原作者 NeWRF 与固定前缀神经小试复用 QSVD 的 PyTorch 2.6.0+cu124，临时使用物理 GPU 1。源码归档、作者检查点、运行批次与日志均留在项目 runtime。记录固定版本、标签复核和产物入口见[同包 CSI 对照](experiments/objectnav_known_ap_csi_2026-12-05.md#可复核性)。

2026-12-05，未知遮挡限制 RSSI 加分试验复用 Habitat-Sim 0.3.0 CPU PathFinder 恢复候选坐标，沿用项目 Sionna RT 2.2.0 Python 3.11、LLVM 19 和系统 libstdc++ 并行复算五个场景。没有调用 GPU 或 VLFM 服务。产物在 ~/WiFiNav/runtime/diagnostics/objectnav_known_ap_csi_20261205/unknown_guard01。[协议与结果](experiments/objectnav_known_ap_csi_2026-12-05.md#未知遮挡下禁止提高-rssi)。

2026-12-05，百条 RSSI 开发轨迹规模复验时，服务器 NVML 报告 Driver/library version mismatch，用户态 595.112.07 与内核模块 595.99.02 不一致。通过独立进程使用 Mesa llvmpipe 和已有 Habitat 0.3.0，校验后并行回放 15 个 train 场景。标签沿用 Sionna RT CPU 环境。系统驱动和共享依赖未改动，服务器结果在 ~/WiFiNav/runtime/diagnostics/objectnav_rssi_unknown_scale_20261205/attempt04。[对照和软件渲染校验](experiments/objectnav_rssi_unknown_scale_2026-12-05.md)。

2026-12-05，服务器 SSH 恢复，百条 RSSI 归因和独立六场景的 24 条轨迹使用 CPU 完成。GPU 用户态与内核版本不一致仍在，复用 Mesa EGL 软件渲染及 Sionna RT 2.2.0。产物在 ~/WiFiNav/runtime/diagnostics/objectnav_rssi_anchor_audit_20261205。[执行回执与版本](experiments/objectnav_rssi_anchor_validation_2026-12-05.md#执行与复核)。

## 2026-12-12 Train 500 构建

[本批运行与复核记录](experiments/wifinav_v2_train500_2026-12-12.md)。服务器复用 Habitat 0.3.0 和 `runtime/envs/sionna_rt_2_2_0_py311/bin/python` 的 LLVM CPU 后端。未修改共享环境。本批 CPU 并行，几何 10、无线 14、路线 20、审核 12 个进程。无线进程使用 `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6` 与 `DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so`。完整原始场与重放留在项目 runtime，审阅 HTML 只在本机生成。

同日[布局对照](experiments/wifinav_v2_ap_pair_2026-12-12.md)沿用上述环境，按 128 点原始噪声种子边界分块，92 块使用 22 个 CPU 进程。继续复用相同的导航网格与采样坐标，HTML 成品仅在本机。

同日[无线修订](experiments/wifinav_v2_radio_repair_2026-12-12.md)沿用上述 LLVM 环境。100 个进程各用 1 个求解线程，固定 Sionna RT 2.2.0 的 `sb_deterministic.py` 指纹，进程内隔离接收点路径去重表，未改依赖文件。两套路线各 16 进程、审核各 12 进程。新产物在服务器 `runtime/diagnostics/wifinav_v2_train500_20261212/` 的 `rebuild_04` 及 `{radio,routes,audit}_fix{3,6}_04`，历史混合版未覆盖。只在本机生成 HTML。

## 2026-12-12 Val 1000 v2

[批次与验收](experiments/wifinav_v2_val1000_2026-12-12.md)。沿用 Train 修订版的 Habitat 0.3.0、Sionna RT 2.2.0 和 LLVM CPU 环境。无线 118 进程、路线按 36 场景并行、审核 28 进程，不占 GPU。服务器新目录 `runtime/diagnostics/wifinav_v2_val1000_20261212/` 仅采用 radio01、routes02、audit01，另有 replay01 和 rescore.json。旧版数据只读，未改共享依赖。HTML 仅在本机生成。

## 2026-12-12 Train 10,000 完成

服务器 `~/WiFiNav/runtime/diagnostics/wifinav_v2_train10000_20261212/` 约 18 GB，最终用 radio02、routes03、audit03、replay03、package03，分组及掩码从 package03/index.json 读取。复用 Habitat、Sionna RT 的 CPU LLVM 环境，几何 32、网格 28、无线场 176、定点复核 12、路线 96、审计 64、评分 32、重放 48 个进程，按阶段运行。未启动模型训练、导航或新常驻服务。HTML 仅在本机 `runtime/reports/wifinav_v2_train10000_20261212/index.html`。[批次指纹、例外和复核流程](experiments/wifinav_v2_train10000_2026-12-12.md)

## 2026-12-12 无线规划图 5 cm

服务器 `runtime/diagnostics/wifinav_v2_route5_20261212/` 约 1.8 GB。复用 Habitat 0.3.0 CPU 环境完成 train01、val01 与 checktrain、checkval。新索引逐条读回 10,000 和 1,000 条。未改共享依赖，未占用 GPU。旧批次仍为只读来源。[复跑命令和证据](experiments/wifinav_v2_route5_2026-12-12.md)
