# WiFiNav 957 条 VLFM NoSignal 正式评测

## 冻结口径

- 全量采用[已验收的 957 条正式集](objectnav_val_navmesh5_957_2026-11-29.md)。清单 SHA-256 为 `51f7b977f1a5ef0ac52beffd89d015a0d2a08a19b969309c0f68e720821fee4b`。36 场景、74 楼层，源为官方 HM3D ObjectNav v2 `val`。历史 961 条及已保存的 280 条评分单独留档。
- Habitat-Sim 0.3.0、5 cm 水平与垂直导航网格、20 cm STOP 判分门槛。使用开发验收的 [VLFM 执行配置](../../configs/benchmark/objectnav_vlfm_apexnav_pilot.json)，对应 0–5 m 深度、79° 视场、640 × 480 相机、500 个动作上限。配置 SHA-256 为 `1718faa869d63e2d579df916a76768b06a9e675014bd7e923d7bc383af86b81c`。
- VLFM 上游 revision `584ed56008754fde7997d904983607def8328322`。模型收据 SHA-256 为 `a0a45fdb33b4ffbc982a8152934e97b47561c148e0fc2dbfa84b5e71dc8525a2`，PointNav 权重 SHA-256 为 `ecb6f217fad7abed04dea5db36f1a88cf1d49e58943be4d283ba3de64c2ac2c2`。执行提交 `37485fc40edf2f3d8a91fdeaa3bd67cdb7f66287`。
- 策略用 RGB-D、相对位姿与目标类别。导航轨迹出炉后用该层冻结的 AP 和 1.875 cm 采样间距计算沿途的模拟 RSSI。同层越界时按合法轨迹前缀评分，所有失败进入 SR 和 SPL 的分母。分别汇总导航成功、失败和全部任务的弱区暴露。通信达标长度上限留待开发集冻结。

## 预检与启动记录

- 以有效任务数最少、场景名排序的规则冻结首场景 `BAbdmeyTvMZ`，19 条。通过条件为身份和实际配置一致，19 条完整出分，独立 CPU 重放的动作、位姿、碰撞与导航得分一致，以及 19 条合法轨迹前缀均有无线回放。通过后该场景保留在同批中，剩余 35 场景继续执行。
- 已通过 86 项本机测试。服务器 CPU 逐场景加载 36 张网格，确认分辨率和 20 cm 停车口径，复核 957 条起点与正值、精确的同层 SPL 参考。CPU 无线入口以首场景的参考路线和静止位置分别做工程探针，两条均能计算信号。它们只验证流程，正式评分来自 VLFM 轨迹。
- 北京时间 20:18 首次启动未通过 GPU 空闲检查，尚未执行首场景。20:20 同批启动等待器，项目锁已持有。首张 GPU 空闲后执行首场景。通过后四张卡可逐张加入，按预先分配的场景执行。
- 服务器批次目录 `runtime/diagnostics/objectnav_vlfm_20261129_val957/`。冻结登记 `metadata.json` 的 SHA-256 为 `8ec9f23b6d042682bf742d6e2e5cff733b099f976b4bf5579a6cf824fbedfc8b`。CPU 证据 `cpu_preflight.json` 的 SHA-256 为 `d5ed6a108ed449056a6ffa5ed9f2678786fbfcfdeb25bfab2c4596f7c4cc83d4`。启动与等待证据在 `smoke.launcher.log`、`continuation.log` 和 `status.txt`。
- [正式入口](../../scripts/run_objectnav_eval.py) 使用 `--population all --track no_signal --agent objectnav_vlfm_baseline:VLFM --vlfm-apexnav --scene <场景>`，输入为上面的已审计清单。批次的 `continue.sh`、`worker.sh` 与 `batch.py` 保留分配、局部进程生命周期、重试目录、首场景验收和严格汇总入口。全量结果须同时满足 36 场景、957 个唯一任务、退出码 0，以及配置、模型、输入哈希与冻结登记一致。

## 首场景验收

北京时间 20:24，GPU 0 空闲并启动首场景。20:53，19 条闭环、19 条无线回放和 19 条独立 CPU 重放全部通过。所有任务的动作、位姿、碰撞次数和导航得分与原结果一致。真实本地 BLIP-2、YOLOv7 和 MobileSAM 请求均在日志中有 HTTP 200 记录。

- 12 条成功，2 条无效 STOP，5 条耗尽预算。SR 为 63.16%，SPL 为 0.38471。记录 3,658 个动作，801 次碰撞。
- 平均合法轨迹长 10.92 m，平均低于 −67 dBm 的长度 5.57 m，低于 −75 dBm 的长度 3.23 m，最长连续严重弱区平均 1.39 m。NoSignal 在线 RSSI 样本数为 0。
- `preflight.json` SHA-256 为 `aefa424bca0ade42658a78668794b4ef524a123bde0cdb4b7f855fd213c655b8`。首场景结果文件 SHA-256 为 `6ce29d87472826900dc436d1d5526db6419ce9917952caa16459712d34eb68bf`。
- 20:53，通过后同批继续执行其余 35 场景。GPU 0 已执行下一场景，其他卡空闲后逐张加入。首场景纳入最终 957 条。以上数字只来自首场景。
