# 五层 AP 新旧位置预览 · 2026-12-17

[初筛](wifinav_detour_2026-12-17.md)仅展示原位置。此次取名单前五个不同场景各一层，展示每层原位与最多 15 个新候选。楼层、路线和筛选目的沿用初筛。每层的两组近路和备选路均取自原报告中两路都达标的几何示例，只作位置参照。未用正式任务、目标、模型输赢或新点信号排名。首个新点按生成顺序展示，无推荐含义。

| 楼层 | 原池 | 几何检查通过（含原点） | 新点 | 01 距原位（米） |
|---|---:|---:|---:|---:|
| k1cupFYWXJ6.L2 | 95 | 95 | 12 | 5.83 |
| VBzV5z6i1WS.L1 | 192 | 192 | 15 | 5.43 |
| DYehNKdT76V.L1 | 116 | 114 | 15 | 3.91 |
| wcojb4TFT35.L1 | 146 | 146 | 15 | 7.14 |
| cvZr5TUy5C5.L1 | 227 | 225 | 15 | 4.95 |
| 合计 | 776 | 772 | 72 | |

5 个原点均通过。原池按距中心的距离排序。核对 2 cm 可通行点（水平偏差至多 3 cm）、楼层高度（±28 cm）、扫描楼面（±30 cm）。发射点离地 1.6 m，向下首次命中须匹配地面，向上须命中几何，上下与 16 个水平射线均须至少有 10 cm 净空。3 点向下不匹配，1 点净空不足。有限射线及扫描表面可能漏掉实体或误判开口，不能替代安装复核。

在可通行图上，将离边界超过 30 cm 且至少 250 格的四连通区域作为种子，沿可通行格扩展，近似区分窄口两侧。按地面匹配点的中心距离顺序分三组，轮流取点，优先未覆盖区域，再最大化与已选位置的最小水平间距，按池序号打平。保留原点，间距至少 1.3 m。第一层按此顺序取到 12 个即停止，未求最大装填数。图上编号与原池序号对照见本机 CSV。没有重算候选信号或最优路线，旧信号图不叠加。一次仅设想启用一处。仍按[方案](../design/wifinav_val_ap_layout_2026-12-17.md)先修复计分、复核不稳定点并在 Train 测试选址方法。未修改正式 AP、任务、阈值或暂停队列。

## 复核与产物

服务器几何计算提交 `7ca6385796f8659866a7f4d7d09e4d1895e83ab7`，仅 CPU。首次 run01 在 Mitsuba 方向参数处报类型错误，转为原生浮点后独立 run02 成功。未调用模型、训练或无线仿真。服务器 `runtime/diagnostics/wifinav_ap_preview_20261217/run02/sites.json` 包含各层几何、网格、扫描资产、候选池哈希及排除记录。输出 SHA-256 为 `8bf36ccd2ab5a4c90907c17288599810f9454cd8d305554fb8a64d9849013c70`。

- 原始清单 `ddd23ee0ac45bf1215ca0a3209fb108fdbb88546281cf1017b1b24d17874a921`
- 2 cm 清单 `e8386e64d01e7a6c318981cba8d8df5d1096ef7f58a056fa375e1781cd7e51b9`
- 初筛 evidence02.json `a5ca8238ed5a2d4a4d09d0a76bdd43b2a8c44d855e0e4e141d0d5f1b38039920`

复查使用新目录。下列两段分别在服务器和本机根目录运行。本机已核对 sites.json 哈希，渲染时检查原点、候选间距、可通行掩膜和同起终点。

```bash
export PYTHONPATH=tools:scripts:src:tests OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized
runtime/envs/sionna_rt_2_2_0_py311/bin/python -B tools/wifinav_ap_preview.py runtime/diagnostics/wifinav_ap_preview_20261217/recheck
```

```bash
export PYTHONPATH=tools:scripts:src:tests
python -B -m unittest test_wifinav_ap_preview test_wifinav_detour
python -B tools/wifinav_ap_preview_report.py runtime/diagnostics/wifinav_ap_preview_20261217/run02/sites.json runtime/reports/wifinav_ap_preview_recheck
```

本机 `runtime/reports/wifinav_ap_preview_20261217/index.html` 和同目录 sites.csv 仅本机留存。9 项本机测试和 3 项服务器选点测试通过。Chrome 在 1370 与 390 像素宽度下分别逐个点击全部 72 个候选按钮及地图点，复核选中编号、示例切换和图层开关，无页面异常。
