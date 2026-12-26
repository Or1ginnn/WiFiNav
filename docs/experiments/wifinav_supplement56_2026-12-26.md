# WiFiNav 项目版 1,000 题验证集

2026-12-26。原清单、官方 Train 和原 Val 文件均不变。本版基于服务器主树 `96bdaab`、[第一阶段无线信道](wifinav_stage1_2026-12-26.md)及工具基线 `0c1d38c`。补题工具版本 `1b966c6`，部署脚本逐文件摘要保存在 `$Y/source.sha256`。

## 2026-12-26 14:18 合并终验通过

正式入口为 `$Y/combined_final.json`，`csi_verified=true`。原 944 与补充 56 两组 `final.json` 均为 `summary.complete=true`，独立复算合计 1,000 题，逐题收据、输入、逐径与复信道文件的哈希均通过，零未决。项目版的新增题取自 Train，两组结果分报。

| 范围 | 独立复验 | 合格链路 | 几何排除 | 穿透补算 | 单径 | 修正幅度 >20 dB | 大幅修正占合格链路 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 原 Val | 944 / 944 | 509,145 | 470 | 6,714 | 20,668 | 104,229 | 20.47% |
| Train 留出 | 56 / 56 | 25,520 | 9 | 187 | 477 | 4,220 | 16.54% |
| 项目版 | 1,000 / 1,000 | 534,665 | 479 | 6,901 | 21,145 | 108,449 | 20.28% |

穿透补算表示首轮未找到路径后用穿透求解器补齐。上表中的三种标记可以重叠。功率修正超过 20 dB 的链路中，97,756 条向下调、10,693 条向上调，4,810 条也经历穿透补算，9,446 条仅有一条路径。原 944 题中有 858 题、补充 56 题中有 45 题至少出现一条大幅修正。保留原始和对齐后的信道及修正量。后续应优先对这些位置做同频实测与寻径稳定性检查。

| 范围 | 同帧功率最大回算差 | 对齐 CSI 重建最大相对 L2 | 功率对齐前后天线间相位差的最大变化 | 相对覆盖趋势的平均绝对差，原始 → 对齐 |
|---|---:|---:|---:|---:|
| 原 Val | 5.444 × 10⁻⁸ dB | 3.016 × 10⁻⁸ | 0.00003885° | 12.11 → 1.35 dB |
| Train 留出 | 5.147 × 10⁻⁸ dB | 2.988 × 10⁻⁸ | 0.00000982° | 9.74 → 1.41 dB |
| 项目版 | 5.444 × 10⁻⁸ dB | 3.016 × 10⁻⁸ | 0.00003885° | 12.00 → 1.35 dB |

按每条合格链路分别对 242 个频点的 RX1 与 RX0 复互相关求和，比较功率对齐前后的圆周相位差。534,665 条均有定义，绝对变化 P95 为 2.48 × 10⁻⁷ 度。覆盖趋势本身参与功率缩放，1.35 dB 只衡量内部一致性。相位结果仅证明固定路径的缩放保持相对相位。独立换种子的 [10 题先导](wifinav_stage1_2026-12-26.md) 相位偏差 P95 为 96.11°，同设备实测精度和寻径稳定性仍待验证。

合并程序来自 `1b966c6`，原队列三卡协调版本 `0c1d38c`。原批次 14:02:25 验收完成，补充批次 14:08:52 验收完成。14:18:29 合并，随后用 CPU 独立核查全部天线间相位。以下命令在服务器项目根目录执行，目录别名见下文。

```bash
"$H" -B "$Y/tools/wifinav_supp_merge.py" "$X" "$Y" --final
nice -n 12 "$H" -B "$Y/tools/wifinav_stage1_alignment.py" "$Y/combined_final.json" 7533176fae6b5bdc9b2710f3cc913a96e96f100d40792e7a9da908852f247392
```

| 服务器文件 | SHA-256 |
|---|---|
| `$X/final.json` | `e98131ebce650d6d36dacfcffb3e9f098eb9231693dc60f176a957005cede823` |
| `$Y/final.json` | `f5d184727bdb6f4d820f11856be8550c93a2a463f99067313314c6e31be08508` |
| `$Y/combined_final.json` | `7533176fae6b5bdc9b2710f3cc913a96e96f100d40792e7a9da908852f247392` |
| `$Y/tools/wifinav_stage1_alignment.py` | `b484cc3bdca5de2883f2d1465b2478f4788b041d26ee2696a8d53b1a8334a32c` |

两个 `final.json` 的本机副本均与服务器哈希一致。补题本机摘要目录含 `merge-final.log` 和 `alignment-final.json`。新增相位检查后，两份工作树各通过 31 项第一阶段测试和 19 项补题测试。

## 数据集口径

原项目 Val 中 `XB4GS9ShBRE` 与 `h1zeeAwLh9Z` 各 28 题因几何不一致继续隔离，证据见[场景质检记录](wifinav_geometry_mlp_2026-12-26.md)。原 944 题的位置、功率、轨迹、掩码及信道均不变。将项目 Train 中两栋楼整栋留出，各取 28 题。新评测集的 5.6% 来自 Train，正式报告分别列出原 Val 944、补充 56 和合并 1,000 的指标。合并数字不能标为官方 Val 成绩。

| 范围 | 楼栋 | 楼层 | 任务 | 单 AP | 双 AP | 2 cm 轨迹点 | 总链路 | 几何排除 | 合格链路 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 原 Val 核心 | 34 | 70 | 944 | 144 | 800 | 271,178 | 509,615 | 470 | 509,145 |
| Train 留出 | 2 | 5 | 56 | 9 | 47 | 14,257 | 25,529 | 9 | 25,520 |
| 合计 | 36 | 75 | 1,000 | 153 | 847 | 285,435 | 535,144 | 479 | 534,665 |

这里的合格链路表示轨迹点及其最近格点均具备有效地面支撑。每个 AP 在每个采样位置计一条链路。两批均已完成几何、独立增益图、发射功率和轨迹索引，CSI 也已完成独立复算和合并验收。合计覆盖 320 个楼层站位、7,674,644 个网格位置，其中 7,658,018 个几何合格。9、15、21 dBm 分别分配 864、613、370 次。

## 选题与训练隔离

1. 从 `package03/train.jsonl` 的训练分区选楼，排除原有无线监督隔离楼、早期先导楼和混合试验楼。剩下的候选中优先保留 68 题、早期轨迹采集 4 题、每层至少 5 题的楼。按层数与被隔离楼对应，再按建筑编号排序选取。建筑编号固定为 `3CBBjsNkhqW`（两层 16、12 题）和 `GGBvSFddQgs`（三层 5、9、14 题）。这一步先于覆盖图计算。
2. 每栋原有 68 题，排除早期 Train500 已采任务、抽检清单和 20 题路线复核清单中的任务。以来源分区、建筑和原始文件行号定位任务，核对目标类别、起点、朝向和 episode_id。episode_id 单独使用可能重复。官方起点与补题轨迹首点水平坐标最大差小于 1 mm，垂直吸附差最大约 1.34 cm。
3. 在两栋楼之间分配类别名额，限制各补 28 题。保持原六类总数，优先保留每栋的类别分布，同类间按源数据的测地距离做最小绝对差配对。三层楼缺电视类，由两层楼补足。补题为椅子 9、床 9、绿植 9、电视 9、沙发 10、马桶 10。合计对应 195、165、152、135、187、166 题。原被隔离题平均 4.99 m，补题平均 5.09 m，逐对平均绝对距离差 0.88 m。配对只匹配类别和距离，不保证户型、难度或无线环境等价。
4. 新版训练清单移出两栋楼的全部 136 题。其余 80 题保留在 `unused_reserved.jsonl`，禁止回流训练。7,500 道训练任务剩 7,364 道，进一步去除 `xAHnY3QzFUN` 的 68 道无线监督隔离题后为 7,296 道。原 calibration 1,000 和 held 1,500 保留，四组楼栋交集均为空。旧训练清单实测触发检查拒绝，见 `logs/blocked-old.log`。
5. 两栋楼各有 4 道题曾参与早期轨迹采集，均与选出的 56 题不同。早期 500 题仅剩 492 题可供新训练，见 `pilot_clean.jsonl`。该表按建筑过滤，不能使曾使用旧数据的权重自动获得场景独立性。复用旧模型时须核实训练履历，无法核实时单报原 Val 核心结果。

## 几何与无线资产

在 5 个楼层的 NavMesh 上按 2 cm 采样。原池 944 个位置中，65 个距离原位不足 1.3 m，4 个缺少上方交点，余 875 个位置。两栋均没有补墙。GGBvSFddQgs 的一处歧义面与 641,594 条同层候选到采样点的直达连线没有相交。该检查不能排除其他多径影响。561,001 个格点中排除 615 个。56 题均有合格位置，其中两题共 6 个采样点不满足双重支撑检查，9 条链路按掩码排除。

补题时不根据 RSSI 或绕路效果挑选任务。复用原 944 的单、双 AP 比例与功率组合分布，种子 20261226。每层从合格池取最多 48 个分散候选，共 240 个。每层采用一套单 AP 和两套双 AP 配置，共 25 个站位，在计算增益之前写入 `rssi-plan.json` 和 `assign.json`。原 944 的布局沿用历史选址，补题布局按空间分散和功率名额分配。两组布局策略有差异，应分组报告，不能将合并结果解释为一次统一的选址优化。

按 5.21 GHz、192 条几何探针、发射高度 1.6 m、接收高度 0.6 m 生成每站位的覆盖增益。800 个抽样值复算最大差 2.84 × 10⁻¹⁴ dB。Embree 普通模式另行复算全部 2,805,005 个增益，逐值一致。证据见 `logs/rssi-crosscheck.log`。这是实现一致性检查，真实环境误差仍须同频同设备数据。沿原生几何最短路按三维弧长取间隔不超过 2 cm 的中点，保留每台 AP 的信道和同帧功率。第一阶段不判断上下行、切换、丢包和导航成功。

## 服务器入口与验收

```bash
cd ~/WiFiNav
X=runtime/diagnostics/wifinav_stage1_20261226.0JMYED8s
Y=runtime/diagnostics/wifinav_supplement56_20261226.aZiHhBgI
T=runtime/diagnostics/wifinav_v2_train10000_20261212
B=runtime/diagnostics/wifinav_train500_20261214
S=runtime/diagnostics/wifinav_ap47_val1000_20261221_run01
H=/opt/anaconda3/envs/habitat0.3.0/bin/python
P=runtime/envs/sionna_rt_2_2_0_py311/bin/python
(cd "$X" && sha256sum --quiet -c source.sha256)
(cd "$Y" && sha256sum --quiet -c source.sha256)
"$H" -B "$Y/tools/wifinav_supp_select.py" "$T" "$B" "$S" "$X" "$Y"
"$H" -B "$Y/tools/wifinav_supp_merge.py" "$X" "$Y" --audit-train "$Y/train_supervised.jsonl"
bash "$Y/tools/wifinav_supp_run.sh" "$Y" status
```

- 评测清单为 `$Y/val1000.jsonl`，前 944 行来源 `val`，后 56 行来源 `train`。字段 `source_split` 只指定原始数据位置。任务的评测身份由清单决定。被隔离的原 56 题见 `isolated_val.jsonl`。输入和输出哈希见 `split_index.json`。如有新训练计划，用 `--audit-train` 传入带 scene 和 row 的待检 JSONL，检查不通过即停止该训练。
- `combined.json` 的 `sources[source_split].root` 指向对应服务器目录。接上 `assets/` 和 `tasks[i].radio.file` 可读逐题输入，接上 `assets/` 和 `floors[floor].file` 可读该层逐 AP 图。无需复制原 944 题。该索引标记 `csi_verified=false`，完成后的信道入口为 `combined_final.json`。
- 13:36:05 启动 `wifi_supp56_aZiH`。原 `wifi_stage1_0JMY` 和 `wifi_stage1_aux_0JMY` 释放队列锁后，依次检查项目 GPU 1、0、2，只用其中一张空闲卡。日志在 `$Y/logs/queue.log`。正常结束按任务回读逐径文件和 CSI，从绝对频率独立回算复信道与功率。发生中断时确认无其他补题控制器，可用 `bash "$Y/tools/wifinav_supp_run.sh" "$Y" run` 续算。
- 两个目录的 `final.json` 均独立验收通过后，执行 `"$H" -B "$Y/tools/wifinav_supp_merge.py" "$X" "$Y" --final`。检查两份完整复算、每题检查点、逐径和复信道文件哈希、534,665 条合格、479 条排除和零未决后才会写出合并终验索引。两批定时检查均已完成。

### 重建补充输入

使用与[原批次](wifinav_stage1_2026-12-26.md)相同的运行环境，在新目录部署同版脚本后先运行选题命令，再执行下列步骤。现有目录只读核验。新目录重建会改变记录了输出路径的文件摘要，需独立冻结后核对新版本，合并工具的 `FREEZE` 绑定本批次。

```bash
Q=runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F
W=runtime/diagnostics/wifinav_wide48_20261226.XKffDfaO
J=runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP
O=runtime/diagnostics/wifinav_route944_20261226.gOYOUqdX
C=runtime/diagnostics/wifinav_physical_graph_20261226.jKTvWKRH
F=runtime/diagnostics/wifinav_physical_fields_20261226.uCMdKbzz
export PYTHONPATH="$Y/tools:$X/tools:$X/scripts:$J/tools:$J/scripts:$W/code:$O:$C:$F:$Q/deploy/tools:$Q/deploy/scripts:$Q:$S/code:tools:scripts:src"
export CUDA_VISIBLE_DEVICES="" WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6
"$H" -B "$Y/tools/wifinav_supp_geo.py" grid "$T" "$Y" 3CBBjsNkhqW.L{1,2} GGBvSFddQgs.L{1,2,3}
"$P" -B "$Y/tools/wifinav_supp_geo.py" audit "$Y"
nice -n 14 "$P" -B -u "$Y/tools/wifinav_supp_rssi.py" "$Y" "$X/assets/manifest.json" --workers 16
"$P" -B -P "$Y/tools/wifinav_supp_assets.py" "$Y" 65cbae8ae105139a55d6fec6b6daa23fd999f3c06a55859092d7f1774825a647
bash "$Y/tools/wifinav_supp_run.sh" "$Y" freeze
```

### 终验前的独立抽查

13:40 的原队列快照累计 458 道完成生成并写入检查点，305,904 条合格链路、194 条几何排除、0 条未决。当时全量独立复算尚未完成，补充批次等待原队列释放。在两栋补充楼各抽一题，分别采用单 AP 和双 AP，使用 CPU 的 LLVM 后端、同一组发射参数与独立复算代码做链路检查，结果只用于诊断，不计入 GPU 终验进度。服务器脚本和日志为 `$Y/logs/cpu-smoke.py`、`$Y/logs/cpu-smoke.log`。

| CPU 抽查任务 | 合格 / 总链路 | 单径 | 穿透补算 | 修正幅度 > 20 dB | 未决 | 最大功率回算差 |
|---|---:|---:|---:|---:|---:|---:|
| 3CBBjsNkhqW.L2:5850 | 150 / 150 | 75 | 18 | 63 | 0 | 2.92 × 10⁻⁸ dB |
| GGBvSFddQgs.L3:38448 | 178 / 178 | 0 | 0 | 0 | 0 | 2.20 × 10⁻⁸ dB |

328 条链路的复数 CSI 独立重建最大相对 L2 误差低于 3 × 10⁻⁸。首题有 42% 的链路需要超过 20 dB 的修正，这表示原始射线传播增益与覆盖模型在该路段差距较大。保留原始值、修正量和警示位。两题不能用来推断总体的实测误差。

### 已冻结摘要

| 文件 | SHA-256 |
|---|---|
| selection.json | `65cbae8ae105139a55d6fec6b6daa23fd999f3c06a55859092d7f1774825a647` |
| val1000.jsonl | `ebcc30e513c4a1822e1768ce3fceb3a1aff56d0fd741d1cfc6728ed36e60abdf` |
| split_index.json | `1727106aa6101a91facba84f96d2202516e814b40081d72a87ea520935aca72d` |
| assets/manifest.json | `d0252a6ee15facde6b65491f33bd65dbf13f5b9c50e19a6907f4c7ec38aae0d8` |
| csi_freeze.json | `94084d2d849715018afa7f445162821a31ac494c734ec1a6a01d74be5c41b165` |
| combined.json | `68bb76fa0127dc5ffc4682b1309874a3b12041ff11871de0606f7deb52f7b50f` |

本机 `runtime/reports/wifinav_supplement56_20261226/` 仅保存摘要。两份工作树各通过 19 项补题测试和 28 项原第一阶段回归测试。使用 `PYTHONPATH=tools:scripts:src:tests`，以本机 Miniconda 的 Python 执行 `-B -m unittest discover -s tests -p 'test_wifinav_supp*.py'` 和 `-B -m unittest discover -s tests -p 'test_wifinav_stage1*.py'`。
