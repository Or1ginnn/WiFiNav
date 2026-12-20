"""Render true archived grid cells and polylines, using only Python's standard library."""
import argparse
import html
import base64
import json
import hashlib
import itertools
import xml.etree.ElementTree as ET
from pathlib import Path


def load(path, pin=None):
    raw=path.read_bytes()
    if pin and hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError(f'bad receipt for {path}')
    return json.loads(raw)


def pairs(src):
    rec=load(src/'verified.json')
    d=src/'review'
    manifest=load(d/'manifest.json',rec['review'])
    v=load(d/'view.json',manifest['view'])
    assert v['summary']==load(d/'summary.json',manifest['summary'])
    records=rec.get('items',[rec])
    assert len(records)==len(v['tasks'])==len(v['summary']['cases'])
    for item in records:
        t,=(x for x in v['tasks'] if x['id']==item['id'])
        c,=(x for x in v['summary']['cases'] if x['id']==item['id'])
        assert t['id']==item['id']==c['id'] and c['selected_2cm']==item['new'] and c['original_2cm']==item['old']
        assert v['summary']['step']==.02 and t['options'][1]['site']['rank']==item['ap']
        a,b=t['options']
        assert a['base']['points']==b['base']['points']
        opts=[dict(o,field=v['floors'][t['floor']]['maps'][o['map']]) for o in (a,b)]
        yield dict(item,kind=b['kind']),opts,c['selected_5cm']


def result(m,kind=None):
    if kind=='over':
        return '固定停点无达标解'
    if not m['confirmed']:
        return '最优路未确认'
    if m['hit'] and m['material']:
        return '达到目标'
    return '偏离不足 20 cm' if m['gap_m']<.2 else '通信改善不足'


def brief(m,kind=None):
    if kind=='over':
        return '固定停点无达标解'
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
    step=g['step']
    assert step in (.02,.05)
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
        return ((x-left)/step+.5,(y-top)/step+.5)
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
        size=window[2]/step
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
            layer.append(f'<g transform="translate({x0+size*.05} {y0+size*.92})"><rect width="{1/step+12}" height="{text*1.75}" x="-6" y="{-text*1.1}" fill="white"/><path d="M0 0v3h{1/step}v-3" fill="none" stroke="#122234" stroke-width="1.3"/><text x="{.5/step}" y="-1" text-anchor="middle" font-size="{text}" fill="#122234">1 m</text></g>')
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
    if o.get('kind')=='over':
        summary='无达标解，仅显示最短路'
        extra='当前固定停点没有满足通信约束的路线。'
    return f"""<article><h2>{tag} AP {n}<span>{result(m,o.get('kind'))}</span></h2>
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


def pilot(folder):
    base=folder.parent/'wifinav_task_ap_20261219_fine_final01'
    manifest=load(base/'manifest.json','238b320b5a5c75cc561ab94598009ab10f68d03d26ff2f0db7da02312f42044f')
    view=load(base/'view.json',manifest['view'])
    assert view['summary']==load(base/'summary.json',manifest['summary'])
    old=load(base/'sources/old_2cm_cohort.json',view['summary']['old_pin'])
    assert len(old['rows'])==20
    items=[]
    for t in view['tasks']:
        x=t['transfer']
        a,b=t['options']
        layers=view['floors'][t['floor']]['maps']
        items.append((dict(number=t['number'],ap=b['site']['rank'],id=t['id'],
                           old=x['old']['metrics'],new=x['new']['metrics']),
                      [dict(o,field=layers[o['map']]) for o in (a,b)],x['screen']))
    return old['rows'],items


def export_selection(folder,outcome,items):
    import csv
    used=set()
    rows=[]
    for n in range(1,21):
        selected=outcome['known2'][str(n)]
        r,options,_=next(v for v in items if v[0]['number']==n and v[0]['ap']==selected['ap'])
        old,new=options
        site=new['site']
        xyz=site['xyz']
        floor,row=r['id'].split(':')
        key=floor,tuple(round(x*1000) for x in xyz)
        assert key not in used and site['distance']>=1.3 and not site['failed']
        used.add(key)
        assert new['base']['points']==old['base']['points']
        a,b=new['base'],new['alt']
        assert selected['known'] and b and b['verdict']=='pass'
        m=selected['metrics']
        gap=new.get('max_gap',0.)
        gain=a['exposed']-b['exposed']
        strict=gap>=.2 and (a['verdict']=='fail' or (not a['uncertain'] and not b['uncertain'] and gain>=.5))
        assert strict==(n in outcome['strict2']) and m==r['new'] and m['confirmed']
        assert abs(m['gap_m']-gap)<1e-7 and abs(m['saved_m']-gain)<1e-7
        rows.append([n,floor,row,old['site']['rank'],site['rank'],*xyz,a['verdict'],b['verdict'],
                     round(gap*100,4),round(a['length'],5),round(b['length'],5),round(b['length']-a['length'],5),
                     round(a['exposed'],5),round(b['exposed'],5),round(gain,5),int(strict),new['kind'],
                     selected['receipt']])
    with (folder/'assignment.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['题号','楼层','源行','原 AP','选定 AP','X(m)','Y(m)','Z(m)','最短路通信','最优路通信',
                    '最大偏离(cm)','最短路(m)','最优路(m)','额外路长(m)','最短路弱区(m)','最优路弱区(m)',
                    '弱区减少(m)','严格命中','类别','复核收据 SHA256'])
        w.writerows(rows)


def overview(folder,rows,items,names):
    from collections import defaultdict
    ranking=load(folder/'sparse/rank2.json','f22259133a90bf8d53f1f320953dd1cd130fc52c6130c0962751ab18be93c3cc')
    groups=defaultdict(list)
    def target(m):
        return bool(m['hit'] and m.get('material'))
    def metric(m):
        return f"{m['gap_m']*100:.1f} cm / {m['saved_m']:.2f} m" if m['confirmed'] else '最优路待核'
    outcome=load(folder/'result.json','cfb527da5f26e502b087a8499ae5f32e70119978ed1e9d61b08188034db8282b') if (folder/'result.json').exists() else None
    running=outcome is None
    if running and (folder/'wave2.json').exists():
        outcome=load(folder/'wave2.json','2d08e8a3e13a592827352347fa4d31c77bca3c619e638690dc838f96f459b6cf')
    for i,(r,opts,coarse) in enumerate(items):
        groups[r['number']].append((r,names[i]))
    body=[]
    confirmed=set()
    for row in rows:
        n=row['number']
        links=[]
        picked=outcome['known2'].get(str(n)) if outcome else None
        for r,file in groups[n]:
            assert r['old']==row['metrics'] and r['id']==row['id']
            ok=target(r['new'])
            final=bool(picked and picked['ap']==r['ap'])
            if final:
                assert r['new']==picked['metrics']
            if ok and (not outcome or final):
                confirmed.add(n)
            label='已选 · ' if final else ''
            ap=r['ap']
            tag='达到目标' if ok else '待核' if not r['new']['confirmed'] else '未达目标'
            if r.get('kind')=='over':
                links.append(f'<a class="miss" href="{file}">AP {ap}　固定停点无达标解</a>')
                continue
            links.append(f'<a class="{"ok" if ok else "miss"}" href="{file}">{label}AP {ap}　{metric(r["new"])} · {tag}</a>')
        pick=ranking['picks'].get(str(n))
        pair=' / '.join(k.rsplit('.',1)[-1] for k in pick['hybrid']) if pick else '保留'
        for link in sorted(folder.glob(f'screen{n:02d}-ap*.html')):
            rank=link.stem.split('-ap')[-1]
            pair+=f'<a href="{link.name}">查看 AP {rank} 初筛图</a>'
        if not links:
            links=['尚无 2 cm 新布局结果']
        body.append(f'<tr><td>{n:02d}</td><td>{metric(row["metrics"])}</td><td>{pair}</td><td>{"".join(links)}</td></tr>')
    before=sum(target(t['metrics']) for t in rows)
    assert before==3
    if outcome:
        if not outcome['unmatched']:
            export_selection(folder,outcome,items)
        assert confirmed==set(outcome['strict2'])
        stage='首轮完整分配，正在补试。' if running else '本轮分配已完成。'
        note=f"{stage}匹配 {len(outcome['known2'])}/20 题，严格命中 {len(confirmed)}/20。"
        if not running:
            note+='扩池前逐题选址确认 7 题。'
        if not outcome['unmatched']:
            note+='<a href="assignment.csv">下载 20 题 AP 坐标和路线指标</a>'
    else:
        note=f"已有 {len([v for v in groups.values() if v])}/20 题复核过至少一个候选，其中 {len(confirmed)} 题有命中记录。最终同层分配仍在核验。"
    page=PAGE.split('</style>')[0].replace('WiFiNav · 同题两处 AP 对照','WiFiNav · 20 题选址复核')
    page+='''a{display:block;text-decoration:underline;text-underline-offset:3px;padding:3px 0}
    a.ok{color:#006441;font-weight:650}a.miss{color:#175c98}
    th,td{padding:9px 12px;white-space:nowrap}td:last-child,th:last-child{text-align:left}
    .sheet{overflow:auto;background:white;padding:4px 8px;border-radius:12px;margin:18px 0}
    </style><main><small>WiFiNav　/　固定开发小批　/　2 cm 整图复核</small>
    <h1>换 AP 后，路线分开了多少？</h1>'''
    page+=f'<p>原布局有 {before}/20 题达到目标。{note}</p>'
    page+='''<p>每个结果显示最大偏离和累计少走的严重弱区。点击 AP 查看同一道题在原布局与新布局下的两条路线。绿色链接表示该候选通过严格目标。</p>
    <div class="sheet"><table><tr><th>题号</th><th>2 cm 原布局</th><th>本轮 5 cm 送审 AP</th><th>2 cm 已复核 AP · 偏离 / 弱区减少</th></tr>'''
    page+=''.join(body)+'''</table></div><footer>同一题只计一次。最优路已确认达标、偏离至少 20 cm，且严重弱区累计减少至少 0.50 m 或由超限转为达标。最短路本身达标不扣分。保留上次送审位置和未决结果。候选命中不能直接外推到 1,000 题。</footer></main></html>'''
    (folder/'index.html').write_text(page,encoding='utf-8')


def previews(folder):
    source=folder.parent/'wifinav_task_ap_20261219_last01'
    for path in sorted(folder.glob('preview*_*.json')):
        record=load(path)
        assert record['pool']=='b17e3c062a7c59dd331e308c5703e07bc43454def1c88093bf3ff1f991de9bd3'
        assert record['pilot']=='3465e23f5813cf5e2ec2e3c2520976b0c87a2f88e33d5765468b782f1b23daaa'
        m=load(source/'manifest.json',record['pilot'])
        view=load(source/'view.json',m['view'])
        n=record['number']
        t,=(v for v in view['tasks'] if v['number']==n)
        data=load(folder/'dense'/(record['key']+'.json'),record['record'])
        assert data['options'][str(n)]==record['option'] and data['field']==record['field']
        assert data['plan']==record['plan']
        load(folder/'dense/plan.json',record['plan'])
        old=t['options'][0]
        a=dict(old,field=view['floors'][t['floor']]['maps'][old['map']])
        b=dict(record['option'],field=record['layer'])
        assert a['base']['points']==b['base']['points'] and a['field']['step']==b['field']['step']==.05
        assert all(a['field'][k]==b['field'][k] for k in ('origin','shape','mask','n'))
        pts=[pt for o in (a,b) for line in (o['base'],o['alt']) if line for pt in line['points']]
        x,y=zip(*pts)
        size=max(max(x)-min(x),max(y)-min(y),1.)*1.32
        window=((min(x)+max(x)-size)/2,(min(y)+max(y)-size)/2,size)
        prior=t['options'][t['selected']]
        content=panel(a,a['metrics'],'原布局',window)+panel(b,b['metrics'],'新布局',window)
        detail=(f"上轮 AP {prior['site']['rank']} 的结果为{brief(prior['metrics'])}。"
                f"扩池后 AP {b['site']['rank']} 的结果为{brief(b['metrics'])}。本页只展示 5 cm 初筛，最终命中以 2 cm 复核为准。")
        page=PAGE.replace('2 cm 信号场','5 cm 初筛信号场').replace('@heading',f'第 {n:02d} 题　5 cm 初筛对照')
        page=page.replace('@id',html.escape(t['id'])).replace('@nav','<a href="index.html">全部 20 题</a>')
        name=f"screen{n:02d}-ap{b['site']['rank']}.html"
        (folder/name).write_text(page.replace('@body',content).replace('@detail',detail),encoding='utf-8')


def render(folder,cohort=False):
    items=[case for src in sorted(folder.glob('*/verified.json')) for case in pairs(src.parent)]
    if cohort:
        rows,previous=pilot(folder)
        items=sorted(previous+items,key=lambda v:v[0]['number'])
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
        if cohort:
            nav='<a href="index.html">全部 20 题</a>'+nav
        header=f"第 {rec['number']:02d} 题　{result(rec['new'],rec.get('kind'))}"
        detail=f"新位置在 5 cm 初筛中{brief(coarse)}。同一位置在 2 cm 复核中{brief(rec['new'])}。"
        if rec.get('kind')=='over':
            detail='这个 AP 在 2 cm 完整通行图上没有到固定停车点的达标路线，保留结果用于对照。'
        content=''.join(panel(o,m,label,window) for o,m,label in zip(opts,[rec['old'],rec['new']],['原布局','新布局']))
        page=PAGE.replace('@nav',nav).replace('@id',html.escape(rec['id'])).replace('@heading',header)
        page=page.replace('@detail',detail).replace('@body',content)
        (folder/names[idx]).write_text(page,encoding='utf-8')
        if not idx and not cohort:
            (folder/'index.html').write_text(page,encoding='utf-8')
        print(names[idx],header,detail)
    if cohort:
        previews(folder)
        overview(folder,rows,items,names)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--cohort',action='store_true')
    args=parser.parse_args()
    render(args.folder,args.cohort)
