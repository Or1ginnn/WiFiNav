# WiFiNav 验证集逐任务 AP 重做

原楼层共享布局保留。新布局以 HM3D ObjectNav v2 的场景和源行标识任务，为每条任务独立配置一个固定 AP。原 1,000 条任务、合法参考停车点、几何路线、SPL 分母和 2 cm 通行图不变。布局由冻结的选址步骤构造，不能解释为自然网络分布。只做离线参考，无模型请求，model revision 不适用。

## 预定协议

1. 4 条做工程预检，20 条做放量小批。这两组从预定的小楼层池以固定种子选取，覆盖多个楼层，不作为全量占比估计。1,000 条入口从原清单全取。
2. 任务的路线几何只用于从已验过安装净空的同层候选池提名 AP，加入固定种子随机点作为对照。几何替代线仅是选址探针。每一组 AP 都以独立信号仿真重新求解原通行图，不能将选址探针当成参考轨迹。任务级绑定不按楼层合并；相同点位的信号可复用。
3. 首轮 5 cm RSSI 接收网格，各候选同一仿真和约束。冻结每题一个 AP 后单独重算 2 cm，固定旧 AP 2 cm 场和参考作为对照。弱区阈值及连续上限沿用 −75 dBm / 2 m。无结果和保护触发逐条记录。完整 AP 与 RSSI 不提供给机器人。
4. 先判施工可用性，再比较明确通信收益与路线分离。明显分离要求至少 1 m 持续偏离最短路至少 0.5 m；还需要严重弱段减少至少 0.5 m 或由超限改为达标。20 条小批只有 2 cm 确认后，且相对旧布局净增至少 2 条具备上述收益、没有原可达标题失去达标证据，才扩大。报告随机对照、最短路、局部微调、明显分离、换通道、不确定和绕行。

## 运行入口

从项目根目录调用，服务器复用 Habitat 0.3.0、Sionna RT 2.2.0 和项目 GPU 锁。每批子目录独立，哈希清单记录代码、任务和选择来源。数据与报告中间产物位于 runtime；交互 HTML 在本机组装。

- 用 Habitat Python 运行 tools/wifinav_task_ap.py protocol BATCH --size 4（或 20／1000）。
- 用 Sionna Python 运行 tools/wifinav_task_ap_candidates.py nominate BATCH/nominate BATCH/protocol.json --proposals 1。修改预算时同时修改 protocol 参数。
- 依次运行 tools/wifinav_task_ap.py prepare / render / solve / select / export，命令之后给出 BATCH。prepare、solve 用 Habitat Python，render 用 Sionna CUDA Python。CUDA 进程在导入前设置 WIFINAV_RAY_VARIANT=cuda_ad_mono_polarized。第一阶段默认 screen。
- 冻结后以 --stage final 运行 prepare、render、solve、export。4 条仅检查工程，不会触发放量；查看 final/export/summary.json 的 gate。

## 首批现场记录

- 执行代码 c3ba21fe8c878bf10b5a84804d14f07b8ffa4c20。服务器用一次性清空代理变量的 Git 命令直连拉取并快进，未更改本机或服务器代理配置。
- 4 条预检：服务器 runtime/diagnostics/wifinav_task_ap_20261219_smoke01。protocol.json 为 89cb34384195631dcedebaee73cbe8d27444f4c7917f11c60ffdf9fad2e94fe7，筛选计划为 6557f7381596236fc1a7e50651150dab269277bfacdf862f4f5b751b259656e3，12 个楼层位置组合 / 45,663 点次 / 63 块。首轮缺少 CUDA 变体环境变量导致 Mitsuba 材质加载错误，0 块写入；原错误日志保留。run02.sh 显式固定 CUDA 变体并复用同一冻结计划。
- 20 条小批：runtime/diagnostics/wifinav_task_ap_20261219_pilot01，9 个场景、16 个楼层。protocol.json 为 dc9bfc576a7504a13fb7def6eb5621ff89e8d12ab74c67bb9a298d7b9c098b4e，候选清单为 e878f25e6c29225090bd1d0b5dc7441167f3e32fcc10a8a8c6a1385c900b89d7，筛选计划为 12a8fbd49ea4256a20f7dba4c724e1b14f2fc8d1362ca4fcfb71d528e4dac46f。55 个去重后楼层位置组合 / 282,948 点次 / 357 块。探针在 3 条上发现备选通路、17 条未找到；该比例不能解释为总体改道上限或选址结果。小批冻结候选后等待预检放行。

预检 5 cm 全部 63 块写入并校验，通过 12 组配对求解。旧位、随机、逐任务选中都没有明显改道的例子，分别有 2、0、1 条局部调整。三组的最短路线均达标。4 个新位置已单独冻结，2 cm 共 92,589 点次 / 97 块，GPU 0 已算完。5 cm 审阅页为本机 runtime/reports/wifinav_task_ap_20261219_smoke01/screen/index.html。5 cm 求解清单 b6e71b58de326f726c2904d4c4e1e3121485bb68743030c5d30b89ec12da51c4，选择清单 80040614b86e81f6401418d319a25d2340c1301caeb0045bd4b9bf4ec8f1325b。


## 2 cm 预检与全量点位容量盘点

- 4 条工程预检 2 cm 的 97 块全部完成，无失败块。原位与逐任务新位分别有 2、1 条局部微调，均无明显分离；两组 4 条最短路均达标。复核清单为 81b2b47098a0a293afbed08a9388f539004169c2c16020b60cdc0f75b5fa69d4。本机报告 runtime/reports/wifinav_task_ap_20261219_smoke01/final/index.html。首轮 2 cm 只含恰好选中的随机候选（1/4），完整随机对照只用 5 cm 结果解读。
- 20 条小批通过工程放行检查后在 GPU 0 启动，继续用 c3ba21f，不改原目录和验收线。小批是否改善通信参考路线仍待 2 cm 确认。
- 服务器 runtime/diagnostics/wifinav_task_ap_20261219_full01/protocol.json 冻结原 1,000 条源任务，哈希 49df7e9cc2e9acd859d603fe0e864bf35098358d7b32b6a4c37daaaf805bdaba。capacity.json 哈希 6f0e4f52fa276b908cfc9eb5792d71fa31c45669a99cdeba5053a64a1761ebb7。去掉既有安装审计拒绝位置、要求距原 AP 至少 1.3 m、对坐标按毫米取整后的容量：75 层均有至少和任务一样多的位置，最小余量 3 个。容量不能保证每个新位通信达标。每题只重算一处完整 2 cm 场就要 115,975,047 个接收点次，未含初筛与额外对照。

## 后续批协议补齐

- 先给每题分配一个合法随机点，同层不放回，固定种子可复现。以原任务和安装审计为输入，运行 tools/wifinav_task_ap_random.py FULL_PROTOCOL OUTPUT 可先生成全量随机对照坐标。清单记录坐标和追溯信息，尚无通信或导航结果。
- 选址比较只匹配各题不同的已核验坐标，保护原来有达标证据的任务，再比较有实质收益的条数。初筛无合法完整匹配时需补算该楼层候选。2 cm 同时复算每题的随机点与选中点，原位沿用经校验存档。首轮批次仍按原协议完成，不能混用清单。


## 全量 AP 候选清单已实际完成

代码 9479f6f78af403874853da4211ebedef16d3c366 通过 Git bundle 放入服务器独立工作区，主工作区仍供 c3ba21f 首轮小批使用。使用 CPU 和已有安装审计，未动正式数据、GPU 作业或共享环境。随机清单位于 full01/random01/manifest.json，哈希 064b3f7bd51b0bdf096d1d03b233589d127db4cb8868248c9f72d6eada2c0863。全量提名在 runtime/diagnostics/wifinav_task_ap_20261219_full02；protocol.json 为 406ac39d148d47cae36fa0f52218f140268b9b7b07f2ec08f78351c38246047e，nominate/nominations.json 为 a7a5f5398a067834b5efd12158559787233c8d7a08a70c304699521ee589ec9a，inventory_audit.json 为 389bb6ca08e6183579907505bdfddeaae30987597a6559fed77ffc04b5180be6。

- 1,000 条均有不重复的同层随机点、三个不同的几何提名和一个原楼层对照。同一题的五个坐标均不重复；新点离原位至少 1.3 m；合计 2,890 个去重楼层点位。注意目前唯一性保证的是已冻结的随机对照与最终匹配规则；几何候选池允许不同任务提名同一点。
- 几何探针在 497 条任务上找到备选，473 条未找到，30 条路线太短。未找到的 503 条仍保留。此处的 497 是几何见证数，不是因 RSSI 改道的任务数。三个几何提名合计按遮挡对比 1,068、横向遮挡 1,920、默认提名 12。
- 放量前先比较按路线穿过的接收格选候选和完整信号场选候选的差异。相同点保持同一仿真参数，没覆盖的格保留未知。稀疏结果只用于候选排序；完整 2 cm 场和统一求解器负责最终参考。在现有服务器速度下，1,000 个选中点的全层场是多天任务，不能用四条小楼层预检的速度承诺全量完成时间。
