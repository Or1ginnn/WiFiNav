"""Render diagnostic AP candidates locally without releasing locations or traces."""
import json
from pathlib import Path
from wifinav_grid2 import ROOT,load,checked

D=ROOT/'runtime/reports/wifinav_siting_20261217'


def build():
    panel=load(checked(D/'both.json','d940daab78f78c95676c1d62a93c83f9190af2480770fd5df68a4985a79cf26b'))
    dense=load(checked(D/'dense.json','368729bf744ecf2436065a60e37a561b87a5bc49adf073aff3b60d6e25077c4e'))
    lines=load(checked(D/'lines.json','4d39a3dc0a3224ec55b591855d50989304309b1d26e056c75d0ec3b440722f3d'))
    f=panel['floors'][0]
    assert f['key']==dense['meta']['job']['key'] and f['sites'][4]['xyz']==dense['meta']['job']['site']['xyz']
    template=checked(Path(__file__).with_name('wifinav_dense_report.html'),
                     '3bfaaa11cb0fb3d8fa4e69c9c73fe1c0c4e6e1492373317ffe3df994a3d40b24').read_text()
    def section(a,b):
        return template[template.index(a):template.index(b,template.index(a))]
    html=template[:template.index('<header>')]+"""
<header><div class="inner"><small>WIFINAV　 /　TRAIN　 ·　AP SITING</small>
<h1>AP 放在哪里，才值得换一条路？</h1><p>6 层 · 1,630 个可安装候选 · 12 个新增仿真位置　｜　仅供诊断，正式布局保持原位</p></div></header>
<main><div class="tabs"><button id="plan" onclick="openFloor(0)">位置对照</button><button id="case" onclick="example()">点对 92 · 换点前后</button>
<button id="detail" onclick="detail('tasks')">首层 · 34 条找物任务</button>
<button id="probe" onclick="detail('map')">首层 · 126 对地图测试点</button></div>
<p id="counts"></p><div class="grid"><article class="panel"><div class="controls">
<b id="title"></b><label><input type="checkbox" id="pool" checked>安装候选</label>
<label><input type="checkbox" checked id="dots">旧版候选</label>
<style>#switches:not([hidden]){display:flex;align-items:center;flex-wrap:wrap;gap:12px}.controls [hidden]{display:none!important}</style><span id="switches"><label><input type="checkbox" checked id="heat">信号</label>
<label><input type="checkbox" checked id="geo">近路 · 黄虚线</label>
<label><input type="checkbox" checked id="radio">通信参考 · 蓝线</label>
<button id="zoom">放大路线</button></span></div>
<div class="banner" id="message"></div>
<canvas id="map"></canvas><div class="key" id="legend"></div>
<div class="foot" id="caption"></div>
<div class="chart" id="curve"><h3>沿线信号 · dBm</h3><canvas id="plot"></canvas></div>
</article><aside><h2 id="listTitle"></h2><div id="pairs"></div></aside></div>
<div class="panel foot" style="margin-top:16px"><h2 id="tableTitle"></h2><div class="table" id="table"></div><p id="note"></p></div>
<details><summary>位置怎么筛，怎样判断有没有用？</summary>
<p>先检查安装高度处的净空、楼面和顶部遮挡。沿同一对起终点的两条绕障通道，从每个备选位置向接收点发射直线，统计被挡住的路段。优先测试近路遮挡多、另一条通道遮挡少且多走距离较小的位置。完整场景和墙门窗各提名一轮，已测位置不重复测。正式信号使用相同的 Sionna RT 配置。</p>
<p>实质收益要求额外行驶、与原路相隔至少半米且保持一米以上，同时让任务由超限转达标，或将累计、最长严重弱段之一减少至少半米。严格换通道要求确认绕过障碍物，近路连续严重弱段超过 2.05 米，替代线不超过 1.95 米。正式达标线保持 −75 dBm 和 2 米。</p>
<p>候选池和 AP 标签只用于人工核查。位置对照页采用固定的 10 cm 稀疏路线，不绘制推算热图。首层两个明细页单独展示新点甲的 2 cm 全层精算，几何线和通信参考线均允许选择原通道。数据均来自 Train，不是验证集成绩。</p></details></main>
<script type="application/json" id="data">@@DATA@@</script><script>
"""+section('const $=','function render(){').replace("j?'AP-'+pad(j):'原位'","j===1012?(mode==='example'?'乙':'甲'):j?'旧'+pad(j):'原位'")+"""
const N=D.dense, names=['原位','旧候选 1','旧候选 2','旧候选 3','新点甲','新点乙'], colors=['#163e37','#788784','#788784','#788784','#cb4226','#304db3'];
const cn={bed:'床',plant:'盆栽',tv_monitor:'电视',tv:'电视',toilet:'马桶',sofa:'沙发',chair:'椅子'};
let mode='';
const list=(label,values)=>{$('tableTitle').textContent=label;$('table').innerHTML='<table>'+values.map((row,i)=>'<tr>'+row.map(t=>i?'<td>'+t+'</td>':'<th>'+t+'</th>').join('')+'</tr>').join('')+'</table>'};
function tabs(t){mode=t;$('dots').parentElement.hidden=false;for(let [id,k] of [['plan',''],['detail','tasks'],['probe','map'],['case','example']])$(id).classList.toggle('active',t===k);
 $('curve').hidden=$('switches').hidden=!mode;$('pool').parentElement.hidden=!!mode;zoom=false;$('zoom').textContent='放大路线'}
function openFloor(i){
 tabs('');f=F[i];f.full=false;r=null;marks=[];hover=null;raster();floorDraw();
 $('counts').textContent='绿色为原 AP，红色为新点甲，蓝色为新点乙。甲按完整场景遮挡提名，乙按无线仿真使用的墙、门、窗提名。';
 $('title').textContent=f.key;$('message').textContent='通过安装检查 '+f.valid.length+' / '+f.pool+' 个　·　旧版只初筛 '+f.previous+' 个　·　本轮提名 2 个新点';
 $('listTitle').textContent='选择楼层';$('pairs').innerHTML=F.map((v,n)=>'<button class="'+(n===i?'active':'')+'" onclick="openFloor('+n+')"><span>'+v.key+'<small>安装候选 '+v.valid.length+' 个</small></span></button>').join('');
 $('legend').innerHTML='● 原位　<span style="color:#cb4226">● 新点甲</span>　<span style="color:#304db3">● 新点乙</span>　○ 旧版已测　· 浅灰点为其余安装候选';
 $('caption').textContent='甲、乙各自单独发射。两个标记用于对照。地图只显示可通行范围和位置。';
 list('同一批地图测试点 · '+f.sites[0].report.n+' 对',[['位置','水平坐标 X / Z（米）','实质收益','严格换通道','已查线均超限','未决'],...f.sites.map((s,n)=>[n>0&&n<4?'旧 AP-'+pad(s.id):names[n],[s.xyz[0],s.xyz[2]].map(x=>x.toFixed(2)).join(' / '),s.report.material,s.report.change,s.report.over,s.report.unknown])]);
 $('note').textContent=(i===2?'乙位置唯一的换通道样例已被 2 cm 局部复核推翻，详见点对 92。':'')+'每列单独统计，不能相加。按 10 cm 稀疏路线初筛，未决与无法证明有路可绕的点对不计收益。'
}
function floorDraw(){
 const [c,W,H]=setup('map'),[h,w]=f.grid.shape,[x,z]=f.grid.origin,s=Math.min((W-64)/(.02*w),(H-66)/(.02*h)),X=(W-w*.02*s)/2,Y=(H-h*.02*s)/2;
 c.drawImage(background,X,Y,w*.02*s,h*.02*s);
 const xy=v=>[X+(v[0]-x+.01)*s,Y+(v[2]-z+.01)*s];
 function dot([a,b],t,r){c.fillStyle=t;c.beginPath();c.arc(a,b,r,0,7);c.fill()}
 if($('pool').checked)for(const v of f.valid)dot(xy(v),'#b8c8c3',2);
 for(let i of [1,2,3,0,4,5]){
 if(i>0&&i<4&&!$('dots').checked)continue;
 const p=xy(f.sites[i].xyz),[a,b]=p;
 if(i>0&&i<4){dot(p,'#71847e',5);dot(p,'white',3);continue}
 dot(p,'white',10);dot(p,colors[i],8);
 const t=['原位','','','','甲','乙'][i],dx=a>W-55?-30:12,dy=i===4?-9:i===5?20:2;
 c.font='bold 14px system-ui';c.lineWidth=4;c.strokeStyle='white';c.strokeText(t,a+dx,b+dy);c.fillText(t,a+dx,b+dy)}
 c.fillStyle='#173934';c.fillRect(14,H-14,s,2);c.fillText('1 m',14,H-20)
}
function detail(k,n=0){
 tabs(k);f=F[0];f.full=true;f.options=[{j:1012,xyz:f.sites[4].xyz,db:N.db,unknown:N.unknown},{j:0,xyz:f.sites[0].xyz}];o=f.options[0];
 const rows=N.panel[k],t=rows[n],a=t.base,b=t.alt;
 r={state:t.kind};marks=[unpack(a)];if(t.kind!=='same')marks.push(unpack(b));hover=null;
 const label=v=>k==='tasks'?'找'+(cn[v.category]||v.category)+' · 源行 '+v.id:'点对 '+pad(v.id);
 $('counts').textContent='GPyDUnjwZQy.L3　·　只启用新点甲　·　2 cm 全图　·　'+rows.filter(x=>x.kind==='same').length+' 条沿原路，'+rows.filter(x=>x.kind==='local').length+' 条局部调整，0 条实质改道。';
 $('title').textContent=label(t);
 $('message').textContent='几何近路 → 通信参考路　｜　路长 '+fmt(a.length)+' → '+fmt(b.length)+'　｜　累计严重弱段 '+fmt(a.exposed)+' → '+fmt(b.exposed);
 $('listTitle').textContent=k==='tasks'?'任务列表':'点对列表';
 $('pairs').innerHTML=rows.map((v,i)=>'<button class="'+(i===n?'active':'')+'" onclick="detail(mode,'+i+')"><span>'+label(v)+'<small>'+(v.kind==='same'?'沿原路':'局部调整')+'</small></span></button>').join('');
 let item=$('pairs').querySelector('.active');$('pairs').scrollTop+=item.getBoundingClientRect().top-$('pairs').getBoundingClientRect().top-30;
 $('legend').innerHTML='−95 <span class="legend"></span> −45 dBm　·　红点甲为当前 AP，原位只作参照。';
 $('caption').textContent='曲线红色区段低于 −75 dBm。起终点固定。';
 list('路线对照',[['路线','长度','累计严重弱段','最长严重弱段','最低 RSSI'],...[a,b].map((v,i)=>[i?'通信参考路':'几何最短路',fmt(v.length),fmt(v.exposed),fmt(v.high),v.minimum.toFixed(1)+' dBm'])]);
 $('note').textContent='真实找物任务只核查离线参考线，未运行导航模型。';
 raster();draw();plot()
}
function example(i=1){
 tabs('example');f=F.find(t=>t.key==='QN2dRqwd84J.L1');f.full=false;
 f.options=[{j:0,xyz:f.sites[0].xyz},{j:1012,xyz:f.sites[5].xyz}];o=f.options[i];
 r={state:i?'local':'same'};hover=null;marks=i?[unpack(D.lines.base),unpack(D.lines.alt)]:[unpack(D.lines.old)];
 $('counts').textContent='同一条 2.67 米近路，换 AP 后超限。往旁边挪一点，多走 0.265 米就能达标。此处只验证存在一条短路线。';
 $('title').textContent=f.key+' / 92';$('switches').hidden=true;$('dots').parentElement.hidden=true;
 $('message').textContent=i?'新点乙　·　近路最长连续弱网 2.42 m → 局部调整后 0.48 m':'原位　·　近路最长连续弱网 0.88 m，直接达标';
 $('listTitle').textContent='选择发射位置';
 $('pairs').innerHTML=['原位','新点乙'].map((x,n)=>'<button class="'+(i===n?'active':'')+'" onclick="example('+n+')">'+x+'</button>').join('')+'<button id="magnify" onclick="zoom=!zoom;draw();this.textContent=zoom?&quot;查看全层&quot;:&quot;放大路线&quot;">放大路线</button>';
 $('legend').textContent='沿线色带为已算信号，黄虚线为近路，蓝线为通信参考。未计算全层信号。';
 $('caption').textContent='原位与乙位置均沿同一条近路复算。乙位置在近路周围 48 cm 内补算，局部图只提供可行路线证据。';
 list('2 cm 复查 · 红色点为当前 AP',[['位置和走法','长度','累计严重弱段','最长连续严重弱段'],['原位 · 近路','2.671 m','1.552 m','0.880 m'],['新点乙 · 近路','2.671 m','2.400 m','2.420 m'],['新点乙 · 调整后','2.935 m','0.656 m','0.480 m']]);
 $('note').textContent='10 cm 初筛仅有的 34.28 米绕行不再计作换通道证据。连续段包含不足以恢复连接的短暂好信号，可能略长于累计严重弱段。';
 for(const id of ['heat','geo','radio','dots'])$(id).checked=true;
 raster();draw();plot()
}
function repaint(){if(!mode){floorDraw();return}raster();draw();plot()}
for(const k of ['heat','geo','radio','dots','pool'])$(k).onchange=repaint;
$('zoom').onclick=()=>{zoom=!zoom;$('zoom').textContent=zoom?'查看全层':'放大路线';draw()};
window.addEventListener('resize',repaint);openFloor(0)
</script></body></html>
"""
    (D/'index.html').write_text(html.replace('@@DATA@@',json.dumps(dict(floors=panel['floors'],dense=dense,lines=lines),
                                                   separators=(',',':'))),encoding='utf-8')


if __name__=='__main__':
    build()
