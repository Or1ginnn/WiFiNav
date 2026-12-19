"""Verify every radio block and re-solve the original graph independently for each site."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import time
import numpy as np
import wifinav_ap5 as pilot
from wifinav_grid2 import checked, load, write, digest, ranges, archive, validate, commit
from wifinav_position import BASE, sources, scene, evaluator, tasks, TIE
from wifinav_swap_compare import PRE, SEGMENTS, old, check_pair
from wifinav_through import tiny

PIN = '8b61af583b60ba181321bd21160b635b34600cffebd3a24996ccf6bc00d44b10'


def stats(rows):
    rows = list(rows.values()) if isinstance(rows,dict) else list(rows)
    c = Counter(x['kind'] for x in rows)
    ok = [x for x in rows if x['alt']]
    changes = [x for x in rows if x['kind'] in pilot.CHANGED]
    if len(rows)!=len(changes)+c['over']+c['unknown']+c['same']:
        raise ValueError('unknown class')
    for x in changes:
        a,b = x['base'],x['alt']
        if b['points']==a['points'] or (a['verdict']!='fail' and b['cost']>=a['cost']-TIE):
            raise ValueError('no strict improvement')
    return dict(n=len(rows),changed=len(changes),same=c['same'],over=c['over'],unknown=c['unknown'],
                local=c['local'],separated=c['separated'],channel=c['channel'],
                near=sum(x['base']['verdict']=='pass' for x in rows),
                saved=sum(x['base']['exposed']-x['alt']['exposed']>=.5 for x in changes),
                positive=sum(x['base']['exposed']>x['alt']['exposed']+TIE for x in changes),
                rescue=sum(x['base']['verdict']=='fail' for x in changes),
                extra=sum(x['alt']['length']-x['base']['length'] for x in changes),
                weak=sum(x['alt']['exposed'] for x in ok))


def select(options):
    # A single AP for all episodes. Reject extra failures or unconfirmed results.
    a = options[0]
    if any(b['n']!=a['n'] for b in options):
        raise ValueError('unpaired floor')
    ids = [i for i,b in enumerate(options) if b['changed']>a['changed']
           and b['over']<=a['over'] and b['unknown']<=a['unknown']]
    def key(i):
        b = options[i]
        return -b['changed'],-b['saved'],-b['rescue'],b['weak'],b['extra'],i
    return min(ids,key=key,default=0)


def solve(root,out,job):
    grid = sources()[0]
    name,k = job['key'],job['floor']
    _,fid,rx = pilot.inputs(root,job,grid)
    db,u,receipts = [],[],{}
    for a,b in ranges(job['n']):
        block = root/name/str(a)
        m = load(block/'done.json')
        assert (m['plan'],m['key'],m['start'],m['end'])==(PIN,name,a,b)
        with np.load(checked(block/'rx.npz',m['sha'])) as z:
            data = dict(z)
        assert validate(data,b-a)==m['counts'] and all(tiny(v['real'],v['imag']) for v in m['records'])
        db.append(data['clean'])
        u.append(data['uncertain'])
        receipts[str(a)] = digest(block/'done.json')
    db,u = map(np.concatenate,(db,u))
    assert len(rx)==len(db)==len(u) and np.isfinite(db).all()
    info = grid[k]
    g,f,mesh = scene(info)
    prior = old(k)
    assert mesh==job['mesh']==prior['mesh']
    ground = np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
    with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
        p,e = z['p'],z['edges']
    y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    finder = evaluator(f,y,tol,p,e,rx,db,u,checked(PRE/'base01/segments.so',SEGMENTS),floor_xyz=ground)
    src = [t for t in g['tasks'] if t['floor']==fid]
    rows = {str(t):v for t,v in tasks(f,y,tol,p,e,src,finder)}
    check_pair(prior['rows'],rows)
    sha = archive(out/(name+'.npz'),clean=db,uncertain=u,xyz=rx)
    measures = stats(rows)
    path = out/(name+'.json')
    write(path,dict(job=job,plan=PIN,blocks=receipts,signal=sha,graph=prior['graph'],
                    uncertain=int(u.sum()),coverage=float((db>=-67).mean()),stats=measures,rows=rows))
    print(name,len(rows),measures['changed'],measures['unknown'],measures['over'],flush=True)
    return digest(path)


def run(root,out):
    plan = load(checked(root/'plan.json',PIN))
    assert plan['driver']==digest(Path(pilot.__file__)) and plan['step']==.05
    out.mkdir()
    write(out/'protocol.json',dict(commit=commit(),code=digest(Path(__file__)),plan=PIN))
    waiting = {j['key']:j for j in plan['jobs']}
    jobs,files = {},{}
    with ProcessPoolExecutor(6) as pool:
        while waiting or jobs:
            for name,job in list(waiting.items()):
                folder = root/name
                if any(folder.glob('*/failure.json')):
                    raise RuntimeError('failed radio '+name)
                if all((folder/str(a)/'done.json').is_file() for a,b in ranges(job['n'])):
                    jobs[name] = pool.submit(solve,root,out,waiting.pop(name))
            for name,future in list(jobs.items()):
                if future.done():
                    files[name] = jobs.pop(name).result()
            if waiting or jobs:
                time.sleep(10)
    assert len(files)==33
    selected = {}
    for k in sorted({j['floor'] for j in plan['jobs']}):
        values = [load(checked(out/f'{k}.{j}.json',files[f'{k}.{j}']))['stats'] for j in range(3)]
        selected[k] = select(values)
    write(out/'manifest.json',dict(protocol=digest(out/'protocol.json'),files=files,selected=selected))
    print('done',digest(out/'manifest.json'),flush=True)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
