"""Compute held-out placement counts and explicitly labelled hindsight ceilings."""
import csv
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys

from wifinav_physical_summary import CODES, write_csv, sha


def popcount(mask):
    return bin(mask).count('1')


def held(d, global_counts, field, keys, i):
    # No part of the held-out task contributes to either step of the ordering.
    # global_counts includes all floors. Subtract the ENTIRE present floor
    # before using global performance to break a within-floor tie.
    bit = 1<<i
    def order(k):
        other = d[k][field] & ~bit
        return (-popcount(other), -popcount(d[k]['rescued'] & ~bit),
                -(global_counts[k]-popcount(d[k][field])), k)
    return min(keys,key=order)


def upper(d,keys,n):
    pairs = [(k,d[k]['strict']) for k in keys if d[k]['strict']]
    if not pairs:
        return 0,[]
    best = 0
    chosen = []
    for width in range(1,min(n,len(pairs))+1):
        for subset in combinations(pairs,width):
            cover = 0
            for _,mask in subset:
                cover |= mask
            if popcount(cover)>best:
                best,chosen = popcount(cover),[k for k,_ in subset]
    return best,chosen


def diagnose(rows):
    """One row per task. Assign a reason only after looking across all layouts."""
    options = {k:r for k,r in rows.items() if int(r['strict'])}
    counts = Counter(sum(x>0 for x in CODES[k]) for k in options)
    changed = [r for r in rows.values() if r['state']=='change']
    if options:
        status = 'strict'
    elif any(int(r['raw_strict']) for r in changed):
        status = 'quality'
    elif any(float(r['short_peak'])>2+1.e-9 or
             float(r['short_exposed'])-float(r['optimal_exposed'])>=.5 for r in changed):
        status = 'deviation'
    elif changed:
        status = 'improvement'
    elif any(float(r['short_exposed'])>0 for r in rows.values()):
        status = 'no_change'
    else:
        status = 'no_weak'
    winner = min(options, key=lambda k:(-int(options[k]['rescued']),k), default='')
    return dict(status=status,one=counts[1],two=counts[2],three=counts[3],
                best_code=winner,rescued=int(options[winner]['rescued']) if winner else 0)


def run(root):
    report = json.loads((root/'summary.json').read_text())
    for k,v in report['csv'].items():
        if sha(root/k)!=v:
            raise ValueError(k)
    cases = defaultdict(dict)
    floors = defaultdict(dict)
    global_counts = Counter()
    trials = defaultdict(dict)
    with (root/'tasks.csv').open() as f:
        for row in csv.DictReader(f):
            tid,k = row['task'],row['code']
            if k in trials[tid]:
                raise ValueError('duplicate task and configuration')
            trials[tid][k] = row
            name = tid.split(':')[0]
            idx = cases[name].setdefault(tid,len(cases[name]))
            record = floors[name].setdefault(k,Counter())
            for label in ['strict','rescued','raw_strict','masked']:
                if int(row[label]):
                    record[label] |= 1<<idx
            global_counts[k] += int(row['strict'])
    groups = {str(n):[k for k,v in CODES.items() if sum(x>0 for x in v)==n] for n in (1,2,3)}
    groups.update(all=list(CODES),single15=[k for k in groups['1'] if 15 in CODES[k]])
    results = {}
    audit = []
    choices = []
    for group,keys in groups.items():
        counts = Counter()
        for name,d in floors.items():
            for n in (1,2,3):
                hits,combo = upper(d,keys,n)
                counts['best_'+str(n)] += hits
                choices.append(dict(floor=name,group=group,limit=n,strict=hits,
                                    n=len(cases[name]),layouts='|'.join(combo)))
            for t,i in cases[name].items():
                option = held(d,global_counts,'strict',keys,i)
                hit = int(bool(d[option]['strict'] & (1<<i)))
                counts.update(n=1,held=hit,held_rescued=int(bool(d[option]['rescued'] & (1<<i))),
                              any_task=int(any(d[k]['strict'] & (1<<i) for k in keys)),
                              any_raw=int(any(d[k]['raw_strict'] & (1<<i) for k in keys)))
                audit.append(dict(group=group,task=t,code=option,strict=hit))
        if counts['n']!=944:
            raise ValueError('missing tasks')
        if group!='single15':
            if (counts['any_task']!=report['selection'][group]['task']
                    or counts['best_1']!=report['selection'][group]['floor']):
                raise ValueError('upper bound inconsistency')
        results[group]=dict(counts)
    write_csv(root/'held_out.csv',audit)
    write_csv(root/'layout_sets.csv',choices)
    if any(set(s)!=set(CODES) for s in trials.values()):
        raise ValueError('missing configurations')
    tasks = [dict(task=t,**diagnose(v)) for t,v in trials.items()]
    write_csv(root/'diagnosis.csv',tasks)
    stats = Counter(t['status'] for t in tasks)
    stats['extra_double'] = sum(bool(t['two']) and not t['one'] for t in tasks)
    stats['extra_triple'] = sum(bool(t['three']) and not (t['one'] or t['two']) for t in tasks)
    if results['1']['any_task']+stats['extra_double']+stats['extra_triple']!=stats['strict']:
        raise ValueError('inconsistent union')
    (root/'diagnosis.json').write_text(json.dumps(stats,sort_keys=True,indent=2)+'\n')
    (root/'selection.json').write_text(json.dumps(results,sort_keys=True,indent=2)+'\n')
    print(results)


if __name__=='__main__':
    run(Path(sys.argv[1]))
