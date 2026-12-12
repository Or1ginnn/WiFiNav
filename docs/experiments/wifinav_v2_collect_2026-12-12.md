# WiFiNav v2 首批训练轨迹采集

## 范围与复现

2026-12-12，服务器项目根目录。执行代码 `10a1f33`。首批仅运行 12 条训练任务，固定种子 `wifi-v2-vlfm-train-01`，各场景内按场景与源行的摘要排序，逐轮各取一条，再按摘要排序。训练区 7,500 条排除不适合无线监督的 xAHnY3QzFUN 整场后，剩 7,432 条、109 个场景。事前固定前 5,000 条顺序。未使用校准、独立留出或官方 Val，不根据导航成功或信号好坏换样。

| 输入 | 版本或 SHA-256 |
|---|---|
| 服务器批次 | `runtime/diagnostics/wifinav_v2_collect_20261212/train01` |
| 采集 manifest.json | `50f13f00a685e78595e78a50a62f86e74fab5d37d7dcc785bd1aa8c6391e6ed9` |
| Train 来源 | `runtime/diagnostics/wifinav_v2_train10000_20261212/package03/index.json` · `9795b71f1692bb309d60b5772e23757e321de3cb4626c0582d21763d521d99ff` |
| 5 cm 路线 | `runtime/diagnostics/wifinav_v2_route5_20261212/train01/manifest.json` · `93c28f171930f43a1d94420fb1f6e6c86f769f4ad2490e359dd35d6d6267bea7` |
| VLFM | `584ed56008754fde7997d904983607def8328322` |
| 权重收据 | `a0a45fdb33b4ffbc982a8152934e97b47561c148e0fc2dbfa84b5e71dc8525a2` |
| PointNav | `ecb6f217fad7abed04dea5db36f1a88cf1d49e58943be4d283ba3de64c2ac2c2` |
| 配置 | `configs/benchmark/objectnav_vlfm_apexnav_pilot.json` · `1718faa869d63e2d579df916a76768b06a9e675014bd7e923d7bc383af86b81c` |

## 分离输入与评分

- 原版 VLFM 接收目标类别、RGB-D 和相对起点的 GPS、罗盘。相机 640×480，水平视场 79°，深度 0–5 m，禁滑动，最多 500 动作，停点容差 0.2 m。记录视觉排序，不启用无线选路。离线参考路线、语义标注、目标视点、AP 和完整无线场均不进入策略。
- `tasks/NNNNN/history.npz` 保存每个动作执行前的动作里程位姿（起点前、左、转角）、收包标志、RSSI 和 CSI，以及对应动作。读取时仅用至当前步的观测与此前已发动作。没有收到的包以掩码标记，RSSI 为空，CSI 使用零占位。无线值取自实际所在位置最近的 10 cm 静态信道采样，未解和低于接收门槛分开统计。CSI 为固定阵列 4×64 的复数快照，重复访问同一格不会生成独立样本，不直接解释为转身后机体天线的新观测。
- `robot.maps.gz` 是逐步重放 RGB-D 后用深度和动作累计位置重建的地图，每 3 步存一次，0 未知、1 已见可通行、2 已见障碍，保留原始 frontier。导航策略实际使用的相对定位更准确，地图重建点与策略原始视觉排序点需分开看。
- `navigation.json`、`robot.eval.json`、`labels.json` 仅供评估。验证重放与实际位置误差不超过 1 mm。候选从起点坐标系反变换到世界坐标，不吸附到可通行位置。标签依次为步号、当帧序号、原因、干净 RSSI 和最近采样距离。前 20 步、不可通行、仿真未解均无数值标签。整个任务成功、停错、超步、跨层分别计数，程序异常保留在 attempt 目录。只有完整导出且通过校验的任务才进入 tasks。
- 对照只借用截至当前最近的有效历史测点，等距取最新。按真值低于 −75 dBm、估计达到 −75 dBm 统计漏判，没收到过包的单列。无训练、无校准、不用于导航。位置在每条轨迹内按 20 cm 去重，采集计数为向下取整，与旧模型对照用独立复核的最近格心取整。不同帧的同一地点不可当成独立样本。

## 命令

在服务器项目根目录执行。启动脚本取项目锁，复核权重、输入摘要和代码兼容性。仅传入现场空闲卡号，同一目录同版本补跑时自动复查并跳过已完成任务。日志另存，不能覆盖。首轮控制器 1470673，0、1 卡占用，实际先跑了 2、3 卡负责的分片。按清单补齐其余任务，不重复完整轨迹。

```bash
d=runtime/diagnostics/wifinav_v2_collect_20261212/train01
export PYTHONPATH=scripts:src
py=/opt/anaconda3/envs/habitat0.3.0/bin/python
# 示例仅适用于新批或原批尚未收齐，启动前先核对进程和 GPU。
# bash scripts/wifinav_collect.sh "$d" 12 2 3
"$py" scripts/wifinav_collect.py status "$d" 12
"$py" tests/audit_wifinav_collect.py "$d" 12
```

独立复核从原始四元数直接计算坐标变换，逐条核对 5 cm 参考清单身份、视觉排序无信号介入、观测时刻、地图掩码、物理位置收包、可用点的独立信号查询和热身排除。20 cm 用于描述里程偏差，与局部模型的格宽一致，不作为删除样本的条件。前进实际位移小于 1 mm 记为未动，1 mm 至不足 24.9 cm 记为部分移动，均只作事后诊断。
