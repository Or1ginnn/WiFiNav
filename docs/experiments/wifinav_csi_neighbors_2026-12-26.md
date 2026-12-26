# CSI 寻径方法选择与相邻位置核查

2026-12-26。保留项目版千题和原有 Sionna RT。下一轮建议先在小场景对照中检查几何候选是否完整，再评估沿轨迹复用的收益。下述计数来自原先导数据，外部引擎尚未在 WiFiNav 上运行。

## 同一次搜索会连续错过同一条路径吗

沿用[强径缺失与合并对照](wifinav_csi_paths_2026-12-26.md)中 10 题、7,205 条链路。423 条相位差大于 90°，其中 357 条至少一个方向的最强径在另一次同点搜索中无匹配。双向共 452 次，排除 16 次直达或仅穿透后余 436 次，2 次位于路线首点。统计单位为逐方向的路径出现次数，部分链路贡献两次。

以一轮找到了而另一轮缺少的最强路径为参照，分别在两轮的前一个采样点中搜索。严格限定同一 AP、同一路线。相邻位置间距至多 2 cm。要求交互类型与先后顺序相同、对应交点距离在给定容差内、路径长度差不超过接收端移动距离加 1 mm。未使用前一点的场值或相位。两轮使用同一套匹配规则。

| 每个交点的容差 | 找到该路径的一轮在前一点匹配 | 原来缺失的一轮在前一点匹配 |
| --- | ---: | ---: |
| 2 cm | 373 / 434 | 2 / 434 |
| 5 cm | 388 / 434 | 3 / 434 |
| 10 cm | 388 / 434 | 9 / 434 |

按 5 cm 容差，原缺失一轮回查前五点也只匹配到 3 次。放宽到前后各五点，436 次中有 4 次匹配。后者仅用于离线诊断。结果提示同一轮的漏径在局部有连续性，简单沿用上一个位置已有的候选难以补齐这类缺失。交点近似无法证明物理路径相同，候选难以匹配也可能源于遮挡改变、交点漂移或三角网格误差。未测新求解器的相位、真实精度或加速倍数。

## 三种方法的适用范围

- [Mitsuba 的 CUDA 路径](https://mitsuba.readthedocs.io/en/v3.6.3/src/key_topics/variants.html)通过 NVIDIA OptiX 加速求交。项目使用 Sionna RT 2.2.0、Mitsuba 3.9.1、Dr.Jit 1.5.0 和 `cuda_ad_mono_polarized`。主求解器已使用 `deterministic=True`、深度 12、每源 20 万采样，启用反射、折射、绕射。[固定种子的重复性](https://nvlabs.github.io/sionna/rt/api/paths_solvers.html)无法保证更换种子仍找到全部强径。[2.2.1 发行记录](https://github.com/NVlabs/sionna-rt/releases/tag/v2.2.1)没有列出针对这类漏径的修复。
- [NimbusRT 的 vct 分支](https://github.com/nvaara/NimbusRT)对应[点云无线传播的体素锥追踪论文](https://arxiv.org/html/2403.06648v1)。值得借鉴的是用圆锥覆盖一片方向寻找候选面和边，再按实际几何精算交点和长度。我们使用三角网格，仍须验证材料穿透、网格裂缝和伪边。论文的结果不能直接推及 5.21 GHz 室内 CSI。
- [WiTwin Channel 0.5 的确定性求解器](https://witwin.ai/docs/channel/concepts/solvers-and-path-types)可作小场景交叉验证。按[接口文档](https://witwin.ai/docs/channel/api/deterministic)，启用反射或穿透时最大交互深度为 5，反射与绕射组合有专门的配置和候选上限。原记录中 28 次未匹配非直线强径的交互深度超过 5，88 次包含至少两次反射和一次绕射，两组可重叠。不同软件交互计数和场景表示有差异，这些记录应单独复核，不能据此预测召回率。
- [NVIDIA ReSTIR PT](https://research.nvidia.com/labs/rtr/publication/lin2026restirptenhanced/)为实时光照利用时空复用。[移动无线接收端的反射与绕射研究](https://doi.org/10.1017/S1759078726103778)也利用了路径可见区间。可借用候选序列复用的思路，逐点重新验证几何和相位。简单缓存原有采样需要先解决本页计数显示的连续漏径。

**建议的受控试验。** 先用带门框和转角的已知几何场景核对遮挡、路径长度、反射面与绕射边，再选困难和正常楼层，同等耗时对比现有双次寻径与扩展候选搜索。保持同一频率、材料、阵列、复数合成和覆盖对齐，用独立种子、整体旋转、已知几何和同场实测分别检验。报告强径召回、重复计能、相位差中位数和 P95、功率修正、逐题得失与时间。

## 复算

基线 `a7f5863`。从上次服务器归档 `runtime/diagnostics/wifinav_csi_paths_20261226.DLpmuOHW` 读取 `86/`、`187/` 和 `results.sha256` 至临时目录 `CAP`。本次只用 CPU 回读，未更换求解器。主工作区和干净工作区输出相同。本机 `runtime/reports/wifinav_csi_paths_20261226/neighbors.json` 的 SHA-256 为 `3f4a868e4de2679a584afa86918883ee456091f7f129b48f2fbc9ea7aee6734e`。

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=tools:scripts:src:tests
python3 -B tools/wifinav_csi_neighbors.py runtime/reports/wifinav_joint_20261226 \
    runtime/reports/wifinav_stage1_20261226 "$CAP"
python3 -B -m unittest discover -s tests -p 'test_wifinav_csi*.py'
python3 -B -m unittest discover -s tests -p 'test_wifinav_stage1*.py'
```
