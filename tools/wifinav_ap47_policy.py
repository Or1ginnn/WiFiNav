"""Fixed floor allocation. This module receives 5 cm scores, never fine labels for selection."""
from wifinav_ap_shared3 import choose, merit

PILOT = ('4ok3usBNeis.L2', 'h1zeeAwLh9Z.L2')
RULE = dict(version='val47-v1', alternatives=48, min_distance=1.3, side_top=4, new_maps=4,
            total_limit=3, grid=[.05,.02], gap=.20, weak_saved=.50,
            tie='more_saved_on_strict_tie_then_keep_order', fallback='only_lost_known',
            gate='24 complete, positive net vs original, no regression vs first tie, no lost known')


def allocate(table, anchor):
    step = choose(table,anchor)[-1]
    sites = step['sites']
    assert 1<=len(sites)<=3 and sites[0]==anchor
    selected = {}
    for i,current in step['picks'].items():
        best = table[current][i]
        options = [s for s in sites if table[s][i]['strict'] and merit(table[s][i])==merit(best)]
        selected[i] = max(options,key=lambda s:table[s][i]['saved']) if options else current
        assert merit(table[selected[i]][i])==merit(best)
    return dict(sites=sites, first=step['picks'], picks=selected, score=step['score'])


def paired(original, first, locked):
    def keep(v):
        return original if original['known'] and not v['known'] else v
    return dict(original=original, first_raw=first, first=keep(first), raw=locked,
                safe=keep(locked), fallback=original['known'] and not locked['known'])


def stats(rows):
    base = {n for n,r in rows.items() if r['original']['strict']}
    out = {}
    for tag in ('original','first_raw','first','raw','safe'):
        hits = {n for n,r in rows.items() if r[tag]['strict']}
        out[tag] = dict(n=len(rows), count=len(hits), gain=sorted(hits-base),loss=sorted(base-hits),
                        known=sum(r[tag]['known'] for r in rows.values()),
                        confirmed=sum(r[tag]['confirmed'] for r in rows.values()),
                        lost_known=sorted(n for n,r in rows.items() if r['original']['known'] and not r[tag]['known']))
    out['fallback'] = sorted(n for n,r in rows.items() if r['fallback'])
    out['changes'] = sorted(n for n,r in rows.items() if r['first_raw']['ap']!=r['raw']['ap'])
    return out


def allow_full(rows):
    counts = {k:sum(n.startswith(k+':') for n in rows) for k in PILOT}
    m = stats(rows)
    return (len(rows)==24 and list(counts.values())==[13,11] and not m['safe']['lost_known']
            and m['safe']['count']>m['original']['count'] and m['safe']['count']>=m['first']['count'])
