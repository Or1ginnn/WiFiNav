"""Audit the two preselected rows competing for the same physical AP with one 2 cm field."""
from pathlib import Path
import sys

from wifinav_ap_pool import view20, PARENT
from wifinav_ap_extend import prepare, strong, DRIVER, PILOT_VERSION
import wifinav_task_ap as trial
from wifinav_task_ap_fine import report
from wifinav_task_ap_retry import metrics
from wifinav_grid2 import checked, commit, digest, load, write


def setup(root):
    tasks=view20()
    f=root/'dense/MHPLjHsuG27.L1.52.json'
    a=load(f)
    assert a['plan']==digest(root/'dense/plan.json')
    dest=root/'shared52'
    dirs=[]
    for n in (4,5):
        t=tasks[n]
        o=a['options'][str(n)]
        assert o['site']['rank']==52 and strong(metrics(o))
        d=root/f'template52_{n}'
        prepare(d,t,t['options'][0],o,f,digest(f),'shared 2 cm field before unique matching')
        dirs.append(d)
    nom,sel,plan='nominate/nominations.json','selection.json','final/plan.json'
    spec=load(dirs[0]/nom)
    spec.update(numbers=[4,5],driver=digest(Path(__file__)))
    del spec['number']
    spec['cases']+=load(dirs[1]/nom)['cases']
    m=load(dirs[0]/plan)
    alt=load(dirs[1]/plan)
    for j,k in zip(m['jobs'],alt['jobs']):
        assert j==dict(k,rows=j['rows'])
        j['rows']+=k['rows']
    (dest/'nominate').mkdir(parents=True)
    (dest/'final').mkdir()
    write(dest/nom,spec)
    write(dest/sel,dict(nominations=digest(dest/nom),source=digest(f),cases=spec['cases']))
    m.update(nominations=digest(dest/nom),selection=digest(dest/sel))
    write(dest/plan,m)
    print(trial.open_plan(dest,'final')[1])


def verify(root):
    d=root/'shared52'
    if not (d/'final/manifest.json').is_file():
        trial.solve(d,'final',2)
    rows=trial.records(d,'final')
    if not (d/'review/manifest.json').is_file():
        report(d)
    v=load(d/'review/manifest.json')
    s=load(checked(d/'review/summary.json',v['summary']))
    view=load(checked(d/'review/view.json',v['view']))
    assert view['summary']==s and len(s['cases'])==2
    items=[]
    for n,c in zip([4,5],s['cases']):
        assert c['id']==view20()[n]['id']
        a,b=[rows[c['floor']+'.'+str(c[tag])]['rows'][c['row']] for tag in ('old_ap','ap')]
        assert a['base']['points']==b['base']['points'] and metrics(b)==c['selected_2cm']
        items.append(dict(number=n,id=c['id'],ap=c['ap'],old=metrics(a),new=metrics(b),
                          target=strong(metrics(b)),known=trial.known(b)))
    write(d/'verified.json',dict(review=digest(d/'review/manifest.json'),items=items))
    print(items)


if __name__=='__main__':
    root=Path(sys.argv[1]).resolve()
    assert __debug__ and root.parent==PARENT and commit()==PILOT_VERSION and digest(trial.CODE)==DRIVER
    {'plan':setup,'verify':verify}[sys.argv[2]](root)
