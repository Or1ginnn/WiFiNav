"""One offline paired report for all 100 tasks, drawn from verified 2 cm fields."""
from pathlib import Path
import sys
from html import escape

from wifinav_ap_100 import check_root, ORIG, prior22
from wifinav_ap_100_run import protocol, locked, digest, load, checked, PLAN, REPORT, shared
from wifinav_ap_floor48_run import inputs as old_inputs, locked as old_locked
from wifinav_ap_floor48_view import materialize, diagram
from wifinav_ap_100_check import second_site
from wifinav_task_ap_retry import metrics

HEAD = """<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>WiFiNav · 百题 AP 验收</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7f6;color:#203248;font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
main{max-width:1200px;margin:auto;padding:36px 4%}header{color:#12675b;font-size:13px;font-weight:650;letter-spacing:1.2px}
h1{font-size:clamp(26px,4vw,39px);line-height:1.3;margin:10px 0}p{margin:7px 0}h2{font-size:21px;margin:26px 0 10px}
article{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:20px 0}article div,details,aside{background:#fff;border:1px solid #dbe3e5;border-radius:10px;padding:13px 17px}
article b{display:block;font-size:28px;letter-spacing:-.8px}article small,summary small,footer{color:#52667c}small{font-size:13px}
aside{overflow:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}
th,td{padding:7px 12px;text-align:right;border-bottom:1px solid #e6ebec}th{color:#516578;font-weight:500}
td:first-child,th:first-child{text-align:left}tr:last-child td{border:0}tr.pooled td{font-weight:650;background:#eff8f4}nav{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}
select{border:1px solid #c5d3d6;border-radius:8px;padding:8px 12px;font:inherit;color:inherit;background:white;max-width:100%}
output{align-self:center;padding:0 6px}details{margin:8px 0}summary{cursor:pointer}summary b{display:inline-block;min-width:84px}summary small{float:right}
section{display:grid;grid-template-columns:1fr 1fr;gap:13px;font-size:14px;padding-top:10px}svg{width:100%;background:#e1e7ea;border-radius:7px;display:block}
.g{color:#007363}.l{color:#a23850}.d{color:#50617c}footer{margin-top:20px;font-size:13px}
@media(max-width:760px){main{padding:18px 3%}article{grid-template-columns:1fr 1fr}article b{font-size:24px}section{grid-template-columns:1fr}summary small{display:block;float:none}details{padding:10px}table{font-size:13px}}
</style><main><header>WiFiNav　 /　楼层共享 AP　 /　2 cm 验收</header>"""

TAIL = """<footer>有效题要求最优路线已确认达标，与同一 AP 下的几何最短路相比最大偏离至少 20 cm，并且确定少走至少 0.50 m 严重弱区，或将超限恢复为达标。所有未决均留在分母。本批按网格规模选取开发样本，不能外推整个验证集。</footer>
<script>
const items=[...document.querySelectorAll('details')], box=document.getElementById('scope'), mode=document.getElementById('mode');
function filter(){
 let first=null,total=0;
 for (const d of items) {
   const t=d.dataset, on=(!box.value||[t.floor,t.group].includes(box.value))&&(!mode.value||t.tags.split(' ').includes(mode.value));
   d.hidden=!on;d.open=false;
   if(on){if(!first)first=d;total++}
 }
 if(first)first.open=true;
 document.querySelector('output').textContent=total+' 题';
}
box.onchange=mode.onchange=filter;filter();
</script></main></html>"""


def outcome(raw):
    m = metrics(raw)
    if not m['confirmed']:
        return {'radio':'信号不确定，最优路待核','budget':'求解预算耗尽','loop':'路线含环'}.get(
            raw['reason'], '固定停点超限' if raw['kind']=='over' else '最优路未确认')
    reasons = []
    if not m['hit'] and m['gap_m']<.2:
        reasons.append('偏离不足 20 cm')
    if not m['material']:
        reasons.append('通信改善未达到判据')
    return '，'.join(reasons) or '有效'


def build(root):
    p = protocol(root)
    f = locked(root,p)
    data = load(root/'report.json')
    assert data['plan']==PLAN and data['prior']==REPORT and data['fine']==digest(root/'fine/pool.json')
    new = load(checked(root/'screen.json',f['screen']))
    pilot,old = prior22()
    p0,_ = old_inputs(ORIG)
    f0 = old_locked(ORIG,p0)
    paired,refs,batches,sites = {},{},{},{}
    for path,plan,freeze,screen,src,kind in [(ORIG,p0,f0,old,pilot,'pilot'),(root,p,f,new,data,'new')]:
        rows = {}
        for k,b in plan['floors'].items():
            assert len(freeze['choices'][k][-1]['sites'])<=3
            sites[k] = freeze['choices'][k][-1]['sites']
            for i,s in freeze['choices'][k][-1]['picks'].items():
                n = k+':'+i
                r = data['rows'][n]
                a = screen['rows'][k][s][i]
                assert r['expanded']['ap']==a['ap'] and r['safe']==(r['original'] if r['fallback'] else r['expanded'])
                batches[n] = kind
                earlier = freeze['choices'][k][1]['picks'][i]
                two = second_site(dict(r,two_screen=screen['rows'][k][earlier][i]))[1]
                paired[n] = dict(original=r['original'],screen=a,safe=r['safe'],raw=r['expanded'],
                                 fallback=r['fallback'],two=two)
                rows[n] = dict(small=r['original'],expanded=r['expanded'])
        refs.update(materialize(path,plan,freeze,dict(pool=digest(path/'fine/pool.json'),fields=src['fields'],rows=rows)))
    assert len(paired)==100
    t = data['summary']['safe']
    init = data['summary']['original']['count']
    hits = t['count']
    goal = '达到' if hits>=p['target'] and not t['lost_known'] else '未达到'
    html = HEAD+f'<h1>100 题中有 {hits} 题出现有效改线</h1>'
    html += f'<p>{goal}本批 50 题的目标。7 个场景各选一个完整楼层，每层最多 3 个位置，每题固定使用一个 AP。</p>'
    cards = [('原位 → 选址后',f'{init} → {hits}','同题 2 cm 复核'),
             ('新增 78 题',str(data['fresh']['safe']['count'])+' / 78','另保留上一批 22 题'),
             ('新增与损失',f'+{len(t["gain"])} / −{len(t["loss"])}','相对原位逐题核对'),
             ('已有达标路线',str(t['known'])+' / 100',f'按预定规则回退 {len(data["fallback"])} 题')]
    html += '<article>'+''.join(f'<div>{a}<b>{b}</b><small>{c}</small></div>' for a,b,c in cards)+'</article>'
    html += '<aside><table><thead><tr><th>范围</th><th>题数</th><th>原位</th><th>最多两处</th><th>初筛 5 cm</th><th>冻结 2 cm</th><th>回退后有效</th><th>有达标路线</th><th>锁定 AP</th></tr></thead><tbody>'
    for k in ['total','new','pilot',*sorted(sites)]:
        group = [r for n,r in paired.items() if k in ('total',batches[n],n.split(':')[0])]
        label = {'total':'全 100 题','new':'新增 78 题','pilot':'原 22 题'}.get(k,k)
        css = 'pooled' if k not in sites else ''
        counts = [sum(r[j]['strict'] for r in group) for j in ['original','two','screen','raw','safe']]
        known = sum(r['safe']['known'] for r in group)
        html += f'<tr class="{css}"><td>{escape(label)}</td><td>{len(group)}</td>'
        html += ''.join(f'<td>{v}</td>' for v in counts+[known])+f'<td>{" · ".join(sites.get(k,["—"]))}</td></tr>'
    html += '</tbody></table><small>原位与最多两处均为 2 cm 结果。后四列题数采用最多三处的方案。5 cm 锁定每题分配，2 cm 复核若失去原有达标证据，才退回原位。两处对照采用同一回退规则。</small></aside>'
    html += """<h2>逐题对照</h2><p><b style="color:#22385f">┄ 几何最短路</b>　<b class="g">━ 通信最优路</b>　● 起点　<span class="l">■ 终点</span></p>
<small>橙色低于 −75 dBm，紫色为不确定，白色是其他可通行点，灰底无采样。两图同尺度，按路线裁切，右侧显示回退后的最终布局。</small>
<nav><select id="scope" aria-label="范围"><option value="">全部楼层</option><option value="new">新增 78 题</option><option value="pilot">原 22 题</option>"""
    html += ''.join(f'<option>{escape(k)}</option>' for k in sorted(sites))
    html += """</select><select id="mode" aria-label="题目状态"><option value="">全部题目</option>
<option value="gain">新增命中</option><option value="loss">丢失命中</option><option value="hit">最终有效</option>
<option value="wide">偏离至少 40 cm 且有效</option><option value="drop">初筛有效但精算未确认有效</option>
<option value="fallback">回退原位</option><option value="unknown">最优路待核</option></select><output></output></nav>"""
    def order(n):
        r = paired[n]
        k,i = n.split(':')
        return (0 if n in t['gain'] else 1 if n in t['loss'] else 2 if r['safe']['strict'] else 3,
                batches[n],-(r['safe']['gap'] or 0.),k,int(i))
    audit = {}
    for j,n in enumerate(sorted(paired,key=order)):
        state,kind,_,k,i = order(n)
        r = paired[n]
        cls,tag,code = [('g','新增','gain'),('l','丢失','loss'),('d','保留','keep'),('d','均未命中','miss')][state]
        flags = [code]
        if r['safe']['strict']:
            flags.append('hit')
            if r['safe']['gap']>=.4:
                flags.append('wide')
        if r['screen']['strict'] and not r['raw']['strict']:
            flags.append('drop')
        if r['fallback']:
            flags.append('fallback')
        if r['safe']['kind']=='unknown':
            flags.append('unknown')
        notes = '　回退原位' if r['fallback'] else ''
        html += f'<details data-group="{kind}" data-floor="{k}" data-tags="{" ".join(flags)}"'
        html += (' open' if j==0 else '')+f'><summary><b class="{cls}">{tag}</b>{k} · 源行 {i}'
        html += f'<small>原位 {r["original"]["ap"]}　锁定 {r["raw"]["ap"]}　最短路 {r["original"]["base_length"]:.2f} m{notes}</small></summary>'
        key = k+'.'+str(r['raw']['ap'])
        row = refs[key,'expanded'][0][n]
        label = outcome(row)
        assert (label=='有效')==r['raw']['strict']
        audit[n] = dict(locked_ap=r['raw']['ap'],kind=row['kind'],reason=row['reason'],
                        label=label,screen_hit=r['screen']['strict'],fallback=r['fallback'])
        initial = '有效' if r['screen']['strict'] else '未命中'
        html += f'<p><small>锁定位置的 5 cm 初筛{initial}，2 cm 复核{escape(label)}。</small></p>'
        display = refs
        if r['fallback']:
            a = k+'.'+str(r['original']['ap'])
            assert r['safe']==r['original']
            display = {(a,arm):refs[a,'small'] for arm in ['small','expanded']}
        panel = diagram(n,dict(small=r['original'],expanded=r['safe']),display)
        html += panel.replace('上一版','原位').replace('48 候选','最终布局')+'</details>'
    print('diagnosis',shared.save(root/'diagnosis.json',dict(report=digest(root/'report.json'),rows=audit)))
    with (root/'index.html').open('xb') as fp:
        fp.write((html+TAIL).encode())
    print('view',digest(root/'index.html'))


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    check_root(root)
    build(root)
