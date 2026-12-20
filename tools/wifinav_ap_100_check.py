"""Independent, stdlib-only audit of the complete 22+78 AP pilot and export of the paired rows."""
import csv
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import statistics
import sys

from wifinav_ap_shared3 import choose
from wifinav_ap_floor48_score import nominate

PLAN = '8c0bd5fc78ca6085e61c0fbfa3a7c1e082a81c8cfa97d1b0e74932056098c2f0'
BASE = '3641185062dfb467f7bce4367e14b154820b03e35c6db8a869d25499a13bcd10'
CACHED = '42bb49bab273d9175900be3fa43d291af3e7145ff58dacf95e4a5b8ec3ef9ef9'
PILOT = '0f6583392e9588f4d9d47ed47afb7e09ca783393ab3fa9ee4d7fb189f476e8a0'


def read(path,pin):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest()==pin,path
    return json.loads(raw)


def best_coverage(table, anchor):
    """Optimistic strict count within available 5 cm maps, retaining the original site."""
    hits = {s:{i for i,r in rows.items() if r['strict']} for s,rows in table.items()}
    extras = set(hits)-{anchor}
    return max(len(hits[anchor].union(*(hits[s] for s in pair)))
               for pair in combinations(extras,min(2,len(extras))))


def second_site(row):
    """Read back the two-site allocation only when its exact 2 cm field is available."""
    ap = row['two_screen']['ap']
    if ap == row['original']['ap']:
        return row['original'], row['original']
    if ap == row['expanded']['ap']:
        return row['expanded'], row['safe']
    raise ValueError('A different assignment needs its own 2 cm solve')


def audit(folder, lock, final_sha=None):
    old = folder.parent/'wifinav_ap_floor48_20261220'
    pilot = read(old/'report.json',PILOT)
    first = read(old/'screen.json',pilot['screen'])
    p = read(folder/'screen/pool.json',PLAN)
    old2 = read(folder/'original.json',BASE)
    anchor = read(folder/'cached.json',CACHED)
    assert old2['pool']==anchor['pool']==PLAN and p['prior']==PILOT
    f = read(folder/'fine/pool.json',lock)
    score = read(folder/'screen.json',f['screen'])
    assert score['pool']==PLAN and score['cache']==CACHED and score['choices']==f['choices']
    assert f['rule']==p['rule'] and not f['cache'] and p['target']==50
    pins = json.loads((folder/'verified.json').read_text())
    assert set(pins)==set(p['floors'])==set(score['rows'])==set(score['choices'])==set(anchor['rows'])
    assert len(pins)==5 and len(score['fields'])==25 and len(first['choices'])==2
    assert len({k.split('.')[0] for k in [*pins,*first['choices']]})==7
    expected,groups,sites = {},{},{}
    for k,b in p['floors'].items():
        proof = read(folder/'screen'/(k+'.rank.json'),pins[k])
        assert proof['pool']==PLAN and proof['cache']==CACHED and proof['floor']==k
        seed = b['anchor']
        order = b['order']
        assert len(order)==len(set(order))==48
        xy = set()
        center = p['jobs'][k+'.'+seed]['site']['xyz'][::2]
        for key in order:
            j = p['jobs'][key]
            a = j['site']
            assert j['floor']==k and not a['failed'] and key==k+'.'+str(a['rank'])
            coord = tuple(a['xyz'][::2])
            assert math.dist(coord,center)>=1.3
            xy.add(coord)
        assert len(xy)==48
        rows = proof['scores']
        assert set(rows)==set(b['lines'])==set(old2['rows'][k])
        assert all(set(v)==set(order) for v in rows.values())
        base = anchor['rows'][k][seed]
        missing = {i:rows[i] for i in base if not base[i]['strict']}
        assert sorted(missing)==proof['uncovered']
        assert nominate(missing or rows,order)==proof['new']
        checks = score['rows'][k]
        assert checks[seed]==base and {k+'.'+s for s in checks}==set(proof['new'])|{k+'.'+seed}
        allocation = choose(checks,seed)
        assert allocation==f['choices'][k] and len(allocation[-1]['sites'])<=3
        sites[k] = allocation[-1]['sites']
        for s in sites[k][1:]:
            key = k+'.'+s
            expected[key] = dict(p['jobs'][key],n=b['n2'],rx=b['rx2'])
        for i,s in allocation[-1]['picks'].items():
            n = k+':'+i
            groups[n] = dict(group='new',initial=base[i],screen=checks[s][i],original=old2['rows'][k][i])
    assert f['jobs']==expected and len(groups)==78 and not set(groups)&set(pilot['rows'])
    for k,table in first['rows'].items():
        allocation = first['choices'][k]
        seed = allocation[0]['sites'][0]
        assert choose(table,seed)==allocation
        sites[k] = allocation[-1]['sites']
        for i,s in allocation[-1]['picks'].items():
            n = k+':'+i
            groups[n] = dict(group='pilot',initial=table[seed][i],screen=table[s][i],original=pilot['rows'][n]['original'])
    assert len(groups)==100
    # Replay the nested 5 cm allocations without reading any 2 cm outcome to choose a site.
    for table in (first,score):
        for k,choices in table['choices'].items():
            assert len(choices)==3 and len(choices[1]['sites'])<=2
            for i,s in choices[1]['picks'].items():
                r = groups[k+':'+i]
                r['two_screen'] = table['rows'][k][s][i]
                assert str(r['two_screen']['ap'])==s
    if final_sha:
        report = read(folder/'report.json',final_sha)
        assert report['plan']==PLAN and report['fine']==lock and report['screen']==f['screen']
        assert report['prior']==PILOT and set(report['fields'])==set(expected) and set(report['rows'])==set(groups)
        for n,row in groups.items():
            ref = report['rows'][n]
            assert ref['original']==row['original']
            if row['group']=='pilot':
                assert ref=={key:value for key,value in pilot['rows'][n].items() if key!='small'}
            orig,exp = row['original'],ref['expanded']
            assert exp['ap']==row['screen']['ap']
            if exp['ap']==orig['ap']:
                assert exp==orig
            fb = orig['known'] and not exp['known']
            assert ref['fallback']==fb and ref['safe']==(orig if fb else exp)
            row.update(ref)
            row['two_raw'],row['two_safe'] = second_site(row)
            lengths = [row[a]['base_length'] for a in ('initial','screen','original','expanded','safe')]
            assert max(lengths)-min(lengths)<1e-7
            for t in ('initial','screen','original','expanded','safe'):
                v = row[t]
                assert v['known']==(v['confirmed'] or v['base']=='pass')
                if v['strict']:
                    assert v['confirmed'] and v['gap']>=.2 and (v['base']=='fail' or v['saved']>=.5)
        assert sorted(n for n,r in groups.items() if r['fallback'])==report['fallback']
    def counts(batch):
        summaries = {}
        for arm in ['initial','two_screen','screen','original']+(['two_raw','two_safe','expanded','safe'] if final_sha else []):
            ref = 'initial' if arm in ('initial','two_screen','screen') else 'original'
            old_hits = {n for n,r in batch.items() if r[ref]['strict']}
            hits = {n for n,r in batch.items() if r[arm]['strict']}
            gap = [batch[n][arm]['gap'] for n in hits]
            saved = [batch[n][arm]['saved'] for n in hits]
            summaries[arm] = dict(n=len(batch),count=len(hits),gain=sorted(hits-old_hits),loss=sorted(old_hits-hits),
                hits=sorted(hits),known=sum(r[arm]['known'] for r in batch.values()),
                confirmed=sum(r[arm]['confirmed'] for r in batch.values()),
                lost_known=sorted(n for n,r in batch.items() if r[ref]['known'] and not r[arm]['known']),
                wide=sum(x>=.4 for x in gap),median_gap=statistics.median(gap) if gap else None,
                median_saved=statistics.median(saved) if saved else None)
        if final_sha:
            summaries['dropped'] = sorted(set(summaries['screen']['hits'])-set(summaries['expanded']['hits']))
            summaries['gained_at_fine'] = sorted(set(summaries['expanded']['hits'])-set(summaries['screen']['hits']))
            summaries['fallback'] = sorted(n for n,r in batch.items() if r['fallback'])
        return summaries
    out = {}
    for name in ['total','pilot','new',*sorted(sites)]:
        group = {n:r for n,r in groups.items() if name=='total' or r['group']==name or n.split(':')[0]==name}
        result = out[name] = counts(group)
        if final_sha:
            reference = report[{'total':'summary','pilot':'pilot','new':'fresh'}[name]] if name in (
                'total','pilot','new') else report['by_floor'][name]
            for arm in ['original','expanded','safe']:
                assert all(result[arm][key]==v for key,v in reference[arm].items())
            assert not result['safe']['lost_known']
    assert out['total']['original']['count']==14
    bounds = {k:best_coverage(table,sites[k][0]) for data in (first,score) for k,table in data['rows'].items()}
    assert all(out[k]['screen']['count']<=v for k,v in bounds.items())
    return dict(lock=lock,final=final_sha,sites=sites,counts=out,paired=groups,screen_ceiling=bounds)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    dest = Path(sys.argv[1])
    result = audit(dest,sys.argv[2],sys.argv[3] if len(sys.argv)==4 else None)
    prefix = 'final' if result['final'] else 'interim'
    (dest/(prefix+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    with (dest/(prefix+'.csv')).open('w',encoding='utf-8-sig',newline='') as fp:
        writer = csv.writer(fp)
        columns = ['组别','楼层','源行','原位AP','原位2cm命中','5cm锁定AP','5cm命中']
        if result['final']:
            columns += ['2cm冻结命中','回退','最终AP','2cm命中','已知达标','确认最优',
                        '最大偏离_m','弱区减少_m','绕路_m','最短路判定']
        columns += ['最多两处_锁定AP','最多两处_5cm命中']
        if result['final']:
            columns += ['最多两处_2cm冻结命中','最多两处_最终AP','最多两处_2cm命中']
        writer.writerow(columns)
        for n,r in sorted(result['paired'].items(),key=lambda x:(x[0].split(':')[0],int(x[0].split(':')[1]))):
            cells=['原22' if r['group']=='pilot' else '新增78',*n.split(':'),r['original']['ap'],r['original']['strict'],
                   r['screen']['ap'],r['screen']['strict']]
            if result['final']:
                s=r['safe']
                cells += [r['expanded']['strict'],r['fallback'],s['ap'],s['strict'],s['known'],s['confirmed'],
                          s['gap'],s['saved'],s['extra_m'],s['base']]
            cells += [r['two_screen']['ap'],r['two_screen']['strict']]
            if result['final']:
                cells += [r['two_raw']['strict'],r['two_safe']['ap'],r['two_safe']['strict']]
            assert len(cells)==len(columns)
            writer.writerow(cells)
    for label,t in result['counts'].items():
        print(label,{a:(v['count'],v['n'],v['known'],v['confirmed']) for a,v in t.items() if isinstance(v,dict)})
