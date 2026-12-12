# WiFiNav v2 无线参考路线改为 5 cm

2026-12-12。基于[前次 20 条复核](wifinav_v2_route20_2026-12-12.md)，已完成[训练来源 10,000 条](wifinav_v2_train10000_2026-12-12.md)及[官方验证 1,000 条](wifinav_v2_val1000_2026-12-12.md)的离线路线更新。15 cm 文件与历史报告保留。今后按[冻结索引](../../configs/benchmark/wifinav_v2_references.json)读取 5 cm 参考。没有运行 VLFM、训练模型或改动路线决策。无模型 revision。

## 改了什么

- 任务、分区、AP、10 cm 信号格、接收门槛、仿真参数、5 cm Habitat 网格、SPL 距离和固定参考停车点全部复用。规划图沿 Habitat 可通行层按 5 cm 放节点，接入旧图、几何参考线、既有直连候选。训练来源增加 5,338,054 个细网格节点，官方验证增加 1,206,795 个，逐层计数。
- 复用最近格点的模拟 RSSI。在折线上求相邻负责格点的分界，逐区间累计低于 −75、−67 dBm 的距离，未解区两档均计入。每条边的两档风险长度和总长度分别四舍五入到纳米用于排序，报表保留未量化距离。纳米仅用于整数运算。地图分辨率和物理精度没有提高到这个量级。
- 优先减少累计严重风险，再比较累计弱区，最后比较长度。保留原来的无绕行上限规则。先求乐观图最优路线，检查候选边的双向移动、贴地、楼层和原生可走距离，移除不通的连线再求解。保留已验收的原始几何链和连线。未选边不必全部可走，选中路径通过验收时也达到该候选图的下界。另做两轮有界直连提议，使用独立的分阶段标量最短路逐项核对最终代价。只保证给定图、计量规则和固定停车点下最优。
- 初版 c77302f 仍漏掉抽签 06 的直连。6025b76 将上次整套直连挑战纳入每条任务，不读取样本编号或好坏。b74fca1 把确定不可行的直连提前排除。pilot02 与 pilot03 路线和指标逐条一致，06 全程达标路长由 2.014 m 降至 1.998 m。正式批次只用 b74fca1，逐条核对 pilot03 和正式批次中 20 条的输出完全相同。查验中未按结果换样。
- 4c1dc10 重新读取几何、路径、无线格和指纹，验证选路节点坐标、路线通行、起终点、参考停车资格、SPL 参考值继承及信号计量。全部 11,000 条通过。797036e 提供只读接口和本机报告。新入口已核实读回两组全部任务。每行保留 scene、row、floor、partition、route 和新旧指标，不把离线参考、信号图或 AP 真值传给机器人。

## 同一计量方法下的比较

固定同一个终点，用格点分界复量两条路线，保守地将未解段计入风险。达标指最长连续严重风险 ≤ 2 m。

| 指标 | 训练来源 15 cm → 5 cm | 官方验证 15 cm → 5 cm |
| --- | ---: | ---: |
| 平均累计严重风险（m） | 1.082 → 1.015 | 0.764 → 0.718 |
| 平均累计弱区（m） | 1.842 → 1.806 | 1.365 → 1.326 |
| 平均路长（m） | 6.807 → 6.947 | 6.517 → 6.602 |
| 平均未解路长（m） | 0.489 → 0.472 | 0.314 → 0.308 |
| 达标条数 | 8,866 → 8,941 | 920 → 924 |
| 转达标 / 转超限 | 75 / 0 | 4 / 0 |
| 超限中受未解段影响 | 948 → 896 | 68 → 65 |
| 达到几何距离两倍的条数 | 207 → 262 | 19 → 27 |
| 严重风险至少减少 0.5 m | 162 | 6 |
| 路长至少增加 1 m | 438 | 32 |

**注意分母和旧版记录。** 原版中点采样得到 8,875/10,000 和 920/1,000。仅改变计量，旧训练来源有 9 条从达标改为超限。直接对比旧存档和新版的训练结果，72 条转达标，6 条转超限，净增 66 条。6 条都来自 iigzG1rtanx，原计量约 1.994 m，旧线按边界重测约 2.002 m，新线约 2.004 m。新线按 1.875 cm 和 0.46875 cm 再采样，相对分界算法分别有 8、0 条训练来源判定变化。官方验证两档均无变化。

**灰区和绕行。** 75 条训练来源转达标中，10 条能用原已知信号确认先前超限，5 条新旧都没有未解段。官方验证 4 条中 3 条原判定受灰区影响，只有 HY1NcmCgn3n 源行 9 全程有值，最长连续风险 3.141 → 1.890 m，路长 13.290 → 13.577 m。不能据此推断真实网络表现或机器人成功率。

训练来源 12 条、验证 1 条增加至少 1 m 路长，两档风险各自的改善都不到 1 cm。其中 7 + 1 条的改善各自不足 0.01 mm。严格优先级可能放大极小的边界差异，例如 S7uMvxjBVZq 源行 17481 少约 1.3 mm 严重风险却多走 14.74 m。另有明显降低连续风险的长绕行，如 L5QEsaVqwrY 源行 22976 从 2.62 m 降至 1.12 m，路长 3.59 → 25.29 m。保留两类案例，不把绕行一概当作错误。后续若研究优先级容差，仅在训练区另开对照，不覆盖本批定义。

**同一批 20 条。** 两版均 17 条达标，平均累计严重风险 1.333 → 1.277 m，平均总长 5.118 → 5.711 m。可对照 01（长绕行）、06（走近路）、11（严重风险减少）、16（风险和路长均减少）。本机 `runtime/reports/wifinav_v2_route5_20261212/index.html`，20 个场景任务视图、图层和全量汇总已在 1480 与 520 像素宽度检查。报告不上传。

## 产物与复跑

服务器前缀 `runtime/diagnostics/wifinav_v2_route5_20261212/`。源清单和配置见每批 protocol.json，原无线场和场景保留原位。各层 NPZ 为候选图和代价，JSON 为任务级增量边、禁止边和已核验的 route。离线读取应使用 route，不能将候选图直接下发为可行走地图。

| 相对位置 | SHA-256 |
| --- | --- |
| pilot03/manifest.json | `8b6728011a1390171bfebff7e8f38c60707c6f1ccee584c8440bda4cf67b8a19` |
| train01/manifest.json | `93c28f171930f43a1d94420fb1f6e6c86f769f4ad2490e359dd35d6d6267bea7` |
| val01/manifest.json | `d4e1d42d8ef57fe8f9888fc7a48fa9ccf7b61a729e37d89cd57203ecb59d3635` |
| checktrain/audit.json | `5f3e219076f037496adb61e79f788b997c9eab66caa6dbdc31cfefb7e2eb7982` |
| checkval/audit.json | `ef1729aa00d7ff8dbadafc731c4e429a7cf7dc466d0758c1214d066322054554` |
| paired20.json | `767ba00141b52305ab4feb108d2a7da8099695249a7003aaa4bdb10498195a67` |
| 本机 index.html | `e8f34a65f485462bda2e3ad3de904e19c60277d13b45efd4f9a37929d7f8f002` |

于服务器根目录复跑写入新目录，复用 Habitat 0.3.0。原版脚本仍供历史复现。

```bash
export PYTHONPATH=scripts:src CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
py=/opt/anaconda3/envs/habitat0.3.0/bin/python
b=runtime/diagnostics/wifinav_v2_train10000_20261212
v=runtime/diagnostics/wifinav_v2_val1000_20261212
z=runtime/diagnostics/wifinav_v2_route5_repeat
mkdir "$z"
"$py" scripts/wifinav_v2_route5.py "$b" "$z/pilot03" --split train --pilot --workers 19
"$py" scripts/wifinav_v2_route5.py "$b" "$z/train01" --split train --workers 103
"$py" scripts/wifinav_v2_route5.py "$v" "$z/val01" --split val --workers 36
"$py" scripts/audit_wifinav_route5.py "$z/train01" "$z/checktrain" --workers 64 --pilot "$z/pilot03"
"$py" scripts/audit_wifinav_route5.py "$z/val01" "$z/checkval" --workers 30
"$py" scripts/export_wifinav_route5.py "$z/checktrain" "$z/checkval" "$z/paired20.json"
```

将 paired20.json 放在本机独立的审阅目录后，用 `python3 scripts/render_wifinav_route5.py paired20.json index.html` 指定实际输入和新文件路径。读取冻结批次用 `scripts/wifinav_v2_references.py train` 或 `val`，原版读者需明确切换入口。
