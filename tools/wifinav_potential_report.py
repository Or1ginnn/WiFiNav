"""Read only the two Train geometry audits and previously exported floor masks."""
from pathlib import Path
import csv
import json
import numpy as np
from wifinav_grid2 import ROOT,load,digest,checked
from wifinav_potential import simple,summarize,NAV,enclosed,offset

D=ROOT/'runtime/reports/wifinav_potential_20261217'


def rows_at(path,sha):
    meta=load(checked(path/'summary.json',sha))
    plan=load(checked(path/'plan.json',meta['plan']))
    assert plan['nav']==NAV
    rows={}
    for name,h in meta['files'].items():
        part=load(checked(path/name,h))
        for r in part['rows']:
            for k in ('channel','wide','shield','mutual'):
                route=r.get(k)
                if not route:
                    continue
                p=np.array(r['near'])
                q=np.array(route['points'])
                assert np.array_equal(q[[0,-1]],p[[0,-1]]) and simple(q)
                assert enclosed(p,q,np.asarray(part['centers']))==route['islands']
                assert offset(p,q)[0]==route['span'] and route['span']>=1.
                assert abs(offset(q,p)[0]-route['reverse'])<1.e-7
                assert route['length']>r['length']
                if k!='wide':
                    assert route['islands'] and route['length']+1.e-7>=r['bound']
            key=(part['key'],r['row'])
            assert key not in rows
            rows[key]=r
    assert len(rows)==488 and summarize(list(rows.values()))==meta['stats']
    return rows


def build(first,second):
    prev=rows_at(D/'run01',first)
    rows=rows_at(D/'run02',second)
    assert set(prev)==set(rows)
    # Only use the geometric map, native task IDs and old route availability.
    earlier=load(checked(D.parent/'wifinav_hand_20261217/review.json',
        'ddecf9d2b2ec3a3037a6a062a3ec2a112df4921baf5c672825bf8b389ea71757'))
    floors=[]
    for f in earlier['floors']:
        key=f['key']
        data=[]
        for i,t in enumerate(f['tasks'],1):
            idx=(key,t['id'])
            r=rows[idx]
            assert r['old']==prev[idx]['old'] and t['channel']==(r['old']=='island')
            assert np.allclose(np.array(t['lines'][0])[[0,-1]]/1000,[r['start'],r['stop']],atol=.0006)
            if r['bound'] is not None:
                assert prev[idx]['bound']<=r['bound']+1.e-7
            r.update(key=key,number=i)
            data.append(r)
        floors.append(dict(key=key,grid=f['grid'],rows=data,stats=summarize(data)))
    assert sum(len(f['rows']) for f in floors)==len(rows)
    with (D/'tasks.csv').open('w',encoding='utf-8-sig',newline='') as fh:
        writer=csv.writer(fh)
        writer.writerow(['楼层','层内编号','源行','类别','旧库分类','图上连通','几何参考米','绕障长度下界米','已核实可行绕障米','双侧分离绕障米','近路分离超过2.05米的绕障米','可明显偏离米'])
        for r in rows.values():
            writer.writerow([r[k] for k in ('key','number','row','cat','old','connected','length','bound')]+
                [r[k]['length'] if r[k] else '' for k in ('channel','mutual','shield','wide')])
    doc=dict(floors=floors,stats=summarize(list(rows.values())))
    assert doc['stats']['channel']==263 and doc['stats']['old']==94
    assert sum(r['old']!='island' and bool(r['channel']) for r in rows.values())==169
    assert sum(r['old']!='island' and bool(r['channel']) and r['channel']['length']<=1.5*r['length']
               for r in rows.values())==23
    (D/'index.html').write_text(PAGE.replace('@@DATA@@',json.dumps(doc,separators=(',',':'),allow_nan=False)),encoding='utf-8')


PAGE="""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WiFiNav · 哪些任务有另一条通道？</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f3;color:#15332f;font:15px/1.55 system-ui,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1320px;padding:28px 4%;margin:auto}h1{margin:5px 0;font-size:clamp(23px,2.3vw,34px)}p{margin:6px 0}small,.muted{font-size:13px;color:#526c67}b{color:#006b58}.brand{letter-spacing:.15em;font:700 13px monospace;color:#257063}
section,article{background:white;border:1px solid #d4e0db;border-radius:14px;overflow:hidden}section{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:center;margin:16px 0;padding:16px 22px}
table{width:100%;border-collapse:collapse}th,td{text-align:right;padding:5px;font-size:14px;border-bottom:1px solid #dee7e2}th:first-child,td:first-child{text-align:left}th{font-weight:500;color:#48655e}tr:last-child td{border:0}
.green{background:#e6f4ec;font-weight:700}nav,.row{display:flex;gap:9px;align-items:center;flex-wrap:wrap;justify-content:space-between}nav{background:#123d38;padding:14px 16px;border-radius:12px;color:white}
button,select{font:inherit;padding:7px 10px;min-height:36px;border-radius:8px;border:1px solid #bfcfc9;color:#143531;max-width:100%;background:white;cursor:pointer}button:disabled{opacity:.55}
article{margin-top:12px}article .row{padding:12px 16px}canvas{display:block;width:100%;height:clamp(310px,41vh,530px);background:#dce7e2}
#verdict{padding:12px 17px;border-left:4px solid #177966;background:#e4efe8}label{display:inline-flex;align-items:center;gap:5px;font-size:14px;cursor:pointer}input{accent-color:#126557}
i{display:inline-block;width:22px;border-top:3px solid #1d91c4}i.old{border-top:3px dashed #e39512}details{padding:14px 0}summary{cursor:pointer;font-weight:600}
@media(max-width:850px){main{padding:15px 10px}section{grid-template-columns:1fr;padding:13px;gap:10px}nav{padding:10px}button,select{font-size:14px}th,td{font-size:13px}}
</style>
<main>
<div class="brand">WIFINAV　/　TRAIN　·　2 CM</div>
<h1>哪些找物任务有另一条通道？</h1>
<p>10 个楼层，488 条任务。固定起点和参考停车点，只检查能否从障碍物的另一侧通过。这里没有加入 AP 或信号强度。</p>
<section><div><strong>原来记录 94 条，这次找到 <b>263 条</b>。</strong>
<p>新增的 169 条里，有 23 条只需多走一半以内。其余新找到的路线都更远。表格只按路长分组，未修改选路规则。优先展示近路分离超过 2.05 m 的例子。</p>
<small>“最多可能”允许经过重复节点，也未要求两路明显分开，因此只作上限。“找到可走路线”已检查双向移动、楼层和路线分离。</small></div>
<table><thead><tr><th>绕行总长</th><th>找到可走路线</th><th>最多可能</th></tr></thead>
<tbody id="summary"></tbody></table></section>
<nav>
<select id="group" aria-label="查看范围"><option value="new">新发现 · 多走不超过一半</option><option value="short">多走不超过一半</option><option value="added">全部新发现</option><option value="long">找到的绕行超过两倍</option><option value="ideal">近路有超过 2.05 m 分离段</option><option value="any">找到绕障通道</option><option value="all">全部任务</option></select>
<select id="floor" aria-label="楼层"></select>
<div class="row"><button id="prev" aria-label="上一条">‹</button><select id="task" aria-label="任务"></select><button id="next" aria-label="下一条">›</button></div><span id="count"></span></nav>
<article><div class="row"><strong id="name"></strong><div class="row"><label><input type="checkbox" checked id="near"><i class="old"></i>几何近路</label><label><input type="checkbox" checked id="alt"><i></i>可行绕障路线</label><button id="zoom">放大路线</button></div></div>
<canvas id="map" aria-label="同一任务的近路和绕障路线"></canvas>
<div id="verdict"></div><div class="row muted" id="meta"></div>
</article>
<details><summary>判定方法和限制</summary>
<p>同一条任务，两条走法与同一障碍物分处两侧，且绕行路线至少连续 1 m 与近路相距 0.5 m 以上。排除自交、重复位置和近距离折返。蓝线仅证明另一种走法可行。未找到时不画蓝线。</p>
<p>“近路有超过 2.05 m 分离段”是一项理想化测试。假定蓝线两侧 0.5 m 内信号好，其余地方都是严重弱网，近路能否连续超过 2.05 m 落在带外？这个筛选逐题独立，不等于一个 AP 能实现这种覆盖，也没有排除近路旁边的微调。</p>
<p>上限只适用于本次固定终点、2 cm 导航图和障碍物判据。绕行路长按三维距离计算，图中为水平投影。汇总每条任务仅计一次，长度分组相互包含。原库来自同一批 10 cm 搜索。未运行导航模型。</p></details>
</main><script>
const D=@@DATA@@,$=id=>document.getElementById(id),cats={chair:'椅子',bed:'床',plant:'盆栽',tv_monitor:'电视',toilet:'马桶',sofa:'沙发'},fmt=v=>v.toFixed(2);
for(const [b,n] of [['1.25','不超过近路的 1.25 倍'],['1.5','不超过近路的 1.5 倍'],['2.0','不超过近路的 2 倍'],['all','不限长度']]){
 const a=b==='all'?{found:D.stats.channel,upper:D.stats.potential}:D.stats.bins[b];
 $('summary').innerHTML+='<tr class="'+(b==='1.5'?'green':'')+'"><td>'+n+'</td><td>'+a.found+' / 488</td><td>'+a.upper+' / 488</td></tr>'}
const all=D.floors.flatMap(f=>f.rows),byKey=Object.fromEntries(D.floors.map(f=>[f.key,f]));
let pool=[],at=0,zoom=false;
const route=t=>$('group').value==='ideal'?t.shield:t.channel;
function group(){
 const mode=$("group").value;return all.filter(t=>{
 const a=t.channel,n=t.old!=='island',short=a&&a.length<=1.5*t.length+1e-7;
 return {new:n&&short,short,added:n&&a,long:a&&a.length>2*t.length+1e-7,ideal:t.shield,any:a,all:true}[mode]})}
function floors(){
 const a=group(),list=$('floor');list.replaceChildren(new Option('全部楼层',''));
 for(const f of D.floors){const n=a.filter(t=>t.key===f.key).length;if(n)list.add(new Option(f.key+' · '+n+' 条',f.key))}
 tasks()
}
function tasks(){
 pool=group().filter(t=>!$('floor').value||t.key===$('floor').value);
 pool.sort((a,b)=>Number((route(b)?.reverse||0)>2.05)-Number((route(a)?.reverse||0)>2.05)||(route(a)?.length/a.length||100)-(route(b)?.length/b.length||100));
 $('task').replaceChildren(...pool.map((t,j)=>new Option((j+1)+' · 找'+cats[t.cat]+' · '+t.row,j)));
 show(0)
}
function show(i){
 at=i;const t=pool[i],a=route(t);$('task').value=i;$('count').textContent=(i+1)+' / '+pool.length;
 $('prev').disabled=i===0;$('next').disabled=i+1===pool.length;
 $('name').textContent=t.key+'　·　找'+cats[t.cat]+'　·　源行 '+t.row;
 $('verdict').innerHTML='近路 <b>'+fmt(t.length)+' m</b>　'+(a?'绕行 <b>'+fmt(a.length)+' m</b>　多走 '+fmt(a.length-t.length)+' m（'+fmt(a.length/t.length)+' 倍路长）':t.bound?'当前搜索未找到满足条件的简单绕障路线。':'本图没有符合判据的绕障通道。');
 $('meta').textContent='原路线库　'+({single:'仅收录近路',other:'有备选，未记录绕障',island:'已记录绕障'})[t.old]+(a?'　·　绕行侧连续分离 '+fmt(a.span)+' m　·　近路侧连续分离 '+fmt(a.reverse)+' m':'');
 draw()
}
function draw(){
 const t=pool[at],a=route(t),f=byKey[t.key],g=f.grid,[h,w]=g.shape,[x,y]=g.origin;
 if(!f.bg){const b=f.bg=document.createElement('canvas');b.width=w;b.height=h;const ctx=b.getContext('2d'),im=ctx.createImageData(w,h),bits=atob(g.mask);
 for(let i=0;i<h*w;i++)if(bits.charCodeAt(i>>3)&(128>>(i%8)))im.data.set([255,255,252,255],4*i);ctx.putImageData(im,0,0)}
 const c=$('map'),W=c.clientWidth,H=c.clientHeight,d=devicePixelRatio||1;c.width=W*d;c.height=H*d;const ctx=c.getContext('2d');ctx.scale(d,d);
 const pts=t.near.concat(a?a.points:[]),X=pts.map(p=>p[0]),Y=pts.map(p=>p[1]);
 const [l,r,u,b]=zoom?[Math.min(...X)-.3,Math.max(...X)+.3,Math.min(...Y)-.3,Math.max(...Y)+.3]:[x,x+w*.02,y,y+h*.02];
 const scale=Math.min((W-48)/(r-l),(H-48)/(b-u)),dx=W/2-(l+r)/2*scale,dy=H/2-(u+b)/2*scale;
 const pos=p=>[dx+p[0]*scale,dy+p[1]*scale];
 ctx.drawImage(f.bg,...pos([x-.01,y-.01]),w*.02*scale,h*.02*scale);
 function path(pts,color,size,dash=[]){ctx.beginPath();pts.forEach((p,j)=>j?ctx.lineTo(...pos(p)):ctx.moveTo(...pos(p)));ctx.strokeStyle=color;ctx.lineWidth=size;ctx.lineJoin='round';ctx.setLineDash(dash);ctx.stroke();ctx.setLineDash([])}
 if(a&&$('alt').checked){path(a.points,'#0f4156',6);path(a.points,'#40ccff',3.8)}
 if($('near').checked){path(t.near,'#634517',4.8,[7,5]);path(t.near,'#ffcc48',2.8,[7,5])}
 ctx.font='bold 12px system-ui';[t.start,t.stop].forEach((p,i)=>{let [A,B]=pos(p);ctx.beginPath();ctx.arc(A,B,11,0,7);ctx.fillStyle=i?'#1b3646':'#087967';ctx.fill();ctx.fillStyle='white';ctx.fillText(i?'终':'起',A-6,B+4)});
 ctx.fillStyle='#193931';let m=scale>W*.22?.5:1;ctx.fillRect(15,H-14,m*scale,2);ctx.fillText(m+' m',15,H-20)
}
$('prev').onclick=()=>show(at-1);$('next').onclick=()=>show(at+1);$('floor').onchange=tasks;$('group').onchange=floors;$('task').onchange=()=>show(+$('task').value);
$('zoom').onclick=()=>{zoom=!zoom;$('zoom').textContent=zoom?'恢复全层':'放大路线';draw()};$('near').onchange=$('alt').onchange=draw;window.onresize=draw;floors()
</script></html>"""

if __name__=='__main__':
    build('e38e824fbcca5496fe155b53c147c9d7fa0a2b9db52e270bb2d22e44a591a730','1d204baae3983f5107d80e2cda953e1e047dd0b418b30ec3c85d3f2dda2819f6')
