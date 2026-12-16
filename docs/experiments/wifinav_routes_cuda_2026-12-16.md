# WiFiNav v2 · 2 cm 验证集路线恢复与显卡对照

2026-12-16，北京时间。目录均相对服务器 `~/WiFiNav/runtime/diagnostics/wifinav_grid2_20261215/`。本次是离线参考路线生成，无模型或策略推理。

## 验证集信号图已完成

22:33:11 进入信号图检查，22:35:00 转到路线计算。核对 `run01/val/manifest.json`、75 个楼层文件的哈希及有限值，36 个场景、1,000 条任务、7,405,555 个采样点。严重弱信号点 1,739,519 个，仍标记不确定的有 1,948 个，其中 321 个带 through 标记。有数值不代表物理传播已完全确定。继续检查不确定点对路线判定的影响。

| 文件 | SHA-256 |
|---|---|
| run01/config.json | afafa01bd64b72589460a19223ba2312777882fa4ebcd1f6fac9634bf57c0f7e |
| run01/pipeline.json | aa54a912bb521ef1f5782b0bec383df084d522e10e495786ee4b1131d71a0d08 |
| run01/val/grid.json | 1287f33bd41d08529c8e2ecedeb1ab6b7667ed0791bef17730db34794db6a958 |
| run01/val/manifest.json | e8386e64d01e7a6c318981cba8d8df5d1096ef7f58a056fa375e1781cd7e51b9 |
| run01/val/navigation_cuda01/method.json | 7031ca23c907bc2708a3577889e95cf1f9c8cee6d89c7a4c71f167f05e631e58 |

## 旧任务停止出结果的原因

- `run04b.log` 和 `run01/failure_through_452415.log` 记录了路线复算断言失败，位置为 `scripts/wifinav_continuous_audit.py` 第 90 行。进程池在退出时等待已分配的任务，导致状态仍显示 routes。确认归属后只中断该旧批次剩余的 665371、665374 两个工作进程，23:21:23 旧控制器退出。保留 `run01/val/navigation/`，其中 19 层已落盘，未混入新版本。
- `routecheck01.log` 和 `routecheck02.log` 在 LT9Jq6dN3Ea.L3 源行 11 复现同一断言。长度同为 4.71308 m，但按 5 cm 恢复规则复核时最长连续严重弱区达 2.89404 m，超过 2 m。第 27 段 140661 → 893 的两个方向在信号边界上出现差异，反向多出约 1.57×10⁻¹⁸ m 的弱区，重置了恢复计数。旧主日志未记录源行，不能据此排除其他故障。
- `af91df3` 统一按端点 x、z 字典序求交，再按行进方向读取。仅合并相对路段长度不超过 16 倍双精度机器精度的碎片，长度归还最长区间。保留真实短弱区。原始任务、起终点、AP、RSSI、2 cm 网格、−75 dBm、连续 2 m 上限、5 cm 恢复和超限时的搜索规则均不变。

## 单层实测

使用原图 173,194 个节点和 808,850 条边。双精度 CUDA 批量计算短边的信号区间，791,550 条走显卡，17,300 条候选点过多的边走 CPU。对同一批边改用 CPU 原生实现，两图完全一致。显卡构图 16.30 秒、CPU 构图 16.22 秒，含邻域查询和 Python 建图，未观察到显卡单独提速。显卡只在建图阶段有间歇性计算。

`62d4812` 将可行性查询和反向 Dijkstra 复核改为 C++，保留原正向 A*、Habitat 通行检查和按坐标逐段重新积分。该源行的搜索与校验从 21.78 秒变为 5.92 秒，两个版本的完整输出相同。新路线 4.69837 m，按恢复规则的最长连续严重弱区 1.86793 m，重复节点 1 个。规则允许经过同一节点，此例不足以证明所有路线均无绕行。计时仅供该样例对照。

| 证据 | SHA-256 |
|---|---|
| routegpu01/probe.log | a5487c7afd1f06f42a1ceec2662aaa64c729e30b6a4a7e0813804ba346a091ab |
| routegpu01/row11.json | 6d01aea60cadec79039d7d1e6e01c4f893f82365e0a669fe0653166420978783 |
| routegpu01/native.log | 9b1c48d025180b75c54edc1a36fb57fd2a85914a270b891781494374ddf92aeb |

本机及服务器各通过 111 项测试，包含 600 组固定随机图搜索对照。服务器 `routegpu01/tests.log` 保存结果。`routegpu01/recheck.py` 为两次探针整理后的只读复核入口，做过语法检查。仅在 GPU 空闲时单独复核。运行环境为已有 Habitat 0.3.0，在项目根目录执行。

```bash
export PYTHONPATH=tools:scripts:src:tests OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
py=/opt/anaconda3/envs/habitat0.3.0/bin/python
F=runtime/diagnostics/wifinav_grid2_20261215
"$py" -B -m unittest discover -s tests -p 'test_wifinav*.py'
CUDA_VISIBLE_DEVICES=0 "$py" -u -B "$F/routegpu01/recheck.py"
```

## 临时并发和 CPU 计时

23:29:27，`7ad65d7` 的 `tools/wifinav_val_parallel.py` 在同一主队列与项目锁下给三卡各增加 12 个工作进程，瞬时合计 15/15/14。按原排序只接尚未启动的队尾 36 层，保留 8 个楼层的间隔。复用 `62d4812` 的同一计算函数、上下文和算法，先写 `parallel05/work/`。复核图和结果哈希及行号后，使用 Linux 原子重命名拒绝覆盖已有文件，最后交付完成标记。主进程仍需检查这些文件并独立复算。服务器通过 113 项测试，本机通过 112 项，跳过 Linux 专用的重命名测试。

`parallel05/schedule.json` 的 SHA-256 为 `1d08b3b1ad07fd65a25b0a47dae86da773f07943b95653ba469e3201ac9758a2`。`run05_parallel.log` 记录 36 层 361 条全部提交，辅助进程已退出。23:31 主队列仍运行，累计核对 52 层、597 条结果的哈希及行号，包含原故障层 17 条。各层大小不同，不能直接按完成数推算全程提速。

`routegpu01/profile.py` 在主批次外复用 LT9Jq6dN3Ea.L3 的图，单进程重放源行 11、1、3，逐条与生产结果相同。`routegpu01/profile.log` 的 SHA-256 为 `9c2398756fadc82fcd8cf8932bf8b3b2f4e835dffd4e5c3e9c6a518d09d33bba`。不计共享构图，三条耗时分别为 7.10、0.36、12.01 秒，合计 19.47 秒。正向搜索 12.86 秒，反向复核 3.35 秒，两项合计 83.2%。Habitat 物理检查约 0.32 秒。其他计时包含嵌套调用，不直接累加。未用此样例推断全量瓶颈或更换搜索规则。

## 运行与验收

23:21:34 启动 `start05.sh`，会话 `wifinav-grid2-05`，初始 PID 680103，日志 `run05.log`。沿用两把项目锁及 run.lock，使用 0/1/2 三张卡与 8 个工作进程。首次运行未改共享环境。新路线写入 `run01/val/navigation_cuda01/`。确认 `.done` 对应的 JSON 和图哈希后再计数。整个楼层最后一个任务通过后才会写出该层完成标记。

先按 75 层、1,000 条核对源行、起终点、SPL 参考长度和路线复算。还要核对源行 11 与探针结果一致。若不确定点改变判定，保留 summary 并暂停。只有通过全量验收并写出路线 manifest 才允许进入 Train。旧 `navigation/` 和无线图 manifest 均不能作为新版路线通过的依据。

23:23 现场抽查首个完整楼层 yr17PDCnDDW.L2，显卡处理 1,051,536 条边，CPU 补算 23,835 条。以单独进程读取完成标记、图、源行和信号图，7 条路线复算通过。此时 Val 仍在运行，Train 尚未开始。
