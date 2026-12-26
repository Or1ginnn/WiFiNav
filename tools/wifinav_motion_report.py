"""Summarize fixed AP estimates by building, then render two offline failure replays."""
import argparse
from html import escape
import json
from pathlib import Path
import numpy as np
from wifinav_motion_rssi import NAMES, pool, summary


def features(folder):
    cases = {}
    for path in sorted(folder.glob('*_late_field_1803.npz')):
        if not path.name.startswith(('DYeh', '5cdE')):
            continue
        with np.load(path) as a:
            m = a['route'] == 0
            xy, db, arc = a['xy'][m], a['rssi'][m, 0], a['s'][m]
            pos, levels, _ = pool(xy, arc, db)
            cases[str(a['task'])] = dict(waypoints=(pos-xy.mean(0)).round(4).tolist(),
                                         db=levels.round(2).tolist(), height=float(arc[-1]-arc[0]))
    if len(cases) != 2:
        raise ValueError('missing case')
    return cases


def building(r):
    return r['task'].split('.')[0]


def paired(rows):
    sites = np.array([building(r) for r in rows])
    names = sorted(set(sites))
    g = [np.flatnonzero(sites == k) for k in names]
    err = np.array([r['error'] for r in rows])[:, [0, NAMES.index('narrow_prior'), NAMES.index('joint')]]
    indices = np.random.default_rng(5210).integers(0, len(g), (2000, len(g)))
    dist = []
    for batch in indices:
        med = np.median(err[np.concatenate([g[k] for k in batch])], axis=0)
        dist.append(med[-1]-med[:2])
    bounds = np.percentile(dist, [2.5, 97.5], axis=0)
    return dict(buildings=len(g), tasks=len(set(r['task'] for r in rows)),
                median_delta_95_vs_phase= bounds[:, 0].tolist(),
                median_delta_95_vs_no_rssi=bounds[:, 1].tolist(),
                building_median_improved=sum(bool(np.median(err[q, 2]) < np.median(err[q, 0])) for q in g),
                truth_outside_bounds=sum(r['out_of_floor'] for r in rows), scores=summary(rows))


def analysis(folder):
    def read(name):
        obj = json.loads((folder/(name+'.json')).read_text())
        if tuple(obj['methods']) != NAMES:
            raise ValueError('different method order')
        return obj
    full, pilot, half = [read(name) for name in ('full', 'ten', 'half')]
    if not full['checked'] or not pilot['checked'] or half['prefix'] != .5:
        raise ValueError('unverified baseline')
    old = {building(r) for r in pilot['rows']}
    rows = full['rows']
    if (len(rows) != 1847 or len(set((r['task'], r['ap']) for r in rows)) != len(rows) or
            [(r['task'],r['ap']) for r in rows] != [(r['task'],r['ap']) for r in half['rows']]):
        raise ValueError('inconsistent tasks')
    stats = {k:paired([r for r in rows if r['split'] == k]) for k in ('val','train')}
    stats['all'] = paired(rows)
    stats['other'] = paired([r for r in rows if building(r) not in old])
    stats['half'] = paired(half['rows'])
    return stats, pilot


def plot(row, waypoints, zoom):
    # Equal scales on both axes, two independently fitted viewports.
    data = np.asarray(waypoints)
    truth = np.array(row['true_offset'])
    old, new = np.array(row['offsets'])[[0, NAMES.index('joint')]]
    pts = np.vstack([data, truth, new] + ([] if zoom else [old]))
    center = (pts.max(axis=0)+pts.min(axis=0))/2
    scale = min(210/max(np.ptp(pts[:, 0]), .1), 152/max(np.ptp(pts[:, 1]), .1))
    def xy(pt):
        return (pt-center)*[scale, -scale]+[140, 100]
    def coords(points):
        return ' '.join(f'{x:.2f},{y:.2f}' for x,y in map(xy, points))
    out = ['<svg viewBox="0 0 280 228" role="img" aria-label="定位平面图">']
    a, b = xy(truth)
    for target, color, rad in ([(old, '#c55930', 7)] if not zoom else [])+[(new,'#00917f',6)]:
        x,y = xy(target)
        out.append(f'<line x1="{a}" y1="{b}" x2="{x}" y2="{y}" stroke="{color}" stroke-width="1.5" stroke-dasharray="4 3"/>')
        out.append(f'<circle cx="{x}" cy="{y}" r="{rad}" fill="{color}" stroke="white"/>')
    out.append(f'<polyline points="{coords(data)}" fill="none" stroke="#4075c2" stroke-width="3" stroke-linejoin="round"/>')
    x,y = xy(data[0])
    out.append(f'<circle cx="{x}" cy="{y}" r="3" fill="white" stroke="#4075c2" stroke-width="2"/>')
    out.append(f'<path d="M{a-6},{b}h12M{a},{b-6}v12" stroke="#112f49" stroke-width="3"/>')
    step = max(v for v in (.1,.2,.5,1,2,5,10,20) if scale*v <= 88)
    out.append(f'<path d="M16 209h{scale*step}" stroke="#65768b" stroke-width="2"/><text x="{24+scale*step}" y="213" font-size="12" fill="#425368">{step} m</text></svg>')
    return ''.join(out)


def card(row, trace):
    p, j = row['error'][0], row['error'][NAMES.index('joint')]
    blocks = trace['waypoints']
    sig = trace['db']
    line = ' '.join(f'{50+455*i/(len(sig)-1):.1f},{12+100*(-35-v)/80:.1f}' for i,v in enumerate(sig))
    ticks = ''.join(f'<path d="M50 {h}h455" stroke="#dfebee"/><text x="9" y="{h+4}" font-size="12" fill="#425368">−{v}</text>'
                    for v,h in ((40,18.25),(70,55.75),(100,93.25)))
    note = ('反射与绕射到达得太接近，接收机难以区分它们与直线分量。'
            if row['n']==133 else '222 个点中有 69 个选到了迟到分量，弱信号段的相位误差尤其大。')
    return f"""<article><small>{escape(row['task'])} · {row['n']} 个观测点</small>
    <h2>{p:.2f} m → <b>{j:.2f} m</b></h2><p>{note}</p>
    <div class="maps"><figure>{plot(row,blocks,False)}<figcaption>含远端估计</figcaption></figure>
    <figure>{plot(row,blocks,True)}<figcaption>放大轨迹与 AP 附近</figcaption></figure></div>
    <h3>沿途 RSSI · dBm</h3><svg viewBox="0 0 526 138">{ticks}
    <polyline points="{line}" stroke="#4075c2" stroke-width="2.6" fill="none"/>
    <text x="50" y="130" font-size="12">起点</text><text x="505" y="130" text-anchor="end" font-size="12">终点</text></svg>
    <small>AP 距轨迹中心 {row['center_dist']:.2f} m　·　分段功率范围 {min(sig):.1f} 至 {max(sig):.1f} dBm</small></article>"""


def render(folder, stats, pilot):
    q = json.loads((folder/'cases.json').read_text())
    selected = [r for r in pilot['rows'] if r['seed']==1803 and r['mode']=='late_field'
                and r['ap']==r['route']==0 and r['task'] in q]
    if len(selected) != 2:
        raise ValueError('incomplete case coverage')
    cards = ''.join(card(r,q[r['task']]) for r in sorted(selected,key=lambda x:x['n']))
    methods = [('half','phase','前半程 · 旧版'), ('half','joint','前半程 · 联合定位'),
               ('all','phase','全程 · 旧版'), ('all','narrow_prior','全程 · 改进相位评分与距离约束'),
               ('all','joint','全程 · 再加入 RSSI'), ('all','floor_joint','全程 · 额外给定楼层范围')]
    table = ''
    for scope, k, title in methods:
        s = stats[scope]['scores'][k]
        table += (f'<tr><td>{title}</td><td>{s["median_m"]:.2f} m</td><td>{s["p90_m"]:.2f} m</td>'
                  f'<td>{s["within2"]}/{s["n"]}</td><td>{s["above10"]}</td></tr>')
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>WiFiNav · 轨迹与 AP 定位</title>
    <style>body{margin:0;background:#f4f7f9;color:#142f48;font:16px/1.55 system-ui,sans-serif}
    main{max-width:1160px;margin:auto;padding:40px 20px}header{border-top:4px solid #087468;padding-top:18px}
    h1{font-size:clamp(23px,3vw,34px);line-height:1.3;margin:.35em 0}small,p{color:#4d6175}
    h2{margin:6px 0;font-size:25px}h3{font-size:15px;margin:16px 0 0}b{color:#007568}
    .cards,.maps{display:grid;grid-template-columns:1fr 1fr;gap:15px}.maps{gap:8px}
    figure{margin:0;background:#f1f6fa}figcaption{text-align:center;font-size:13px;padding:0 0 8px}
    article,section{padding:20px;background:white;border:1px solid #d9e3eb;border-radius:9px;min-width:0}
    article p{font-size:15px;min-height:48px}svg{display:block;width:100%;height:auto}
    section{margin:22px 0;overflow:auto}table{width:100%;border-collapse:collapse;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
    th,td{border-bottom:1px solid #d7e3e9;padding:10px}td:first-child,th:first-child{text-align:left}
    tbody tr:nth-child(5){color:#006e61;font-weight:700;background:#edf9f5}
    @media(max-width:800px){.cards{display:block}article{margin-bottom:14px}main{padding:20px 12px}}
    </style><main><header><b>WiFiNav　/　第一阶段　·　定位诊断</b>
    <h1>同一段轨迹，为什么曾把 AP 估到几十米外？</h1>
    <p>旧算法找到大致方向后，远处的候选点也能得到高分。新版更严格地检查沿途相位，降低弱包的影响，并给极远的位置更低的分数。下图没有使用楼层边界。</p></header>
    <p><strong>＋ 真实 AP 位置</strong>　　 <span style="color:#c55930">● 旧估计</span>　　 <b>● 新估计</b>　　 <span style="color:#4075c2">━ 机器人轨迹　○ 起点</span></p>
    <div class="cards">"""+cards+"""</div>
    <p>两例来自十题仿真复核，使用相同的 CSI、位姿和路线。图中轨迹与 RSSI 每 20 cm 合并显示，按米等比例绘制。左右两图比例尺各自标出。</p>
    <section><h2>在原千题信道上只更换定位算法</h2>
    <p>共 1,847 个任务与 AP 组合。P90 表示 90% 的估计误差不超过该数值。最后一行另给定整层可通行区域的外接矩形，作为离线对照。</p>
    <table><thead><tr><th>可用信息</th><th>中位误差</th><th>P90</th><th>误差 ≤ 2 m</th><th>误差 &gt; 10 m</th></tr></thead>
    <tbody>"""+table+"""</tbody></table></section>
    <p>原验证集 944 题，整栋留出补充 56 题。千题采用原版信道，和上方两个重新寻径的例子使用不同仿真版本。全部结果采用理想位姿与同包仿真 RSSI。实机精度仍待双天线标定验证。</p></main></html>"""


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder',type=Path)
    cli.add_argument('--features', action='store_true')
    a = cli.parse_args()
    if a.features:
        with (a.folder/'cases.json').open('x') as f:
            json.dump(features(a.folder/'pilot'), f)
    else:
        stats, pilot = analysis(a.folder)
        page = render(a.folder, stats, pilot)
        (a.folder/'summary.json').write_text(json.dumps(stats, indent=2, allow_nan=False))
        (a.folder/'index.html').write_text(page)
