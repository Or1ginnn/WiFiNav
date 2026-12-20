"""Post-hoc tie-break replay on the frozen 100-task development sample. No writes."""
import json
from pathlib import Path
import sys

from wifinav_ap_100_check import PILOT, read
from wifinav_ap_shared3 import choose, merit

NEW_SCREEN = 'e63605e1678b0fe975631f8f212737e50d46d3c84174d5d38da5eb7bbae61db2'
OLD_SCREEN = '991168df2d5c6218cb1fe916221fd9490624cbf03ad47cefcae23ff1766cb73f'
REPORT = 'f3b1b4e98ccaefb4d1364ebce38b1e29679a07026a8a991718256df5d4c26c82'
CEILING = '84fe7a1d979aed08d8162fcb66f8b253dbfc8a2865cf5696736a74dd1ff45311'


def decide(rows, selected):
    """Only consider other strict hits on the same floor. Preserve site order for ties."""
    assert selected == max(rows, key=lambda s: merit(rows[s]))
    candidates = [s for s,r in rows.items() if r['strict'] and merit(r)==merit(rows[selected])]
    if not candidates:
        candidates = [selected]
    picks = {'current': selected, 'gap': selected, 'saved': selected, 'margin': selected}
    if len(candidates)>1:
        def margin(s):
            r = rows[s]
            # Recovery from a violation already meets the communication condition.
            if r['base']=='fail':
                return r['gap']/.2
            return min(r['gap']/.2, r['saved']/.5)
        for field in ('gap','saved'):
            picks[field] = max(candidates,key=lambda s: rows[s][field])
        picks['margin'] = max(candidates,key=margin)
    return picks,candidates


def replay(folder):
    old = folder.parent/'wifinav_ap_floor48_20261220'
    decisions = {}
    for screen in (read(old/'screen.json',OLD_SCREEN), read(folder/'screen.json',NEW_SCREEN)):
        for floor,steps in screen['choices'].items():
            step = steps[-1]
            table = screen['rows'][floor]
            assert choose(table,steps[0]['sites'][0])==steps and len(step['sites'])<=3
            for i,selected in step['picks'].items():
                task = floor+':'+i
                assert task not in decisions
                rows = {s:table[s][i] for s in step['sites']}
                decisions[task] = decide(rows,selected)
    # No 2 cm data is read until all choices have been made.
    report = read(folder/'report.json',REPORT)
    audit = read(folder/'ceiling.json',CEILING)
    assert report['prior']==PILOT and report['screen']==NEW_SCREEN and audit['report']==REPORT
    facts = audit['rows']
    assert len(decisions)==100 and decisions.keys()==facts.keys()==report['rows'].keys()
    for n,(picks,_) in decisions.items():
        assert str(report['rows'][n]['expanded']['ap'])==picks['current']
        assert (picks['current'] in facts[n]['hits'])==report['rows'][n]['expanded']['strict']
        assert report['rows'][n]['expanded']['strict']==report['rows'][n]['safe']['strict']
    original = {n for n,r in report['rows'].items() if r['safe']['strict']}
    out = {}
    for rule in ('current','saved','gap','margin'):
        hits = {n for n,(p,_) in decisions.items() if p[rule] in facts[n]['hits']}
        changed = {n for n,(p,_) in decisions.items() if p[rule]!=p['current']}
        out[rule] = dict(total=len(hits),new=sum(facts[n]['group']=='new' for n in hits),
                         changed=len(changed), changed_hits=len(changed & hits),
                         gain=sorted(hits-original),loss=sorted(original-hits))
    # The ceiling file provides hit flags, not feasibility labels for every alternative.
    # Only infer retained feasibility if every changed row has a confirmed strict hit.
    changed = {n for n,(p,_) in decisions.items() if p['saved']!=p['current']}
    assert all(decisions[n][0]['saved'] in facts[n]['hits'] for n in changed)
    assert all(report['rows'][n]['safe']['known'] for n in decisions.keys()-changed)
    out['tied'] = sum(len(options)>1 for _,options in decisions.values())
    out['tie_only_ceiling'] = sum(bool(set(options)&set(facts[n]['hits']))
                                  for n,(_,options) in decisions.items())
    return out


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    print(json.dumps(replay(Path(sys.argv[1])),indent=2))
