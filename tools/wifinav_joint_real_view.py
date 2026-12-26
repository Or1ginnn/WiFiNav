"""Standalone UVic field audit for the fixed 25 cm exclusion protocol."""
import csv
import json
from pathlib import Path
import sys

import numpy as np


def plot(data):
    xy = np.array([[float(r['x']), float(r['y'])] for r in data])
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    x = lambda metres: 76 + metres * 158
    y = lambda dbm: 25 + (-70 - dbm) * 23
    parts = [f'<rect x="76" y="{y(-75)}" width="870" height="115" fill="#fff4e6"/>']
    for k in range(-80, -69, 2):
        parts.append(f'<path d="M76 {y(k)} h870" stroke="#dce3e7"/><text x="24" y="{y(k)+5}">{k}</text>')
    for m in range(6):
        parts.append(f'<text x="{x(m)}" y="282" text-anchor="middle">{m}</text>')
    parts.append(f'<path d="M76 {y(-75)} h870" stroke="#a9481c" stroke-dasharray="6 5"/>'
                 f'<text x="953" y="{y(-75)+5}" fill="#a9481c">−75</text>')
    parts.append('<text x="9" y="13" font-size="14">dBm</text><text x="894" y="282">距离 (m)</text>')
    for col, color in [('measured', '#007568'), ('shared_six_local', '#b34e16')]:
        coords = [(x(m), y(float(r[col]))) for m, r in zip(arc, data)]
        line = ' '.join(f'{a:.1f},{b:.1f}' for a, b in coords)
        parts.append(f'<polyline points="{line}" fill="none" stroke="{color}" stroke-width="3"/>')
        for (a, b), m, r in zip(coords, arc, data):
            parts.append(f'<circle cx="{a}" cy="{b}" fill="{color}" r="5" stroke="white">'
                         f'<title>{m:.2f} m · {float(r[col]):.2f} dBm</title></circle>')
    return '<svg viewBox="0 0 1000 300" role="img" aria-label="入口前 5.48 米的实测与预测信号">' + ''.join(parts) + '</svg>'


def render(root):
    result = json.loads((root / 'summary.json').read_text())
    methods = result['methods']
    main = methods['shared_six_local']
    p = main['points']
    if result['exclude_m'] != .25 or len(result['detours']) != 1:
        raise ValueError('expected UVic 25 cm result')
    trial = result['detours'][0]
    if (trial['start'], trial['goal'], trial['result']['shared_six_local']) != (32, 75, 'both_fail'):
        raise ValueError('unexpected trial')
    with (root / 'profile.csv').open(newline='') as f:
        segment = [r for r in csv.DictReader(f) if r['route'] == 'Nexus5_loop' and
                   r['ap'] == trial['ap'] and 20 <= int(r['sample']) <= 32][::-1]
    checks = [('partial_local', '部分遮挡 + 六点局部校准'), ('shared_six', '加转角 + 六点电平校准'),
              ('shared_six_local', '加转角 + 六点局部校准'), ('survey_corner', '加转角 + 全部参考点校准'),
              ('survey_only', '仅按参考点距离插值')]
    table = []
    for key, name in checks:
        stats = methods[key]
        route, pair = stats['routes'], stats['pairs']
        table.append(f'<tr><td>{name}</td><td>{stats["points"]["mae"]:.2f} dB</td>'
                     f'<td>{route["longest_mae_m"]:.2f} m</td><td>{route["hit"]}/18</td>'
                     f'<td>{route["false_alarm"]}/7</td><td>{pair["mean_dbm"]["delta_mae"]:.2f} dB</td>'
                     f'<td>{pair["selection"]["agreed"]}/66</td></tr>')
    near, far = p['near'], p['far']
    text = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>UVic 走行验证 · WiFiNav</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f0f4f6;color:#15334a;font:16px/1.75 system-ui,sans-serif}}
main{{background:white;margin:24px auto;max-width:1120px;padding:4%}}header,b{{color:#007568}}header{{font-weight:700;letter-spacing:.08em}}
h1,h2{{line-height:1.4}}h1{{font-size:clamp(25px,3vw,36px);margin:.4em 0}}h2{{font-size:22px;border-top:1px solid #d6e2e9;margin-top:32px;padding-top:22px}}
p{{margin:12px 0}}section{{background:#f0f8f7;border-left:4px solid #007568;padding:14px}}
aside{{color:#526d80;font-size:14px}}table{{width:100%;border-collapse:collapse;font-size:15px;white-space:nowrap}}div{{overflow:auto}}
td,th{{padding:.65em;border-bottom:1px solid #d6e2e9;text-align:right}}td:first-child,th:first-child{{text-align:left}}th{{background:#edf3f8}}
tbody tr:nth-child(3){{background:#eef8f6;font-weight:700}}svg{{width:100%;min-width:660px;font-family:system-ui}}
@media(max-width:680px){{main{{margin:0;padding:20px}}}}@media print{{main{{margin:0}}div{{overflow:visible}}table{{font-size:11px}}}}
</style><main><header>WIFINAV　/　UVic 实测复核　·　5 GHz</header>
<h1>现场校准后平均误差 {p['mae']:.2f} dB，绕行判断仍有风险</h1>
<p>5 台 AP、两台接收设备、5 条实测轨迹，共 {result['measured_n']:,} 个有效位置与 AP 组合。排除距全部走行路线 25 cm 以内的参考点后，用独立调查表估计 AP 坐标，每台设备每个 AP 另从表中选六点校准电平和局部误差。</p>
<section>同一位置前后两组读数中位数平均相差 <b>{result['split_half']['mae']:.2f} dB</b>。模型预测相同后半组时，平均相差 <b>{result['model_on_second_half']['mae']:.2f} dB</b>。这是同一次采集的短时波动，无法解释全部预测偏差。</section>
<p>实测值距 −75 dBm 门槛不超过 5 dB 时，{near['flips']}/{near['n']} 个位置与 AP 组合判错强弱（{near['flips']/near['n']:.1%}）。离门槛更远时误判 {far['flips']}/{far['n']:,} 个（{far['flips']/far['n']:.1%}）。</p>
<h2>唯一必须绕行的样例为何被拒绝</h2>
<p>最短路实测最长弱段 7.49 m。绕行后最长弱段降至 1.48 m，模型却预测为 2.015 m，超过 2 m 门槛。下图是绕行路线起点附近 5.48 m 的信号。</p>
<b>● 实测中位数</b>　　 <b style="color:#b34e16">● 六点局部校准后预测</b>　　 虚线为弱信号门槛
<div>{plot(segment)}</div>
<aside>按相邻两点均低于 −75 dBm 才计弱段，连线仅辅助阅读。在距起点 1.54 m 处，实测已回到 −72 dBm，预测仍为 −76.13 dBm。采样间距约半米，无法可靠分辨 1.5 cm 的超限。</aside>
<h2>校准方式对同一批路线的影响</h2><div><table><thead><tr><th>方法</th><th>强度误差</th><th>最长弱段误差</th><th>超限命中</th><th>误报</th><th>路线信号差误差</th><th>选择一致</th></tr></thead>
<tbody>{''.join(table)}</tbody></table></div>
<p>66 个可判断的路线对来自同一环路，42 对两路都超限、23 对最短路达标，只有 1 对必须绕行。六点局部校准的 4 个错判都涉及同一台 AP 的同一段。全参考校准使用每台设备与 AP 的 95–111 个参考位置，改善了平均信号误差，仍错过该次绕行。</p>
<aside>这些实测使用二维简化户型和现场校准。944 题使用三维几何与固定材料参数，其真实误差仍待独立测量。本页没有评估逐包 CSI。</aside></main></html>"""
    (root / 'index.html').write_text(text)


if __name__ == '__main__':
    render(Path(sys.argv[1]))
