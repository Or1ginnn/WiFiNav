# WiFiNav 5 cm 正式集迁移与审阅

## 冻结口径

- HM3D ObjectNav v2 官方 `val` 全部 36 个场景和 1,000 条源任务提取自已验收版本。主集只迁移原正式清单内新网格仍合格的 957 条。4 条起点偏移超过 2 mm 的任务记作迁移排除。原 39 条排除记录保留，其中新网格有同层路径的条目仍为候选。原有任务和产物继续归档。[迁移审计](objectnav_val_navmesh5_audit_2026-11-29.md)
- 使用 Habitat-Sim 0.3.0，水平和垂直网格均为 5 cm，烘焙机器人高 0.88 m、半径 0.18 m、最大爬升 0.20 m。保留官方起点平面坐标、朝向、类别及候选视点。评测 STOP 主阈值为 20 cm。新 SPL 参考对所有合法同层停止视点求最短距离。无线路线使用同一任务的固定起点和参考 STOP。
- 每层一个 AP。旧 AP 通过新网格同层、净空和物理楼层检查时保留。其余用原中心距离顺序重新选出首个满足条件的 AP。沿用多墙模型和 −67/−75 dBm 门槛。图上先比较严重弱区长度，再比较全部弱区长度，最后比较总路径长度。
- 输出在服务器项目的独立运行目录。HTML 在本机生成，使用固定种子按通信类型分层抽取 20 条，同时兼顾场景、楼层和目标类别。报告保留 Habitat 场景纹理、热力图、覆盖边界、两条参考路径、路线信号曲线及计算方法。

## 验收结果

**全量迁移通过。** 957 条全部对应旧清单中的原任务，且恰好只排除四条起点偏移任务。原始 1,000 条记录全部保留，包括 28 条旧无同层参考、11 条旧起点不合格和 4 条本轮起点偏移。构建在服务器以 CPU 完成，未运行导航闭环。

| 项目 | 实测结果 |
| --- | --- |
| 覆盖规模 | 36 场景、74 楼层、957 条单层任务、6 类目标 |
| SPL 参考 | 957/957 精确，独立用正式评分入口重算通过 |
| AP 与 RSSI | 每层一个 AP，保留 39 个原坐标、重选 35 个。全部覆盖图重新生成 |
| 无线路线 | 1.875 cm 和 3.75 cm 两种采样分别求解并复验 957 条。所有 RSSI 数值有效，两种独立求解方法校核图上代价，另独立检查实际路段与楼层 |
| 通信类型 | 263 条几何路线全程达 −67 dBm，13 条换路后全程达标，681 条换路后仍有弱区 |
| 选路差异 | 181 条同时达到双采样间距下的 0.50 m 变化门槛 |

本地 HTML `runtime/reports/objectnav_val_navmesh5_957_review_20261129/index.html` 包含 20 条，来自 15 个场景的 20 个不同楼层，覆盖全部六类目标。四类通信情况各 5 条。Chrome 逐条点击确认地图和信号指标更新，验证了计算方法标签页、覆盖边界开关和分层筛选的选项。截图为同目录的 `preview.png`，浏览器验收为 `browser-check.json`。报告的样本编号只用于审阅，论文统计继续使用 957 条。

## 产物及复跑

- 执行提交 `feb36d8ad3e4d0d2bacf72e81d668b1437c3f911`。原清单、迁移审计和执行配置的 SHA-256 记录在新批次的 `inputs.json`。
- 服务器正式候选 `runtime/diagnostics/objectnav_val_navmesh5_957_20261129/`。运行过程和日志保存在同级 `objectnav_val_navmesh5_957_20261129_run/` 与批次内的 `attempts/`。
- [构建入口](../../scripts/rebuild_objectnav_val_navmesh5.py) 按 `--prepare`、`--build`、`--finish` 顺序执行。导航网格和几何优化使用现有 Habitat CPU 环境。射线使用项目中现有的 CPU LLVM 环境，并仅对进程加载系统的 C++ 动态库。每场景的图通行性可按任务独立分区验证，合并时检查共享楼层和所有任务键。
- 正式清单 SHA-256 `51f7b977f1a5ef0ac52beffd89d015a0d2a08a19b969309c0f68e720821fee4b`，独立审计 SHA-256 `19b9c2a6be684e091ae92deae804882239a76ae0f402cbfe782eb3dd56c63aa6`，SPL 参考审计 SHA-256 `5a7acc78adc1a277d1968b8ff9ddd89cc163733b85cd681215e2290bcb931506`。
- 本机 HTML 的 SHA-256 为 `ea02400848e47cdffddccada5d6b56d75465f052fc829b7b8be72df4f06ad407`。渲染命令用 `scripts/render_objectnav_ap_smoke.py --benchmark-manifest <manifest> --benchmark-review-count 20 --output <index.html>`，读取正式清单及抽样涉及场景的三份路线和无线产物。

## 网格对比视频

审阅报告顶部新增「20 cm 与 5 cm 对比视频」。同一条官方 `train` 找电视任务 `ggNAcMh8JPT:19368` 使用同一相机、机器人尺寸、5 cm 横向网格和 108 个已记录动作。两侧各捕获 109 帧 RGB，逐步复现归档位姿，最大误差为 0 m。俯视轨迹共用同一比例，最大水平偏差小于 0.1 cm。该例用于解释垂直网格对停车判分的影响，正式 `val` 的 957 条和原有 20 条审阅数据均按原配置保留。

| 结果 | 20 cm 垂直网格 | 5 cm 垂直网格 |
| --- | ---: | ---: |
| 停车点 Y 坐标 | −2.4825 m | −2.6322 m |
| 到最近合法停车视点的距离 | 15.57 cm | 4.18 cm |
| 历史诊断使用 10 cm 停车阈值 | 未通过 | 通过 |
| 实际行走长度 | 14.50 m | 14.51 m |
| 碰撞 | 0 | 0 |

正式评测使用 20 cm 停车阈值。回放复用 Habitat-Sim 0.3.0 的单张 GPU，模型推理请求为 0。原动作来自网格小批的已归档固定动作诊断。其执行提交为 `8ac59f9801239d3bb65135aefeb6e9f05c952fd6`，VLFM revision 为 `584ed56008754fde7997d904983607def8328322`，来源 manifest SHA-256 为 `7d70498a3452c6b6e272f6e033ecb6b341f9d0f66fb1b5403c66dbcec09d3dec`。

- 服务器重放目录 `runtime/diagnostics/objectnav_navmesh_video_20261129/`。执行基础提交 `313ea31ff70f4438706f00066bb9fa67d9ef6873`，拷入 runtime 的采集脚本 SHA-256 `9c76430556870edaf6892d6a75b1fc62163fb968959facc1894801334916237a`。证据 `rgb/capture.json` 记录两份 NavMesh、配置和固定动作原始证据哈希，文件 SHA-256 `68d84761e3e691fbee37ef214382ad89c17dea8bbc826f872a72c08a4b9e9986`。
- 复现使用 [采集入口](../../scripts/capture_objectnav_navmesh_comparison.py) 的 `--batch <两种网格的小批结果目录> --output <项目 runtime 下的输出目录>`，然后在本机以 [合成入口](../../scripts/render_objectnav_navmesh_comparison.py) 的 `--capture <采集目录> --output <MP4> --font <CJK 字体> --ffmpeg <FFmpeg 路径>` 合成。HTML 生成命令追加 `--navmesh-video <MP4>` 将视频嵌入 HTML。
- MP4 和交互式 HTML 在本机 `runtime/reports/objectnav_val_navmesh5_957_review_20261129/`，视频文件 `navmesh_20cm_vs_5cm.mp4`，24.67 秒，1600 × 1000，24 fps。FFmpeg 解码 592 帧通过。Chrome 以本机文件打开，20 条任务交互、三栏键盘切换、视频播放、跳到第 22 秒及离开视频页自动暂停通过。证据为同目录的 `video-browser-check.json` 和 `video-preview.png`。
- 视频 SHA-256 `d0090e10ac0e8294d3018a3da578ba76f90671d76b787bed37d28fd19f04a217`，带视频 HTML SHA-256 `3fb8a53a793e8097d7a834dde02479b7a3a9c0f61051178eb90e2f8003ddd2e7`。抽样及地图的 JSON 数据与原网页逐字节一致，嵌入视频也与单独的 MP4 逐字节一致。

### 停车高度对比

根据用户审阅，在同一段回放结尾约 22 秒处新增侧视放大图和停车距离条形图。两侧第一视角使用同样的 640 × 480 相机和场景纹理。20 cm 与 5 cm 指导航网格的垂直步长。实测两侧停车点的 X、Z 坐标完全相同，Y 坐标相差 14.97 cm。侧视图依据 `rgb/capture.json` 的已验收位姿绘制，条形图展示原诊断结果。画面和分数均来自已有回放与评分记录。

更新后的 MP4 长 29.33 秒，FFmpeg 解码全部 704 帧。Chrome 验收本机 HTML 的 20 条任务、内嵌播放、拖到第 25 秒查看侧视对比及离开视频页时暂停。新验收文件为本机报告同目录的 `height-browser-check.json` 和 `height-browser-preview.png`。更新后的 MP4 SHA-256 为 `c1cc0cf0951f64dd49c493c33ff7ab884d09a33c6a17679fe8ab7ad42261e7f1`，HTML SHA-256 为 `9c765a7b3717c977dd55fb15ddb2961a37830b8a0f4a045a2b3f8eb8275cca11`。
