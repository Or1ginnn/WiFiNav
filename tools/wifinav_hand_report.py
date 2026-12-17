"""Local-only, paired Train smoke report. No external assets or requests."""
import json
from wifinav_grid2 import ROOT,checked,load
from wifinav_hand_fine import REVIEW
from wifinav_hand_review import MODES

D=ROOT/'runtime/reports/wifinav_hand_20261217'


def build(folder,fine_hash):
    data=load(checked(folder/'review.json',REVIEW))
    fine=load(checked(folder/'fine.json',fine_hash))
    assert fine['review']==REVIEW
    floors=data['floors']
    assert len(floors)==10 and sum(len(f['tasks']) for f in floors)==488
    found=set()
    for f in floors:
        for name,s in f['sites'].items():
            assert len(s['rows'])==len(f['tasks'])
            for t,r in zip(f['tasks'],s['rows']):
                assert len(t['lines'])==len(r['paths'])
                assert (r['pick'] is None)==(r['kind'] in ('over','unknown'))
                if name.startswith('h') and (r['change'] or (name==f['selected']['first'] and r['material'])):
                    found.add((f['key'],s['index'],t['id'],r['pick']))
    assert found=={(r['key'],r['site'],r['row'],r['pick']) for r in fine['rows']}
    assert len(found)==len(fine['rows'])==14
    assert sum(bool(r.get('local')) and r['local']['high']<=2 for r in fine['rows'])==4
    assert all(not v['uncertain'] for r in fine['rows'] for v in r['pair'])
    kept=[r for r in fine['rows'] if not r['strict'] and r['pair'][1]['cost']<r['pair'][0]['cost']
          and r['pair'][1]['high']<=min(2,r['pair'][0]['high'])]
    assert len(kept)==8 and all(r['pair'][0]['high']<=2 for r in kept)
    branches=[r for f in floors for t,r in zip(f['tasks'],f['sites'][f['selected']['first']]['rows']) if t['channel']]
    assert len(branches)==94 and sum(r['paths'][0]['high']<=2 for r in branches)==88
    for mode in MODES:
        rows=[r for f in floors for r in f['sites'][f['selected'][mode]]['rows']]
        s=data['reports'][mode]['b']
        assert s['n']==len(rows) and all(sum(r[k] for r in rows)==s[k] for k in ['material','change'])
        for k,v in s['kinds'].items():
            assert sum(r['kind']==k for r in rows)==v
    data['fine']=fine['rows']
    body=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    path=folder/'index.html'
    path.with_suffix('.tmp').write_text(PAGE.replace('@@DATA@@',body),encoding='utf-8')
    path.with_suffix('.tmp').replace(path)


PAGE="""<!doctype html>
<html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>WiFiNav · 手选 AP 后，值得换路吗？</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f5f2;color:#112e2c;font:15px/1.5 system-ui,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1520px;margin:auto;padding:24px 3.5% 60px}
h1,h2,p{margin:0}h1{font-size:clamp(25px,2.3vw,34px);letter-spacing:-.04em}h2{font-size:19px}
.top,.line,.tools,.tags,.dots,.key{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.top,.line,.tools{justify-content:space-between}.brand{font:700 12px ui-monospace,monospace;letter-spacing:.16em;color:#167060;margin-bottom:5px}
small,summary,.mute{color:#516762;font-size:13px}
header{margin-bottom:16px}.badge{padding:5px 11px;border-radius:6px;font-size:13px;font-weight:600;background:#fff0dc;color:#8c4916}
.card,article,details{border:1px solid #d7e1da;background:white;border-radius:14px;overflow:hidden}
.card{display:grid;grid-template-columns:1fr 1.3fr;gap:22px;align-items:center;padding:18px 22px}
.card p{margin:6px 0}.scroll{overflow:auto}
table{width:100%;text-align:right;border-collapse:collapse;white-space:nowrap}th,td{font-size:14px;padding:7px 12px;border-bottom:1px solid #e7eeea}th{color:#586e67;font-size:13px;font-weight:500}td:first-child,th:first-child{text-align:left}tr:last-child td{border:0}.lead{color:#065c50;background:#e6f4ed;font-weight:650}
nav{background:#133c37;color:white;padding:14px 18px;border-radius:12px;margin:18px 0 10px}button,select{font:inherit;border-radius:7px;min-height:36px;border:1px solid #c7d6cf;padding:5px 10px;background:white;color:#163933;max-width:100%;cursor:pointer}button:hover,select:hover{border-color:#009279}button:disabled{opacity:.45;cursor:default}
nav button{color:white;background:#24534a;border-color:#528078}nav select{font-weight:600}
nav .mute{color:#dbebe4}.tools{margin:12px 0;font-size:14px}label{cursor:pointer}input{accent-color:#126d5c;vertical-align:middle}
.board{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}
article .line{padding:13px 15px 9px}article h2{font-size:17px}
canvas{width:100%;height:clamp(270px,24vw,395px);display:block;background:#e3eae6}
.desc{padding:0 15px 11px;font-size:13px;color:#4f6862}
.band{height:10px;width:105px;background:linear-gradient(90deg,#683c92,#996fc5,#4585af,#4dafa0,#f5c453);border-radius:12px}
.key{font-size:13px;margin:10px 0;gap:8px}.pt{background:#cd4735;border:2px solid white;outline:1px solid #cd4735;border-radius:50%;width:11px;height:11px;margin-left:6px}
.sym{display:inline-block;width:23px;vertical-align:middle;border-top:3px dashed #ffdb52;background:#513f21;outline:1px solid #41361a;margin-right:7px}.blue{border-top:3px solid #34cdff;outline-color:#103956}.extra{border-top:3px solid #ff826e;outline-color:#95341a}
#result{background:#e1f0e8;border-left:4px solid #1f806a;padding:13px 16px;border-radius:6px;line-height:1.75;margin:12px 0}
#result b{color:#105e4e}#result small{display:block}details{margin-top:12px;padding:14px 18px}summary{cursor:pointer;font-size:15px;color:#173d36;font-weight:600}details p{margin:12px 0}#examples{margin-top:9px;gap:6px}#examples button{font-size:13px;min-height:31px}
.mini{font-size:13px;color:#49635d}#info{margin:6px 0}.chosen{background:#eef7fc;color:#134d76}
@media(max-width:990px){.card{grid-template-columns:1fr;gap:8px}td,th{padding:7px;font-size:13px}.card{padding:14px}}
@media(max-width:800px){main{padding:16px 12px}.board{grid-template-columns:1fr}nav{padding:12px}.key{font-size:12px}canvas{height:270px}.tags{gap:6px}article .line{padding:12px}.sym{width:12px}select{font-size:14px}}
</style>
<main>
<header class="top"><div><div class="brand">WIFINAV　/　TRAIN　·　AP 选址小试</div><h1>手选 AP 后，值得换路吗？</h1></div><span class="badge">未通过换点验收 · 继续保留原 AP</span></header>
<div class="card">
<div><h2>10 层 · 488 条找物任务</h2><p>6 层各试 5 个手选位置，4 层保留原位。首选点下，94 条有绕障路线的任务中 <b>88 条走近路就达标</b>。<br>10 条初筛有收益，2 cm 复查后有 <b>8 条</b>仍值得绕行，近路也都达标。</p>
<div class="mute">同一批 488 条任务。切换地图不改变表格统计或正式 AP。</div></div>
<div class="scroll"><table><thead><tr><th>同层共用 AP</th><th>沿近路</th><th>有实质收益</th><th>换通道才达标*</th><th>待确认</th></tr></thead><tbody id="stats"></tbody></table>
<div class="mini">* 已查路线里，近路超限、换通道达标。各列有重叠，不能相加。表中为 10 cm 初筛。</div></div></div>
<div class="tags" id="examples"><small>快速查看</small></div>
<nav class="line"><div class="tags"><select id="floor" aria-label="训练楼层"></select><button id="prev" aria-label="上一条">‹</button><select id="task" aria-label="任务"></select><button id="next" aria-label="下一条">›</button></div>
<div class="mute" id="source"></div></nav>
<div class="tools"><div class="tags"><label><input id="heat" type="checkbox" checked> RSSI 采样</label><label><input id="geo" type="checkbox" checked> 黄虚线 · 几何近路</label><label><input id="comm" type="checkbox" checked> 蓝线 · 通信候选</label><label id="loc"><input id="short" type="checkbox" checked> 红线 · 2 cm 近路复查</label></div><button id="zoom">同步放大路线</button></div>
<div class="board"><article id="left"></article><article id="right"></article></div>
<div class="line"><div class="key"><i class="pt"></i>当前 AP　 <span>−95</span><i class="band"></i>−45 dBm　灰色为未确定，白色为未采样</div><small>悬停查看两图同一位置的读数</small></div>
<div id="result" aria-live="polite"></div>
<div class="mute" id="info"></div>
<details open><summary>本层全部位置 · 点击切换对照</summary><div class="scroll"><table><thead><tr><th>位置</th><th>AP 编号</th><th>任务数</th><th>沿近路</th><th>有实质收益</th><th>换通道达标</th><th>已查均超限</th><th>待确认</th></tr></thead><tbody id="sites"></tbody></table></div></details>
<details><summary>怎么看这次结果？</summary>
<p>黄线是固定起点和参考停车点的几何近路。蓝线只在已有路线中比较路长、低于 −75 dBm 的累计距离和弱信号程度，最长连续严重弱段不得超过 2 m，也不能比已达标近路更差。重合表示仍选近路。证据不足或已查路线都超限时不画蓝线。没有备选路线时，沿近路不代表其他走法不可能。</p>
<p>有实质收益要求路线稍长，至少连续 1 m 离开近路 0.5 m 以上，并让近路从超限变为达标（两侧各留 5 cm 余量），或让累计、最长连续严重弱段至少一项减少 0.5 m。严格换通道还需绕障且从超限变成达标。累计距离减小与必须换路分别统计。</p>
<p>底图为 2 cm 可通行区，热力和候选路线为 10 cm 初筛。按信号采样点绘制，未测区域不补色。下方 2 cm 复核覆盖手选首选的 10 条收益样例及其余手选中的 4 条严格换通道样例，沿相同两条路线重新取信号，后 4 条还在近路两侧约 48 cm 内另找达标路线。复核不能证明全图最优。</p>
<p>手选顺序在仿真前固定，脚本乙按墙、门、窗遮挡提名，脚本甲按完整场景遮挡提名。只用独立地图测试点决定是否建议换位。488 条任务中，153 条目前只有近路，241 条另有路线但未记录绕障通道，94 条记录了不同通道。需要同时增加实质收益和严格换通道数，涉及障碍数不减、超限及待确认不增。页面中各表和地图的任务结果不参与选址。此处为离线仿真，未运行导航模型。</p></details>
</main>
<script>
const D=@@DATA@@, $=id=>document.getElementById(id), num=v=>v.toFixed(2), pad=i=>String(i).padStart(2,'0'), names={bed:'床',chair:'椅子',tv_monitor:'电视',sofa:'沙发',plant:'盆栽',toilet:'马桶'};
const bytes=s=>Uint8Array.from(atob(s),v=>v.charCodeAt(0)),float=s=>new Float32Array(bytes(s).buffer),ints=s=>new Int32Array(bytes(s).buffer);
const label={original:'原 AP',mesh:'脚本甲',auto:'脚本乙'},modes={original:'原 AP',auto:'脚本乙',first:'手选首选'};
const pair=['left','right'];let f,i=0,zoom=false,panes=[],touch=null,rx;
for(const [k,n] of Object.entries(modes)){
 const a=D.reports[k].b;$('stats').innerHTML+='<tr class="'+(k==='first'?'lead':'')+'"><td>'+n+'</td><td>'+a.kinds.same+'</td><td>'+a.material+'</td><td>'+a.change+'</td><td>'+a.unknown+'</td></tr>'
}
for(const [j,v] of D.floors.entries())$('floor').add(new Option(pad(j+1)+' · '+v.key+'　'+v.tasks.length+' 条',j));
function title(n){
 const s=f.sites[n];return label[n]||('手选 '+(Object.keys(f.sites).indexOf(n)-2)+' · '+s.label)
}
function fine(n){return D.fine.find(x=>x.key===f.key&&x.row===f.tasks[i].id&&x.site===f.sites[n].index)}
function readFloor(j,row=0,right=null){
 f=D.floors[j];$('floor').value=j;zoom=false;touch=null;
 $('task').replaceChildren(...f.tasks.map((t,k)=>new Option(pad(k+1)+' · 找'+names[t.cat],k)));
 rx=ints(f.rx);
 panes=pair.map((id,k)=>{
 const el=$(id);el.innerHTML='<div class="line"><select aria-label="'+(k?'右侧':'左侧')+' AP"></select><b></b></div><div class="desc"></div><canvas aria-label="路线和信号"></canvas><div class="scroll"><table><thead><tr><th>10 cm 初筛</th><th>路长</th><th>累计严重弱段</th><th>最长连续段</th></tr></thead><tbody></tbody></table></div>';
 const sel=el.querySelector('select');for(const n in f.sites)sel.add(new Option(title(n),n));sel.value=k?(right||f.selected.first):'original';sel.disabled=!!f.control;sel.onchange=()=>show(i);
 const c=el.querySelector('canvas');c.onpointermove=e=>{touch=[e.offsetX/c.clientWidth,e.offsetY/c.clientHeight];draw()};c.onpointerleave=()=>{touch=null;draw()};
 return {el,sel,c}
 });show(row)
}
function nameOf(r){return r.change?'换通道达标 · 待复查':r.material?'绕行有收益':({same:'沿近路',unknown:'待确认',over:'已查均超限',channel:'换通道',separated:'偏离近路',local:'局部调整'})[r.kind]}
function cell(v,k){
 return '<tr><td><i class="sym '+(k?'blue':'')+'"></i>'+(k?'通信候选':'几何近路')+'</td>'+(v?'<td>'+num(v.length)+'</td><td>'+(v.uncertain?'待确认':num(v.exposed))+'</td><td>'+(v.uncertain&&v.high-v.low>.005?num(v.low)+'–':'')+num(v.high)+'</td>':'<td colspan="3">暂不画蓝线</td>')+'</tr>'
}
function rgb(x){
 const a=[[102,54,146],[151,106,195],[69,133,175],[68,172,161],[245,196,83]],d=Math.min(3.999,Math.max(0,(x+95)/12.5)),q=Math.floor(d);
 return a[q].map((c,l)=>Math.round(c+(a[q+1][l]-c)*(d-q)))
}
function layer(s){
 const [h,w]=f.grid.shape,[ox,oz]=f.grid.origin,m=bytes(f.grid.mask),c=document.createElement('canvas');c.width=w;c.height=h;const g=c.getContext('2d'),im=g.createImageData(w,h),d=im.data;
 for(let t=0;t<h*w;t++)if(m[t>>3]&(128>>(t&7))){d[4*t]=252;d[4*t+1]=253;d[4*t+2]=251;d[4*t+3]=255}
 if($('heat').checked)for(let j=0;j<s.v.length;j++){
 const x=Math.round((rx[j*2]/1000-ox)*50),y=Math.round((rx[j*2+1]/1000-oz)*50),col=s.u[j]?[154,161,163]:rgb(s.v[j]);
 for(let b=Math.max(0,y-2);b<=Math.min(h-1,y+2);b++)for(let a=Math.max(0,x-2);a<=Math.min(w-1,x+2);a++){let p=4*(b*w+a);if(d[p+3])d.set(col,p)}
 }g.putImageData(im,0,0);return c
}
function show(j){
 i=j;touch=null;if(zoom===2)zoom=1;$('task').value=i;$('prev').disabled=i===0;$('next').disabled=i===f.tasks.length-1;
 const t=f.tasks[i];$('source').textContent='源行 '+t.id+'　·　'+t.lines.length+' 条已查路线　·　'+(t.channel?'含绕障通道':'未记录绕障通道');
 for(const pane of panes){
 const n=pane.sel.value,s=f.sites[n],r=s.rows[i],q=fine(n);
 pane.r=r;pane.q=q;pane.s=s;pane.v=float(s.db);pane.u=bytes(s.mask);pane.img=layer(pane);
 pane.el.querySelector('b').textContent=q?.local?'近路微调可达标':q&&q.pair[1].high>2?'复查后两路均超限':q&&q.pair[1].cost>=q.pair[0].cost?'复查后选近路':nameOf(r);
 pane.el.querySelector('.desc').textContent='AP #'+s.index+'　·　X '+num(s.xyz[0])+'　Z '+num(s.xyz[2])+' m　·　'+(n==='original'?'原位置':n==='auto'?'墙、门、窗遮挡排名':n==='mesh'?'场景网格遮挡排名':n===f.selected.first?'仿真前手选首位':'探索候选，未采用');
 pane.el.querySelector('tbody').innerHTML=cell(r.paths[0],0)+cell(r.pick===null?null:r.paths[r.pick],1)
 }
 const n=panes[1].sel.value,s=f.sites[n],r=panes[1].r,q=panes[1].q;
 $('loc').hidden=!panes.some(p=>p.q?.local);
 let desc='';
 if(q){
 const [a,b]=q.pair,c=q.local;
 const head=c?'沿近路多走 '+num(c.length-a.length)+' m 就能达标，无需绕行 '+num(b.length)+' m。':b.high>2?'这两条路线复查后都超过 2 m，暂不能认定换路有效。':b.cost>=a.cost?'绕行能少走弱网，但加上多走的距离后，近路更划算。':'多走 '+num(b.length-a.length)+' m，累计少走 '+num(a.exposed-b.exposed)+' m 严重弱段。'+(a.high<=2?'两条路本来都达标。':'');
 desc='<b>右图 · 2 cm 复核　'+head+'</b><br>最长连续严重弱段　近路 '+num(a.high)+' m　/　蓝线 '+num(b.high)+' m'+(c?'　/　红线 '+num(c.high)+' m（路长 '+num(c.length)+' m）':'')+'<small>累计严重弱段　近路 '+num(a.exposed)+' m　/　蓝线 '+num(b.exposed)+' m'+(c?'　/　红线 '+num(c.exposed)+' m':'')+'。'+(c?'红线是找到的一条达标近路。':'仅复查这两条路线，尚未搜索整层最优解。')+'</small>'
 }else if(f.control)desc='<b>原位对照</b>　'+f.control+'。原路线库未记录绕障通道，两侧显示相同 AP。';
 else desc='<b>右图 · 10 cm 初筛</b>　'+(r.kind==='unknown'?'有不确定的信号采样，暂不认定哪条路更好。':r.kind==='over'?'已查路线都超限，不能据此判定无解。':r.pick===0?(t.lines.length===1?'当前只收录近路，缺少可比较路线。':'已查路线中，直接走近路更合适或同分。'):'仅对已有路线打分，未确认一定要绕行。');
 $('result').innerHTML=desc;
 $('info').textContent='本层 '+f.tasks.filter(t=>t.channel).length+' / '+f.tasks.length+' 条任务收录了绕障通道。'+(f.control?'':' 右侧 AP 在 '+s.probe.n+' 对独立地图测试点中，有 '+s.probe.change+' 对换通道达标、'+s.probe.unknown+' 对待确认。')+'　所有距离单位为米。';
 $('sites').replaceChildren();for(const [key,site] of Object.entries(f.sites)){
 const a=site.summary,tr=document.createElement('tr');tr.className=key===n?'chosen':'';
 tr.innerHTML='<td><button>'+title(key)+'</button></td><td>#'+site.index+'</td>'+[a.n,a.kinds.same||0,a.material,a.change,a.over,a.unknown].map(v=>'<td>'+v+'</td>').join('');
 tr.querySelector('button').onclick=()=>{panes[1].sel.value=key;show(i);$('floor').scrollIntoView({block:'center'})};$('sites').append(tr)
 }draw()
}
function draw(){
 const t=f.tasks[i],base=t.lines[0],all=base.concat(...panes.map(p=>p.r.pick?t.lines[p.r.pick]:[]),...panes.map(p=>p.q?.local?.points||[]));
 const [ox,oz]=f.grid.origin,[H,W]=f.grid.shape;
 const focus=zoom===2?base:all,X=focus.map(p=>p[0]/1000),Y=focus.map(p=>p[1]/1000);
 const [l,r,u,b]=zoom?[Math.min(...X)-.42,Math.max(...X)+.42,Math.min(...Y)-.42,Math.max(...Y)+.42]:[ox,ox+W*.02,oz,oz+H*.02];
 $('zoom').textContent=zoom===1&&panes.some(p=>p.q?.local)?'放大近路细节':zoom?'恢复全层':'同步放大路线';
 for(const s of panes){
 const el=s.c,w=el.clientWidth,h=el.clientHeight,d=window.devicePixelRatio||1;el.width=w*d;el.height=h*d;
 const c=el.getContext('2d');c.scale(d,d);c.imageSmoothingEnabled=false;
 const z=Math.min((w-54)/(r-l),(h-53)/(b-u)),dx=(w-(l+r)*z)/2,dy=(h-(u+b)*z)/2;
 const pos=p=>[p[0]*z/1000+dx,p[1]*z/1000+dy];
 c.drawImage(s.img,(ox-.01)*z+dx,(oz-.01)*z+dy,W*.02*z,H*.02*z);
 function stroke(line,col,size,dash=[]){c.save();c.beginPath();line.forEach((p,j)=>j?c.lineTo(...pos(p)):c.moveTo(...pos(p)));c.lineWidth=size;c.strokeStyle=col;c.lineJoin='round';c.setLineDash(dash);c.stroke();c.restore()}
 if($('comm').checked&&s.r.pick!==null){const v=t.lines[s.r.pick];stroke(v,'#103043',7);stroke(v,'#34cdff',4.6)}
 if($('short').checked&&s.q?.local){stroke(s.q.local.points,'#7d2d27',5);stroke(s.q.local.points,'#ff8368',3)}
 if($('geo').checked){stroke(base,'#544119',4,[7,6]);stroke(base,'#ffdf55',2.5,[7,6])}
 function dot(x,y,color,r){c.beginPath();c.arc(x,y,r,0,7);c.fillStyle=color;c.fill();c.lineWidth=2;c.strokeStyle='white';c.stroke()}
 function txt(msg,x,y,color='#14332d'){c.font='bold 13px system-ui';c.lineWidth=3;c.strokeStyle='#fff';c.strokeText(msg,x,y);c.fillStyle=color;c.fillText(msg,x,y)}
 const x=s.s.xyz[0]*z+dx,y=s.s.xyz[2]*z+dy;
 if(x>8&&x<w-8&&y>8&&y<h-8){dot(x,y,'#cb4333',9);txt('AP',x>w-45?x-32:x+11,y<20?y+18:y-5,'#9d3028')}else txt('AP 在画面外',12,19);
 [base[0],base.at(-1)].forEach((p,k)=>{let [a,b]=pos(p);dot(a,b,k?'#213941':'#017966',10);c.fillStyle='white';c.font='bold 12px system-ui';c.fillText(k?'终':'起',a-6,b+4)});
 let unit=z>w*.19?.5:1;c.fillStyle='#1e443d';c.fillRect(12,h-10,z*unit,2);txt(unit+' m',12,h-15);
 if(touch){
 const a=touch[0]*w,b=touch[1]*h,x=(a-dx)/z*1000,y=(b-dy)/z*1000;let best=Infinity,id=-1;
 for(let k=0;k<rx.length;k+=2){let dd=(rx[k]-x)**2+(rx[k+1]-y)**2;if(dd<best){best=dd;id=k/2}}
 dot(a,b,'#223a37',4);txt(best>72**2?'未采样':s.u[id]?'读数待确认':s.v[id].toFixed(1)+' dBm',Math.max(3,Math.min(w-90,a+10)),b<20?b+20:b-9)
 }
 }
}
function jump(row){
 const v=D.fine.find(x=>x.row===row),j=D.floors.findIndex(x=>x.key===v.key);
 readFloor(j,D.floors[j].tasks.findIndex(t=>t.id===row),'h'+v.site)
}
for(const [row,label] of [[24740,'绕行有收益'],[42618,'近路稍调即可'],[14773,'加密后不达标'],[43209,'少走弱网但不划算']]){
 let btn=document.createElement('button');btn.textContent=label;btn.onclick=()=>jump(row);$('examples').append(btn)
}
const menu=document.createElement('select');menu.setAttribute('aria-label','14 条加密复核');menu.add(new Option('全部 14 条复核',''));
for(const v of D.fine)menu.add(new Option(v.key+' · '+v.row,v.row));menu.onchange=()=>{if(menu.value)jump(+menu.value);menu.value=''};$('examples').append(menu);
$('floor').onchange=()=>readFloor(+$('floor').value);$('task').onchange=()=>show(+$('task').value);$('prev').onclick=()=>show(i-1);$('next').onclick=()=>show(i+1);
$('zoom').onclick=()=>{zoom=zoom===1&&panes.some(p=>p.q?.local)?2:zoom?0:1;draw()};$('heat').onchange=()=>show(i);for(const k of ['geo','comm','short'])$(k).onchange=draw;
window.addEventListener('resize',draw);jump(24740)
</script></html>"""

if __name__=='__main__':
    build(D,'724d0ae56828c4c8a01ec0a7e842310d96a0116bdc6cfe9e34c382ddc3e1ab3b')
