"""Separate, pinned AP extension. Original frozen screening and hit-only runs stay unchanged."""
from pathlib import Path
import argparse
import json

PILOT_VERSION = '96bdaabc616b735e20d8140484020d1796d3c559'
OLD_DRIVER = '2b02416f962c32e066e50528d358d868a0575dcfc8e33a5a266a59550b8e22c8'
DRIVER = 'dafe5f40d118bd861d2aeb3e27d5796bcd7aa00637d0b499be405a01f953fb32'
PILOT_VIEW = '3465e23f5813cf5e2ec2e3c2520976b0c87a2f88e33d5765468b782f1b23daaa'
RECHECK = {5: ('MHPLjHsuG27.L1:20', 24), 8: ('XB4GS9ShBRE.L2:23', 49),
           11: ('bCPU9suPUw9.L1:26', 29), 12: ('bCPU9suPUw9.L3:14', 35)}
LOCKED = {1:32, 3:15, 6:27, 9:27, 13:5, 14:4, 15:27}


def strong(m):
    return bool(m['confirmed'] and m['hit'] and m['material'])


def recheck_pair(view, number):
    key, rank = RECHECK[number]
    task, = (t for t in view['tasks'] if t['number'] == number)
    old, chosen = task['options'][0], task['options'][task['selected']]
    m = chosen['metrics']
    if (task['id'] != key or chosen['site']['rank'] != rank or old['arm'] != 'original'
            or chosen['arm'] != 'geometry' or chosen['site']['failed']
            or not m['confirmed'] or m['hit'] or not m['material'] or m['gap_m'] >= .20
            or old['base']['points'] != chosen['base']['points']):
        raise ValueError('not a frozen near-miss')
    return task, old, chosen


def prepare(out, task, old, chosen, source, pin, reason):
    from wifinav_task_ap_radio_rank import PILOT, PILOT_SOLVED
    from wifinav_task_ap_retry import metrics
    from wifinav_task_ap_assignment import location
    from wifinav_grid2 import checked, commit, digest, load, require, ranges, write
    from wifinav_position import BASE, sources
    import wifinav_task_ap as trial

    k, i = task['floor'], str(task['row'])
    require(task['id']==f'{k}:{i}' and old['arm']=='original' and chosen['arm']=='geometry',
            'incorrect AP pairing')
    require(not chosen['site']['failed'] and location(chosen['site']['xyz']) != location(old['site']['xyz'])
            and chosen['site']['distance']>=1.3, 'site audit')
    require(old['base']['points']==chosen['base']['points'], 'geometric reference changed')
    records=load(checked(PILOT/'screen/manifest.json',PILOT_SOLVED))
    template=load(checked(PILOT/'screen/plan.json',records['plan']))
    require(commit()==PILOT_VERSION and template['driver']==OLD_DRIVER and digest(trial.CODE)==DRIVER,
            'expected the archived screening driver and the audited current driver')
    template.update(screen_driver=OLD_DRIVER,driver=DRIVER)
    src,=(j for j in template['jobs'] if j['floor']==k and j['prior']['rank']==j['site']['rank'])
    require(src['prior']['xyz']==old['site']['xyz'] and i in src['rows'],'unexpected reference')
    info=sources()[0][k]
    checked(BASE/'grids'/(k+'.npy'),info['grid'])
    jobs=[dict(src,key=k+'.'+str(s['rank']),site=s,n=info['n'],rx=info['grid'],rows=[i])
          for s in [old['site'],chosen['site']]]
    case=dict(id=task['id'],floor=k,row=i,old_ap=old['site']['rank'],ap=chosen['site']['rank'],
              original_5cm=metrics(old),selected_5cm=metrics(chosen))
    out.mkdir()
    (out/'nominate').mkdir()
    (out/'final').mkdir()
    nom=out/'nominate/nominations.json'
    write(nom,dict(review=pin,source=str(source),cases=[case],number=task['number'],cohort=20,
                   passed_5cm_target=False,scope=reason,model_revision=None,driver=digest(Path(__file__))))
    write(out/'selection.json',dict(nominations=digest(nom),source=pin,cases=[case]))
    template.update(commit=commit(),nominations=digest(nom),selection=digest(out/'selection.json'),
                    stage='final',step=.02,jobs=jobs)
    write(out/'final/plan.json',template)
    _,sha=trial.open_plan(out,'final')
    print('plan',task['number'],case['id'],case['ap'],info['n'],len(list(ranges(info['n']))),sha,flush=True)


def check(out):
    import wifinav_task_ap as trial
    from wifinav_task_ap_fine import report
    from wifinav_grid2 import digest, load, checked, write, require
    from wifinav_task_ap_retry import metrics
    nom=load(out/'nominate/nominations.json')
    if not (out/'final/manifest.json').exists():
        trial.solve(out,'final',2)
    records=trial.records(out,'final')
    if not (out/'review/manifest.json').exists():
        report(out)
    m=load(out/'review/manifest.json')
    result=load(checked(out/'review/summary.json',m['summary']))
    checked(out/'review/view.json',m['view'])
    case,=result['cases']
    assert case['id']==nom['cases'][0]['id']
    old=records[case['floor']+'.'+str(case['old_ap'])]['rows'][case['row']]
    new=records[case['floor']+'.'+str(case['ap'])]['rows'][case['row']]
    require(metrics(new)==case['selected_2cm'] and metrics(old)==case['original_2cm']
            and new['base']['points']==old['base']['points'],'mismatch')
    item=dict(number=nom['number'],id=case['id'],ap=case['ap'],kind=new['kind'],reason=new['reason'],
              old=metrics(old),new=metrics(new),target=strong(metrics(new)),known=trial.known(new),
              review=digest(out/'review/manifest.json'),plan=digest(out/'final/plan.json'))
    write(out/'verified.json',item)
    print('verified',json.dumps(item),flush=True)


def main():
    from wifinav_grid2 import checked, load, require
    from wifinav_task_ap_radio_rank import PARENT
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['prepare','verify'])
    p.add_argument('root',type=Path)
    p.add_argument('number',type=int,choices=RECHECK)
    a=p.parse_args()
    require(__debug__ and a.root.resolve().parent==PARENT,'use the project diagnostics folder')
    dest=a.root.resolve()/('recheck%02d'%a.number)
    if a.action=='verify':
        check(dest)
        return
    src=PARENT/'wifinav_task_ap_20261219_last01/review'
    receipt=load(checked(src/'manifest.json',PILOT_VIEW))
    view=load(checked(src/'view.json',receipt['view']))
    require(len(view['tasks'])==20 and view['summary']['stage']=='screen','wrong batch')
    prepare(dest,*recheck_pair(view,a.number),src,PILOT_VIEW,'predeclared false negative audit only')


if __name__=='__main__':
    main()
