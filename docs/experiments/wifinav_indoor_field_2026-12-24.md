# 同一室内场景的视觉模型、无线几何和接收功率

2026-12-24，代码 `02aa832d24b9f7dd3ffafa5b88e93641b9a390a5`。只复验 HM3D 验证场景 `bCPU9suPUw9.L1`、AP 42。基础服务器仓库 `96bdaab`，本轮使用独立的 CPU 进程。模型 revision 不适用。此版本没有实测功率校准，未更改正式千题、选址和路线。

## 三维输入与二维采样

- 相机来自原始 `00847-bCPU9suPUw9/bCPU9suPUw9.basis.glb`，SHA-256 为 `481211674aa108f6474b0c08695d5a4a9360c2cc8bb86704d9c5f7c6fa8d83e6`。该三维扫描含纹理和室内陈设，可能存在缺面。AP 是人工布设的仿真发射源。
- [结构提取](../../scripts/run_objectnav_ap_radio.py)从同一建筑的 semantic.glb 和标注文件中选取至少两个顶点属于墙、门或窗的三角面。[无线场景](../../scripts/audit_objectnav_ap_receiver.py)将这些三维表面赋予同一种 12 cm 混凝土材料。整栋原视觉网格 385,157 面，参与射线追踪的 83,383 面中有 52,996 面墙、29,776 面门、611 面窗。逐面检查全部 83,383 个结构三角面的中心在距原始视觉网格相应面中心 1 mm 以内，语义结构和原始无线场景顶点及三角索引完全相同。试验合并同坐标顶点后再次检查三角面坐标和次序。结构图用不同颜色标识类别，计算没有区分材料。地板、天花板、桌椅、床和其他家具均未按独立对象建模。
- [求解器](../../tools/wifinav_field_transect.py)保留完整三维结构。Habitat 坐标 (x,y,z) 映射为 (x,−z,y+h)，AP 离当地地面 1.60 m，接收机离地 0.60 m。5.54 GHz、15 dBm、4 天线 × 64 子载波。只采样本楼层 29,262 个可走位置，2 cm 间隔。颜色来自无噪声接收功率。俯视图显示全部格点。斜视图在接收高度绘制功率面，按视觉网格做遮挡测试，显示 25,601 个格点。导航网格限制采样位置，未在某处绘图不意味着当地没有信号。
- 同一视点的扫描图和结构图使用相同相机光线，室内相机离地 1.35 m。A、B、C、D 处信号读数按 0.60 m 接收高度提取。室内扫描、结构面与信号均来自本场景，无人工补画、插值平滑或异场景贴图。

## 固定位置复算

沿用[原载频修正结果](wifinav_fc_scene_2026-12-24.md)与[局部绕射试验](wifinav_field_audit_2026-12-24.md)。将合并同坐标顶点、仅启用劈形绕射的试验扩到完整楼层。两种配置固定 AP，直达、镜面反射和穿透开启，漫反射、自由边绕射关闭。Sionna RT 2.2.0，确定性求解，种子 86，每批 20 万条射线，交互深度 12。原场每批最多 16 个位置，本轮最多 8 个，按接收器隔离去重。所有点有解，与单独复算的 2,715 点完全一致。只比较这两个配置，无法单独归因于某一因素。

| 全层指标 | 已修正相位、无绕射 | 合并同坐标顶点、劈形绕射 |
|---|---:|---:|
| 接收功率中位数 | −55.59 dBm | −53.46 dBm |
| 低于 −75 dBm | 2,896 | 658 |
| 57,047 对相邻点中相差 ≥10 dB | 3,322 | 1,063 |
| 相差 ≥30 dB | 447 | 0 |
| 相邻差值 P95 | 11.16 dB | 6.55 dB |
| 最大相邻差值 | 64.20 dB | 25.19 dB |

有 2,438 个位置的门槛判定翻转。D 点为 −81.8 → −69.5 dBm。反射细纹仍存在，不能凭跳变减少推断覆盖更真实。下一步优先核查墙体两面重复损耗，做地板、天花板与材料分组对照，同时检查独立剖面的一阶反射召回和强弱区范围。

## 复现与核验

沿用前两份记录中的服务器环境、CPU 专用解释器 R 和 PYTHONPATH。F 指上轮独立目录下的 floor，T 指这次代码的 tools 目录，J 指为本次实验创建的空临时目录。以下分块可独立运行，服务器实测分两批共 24 个低优先级进程，每个限制为 3 个 Dr.Jit 线程，未使用 GPU。

```bash
export CUDA_VISIBLE_DEVICES='' WIFINAV_RAY_VARIANT=llvm_ad_mono_polarized
export HOME="$J" XDG_CACHE_HOME="$J" TMPDIR="$J" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for p in {0..23}; do
  nice -n 19 "$R" -P -B -u "$T/wifinav_field_transect.py" "$F" "$J" 200000 120 1 "$p" 24 1 1 > "$J/v$p.log"
done
"$R" -P -B "$T/wifinav_scene_field.py" visual "$F" "$J"
"$R" -P -B "$T/wifinav_scene_field.py" oblique "$F" "$J"
```

服务器 `runtime/diagnostics/wifinav_fc_scene08_20261224_run01/indoor_l1_field_1224.zip` 与本机 `runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08/indoor_l1_field_1224.zip` 共 68 个条目，SHA-256 均为 `a72dcbf2186b07d69ad3ea5e2a4ca725adf98703b6189aa6a2ca888c760868c5`。仅保留在忽略目录，不对外发布室内图、数据或原模型。解压到本机以下 D 的 scene 子目录，使用之前的 floor 和 signal 目录：

```bash
D=runtime/reports/wifinav_ap47_val1000_20261221/carrier_scene08
python3 tools/wifinav_scene_field.py combine "$D/floor" "$D/scene"
python3 tools/wifinav_scene_field.py build "$D/floor" "$D/scene"
```

离线页为 `scene/index.html`。同目录提供 `map.png`、`angle.png`、`mesh.png`、`room.png`、`signals.npz`、`results.json`。已在离线 Chromium 中切换三个视图、两种信号配置和四个相机，校验投影索引和窄屏布局。
