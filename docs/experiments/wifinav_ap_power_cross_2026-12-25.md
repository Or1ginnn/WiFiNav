# AP 位置与发射功率交叉验证

2026-12-25。汇总代码 `88c1a99db8451246ac0646ed0fd05ea881d573fe`。完成三维楼层的 3 位置 × 3 功率重放，以及公开真实 Wi-Fi 链路的功率档留出。5 GHz 实走的联合验收尚缺同一 AP 逐档记录。

## 5.210 GHz 三维覆盖与固定路线

使用 `bCPU9suPUw9.L1` 的 29,262 个 2 cm 接收点，接收机和 AP 离地高度分别为 0.6 和 1.6 m。按 wave06 层候选库的 31 个位置，在读取本轮功率图之前固定旧对照 AP 42，从可用位置中以到已选点的最小距离最大为规则依次选 AP 46、20。候选池 SHA-256 为 `0c7d4826b211093897de594638e4e4a269a00f076701d062bc7912ae5d61e40a`。三个位置都用同一三维部分遮挡公式和 192 组探针参数。每个位置先求一次链路增益，再用 9、15、21 dBm 的有效仿真功率得到九张图。每档逐算与重放一致。该试验直接检查三维覆盖接口。转角附加损耗的实走验证见此前的二维几何候选。[转角实走复核](wifinav_5ghz_corner_routes_2026-12-25.md)

| AP 位置 | 9 dBm 弱点 | 15 dBm 弱点 | 21 dBm 弱点 |
| --- | ---: | ---: | ---: |
| 42 | 4,363 | 1,572 | 0 |
| 46 | 160 | 0 | 0 |
| 20 | 1,033 | 251 | 103 |

弱点指 RSSI 严格低于 −75 dBm。位置变化改变遮挡和弱区位置。功率变化在同一位置使用相同传播增益。对存档中同起终点的四对参考路线（任务 1、6、12、21）保持几何固定，用项目的 2 m 连弱距离规则在九种条件下重放，共 36 对。34 对较短路线达标，两对双路均超限。AP 42 在 9 dBm 下，任务 1 和 12 较短路线的最长弱段分别为 2.34 m、2.03 m，升到 15 dBm 后为 0.78 m、0.47 m。这四对参考路线在三个位置均未出现较长路线先跨进可行区的有效功率区间。这里衡量已有路径对模型输入的敏感性。用于选路的下一批实走应包含短路超限而备用路可通的样例。

## R2Lab 公开 Wi-Fi 真值

使用作者公开的 37 个节点在信道 1、11 的三档测量，固定单接收链配置和文件名中标注的相同速率条件。功率为 5、9、14 dBm 的设置值。作者聚合表每行是一个有向发射–接收链路，按记录第一 RSSI 列读取，跳过自链路和 −100 未收到标记。两信道分别剩有 1,246、1,278 条在三档共同可比较的有向链路，未收到的链接不计弱区召回。5 → 14 dBm 的实测 RSSI 中位升幅为 3.40 和 3.14 dB。9 → 14 dBm 的中位变化为 −0.03 和 −0.05 dB，数据没有独立的实际 EIRP 校准记录。[原始数据固定版本](https://github.com/parmentelat/r2lab-demos/tree/927f6619a8bc49a43fdf18950b187d599391362e/radiomap/datasample2) · [采集说明](https://github.com/parmentelat/r2lab-demos/blob/927f6619a8bc49a43fdf18950b187d599391362e/radiomap/run-datasample.sh)

循环留出每档和每个待测发射节点。每条待测链路的参考电平用其余两档读数均值。共同斜率由其他发射节点的两档数据拟合。另试同档少量校准，对六个其他发射节点各预选一条参考链路，用六个偏移的中位数标定本档，再对留出发射节点评分。校准节点按 ID 顺序等间距选取，一个节点内用编号最小的有效接收节点。后者只留出目标发射节点及其目标档位读数，允许有该档的独立参考测量。

| 对照 | 信道 1 的三档 MAE 均值 | 信道 11 的三档 MAE 均值 |
| --- | ---: | ---: |
| 参考电平直接沿用 | 2.33 dB | 2.13 dB |
| 按设备标称功率 1:1 平移 | 3.48 dB | 3.56 dB |
| 其他发射节点的两档拟合共同斜率 | 3.18 dB | 2.94 dB |
| 用目标档六条外部参考链路校准 | 0.53 dB | 0.45 dB |

信道 1 留出 14 dBm 时，标称功率平移对 −75 dBm 弱链路的命中为 70/135，六链路校准为 133/135。信道 11 同档从 70/130 到 129/130。结果表明标称档位需要在硬件上实测有效电平。该组为 2.4 GHz 固定节点，目标档校准结果适用于该测试台的接收强度统计。

## 真实 5 GHz 联合验收

下一轮在有准确墙体和 AP 坐标的新楼层，用同一硬件、信道、带宽与接收机姿态记录 3 个位置、3 个有效档位和一对同端点路线。每档先独立记录仪表或固定参考链路的电平，再冻结模型和路线。两条路线各重复走两次，共 36 条走行。记录原始 RSSI、时间、位姿和未检测点，近 −75 dBm 的门口和转角提供足够里程采样。最后同时留出一个位置及一个功率档，报告逐点误差、最长弱段、两路 RSSI 差值和是否正确选择可行绕行。

## 复算与回执

服务器 `~/WiFiNav/runtime/diagnostics/wifinav_ap_cross_20261225.nJmYK4Vb` 保存选择文件、三个探针和日志。仓库基础提交 `96bdaab`，覆盖探针按 `e2119f5` 核对脚本 SHA-256。三个 LLVM CPU 进程依次运行，每次三线程，分别耗时约 6.90、5.32、5.65 秒。AP 42 接收网格、收发坐标和交点计数与旧档完全相同。三份服务器和本机探针的 SHA-256 相符，公开原始六文件与 Git 对象相符。三份汇总独立复算字节一致。32 个已有回归测试通过。

本机产物在 `runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/coverage/ap_power_cross_validation/`，含 `simulation.json`、`r2lab-ch1.json`、`r2lab-ch11.json`、`ap-power-grid.png`。原始公开测量按文件名 `r2-ch{channel}-p{power}.txt` 保存于 `r2lab_source/`。

```bash
C=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/coverage/ap_power_cross_validation
PYTHONPATH=tools:scripts:src OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 python3 -B \
  tools/wifinav_ap_power_cross_check.py sim "$C" "$C/../../floor" > "$C/simulation.json"
python3 -B tools/wifinav_ap_power_cross_check.py r2lab "$C/r2lab_source" --channel 1 > "$C/r2lab-ch1.json"
python3 -B tools/wifinav_ap_power_cross_check.py r2lab "$C/r2lab_source" --channel 11 > "$C/r2lab-ch11.json"
```
