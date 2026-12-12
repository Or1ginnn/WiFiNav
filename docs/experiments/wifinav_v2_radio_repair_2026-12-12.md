# WiFiNav v2 Train 500 无线仿真修订与深度对照

2026-12-12。本批只比较开发集的仿真和参考路线，不涉及机器人策略、训练或真实网络实测。原 Val 1,000 条与 VLFM 957 条保持冻结。

## 对照边界

复用[分层 AP 布局](wifinav_v2_ap_pair_2026-12-12.md)的混合版。25 个 Train 场景，每个 20 条，46 层各 1 个 AP。中心、偏中心、边缘各 14、18、14 层，分别覆盖 150、200、150 条。源清单为 `2b001e3ece9dcd49ab74fd0144cd7cdb9480092113dfe7324ad25b5cf0d4debd`。旧中心布局不参与本次对照。

三版逐条配对官方源行、同层视点、起点、终点、几何最短路和 SPL 分母，逐层匹配位置、纹理和同序 10 cm 采样格。5 cm 导航网格不变。原版与修复 3 次比较的是整套数值修复。修复 3 次与修复 6 次之间只改变反射和穿透的合计深度上限。两种深度没有取最大值、补洞或按任务择优。

## 数值诊断与保护

1. [原灰区诊断](wifinav_v2_missing_2026-12-12.md)确定每批 128 点共享 5 万候选存在截断。新版每批最多 16 个点，5 万条射线，候选容量 40 万。在镜像法验证前记录实际计数，满时丢弃整批结果并递归对半拆分，单点仍满则停止。保留原 128 点块的随机种子和各位置的噪声、时移随机序列。没有变更接收门槛。
2. `34c8d2c / rebuild_01` 在 46 层各取固定 16 点，换序或拆成两批后最大相差 14.00976 dB。容量加倍没有造成任何分档差异。Sionna RT 2.2.0 的确定性求解器用包含接收序号的哈希对传播候选去重，多个接收点共用计数表。
3. `2f312dd / rebuild_02` 在独立进程内给每个接收点的两张表各划 100 万槽位，使用与单点调用相同的目标零哈希，再按接收序号偏移。只在版本指纹匹配的进程中启用，不修改共享安装。所有分档一致，但两组拆批差值 0.0195 / 0.1007 dB 超出初设 0.01 dB。这个对照支持去重冲突是重要原因，无法证明所有未解点均有此原因。
4. `1b01ce2 / rebuild_03` 曾对不同批宽单列 0.5 dB 的探索检查，同时新增原样重复检验。双线程同批复算也有 0.1007 dB 波动，未进入生产。
5. `33fdf72 / rebuild_04` 保留 100 个进程并行，每进程使用一个 LLVM 求解线程，所有检查恢复严格的 0.01 dB 门槛。两种深度分别覆盖同一批 736 点，按原样重复、逆序、拆成 8 点、容量增至 80 万做 368 组比较。最大差 0.000014253 dB，未解、−84、−75、−67 dBm 四项判定全部一致。预检摘要 SHA-256 为 `4e81ccbfc9b379b5458cb082812a7ab49513555642f51be4553f1c0d8026bd7f`。不声称所有场景的传播路径均已穷尽。

## 读数与判分

沿用原 5.54 GHz、15 dBm、12 cm 统一混凝土近似，接收阵列朝向固定。离线强度由干净复数信道计算，达到 −84 dBm 才生成含噪 CSI 和同包的 RSSI。有解但极弱与求解器没有找到路径是两种状态。后者存 NaN，HTML 标灰，不作数值标签，保守计入两档风险。

几何路线固定。重算的无线参考依次最小化严重风险总长、弱风险总长、路长，仅在对应有限图上最优。两版参考允许因信号变化产生不同的直连边。超限指最长连续严重风险超过 2 m，和最小化累计长度不同。若去掉未解段后单靠已知低于 −75 dBm 的连续路段不能判超限，则标为依赖灰区。双间距分别为 1.875 和 3.75 cm。表中使用前者。固定原蓝线的复算使用服务器未四舍五入的原完整坐标，隔离重新规划的影响。

## 结果

每版 215,274 个格点、500 条同一批任务。采样点按位置计数，不按同层任务重复计数。

|项目|原混合版|修复 3 次|修复 6 次|
|---|---:|---:|---:|
|未解点|80,789|41,194|35,187|
|有值但低于收包门槛|6,121|18,985|22,567|
|有模拟包|128,364|155,095|157,520|
|达到 −67 dBm|113,110|126,488|126,596|
|几何路线超限|172|94|91|
|沿原蓝线重评超限|136|86|86|
|重算蓝线超限|136|74|72|
|其中依赖灰区|134|61|56|
|其中已知严重弱区足以判超限|2|13|16|
|参考 STOP 未解|225|89|75|
|重算蓝线平均路长 m|6.17|6.27|6.25|
|平均累计严重风险 m|1.96|1.28|1.25|
|其中未解 m|1.88|0.77|0.67|
|路长至少为几何路线两倍|11|7|7|
|改变采样间距后改善标记变化|10|17|15|
|改变采样间距后连续风险判定翻转|0|0|0|

- 原版 → 修复 3 次，39,605 点变为有值，10 点反向变化，62 条无线参考转达标。修复 3 → 6 次，又有 6,007 点变为有值，没有反向变灰。其中 1,101 点能收包，173 点达到 −75 dBm，2 点达到 −67 dBm。全图收包数净增 2,425，包含两版原本都有值但跨越门槛的位置。仿真深度增加不保证每格变强。
- 3 → 6 次仅任务 039 和 258 转达标，最长连续风险分别从 2.173 降至 1.885 m、从 2.038 降至 1.945 m。按有值区单独计算，原先均不足以判超限。两档其余 498 条判定相同。
- 6 次版中 21 条几何路线超限而蓝线达标。184 和 193 两条反向，均因累计风险较低的路线有约 2.10 m 的连续风险，其中灰区占较大部分。保留原公式和两条反例，不将蓝线视作满足 2 m 约束的可行性证明。
- 建议人工审阅 6 次版作为后续离线数据候选，3 次版留作对照。先检查 56 条灰区相关超限及 75 个参考 STOP 未解的重叠和原因，不把未解点当作确定断网或用于回归训练。不根据本次结果单方面改变正式集。

## 验收与复现

服务器项目下 `B=runtime/diagnostics/wifinav_v2_train500_20261212`，环境见 [LOCAL_ENVIRONMENT](../LOCAL_ENVIRONMENT.md)。下列 04 是已运行标识，复现时使用未占用的标识。保留原混合版、四轮预检及全部新结果，不混用版本。

|产物或步骤|代码|证据|
|---|---|---|
|rebuild_04、radio_fix{3,6}_04|33fdf72|445 块，3/6 次各求解 13,525 / 13,845 批次，24 / 184 批触顶后丢弃重算。最终接纳批次均未触顶，最大 388,182 / 399,897|
|routes_fix{3,6}_04、audit_fix{3,6}_04|33fdf72|每版 500 条、每条两个间距。核对网格、AP、无线场、CSI 功率、导航合法性、SPL 参考、路径代价和双采样。每版 500 个起点 STOP 均拒绝，500 个合规视点 STOP 均接受|
|replay_fix04/{3,6}|6ef7074|每版另起进程重算 46 层首末两批共 1,114 点，干净强度、含噪读数、CSI 逐值相同，收包和分档一致|
|compare_fix04.json|6ef7074|固定旧路线复评、三版清单及逐点转移检查，SHA-256 为 98d8950351707fe34e6488292085132260ed5b621cb83dd8ded4ffd686d9d3c0|

3 次清单 SHA-256 为 `077e0b5f69dcaf5d3a43277e11cbd8d00c0b7b63405067813479cd9f660966c5`，6 次为 `c76b2abf7ec9005221ab286164fce1ddcf53b315cce7f4acfe3a5f688f1933bf`。无模型调用。以下从已冻结混合版开始，使用项目根目录执行。

```sh
set -eu
export PYTHONPATH=scripts:src CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
B=runtime/diagnostics/wifinav_v2_train500_20261212
tag=recheck
py=/opt/anaconda3/envs/habitat0.3.0/bin/python
radio=runtime/envs/sionna_rt_2_2_0_py311/bin/python
rt_run() { LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 "$radio" -u "$@"; }
rt_run scripts/wifinav_v2_rebuild.py "$B" "$tag" --workers 100
for d in 3 6; do
    k="fix${d}_$tag"
    mkdir "$B/routes_$k"
    for p in "$B"/*.pool.json; do
        "$py" scripts/wifinav_v2_routes.py "$B/radio_$k" "$B/routes_$k" "$(basename "$p" .pool.json)"
    done
    "$py" scripts/audit_wifinav_v2.py "$B" "radio_$k" "routes_$k" "audit_$k"
    "$py" scripts/score_wifinav_v2.py "$B/audit_$k/manifest.json"
    mkdir -p "$B/replay_fix$tag/$d"
    for p in "$B"/*.pool.json; do
        rt_run scripts/replay_wifinav_v2.py "$B" "audit_$k" "replay_fix$tag/$d" "$(basename "$p" .pool.json)"
    done
done
"$py" scripts/compare_wifinav_v2_repair.py "$B" "$tag" "compare_fix$tag.json"
```

本机目录 `runtime/reports/wifinav_v2_train500_20261212/`。index.html 为本轮审阅，ap-layout.html 保留原布局对比，center.html 保留初版。审阅输入为原混合版及两版 audit 的 review.json 和对照摘要。Chrome 在 1460 / 600 px 下分别检查三组各 500 条、46 张纹理、筛选、联动、翻页、标记和方法页。HTML 文件 SHA-256 为 `2f09be82c3935faf356634f7c26b3ee6f455149efff4539fa94a444f1c218fbb`。

```sh
D=runtime/reports/wifinav_v2_train500_20261212
python3 scripts/render_wifinav_v2_pair.py --repair "$D/review_mix01.json" "$D/review_fix3.json" "$D/review_fix6.json" "$D/compare_fix04.json" "$D/recheck.html"
```
