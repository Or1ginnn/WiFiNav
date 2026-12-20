# NVIDIA Sionna RT 整层覆盖图能否替换逐点仿真

2026-12-20。结论限于开发批的两个 AP。当前配置下不将 RadioMapSolver 的输出直接用于正式 2 cm 弱区标注。尚未测量 GPU 加速比，也未验证用它给大量候选排序的召回率。

## 当前计算与可替换范围

- 服务器 96bdaab。14:26 检查 3 个正在运行的仿真进程，均已加载 CUDA、OptiX、NVIDIA RT Core 及 Dr.Jit 库。Mitsuba 的 [CUDA 后端说明](https://mitsuba.readthedocs.io/en/latest/src/key_topics/variants.html)指出 GPU 求交使用 OptiX。载入库不代表所有耗时都用于光追，仍需分段计时。
- [主计算](../../scripts/wifinav_radio_fast.py)每组最多 16 个接收点，主解发射 20 万条射线，最大深度 12。保留多径复系数与时延，做相位叠加再对 4 根天线和 64 个频点的功率取均值。[补算](../../scripts/wifinav_grid2.py)含 18 档反射及按条件追加的 16 档。原 75 张图共 7,405,555 个点，其中 332,940 个主解未确认，84,451 个点执行额外补算。不能把困难点所在分块的耗时全部归为补算耗时。
- NVIDIA 的 [Radio Map Solver](https://nvlabs.github.io/sionna/rt/tech-report/S4.html)按测量面网格统计平均增益，支持同时计算多个发射机。技术报告图 29 讨论了它与逐点相干叠加的区别。改成相同的 2 cm 网格仍不能消除这项差异。参考值是项目已有仿真结果，不代表实测真值。

## 两个位置的同坐标对照

参考为 [expand02](wifinav_ap_expand_2026-12-20.md) 下 `shared52/final` 的 MHPLjHsuG27.L1 AP 52 和 `pick1_20/final` 的 y9hTuugGdiq.L3 AP 56。校验 manifest 中的求解记录摘要、信号数组摘要和接收点坐标。保留原结构网格、0.12 m 混凝土材质、5.54 GHz、15 dBm、发射和接收高度 1.6 m 和 0.6 m、深度 12、直达、镜面反射和透射。平面图与参考接收点中心误差小于 0.1 mm。2 cm 使用全部参考坐标，10 cm 每轴取索引为 5 的倍数的位置。排除原参考不确定点，其中第一层 2 cm 排除 6 点。新图的零值和缺测不当作弱区。

测试使用服务器原 Sionna RT 2.2.0 环境、LLVM CPU 8 线程。先验证每图 100 万和 400 万射线，再把 8 次独立调用按各次射线数加权汇总线性功率，每位置每分辨率总计 3,200 万条。8 次射线数从 3,125,000 起每次增加 250,000，种子为 86 至 93。没有占用运行中任务的 GPU。模型 revision 不适用。

| 总射线数 3,200 万 | 参考确定点 | 有效点 | 有效比例 | 判成弱区但参考不弱 | 漏掉参考弱区且有读数 | 有效点不一致率 | 有效点平均绝对误差 |
|---|---:|---:|---:|---:|---:|---:|---:|
| AP 52，2 cm | 35,223 | 28,515 | 80.96% | 739 | 2,877 | 12.68% | 7.64 dB |
| AP 56，2 cm | 42,738 | 41,787 | 97.77% | 3,569 | 2,457 | 14.42% | 5.25 dB |
| AP 52，10 cm | 1,410 | 1,410 | 100% | 10 | 255 | 18.79% | 10.89 dB |
| AP 56，10 cm | 1,724 | 1,724 | 100% | 10 | 177 | 10.85% | 4.29 dB |

2 cm 合计缺测 7,659 个，其中 7,263 个位于参考弱区。70,302 个有效点中有 9,642 个落在 −75 dBm 门槛的不同侧。两个 2 cm 场在 8 线程 CPU 上分别耗时 5.61 与 8.50 秒，计时包含 8 次求图与坐标对齐，不含场景加载和预热。该时间不能与正式 GPU 全流程直接相除，也不能从格点差异直接推算路线命中率。

## 后续测速优先级

1. 保留当前正式求解器。先在空闲显卡上用同 AP、同分块、同种子对照，分别测生成候选、接收点可见性与镜像校验、补算、传回 CPU 及多径合成。另记录峰值显存和端到端耗时。参考 [Nsight Systems](https://docs.nvidia.com/nsight-systems/UserGuide/index.html)。
2. 若发射端候选生成占时显著，试验在同一 AP 和同一射线配置内复用与接收点无关的射线前段。每点仍独立做遮挡、镜像法、相位及阈值判定。依据 NVIDIA 的[路径求解器说明](https://nvlabs.github.io/sionna/rt/tech-report/S3.html)和[确定性候选生成实现](https://github.com/NVlabs/sionna-rt/blob/v2.2.0/src/sionna/rt/path_solvers/sb_deterministic.py)。这是待开发的优化，需确认抽样顺序及数组等价。沿用[原等价性核验](wifinav_batch2_2026-12-15.md)，警惕[扩大批量反而变慢](wifinav_wide_2026-12-15.md)。
3. 若希望把约 19.5 天的最终图压至 7 天以内，三卡端到端需要约 2.8 倍吞吐。即使一项优化能消除某阶段全部耗时，该阶段也需占总耗时约 64% 才能单独达到目标。选址粗筛和最终仿真要分别计时。

本机留档 `runtime/reports/wifinav_ap_radiomap_20261220/`。脚本 `pilot.py` 和 `combined.py` 分别以标准输入交给服务器项目根目录的 Sionna Python，输出为同名 log。沿用 `expand02/code/wifinav_ap_extend.sh` 的环境，设置 `CUDA_VISIBLE_DEVICES=''` 和 `WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized`。本机 `python3 -B summary.py` 核对行数与混淆计数，生成 `summary.csv`，SHA-256 为 `2e0580cba7507f6609ddffa452a72460cbcbb82a67ef8dd1cc5c07da3ca7bc76`。
