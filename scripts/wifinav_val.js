function valStats(){
 const s=B.stats,h=s.channels;
 $('stats').innerHTML=[['同一批任务 / 场景 / 楼层','1,000 / 36 / 75'],['v2 能收包的采样点',pct(h.received/h.cells)],['v2 未解采样点',pct(h.no_path/h.cells)],['无线参考满足 2 m · v1 → v2','895 → '+(1000-s.radio.over2)],['v2 超限中依赖未解区',s.radio.uncertain_gate+' / '+s.radio.over2+' 条']].map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('');
 $('maps').insertAdjacentHTML('afterend','<div class="duo" id="packets"></div>');
 $('packets').style.background='#e5eee9';
 txt('label0','v1 · 多墙衰减');txt('label1','v2 · 射线追踪');
 $('detail').insertAdjacentHTML('beforeend','<section id="history" class="pad" style="background:#f4faf7"></section>');
 $('review').insertAdjacentHTML('afterbegin','<div class="hint" style="margin:0 0 10px">两版起点、找物目标和参考停车点相同。AP 位置和仿真方法同时变化，灰色表示 v2 未求出路径。地图上方的达标仅指蓝线沿途要求。</div>');
}
function valPacket(p,i){
 const clean=p.clean,received=p.measured!==null;
 const state=received?'收到模拟包':clean==null?'未求出传播路径':'低于 −84 dBm，未收包';
 const title=(i?'参考停车点':'起点')+' · '+state;
 let text=received?'接收 RSSI '+db(p.measured)+'　·　CSI 4 × 64':'没有接收 RSSI 和 CSI';
 let chart='';
 if(received){
  const vals=p.amplitude.flat(),hi=Math.max(...vals),lo=Math.min(...vals);
  const colors=['#005f73','#e28a29','#9c529d','#20a187'];
  const curves=p.amplitude.map((row,j)=>'<polyline points="'+row.map((v,k)=>[k*3+3,47-42*(v-lo)/Math.max(.1,hi-lo)].join(',')).join(' ')+'" stroke="'+colors[j]+'" fill="none" stroke-width="1.15"/>').join('');
  chart='<svg width="195" height="52" viewBox="0 0 195 52" aria-label="四天线 CSI 幅度"><title>64 个子载波，从左到右。四根天线各一条曲线，幅度 '+lo.toFixed(1)+' 至 '+hi.toFixed(1)+' dB，纵轴自适应。</title>'+curves+'</svg>';
 }
 return '<div class="side pad row"><div><b>'+title+'</b><div>'+text+'</div><small>v2 场强 '+db(clean)+' · 距采样点 '+n(p.gap)+' m</small></div>'+chart+'</div>';
}
function valDetail(v){
 const t=v.b,h=t.history,f=B.floors[v.k];
 txt('meta','官方源行 '+t.row+' · '+t.category+' · '+t.views+' 个同层合规视点 · AP 移动 '+n(R.shifts[v.k])+' m'+(t.legacy_id?' · 原版审阅编号 '+t.legacy_id:''));
 txt('signal1','覆盖 '+pct(f.covered/f.cells)+'　收包 '+pct(f.received/f.cells)+'　未解 '+pct(f.no_path/f.cells));
 txt('footer','两版分别沿自己的蓝线评分。'+(v.a.alternate?'v1 黄线使用原报告归档的替代几何参考，v2 黄线使用原始几何路径。':'')+'黄点是固定参考视点，找物时可以在其他合规视点停车。');
 $('packets').innerHTML=t.packets.map(valPacket).join('');
 $('history').innerHTML='<h3>VLFM · 原版 NoSignal 实走轨迹复评</h3>'+(h?
 '<p>导航'+(h.success?'成功':'失败')+'　·　计分路长 '+n(h.length)+' m　·　最长连续严重风险 '+n(h.old)+' → '+n(h.new)+' m　·　v2 联合'+(h.joint?'达标':'未达标')+(h.success&&h.known<=2&&h.new>2?'（受未解区影响）':'')+'</p><small>同一条实走轨迹，分别在两版无线环境下评分。地图中的蓝线是离线参考。'+(h.termination==='floor_violation'?'跨层失败，仅计合法前缀。':'')+'</small>':'<p>这条任务不在已有的 957 条实走轨迹中，暂未评测。</p>');
}
function valMethods(){
 const s=B.stats,c=s.channels,h=R.history;
 const table=(heads,rows)=>'<div class="scroll"><table><thead><tr>'+heads.map(v=>'<th>'+v+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
 const metrics=[['几何参考连续超限',v=>!pass(v.geo)],['无线参考连续超限',v=>!pass(v.radio)],['无线参考路长至少翻倍',v=>v.radio.length>=2*v.geo.length],['几何超限、无线达标',v=>!pass(v.geo)&&pass(v.radio)],['几何达标、无线超限',v=>pass(v.geo)&&!pass(v.radio)]];
 const rows=metrics.map(([name,fn])=>[name,...[A,B].map(d=>d.tasks.filter(fn).length+' 条')]);
 for(const [key,title] of [['length','无线参考路长'],['severe','累计严重风险'],['no_path','其中未解']])rows.push(['平均'+title,...[A,B].map(d=>n(d.tasks.reduce((x,t)=>x+t.radio[key],0)/d.tasks.length)+' m')]);
 const examples=['resolvedRescue','better','worse','confirmed','uncertain','double','changed','pending'].map(k=>{
 const v=tasks.find(filters[k][1]);return v?'<button data-jump="'+v.id+'">'+fmt(v.id)+' · '+filters[k][0]+'</button>':''}).join('');
 $('methods').innerHTML='<h2>1,000 条验证任务，哪些结果变了？</h2><p>36 个官方 HM3D ObjectNav val 场景，75 层，6 类物体。每层共用一个 AP。官方任务、5 cm 导航网格、起点、合规视点和 SPL 参考保持不变。</p>'+
 '<p class="summary">v2 同时更换了 AP 位置和无线仿真方法。蓝线有 '+(C.over_pass||0)+' 条转为达标，'+(C.pass_over||0)+' 条转为超限。不能把变化单独归因于某一项，也不能据此判断机器人变得更会找物。</p>'+
 '<h3>01　离线参考与绕行</h3>'+table(['同一批任务','v1 · 多墙衰减','v2 · 射线追踪'],rows)+
 '<p>v2 超限的 '+s.radio.over2+' 条中，'+s.radio.uncertain_gate+' 条依赖未解段的保守计法。其余 '+(s.radio.over2-s.radio.uncertain_gate)+' 条只凭已知值即可判定超限。双间距改变连续风险判定的有 '+s.gate_flip+' 条。</p>'+
 '<p>几何参考超限、无线参考达标的 '+s.rescued+' 条中，'+tasks.filter(v=>v.b.geo.known_longest>2&&pass(v.b.radio)).length+' 条在几何线上仅凭已知读数就已连续超限。两条路线都完全没有灰区的有 '+tasks.filter(filters.resolvedRescue[1]).length+' 条。</p>'+
 '<div class="row">'+examples+'</div><h3>02　AP 分布与收包</h3>'+
 table(['v2 距离分区','楼层','任务','未解点比例','能收包比例','无线参考超限'],Object.entries(bands).map(([k,title])=>{
  const floors=Object.entries(B.floors).filter(([id])=>R.allocation[id]===k).map(v=>v[1]),sum=x=>floors.reduce((v,f)=>v+f[x],0),rows=tasks.filter(t=>t.band===k);
  return [title,floors.length,rows.length,pct(sum('no_path')/sum('cells')),pct(sum('received')/sum('cells')),rows.filter(v=>!pass(v.b.radio)).length]
 }))+'<p>候选 AP 按距本层可走区域中心的距离排列，分三组。按任务数分配 30% / 40% / 30%，使用固定种子选点，不看无线结果。v2 共 '+c.cells.toLocaleString()+' 个位置，'+c.received.toLocaleString()+' 点能收包，'+c.below.toLocaleString()+' 点有解但低于门槛，'+c.no_path.toLocaleString()+' 点未求出路径。</p>'+
 '<h3>03　VLFM 实走的 957 条</h3><p>同一批原版 NoSignal 实走轨迹复评。沿用全部失败任务，跨层只计合法前缀。导航成功 '+h.success+' / '+h.n+'，SPL '+h.spl.toFixed(5)+'。联合达标从 '+h.old+' / '+h.n+'（'+pct(h.old/h.n)+'）变为 '+h.new+' / '+h.n+'（'+pct(h.new/h.n)+'）。其中 '+h.gained+' 条转达标、'+h.lost+' 条转未达标。v2 有 '+h.uncertain+' 条已找到目标但判定受灰区影响。另 43 条没有历史轨迹。</p>'+
 '<h3>04　信号与路线计算</h3><p>v1 在距离损耗上叠加穿墙损耗，热图间距 15 cm。v2 使用 Sionna RT，直达、镜面反射和穿透，反射与穿透合计最多 6 次。5.54 GHz、80 MHz，发射功率 15 dBm，AP 和接收端分别高 1.6 m、0.6 m。统一 12 cm 混凝土近似，没有实测校准。</p>'+
 '<p>v2 信号场按 10 cm 采样，沿线使用最近的可通行格点。场强 = 15 + 10 log₁₀(mean |H|²)，H 是 4 根天线和 64 个子载波的无噪声信道。达到 −84 dBm 才生成模拟包，接收 RSSI 由同一份含噪 CSI 得到。小图按天线分色，横轴为子载波序号，纵轴为各自图内缩放的 20 log₁₀|H|，只看形状。悬停可看范围。地图读数取近似值，v1 保留原覆盖边界，判分使用原始数值。</p>'+
 '<p>弱风险低于 −67 dBm，严重风险低于 −75 dBm。未解位置保留空值，保守计入两档。黄线为几何参考，v1 有 '+A.tasks.filter(t=>t.alternate).length+' 条使用旧图内的替代几何参考。蓝线在各自有限图上依次最小化严重风险总长、弱风险总长和路长。主间距 1.875 cm，另用 3.75 cm 复核。连续严重风险不超过 2 m 才算沿途达标。联合达标还需 500 步内在同层合法 STOP，距合规视点的可走距离小于 0.2 m。</p>'+
 '<h3>05　清单指纹</h3><p><small>v1　<code>'+R.original+'</code><br>v2　<code>'+R.updated+'</code></small></p>';
}
