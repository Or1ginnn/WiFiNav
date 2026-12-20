"""Audit a frozen 5 cm floor allocation and score it on original 2 cm fields."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

from wifinav_ap_shared3 import choose, VERSION

PILOT = '316da9f63be5413b3595e8924c40ddc8aa72b3e88579f4b5ca0bad5d1273b804'
ORIGINAL = 'b5cac99998520ed3c9df9687bb5979c3132331776c236353d314ba99b389892f'
OTHER = 'bc628fa46de2b0f8ebd2742e77c589a7b19f3cd84ed92320a60ee846cfeda53c'


def read(path, pin):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != pin:
        raise ValueError('source digest changed: '+str(path))
    if path.suffix == '.csv':
        return list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
    return json.loads(raw)


def supplementary(path):
    """Separate 5 cm historical cohort. No 2 cm transfer claim."""
    floors = read(path/'wifinav_ap5_20261219/view.json', OTHER)['floors']
    out = []
    for k,f in floors.items():
        assert f['sites'][0]['distance'] == 0 and f['maps'][0]['step'] == .05
        ids = [str(q['rank']) for q in f['sites']]
        assert len(set(ids)) == 3
        by = {s:{} for s in ids}
        for i,rows in f['rows'].items():
            assert len(rows) == 3
            for s,r in zip(ids,rows):
                a,b = r['base'],r['alt']
                assert a['points'] == rows[0]['base']['points']
                confirmed = bool(b and b['verdict']=='pass')
                if b:
                    assert b['points'][0] == a['points'][0] and b['points'][-1] == a['points'][-1]
                strict = confirmed and r.get('max_gap',0.)>=.2 and (
                    a['verdict']=='fail' or (not a['uncertain'] and not b['uncertain']
                                             and a['exposed']-b['exposed']>=.5))
                by[s][i] = dict(confirmed=confirmed,known=confirmed or a['verdict']=='pass',strict=strict)
        alloc = choose(by,ids[0])
        for i in f['rows']:
            out.append([k,i,*[by[b['picks'][i]][i]['strict'] for b in alloc]])
    assert len(out)==134 and len(floors)==11
    return dict(n=len(out),hits=[sum(r[j] for r in out) for j in (2,3,4)],
                third_floors=sorted({r[0] for r in out if r[4] and not r[3]}))


def audit(folder, final_sha):
    reports = folder.parent
    seed = {r['楼层']+':'+r['源行']:r for r in read(
        reports/'wifinav_ap_expand_20261220/assignment.csv', PILOT)}
    baseline = {r['floor']+':'+r['row']:r for r in read(
        reports/'wifinav_ap_diagnosis_20261220/old.csv', ORIGINAL)}
    fine = read(folder/'fine.json',final_sha)
    lock = read(folder/'allocation.json',fine['allocation'])
    screen = read(folder/'screen.json',lock['screen'])
    cfg = fine['config']
    info = read(folder/'inventory.json',cfg['inventory'])
    assert cfg == lock['config'] == screen['config'] and cfg['commit']==VERSION
    assert cfg['driver']==sha256(Path(__file__).with_name('wifinav_ap_shared3.py').read_bytes()).hexdigest()
    assert len(info) == 16 and set(info)==set(lock['choices'])==set(fine['rows'])==set(screen['rows'])
    assert len(fine['fields'])==len(screen['fields'])==47
    assert set(fine['fields'])==set(screen['fields'])=={a['key'] for v in info.values() for a in v['sites'].values()}
    assert set(seed)=={k+':'+i for k,v in info.items() for i in v['pilot']}
    rows = []
    for k,v in info.items():
        original = v['original']
        pre,post = screen['rows'][k],fine['rows'][k]
        assert set(v['sites'])==set(post)==set(pre)
        alloc = choose(pre,original)
        assert alloc == lock['choices'][k]
        assert all(1<=len(b['sites'])<=j for j,b in enumerate(alloc,1))
        assert all(set(m)==set(post[original]) for m in [*pre.values(),*post.values()])
        assert set(post[original])=={key.split(':')[1] for key in baseline if key.startswith(k+':')}
        for i in sorted(post[original],key=int):
            key=k+':'+i
            prev = post[original][i]
            assert prev['strict']==(baseline[key]['strong']=='True')
            assert abs(prev['base_length']-float(baseline[key]['length']))<1e-7
            if key in seed:
                r=seed[key]
                picked=post[r['选定 AP']][i]
                assert picked['strict']==bool(int(r['严格命中']))
                assert abs(picked['gap']*100-float(r['最大偏离(cm)']))<.0001
            for by in (pre,post):
                for s,m in by.items():
                    o=m[i]
                    # The server checks identical vertices. Different radio cuts can
                    # change the last bit of a floating-point sum of segment lengths.
                    assert o['ap']==int(s) and abs(o['base_length']-prev['base_length'])<1e-12
                    assert o['known']==(o['confirmed'] or o['base']=='pass')
                    if o['strict']:
                        assert o['confirmed'] and o['gap']>=.2 and (o['saved']>=.5 or o['base']=='fail')
            sites=[b['picks'][i] for b in alloc]
            rows.append(dict(key=key, floor=k, row=i, count=len(pre), pilot=key in seed, sites=sites,
                             screen=[pre[s][i] for s in sites], fine=[post[s][i] for s in sites],
                             available=[any(post[s][i]['strict'] for s in b['sites']) for b in alloc]))
    assert len(rows)==131 and sum(r['count']>=3 for r in rows)==85
    return rows,lock,dict(screen_refs=screen['matched'],fine_refs=fine['matched'],
                          diagnostic=diagnose(folder,rows,info,seed,fine['rows']))


def counts(rows):
    def hits(j,stage='fine'):
        return {r['key'] for r in rows if r[stage][j]['strict']}
    out=[]
    for j in range(3):
        hit = hits(j)
        prior = hits(max(0,j-1))
        results=[r['fine'][j] for r in rows]
        out.append(dict(hits=len(hit), preliminary=len(hits(j,'screen')),
                        kept=len(hit & hits(j,'screen')), gain=sorted(hit-hits(0)),
                        loss=sorted(hits(0)-hit), added=sorted(hit-prior), dropped=sorted(prior-hit),
                        lost_known=[r['key'] for r in rows if r['fine'][0]['known'] and not r['fine'][j]['known']],
                        available=sum(r['available'][j] for r in rows),
                        over=sum(a['kind']=='over' for a in results), unknown=sum(a['kind']=='unknown' for a in results),
                        known=sum(a['known'] for a in results), confirmed=sum(a['confirmed'] for a in results),
                        long_gap=sum(a['strict'] and a['gap']>=.4 for a in results),
                        rescued=sum(a['strict'] and a['base']=='fail' for a in results),
                        used=len({(r['floor'],r['sites'][j]) for r in rows})))
    return dict(n=len(rows), floors=len({r['floor'] for r in rows}),
                scenes=len({r['floor'].split('.')[0] for r in rows}), by_budget=out)


def diagnose(folder, rows, info, seed, post):
    """Post-hoc controls only. Never feed these back into the frozen allocations."""
    from itertools import combinations
    pools = {k:by for k,by in post.items() if len(by)>=3}
    ceiling = [0]*3
    for k, by in pools.items():
        original = info[k]['original']
        for j in range(3):
            ceiling[j] += max(sum(any(by[s][i]['strict'] for s in (original,*option))
                                  for i in by[original])
                              for option in combinations(set(by)-{original},j))
    alt = []
    for r in rows:
        base,chosen = r['fine'][0],r['fine'][2]
        back = base['known'] and not chosen['known']
        use = base if back else chosen
        if back:
            assert base['ap'] == int(info[r['floor']]['original']) and not chosen['confirmed']
        alt.append((r,use,back))
    with (folder/'fallback_diagnostic.csv').open('w', encoding='utf-8-sig',newline='') as f:
        w = csv.writer(f)
        w.writerow(['题目','冻结 AP','回退后 AP','回退至原位','回退后复核命中','有达标证据','确认最优'])
        for r,use,back in alt:
            w.writerow([r['key'],r['fine'][2]['ap'],use['ap'],int(back),int(use['strict']),
                        int(use['known']),int(use['confirmed'])])
    guarded={}
    for name,group in [('three',[t for t in alt if t[0]['count']>=3]),('all',alt)]:
        guarded[name]=dict(hits=sum(y['strict'] for _,y,_ in group),known=sum(y['known'] for _,y,_ in group),
                           confirmed=sum(y['confirmed'] for _,y,_ in group),
                           fallback=[r['key'] for r,_,back in group if back])
        assert all(not r['fine'][0]['known'] or y['known'] for r,y,_ in group)
    changed = [r['key'] for r in rows if r['pilot'] and
               int(seed[r['key']]['严格命中'])!=int(r['fine'][2]['strict'])]
    return dict(confirmed_ceiling_three=ceiling, same_dev20_classification=not changed,
                rescue_only=guarded)


def main(folder, final_sha):
    if not __debug__:
        raise RuntimeError('checks must be enabled')
    rows,lock,refs = audit(folder,final_sha)
    focus = [r for r in rows if r['count']>=3]
    groups = dict(three=focus,other_rows=[r for r in focus if not r['pilot']],
                  seeds=[r for r in focus if r['pilot']],two_only=[r for r in rows if r['count']==2],
                  all=rows,dev20=[r for r in rows if r['pilot']])
    result = {k:counts(g) for k,g in groups.items()}
    result.update(refs,source=final_sha,auxiliary_5cm=supplementary(folder.parent))
    result['floors']={}
    for k,budget in lock['choices'].items():
        part = [r for r in rows if r['floor']==k]
        result['floors'][k] = dict(counts(part), pool=part[0]['count'], sites=[b['sites'] for b in budget])
    (folder/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    with (folder/'paired.csv').open('w', encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        cols=['AP','初筛命中','复核命中','复核类别','偏离(cm)','弱区减少(m)','额外路程(m)','有达标证据']
        w.writerow(['楼层','源行','可配对位置数','参与原20题']+
                   [str(i)+'处上限 · '+s for i in range(1,4) for s in cols])
        for r in rows:
            values=[r['floor'],r['row'],r['count'],int(r['pilot'])]
            for a,b in zip(r['screen'],r['fine']):
                values+=[b['ap'],int(a['strict']),int(b['strict']),b['kind'],
                         round(b['gap']*100,3) if b['confirmed'] else None,b['saved'],b['extra_m'],int(b['known'])]
            w.writerow(values)
    for k in groups:
        print(k,result[k]['n'],[(b['preliminary'],b['hits'],len(b['gain']),len(b['loss']),len(b['lost_known']))
                               for b in result[k]['by_budget']])
    print('other 5 cm',result['auxiliary_5cm'])


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('folder',type=Path)
    cli.add_argument('fine_sha')
    opt=cli.parse_args()
    main(opt.folder,opt.fine_sha)
