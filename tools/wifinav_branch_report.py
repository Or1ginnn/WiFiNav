"""Build the one-screen, paired AP review locally. Only include real Train tasks."""
import json
import base64
from pathlib import Path
from wifinav_grid2 import ROOT,load,checked

D=ROOT/'runtime/reports/wifinav_siting_20261217'


def pair(original,new):
    meta=new['meta']
    assert original['spec']==meta['spec'] and original['nav']==meta['nav']
    assert original['job']['key']==meta['job']['key']
    count=sum(x.bit_count() for x in base64.b64decode(original['grid']['mask']))
    sites=[]
    for data,job in [(original,original['job']),(new,meta['job'])]:
        assert len(base64.b64decode(data['db']))==count*4
        assert len(base64.b64decode(data['unknown']))==count
        sites.append(dict(xyz=job['site']['xyz'],db=data['db'],mask=data['unknown']))
    assert sites[0]['xyz']!=sites[1]['xyz']
    def route(v):
        if v is not None:
            return {k:v[k] for k in ('points','length','exposed','high')}
    def result(x):
        assert x['kind'] in ('same','local','unknown')
        assert (x['alt'] is None)==(x['kind']=='unknown')
        if x['alt']:
            a,b=[base64.b64decode(x[k]['points']) for k in ('base','alt')]
            assert a[:8]==b[:8] and a[-8:]==b[-8:]
        return dict(kind=x['kind'],base=route(x['base']),alt=route(x['alt']))
    right={x['id']:x for x in new['panel']['tasks']}
    assert len(right)==len(new['panel']['tasks'])==len(original['tasks'])==34
    rows=[]
    for x in original['tasks']:
        y=right.pop(x['id'])
        assert x['category']==y['category'] and x['base']['points']==y['base']['points']
        assert abs(x['base']['length']-y['base']['length'])<1.e-7
        rows.append(dict(id=x['id'],cat=x['category'],sides=[result(x),result(y)]))
    return dict(floor=meta['job']['key'],grid=original['grid'],sites=sites,rows=rows)


def build():
    original=load(checked(D/'original34.json','c881b696fcd66be61ff3b852e60acd5c0a590a2adb7235ea8878d5eced8320ca'))
    new=load(checked(D/'dense.json','368729bf744ecf2436065a60e37a561b87a5bc49adf073aff3b60d6e25077c4e'))
    content=json.dumps(pair(original,new),separators=(',',':'),allow_nan=False)
    path=D/'index.html'
    path.with_suffix('.part').write_text(PAGE.replace('@@DATA@@',content),encoding='utf-8')
    path.with_suffix('.part').replace(path)


PAGE="""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>WiFiNav · AP 换位前后对比</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f4;color:#122e2a;font:15px/1.5 system-ui,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1640px;margin:auto;padding:26px 3.6%}header,nav,.row,.key,.tools,label,.status,.site{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,nav,.row,.tools,.site{justify-content:space-between}h1,h2,p{margin:0}h1{font-size:clamp(24px,2.1vw,34px);letter-spacing:-.03em}
.brand{font:700 12px ui-monospace,monospace;color:#167361;letter-spacing:.15em;margin-bottom:6px}
small,.note,#meta,.xy{color:#526c66;font-size:13px}button,select{background:white;border:1px solid #c9d8d2;border-radius:8px;min-height:42px;color:inherit;font:inherit;cursor:pointer;padding:7px 14px}
button:hover,select:hover{border-color:#13695a}button:disabled{opacity:.4;cursor:default}select{font-weight:650;min-width:205px}
nav{background:#153f38;color:white;padding:14px 19px;margin:20px 0 11px;border-radius:13px}nav .row{gap:7px}nav select{color:#153f38}
nav button{background:#27564d;color:white;border-color:#55786f;font-size:23px;line-height:1;padding:2px 14px}#summary{font-size:16px}#summary b{color:#c0f1dc;white-space:nowrap}#source{color:#c8dfd8;font-size:13px;margin-left:7px}
.tools{margin:10px 1px 14px;gap:9px;font-size:14px}.key{gap:16px}label{cursor:pointer;gap:6px}input{accent-color:#176450;margin:0;width:15px;height:15px}
mark{background:#fff0d6;color:#825315;padding:4px 10px;border-radius:6px;font-size:13px}
.board{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
article{background:white;border:1px solid #dae3de;border-radius:14px;overflow:hidden}
.site{padding:15px 18px 13px;gap:5px}h2{font-size:20px;display:flex;gap:10px;align-items:center}h2 em{font:700 14px ui-monospace,monospace;color:white;background:#2d6559;border-radius:6px;padding:6px 9px}
#b em{background:#2768a1}.badge{font-size:13px;background:#edf5ef;padding:4px 10px;border-radius:6px;color:#20604b}.badge.moved{color:#155788;background:#e8f3fc}.badge.wait{color:#965d15;background:#fff3db}
canvas{width:100%;height:clamp(250px,23vw,390px);display:block;background:#e7eeea;cursor:crosshair;touch-action:pan-y}
table{border-collapse:collapse;width:100%;text-align:right}th,td{padding:11px 14px;white-space:nowrap;border-top:1px solid #e3e9e6}th{font-size:13px;font-weight:500;color:#60756f}td{font-size:16px}th:first-child,td:first-child{text-align:left}tr:last-child{background:#f2f8fc;color:#124b72;font-weight:650}
.symbol{width:25px;display:inline-block;vertical-align:middle;outline:1px solid #594c29;border-top:3px dashed #ffda4f;background:#5e4d25;margin-right:8px}.blue{border-top:3px solid #28bdf9;outline-color:#103d55}
#zoom{font-size:14px;min-height:34px;padding:4px 12px}.legend{display:flex;align-items:center;gap:7px;font-size:13px;flex-wrap:wrap}.ramp{width:128px;height:10px;border-radius:10px;background:linear-gradient(90deg,#604391,#3475ab,#35898f,#65b69c,#f2cb6a)}
.dot{display:inline-block;width:11px;height:11px;border-radius:100%;background:#ca442f;margin-right:5px}.gray{background:#959b99}.foot{margin:15px 0 9px}.note{line-height:1.85}
@media(max-width:960px){th,td{font-size:13px;padding:10px 8px}.xy{width:100%}#summary{font-size:14px}.symbol{width:16px}}
@media(max-width:760px){.board{grid-template-columns:1fr}main{padding:18px 12px}nav{padding:12px}nav .row{gap:4px;width:100%}nav select{flex:1;min-width:0}#source{width:100%;margin:4px 0 0}.tools,.key{gap:10px}canvas{height:clamp(170px,46vw,320px)}.site{padding:10px 12px}.symbol{width:12px;margin-right:5px}th,td{padding:9px 5px;font-size:12px}.xy{width:auto}#meta{line-height:1.8}}
</style>
<main>
<header><div><div class="brand">WIFINAV　/　OBJECTNAV</div><h1>AP 换位前后对比</h1></div><div id="meta"></div></header>
<nav><div class="row"><button id="prev" aria-label="上一个任务">‹</button><select id="task" aria-label="选择任务"></select><button id="next" aria-label="下一个任务">›</button><span id="source"></span></div><div id="summary" aria-live="polite"></div></nav>
<div class="tools"><div class="key">
<label><input id="heat" type="checkbox" checked>信号热力图</label>
<label><input id="geo" type="checkbox" checked><span><i class="symbol"></i>几何最短路</span></label>
<label><input id="radio" type="checkbox" checked><span><i class="symbol blue"></i>通信参考路</span></label></div>
<button id="zoom">同步放大路线</button></div>
<div class="board"><article id="a"></article><article id="b"></article></div>
<div class="row foot"><div class="key"><span><i class="dot"></i>当前 AP</span><span>起 · 起点</span><span>终 · 参考停车点</span><span><i class="dot gray"></i>信号待确认</span></div>
<div class="legend">弱　−95 <span class="ramp"></span> −45 dBm　强</div></div>
<p class="note">两侧共用同一个起点和停车点。低于 −75 dBm 计入严重弱网，最长连续段不超过 2 米即达标。信号恢复不足 5 厘米时，连续段可能比累计弱网距离略长。黄虚线叠在蓝线上表示两条路重合。</p>
<p class="note">本层 34 条训练任务中，新位置有 14 条沿原路、20 条局部调整，未出现实质改道。图中是离线参考路线，候选位置尚未采用。</p></main>
<script>
const D=@@DATA@@, $=id=>document.getElementById(id),[H,W]=D.grid.shape,[ox,oz]=D.grid.origin;
const bytes=s=>Uint8Array.from(atob(s),v=>v.charCodeAt(0)), mask=bytes(D.grid.mask),index=new Int32Array(W*H).fill(-1);
let n=0;for(let i=0;i<index.length;i++)if(mask[i>>3]&(128>>(i%8)))index[i]=n++;
const names={chair:'椅子',plant:'盆栽',bed:'床',toilet:'马桶'},pad=x=>String(x).padStart(2,'0'),m=x=>x.toFixed(3);
$('meta').textContent='训练集　/　'+D.floor.replace('.',' · ')+'　/　2 cm 网格　/　34 条任务';
const colors=[[96,67,145],[52,117,171],[53,137,143],[101,182,156],[242,203,106]];
function color(db){let x=Math.max(0,Math.min(3.99999,(db+95)/12.5)),k=Math.floor(x);return colors[k].map((v,i)=>Math.round(v+(x-k)*(colors[k+1][i]-v)))}
function layer(site,heat){
 let canvas=document.createElement('canvas');canvas.width=W;canvas.height=H;
 const c=canvas.getContext('2d'),im=c.createImageData(W,H);
 for(let i=0;i<index.length;i++){const k=index[i];if(k>=0)im.data.set([...(heat?(site.u[k]?[149,155,153]:color(site.v[k])):[255,255,255]),255],4*i)}
 c.putImageData(im,0,0);return canvas
}
const sites=D.sites.map((v,i)=>{
 const s={v:new Float32Array(bytes(v.db).buffer),u:bytes(v.mask),ap:[v.xyz[0],v.xyz[2]]};
 const pane=$(i?'b':'a');pane.innerHTML='<div class="site"><h2><em>'+(i?'B':'A')+'</em>'+(i?'新 AP 位置':'原 AP 位置')+'</h2><span class="xy">X '+s.ap[0].toFixed(2)+'　Z '+s.ap[1].toFixed(2)+' m</span><span class="badge"></span></div><canvas aria-label="'+(i?'换位后':'换位前')+'路线和信号"></canvas><table><thead><tr><th>距离（米）</th><th>路长</th><th>累计弱网</th><th>最长连续弱网</th></tr></thead><tbody></tbody></table>';
 s.canvas=pane.querySelector('canvas');s.body=pane.querySelector('tbody');s.badge=pane.querySelector('.badge');
 s.layers=[layer(s,false),layer(s,true)];return s
});
let current=0,zoom=false,cursor=null,proj;
const paths=v=>{const p=new Int32Array(bytes(v.points).buffer);return Array.from({length:p.length/2},(_,i)=>[p[i*2]/1e4,p[i*2+1]/1e4])};
for(const [i,t] of D.rows.entries()){
 $('task').add(new Option(pad(i+1)+' / 34　找'+names[t.cat],i));
 for(const side of t.sides)for(const route of [side.base,side.alt])if(route)route.xy=paths(route)
}
function draw(){
 const row=D.rows[current],w=sites[0].canvas.clientWidth,h=sites[0].canvas.clientHeight;
 let center=[ox+(W-1)*.01,oz+(H-1)*.01],scale=Math.min((w-40)/(.02*W),(h-50)/(.02*H));
 if(zoom){
  const all=row.sides.flatMap(v=>v.base.xy.concat(v.alt?.xy||[]));
  let extent=[0,1].map(i=>{const d=all.map(p=>p[i]);return [Math.min(...d),Math.max(...d)]});
  center=extent.map(([a,b])=>(a+b)/2);scale=Math.max(scale,Math.min((w-56)/(extent[0][1]-extent[0][0]+.45),(h-56)/(extent[1][1]-extent[1][0]+.45)))
 }
 proj={w,h,scale,center};const pos=([x,z])=>[(x-center[0])*scale+w/2,(z-center[1])*scale+h/2];
 sites.forEach((s,i)=>{
  const canvas=s.canvas,d=Math.min(2,devicePixelRatio||1);canvas.width=w*d;canvas.height=h*d;
  const c=canvas.getContext('2d'),r=row.sides[i];c.scale(d,d);c.imageSmoothingEnabled=false;
  c.drawImage(s.layers[+$('heat').checked],...pos([ox-.01,oz-.01]),W*.02*scale,H*.02*scale);
  function stroke(p,col,size,dash=[]){c.beginPath();p.xy.forEach((v,k)=>k?c.lineTo(...pos(v)):c.moveTo(...pos(v)));c.strokeStyle=col;c.lineWidth=size;c.lineCap='round';c.lineJoin='round';c.setLineDash(dash);c.stroke();c.setLineDash([])}
  if($('radio').checked&&r.alt){stroke(r.alt,'#0d3247',7);stroke(r.alt,'#2cbeff',4.7)}
  if($('geo').checked){stroke(r.base,'#312b19',3.7,[6,6]);stroke(r.base,'#ffe164',2.3,[6,6])}
  function text(t,x,y,col){c.font='bold 12px system-ui';c.fillStyle=col;c.strokeStyle='white';c.lineWidth=3;c.strokeText(t,x,y);c.fillText(t,x,y)}
  function dot(x,y,col,r){c.beginPath();c.arc(x,y,r,0,7);c.fillStyle=col;c.fill();c.strokeStyle='white';c.lineWidth=2;c.stroke()}
  let [x,y]=pos(s.ap);
  if(x>10&&x<w-10&&y>10&&y<h-10){dot(x,y,'#ca442f',9);text('AP',x>w-43?x-30:x+11,y<24?y+14:y-7,'#b53320')}
  else text('AP 在画面外',10,18,'#a03020');
  [r.base.xy[0],r.base.xy.at(-1)].forEach((p,k)=>{let [a,b]=pos(p);dot(a,b,k?'#153d39':'#00715b',10);c.font='bold 12px system-ui';c.fillStyle='white';c.fillText(k?'终':'起',a-6,b+4)});
  let unit=scale>w*.22?.5:1;c.fillStyle='#153d39';c.fillRect(12,h-10,scale*unit,2);text(unit+' m',12,h-15,'#153d39');
  if(cursor){let [a,b]=cursor,k=Math.round((center[0]+(a-w/2)/scale-ox)/.02),l=Math.round((center[1]+(b-h/2)/scale-oz)/.02);
   const j=(k>=0&&k<W&&l>=0&&l<H)?index[l*W+k]:-1;
   if(j>=0){dot(a,b,'#193a35',4);text(s.u[j]?'信号待确认':s.v[j].toFixed(1)+' dBm',Math.max(5,Math.min(w-82,a+8)),b<24?b+20:b-10,'#112f2c')}
  }
 })
}
function show(i){
 current=i;cursor=null;const t=D.rows[i];$('task').value=i;$('prev').disabled=!i;$('next').disabled=i===D.rows.length-1;
 $('source').textContent='源行 '+t.id;
 t.sides.forEach((r,j)=>{
  const s=sites[j];s.badge.textContent={same:'沿最短路',local:'局部调整',unknown:'通信路线待确认'}[r.kind];s.badge.className='badge '+({same:'',local:'moved',unknown:'wait'}[r.kind]);
  s.body.innerHTML=[r.base,r.alt].map((v,k)=>'<tr><td><i class="symbol '+(k?'blue':'')+'"></i>'+(k?'通信参考路':'几何最短路')+'</td>'+(v?[v.length,v.exposed,v.high].map(x=>'<td>'+m(x)+'</td>').join(''):'<td colspan="3">待确认，暂不画蓝线</td>')+'</tr>').join('');
 });
 let [a,b]=t.sides.map(r=>r.alt);
 function change(x,y){const delta=Number(m(y))-Number(m(x));return Math.abs(delta)<.0005?'不变':(delta>0?'增加 ':'减少 ')+m(Math.abs(delta))+' m'}
 $('summary').innerHTML=a&&b?'换位后，通信参考路的累计弱网 <b>'+change(a.exposed,b.exposed)+'</b>　·　路长 <b>'+change(a.length,b.length)+'</b>':'原位置的通信路线待确认，暂不比较差值';
 draw()
}
$('prev').onclick=()=>show(current-1);$('next').onclick=()=>show(current+1);$('task').onchange=e=>show(+e.target.value);
$('zoom').onclick=()=>{zoom=!zoom;$('zoom').textContent=zoom?'恢复全层':'同步放大路线';draw()};
for(const key of ['heat','radio','geo'])$(key).onchange=draw;
for(const s of sites){s.canvas.onpointermove=e=>{cursor=[e.offsetX,e.offsetY];draw()};s.canvas.onpointerleave=()=>{cursor=null;draw()}}
window.addEventListener('resize',draw);show(0);
</script></html>"""

if __name__=='__main__':
    build()
