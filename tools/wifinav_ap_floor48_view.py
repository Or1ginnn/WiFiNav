"""Build a self-contained visual audit from the frozen paired 2 cm results."""
import base64
from html import escape
from pathlib import Path
import sqlite3
import struct
import sys
from types import SimpleNamespace
import zlib

import numpy as np

from wifinav_ap_floor48_run import checked, digest, h, inputs, load, locked, previous, shared


def background(xyz, db, u):
    """2 cm pixel centers, native +x to the right and +z down."""
    xy = xyz[:,::2]
    origin = xy.min(axis=0)
    ij = np.rint((xy-origin)/.02).astype(int)
    assert np.max(np.abs(origin+ij*.02-xy))<1e-5
    w,hgt = ij.max(axis=0)+1
    img = np.zeros((hgt,w,3),np.uint8)
    img[:] = [225,231,234]
    colors = np.array([[252,253,252],[250,189,118],[173,154,207]],np.uint8)
    img[ij[:,1],ij[:,0]] = colors[np.where(u,2,db < -75)]
    def chunk(tag,data):
        return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    raw = b''.join(b'\x00'+r.tobytes() for r in img)
    png = (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,hgt,8,2,0,0,0))+
           chunk(b'IDAT',zlib.compress(raw,9))+chunk(b'IEND',b''))
    return origin, f'<image x="-.5" y="-.5" width="{w}" height="{hgt}" href="data:image/png;base64,{base64.b64encode(png).decode()}" style="image-rendering:pixelated"/>'


def materialize(root, p, f, report):
    """Read-only. Independently solve each displayed assignment and check all compact metrics."""
    grid = h.sources()[0]
    inv = previous('inventory')
    cache = h.pool.Signals.__new__(h.pool.Signals)
    cache.pin,cache.p,cache.grid = report['pool'],f,grid
    cache.rxdir,cache.fields = h.BASE/'grids',{}
    cache.conn = sqlite3.connect('file:'+str(root/'fine/blocks.sqlite')+'?mode=ro',uri=True)
    result = {}
    for k,b in p['floors'].items():
        prior = h.old(k)
        ground = np.load(checked(cache.rxdir/(k+'.npy'),b['rx2']))
        for arm in ['small','expanded']:
            for s in sorted({str(report['rows'][k+':'+i][arm]['ap']) for i in b['lines']}):
                key = k+'.'+s
                need = [k+':'+i for i in b['lines'] if str(report['rows'][k+':'+i][arm]['ap'])==s]
                if (key,arm) in result:
                    continue
                if key in f['jobs']:
                    db,u = cache.field(key)
                    data = h.solve_field(cache,key,need)
                    assert data['field']==report['fields'][key]
                    options = data['options']
                elif s==b['anchor']:
                    with np.load(checked(h.BASE/'fields'/(k+'.npz'),prior['field'])) as z:
                        assert np.array_equal(z['xyz'],ground)
                        db,u = z['clean'],z['uncertain']
                    orig = p['jobs'][b['order'][0]]['prior']
                    options = {n:dict(prior['rows'][n.split(':')[1]],site=orig) for n in need}
                else:
                    a = inv[k]['sites'][s]
                    signal,_,_ = shared.field(a,'fine',grid,prior,ground)
                    _,db,u = signal
                    job = dict(p['jobs'][key],rx=b['rx2'],n=b['n2'])
                    old = SimpleNamespace(p=dict(jobs={key:job}),grid=grid,rxdir=cache.rxdir,
                                          field=lambda name:(db,u),pin=cache.pin)
                    options = h.solve_field(old,key,need)['options']
                for n,r in options.items():
                    assert shared.compact(r)==report['rows'][n][arm], (arm,n)
                    assert r['base']['points']==b['lines'][n.split(':')[1]]['xy']
                result[key,arm] = (options,*background(ground,db,u))
                print('verified',k,arm,s,len(need),flush=True)
    cache.conn.close()
    return result


def diagram(n,r,reference):
    k = n.split(':')[0]
    tabs = []
    for arm in ('small','expanded'):
        record = r[arm]
        options,org,back = reference[k+'.'+str(record['ap']),arm]
        row = options[n]
        xy = [(np.array(row[key]['points'])-org)/.02 if row[key] else None for key in ('base','alt')]
        tabs.append((xy,back,record))
    all_xy = np.vstack([v for xy,_,_ in tabs for v in xy if v is not None])
    center = (all_xy.max(axis=0)+all_xy.min(axis=0))/2
    width = max(120.,*(np.ptp(all_xy,axis=0)*[1.,1.6]+55))
    x,y = center[0]-width/2,center[1]-width/3.2
    scale = width/480
    def line(a,col,weight,dash=''):
        points = ' '.join(f'{x:.3f},{y:.3f}' for x,y in a)
        return f'<polyline fill="none" stroke="{col}" stroke-width="{weight*scale}" {dash} stroke-linecap="round" stroke-linejoin="round" points="{points}"/>'
    def panel(idx):
        (a,b),back,q = tabs[idx]
        status = '有效' if q['strict'] else '已求解，未命中' if q['confirmed'] else '固定停点超限' if q['kind']=='over' else '最优路待核'
        title = ['上一版','48 候选'][idx]
        txt = f'<div><p><b>{title}　AP {q["ap"]}</b>　{status}</p>'
        txt += f'<svg viewBox="{x} {y} {width} {width/1.6}" role="img" aria-label="{title} 两条路线">{back}'
        if b is not None:
            txt += line(b,'#008472',4)
        txt += line(a,'#22385f',2.7,f'stroke-dasharray="{6*scale} {4*scale}"')
        txt += f'<circle cx="{a[0,0]}" cy="{a[0,1]}" r="{5*scale}" fill="#22385f" stroke="white" stroke-width="{scale}"/>'
        txt += f'<rect x="{a[-1,0]-5*scale}" y="{a[-1,1]-5*scale}" width="{10*scale}" height="{10*scale}" fill="#99265c" stroke="white" stroke-width="{scale}"/></svg>'
        if q['confirmed']:
            txt += f'<p>偏离 {100*q["gap"]:.1f} cm　弱区减少 {q["saved"]:.2f} m　路程 {q["extra_m"]:+.2f} m</p>'
        else:
            txt += '<p>没有已确认的最优路线，图中只画几何最短路。</p>'
        return txt+'</div>'
    return '<section>'+panel(0)+panel(1)+'</section>'


def build(root):
    p,_ = inputs(root)
    f = locked(root,p)
    report = load(root/'report.json')
    assert report['pool']==digest(root/'fine/pool.json')
    ref = materialize(root,p,f,report)
    s = report['summary']
    a,b = s['small']['count'],s['expanded']['count']
    html = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WiFiNav · 48 个候选位置复核</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;background:#f6f8f8;color:#20354a;max-width:1140px;padding:32px 4%;font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
header,article{color:#126b63;font-weight:650}h1{font-size:clamp(24px,4vw,40px);margin:.25em 0;line-height:1.35}main{border-block:1px solid #d3dcde;padding:12px 0;margin:20px 0}
details{border:1px solid #dbe2e6;border-radius:10px;background:white;margin-top:9px;padding:12px 16px}
summary{cursor:pointer}summary strong{margin-right:13px}small{font-size:14px;color:#536675}section{display:grid;grid-template-columns:1fr 1fr;gap:18px;font-size:14px}svg{width:100%;background:#e1e7ea;border-radius:7px;display:block}
.g{color:#007062}.l{color:#983652}.i{color:#42546e}p{margin:.5em 0}footer{font-size:14px;margin-top:25px;color:#536675}
@media(max-width:730px){section{grid-template-columns:1fr}summary small{display:block}}
</style><header>WiFiNav　 /　楼层共享 AP　 /　2 cm 复核</header>"""
    html += f'<h1>同一批 22 题，有效路线从 {a} 题变为 {b} 题</h1>'
    html += f'<article>新增 {len(s["expanded"]["gain"])}　丢失 {len(s["expanded"]["loss"])}　净变化 {(b-a)*100/22:+.1f} 个百分点</article>'
    html += '<p>两层各筛选 48 处，保留原位，每层最多 3 个位置，每题只用一个固定 AP。以下对比 5 cm 锁定后在 2 cm 上复核的原始分配，不含回退。</p>'
    html += '<main><b style="color:#22385f">┄ 几何最短路</b>　<b style="color:#008472">━ 通信最优路</b>　● 起点　<span style="color:#99265c">■ 终点</span><br><small>橙色表示低于 −75 dBm，紫色表示不确定，白色表示其余可通行点，灰底无采样。两图同比例，按路线裁切。点击题目展开。</small></main>'
    def order(n):
        a = report['rows'][n]
        k,i = n.split(':')
        return (0 if n in s['expanded']['gain'] else 1 if n in s['expanded']['loss'] else 2 if a['expanded']['strict'] else 3,k,int(i))
    for j,n in enumerate(sorted(report['rows'],key=order)):
        r = report['rows'][n]
        state,k,i = order(n)
        cls,tag = [('g','新增'),('l','丢失'),('i','保留'),('i','均未命中')][state]
        msg = '　回退至原位' if r['fallback'] else ''
        html += '<details'+(' open' if j==0 else '')+f'><summary><strong class="{cls}">{tag}</strong>{escape(k)} · 源行 {i}　<small>AP {r["small"]["ap"]} → {r["expanded"]["ap"]}　最短路 {r["original"]["base_length"]:.2f} m{msg}</small></summary>'
        html += diagram(n,r,ref)+'</details>'
    html += '<footer>严格命中要求已确认达标的通信最优路偏离至少 20 cm，并且少走至少 0.50 m 确定严重弱区或使超限恢复达标。收益按同一张图中的两条路线相减。两层开发样本不代表完整验证集。</footer></html>'
    with (root/'index.html').open('xb') as output:
        output.write(html.encode())
    print('review',digest(root/'index.html'))


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    assert __debug__ and root.parent==shared.ROOT and root.name.startswith('wifinav_ap_floor48_')
    build(root)
