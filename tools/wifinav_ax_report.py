"""Build an offline report from measured summaries only (no raw CSI)."""
import argparse
import json
from pathlib import Path
import numpy as np


def report(bench, controls, audit):
    a = bench['other_warmup']['initial_32']
    checks = {(r['file'], r['array']): r for r in audit if r['group'] == 'distributed'}
    rows = [r for r in controls if r['group'] == 'distributed']
    if len(checks) != 36 or len(rows) != 36 or a['scored'] != 14036:
        raise ValueError('incomplete validation')
    grid = {}
    for r in rows:
        ref = checks.pop((r['file'], r['array']))
        if (r['sha256'] != ref['sha256'] or r['used'] != 512
                or r['estimate']['joint'] != ref['estimate']['joint']):
            raise ValueError('different predictions')
        grid.setdefault(r['file'], {})[r['array']] = r['error_m']
    heatmaps = []
    for method, name in [('joint', '联合定位'), ('phase', '纯相位基线'),
                         ('narrow_prior', '联合定位去掉 RSSI')]:
        e = np.array([r['error_m'][method] for r in rows])
        table = ''
        for stem, arrays in sorted(grid.items()):
            table += '<tr><th>'+str(int(stem))+'</th>'
            for j in range(1, 5):
                v = arrays[j][method]
                style = 'bad' if v > 5 else ('good' if v < 1 else 'mid')
                table += f'<td class="{style}">{v:.2f}</td>'
            table += '</tr>'
        heatmaps.append(f"""<article><h3>{name}</h3>
        <p>中位数 <b>{np.median(e):.2f} m</b>　P90 <b>{np.percentile(e,90):.2f} m</b></p>
        <table><thead><tr><th>轨迹 ID</th><th>北</th><th>西</th><th>南</th><th>东</th></tr></thead>
        <tbody>{table}</tbody></table><p>小于 1 m　{sum(e<1)}/36　　超过 5 m　{sum(e>5)}/36</p>
        </article>""")
    bars = ''
    for k, label in [('tone', '逐子载波减去固定偏差'), ('tracked', '再跟踪段内的半圈跳变'),
                     ('residual', '再用每段开头 32 帧确定方向')]:
        v = a[k]['p95']
        bars += f'<div class="bar"><span>{label}</span><i><em style="width:{v/1.8:.3f}%"></em></i><b>{v:.2f}°</b></div>'
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>WiFiNav · 接收链校准和定位实测</title>
<style>
*{box-sizing:border-box}body{max-width:1220px;margin:auto;padding:28px 4%;font:16px/1.6 system-ui,sans-serif;color:#142d46;font-variant-numeric:tabular-nums}
header{letter-spacing:.08em;font-weight:700;color:#086c66}h1{font-size:clamp(25px,3vw,36px);margin:6px 0}h2{font-size:21px;border-top:2px solid #254564;padding-top:16px;margin:24px 0 6px}h3{margin:8px 0 0}
p{margin:6px 0 12px;color:#3e556a}a{color:#026a69}section{display:grid;gap:24px;grid-template-columns:repeat(3,1fr)}
table{width:100%;text-align:center;border-spacing:3px;font-size:15px}td,th{padding:4px 5px}th{font-weight:550;color:#385570}
.good{background:#e2f3ef;color:#035d57}.bad{background:#ffddcc;color:#942a04;font-weight:700}.mid{background:#eef1f5}
.bar{display:grid;grid-template-columns:245px 1fr 75px;align-items:center;gap:12px;margin:7px 0}.bar b{text-align:right}i,em{display:block;height:11px;background:#edf1f5}em{background:#627f9a}.bar:last-of-type em{background:#087870}
footer{font-size:14px;color:#456079;margin-top:16px}article p{font-size:14px}
@media(max-width:950px){section{grid-template-columns:1fr}.bar{grid-template-columns:1fr 70px}.bar span{grid-column:1/-1}td,th{padding:4px 2px}}
@media print{body{padding:0}section{grid-template-columns:repeat(3,1fr);gap:10px}td,th{font-size:11px;padding:2px}*{print-color-adjust:exact}}
</style><header>WiFiNav　/　第一阶段　·　2026.12.27</header>
<h1>双天线相位能校准到什么程度，定位还会错在哪里？</h1>
<p>两个公开实验分别检验接收链和定位，仍缺 AX210 装在移动机器人上的同频实测。</p>
<h2>01　同一信号接入 AX210 两路，比较相位差的绝对误差 P95</h2>
<p>5.22 GHz · 20 MHz　另一天的 30 段数据，每段前 32 帧作为已知参考，其余 14,036 帧 × 56 子载波统一评分。</p>""" + bars + """
<p>30 段中有 6 段从一开始就偏了半圈。跟踪跳变只能发现中途的切换。最后一项依赖已知输入，移动时不能直接把真实方向造成的相位差清零。</p>
<h2>02　室内移动实测，逐条比较定位误差（米）</h2>
<p>2.462 GHz · ESPARGOS　同一房间 9 条留出轨迹，各取 512 包。移动端发射，四个固定阵列分别接收，每组只使用相邻两根天线。行号为 DaRUS 文件 ID。浅绿小于 1 米，橙色超过 5 米。</p>
<section>""" + ''.join(heatmaps) + """</section>
<p><b>读图要点</b>　联合定位的 4 次大误差都落在天线轴另一侧。去掉 RSSI 后这 4 格仍超过 5 米。纯相位基线同时采用更宽的相位容差，无法把两者差异全归给 RSSI。</p>
<footer>来源　<a href="https://doi.org/10.4121/48e1331b-91df-4e1a-906b-b0a0e9d16c74.v4">4TU · AX210</a>　/　
<a href="https://espargos.net/datasets/data/espargos-0005/">ESPARGOS-0005</a>　/　定位器 joint v1，设备适配后评测，未按结果调参。</footer></html>"""


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder', type=Path)
    args = cli.parse_args()
    data = [json.loads((args.folder/(name+'.json')).read_text())
            for name in ('heldout', 'controls', 'posthoc')]
    (args.folder/'index.html').write_text(report(*data))
