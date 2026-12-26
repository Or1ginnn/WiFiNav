# 轨迹级 RSSI 与 CSI 功率对齐及选路稳定性

2026-12-26，代码 `01cab2ac293f31b0e90a52084fec760a00f2b934`。基于[冻结的 944 题选址与路线](wifinav_wide48_2026-12-26.md)。已完成小批合成和系统误差压力测试。未改正式路线、AP 分配、求路判据和旧千题任务。没有训练模型。

## 结论与适用范围

- [实测走行复核](wifinav_joint_real_2026-12-26.md)的 3.93 dB 适合描述经现场校准后的典型覆盖。两组短时重复读数的中位数平均仅差 0.77 dB。平均误差掩盖了门槛错判，实测在 −75 dBm 上下 5 dB 内错判 91/263 个，范围外错判 26/1,117 个。唯一需要绕行的例子也被拒绝。固定 944 题的参数，假设发射 15 dBm 并用场地简图时，误差为 9.86 dB。现场没有准确 AP 位置、功率与三维材质真值，两个数字都不能直接套到 HM3D。
- 本次已对齐模拟的干净功率和复数 CSI，覆盖 10 道有效改线题的 20 条固定路线。沿途 4,811 个服务点的平均绝对差 9.76 → 1.74 dB，参考是生成时使用的覆盖趋势。判别最长连续弱段是否超过 2 m 的一致数 14 → 19 条。真实精度应另用同频同场数据检验。
- [真实网卡复核](wifinav_joint_hw_2026-12-26.md)在两份 2.412 GHz 文件之间交叉留出，用原始 CSI 功率加固定偏移漏掉 33/33 个弱帧，且这些帧来自同一发射源。目标 5.21 GHz 配置仍需同帧采集 RSSI、CSI 和位姿，验证增益、噪声、相位、丢包、转向和换 AP。覆盖图不应替代真实接收机读数。
- 当前物理模型继续用于候选构建。按需预留 2 dB 可作为下一轮的独立对照，不能直接把在原有 520 题上筛选的成绩当作全新楼层上的泛化表现。

## 联合仿真

从 520 道有效改线任务中，在看射线结果前按功率、路线长度和是否必须改线选 10 个不同场景。单、双台各 5 题，功率覆盖 9、15、21 dBm，6 题需要绕行，4 题原路已达标。样本偏向有差异的路线。两条路径分别按三维弧长每段不超过 2 cm 取中点，读取最近格的覆盖趋势。最大水平取样差 1.45 cm。采样回放对原精确分段的 20 条达标判定全部相同。路径切向定义机器人朝向，天线轴指向右侧。

沿用质检后墙、门、窗结构和补面，按材料合并重合顶点。混凝土 12 cm、木门 4 cm、玻璃 6 mm。Sionna RT 2.2.0，CUDA，5.21 GHz，深度 12，20 万发射样本，固定种子 86，批次最多 16，启用直达、镜面反射、折射与劈形绕射。去重后存复数路径系数、时延及到达角。原方向 65/7,205 组无返回路径，单独按直达方向穿透求解，最大深度 32，补齐后单独标记。已接入点中 8 个需此补算。没有把深度衰落等同于可以收包。

用 [AX210 试验波形](../../configs/wireless/go2_ax210_vht80_pilot.json)的 2 RX × 1 流 × 242 频点及 2.7 cm 间距，实际发送电平从每题每台 AP 读取。按路径时延加入一次载频相位及各频点相位，得到复信道 H。令 G 为覆盖趋势扣除发射电平后换算的线性增益，E 为该位置逐径模平方之和，所有链、频点共同乘同一个正实系数。

```text
G = 10^((trend_dBm - tx_dBm)/10)
E = sum_p |a_p|^2
H_aligned = H * sqrt(G/E)
clean_dBm = tx_dBm + 10 log10(mean_RX,tone |H_aligned|^2)
```

E 用各径能量之和，保留相干干涉。只有单径时公式使功率与趋势直接相等，共 355 组。多径子集 6,850 组的平均绝对差为 11.82 → 1.69 dB。核查保存的 complex64 数据，最大功率重算误差 4.33×10⁻⁸ dB，天线互相关相位变化不超过 0.000003°。这些误差只检验数值实现。

| 原朝向，固定服务 AP 序列 | 对趋势平均绝对差 | 差值 P95 | 最长弱段平均绝对差 | 2 m 判定相同 | 应绕行并达标命中 |
|---|---:|---:|---:|---:|---:|
| 射线追踪原始功率 | 9.76 dB | 28.34 dB | 1.05 m | 14/20 | 0/6 |
| 对齐后单个采样 | 1.74 dB | 5.54 dB | 0.14 m | 19/20 | 5/6 |
| 对齐后 20 cm 局部平均 | 1.43 dB | 4.82 dB | 0.16 m | 19/20 | 5/6 |

窗口前后各 10 cm，在线性功率域平均，不跨 AP 或路线，仅作离线诊断。主表按趋势的最强接入和 3 dB 滞回固定服务序列。额外假设每步可同时读到两台 AP 后，直接用合成读数模拟切换，有 72 个点接入改变，总切换次数仍为 20，判定仍 19/20。全部服务与未服务链路共 7,205 组，平均绝对差 12.09 → 1.60 dB。单独的错误在 GLAQ4DNUx5U.L1:10，最短路径最长弱段 2.44 → 1.58 m。

**边界检查。** 大幅校正也能产生很小的功率差。全部链路有 1,569 组修正量绝对值超过 20 dB，最大 132.19 dB。服务点中需穿透补算或校正超过 20 dB 的有 749 个，将这些点分别按强与弱两种极端计算，有 5 条路线的判定不确定。20 dB 仅作敏感性诊断。全场和双天线一起转 90° 后重新求解，133 组需穿透补算。两朝向同位置的平均绝对功率差 3.88 → 1.10 dB，P95 17.12 → 4.12 dB，旋转后与趋势图判定相同 18/20。以两天线跨频点复互相关的辐角表示相位差，旋转后偏差中位数 5.54°、P95 102.79°。功率一致性不能验收相位或方位精度。

## 944 题系统偏差与规划余量

原来 944 题的 749 条改线、140 条与原路一致、55 条无解按原配置回放，所有 AP 同时偏移，保持接入顺序，无解不补。零偏差逐题一致。偏差为全场统一偏移，不能解释为真实误差分布、独立逐包噪声或任务成功概率。

| 原 520 题中的策略 | −4 dB | −2 dB | 0 | +2 dB | +4 dB | 中间三档都有效 | 五档都有效 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 固定原路径 | 84 | 175 | 520 | 440 | 342 | 167 | 71 |
| 统一按偏弱 2 dB 重规划 | 123 | 425 | 426 | 371 | 291 | 367 | 95 |
| 统一按偏弱 4 dB 重规划 | 324 | 328 | 332 | 286 | 224 | 282 | 216 |
| 按需预留 2 dB | 99 | 422 | 520 | 441 | 343 | **368** | 78 |
| 按需预留 4 dB | 326 | 343 | 520 | 439 | 340 | 297 | **222** |

每套策略下同一条路线跨档回放。每档独立统计是否偏离至少 20 cm、改线后达标，并满足原路超限或累计弱区减少至少 0.5 m。原 372 道必须改线才达标题在 −4 dB 时有 314 题两路超限，在 +4 dB 时 236 题原路已经达标。对原 520 题固定 AP 和最短路，沿用 2 cm 求解器预留 2、4 dB 各重规划一次，无解分别为 73、162 题，均无未决，独立回放最大差小于 6×10⁻¹⁴。按需方案先查原路径在标称和所选范围内各负偏差档是否均有效。只有未满足且备选路径在这些档均有效才改用备选，不读正偏差结果。2 dB 版替换 247 题，较原通信路线额外距离中位数 9.9 cm，P95 为 68.4 cm。4 dB 版替换 243 题，中位数 22.1 cm，P95 为 2.00 m。该策略用到离线参考路线，保留标称有效性由规则保证。它不保证在标称功率下代价最小。上述 10 题 CSI 试算使用原冻结路线，没有使用备选路线。

## 耗时与复现

两张空闲 RTX 4090 并行，服务器原朝向含建场、查径和缺失补算耗时 78 秒，CPU 合成并存储另用 4.30 秒。旋转对照分别为 73 秒和 4.18 秒。全 944 题按原 1,833 条可用路径约 104.86 万组链路，去掉相同路线重复计算后约 100.64 万组。按本次单朝向用时与链路数量线性外推约 3.2 小时。未实跑全量，未计实机采集、图像渲染、数据传输、额外朝向及反复采样。缓存逐径结果后仅按帧重算功率或阵列响应可省去查径，但改变 AP 坐标、几何或载频时需要重算。

服务器项目根目录 `~/WiFiNav`，主树 `96bdaab`。实际产物在 `runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP/`，`inputs` 为预选清单与几何，`trace/rot` 为主解，`fixed/rotfixed` 含补算，`packets/packets90` 为独立模拟观测，`source.sha256` 和 `final.sha256` 为校验表。NPZ 中 `csi` 和 `raw_csi` 的轴为位置、AP、接收天线、空间流、频点。`aligned_dbm` 为逐链路合成强度，`chain_dbm` 为逐天线读数，`trend` 为覆盖图，`serving` 为当前 AP 下标，`through`、`caution` 和 `valid` 为补算、风险和有无路径。尚未加入网卡增益、设备相位偏置或真实丢包。

复跑时沿用[上轮 Q、C、W、H 与 P 环境](wifinav_wide48_2026-12-26.md)，其中 W 指向已验收的 `wifinav_wide48_20261226.XKffDfaO`。以下从包含本次代码和既有缓存的项目根目录运行。使用原项目 GPU 锁函数，在独立子 shell 中加载，避免覆盖导航目录变量。任务用 0、2 卡各处理一个分片。实际运行从独立部署目录导入同版本工具，首批主解与旋转复算间增加了旋转和穿透补算参数，原方向路径未变。

```bash
J=$(mktemp -d runtime/diagnostics/wifinav_joint_replay.XXXXXXXX)
mkdir -p "$J"/{logs,inputs,margin}
export PYTHONPATH=tools:scripts:src:tests OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
"$H" tools/wifinav_joint_inputs.py "$Q" "$C" "$W" "$J/inputs"
"$H" tools/wifinav_joint_sensitivity.py "$Q" "$C" "$W" "$J/sensitivity.json"
"$H" tools/wifinav_joint_margin.py "$Q" "$C" "$W" "$J/margin" "$J/sensitivity.json"
"$H" tools/wifinav_joint_guard.py "$Q" "$C" "$W" "$J/sensitivity.json" "$J/margin/margin.json" "$J/guard.json"
(
  source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
  trace_part() {
    local card=$1 stage=$2
    shift 2
    date +%s > "$J/logs/$stage$card.start"
    gpu "$card" tools/wifinav_joint_trace.py "$Q" "$J/inputs" "$J/$stage" --part "$((card/2))" --parts 2 "$@" > "$J/logs/$stage$card.log" 2>&1
    date +%s > "$J/logs/$stage$card.done"
  }
  for card in 0 2; do
    (
      trace_part "$card" trace
      trace_part "$card" fixed --repair "$J/trace"
      trace_part "$card" rot --rotate
      trace_part "$card" rotfixed --rotate --repair "$J/rot"
    ) &
  done
  wait
)
"$P" tools/wifinav_joint.py "$J"
"$P" tools/wifinav_joint.py "$J" --rotate
"$P" tools/wifinav_joint_audit.py "$J"
```

本机 `runtime/reports/wifinav_joint_20261226/` 内用单独实测脚本准备 `real/` 与 `hw/`，将 `margin/margin.json` 放在报告根目录。复用 `inputs/`、`packets/`、`sensitivity.json`、`guard.json` 和 `audit.json` 运行 `PYTHONPATH=tools:scripts:src python3 -B tools/wifinav_joint_view.py runtime/reports/wifinav_joint_20261226`。用浏览器检查 10 题、各曲线开关和两个异常样例。36 项测试通过。

```bash
PYTHONPATH=tools:scripts:src:tests python3 -B -m unittest test_wifinav_joint_hw test_wifinav_joint_real test_wifinav_joint test_wifinav_5g_spatial_transfer test_wifinav_ax210 test_wifinav_channel
```
