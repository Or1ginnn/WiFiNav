# 三维场景质检、多 AP 覆盖与实测 MLP 对照

2026-12-26，代码 `3f156252fd0bcc294ea963962df51855556c390a`。本轮建立独立的仿真实验清单，保留正式 AP47、原始网格和全部任务。报告入口为本机 `runtime/reports/wifinav_geometry_20261226/index.html`，可选择实测路线、AP 位置和每台功率。

**当前判断**　继续用三维部分遮挡计算覆盖趋势。把多 AP 作为位置、功率和切换的泛化测试。MLP 在 5 GHz 走行中降低了两项路线误差，但未改善选路，暂不用于生成正式标签。真实走行、屏蔽室和 HM3D 分别提供三类证据，尚无具备同房间精确三维模型、多个已知 AP 位置和功率的 5 GHz 走行真值。

## 1. 对实际信号的预测

### 5 GHz 实走

沿用 [UVic 实测文件](https://huggingface.co/datasets/Brosnan/WIFI_RSSI_Indoor_Positioning_Dataset/tree/48e546938ba5143a4af5c62ac868fa4d357b557b)及[前次空间留出与配对规则](wifinav_ap_transfer_2026-12-26.md)。训练侧排除两台接收设备上目标发射端的所有记录，其他四个发射端的参考测量用于拟合传播项和残差网络。两种方法都剔除距所有测试路线 25 cm 以内的参考点，借助独立调查表估计目标 AP 位置，每台接收设备再用相同六点校准信号电平和局部偏差。坐标估计本身用了 95 至 111 个参考位置。功率未知。这是有现场校准的 2D 预测实验。

| 同一批测试 | 传播模型加转角和局部校准 | 再加残差 MLP |
|---|---:|---:|
| 1,380 条有效读数的平均绝对误差 | 3.934 dB | 4.057 dB |
| 25 个走行组合的最长弱段误差 | 1.202 m | 1.062 m |
| 超过 2 m 的命中，误报 | 17/18，2/7 | 17/18，2/7 |
| 弱段按交并比至少 50% 匹配 | 29/33 | 29/33 |
| 两路平均信号差的误差 | 2.332 dB | 2.217 dB |
| 选路与实测一致 | 62/66 | 62/66 |
| 实测必须绕行的案例命中 | 0/1 | 0/1 |

连续弱段按相邻点均低于 −75 dBm 且间隔不超过 75 cm 累计。69 个路径对来自同一条环路，3 对实测无法判定。网络只改善 5 个发射端中 1 个的逐点误差。Nexus4_Test1 上 Localization1-5G 的最长连续弱段实测 4.080 m，原模型估 1.914 m，加网络后估 0 m。另一条唯一需要绕行的样例，绕行弧实测 1.482 m，两版均估 2.015 m，超过 2 m 门槛。关闭局部修正后两版均判对该例，逐点误差分别升至 4.72 和 4.87 dB。不能用单例决定校准方式。

### 多位置和多功率实测

[CampusRSSI High-Obs](https://github.com/jinyi-yoon/CampusRSSI/tree/ebec1ee0c5662d95f37d073101cedbd82b57f568) 是 2.4 GHz 办公室实测，10 台 AP 轮流整台留出，完全不用测试 AP 的现场读数。测试使用与[此前办公室对照](wifinav_coverage_2026-12-25.md)一致的 6,509 个非校准 AP 与位置组合，测试 AP 的校准点也没有加入训练。发射功率未公布。办公室几何来自近似平面图。

[R2Lab 设施](https://r2lab.inria.fr/overview.md)有真实无线设备，房间做过屏蔽和吸波处理。[18 份 RSSI 记录](https://github.com/parmentelat/r2lab-demos/tree/927f6619a8bc49a43fdf18950b187d599391362e/radiomap/datasample2)覆盖 37 个发射位置、5/9/14 dBm 标称功率、2.4 GHz 信道 1/11 和三种天线掩码。三个空间区交叉留出一档功率，共九折。训练的发送和接收端都在留出区外，且其余两档都有测量。评估 23,666 条有效有向记录，排除 310 条未收到的记录。功率档尚无实际辐射功率标定。

| 实测数据 | 方法 | MAE | 弱点命中 | 误报数 |
|---|---|---:|---:|---:|
| 办公室 | 几何与遮挡线性拟合 | 4.540 dB | 80/503 | 8 |
| 办公室 | 同样输入的 MLP | 4.669 dB | 117/503 | 27 |
| 办公室 | 坐标及距离 MLP | 4.981 dB | 213/503 | 100 |
| 办公室 | 坐标、距离及遮挡 MLP | 4.508 dB | 249/503 | 145 |
| R2Lab | 转角与标称功率 | 5.632 dB | 159/1,224 | 356 |
| R2Lab | 转角与训练链路拟合功率斜率 | 5.406 dB | 73/1,224 | 120 |
| R2Lab | 直接 MLP | 5.556 dB | 84/1,224 | 165 |
| R2Lab | 传播基线加残差 MLP | 5.594 dB | 97/1,224 | 192 |
| R2Lab | 直接 MLP 加绝对坐标 | 7.417 dB | 317/1,224 | 1,377 |
| R2Lab | 残差 MLP 加绝对坐标 | 7.580 dB | 349/1,224 | 1,555 |
| R2Lab | 标称功率只在网络外相加 | 5.737 dB | 260/1,224 | 683 |

所有网络列统一将三个独立种子的 dBm 预测取均值再评分。办公室坐标、距离及遮挡网络的单模型 MAE 平均 4.652 dB，集成 4.508 dB。按整台 AP 重采样 4,000 次，集成相对基线的误差差值 95% 描述区间为 [−0.528, +0.470] dB。R2Lab 直接与残差网络的单模型平均为 5.825 和 5.774 dB。按 5/9/14 dBm 分开，拟合斜率基线为 5.156/5.546/5.515 dB，直接网络为 5.321/5.684/5.661 dB。弱点统计使用相同的 −75 dBm 门槛，不能把低平均误差当成可靠弱区识别。

办公室网络为 32、16 两层 ReLU、32 轮、学习率 0.003，种子 17/29/43。R2Lab 和 UVic 用 32 单元 ReLU 隐层、50 轮、学习率 0.004，种子 11/29/47。均为 Adam、批量 256、均方误差，归一化只用训练数据。UVic 预测几何模型剩余误差。R2Lab 按距离、遮挡、转角、无线配置和功率直接预测或拟合残差。不同数据集的模型分别训练，未将实验室参数移植到住宅。

## 2. 哪些三维场景可以进入本轮仿真

读取 AP47 已冻结的 11 批清单，校验 screen、fine、输入网格、原始 basis、semantic、标注和导航网格快照的哈希。对 36 栋建筑、75 层的 7,405,555 个 2 cm 网格点检查原始近水平表面。地面上下各 30 cm 查找法向竖直分量绝对值至少 0.7 的三角面，包含地毯和台阶。检查 AP 脚下的支撑面和天线沿三轴各 5 cm 内的结构冲突。最短路按不超过 2 cm 的间隔采样。连续 36 cm 无支撑、指派 AP 不合格或直达线穿过待核墙面时隔离对应任务。36 cm 是本轮诊断规则，未按真实机器人重新标定。

- 34 栋的视觉和语义几何逐面一致。XB4GS9ShBRE 和 h1zeeAwLh9Z 的面数和坐标不一致。按三角面无序顶点核对后，语义独有的墙门窗分别为 170、351 面。来源不唯一，本轮保守隔离这两栋的 5 层、56 题。没有删除原始文件。隔离属于质量筛选，不能断言 56 题的信号都错。
- 两栋的 11 个冻结位置到全层格点共 782,054 条直达线，以及到参考路线的 40,091 组连线共 7,697,472 条偏移探针，均未穿过差异三角面。未覆盖其他位置的射线、所有格点偏移和反射路径。两份扫描相同也可能共同缺少整面墙。
- 其余 70 层单独排除 16,011 个支撑存疑的格点，连同整栋隔离的 291,912 个格点，最终可用 7,097,632 个。3,450 个待查位置包含 75 个原位和 3,375 个备选，隔离建筑涉及 170 个位置，另有 7 个未选备选位置缺乏支撑，保留 3,273 个。此轮未新增路线级排除。格点掩码面向数值监督，路线实验按连续路径单独取样。
- 对未标黑面，仅在闭合边界由同一墙实例完整包围、有至少三个邻面、共面残差不超过 1 cm、方向一致、近竖直、跨度不超过 10 cm 且面积不超过 0.005 m² 时补标。小三角洞还需方向和外圈条件、平面误差不超过 2 mm、跨度不超过 5 cm、面积不超过 0.0008 m²。正常门窗、复杂开口和跨实例区域保留。10 栋共补标 12 面，总面积 0.002992 m²。没有符合条件的新补洞面。另有 41 个待核面未补。未尝试猜测缺失的大墙。
- 每栋补标独立存入 NPZ，按源网格和标注摘要验证后追加到仿真结构。836,727 个发射点与路线位置组合中，49 个变化超过 0.01 dB，最大 0.083 dB。11 条路线发生数值变化，59,472 次超限判断均未改变。这个结果仅约束本次修复的影响。

## 3. 多位置、多功率和多台同时开启

每层保留原 AP 位置 A，再从通过检查的候选中取距 A 最远的 B，以距 A、B 的最小水平距离最大选择 C。只用几何选位，未用本轮信号或任务结果挑点。每台独立取关闭、9、15 或 21 dBm 有效发射功率，去除全关得到 63 组。仿真按 5.21 GHz、AP 1.6 m、接收机 0.6 m、192 个三维部分遮挡探针和既有 12 cm 墙体参数计算每条链路增益。功率变化按 dB 平移，未把实验室的硬件响应当作真实住宅发射功率。

沿几何最短路在每个不超过 2 cm 的小段中点取样。第一段选择最强 AP，另一台至少强 3 dB 时切换，每步只接一台。没有叠加各 AP 的 dBm，未模拟同频干扰、扫描时延和切换掉线。低于 −75 dBm 计弱信号，沿用 5 cm 空间恢复规则，最长连续弱段超过 2 m 计超限。

| 每台开启时的功率 | 单 AP，三个位置 | 双 AP，三种两两组合 | 三 AP |
|---|---:|---:|---:|
| 9 dBm | 1,090/2,832 · 38.49% | 419/2,832 · 14.80% | 29/944 · 3.07% |
| 15 dBm | 930/2,832 · 32.84% | 286/2,832 · 10.10% | 12/944 · 1.27% |
| 21 dBm | 685/2,832 · 24.19% | 134/2,832 · 4.73% | 5/944 · 0.53% |
| 全部等权，含混合档 | 2,705/8,496 · 31.84% | 2,434/25,488 · 9.55% | 345/25,488 · 1.35% |

三档同功率时，单、双 AP 每条路线各重放三次。15 dBm 单开 A、B、C 分别为 227、365、338 条超限。相同 944 条最短路线共 59,472 次配置重放。该比例描述最短路遇到的弱区，与重新求解的有效改线率分开统计。

另在 bCPU9suPUw9.L1 的 29,262 点整图上复算 AP 42/46/20 的 63 组。逐格选最强后，所有格点均不弱的布局分别为单 AP 3/9、双 AP 22/27、三 AP 27/27。按 3 dB 滞回重放 4 对原路线，两路平均 RSSI 差的绝对值均值分别为 0.506、0.208、0.173 dB。该小样本沿用已有路线。下一轮按单 AP、双 AP、三 AP 分层，保持相同起终点与最短路，重新求解通信约束路径，单独报告绕行收益和无解比例。

## 4. 复算

服务器基础仓库 `96bdaab`，新工具按 `3f15625` 放在独立运行目录。产物位于 `~/WiFiNav/runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F`。每场景 JSON 和补标 NPZ、逐层链路 `sweep/*.npz`、网格掩码 `valid_cells.npz` 和带路线坐标的 `input.json` 均仅在服务器。下列命令适用于含本次工具的检出，使用原服务器已有数据和运行目录。

```bash
export PYTHONPATH=tools:scripts:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=""
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
P=runtime/envs/sionna_rt_2_2_0_py311/bin/python
Q=$(mktemp -d runtime/diagnostics/scene-quality.XXXXXXXX)
"$P" -B tools/wifinav_scene_quality.py prepare "$Q" > "$Q/scenes"
nice -n 12 xargs -P 4 -n 1 "$P" -B tools/wifinav_scene_quality.py run "$Q" --scene < "$Q/scenes"
"$P" -B tools/wifinav_scene_quality.py summarize "$Q"
"$P" -B tools/wifinav_quality_mask.py "$Q"
"$P" -B tools/wifinav_mesh_discrepancy.py "$Q" > "$Q/probes.json"
nice -n 18 xargs -P 4 -n 1 "$P" -B tools/wifinav_scene_sweep.py "$Q" --scene < "$Q/scenes"
"$P" -B tools/wifinav_scene_sweep.py "$Q"
"$P" -B tools/wifinav_quality_mask.py "$Q" --verify-replay
```

`quality.json` 记录可用站点、任务、排除原因及补标摘要。使用 `wifinav_quality_mask.valid_cells(root,key,grid)` 读取与同一网格哈希绑定的监督掩码。给 `tools/wifinav_screen_probes.py` 增加 `--quality-dir "$Q"` 可在新目录加载墙面修正。该开关只修改结构面，格点监督掩码单独读取。

本机 CPU 用 Python 3.12、NumPy 2.3.5、Shapely 2.2.0 和 openpyxl。继承上轮 [UVic 与 R2Lab 输入](wifinav_ap_transfer_2026-12-26.md)、[办公室输入](wifinav_coverage_2026-12-25.md)及[整图探针](wifinav_ap_power_cross_2026-12-25.md)。将服务器的 `quality.json`、`valid_cells.json`、`sweep.json` 和 `repair_effect.json` 汇总复制到本机 `$M/survey/`，不复制网格、路线和场景。

```bash
export PYTHONPATH=tools:scripts:src:tests OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
D=runtime/reports/wifinav_ap_transfer_20261226
M=runtime/reports/wifinav_geometry_20261226
U="$D/uvic_source"
B=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/coverage
python3 -B tools/wifinav_campus_mlp.py "$B/campus-view.json" "$M/campus_ensemble"
python3 -B tools/wifinav_r2lab_mlp.py "$D/source" "$M/mlp" --previous "$D/r2lab/links.csv"
python3 -B tools/wifinav_5g_walk_mlp.py "$U" "$U/Nexus4_Data/UpdatedDatabase_24Jan2018_Full.xlsx" "$M/walk" --previous "$D/uvic"
python3 -B tools/wifinav_multi_ap_field.py "$B/ap_power_cross_validation" "$B/../floor" "$M/multi/sweep" --aps 42 46 20 --sweep 9 15 21
python3 -B tools/wifinav_geometry_report.py "$M"
python3 -B -m unittest test_wifinav_{scene_quality,multi_ap_field,campus_mlp,r2lab_mlp,5g_walk_mlp,wall_repair,ax210,coverage,coverage_checks,rotation,crossed_transfer,5g_spatial_transfer}
```

独立工作树复算 72 份输出。9 份 JSON 或 CSV 逐字节一致，63 份 NPZ 的全部数组一致。65 项测试通过。交互报告检查 25 个实测选项、63 个布局和 3 个等功率选项。摘要 SHA-256 前 16 位为 `survey/quality.json 36dcbf6e0e70bf35`、`survey/sweep.json ca7e12ddd9c357b9`、`survey/valid_cells.json f19ae4f96e0b6a0c`、`walk/summary.json 83d1a7e2cb321778`、`mlp/summary.json 3137879617c0c775` 和 `campus_ensemble/summary.json bd0fc6b08a1454b6`。
