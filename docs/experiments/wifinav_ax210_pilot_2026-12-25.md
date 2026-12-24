# AX210 同帧样本核验与 5.21 GHz 双天线试算

2026-12-25。提交 `c77047a68898c4c2ffc08219e1a4b6c91385a072`。参见[硬件比较、实机对时与仿真选型](../references/wifinav_go2_wireless_2026-12-25.md)。本轮没有训练模型、采购、安装驱动或运行机器人。两组证据分别来自历史公开文件和项目计算，不是同一环境的实测仿真配对。

## 历史样本

来源为 [CSIKit 的 Intel 文件](https://github.com/Gi-z/CSIKit/tree/d2705ab65d179732ec53627469371f23b34e0d7f/CSIKit/data/intel)和[FeitCSI 文件](https://github.com/Gi-z/CSIKit/tree/d2705ab65d179732ec53627469371f23b34e0d7f/CSIKit/data/feitcsi)。[专用阅读器](../../tools/wifinav_ax210_examples.py)核验帧长度、版本、设备号、带宽和维度，只输出聚合统计。它按该样本的 PicoScenes v1 容器、RxSBasic v3 和 CSI v4 解读，依据 [PicoScenes 字段定义](https://ps.zpj.io/manual/matlab.html)和 [CSIKit 的版本化解析器](https://github.com/Gi-z/CSIKit/tree/d2705ab65d179732ec53627469371f23b34e0d7f/CSIKit/reader/readers/pico)。仅核查历史格式，不作为新网卡的实时驱动。

| 文件 | AX210 记录 | 同帧两链 CSI 均非空且有总及两路强度 | NonHT 52 频点 | HT 56 频点 | 基础时间戳为零 |
|---|---:|---:|---:|---:|---:|
| rx_7_211206_160817.csi | 8,969 | 8,969 | 8,701 | 268 | 268 |
| rx_7_211206_160935.csi | 8,028 | 8,028 | 6,872 | 1,156 | 1,156 |

设备号 0x2100，中心 2,412 MHz，带宽 20 MHz，1 STS × 2 RX。两份文件合计 16,997 条，全部 1,424 条 HT 的基础 Timestamp 为零。此结果不能外推到新驱动或 VHT。新采集要核对主机 SystemTime、时钟原点、同步偏差与重启。文件中存在记录不等于知道发送总帧数，不能据此给出收包率或时间对齐成功率。

另读 `VHT80_5500.csi` 的 FeitCSI 头和长度，40 条均有两路非零强度字段，2 RX × 1 TX × 242 频点。该文件不提供足以确认 AX210 型号的证据。不同工具的原始单位和格式不能互换。原始文件未入库。

```bash
T=$(mktemp -d)
git clone --no-checkout https://github.com/Gi-z/CSIKit.git "$T/CSIKit"
git -C "$T/CSIKit" checkout d2705ab65d179732ec53627469371f23b34e0d7f -- CSIKit/data/intel/rx_7_211206_160817.csi CSIKit/data/intel/rx_7_211206_160935.csi CSIKit/data/feitcsi/VHT80_5500.csi
python3 -B tools/wifinav_ax210_examples.py "$T/CSIKit/CSIKit/data"
```

## 受控试算

[硬件配置](../../configs/wireless/go2_ax210_vht80_pilot.json)与[接收器](../../scripts/wifinav_ax210.py)独立于 AP47。将场景频率设为 5.210 GHz 后重新求解，未复用 5.54 GHz 路径系数。固定 bCPU9suPUw9.L1 的 AP 42，在原方向和竖直轴转 90° 两组中，建筑、AP、接收点和天线基线同步转动。先按 60 点条纹剖面、再按 18 点极端跳变剖面分开统计 76 条相邻边。Sionna RT 2.2.0，LLVM CPU，固定种子 86，20 万条射线、深度 12、批量最多 8，保持上轮焊接、反射、穿透与劈形绕射。尚未修改统一 12 cm 混凝土材料，没有接收机校准。

| 方向 | 有射线路径的位置 | 理想 CSI 形状 | 2 cm 差值 ≥10 dB | 最大差值 |
|---|---:|---|---:|---:|
| 原方向 | 78/78 | 78 × 2 × 1 × 242 | 7/76 | 21.47 dB |
| 转 90° | 78/78 | 78 × 2 × 1 × 242 | 4/76 | 20.52 dB |

同点绝对差中位数 1.65 dB，P95 为 11.59 dB，最大 19.21 dB。两段分别有 16/60、13/18 点差值超过 3 dB。上轮异常位置 (296,200) 到 (297,200) 的功率这次从 −69.79 到 −91.26 dBm，转向后从 −72.71 到 −72.04 dBm。两组均只能作为特选剖面诊断。数值一致性仍不合格，不能推断全部场景有相同比例的错误。

对每个接收位置复核两种聚合顺序，按完整 CSI 求平均与先求分链再平均的差异小于 1e−9 dB。这仅验证内部数值一致性。未施加 SNR 门槛，−91.26 dBm 对应的理想 CSI 不能视为真实可收到的包。原四天线定位器和网格评分逻辑均未更改。

## 复算入口

基于服务器 `~/WiFiNav` 的 `96bdaab` 和[已隔离的载频复算目录](wifinav_fc_scene_2026-12-24.md)。沿用 [wave06 环境](wifinav_ap47_val1000_2026-12-21.md)，先设置 AP47 的 PYTHONPATH、Sionna 解释器 R、载频目录 D，T 为本次代码根目录。J 使用新建的私有内存盘子目录。实际以两个低优先级进程运行，未动三张项目卡和其他用户的卡。

```bash
J=$(mktemp -d /dev/shm/wn-ax210.XXXXXXXX)
cp "$T/tools/wifinav_field_transect.py" "$J/"
cp "$T/configs/wireless/go2_ax210_vht80_pilot.json" "$J/nic.json"
export HOME="$J" TMPDIR="$J" XDG_CACHE_HOME="$J" CUDA_VISIBLE_DEVICES=''
export WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONPATH="$J:$D/code/scripts:$D/code/tools:$PYTHONPATH"
for k in 0 1; do
  nice -n 19 "$R" -P -B -u -c 'from wifinav_field_transect import run
from pathlib import Path
import sys,json
d=Path(sys.argv[2])
run(Path(sys.argv[1]),d,200000,120,1,0,0,1,0,int(sys.argv[3]),2,nic=json.loads((d/"nic.json").read_text()))' "$D/floor" "$J" "$k" > "$J/nic$k.log"
done
```

服务器归档 `runtime/diagnostics/wifinav_fc_scene08_20261224_run01/ax210_pilot_1225.zip`，两份逐径输出、两份日志、脚本与配置共 6 项。服务器与本机 SHA-256 同为 `235e33ee9e878e3f63544364b3ac2f8eb2d0fd15bd69de4efeb83289bcd5d657`，已逐项核对并清理本轮服务器临时目录。以下命令在本机项目根目录执行。

```bash
A=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/ax210
unzip -n "$A/ax210_pilot_1225.zip" -d "$A"
PYTHONPATH=tools:scripts python3 -B tools/wifinav_ax210_report.py "$A"
PYTHONPATH=tools:scripts:tests python3 -B -m unittest test_wifinav_ax210 test_wifinav_rotation test_wifinav_ray_union test_wifinav_channel
```

本机 A 中有 `examples.json`、`pilot0.npz`、`pilot1.npz`、`result.json`、`index.html`、`preview.png`。18 项测试通过。已用离线 Chromium 复核两方向、剖面切换、末端格点和窄屏展示。仅提交程序、配置、说明和汇总数据。
