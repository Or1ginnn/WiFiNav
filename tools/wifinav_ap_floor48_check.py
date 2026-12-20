"""Offline verification of the frozen AP pilot, including the cached-only intermediate result."""
import argparse
import csv
import json
import math
from pathlib import Path

from wifinav_ap_shared3 import choose
from wifinav_ap_shared3_report import read
from wifinav_ap_floor48_score import nominate, compare

PLAN = '410b6b7e347e43d87f1d7cabac32aea17e0264a888ae681685213be703aec7ae'
CACHE = '984f1d456e1a9cee657b68ce51b3bd070c04fa723dc19cebef1866ab05404e0e'


def audit(folder, final_sha=None):
    old = folder.parent/'wifinav_ap_shared3_20261220'
    p = read(folder/'screen/pool.json',PLAN)
    c = read(folder/'cached.json',CACHE)
    assert c['pool']==PLAN and len(p['jobs'])==96 and sum(c['need'].values())==52277
    before = {a:read(old/(a+'.json'),pin) for a,pin in p['previous'].items()}
    stages = {'5cm_previous':before['screen']['rows'],'5cm_cache':c['rows']}
    paired, target, selected = {}, {}, {}
    if final_sha:
        report = read(folder/'report.json',final_sha)
        diagnostic = folder/'diagnosis.json'
        replay = json.loads(diagnostic.read_text()) if diagnostic.exists() else None
        if replay:
            assert replay['report']==final_sha and replay['cached']==CACHE
        f = read(folder/'fine/pool.json',report['pool'])
        assert f['screen']==report['screen']
        screen = read(folder/'screen.json',f['screen'])
        assert screen['pool']==PLAN and screen['cache']==CACHE and screen['choices']==f['choices']
        assert set(f['jobs'])==set(report['fields']) and len(screen['fields'])==8
        stages['5cm_full'] = screen['rows']
    for k,b in p['floors'].items():
        order = b['order']
        prior = b['anchor']
        xyz = [p['jobs'][j]['site']['xyz'] for j in order]
        center = p['jobs'][order[0]]['prior']['xyz']
        assert len(order)==len({tuple(v) for v in xyz})==48
        assert min(math.dist(v[::2],center[::2]) for v in xyz)>=1.3
        rows = b['lines']
        assert all(p['jobs'][j]['floor']==k and not p['jobs'][j]['site']['failed'] for j in order)
        assert set(before['screen']['rows'][k])==set(b['previous'])
        assert all(c['rows'][k][s]==before['screen']['rows'][k][s] for s in b['previous'])
        alloc = {name:choose(data[k],prior) for name,data in stages.items()}
        assert alloc['5cm_cache']==c['choices'][k]
        assert alloc['5cm_previous']==before['allocation']['choices'][k]
        if final_sha:
            proof = json.loads((folder/'screen'/(k+'.rank.json')).read_text())
            assert proof['pool']==PLAN and proof['cache']==CACHE and proof['floor']==k
            scores = proof['scores']
            assert set(scores)==set(rows) and all(set(v)==set(order) for v in scores.values())
            uncovered = sorted(i for i,s in c['choices'][k][-1]['picks'].items() if not c['rows'][k][s][i]['strict'])
            assert proof['uncovered']==uncovered
            assert proof['new']==nominate({i:scores[i] for i in uncovered} if uncovered else scores,
                                          set(order)-set(c['fields']),p['rule']['new_maps'])
            assert set(proof['new']) <= set(screen['fields'])
            assert set(screen['rows'][k])==set(c['rows'][k])|{j.rsplit('.',1)[1] for j in proof['new']}
            assert all(screen['rows'][k][s]==data for s,data in c['rows'][k].items())
            assert alloc['5cm_full']==f['choices'][k]
            for s in f['choices'][k][-1]['sites']:
                if s not in b['previous']:
                    key = k+'.'+s
                    target[key] = dict(p['jobs'][key],rx=b['rx2'],n=b['n2'])
        selected[k] = {name:a[-1]['sites'] for name,a in alloc.items()}
        for i in sorted(rows,key=int):
            n = k+':'+i
            r = paired[n] = {}
            for name,data in stages.items():
                s = alloc[name][-1]['picks'][i]
                r[name] = data[k][s][i]
            old_fine = before['fine']['rows'][k]
            r['2cm_original'] = old_fine[prior][i]
            r['2cm_previous'] = old_fine[alloc['5cm_previous'][-1]['picks'][i]][i]
            if final_sha:
                a = report['rows'][n]
                assert a['original']==r['2cm_original'] and a['small']==r['2cm_previous']
                s = f['choices'][k][-1]['picks'][i]
                assert str(a['expanded']['ap'])==s
                if s in old_fine:
                    assert a['expanded']==old_fine[s][i]
                if replay:
                    cached = r['2cm_cache'] = replay['cached_2cm'][n]
                    site = alloc['5cm_cache'][-1]['picks'][i]
                    assert str(cached['ap'])==site
                    if site in old_fine:
                        assert cached==old_fine[site][i]
                    elif site==s:
                        assert cached==a['expanded']
                r['2cm_full'],r['2cm_safe'] = a['expanded'],a['safe']
            lengths = [x['base_length'] for x in r.values()]
            assert max(lengths)-min(lengths)<1e-9
            for x in r.values():
                if x['strict']:
                    assert x['confirmed'] and x['gap']>=.2 and (x['base']=='fail' or x['saved']>=.5)
    assert len(paired)==22
    if final_sha:
        assert target==f['jobs'] and set(report['rows'])==set(paired)
        check = compare({n:{a:r[a] for a in ['original','small','expanded']} for n,r in report['rows'].items()})
        assert all(report[k]==v for k,v in check.items())
    hits = {stage:{n for n,r in paired.items() if r[stage]['strict']} for stage in next(iter(paired.values()))}
    summary = {}
    for stage,batch in hits.items():
        baseline = hits[stage.split('_')[0]+'_previous']
        summary[stage] = dict(count=len(batch),n=len(paired),gain=sorted(batch-baseline),
                              loss=sorted(baseline-batch),confirmed=sum(r[stage]['confirmed'] for r in paired.values()),
                              known=sum(r[stage]['known'] for r in paired.values()))
    assert [summary[s]['count'] for s in ['5cm_previous','5cm_cache','2cm_original','2cm_previous']]==[12,14,0,10]
    return dict(summary=summary,selected=selected,paired=paired,report=final_sha)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--final-sha')
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Assertions required')
    out = audit(args.folder,args.final_sha)
    prefix = 'final' if args.final_sha else 'interim'
    (args.folder/(prefix+'.json')).write_text(json.dumps(out,indent=2,allow_nan=False)+'\n')
    with (args.folder/(prefix+'.csv')).open('w',encoding='utf-8-sig',newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['楼层','源行','阶段','AP','有效','已确认最优','已有达标路线','最大偏离_m','少走严重弱区_m','额外距离_m','最短路判定'])
        for n,stages in out['paired'].items():
            for stage,r in stages.items():
                w.writerow([*n.split(':'),stage,r['ap'],r['strict'],r['confirmed'],r['known'],
                            r['gap'],r['saved'],r['extra_m'],r['base']])
    print(out['summary'])
