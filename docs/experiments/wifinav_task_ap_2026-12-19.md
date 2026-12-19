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
- 依次运行 tools/wifinav_task_ap.py prepare / render / solve / select / export，命令之后给出 BATCH。prepare、solve 用 Habitat Python，render 用 Sionna CUDA Python。第一阶段默认 screen。
- 冻结后以 --stage final 运行 prepare、render、solve、export。4 条仅检查工程，不会触发放量；查看 final/export/summary.json 的 gate。
