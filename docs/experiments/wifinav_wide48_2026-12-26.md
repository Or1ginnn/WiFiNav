# 944 题扩大候选位置后的单 AP 和双 AP 复核

2026-12-26，代码 `c644d67ca92d13dcfc637fc405d4c420e304de2a`。沿用[上轮 944 题](wifinav_physical_routes_2026-12-26.md)与[三维质量标记](wifinav_geometry_mlp_2026-12-26.md)。正式 AP47 标签未修改。交互页在本机 `runtime/reports/wifinav_wide48_20261226/index.html`。

## 主要结果

**按 5 cm 初筛锁定每层最多三套配置及每题分配，2 cm 复核后，混合选用单、双 AP 从 277/944 提高到 520/944，增加 25.74 个百分点。** 275 题新增，32 题失去，净增 243 题。56 层提高、12 层不变、2 层下降。

| 允许的 AP 数量 | 原三个位置 | 最多 48 个位置 | 增加题数 | 其中改线后才达标 | 已达标再减少弱区 |
|---|---:|---:|---:|---:|---:|
| 每题一台 | 227 · 24.05% | 461 · 48.83% | 234 | 349 | 112 |
| 每题两台 | 220 · 23.31% | 510 · 54.03% | 290 | 370 | 140 |
| 每题一台或两台 | 277 · 29.34% | 520 · 55.08% | 243 | 372 | 148 |

每行独立选址，分母都是 944 题。混合策略分配了 144 道单台和 800 道双台，其中分别有 51 和 469 题有效。不同组的分配有选择偏差，不能直接比较这两个子集。混合策略共 749 题改线，140 题沿原路，55 题在当前图和配置下无满足约束的路线。103 题涉及支撑存疑格点，仍保留在分母。520 题有效改线中，最大水平偏离中位数为 51.5 cm，多走里程中位数为 56.0 cm，累计弱区缩短中位数为 1.06 m，最长连续弱段缩短中位数为 1.15 m。

### 区分初筛、验收与事后选择

| 协议 | 原三位置混合 | 扩大后单台 | 扩大后双台 | 扩大后混合 |
|---|---:|---:|---:|---:|
| 留出本题，同层选一套 | 181 | 214 | 259 | 267 |
| 5 cm 锁定全层一套，2 cm 验收 | 212 | 278 | 341 | 349 |
| 5 cm 最多三套的初筛命中 | 309 | 496 | 605 | 612 |
| 固定上述分配，2 cm 验收 | 277 | 461 | 510 | 520 |
| 固定上述配置集合，允许 2 cm 后改分配 | 286 | 476 | 522 | 532 |
| 2 cm 结果内每层事后选一套 | 235 | 345 | 444 | 452 |
| 2 cm 结果内每层事后至多两套 | 302 | 502 | 587 | 601 |
| 2 cm 结果内每层事后至多三套 | 322 | 580 | 647 | 662 |
| 每题在已复核菜单内自由挑选 | 330 | 658 | 689 | 704 |

- 612 道混合初筛命中中 498 道保留，另有 22 道原先未命中、精算后有效。锁定分配以最终 520 道为准。
- 留出本题时，在全部 5 cm 配置中扣除本题对所有排序项的贡献，再选一套。胜者都进入精算。同层换题的诊断结果为 267/944（28.28%），同口径原位置为 181/944（19.17%）。之前 187 题用的是含三台的 63 种配置、其他题的 2 cm 标签和不同平局规则。两者不能直接相减。
- 每层最多三套指每题从三种不同位置和功率的设置中执行一种。本轮同时在线的 AP 不超过两台。事后上限只针对已复核的菜单，不代表所有位置功率的全局上限。混合策略事后三套为 662/944（70.13%），单台 580/944（61.44%），双台 647/944（68.54%）。逐题任选时，643 题单台和双台都可以命中，15 题仅单台命中，46 题仅双台命中。
- 这里衡量的是固定仿真模型下的任务区分度。初筛可使用本题几何和旧路线，不能把锁定分配的成绩作为对新场景的预测。下一步可用预留楼层评估固定选址规则，加入切换代价，并用同一真实房间的多位置、多功率走行核验。

## 实验流程

1. 读取 34 个场景、70 层的冻结候选、起终点和原几何最短路。A 为原位置，按最大化到已选位置的最小水平距离，依次保留 B、C 及其他候选。上限含原位。59 层达到 48 个，11 层只有 24–46 个合格位置，总计 3,219 个。没有使用支撑面缺失或天线与结构冲突的补位点。
2. 每台有效发射功率独立在 9、15、21 dBm 中取值。每层 m 个位置对应 3m 个单台和 9m(m−1)/2 个双台组合。复用 5 cm 格点，24 个三维部分遮挡探针初筛，共算 54,922,400 个链路增益。按原路、上一轮去重路径几何和左右 35、75、140 cm 途经点绕行候选比较。对候选路径按不超过 2.5 cm 的等弧长中点取最近 5 cm 场值。此步是近似提名，未将旧标签计作命中。共 9,294,909 次初筛，其中单台 132,351 次，双台 9,162,558 次。
3. 按预计有效题数和改善余量选第一套，再按未覆盖题的新增收益选至多两套。各题分配给入选集合内初筛得分最高者，分数相同取最先入选者。原三个位置和扩大候选分别执行。精算菜单包含六组规则的所有提前选择、逐题留出胜者、原三位置的全部 36 个单台和双台配置，再补充互补位置与功率组合，按重复命中次数降低优先级。共 998 个位置进入精算，复核 41,598 次单台与 90,601 次双台，合计 132,199 次。精算前每层选择清单写入 choice，汇总时逐层重建核对。
4. 沿用 5.21 GHz、发射高 1.6 m、接收高 0.6 m、12 cm 墙体参数和 192 个探针。起步接最强 AP，另一台领先至少 3 dB 时切换。未加入 MLP、同频干扰、切换时延或额外校正。整图加速用 Mitsuba 同版本 Embree 普通模式，未启用快速浮点。对原三位置共 21,340,929 个增益逐值对照，发现两个不一致，最大约 0.076 dB。涉及的 p53SfW6mjZe.L2 与 svBbv1Pavdk.L1 均用原方法重新计算所有新增位置共 3,805,488 个增益，三处原位直接复用原缓存。其他楼层的原三位置逐值相同。新位置无逐点实测真值。
5. 在原 2 cm 导航图为每个入选配置独立求路，保留接入状态、3 dB 滞回和 5 cm 弱段恢复规则。−75 dBm 以下算弱区，连续弱段不超过 2 m 且不劣于原路。代价、偏离和累计弱区规则详见[前次记录](wifinav_physical_routes_2026-12-26.md)。有效要求偏离至少 20 cm、改线后达标，且原路超限或累计弱区至少减少 0.5 m。两条路线都通过格点质量检查。事后统计先剔除被其他配置完全覆盖的命中集合，再枚举至多三套配置的最大并集。
6. 试跑时服务器误加载旧版求路绑定，首两层的 576 组旧配置比较发现 49 处差异，已隔离试跑输出、锁定八参数接口并统一重算。最终 33,984 组与上一轮重叠的单、双台结果逐题相同，30,334 组有解路径节点序列相同，3,650 组均无解。另以 Python 回放全量路线，复核端点、边合法性、切换序列、弱段与代价。独立回放只验证返回的路径，不证明整个连续空间上的最优性。
7. 2 cm 计算覆盖 104,212,875 个链路增益。首轮有 8 组预算不足、10 组自交或折返。增加预算，并对冲突边分别禁用后分支搜索，解决 8 组预算与 7 组自交。最终 132,196 组完成判定。保守排除的 3 组分别为 `q5QZSEeHe5g.L1:3`、`q5QZSEeHe5g.L1:16` 的内部配置 `14,15,30,15` 和 `yr17PDCnDDW.L1:15` 的 `14,9,-1,0`。前两题另有有效配置，末题最短路线涉及存疑格点。六组提前分配和留出选择均没有未判定项。即使将可计分的未判定项视为命中，事后三套与逐题任选的题数均未变化。回放最大浮点差为 8.53×10⁻¹⁴。扩大选址的 15 项测试和继承的物理路线 21 项测试通过。

### 提前分配的实际功率

| 同时在线的功率（dBm，无序） | 分配题数 | 有效题数 |
|---|---:|---:|
| 9 | 128 | 41 |
| 15 | 5 | 4 |
| 21 | 11 | 6 |
| 9 + 9 | 182 | 113 |
| 9 + 15 | 190 | 108 |
| 9 + 21 | 134 | 87 |
| 15 + 15 | 110 | 71 |
| 15 + 21 | 164 | 77 |
| 21 + 21 | 20 | 13 |

上表来自混合方案的逐题分配，各组覆盖的楼层、位置和任务不同，不能据此推断单独改功率的因果效果。精算表中 `编号@功率` 指楼层内位置及其 dBm 数，双台用加号连接。编号取自原始位置池，可超过 48。

## 复核入口

服务器 `~/WiFiNav/runtime/diagnostics/wifinav_wide48_20261226.XKffDfaO/` 中，`inventory.json` 的 SHA-256 为 `55418153b69973885c1c3e80724ed255486d8542f9ae771b620eb1459961aa02`。冻结分配在 `choice/`，最终求路和逐条校验在 `solved/` 和 `checks/`，补算前的五层保存在 `initial/`。不使用 `wrong_abi_pilot/` 或 `draft/`。本机报告目录中的 `tasks.csv` 每题一行，`floor_choices.csv` 为每层六种约束下的配置，`pairs.csv` 每题每个精算配置一行，`summary.json` 和 `compare.json` 分别保存汇总与旧结果一致性。表中距离单位为米。精算轨迹节点序列在服务器，按题和路径编号索引。

以下命令在有上轮缓存的服务器上从本次提交复现。实际运行采用独立部署目录，服务器主树仍在 `96bdaab`。新复现应使用本次提交的工具，尤其是八参数绑定的 `wifinav_physical_routes.py`。若使用上轮部署目录，须让本版工具优先导入。并行度按当时 CPU 余量设置。

```bash
D=runtime/diagnostics
Q=$D/wifinav_geometry_20261226.K5GhN84F
S=$D/wifinav_ap47_val1000_20261221_run01
F=$D/wifinav_physical_fields_20261226.uCMdKbzz
C=$D/wifinav_physical_graph_20261226.jKTvWKRH
O=$D/wifinav_route944_20261226.gOYOUqdX
W=$(mktemp -d "$D/wifinav_wide48_repeat.XXXXXXXX")
mkdir -p "$W"/{logs,solved,checks,screen}
H=/opt/anaconda3/envs/habitat0.3.0/bin/python
P=runtime/envs/sionna_rt_2_2_0_py311/bin/python
M=$PWD/runtime/envs/sionna_rt_2_2_0_py311/lib/python3.11/site-packages/mitsuba
export PYTHONPATH=tools:scripts:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=''
g++ -std=c++17 -O3 -march=native -fPIC -shared -ffp-contract=off -fopenmp -I"$M/include" tools/wifinav_wide_embree.cpp -L"$M" -Wl,-rpath,"$M" -lembree3 -o "$W/embree.so"
g++ -std=c++17 -O3 -fPIC -shared -ffp-contract=off tools/wifinav_wide_screen.cpp -o "$W/screen.so"
g++ -std=c++17 -O3 -fPIC -shared -ffp-contract=off tools/wifinav_physical_search.cpp -o "$W/search.so"
run_coverage_python() {
  LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so "$P" "$@"
}
run_coverage_python tools/wifinav_wide_fields.py "$Q" "$S" "$W" --workers 44 --probes 24
for f in "$W"/coarse/*.npz; do basename "$f" .npz; done | xargs -P 15 -n 1 "$H" tools/wifinav_wide_screen.py "$Q" "$C" "$O/final" "$W"
"$H" tools/wifinav_wide_choose.py "$W"
run_coverage_python tools/wifinav_wide_fine.py "$Q" "$F" "$W" --workers 72 --native | tee "$W/logs/native.log"
mapfile -t retry_floors < <(awk '/^fallback-required / {print $2}' "$W/logs/native.log")
if (( ${#retry_floors[@]} )); then
  run_coverage_python tools/wifinav_wide_fallback.py "$Q" "$F" "$W" "${retry_floors[@]}"
fi
"$H" tools/wifinav_wide_queue.py "$Q" "$C" "$W" --workers 28
"$H" tools/wifinav_wide_compare.py "$O/final" "$W" > "$W/first.json"
```

按 `first.json` 的 `unresolved` 逐项拆出楼层 k、题号 tid 和内部配置 code。每项执行一次 fix，同一楼层的全部补算结束后，仅对产生有效补丁的楼层各执行一次 merge，最后统一汇总。

```bash
"$H" tools/wifinav_wide_retry.py "$Q" "$C" "$W" fix "$k" "$tid" "$code" --budget 10000000 --limit 24
"$H" tools/wifinav_wide_retry.py "$Q" "$C" "$W" merge "$k"
"$H" tools/wifinav_wide_summary.py "$W" "$O/final" "$W/report"
python3 tools/wifinav_wide_view.py "$W/report"
```

另一路旧公式 AP47 千题的最后 110 题仍在渲染。2026-12-26 11:38（北京时间）新增点保存 11,828,852 / 12,435,499，10 个批次已验收 890 题。这一进度和上面的 944 题复核互相独立。
