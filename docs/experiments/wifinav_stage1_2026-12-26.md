# 第一阶段无线信道仿真与验收

2026-12-26，代码 `33dbcec2c15526e419be0914737d2e80a40883d2`，服务器主树 `96bdaab`。944 题的 AP 配置、覆盖图和双重几何检查已经完成，轨迹信道已于 14:02:25 通过全量独立复验。详见[项目版千题合并终验](wifinav_supplement56_2026-12-26.md)。

## 原 944 题终验

GPU 0、1、2 分别完成 334、275、335 题。13:56:53 生成结束，独立复验耗时 331.251 秒，`final.json` 中 `summary.complete=true`、`verified=944`，无待处理任务或错误。509,145 条合格链路全部生成，470 条几何排除保持原掩码。穿透补算 6,714 条，单径 20,668 条，下调超过 20 dB 的有 93,753 条，上调超过 20 dB 的有 10,476 条。相对典型覆盖的平均绝对差由 12.11 降到 1.35 dB。复数 CSI 独立回算最大相对 L2 误差 3.02 × 10⁻⁸ 以内，同帧功率回算最大差 5.45 × 10⁻⁸ dB 以内。

全量复查两接收天线的互相关相位，功率对齐前后变化最大约 0.00003885°。固定已寻得的路径时，功率缩放能保持相位。换种子重新寻径的稳定性仍由下方先导对照说明。

## 输出范围

复用[最多 48 个候选位置的选址结果](wifinav_wide48_2026-12-26.md)。34 个场景、70 层共用 295 个已分配的楼层站位，144 题单 AP，800 题双 AP。9、15、21 dBm 各出现 816、579、349 次，合计 1,744 个题目与 AP 组合。同一题的 AP 固定。历史候选选择受旧改线目标影响，数据不代表随机布局或完整 1,000 题。后续业务评测还需独立布局对照。

- 典型覆盖采用 5.21 GHz 三维部分遮挡模型，192 条几何探针，2 cm 网格。每层保存每个已分配站位的独立增益、三维位置和网格掩码。7,113,643 个网格位置中 7,097,632 个通过地面支撑检查。每题在对应增益上加发射功率。双 AP 不做信号合并。
- 沿每题现有的几何最短路取三维等弧长区间的中点，区间长度不超过 2 cm，记录真实取样位置、弧长、切向与最近水平网格。AP 和接收机相对地面高度分别为 1.6 m 和 0.6 m。离最近格的最大水平距离 2.21 cm。该轨迹仅供比对，不能代表机器人实际行走时间、控制策略或未来最优路线。
- 轨迹上每台 AP 独立运行 Sionna RT 2.2.0。沿用[联合先导](wifinav_joint_2026-12-26.md)的质检后三维室内结构、材料、20 万发射样本、深度 12、种子 86、每批最多 16 个接收点。启用直达、反射、折射和绕射。无路径时单独尝试深度 32 的直线穿透，保留标记。未改变共享依赖。
- 每条链路保存频域复信道，采用 [AX210 试验配置](../../configs/wireless/go2_ax210_vht80_pilot.json)，80 MHz、2 接收天线、1 条空间流、242 个频点，天线间距 2.7 cm。实际发射电平取逐题配置。所有天线和频点乘同一个正实系数，使逐径能量和对齐典型覆盖，保留多径干涉及相对相位。由对齐后复信道的线性平均功率推算干净的同帧接收功率。该值允许偏离覆盖趋势。
- 本阶段不施加接入、漫游、丢包、重试、上下行时延或导航成败判据。几何异常、求解失败、单径、穿透补算、绝对功率修正超过 20 dB 均分别保留。20 dB 只用于标记两套模型差异，无法从中推断丢包。

## 几何质量与样本分母

按[既有三维质检](wifinav_geometry_mlp_2026-12-26.md)重查最近格与轨迹精确位置，要求地面高度上下 30 cm 内存在近水平支撑，单位法向竖直分量绝对值至少 0.7。186 个精确位置未通过的点均能命中更陡的面，证据不足以推断缺洞，保留原几何。最长连续精确位置异常约 8.0 cm。两项须同时通过才生成对应链路，坐标保留，不插补。

| 最近格和采样位置 | 轨迹点 | AP 与轨迹点组合 |
| --- | ---: | ---: |
| 全部 | 271,178 | 509,615 |
| 仅最近格异常 | 52 | 102 |
| 仅精确位置异常 | 62 | 123 |
| 两者均异常 | 124 | 245 |
| 两者均合格 | 270,940 | 509,145 |

97 题共 238 个点、470 条链路因几何掩码排除，847 题全程均通过。944 题都有可用坐标。10 道先导题的 2,220 个最短路位置、3,332 条未应用新掩码的链路与原输入逐值一致。

## 旋转与重新采样的对照

沿用先导中 10 题、20 条固定轨迹上的全部 7,205 条链路，复算 4 组求解。这里保留先导中的两条路径以控制变量，批量导出只取几何最短路。每一行均与原朝向种子 86 对比，统计天线间相位差的圆周绝对偏差，以及由 CSI 回算的对齐功率差。每组最终均有 7,205 条链路，四组均无需穿透补算的交集有 7,013 条。

| 操作 | 相位偏差中位 | 相位偏差 P95 | 超过 90° | 对齐功率差 P95 |
| --- | ---: | ---: | ---: | ---: |
| 场景、AP 和接收阵列转 90°，发射采样方向固定在世界坐标 | 5.54° | 102.79° | 520 | 4.12 dB |
| 同样旋转，同时旋转发射采样方向 | 0.0012° | 3.99° | 6 | 0.62 dB |
| 场景不动，种子从 86 改成 187 | 3.48° | 96.11° | 423 | 4.18 dB |

场景网格与收发端均真实转动并再次寻径。在专用进程里同步旋转发射方向后，有限的采样方向与墙面之间的关系保持一致。仅在配对试验中改变发射坐标系，原朝向批量仿真仍用原始种子和采样系。独立换种子的偏差仍大，不宜把单次相位当作稳定真值。固定已找到的路径，仅同步旋转到达角和阵列时，最大相位差约 2.30 × 10⁻¹¹ 度。原旋转试验的 520 个大相位差中有 445 个最强径不匹配。

先导原朝向的 1,569 条绝对修正超过 20 dB 的链路中，1,427 条向下调，142 条向上调。前者有 1,381 条仅非直线径的能量和就比覆盖模型高 20 dB 以上，后者有 97 条仅找到单径。未发现 AP 顺序错位，未裁剪修正或删除分歧。当前证据无法判断两套模型在这些点谁更接近实测。后续应保留独立种子、提高寻径预算的子集对照和同场实测。

## 运行中抽查

首个独立快照为两个场景、六层的 16 题。6,984 条中有 2 条几何排除，6,982 条全部生成并独立复核。穿透补算 389 条，仅单径 764 条，向下或向上修正超过 20 dB 分别为 1,030 和 295 条，各类标记存在交集。原始和对齐后相对覆盖趋势的平均绝对差为 13.01 和 1.47 dB。对齐直接使用了该趋势，此项仅衡量内部一致性。用绝对频率、逐径系数、天线间距和朝向独立重建对齐复信道，最大相对 L2 误差 2.92 × 10⁻⁸ 以内，同帧功率回算最大差 4.44 × 10⁻⁸ dB 以内。该快照受调度顺序影响，不能外推为全量结果。

[5 GHz 走行校准](wifinav_joint_real_2026-12-26.md)中的 3.93 dB 只适用于该场地的校准试验。[真实网卡核验](wifinav_joint_hw_2026-12-26.md)所用 2.412 GHz 记录不能替代目标 5.21 GHz 设备的同帧实测。实机阶段仍需联合记录逐包 RSSI、CSI、时间戳、已知发射配置和机器人位姿，按 AP 位置、功率及轨迹留出评测。

## 12 月 26 日三卡运行

13:23 停止旧 AP47 及其定时验收，记录见[旧队列状态](wifinav_ap47_val1000_2026-12-21.md)。13:24:20 在主队列仍运行时，空闲 GPU 1 通过 `bash "$X/tools/wifinav_stage1_join.sh" "$X"` 加入，辅助会话为 `wifi_stage1_aux_0JMY`。GPU 0、2 保持原进程，GPU 3 未动。三张卡共用相同的输入、信道参数和逐题锁，各自按不同顺序扫描任务，逐题回读通过才登记完成。脚本要求主队列已启动，检查 GPU 锁和显存占用，持有 `auxiliary.lock` 至辅助进程退出。主队列写出 `worker-end` 后不再接受新辅助进程，最终复验等待该锁释放再读取全部检查点。普通进度查询不等待辅助卡。未改仿真求解和验收判据，原验收脚本与校验清单备份在 `join1/`。

13:25:23 快照中 GPU 0、1、2 各有 57、11、67 条不重复的题目收据，累计 135 题、111,169 条有效链路，14 条几何排除，未解 0 条。取三卡加入后的首批 6 题、4,475 条合格链路独立回放，文件哈希和计数均一致，对齐复信道的最大相对 L2 误差小于 2.90 × 10⁻⁸，功率最大回算差小于 4.73 × 10⁻⁸ dB。记录在 `logs/join-sample.json`。仅为抽查，最终以 `final.json` 的全量复验为准。

## 运行与复验

服务器根目录为 `~/WiFiNav`。在独立目录下运行，无需写入服务器主树。原始网格、逐题数据和复信道均保留在 Git 忽略的目录内。

```bash
X=runtime/diagnostics/wifinav_stage1_20261226.0JMYED8s
Q=runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F
C=runtime/diagnostics/wifinav_physical_graph_20261226.jKTvWKRH
W=runtime/diagnostics/wifinav_wide48_20261226.XKffDfaO
J=runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP
O=runtime/diagnostics/wifinav_route944_20261226.gOYOUqdX
F=runtime/diagnostics/wifinav_physical_fields_20261226.uCMdKbzz
H=/opt/anaconda3/envs/habitat0.3.0/bin/python
P=runtime/envs/sionna_rt_2_2_0_py311/bin/python
export PYTHONPATH="$X/tools:$J/tools:$J/scripts:$W/code:$O:$C:$F:$Q/deploy/tools:$Q/deploy/scripts:$Q:tools:scripts:src"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6
# Only for a fresh output directory with the same code and immutable sources.
nice -n 12 "$H" -B "$X/tools/wifinav_stage1_assets.py" "$Q" "$C" "$W" "$X/assets" --workers 6
nice -n 12 "$P" -B "$X/tools/wifinav_stage1_support.py" "$Q" "$X/assets" "$X/support.npz"
# Start or resume the queue. The queue lock prevents overlapping controllers.
bash "$X/tools/wifinav_stage1_run.sh" "$X"
```

现有任务已经在 tmux 会话 `wifi_stage1_0JMY` 中启动。启动器检查项目 GPU 锁及占用，起初使用空闲的 0、2 号卡，随后通过独立入口加入 1 号卡。每题独立加锁、写临时文件、原子改名、回读后才保存检查点。若运行中出现 `$X/PAUSE`，在题目边界退出，未完成批次不能验收。

```bash
# Check progress. Use the same Python paths as the run script.
(cd "$X" && sha256sum -c source.sha256)
"$P" -B -P "$X/tools/wifinav_stage1_verify.py" "$X"
"$P" -B -P "$X/tools/wifinav_stage1_verify.py" "$X" --replay-done
# Automatically executed after the GPU workers exit.
"$P" -B -P "$X/tools/wifinav_stage1_verify.py" "$X" --final
"$P" "$X/tools/wifinav_stage1_read.py" "$X/packets/p53SfW6mjZe.L1_27.npz" --index 0
```

- `assets/manifest.json` 列出逐题输入与对应楼层的独立信号图，`support.npz` 以任务 ID 索引实际接收点支撑。输入与支撑分别固定为 SHA256 `ac546fc59cee4c37fd573d233953c2aa199ac82370e29ca9732c58028097a6a3`、`153455d461ebe13a00c6fbdf64983e82154590accbe9637151b17b7c6bbd6a06`。
- `taps` 按 AP 优先存储逐径系数、时延、到达角。第 j 台 AP、第 i 个位置对应偏移表第 jN+i 项。`packets` 的 `csi` 和 `raw_csi` 轴为位置、AP、接收链、空间流、频点，`trend` 和 `aligned_dbm` 分别为典型覆盖与同帧功率。`geometry_valid` 和 `valid` 分开标记位置和链路。几何不通过时覆盖、功率和 CSI 均留空。通过几何检查而未求得路径时可以保留典型覆盖。读入时另查 `through`、`single_path` 和 `large_correction`。
- `checks` 保存逐题文件哈希与计数。普通进度命令只盘点检查点。加 `--replay-done` 后独立复算已有检查点并写入 `snapshot.json`。`--final` 逐项验证楼层、网格、源文件、相位和功率，写入 `final.json`。只在 `summary.complete=true`、944 题独立复算无错、509,145 条合格链路全部有信道且 470 条几何排除一致时通过工程验收。若有缺失则保留失败清单。
- 旋转对照使用 `tools/wifinav_stage1_launch.py` 配合 `--rotate`，入参同先导主追踪器。穿透补算沿用 `tools/wifinav_joint_trace.py --rotate --repair`。另一次在原方向用 `--seed 187`，主追踪和补算都相应设置。日志 `logs/turn{0,2}.log` 记录同步转向的候选生成调用 450 和 468 次。两组结果分别存于 `turnfixed`、`seedfixed`。
- 本机 `runtime/reports/wifinav_stage1_20261226/` 保存先导诊断、首份独立快照和三题样例，`example/sample.json` 为双 AP 单点可读结果。运行 `PYTHONPATH=tools:scripts:src python3 -B tools/wifinav_stage1_compare.py` 与 `python3 -B tools/wifinav_stage1_diagnose.py` 复算两份诊断。测试命令为 `PYTHONPATH=tools:scripts:src:tests python3 -B -m unittest discover -s tests -p 'test_wifinav_stage1*.py'`。需 NumPy、SciPy 及现有项目依赖。
