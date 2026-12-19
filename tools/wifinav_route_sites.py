"""Controlled, task-conditioned site pilot. No changes to released episodes or layouts."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np

from wifinav_grid2 import checked, load, write, digest, commit
from wifinav_position import sources, BASE, scene, evaluator, tasks
from wifinav_swap_compare import PRE, ORIGINAL, SEGMENTS, SPEC, old, check_pair
from wifinav_swap_random_audit import REVIEW, PILOT
from wifinav_retest_radio import read

SEED = 'task-stop-clusters-v1'
PANELS = ('design', 'holdout')


def split(key, rows):
    # Cluster identical reference stops before any radio information is read.
    groups = {}
    for i, r in rows.items():
        stop = tuple(round(float(x), 3) for x in r['native'][-1])
        groups.setdefault(stop, []).append(i)
    if len(groups) < 2:
        raise ValueError('need at least two stop clusters')
    fixed = sorted(groups, key=lambda x: sha256(repr((SEED,key,x)).encode()).digest())
    held = {i for g in fixed[:max(1,round(len(fixed)/3))] for i in groups[g]}
    return {i: ('holdout' if i in held else 'design') for i in rows}


def stats(rows):
    r = list(rows)
    ok = [x for x in r if x['alt'] is not None]
    return dict(n=len(r), over=sum(x['kind']=='over' for x in r),
                unknown=sum(x['kind']=='unknown' for x in r),
                proved=len(ok), near=sum(x['base']['verdict']=='pass' for x in r),
                rescued=sum(x['base']['verdict']=='fail' for x in ok),
                saved=sum(x['base']['exposed']-x['alt']['exposed']>=.5 for x in ok),
                benefit=sum(x['base']['verdict']=='fail' or
                            x['base']['exposed']-x['alt']['exposed']>=.5 for x in ok),
                extra=sum(x['alt']['length']-x['base']['length'] for x in ok),
                weak=sum(x['alt']['exposed'] for x in ok),
                strict=sum(x['obvious'] for x in ok))


def select(values):
    a = values[0]
    if any(b['n']!=a['n'] for b in values):
        raise ValueError('different task sets')
    choices = [i for i,b in enumerate(values) if b['over']<=a['over'] and
               b['unknown']<=a['unknown'] and b['benefit']>a['benefit']]
    return min(choices,key=lambda i:(-values[i]['benefit'], -values[i]['rescued'],
               values[i]['weak'], values[i]['extra'],i),default=0)


def meta(root):
    pilot = load(checked(root/'screen01/fresh/plan.json',PILOT))
    checked(root/'screen01/geo/manifest.json',pilot['geo'])
    review = load(checked(root/'review01/manifest.json',REVIEW))
    assert review['pilot']==PILOT and len(review['files'])==11
    return pilot,review


def execute(args):
    root, dest, k, j = args
    pilot,review = meta(root)
    prev = load(checked(root/'review01'/(k+'.json'),review['files'][k]))
    info = sources()[0][k]
    prior = old(k)
    groups = split(k,prior['rows'])
    g,f,mesh = scene(info)
    assert mesh==prior['mesh']
    xyz = np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
    with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
        p,e = z['p'],z['edges']
    site = pilot['review'][k]['points'][j]
    (i,job), = [(i,a) for i,a in enumerate(pilot['jobs']) if a['key']==k and a['j']==j]
    assert not site['failed'] and job['site']==dict(index=site['rank']-1,xyz=site['xyz'])
    loc = root/'screen01/fresh'/str(i)
    rec = load(checked(loc/'done.json',prev['records'][j]['receipt']))
    assert rec['plan']==PILOT and rec['site']==job['site'] and rec['job']==i
    rx = read(root/'screen01/geo',k)[1]['rx']
    with np.load(checked(loc/'signals.npz',rec['sha'])) as z:
        assert np.array_equal(z['used'],np.arange(len(rx)))
        db,u = z['clean'],z['mask']
    assert np.isfinite(db).all() and len(rx)==len(db)==len(u)
    fid = k.split('.')[1]
    y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    solve = evaluator(f,y,tol,p,e,rx,db,u,checked(PRE/'base01/segments.so',SEGMENTS),floor_xyz=xyz)
    src = [t for t in g['tasks'] if t['floor']==fid]
    rows = {str(t):v for t,v in tasks(f,y,tol,p,e,src,solve)}
    check_pair(prior['rows'],rows)
    path = dest/f'{k}.{j}.json'
    write(path,dict(key=k,j=j,site=site,groups=groups,signal=rec['sha'],graph=prior['graph'],rows=rows))
    print('verified',k,j,len(rows),flush=True)
    return path.name,digest(path)


def run(root, dest):
    pilot,review = meta(root)
    dest.mkdir()
    keys = sorted(review['files'])
    assert all(len(pilot['review'][k]['points'])==4 for k in keys)
    write(dest/'protocol.json',dict(commit=commit(), code=digest(Path(__file__)), radio=PILOT,
          previous=REVIEW, original=ORIGINAL, spec=SPEC, radio_m=.10, seed=SEED,
          scope='task-conditioned diagnostic only',floors={k:split(k,old(k)['rows']) for k in keys}))
    jobs = [(root,dest,k,j) for k in sorted(keys,key=lambda x:-sources()[0][x]['n']) for j in range(4)]
    with ProcessPoolExecutor(16) as pool:
        files = dict(pool.map(execute,jobs))
    assert len(files)==44
    write(dest/'manifest.json',dict(protocol=digest(dest/'protocol.json'),files=files))
    freeze(dest)


def records(dest):
    m = load(dest/'manifest.json')
    spec = load(checked(dest/'protocol.json',m['protocol']))
    assert spec['code']==digest(Path(__file__)) and spec['radio']==PILOT
    for k,groups in spec['floors'].items():
        layouts = []
        for j in range(4):
            name = f'{k}.{j}.json'
            item = load(checked(dest/name,m['files'][name]))
            assert item['groups']==groups and item['key']==k and item['j']==j
            assert set(item['rows'])==set(groups)
            layouts.append(item)
        yield k,groups,layouts


def freeze(dest):
    result = {}
    for k,groups,layouts in records(dest):
        design = [stats(a['rows'][i] for i,v in groups.items() if v=='design') for a in layouts]
        result[k] = dict(choice=select(design),design=design)
    assert not (dest/'freeze.json').exists()
    write(dest/'freeze.json',dict(manifest=digest(dest/'manifest.json'),floors=result))
    print('frozen',digest(dest/'freeze.json'))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
