"""Local-only viewer. Reuse the pinned dense viewer's map & chart primitives."""
import json
from pathlib import Path
from wifinav_grid2 import ROOT,checked,load

D=ROOT/'runtime/reports/wifinav_trade_20261217'
SOURCE=ROOT/'runtime/reports/wifinav_dense_20261217/review02.json'


def main():
    s=checked(Path(__file__).with_name('wifinav_dense_report.html'),
              '3bfaaa11cb0fb3d8fa4e69c9c73fe1c0c4e6e1492373317ffe3df994a3d40b24').read_text()
    old=load(checked(SOURCE,'bde1ab48380810eecc6781ed7f4fc41d2723e4561eead6bbaa056b5a771cc86b'))
    new=load(checked(D/'profiles.json','fc36adeea37075acd458bf61a591e8f097b07349f624ab0e601d3b84f2d59ba4'))
    f=old['floors'][0]
    assert f['key']==new['key'] and f['full']
    for o in f['options']:
        doc=new['options'][str(o['j'])]
        o['stats']=doc['stats']
        for item in o['pairs']:
            assert item['state']=='same' and not item.get('gap')
            row=doc['rows'][str(item['id'])]
            item['state']=row['kind']
            item['blue']=row.pop('blue')
            item['result']=row
    def fragment(a,b):
        return s[s.index(a):s.index(b,s.index(a))]
    page=s[:s.index('<header>')]+"""
<header><div class="inner"><small>WIFINAV　 /　TRAIN　 ·　2 CM</small><h1>多走一点，能避开多少弱网？</h1>
<p>1 个训练楼层 · 126 对固定起终点 · 原位置与 3 个候选位置。四个位置都没有促成绕障换通道。</p></div></header>
<main><div class="tabs"><button id="home">AP-03 · 点对 06</button><button onclick="show(3,106)">点对 106</button>
<button onclick="show(0,95)">原位 · 明显偏离原路</button><button onclick="show(3,1)">原截图 · 近路最好</button></div>
<p id="counts"></p><div class="grid"><article class="panel"><div class="controls"><b>GPyDUnjwZQy / L3</b><div id="sites"></div></div>
"""+fragment('<div id="message"','<option value="all">').replace('达标最短路','通信参考路')+"""
<option value="all">全部点对</option><option value="save">累计少走弱区 ≥ 0.5 m</option>
<option value="same">沿原路</option><option value="local">局部调整</option><option value="separated">明显偏离原路</option>
</select><div id="pairs"></div></aside></div>
<div class="panel foot" style="margin-top:16px"><h2>同一个点对，换位置看效果</h2><div class="table" id="table"></div>
<p class="dim">黄线为旧版直接采用的几何最短路。蓝线按新规则搜索。相同起终点、不同 AP 的重复测试只用于比较位置。</p></div>
<details><summary>如何选路和验收</summary>
<p>在同一张 2 cm 八邻接图上比较，保留近路与全部合法通道。连续低于 −75 dBm 的最长距离必须不超过 2 m，且不能比近路更长。恢复信号需要跨越 5 cm 或同向累计 5 cm。</p>
<p>信号达标的 1 米计 1 分。低于 −75 dBm 的 1 米计 2 到 3 分，越弱分越高，−85 dBm 及以下封顶。选总分最低的合法路线，同分优先保留近路。只保证在本张离散图上比较。</p>
<p>明显偏离要求连续至少 1 米与近路相距 0.5 米以上。实质收益还要求长度确实增加，且把超限改为达标（两侧各留 5 厘米余量）或把累计或最长严重弱段减少至少 0.5 米。换通道还需绕过已核实的障碍。热图灰格表示读数不确定。</p>
<p>这组是地图点对，不计入正式找物任务。原验证集和正式 AP 均未改动。</p></details></main>
"""+fragment('<script type="application/json"','function render(){')+"""
const label=t=>({same:'沿原路',local:'局部调整',separated:'明显偏离',channel:'换通道'})[t.state], unit=x=>x.toFixed(3)+' m';
function render(){
 const a=r.base,b=r.blue||a,v=r.result,s=o.stats;
 marks=[unpack(a)];if(r.blue)marks.push(unpack(b));hover=null;
 $('sites').innerHTML=f.options.map((t,n)=>'<button class="'+(o===t?'active':'')+'" onclick="choose('+n+')">'+nameAP(t.j)+'</button>').join('');
 $('counts').textContent=nameAP(o.j)+'　/　126 对中 '+s.kinds.same+' 对沿原路，'+s.kinds.local+' 对局部调整，'+s.material+' 对有实质选路收益。累计严重弱段减少至少 0.5 米的有 '+s.saved_half+' 对。';
 $('message').textContent='点对 '+pad(r.id)+'　·　'+label(r)+'　'+(r.blue?'比近路多走 '+unit(Math.max(0,b.length-a.length))+'，累计严重弱段'+(v.alt<=v.base?'减少 ':'增加 ')+unit(Math.abs(v.base-v.alt)):'通信和距离一起比较后，保留几何最短路。');
 $('metrics').innerHTML=[['路长',a.length,b.length],['累计严重弱段',v.base,v.alt],['最长连续严重弱段',a.high,b.high],['综合代价 · 越低越好',...v.costs]].map(([n,x,y],i)=>'<div>'+n+(i===3?'':' · m')+'<b>'+x.toFixed(2)+' → '+y.toFixed(2)+'</b></div>').join('');
 $('info').textContent='当前 '+nameAP(o.j)+'　X '+o.xyz[0].toFixed(2)+' / Z '+o.xyz[2].toFixed(2)+' m。全层计算 '+o.size.toLocaleString()+' 格。';
 $('prev').textContent='指标从左到右为黄线 → 蓝线。地图可点选 AP，曲线上移动鼠标可定位蓝线上的信号读数。';
 $('kind').textContent='2 cm 信号图';$('cursor').textContent='指向地图查看信号';
 $('readout').textContent='红色表示低于 −75 dBm';$('tag').textContent='TRAIN / 126';$('listTitle').textContent='地图点对';
 $('pairinfo').textContent='右侧数值为累计严重弱段减少量。';$('zoom').textContent=zoom?'查看全层':'放大路线';
 const m=$('filter').value,rows=o.pairs.filter(t=>m==='all'||m===t.state||(m==='save'&&t.result.base-t.result.alt>=.5));
 $('pairs').innerHTML=rows.map(t=>'<button class="'+(t===r?'active':'')+'" onclick="go(0,'+f.options.indexOf(o)+','+t.id+')"><span>点对 '+pad(t.id)+'<small>'+label(t)+'</small></span><span>'+fmt(t.result.base-t.result.alt)+'</span></button>').join('')||'<p>该位置没有符合条件的点对</p>';
 let el=$('pairs').querySelector('.active');if(el)$('pairs').scrollTop+=el.getBoundingClientRect().top-$('pairs').getBoundingClientRect().top-40;
 $('table').innerHTML='<table><tr><th>位置</th><th>走法</th><th>路长 / m</th><th>累计严重弱段 / m</th><th>最长严重弱段 / m</th></tr>'+f.options.map((t,n)=>{let u=t.pairs.find(x=>x.id===r.id),a=u.base,b=u.blue||a;return '<tr class="'+(t===o?'sel':'')+'"><td><button onclick="choose('+n+')">'+nameAP(t.j)+'</button></td><td>'+label(u)+'</td>'+[[a.length,b.length],[u.result.base,u.result.alt],[a.high,b.high]].map(([x,y])=>'<td>'+x.toFixed(3)+' → '+y.toFixed(3)+'</td>').join('')+'</tr>'}).join('')+'</table>';
 raster();draw();plot()
}
function show(j,n){zoom=false;$('filter').value='all';for(const k of ['heat','geo','radio','dots'])$(k).checked=true;go(0,F[0].options.findIndex(t=>t.j===j),n)}
function home(){show(3,6)}$('home').onclick=home;
"""+fragment('function go(i,j,n)',"$('jump').onclick")+s[s.index("$('filter').onchange="):]
    output=D/'index.html'
    output.write_text(page.replace('@@DATA@@',json.dumps(dict(floors=[f]),separators=(',',':'))),encoding='utf-8')
    print(output)


if __name__=='__main__':
    main()
