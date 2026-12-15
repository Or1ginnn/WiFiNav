# 2 cm 验证集穿透分量误删排查与续算

2026-12-15，均为北京时间。服务器项目下相对目录 `runtime/diagnostics/wifinav_grid2_20261215/`。离线计算不调用导航模型。前一轮[扩批试验](wifinav_wide_2026-12-15.md)未部署。

## 中断与证据

14:21:17，原 pair 控制进程 98893 记录 halted。Val 的 HY1NcmCgn3n.L1，区间 [169984,171008) 处理失败。GPU 1 的工作进程 98915 抛出 `through component missing`，主进程收到 [None, 1, None]，按原规则关闭同批另外两个子进程。记录见 `run01/failure_batch_98893.log`、`run01/val/attempt_20261215_135412/GPU-0f*.log` 和 `run03b.log`。此异常与独立扩批试验的 OptiX 报错分开。

同卡按原顺序重放该块，1,024 点里有 278 点需要补算，仅零基索引 170932 的穿透分量为空。穿透深度 32、48、64 单点各一次都返回空。直接观察求解器丢弃无效路径之前的值，射线经过 14 次表面交互，系数约为 3.29822×10⁻²¹ + 2.52689×10⁻²⁰ i，系数有限且非零，原有效标记却为假。其模平方约 6.49×10⁻⁴⁰，低于 float32 最小正规数 1.175×10⁻³⁸。该现象符合 GPU 求模时极小数下溢。两组完整搜索独立得到 14 和 8 条去重反射，分别约 −105.05 和 −106.09 dBm。原始诊断见 `through01/first.log`、`through01/diag.log`。

## 修复范围和验收

- 代码 `cd1e5b8`，[运行入口](../../tools/wifinav_through.py)和[回归测试](../../tests/test_wifinav_through.py)。仅在原 32 层穿透计算返回空的接收点，以原坐标、原档位复算一次。仅在复算期间用 float64 的 hypot 复核极小非零复系数的有效性。保留原复系数，恢复后仍要求唯一无反射路径。遇到零值、非有限值、异常幅值或路径缺失仍中止。共享库文件不变，主求解、反射搜索、pair、阈值、AP、导航图和任务均不变。
- 本机和服务器分别执行 `PYTHONPATH=scripts:src:tests python -B -m unittest discover -s tests -p 'test_wifinav*.py'`，各 107 项通过。原 GPU 1 单点复算成功，总 RSSI −105.055433 dBm。另在该卡原 112384 起始的 128 点上回归，clean、primary、hard、powers、echoes、retry、uncertain 全部相同，最大偏差 0 dB，−67 和 −75 两条边界均未翻转。
- `through02/verified.json` SHA-256 为 `ae54d1a81e86d3accbc3e811d2353f7c17dff08c3f6a3cecb080a670fbb79e05`。脚本、单点 NPZ 和原对照块均有哈希。运行配置 `run01/config.json` SHA-256 为 `afafa01bd64b72589460a19223ba2312777882fa4ebcd1f6fac9634bf57c0f7e`。Val 的 `grid.json` 为 `1287f33bd41d08529c8e2ecedeb1ab6b7667ed0791bef17730db34794db6a958`。
- 恢复前重验 167 个原始块，共 169,984 点，包含 34,144 个补算点和 6 个仍标为不确定的点。原始块均保留。新旧分界和逐块凭据见 `run01/through_switch.json`，SHA-256 为 `e8d201d5cab68de0b05043ee179a3d25aa73d6a0aa789584894b8b7c793994a1`。新块记录 recovered 列表与 switch_sha。

## 续算和检查

15:11:33 进入 Val 求解。使用 `start04.sh`、`run04.log`、tmux 会话 `wifinav-grid2-04`、`run01/val/attempt_20261215_151133/`。服务器后台独立运行，原有锁保持生效。检查当前进度可在服务器项目根目录执行

```bash
F=runtime/diagnostics/wifinav_grid2_20261215
cat "$F/run01/status.json"
PYTHONPATH=scripts:src:tests /opt/anaconda3/envs/habitat0.3.0/bin/python -B scripts/wifinav_grid2.py progress "$F/run01"
tail -n 4 "$F"/run01/val/attempt_20261215_151133/*.log
```

状态时间标记阶段开始。进度以已校验的块为准。若再次中断，先核实最新失败原因、进程、锁、卡和新旧块归属。续算使用 start04.sh 和新日志，旧 start01 至 start03 不能识别修复后的块。Val 全量无线场、路线和审计通过后方可进入 Train。

## 生产块复核

15:13:45，GPU 0 完成 [169984,171008) 整块，耗时 129.26 秒。块内 278 个补算点中只有 170932 触发新分支。对应两组反射数为 14 和 8，合并去重后 18，未触发最终不确定标记。与 GPU 1 单点复算相比，七项数组零差。块记录 `run01/val/blocks/HY1NcmCgn3n.L1.000169984.json` 的 SHA-256 为 `02cbf7c253f59e8296ad8635d71adeb6bb305f167810271a943bf352114cd060`，对应 NPZ 为 `c02a4c6d6e248c19b63e1c1aa2c14c7db13da0c08f0eb3f08677f1135a1190ba`。这是原故障回归通过，无法据此推断其他楼层已完成或实测精度已通过。
