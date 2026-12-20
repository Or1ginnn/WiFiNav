"""Render true archived grid cells and polylines, using only Python's standard library."""
import base64
import json
import hashlib
import itertools
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import argparse
import html


def load(path, pin=None):
    raw=path.read_bytes()
    if pin and hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError(f'bad receipt for {path}')
    return json.loads(raw)


def pair(src):
    rec=load(src/'verified.json')
    d=src/'review'
    manifest=load(d/'manifest.json',rec['review'])
    v=load(d/'view.json',manifest['view'])
    assert v['summary']==load(d/'summary.json',manifest['summary'])
    t,=v['tasks']
    c,=v['summary']['cases']
    assert t['id']==rec['id']==c['id'] and c['selected_2cm']==rec['new'] and c['original_2cm']==rec['old']
    assert v['summary']['step']==.02 and t['options'][1]['site']['rank']==rec['ap']
    a,b=t['options']
    assert a['base']['points']==b['base']['points']
    opts=[dict(o,field=v['floors'][t['floor']]['maps'][o['map']]) for o in (a,b)]
    return rec,opts,c['selected_5cm']


def result(m):
    if not m['confirmed']:
        return '最优路未确认'
    if m['hit'] and m['material']:
        return '达到目标'
    return '偏离不足 20 cm' if m['gap_m']<.2 else '通信改善不足'


def brief(m):
    if not m['confirmed']:
        return '最优路未确认'
    return f"偏离 {100*m['gap_m']:.1f} cm，弱区减少 {m['saved_m']:.2f} m"


def bits(raw,n):
    b=base64.b64decode(raw)
    return [bool(b[i//8] & (128>>(i%8))) for i in range(n)]


def panel(o,m,tag,window):
    n=o['site']['rank']
    a,b=o['base'],o['alt']
    g=o['field']
    assert g['step']==.02
    h,w=g['shape']
    mask=bits(g['mask'],h*w)
    assert sum(mask)==g['n']
    red=iter(bits(g['weak'],g['n']))
    flags=bits(g['uncertain'],g['n'])
    assert sum(flags)==g['unstable']
    values=iter(3 if u else 2 if weak else 1 for u,weak in zip(flags,red))
    cells=[next(values) if m else 0 for m in mask]
    left,top=g['origin']
    def point(x,y):
        return ((x-left)/.02+.5,(y-top)/.02+.5)
    def xy(p):
        x,y=point(*p)
        return f'{x:.3f},{y:.3f}'
    # Draw runs of cells without smoothing. Both panels have identical transforms.
    shapes={1:[],2:[],3:[]}
    for j in range(h):
        i=0
        for name,run in itertools.groupby(cells[j*w:(j+1)*w]):
            width=len(list(run))
            if name:
                shapes[name].append(f'M{i} {j}h{width}v1h-{width}Z')
            i+=width
        assert i==w
    def chart(zoom):
        x0,y0=point(*window[:2])
        size=window[2]/.02
        box=f'{x0} {y0} {size} {size}' if zoom else f'-16 -16 {w+32} {h+32}'
        s=(size if zoom else max(w,h))*.007
        text=s*4.2
        layer=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box}" role="img" aria-label="AP {n} 轨迹对比图">',f'<rect width="{w}" height="{h}" fill="#26384a"/>']
        for name,c in [(1,'#eef3f4'),(2,'#ffb4a4'),(3,'#9687b4')]:
            cls='weak' if name==2 else 'area'
            layer.append(f'<path class="{cls}" fill="{c}" shape-rendering="crispEdges" d="{"".join(shapes[name])}"/>')
        for r,cls,color,dash in [(b,'radio','#0065c1',''),(a,'short','#171e2c',f'stroke-dasharray="{s*2.5} {s*2}"')]:
            if not r:
                continue
            pts=' '.join(xy(p) for p in r['points'])
            layer.append(f'<g class="{cls}" fill="none" stroke-linejoin="round" stroke-linecap="round" {dash}><polyline points="{pts}" stroke="white" stroke-width="{s*1.85}"/><polyline points="{pts}" stroke="{color}" stroke-width="{s}"/></g>')
        ap=o['site']['xyz']
        for name,p,c in [('起',a['points'][0],'#116751'),('终',a['points'][-1],'#6748a3'),('AP',(ap[0],ap[2]),'#9b4500')]:
            if zoom and name=='AP':
                continue
            x,y=point(*p)
            layer.append(f'<circle cx="{x}" cy="{y}" r="{text*.92}" fill="{c}" stroke="white" stroke-width="{s*.7}"/><text x="{x}" y="{y+text*.34}" fill="white" font-weight="700" text-anchor="middle" font-size="{text}">{name}</text>')
        if zoom:
            layer.append(f'<g transform="translate({x0+size*.05} {y0+size*.92})"><rect width="62" height="{text*1.75}" x="-6" y="{-text*1.1}" fill="white"/><path d="M0 0v3h50v-3" fill="none" stroke="#122234" stroke-width="1.3"/><text x="25" y="-1" text-anchor="middle" font-size="{text}" fill="#122234">1 m</text></g>')
        layer.append('</svg>')
        svg=''.join(layer)
        ET.fromstring(svg)
        return svg
    summary=brief(m) if b else '未确认，图中仅显示最短路'
    rows=[]
    for name,key in [('总长','length'),('累计严重弱区','exposed'),('最长连续严重弱段','high')]:
        def cell(route):
            return f"{route[key]:.2f} m" if route else '—'
        rows.append(f'<tr><td>{name}</td><td>{cell(a)}</td><td>{cell(b)}</td></tr>')
    status={'pass':'达标','fail':'超限','unknown':'待核'}
    verdict=lambda x:status.get(x['verdict'],'待核') if x else '待核'
    extra=f"通信最优路多走 {b['length']-a['length']:.2f} m。" if b else '此点保留待核或无解记录。'
    return f"""<article><h2>{tag} AP {n}<span>{result(m)}</span></h2>
    <section class="zoom">{chart(True)}</section><section class="floor">{chart(False)}</section>
    <div class="big"><b>{summary}</b></div>
    <table><tr><th>计量项</th><th>几何最短路</th><th>通信最优路</th></tr>
    {''.join(rows)}<tr><td>通信判定</td><td>{verdict(a)}</td><td>{verdict(b)}</td></tr></table>
    <p>{extra}</p></article>"""


PAGE="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WiFiNav · 同题两处 AP 对照</title>
<style>
*{box-sizing:border-box}body{font:16px/1.55 -apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;color:#172535;background:#f2f5f8;margin:0}
main{max-width:1080px;margin:auto;padding:30px 24px}h1{font-size:clamp(23px,3vw,32px);margin:.35em 0}small,h2 span,footer{color:#52677b;font-size:14px}small{font-weight:650;letter-spacing:.06em}
p{margin:8px 0 14px}article{border:1px solid #d5e0e8;background:white;border-radius:13px;padding:18px;min-width:0}
h2{margin:0 0 12px;font-size:20px}h2 span{float:right;font-weight:500;line-height:31px}
.container{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}
svg{display:block;width:100%;border-radius:6px}
label{margin:0 14px 0 2px;cursor:pointer;white-space:nowrap}input{accent-color:#0b62b1}
input:not(:checked)+label{opacity:.58}#s:not(:checked)~.container .short,#r:not(:checked)~.container .radio,#z:checked~.container .zoom,#z:not(:checked)~.container .floor{display:none}
#w:not(:checked)~.container .weak{fill:#eef3f4}table{width:100%;text-align:right;font-size:15px;font-variant-numeric:tabular-nums;border-collapse:collapse}th,td{padding:7px 0;border-bottom:1px solid #e1e7ed}tr>:first-child{text-align:left}th{font-weight:500;color:#61768b;font-size:13px}.big{margin:14px 0 6px}.big b{color:#0758a4;font-size:18px}article p{margin:15px 0 2px}
@media(max-width:690px){.container{grid-template-columns:1fr}main{padding:16px}label{font-size:14px;line-height:32px}}
nav{display:flex;flex-wrap:wrap;gap:9px;margin:10px 0 18px}
nav a{display:block;padding:6px 14px;color:#095ead;border:1px solid #b9ccde;border-radius:8px;background:white;text-decoration:none}
nav a.active{background:#095ead;color:white}svg{background:#26384a;aspect-ratio:1}
</style><main><small>WiFiNav　/　逐题 AP 选址　/　2 cm 信号场</small>
<nav>@nav</nav><h1>@heading</h1><p>@detail</p>
<input id="s" type="checkbox" checked><label for="s">黑虚线 · 几何最短路</label>
<input id="r" type="checkbox" checked><label for="r" style="color:#0560b1">蓝线 · 通信最优路</label>
<input id="w" type="checkbox" checked><label for="w" style="color:#a73824">红色 · 低于 −75 dBm</label>
<input id="z" type="checkbox"><label for="z">查看整层和 AP 位置</label>
<div class="container">@body</div>
<footer>@id　·　同一 2 cm 通行图、起点和停车点。切换整层可查看 AP。深色区域没有接收格，灰紫色表示信号不稳定。最大偏离为通信最优路到几何最短路的单向最大水平距离。选址目标要求偏离至少 20 cm，且累计严重弱区减少至少 0.50 m 或从超限变为达标。仅使用离线仿真和路线求解。</footer></main></html>"""


def render(folder):
    items=[pair(src.parent) for src in sorted(folder.glob('*/verified.json'))]
    assert items
    names=[f"q{r['number']:02d}-ap{r['ap']}.html" for r,_,_ in items]
    assert len(set(names))==len(names)
    for idx,(rec,opts,coarse) in enumerate(items):
        pts=[pt for o in opts for line in [o['base'],o['alt']] if line for pt in line['points']]
        x,y=zip(*pts)
        size=max(max(x)-min(x),max(y)-min(y),1.)*1.32
        window=((min(x)+max(x)-size)/2,(min(y)+max(y)-size)/2,size)
        nav=''.join(f'<a class="{"active" if j==idx else ""}" href="{names[j]}">{r["number"]:02d} · AP {r["ap"]}</a>'
                    for j,(r,_,_) in enumerate(items))
        header=f"第 {rec['number']:02d} 题　{result(rec['new'])}"
        detail=f"新位置在 5 cm 初筛中{brief(coarse)}。同一位置在 2 cm 复核中{brief(rec['new'])}。"
        content=''.join(panel(o,m,label,window) for o,m,label in zip(opts,[rec['old'],rec['new']],['原布局','新布局']))
        page=PAGE.replace('@nav',nav).replace('@id',html.escape(rec['id'])).replace('@heading',header)
        page=page.replace('@detail',detail).replace('@body',content)
        (folder/names[idx]).write_text(page,encoding='utf-8')
        if not idx:
            (folder/'index.html').write_text(page,encoding='utf-8')
        print(names[idx],header,detail)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    render(parser.parse_args().folder)
