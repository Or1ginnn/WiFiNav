# ApexNav 公开评测参数在 WiFiNav 上的 VLFM 小批验收

2026-11-29，在 WiFiNav 的固定 20 条 HM3D ObjectNav v2 `train` 开发任务上运行冻结 VLFM。20 条来自原审阅清单的 5 个场景，每个场景 4 条，先验收、固定样本和网格再启动闭环。实验验证在 WiFiNav 上接入公开评测参数，任务分母及单层规则属于 WiFiNav。ApexNav 的 63.6% 使用公开 V2 `val`，参照该数字需要对齐数据清单和实际生效的运行设置。[ApexNav 表 I 与实验设置](https://arxiv.org/html/2504.14478#S5)

## 冻结口径

| 项目 | 本轮设置 |
| --- | --- |
| 组件 | Habitat-Sim 0.3.0、冻结原版 VLFM、NoSignal |
| 相机与深度 | 640 × 480、79°、相机高 0.88 m、深度裁剪并归一化至 0–5 m |
| 动作 | 每条最多 500 个动作。前进 0.25 m、转向 30°、关闭贴墙滑动。保留 VLFM 自主 STOP |
| 停车评分 | 主口径 20 cm，对**相同动作和位姿**复算 10 cm。均要求同层合法视点、原实际 STOP，SPL 共享同一份经过验收的参考路径 |
| 单层 | 捕获时以起始层固定高度带为停止边界，评分时核对所有实际位姿和导航表面，发现首个违反单层的位置便评分此前的合法前缀 |
| 网格 | 复用五个原装 HM3D NavMesh，垂直 20 cm、水平 5 cm，烘焙尺寸为高 1.50 m、半径 0.10 m。相机和运行时机器人参数为高 0.88 m、半径 0.18 m。两项尺寸各指不同环节 |
| 无线 | 冻结 VLFM 在线输入仅有 RGB-D、目标类别和相对位姿。事后模拟无线回放使用开发审阅每层的 AP-01 |

配置沿用 ApexNav 公开 V2 YAML 的深度、预算、运动和主停车阈值，实际执行由 WiFiNav 的 VLFM 闭环入口完成。沿用 VLFM 的四类动作和自主 STOP，公开 ApexNav 评测脚本的最后一步强制 STOP 与目标楼层预判均属于它自身的执行入口。该 YAML 也未单独指定网格，本轮记录已实际读取的五个原装网格指纹。上一轮独立构建的 5 cm 网格留作几何诊断。[固定版本 YAML](https://github.com/Robotics-STAR-Lab/ApexNav/blob/049971b613fcd2554b034bd4a853d79cc1e61613/config/habitat_eval_hm3dv2.yaml) · [ApexNav 执行入口](https://github.com/Robotics-STAR-Lab/ApexNav/blob/049971b613fcd2554b034bd4a853d79cc1e61613/habitat_evaluation.py#L318-L359) · [WiFiNav 配置](../../configs/benchmark/objectnav_vlfm_apexnav_pilot.json)

## 实测结果

20 条全部闭环完成，启动器退出码为 0。CPU 评分验证任务、模型、实际加载的网格和原始轨迹身份，20 条各产出两套评分。捕获到 3,060 个实际动作、354 次碰撞，单条合法轨迹前缀平均 16.63 m。两套判分使用相同轨迹和长度。

| 评分口径 | 成功率 | 平均 SPL | STOP 位置不合格 | 越层 | 步数用尽 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20 cm，主口径 | 9/20（45%） | 0.22699 | 5 | 4 | 2 |
| 10 cm，同一轨迹复算 | 4/20（20%） | 0.10402 | 10 | 4 | 2 |

5 条任务只因放宽阈值而改判，最终停车位距离最近合法视点约 10.03 至 15.72 cm。逐项为 `g7hUFVNac26:34162`、`DBBESbk4Y3k:4341`、`vDfkYo5VqEQ:25302`、`vDfkYo5VqEQ:17770`、`vDfkYo5VqEQ:9582`。

### 同任务的历史配置对照

保留任务、仿真版本和导航网格，读取 100 条版本对照中同一组 20 条的 0.3.0 原始轨迹。CPU 按本轮两套阈值重算，10 cm 的历史得分逐任务复现。两种深度是各自闭环的结果，小样本只作诊断。

| 推理深度范围 | 10 cm 成功 / SPL | 20 cm 成功 / SPL |
| --- | ---: | ---: |
| 既有 0.5–5 m 轨迹 | 6/20 / 0.13695 | 10/20 / 0.26879 |
| 本轮 0–5 m 实跑 | 4/20 / 0.10402 | 9/20 / 0.22699 |

在 20 cm 口径，九条历史成功任务继续成功，一条盆栽任务 `hWDDQnSDMXb:46717` 由成功变为越层。观察到的成功率差异主要取决于停车门槛，本轮未观察到切换到 0–5 m 深度带来的成功数增加。

### 无线轨迹复算

对 20 条合法轨迹前缀使用固定 AP-01、同一多墙模型和 1.875 cm 采样间距，信号均可用。以 20 cm 主口径分组，9 条成功轨迹平均累计 2.14 m 低于 −75 dBm，平均最长连续严重弱区 1.36 m。11 条失败前缀对应 7.86 m 和 3.24 m。这些是无 RSSI 输入基线的暴露描述，失败前缀与完成轨迹的长度和终止条件不同。

**验收结论。** 公开参数在 WiFiNav 开发集上的 VLFM 基线接入和轨迹判分已通过。45% 对应固定开发清单，后续冻结正式协议时仍须统一网格、任务和停车规则。961 条正式集继续暂停。

## 复跑与产物

- 执行提交 `3d8cb8f709826ad821d30e2b8988c355f568ac61`，开发源清单 SHA-256 `3f3034ece428556e27134aa16363b39da052e724a03b88d5757dae2219a3c7f0`，冻结任务 SHA-256 `2ce470e286bc8f63d558b3ac2f92c851a15d3777264384914c8cb1956fcd9fc8`。固定的场景为 `g7hUFVNac26`、`j2EJhFEQGCL`、`DBBESbk4Y3k`、`vDfkYo5VqEQ` 和 `hWDDQnSDMXb`。
- 本轮配置 SHA-256 `1718faa869d63e2d579df916a76768b06a9e675014bd7e923d7bc383af86b81c`。原 ApexNav YAML SHA-256 `77fc3938a4b65729d65e44560e225e80a5a0639d26089d21986446b7e767dc1a`。
- 冻结 VLFM revision `584ed56008754fde7997d904983607def8328322`，感知权重 receipt SHA-256 `a0a45fdb33b4ffbc982a8152934e97b47561c148e0fc2dbfa84b5e71dc8525a2`，PointNav SHA-256 `ecb6f217fad7abed04dea5db36f1a88cf1d49e58943be4d283ba3de64c2ac2c2`。
- 服务器批次 `runtime/diagnostics/objectnav_vlfm_20261129_apex20/`。网格、相机、模型和代码冻结在 `results/metadata.json`，SHA-256 `22d6a1d77e819f5fa8e0a0c0d1b53c5c1dec6fe0a42f424303164555def605ac`。原始轨迹逐条保存在 `results/0.3.0/`。首次启动及显卡分配见 `launch.sh`、`worker.sh` 和 `launch_scripts.sha256`。
- [运行脚本](../../scripts/run_objectnav_apex_pilot.py) 依次使用 `--preflight`、`--scene` 和 `--score`，通过 `--batch` 指定同一个新批次目录。评分用 CPU 读取原始闭环轨迹，逐任务复算两套 STOP 阈值。
- 导航评分 `results/summary.json` 的 SHA-256 为 `833a1ae1665ff5cd36e7871d761f582bd0a3edabc65bd119187b838e7a9bd45b`，逐任务分数与轨迹 `results/results.json` 的 SHA-256 为 `3320ec9316f5d18beaefc74040e4696d00eccc2dd66e04743c71adb2edffb126`。
- 历史同任务评分 `prior_depth_replay.json` 的 SHA-256 为 `c58b8a475f49fe3db30374f75c820866b3b950d5ddabee2ed3cca2763e39a63f`。无线复算 `radio_replay.json` 的 SHA-256 为 `78c15f11ec5ba059b4b15622c1e63c8afd9fafb883474c07c48174f1bce358e9`。两份复算各有同名脚本。
