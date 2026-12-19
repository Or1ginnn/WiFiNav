"""Freeze and independently check the 2 cm fields for all selected 5 cm hits."""
import argparse
from collections import defaultdict
from pathlib import Path


import wifinav_task_ap as trial
from wifinav_task_ap_assignment import location
from wifinav_task_ap_radio_rank import PARENT, PILOT, PILOT_SOLVED
from wifinav_task_ap_retry import metrics
from wifinav_grid2 import checked, commit, digest, load, require, ranges, write
from wifinav_position import BASE, sources


def prepare(out, review, pin, only=()):
    receipt=load(checked(review/'manifest.json',pin))
    view=load(checked(review/'view.json',receipt['view']))
    summary=load(checked(review/'summary.json',receipt['summary']))
    assert view['summary']==summary and summary['stage']=='screen' and summary['step']==.05
    start=load(PILOT/'protocol.json')
    assert {(t['floor'],t['row']) for t in view['tasks']}=={(k,i) for k,ids in start['floors'].items() for i in ids}
    records=load(checked(PILOT/'screen/manifest.json',PILOT_SOLVED))
    template=load(checked(PILOT/'screen/plan.json',records['plan']))
    eligible = {t['id'] for t in view['tasks'] if t['selected'] is not None
                and t['options'][t['selected']]['metrics']['hit']}
    require(len(eligible)==summary['selected_hits'],'inconsistent 5 cm hit count')
    chosen_ids = set(only) if only else eligible
    require(chosen_ids <= eligible,'only confirmed 5 cm hits can be sent to 2 cm')
    grid,_=sources()
    jobs, cases, unique = {}, [], defaultdict(set)
    for t in view['tasks']:
        idx=t['selected']
        if idx is None:
            continue
        k,i=t['floor'],t['row']
        first,chosen=t['options'][0],t['options'][idx]
        if t['id'] not in chosen_ids:
            continue
        src,= (j for j in template['jobs'] if j['floor']==k and j['site']['rank']==j['prior']['rank'])
        assert (first['arm']=='original' and first['site']['xyz']==src['site']['xyz']
                and chosen['base']['points']==first['base']['points'] and not chosen['site']['failed'])
        point=location(chosen['site']['xyz'])
        assert point not in unique[k] and point!=location(first['site']['xyz'])
        unique[k].add(point)
        cases.append(dict(id=t['id'],floor=k,row=i,old_ap=first['site']['rank'],ap=chosen['site']['rank'],
                          original_5cm=first['metrics'],selected_5cm=chosen['metrics']))
        for x in (first,chosen):
            s=x['site']
            key=f"{k}.{s['rank']}"
            info=grid[k]
            checked(BASE/'grids'/(k+'.npy'),info['grid'])
            j=jobs.setdefault(key,dict(src,key=key,site=s,n=info['n'],rx=info['grid'],rows=[]))
            assert j['site']['xyz']==s['xyz']
            j['rows'].append(i)
    require(bool(cases) and len(cases)==len(chosen_ids),'5 cm selection and usable cases differ')
    dest=out/'final'
    n=out/'nominate'
    n.mkdir(parents=True)
    dest.mkdir()
    write(n/'nominations.json',dict(review=pin,view=receipt['view'],source=str(review),cases=cases,
        cohort=20,passed_5cm_target=len(eligible)>=summary['target'],only=sorted(chosen_ids),model_revision=None,
        scope='Only 5 cm hits; confirm transfer, cannot by itself approve release'))
    nom=digest(n/'nominations.json')
    write(out/'selection.json',dict(nominations=nom,source=summary['manifest'],cases=cases))
    template.update(commit=commit(),nominations=nom,selection=digest(out/'selection.json'),
                    stage='final',step=.02,jobs=sorted(jobs.values(),key=lambda j:(j['n'],j['key'])))
    write(dest/'plan.json',template)
    fresh=[j for j in jobs.values() if not trial.reuse_original(j,'final')]
    print('2 cm plan',digest(dest/'plan.json'),'cases',len(cases),'points',sum(j['n'] for j in fresh),
          'blocks',sum(len(list(ranges(j['n']))) for j in fresh),flush=True)


def report(out):
    records=trial.records(out,'final')
    spec=load(out/'nominate/nominations.json')
    floors,items,arms={},{},defaultdict(list)
    for case in spec['cases']:
        k,i=case['floor'],case['row']
        maps=floors.setdefault(k,dict(maps=[]))['maps']
        opts=[]
        for arm,site in zip(('original','selected'),(case['old_ap'],case['ap'])):
            row=records[f'{k}.{site}']
            r=row['rows'][i]
            m=metrics(r)
            case[arm+'_2cm']=m
            arm_name='geometry' if arm=='selected' else arm
            opts.append(dict({a:b for a,b in r.items() if a!='native'},site=row['job']['site'],arm=arm_name,map=len(maps)))
            maps.append(trial.map_layer(row['source'],row['signal'],.02))
            arms[arm].append(dict(r,metrics=m))
        items[case['id']]=dict(id=case['id'],floor=k,row=i,category=opts[0]['cat'],options=opts,selected=1,
            selection_reason='retry_hit' if case['selected_2cm']['hit'] else 'unresolved' if not case['selected_2cm']['confirmed'] else 'retry_fallback')
    selected=sum(x['selected_2cm']['hit'] for x in spec['cases'])
    summary=dict(n=len(items),floors=len(floors),step=.02,stage='final',commit=commit(),
        source=spec['review'],manifest=digest(out/'final/manifest.json'),cases=spec['cases'],
        cohort=spec['cohort'],passed_5cm_target=spec['passed_5cm_target'],selected_hits=selected,
        original_hits=sum(x['original_2cm']['hit'] for x in spec['cases']),
        selected_material=sum(x['selected_2cm']['hit'] and x['selected_2cm']['material'] for x in spec['cases']),
        lost_known=sum(trial.known(a) and not trial.known(b) for a,b in zip(arms['original'],arms['selected'])),
        counts={k:dict(trial.counts(v),gap20=sum(r['metrics']['hit'] for r in v)) for k,v in arms.items()})
    dest=out/'review';dest.mkdir()
    write(dest/'summary.json',summary)
    write(dest/'view.json',dict(summary=summary,floors=floors,tasks=list(items.values())))
    write(dest/'manifest.json',dict(summary=digest(dest/'summary.json'),view=digest(dest/'view.json')))
    print('2 cm review',digest(dest/'manifest.json'),{k:v for k,v in summary.items() if k!='cases'},flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','report'])
    p.add_argument('output',type=Path)
    p.add_argument('--review',type=Path)
    p.add_argument('--pin')
    p.add_argument('--only-task', action='append', default=[], help='Recheck only this 5 cm hit by floor:source_row')
    a=p.parse_args()
    out=a.output.resolve()
    require(out.parent==PARENT and __debug__,'use a fresh project diagnostics directory')
    if a.action=='prepare':
        require(a.review is not None and bool(a.pin),'freeze a completed 5 cm review by SHA-256')
        prepare(out,a.review.resolve(),a.pin,a.only_task)
    else:
        report(out)


if __name__=='__main__':
    main()
