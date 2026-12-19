"""Spend one more full 5 cm field per unresolved task in the frozen pilot."""
import argparse
from collections import defaultdict
from pathlib import Path
import shutil

import wifinav_task_ap as trial
from wifinav_grid2 import checked, commit, digest, load, ranges, require, write
from wifinav_task_ap_assignment import location
from wifinav_task_ap_local_check import same_field, source
from wifinav_task_ap_radio_rank import PARENT, PILOT, REPLAY, REPLAY_SPARSE, RETRY, STEM
from wifinav_task_ap_retry import assign, metrics, status

RANK = PARENT/(STEM+'radio_rank02')
CONFLICT = PARENT/(STEM+'radio_conflict01')
BASELINE = 'c5a37f2adbd35ec7084379ed6741146de79c2785ad09c1b726d6bc7e46cf7d6b'
RANK_PROTOCOL = '7d0e04a9917a711b6ad056b5c9f1dafa4a80e30ff148f140abdaeb6f00256f12'
RANK_PLAN = '9c13ce20e46314f5065dfa8ead4b09e6d789d5716c38b83a79583e6dabb1f9c5'
REUSE = (
    (RANK/'screen', RANK_PLAN),
    (REPLAY/'screen', '976b48eda24347a465c99f405457fa7856fce325663111e27d7836713e0f26b7'),
    (RETRY/'round03/screen', 'bb02a5b5009081a988db9b1dd6b2509a1c02ac3cf6d842edb7ed5a6e73b70ace'),
    (CONFLICT/'screen', 'd93c9403dddaa3e742ba44ae87e57a0644280be8829f8b8d484749af960e1ac1'),
)


def baseline():
    d = CONFLICT/'combined'
    rec = load(checked(d/'manifest.json', BASELINE))
    view = load(checked(d/'view.json', rec['view']))
    assert view['summary'] == load(checked(d/'summary.json', rec['summary']))
    assert view['summary']['stage'] == 'screen' and view['summary']['selected_hits'] == 7
    view['tasks'].sort(key=lambda t:(t['floor'],int(t['row'])))
    assert len(view['tasks']) == 20
    return view


def prepare(out):
    old = baseline()
    p = load(checked(RANK/'protocol.json', RANK_PROTOCOL))
    template = source(RANK/'screen', RANK_PLAN)
    n = load(checked(RANK/'nominate/nominations.json', template['nominations']))
    assert n['protocol'] == RANK_PROTOCOL and n['sparse'] == REPLAY_SPARSE
    sparse_dir = REPLAY/'screen_sparse'
    sm = load(checked(sparse_dir/'manifest.json', REPLAY_SPARSE))
    assert sm['protocol'] == p['replay']['protocol']
    require(not out.exists(), 'use a fresh retry batch')
    reserved = defaultdict(set)
    for t in old['tasks']:
        c = t['options'][t['selected']]
        if c['metrics']['hit']:
            reserved[t['floor']].add(location(c['site']['xyz']))
    jobs, picks = {}, []
    for number,t in enumerate(old['tasks'],1):
        k,i = t['floor'],t['row']
        if t['options'][t['selected']]['metrics']['hit']:
            continue
        seen = {location(x['site']['xyz']) for x in t['options']}
        options = n['options'][t['id']]
        candidates = [x for x in options if x['rank'] is not None and
                      location(p['jobs'][x['name']]['site']['xyz']) not in (seen | reserved[k])]
        if not candidates:
            picks.append(dict(number=number,id=t['id'],choice=None,available=0))
            continue
        choice = max(candidates,key=lambda x:(x['rank'],-p['jobs'][x['name']]['site']['rank']))
        key = choice['name']
        job = p['jobs'][key]
        assert i in job['rows'] and not job['site']['failed'] and job['site']['rank'] != job['prior']['rank']
        receipt = load(checked(sparse_dir/(key+'.json'), sm['files'][key]))
        assert receipt['job'] == job and receipt['protocol'] == sm['protocol']
        checked(sparse_dir/(key+'.npz'), receipt['array'])
        jobs.setdefault(key,dict(job,rows=[]))['rows'].append(i)
        picks.append(dict(number=number,id=t['id'],choice=key,available=len(candidates),
                          site=job['site'],rank=choice['rank'],sparse_receipt=sm['files'][key]))
    require(bool(jobs), 'no remaining candidate in the frozen pool')
    (out/'nominate').mkdir(parents=True)
    nom = out/'nominate/nominations.json'
    write(nom,dict(commit=commit(),baseline=BASELINE,ranking=template['nominations'],
                   sparse=REPLAY_SPARSE,model_revision=None,max_new_per_task=1,choices=picks))
    d = out/'screen'; d.mkdir()
    for job in jobs.values():
        name = job['floor']+'.npy'
        if not (d/name).exists():
            shutil.copyfile(checked(PILOT/'screen'/name, job['rx']),d/name)
    plan = dict(template,commit=commit(),nominations=digest(nom),
                jobs=sorted(jobs.values(),key=lambda j:(j['n'],j['key'])))
    write(d/'plan.json',plan)
    print('frozen',digest(nom),digest(d/'plan.json'),'tasks',sum(bool(x['choice']) for x in picks),
          'fields',len(jobs),'blocks',sum(len(list(ranges(j['n']))) for j in jobs.values()),flush=True)


def reuse(out):
    plan,pin = trial.open_plan(out,'screen')
    d = out/'screen'; sources = [(p,h,source(p,h)) for p,h in REUSE]
    evidence = []
    for j in plan['jobs']:
        key = j['key']
        for path,sha,prior in sources:
            if not any(same_field(j,k) for k in prior['jobs']):
                continue
            for a,b in ranges(j['n']):
                dest = d/key/str(a)
                prev = path/key/str(a)/'done.json'
                if dest.exists() or not prev.is_file():
                    continue
                m = load(prev)
                assert (m['plan'],m['key'],m['start'],m['end']) == (sha,key,a,b)
                field = checked(prev.with_name('rx.npz'),m['sha'])
                dest.mkdir(parents=True)
                shutil.copyfile(field,dest/'rx.npz')
                write(dest/'done.json',dict(m,plan=pin,reused=digest(prev)))
                evidence.append(str(prev))
    write(out/'reuse.json',dict(plan=pin,receipts=evidence))
    print('verified reused blocks',len(evidence),flush=True)


def report(out):
    view = baseline()
    plan,pin = trial.open_plan(out,'screen')
    n = load(checked(out/'nominate/nominations.json',plan['nominations']))
    assert n['baseline'] == BASELINE
    records = trial.records(out,'screen')
    tested = {f"{r['job']['floor']}:{i}":(r,i) for r in records.values() for i in r['rows']}
    assert set(tested)=={c['id'] for c in n['choices'] if c['choice']}
    paired = {r['id']:r for r in view['summary']['paired']}
    floors = defaultdict(dict)
    before = set()
    for t in view['tasks']:
        k,i = t['floor'],t['row']
        opts = t['options']
        if opts[t['selected']]['metrics']['hit']:
            before.add(t['id'])
        if t['id'] in tested:
            r,_ = tested[t['id']]
            row = r['rows'][i]
            site = r['job']['site']
            assert row['base']['points'] == opts[0]['base']['points'] and not site['failed']
            assert location(site['xyz']) not in {location(x['site']['xyz']) for x in opts}
            maps = view['floors'][k]['maps']
            layer = trial.map_layer(r['source'],r['signal'],.05)
            m = metrics(row)
            opts.append(dict({a:b for a,b in row.items() if a!='native'},site=site,
                             arm='geometry',metrics=m,map=len(maps)))
            maps.append(layer)
            paired.setdefault(t['id'],dict(id=t['id'])).update(extra=m,extra_ap=site['rank'])
        floors[k][i] = opts
    chosen = {k:assign(rows) for k,rows in floors.items()}
    summary = status(floors,chosen)
    after = {x['id'] for x in summary['tasks'] if x['selected'] and x['selected']['hit']}
    assert before <= after
    arms, used = defaultdict(list), defaultdict(set)
    for number,t in enumerate(view['tasks'],1):
        k,i = t['floor'],t['row']
        opts = t['options']; current = chosen[k][i]
        assert current is not None and trial.known(current) and not current['site']['failed']
        xyz = location(current['site']['xyz'])
        assert xyz not in used[k]
        used[k].add(xyz)
        t.update(number=number,selected=next(index for index,o in enumerate(opts) if o is current),
                 selection_reason='retry_hit' if current['metrics']['hit'] else 'retry_fallback')
        arms['original'].append(opts[0]); arms['selected'].append(current)
        arms['random'].extend(x for x in opts if x['arm']=='random')
    summary.update(stage='screen',step=.05,commit=commit(),manifest=digest(out/'screen/manifest.json'),
                   baseline=BASELINE,extra_plan=pin,extra_pairs=len(tested),new_hits=sorted(after-before),
                   floors=len(floors),paired=list(paired.values()),
                   counts={k:dict(trial.counts(v),gap20=sum(x['metrics']['hit'] for x in v)) for k,v in arms.items()})
    d = out/'review'; d.mkdir(); view['summary'] = summary
    write(d/'summary.json',summary); write(d/'view.json',view)
    write(d/'manifest.json',dict(summary=digest(d/'summary.json'),view=digest(d/'view.json')))
    print('review',digest(d/'manifest.json'),'hits',summary['selected_hits'],'added',summary['new_hits'],flush=True)


def main():
    actions = dict(prepare=prepare,reuse=reuse,report=report)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=actions)
    p.add_argument('batch',type=Path)
    a = p.parse_args(); out = a.batch.resolve()
    require(out.parent==PARENT and __debug__, 'use a project diagnostics folder with assertions enabled')
    actions[a.action](out)


if __name__ == '__main__':
    main()
