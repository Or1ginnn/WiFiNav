# 在 VLFM 自己的地图坐标中重放原 20 条 CSI 定位任务

2026-12-13。原随机开发集 20 条，6 个场景。沿用[上一轮](objectnav_robot_ap_2026-12-08.md)的顺序、归档信道、采样与缺包时刻、定位器和评分点。只替换位置和朝向的来源。任务 19 保留跨层前的 177 步，所有失败任务照计。三次传播交互的历史开发包不能当成六次交互的新版数据。

| 时点 | 可评 | 有坐标 | 其中确认 / 暂定 | 旧版 ≤2 m | VLFM ≤2 m | 旧版中位误差 | VLFM 中位误差 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 25 | 20 | 9 | 2 / 7 | 7 | 7 | 0.110 m | 0.074 m |
| 50 | 17 | 13 | 7 / 6 | 10 | 11 | 0.383 m | 0.077 m |
| 结束 | 20 | 20 | 16 / 4 | 14 | 19 | 1.223 m | 0.079 m |

误差是水平欧氏距离，中位数只统计有坐标的任务。达标率的分母包括无坐标的任务，已有暂定坐标也按误差计。第 50 步时任务 02、05、07 已结束。结束时 18 条在 0.5 m 内，平均误差 0.420 m。16 条确认值全部达标，暂定的 02、07、09 达标，03 未达标。几个任务共享同一场景和 AP，不能当作 20 个独立场景。

## 如何核实

- 回放原导航动作，Habitat-Sim 0.3.0 按原 5 cm NavMesh 和相机重建深度及相对 GPS、指南针。用冻结 VLFM 的 HabitatMixin 和 ObstacleMap 处理逐帧输入。检查策略缓存和原生地图里最后一条轨迹的坐标、朝向一致，保留 56 份不同时间点的地图快照。任务 05 第 25 步与结束重合。没有重新运行视觉服务或改变路线。
- 3,526 个状态与归档位置的最大距离为 0 m，包含起点和 STOP 后不动的状态。原生坐标和接口预期值最大偏差低于 0.000001 m。仿真提供近乎理想的相对位姿，和原理想对照各时点有坐标的估计最大差异低于 0.000001 m。这是仿真接口一致性验证，真机定位精度仍需单独验证。
- 定位输入只取同期前向、左向位移和航向及对应接收包。无线包中的世界位置与角度未传入定位器。沿用四天线、64 子载波和原拟合器。落盘后才按真实出发位置与初始转角换回世界坐标评分。地图用于提供统一坐标和审阅，不用墙体改变 CSI 拟合，也没有将 AP 吸附到已探索区域。
- 第 25 步的 11 条无坐标任务分别有 6 条零观测、2 条一次、3 条两次。现有算法至少要有 3 次有效观测。首次给出暂定或确认坐标的中位步数为 26.5。第 03 条在 33、38、44、48、49、50、51、52 步共收到 8 个有效观测。用原 fit_planar 复核，6 个支持当前解，和相距至少 2 m 的竞争解得分差 0.0137，小于要求 0.06。真实位置在搜索框内，暂定解落在搜索边缘。仅凭这些证据无法断定误差来自某一堵墙或某次反射。

## 逐任务水平误差（米）

| 编号 | 任务 | 首次有坐标 | VLFM 第 25 步 | VLFM 第 50 步 | 旧版结束 | VLFM 结束 | 结束时有效观测 | 状态 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 01 | QVAA6zecMHu.17658 | 30 | 无坐标 | 0.049 | 0.038 | 0.051 | 31 | 确认 |
| 02 | QVAA6zecMHu.607 | 32 | 无坐标 | 已结束 | 2.942 | 0.698 | 9 | 暂定 |
| 03 | kJxT5qssH4H.9805 | 44 | 无坐标 | 5.823 | 5.900 | 6.210 | 8 | 暂定 |
| 04 | QVAA6zecMHu.42618 | 56 | 无坐标 | 无坐标 | 1.768 | 0.100 | 24 | 确认 |
| 05 | QVAA6zecMHu.33419 | 18 | 0.016 | 已结束 | 0.016 | 0.016 | 7 | 确认 |
| 06 | QVAA6zecMHu.198 | 21 | 0.071 | 0.021 | 0.534 | 0.076 | 32 | 确认 |
| 07 | 4vwGX7U38Ux.2334 | 25 | 4.223 | 已结束 | 1.008 | 0.121 | 11 | 暂定 |
| 08 | 4vwGX7U38Ux.30904 | 17 | 0.296 | 0.029 | 1.061 | 0.100 | 79 | 确认 |
| 09 | kJxT5qssH4H.33564 | 22 | 7.107 | 7.231 | 4.270 | 0.377 | 41 | 暂定 |
| 10 | QVAA6zecMHu.11063 | 34 | 无坐标 | 0.077 | 1.853 | 0.037 | 64 | 确认 |
| 11 | XYyR54sxe6b.27322 | 27 | 无坐标 | 0.039 | 0.941 | 0.082 | 25 | 确认 |
| 12 | 4vwGX7U38Ux.182 | 19 | 0.074 | 0.525 | 3.785 | 0.085 | 101 | 确认 |
| 13 | ceJTwFNjqCt.31372 | 68 | 无坐标 | 无坐标 | 2.635 | 0.027 | 131 | 确认 |
| 14 | QVAA6zecMHu.28104 | 14 | 0.013 | 0.097 | 0.253 | 0.026 | 26 | 确认 |
| 15 | 4vwGX7U38Ux.43038 | 58 | 无坐标 | 无坐标 | 0.119 | 0.095 | 62 | 确认 |
| 16 | XYyR54sxe6b.25192 | 26 | 无坐标 | 0.172 | 1.385 | 0.137 | 25 | 确认 |
| 17 | kJxT5qssH4H.26065 | 46 | 无坐标 | 0.092 | 1.854 | 0.065 | 27 | 确认 |
| 18 | ceJTwFNjqCt.2666 | 82 | 无坐标 | 无坐标 | 3.637 | 0.016 | 100 | 确认 |
| 19 | XYyR54sxe6b.16780 | 17 | 0.110 | 0.041 | 0.110 | 0.045 | 32 | 确认 |
| 20 | dQrLTxHvLXU.10238 | 17 | 0.043 | 0.040 | 0.945 | 0.030 | 89 | 确认 |

## 复验入口

服务器 `runtime/diagnostics/native_ap20_20261213/run01/`。回放 20f7052，评分 718c454。回放使用空闲的 2 号 GPU，两个分片共用同一张卡。本批进程和锁已释放。评分复用 CPU。以下命令在项目根目录执行，另选新目录，先检查资源并持有项目锁。

```bash
set -e
source runtime/diagnostics/vlfm_setup_20261128/environment.sh
export PYTHONPATH=scripts:src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
exec 9>runtime/diagnostics/vlfm_val.lock
flock -n 9
out=runtime/diagnostics/native_ap20_20261213/reproduction
mkdir "$out"
for i in 0 1; do
  CUDA_VISIBLE_DEVICES="${FREE_GPU_UUID:?select an idle GPU}" /opt/anaconda3/envs/habitat0.3.0/bin/python scripts/wifinav_native_ap20.py "$out" --parts 2 --index "$i"
done
/opt/anaconda3/bin/python scripts/wifinav_score_native_ap20.py "$out" "$out/score01"
```

- VLFM `584ed56008754fde7997d904983607def8328322`，配置 `configs/benchmark/objectnav_vlfm_apexnav_pilot.json`，SHA-256 `1718faa869d63e2d579df916a76768b06a9e675014bd7e923d7bc383af86b81c`。
- `runtime/diagnostics/objectnav_ap_random20_20261201/attempt01/manifest.json`，SHA-256 `f18d2045e8c15d9430303f5f56441dc6436e2ebd8118d20279d0f3603ab84527`。原包目录 `runtime/diagnostics/objectnav_receiver_v2_20261201/attempt02/development/`，逐场景文件校验值来自原对照。
- 原对照 `runtime/diagnostics/objectnav_robot_ap_20261208/replay01/results.json`，SHA-256 `ae8a9d55b08ac4efc21b026da955eedac5ab5aea5aa84b9911eaf4069324937d`。
- 输出 `part{0,1}/metadata.json` 与逐任务地图、位姿，`score01/*.prediction.json` 与 `score01/results.json`，汇总 SHA-256 `ebfeec80f8d82e715659eeccf9bf20d7ac9deebd60735fe149b5bd055be00ab6`。本机交互审阅 `runtime/diagnostics/native_ap20_20261213/index.html`，未发布地图。Chrome 切换 20 × 3 个页面状态通过。
- 本机 `PYTHONPATH=scripts:src python3 -m unittest discover -s tests -p 'test_wifinav*.py'` 42 项通过，服务器 4 项新增测试通过。未训练、未接选路，未修改基准或重跑正式评测。
