# 补回载频相位后的整层对照与第 08 题复核

2026-12-24。代码 `64a84b7c67c336f8bc1eda9dca7d7b741f9cd2fa`，服务器基础版本 `96bdaab`、冻结 AP47 wave06。模型 revision 不适用。**保留原 AP 坐标与几何最短路，只在独立目录做相位对照**。千题作业和旧标签未切换。结果验证了合成公式，尚不能证明真实建筑里的信号精度。

## 实际修正

Sionna RT 2.2.0 提供的 `Paths.a` 为带通路径系数。新模型 `sionna22-carrier-v1` 在 [wifinav_channel.py](../../scripts/wifinav_channel.py) 用双精度先对每条路径乘一次载频旋转，再乘各子载波的基带旋转。每根天线按入射方向加上阵列相位并对路径求复数和，阵列和频点上的功率取均值。载频为 5.54 GHz，64 个子载波间隔 1.25 MHz，4 根虚拟接收天线，15 dBm。设物理传播时延为 τ，随机包时间偏移为 b，实际使用

```text
H[m,k] = sum_p A[m,p] a[p] exp(-2πi fc τ[p]) exp(-2πi Δf[k] (τ[p]+b))
clean_dBm = 15 + 10 log10(mean_{m,k} |H[m,k]|²)
```

- 主解、困难点合并和随车包生成共用这一入口，不再对已含载频项的官方 CIR 二次旋转。包时间偏移只进入基带项。无平滑、无调功率，固定 AP 坐标。
- 第 08 题的 13 个定位点、48 个随机点、16 个临界点共 77 点，按相同的去重和阵列规则，与官方 `paths.cir(normalize_delays=False)` 得出的功率相差至多 0.000360 dB。全部原始路径的单天线复信道相对官方 CFR 的中位相对误差从 1.3923 降至 0.0001063。计算口径参见[技术资料与原始诊断](../references/wifinav_channel_review_2026-12-24.md)。
- 在小楼层前 16 点，以偏航角 0、20 万条射线、相同的每接收器独立去重配置调用真实包生成和随车重建。16 个包全部可收，两路带噪 4×64 复数逐项吻合，干净功率与地图的最大差值为 0。此处对齐采样预算以隔离公式。现有旧随车批次的预算可能不同，不据此认证旧批次。首次临时探针未初始化每接收器独立去重，功率最大差到 27.92 dB，已弃用该探针的 packets.npz 并重新验证 packets_isolated.npz。
- 历史 AP47 写入口增加跨模型保护。新脚本只读旧库，新产物按模型和原场哈希校验。运行中的旧代码未热更新。

## 同一 AP 的 2 cm 全图与重规划

选择小、历史无困难点、地面等高的 `bCPU9suPUw9.L1`，只算 AP 42。该 AP 原来分配的 4 题均为有效样本，楼层另 7 题属于其他 AP，故不能由此估计千题有效率。共 29,262 个可走格点、183 块、453,101 条去重后路径。所有点均有解。原图哈希 `97ee603975ecc850ce8dd18d409eedd54000799522ea30028cbfc6324e891b11`。

1. 先用历史 GPU 场重新求路，4 题逐条复现最短路、旧优化路及验收记录。另在 CPU 上重追，旧公式与历史场功率差中位数 0.0000044 dB、最大 8.59 dB，1 个点跨 −75 dBm。4 题指标均复现。CPU 与 GPU 路径不保证逐格一致。
2. 新旧两套公式共用**本轮同一组路径**。109 个单径点功率不变。全部格点绝对变化中位数 1.15 dB、P95 为 9.84 dB，超过 3 dB 的有 8,116 点。591 点跨 −75 dBm，其中 321 点由弱变强、270 点由强变弱。
3. 按原搜索器与验收协议分别重算，最短路坐标逐条保持不变。下表的少走弱区长度均相对该版本的最短路计算。

| 源行 | 目标 | 最大偏离 cm，旧 → 新 | 少走弱区 m，旧 → 新 | 优化路线长度 m，旧 → 新 | 有效 |
|---|---|---:|---:|---:|---|
| 1 | 床 | 20.23 → 20.22 | 0.964 → 0.932 | 5.355 → 5.443 | 是 → 是 |
| 6 | 沙发 | 24.26 → 24.24 | 0.597 → 0.682 | 5.952 → 5.965 | 是 → 是 |
| 12 | 床 | 20.24 → 20.23 | 0.939 → 0.906 | 5.024 → 5.112 | 是 → 是 |
| 21 | 沙发 | 24.24 → 24.23 | 0.597 → 0.682 | 8.335 → 8.348 | 是 → 是 |

5.7 万对相邻格点中，**大跳变依然存在**。只统计水平或垂直相邻且都可走的 57,047 对。变化至少 10 dB 的从 3,155 对到 3,322 对，至少 30 dB 的从 451 对到 447 对。后式的 3,322 对中，在相同路径仅求功率和时，2,881 对仍跳变至少 10 dB，仅看最强单条时有 2,918 对。该现象不能只用多径相位解释。应单独检查路径可见边界、反射面、穿墙和采样收敛。没有证据支持直接模糊信号图。

## 截图第 08 题

`QaLdnwvtxbs.L1:16`、AP 125。只重算两条旧路线经过的 1,533 个不同格点，保持原 3D 分段长度及 5 cm 恢复规则。1,450 个主解、83 个困难点、16 个二次补算，0 个未决点。保存主解去重前和补算最终合并后的路径。将旧公式作用于同组路径时，和旧 GPU 场最大差 3.42 dB，无阈值翻转。相位修正后有 24 个格点跨过 −75 dBm。该对照固定补算所得路径集合，未在旧公式下重跑补算分支。

| 冻结路线 | 路长 m | 处于弱区的总路长 m | 最长连续弱段 m | 2 m 上限 |
|---|---:|---:|---:|---|
| 最短路 | 12.687 | 10.306 → 10.274 | 4.060 → 5.472 | 超限 → 超限 |
| 原优化路 | 14.888 | 4.621 → 4.633 | 1.944 → 2.452 | 通过 → 超限 |

原优化路线超限不代表此题无解。尚未重算该大楼层整图或重新求路。复合信道文件为无噪、无随机包时偏、固定阵列，不能当作随车采到的包。旧存档场哈希 `64ef57ff957ce60096c9a5f36f849655fc3bbccb773659cd830904dc4a73bb1a`。

## 时间和 NVIDIA 方案

- 大楼层旧 GPU 收据为 103,534 个点、6,471 次主解、8,792 个困难点、57,851 次补算调用、2,569 点追加补算、9 点未决。分块累计 10,657.51 秒，约 2 小时 58 分。调用数比例不能当成耗时比例。正式进程已加载 CUDA 和 OptiX，使用 Sionna RT 2.2.0、Mitsuba 3.9.1、Dr.Jit 1.5.0。GPU 求交后项目仍有回读、CPU 去重、路径合并、合成和分支判断。此前[同卡 11 块](wifinav_ap47_speed_2026-12-22.md) 325.09 秒中 270.88 秒用于补算与合成，没单独测定 CPU 占比。
- 小楼层用 LLVM CPU，低优先级，先 8 再 12 个进程、每进程 2 线程。首批工作进程最长累计约 728 秒，含输出路径缓存。这两次仿真场景、预算构成不同，不计算硬件加速比。保存 183 份去重逐径分块约 11 MiB。缓存后本机独立按绝对频率复合，读盘校验约 0.159 秒，合成 0.635 秒，误差小于 2×10⁻¹¹ dB，无阈值变化。第 08 题在服务器 CPU 上从内存路径重做两式约 0.29 秒，不含射线搜索。
- [NVIDIA RadioMapSolver](https://nvlabs.github.io/sionna/rt/tech-report/S4.html) 用非相干功率统计，不能提供逐点复数 CSI。小楼层同位置同材质，接收面最大对齐误差小于 1 微米。LLVM CPU 4 线程，合并同预算不同种子的线性功率。4×100 万射线耗时 1.812 秒，11,432 个格点无贡献。100×100 万耗时 29.324 秒，仍缺 2,161 点，其余 27,101 点有 8,378 点（30.9%）的 −75 dBm 判定与修正后的逐径图不同。耗时包含调用和数组取回，不含建场、对齐、评估、读写及求路。两组在不同有效子集上统计，不推论偏差随采样数增大而增大。没有把无贡献格当作弱区，没有以此替换最终求解器。

## 复现与产物

服务器在 `~/WiFiNav/runtime/diagnostics/wifinav_fc_scene08_20261224_run01`，下文用 D 表示。先加载原 AP47 wave06 环境，令 PYTHONPATH 优先查找 D/code/scripts 和 D/code/tools，之后查找原队列依赖。使用原 AP47 环境的 Habitat Python（下文 cpu）读旧图和重跑导航，Sionna 3.11 解释器（下文 R）做无线仿真，显式隐藏 GPU。复现时设新的独立 D，保留旧库只读。每一行须等前置文件完成。

```bash
export CUDA_VISIBLE_DEVICES='' WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONPATH="$D/code/scripts:$D/code/tools:$PYTHONPATH"
cpu "$D/code/tools/wifinav_fc_scene.py" "$D" inputs
for j in 0 1 2; do "$R" -P -B "$D/code/tools/wifinav_fc_scene.py" "$D" primary "$j" 3; done
for j in 0 1 2 3 4; do "$R" -P -B "$D/code/tools/wifinav_fc_scene.py" "$D" hard "$j" 5; done
"$R" -P -B "$D/code/tools/wifinav_fc_replay.py" "$D"
cpu "$D/code/tools/wifinav_fc_floor.py" "$D/floor" prep
"$R" -P -B "$D/code/tools/wifinav_fc_floor.py" "$D/floor" work > "$D/floor/w0.log"
"$R" -P -B "$D/code/tools/wifinav_fc_radio.py" "$D/floor"
"$R" -P -B "$D/code/tools/wifinav_fc_radio.py" "$D/floor" --deep
cpu "$D/code/tools/wifinav_fc_evaluate.py" "$D/floor"
```

多个 work 进程分别写 w0.log、w1.log 等独立收据，脚本按块加锁。取回后在仓库根目录执行

```bash
D=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08
PYTHONPATH=scripts python3 tools/wifinav_fc_jumps.py "$D/floor"
PYTHONPATH=scripts python3 tools/wifinav_fc_report.py "$D"
```

- 本地 `index.html`、`maps.png`、`routes08.png`、`result08.json`、`floor/result.json`、`floor/jumps.json` 及逐径分块均不入库。Chrome 离线测试切换 4 道题和 4 个图层，380 px 移动布局无横向溢出。183 个块的 SHA-256 均按独立日志复核。
- `floor/fields.npz` 的 SHA-256 为 `76927417d3a0a528e514114e269ff9b4cbb03e6acc96e9b9084fc10dab554f2f`。第 08 题 `clean08.npz` 的 SHA-256 为 `f876fa75f9be7aef5178179d6ebab0e469263a1ca06be921300a96329b320c0a`。服务器与本机一致。
- 本机 Python 3.9 不含 SciPy，运行 27 个不依赖它的测试。服务器按分支版本同步测试后使用 Sionna Python 3.11 完整跑过 58 项，含恢复与接收器测试。另验证旧 AP47 池写入保护和 13 点新旧复信道对照。`tests311.log` 对应 `python -m unittest test_wifinav_channel test_objectnav_receiver_v2 test_wifinav_radio_fast test_wifinav_body_radio test_wifinav_ray_union test_wifinav_repair test_wifinav_ap47 test_wifinav_ap47_repair test_wifinav_ap47_speed test_wifinav_ap47_speed_check test_wifinav_recovery test_wifinav_through test_wifinav_grid2`。

## 迁移边界

旧图只留聚合功率、路径数及补算诊断，无法恢复各径的系数、时延和入射方向。几何、起终点、最短路和候选坐标可以沿用。已确认单径且只取功率的点在相位旋转下不变，仍无法反推 CSI。若只复核旧路线，可限定在涉及的格点。若要正式发布相同算法下的新版结果，须按新版重建没有逐径缓存的多径和不确定场，复核 5 cm 候选排序、2 cm 最终场、回退选择及路线。不要把旧 453/805 当成新版结果。先跨场景核验含困难点的 AP，保留路径缓存和单独的输出版本。
