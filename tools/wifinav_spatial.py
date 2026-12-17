"""Reference-route acceptance. Never let pacing in a good cell reset a weak run."""
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VAL = ROOT/'runtime/diagnostics/wifinav_grid2_20261215/run01/val'
PIN = 'e8386e64d01e7a6c318981cba8d8df5d1096ef7f58a056fa375e1781cd7e51b9'
FOCUS = 'HY1NcmCgn3n.L1'
IDX = [285529,166411]


def peak(points, weak, lengths, reset=.05):
    """Good stretches require horizontal diameter >= reset. Count pending gaps only on relapse."""
    if len(points)!=len(weak)+1 or len(weak)!=len(lengths) or not len(weak):
        raise ValueError('incomplete path')
    if not np.isfinite(points).all() or not np.isfinite(lengths).all() or np.min(lengths)<0:
        raise ValueError('invalid path')
    best = since = pending = 0.
    good = []
    for i, (bad,d) in enumerate(zip(weak,lengths)):
        if d<=0:
            continue
        if bad:
            since += pending+d
            best = max(best,since)
            pending = 0.
            good.clear()
        elif since:
            if not good:
                good.append(points[i])
            p = points[i+1]
            if any(math.dist(p,q)>=reset-1.e-10 for q in good):
                since = pending = 0.
                good.clear()
            else:
                pending += d
                good.append(p)
    return float(best)


def pieces(p, tree):
    from wifinav_chords import cpu_cells
    edges = [(i,i+1) for i in range(len(p)-1)]
    cuts = cpu_cells(p,edges,tree,np.arange(len(tree.data)))
    points = [p[0,::2]]
    ids, length = [], []
    for i,j in edges:
        dist = math.dist(p[i],p[j])
        pos = 0.
        for idx,d in cuts[i,j]:
            if d<=0:
                continue
            pos += d
            ids.append(int(idx))
            length.append(d)
            points.append((p[i]+(p[j]-p[i])*(pos/dist))[::2])
        assert abs(dist-pos)<1.e-8
    return np.array(points), np.array(ids), np.array(length)


def score(parts, db, uncertain):
    pts,ids,d = parts
    bad = db[ids]<-75
    mask = uncertain[ids]
    assert np.isfinite(db[ids]).all()
    middle = peak(pts,bad,d)
    lo,hi = (peak(pts,bad&~mask,d),peak(pts,bad|mask,d)) if mask.any() else (middle,middle)
    assert lo<=middle+1e-8 and middle<=hi+1e-8
    return dict(peak=middle,low=lo,high=hi,exposed=float(d[bad].sum()),length=float(d.sum()),
                verdict='pass' if hi<=2+1e-9 else 'fail' if lo>2+1e-9 else 'unknown')


def audit_floor(job):
    from wifinav_val2_review import erase_loops
    from wifinav_v2_routes import Field
    from wifinav_grid2 import checked, load
    from wifinav_continuous import guarded_peak
    key, sha, radio = job
    doc = load(checked(VAL/'navigation_cuda01'/(key+'.json'),sha))
    file = VAL/'fields'/(key+'.npz')
    f = Field(file,dict(sha256=radio['sha']))
    with np.load(file) as z:
        u = z['uncertain']
    result = []
    for r in doc['rows']:
        line = r['route']
        p = pieces(np.asarray(line),f.tree)
        original = guarded_peak(zip(f.db[p[1]],p[2]),.05)
        assert abs(original-r['peaks'][2])<1e-8
        actual = score(p,f.db,u)
        simple = erase_loops(r['path'],line)
        clean = score(pieces(np.asarray(simple),f.tree),f.db,u) if simple!=line else actual
        assert simple[0]==line[0] and simple[-1]==line[-1]
        result.append(dict(key=key,row=r['row'],old=original,actual=actual,reference=clean,
                           loops=len(line)-len(simple),route=simple if simple!=line else None))
    return result


def audit(out):
    from concurrent.futures import ProcessPoolExecutor
    from collections import Counter
    from wifinav_val2_review import HALTED_FILES, HALTED_SUMMARY
    from wifinav_grid2 import checked, load, commit, write, digest
    out.mkdir(parents=True)
    dest = VAL/'navigation_cuda01'
    checked(dest/'summary.json',HALTED_SUMMARY)
    files = {p.stem:load(p)['sha'] for p in dest.glob('*.done')}
    assert hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==HALTED_FILES
    m = load(checked(VAL/'manifest.json',PIN))
    assert set(m['files'])==set(files)
    with ProcessPoolExecutor(10) as pool:
        rows = sum(pool.map(audit_floor,[(k,files[k],m['files'][k]) for k in sorted(files)]),[])
    assert len(rows)==len({(r['key'],r['row']) for r in rows})==1000
    write(out/'rows.json',rows)
    summary = dict(commit=commit(),signal=PIN,source=HALTED_FILES,rows=digest(out/'rows.json'),
                   old=int(sum(r['old']<=2 for r in rows)),loops=sum(bool(r['loops']) for r in rows))
    for k in ('actual','reference'):
        summary[k] = dict(Counter(r[k]['verdict'] for r in rows))
        summary[k+'_changes'] = dict(Counter(r[k]['verdict'] for r in rows if r['old']<=2))
    write(out/'summary.json',summary)
    print(summary)
    for r in rows:
        if r['key']==FOCUS and r['row'] in (15,17):
            print({k:v for k,v in r.items() if k!='route'})


def ray(out):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_grid2 import checked, load, write, commit
    from wifinav_ray_convergence import collect, GROUPS, EXTRA, evaluate, initialize
    from wifinav_ray_refine import EXTRA as refill
    from tempfile import TemporaryDirectory
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    out.mkdir(parents=True)
    m = load(checked(VAL/'manifest.json',PIN))
    rec = load(checked(VAL/'grid.json',m['grid']))['floors'][FOCUS]
    g = load(checked(ROOT/rec['geometry'],rec['sha']))
    with np.load(checked(VAL/'fields'/(FOCUS+'.npz'),m['files'][FOCUS]['sha'])) as z:
        xyz = z['xyz'][IDX]
        old = np.array([z['powers'][np.flatnonzero(z['hard']==k)[0]] for k in IDX])
        assert z['uncertain'][IDX].all()
    base = [group+tuple((k*1000,20,2) for k in extra)+more
            for group,extra,more in zip(GROUPS,EXTRA,refill)]
    # Two new disjoint panels, each with equal total ray counts.
    add = [tuple((3000000+sign*k,20,2) for k in range(start,1000000,62500)
                 for sign in (-1,1)) for start in (15625,46875)]
    specs = [(0,32,16),*sum(base,()),*sum(add,())]
    assert len(set(s[0] for s in specs))==len(specs)
    log,rows = [],[]
    with TemporaryDirectory(dir=out) as tmp:
        world,_ = make_scene(g,Path(tmp))
        runs = [collect(world,g,'L1',xyz,s,log) for s in specs]
        for i,paths in enumerate(zip(*runs)):
            straight = paths[0]
            assert len(straight)==1 and not straight[0][6]
            a,b = paths[1:18],paths[18:35]
            c,d = paths[35:67],paths[67:]
            assert len(c)==len(d)==32
            row = dict(idx=IDX[i],xyz=xyz[i].tolist(),saved=old[i].tolist(),
                       replay=evaluate(straight,a,b),fresh=evaluate(straight,c,d),
                       pooled=evaluate(straight,a+c,b+d))
            row['max_delta']=float(np.max(abs(np.array(row['replay'][0])-old[i])))
            rows.append(row)
            print(row)
        assert len(rows)==2
        write(out/'paths.json',json.loads(json.dumps(runs,default=lambda x:[x.real,x.imag])))
    write(out/'recheck.json',dict(commit=commit(),source=PIN,seed=86,specs=specs,rows=rows,log=log))


def confirm(out, i):
    """One fixed-budget confirmation on two new disjoint groups, no stopping on signal."""
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_grid2 import checked, load, write, commit, digest
    from wifinav_ray_convergence import collect, evaluate, initialize
    from wifinav_ray_refine import decode
    from tempfile import TemporaryDirectory
    initialize()
    from audit_objectnav_ap_receiver import make_scene
    out.mkdir(parents=True)
    m = load(checked(VAL/'manifest.json',PIN))
    rec = load(checked(VAL/'grid.json',m['grid']))['floors'][FOCUS]
    g = load(checked(ROOT/rec['geometry'],rec['sha']))
    with np.load(checked(VAL/'fields'/(FOCUS+'.npz'),m['files'][FOCUS]['sha'])) as z:
        xyz = z['xyz'][IDX[i:i+1]]
    prior = out.parent/'ray01'
    first = load(prior/'recheck.json')
    assert first['source']==PIN and first['rows'][i]['xyz']==xyz[0].tolist()
    groups = [tuple((3000000+sign*k,20,1) for k in range(start,1000000,31250)
                    for sign in (-1,1)) for start in (7813,23437)]
    specs = sum(groups,())
    assert len(specs)==128 and len({s[0] for s in [*specs,*first['specs']]})==227
    log = []
    with TemporaryDirectory(dir=out) as tmp:
        world,_ = make_scene(g,Path(tmp))
        raw = [collect(world,g,'L1',xyz,s,log)[0] for s in specs]
    base = decode(json.dumps([r[i] for r in load(prior/'paths.json')]))
    a,b = raw[:64],raw[64:]
    all_a = base[1:18]+base[35:67]+a
    all_b = base[18:35]+base[67:]+b
    row = dict(idx=IDX[i],fresh=evaluate(base[0],a,b),pooled=evaluate(base[0],all_a,all_b),
               strong=[sum(any(abs(r[3])>10**((-75-15)/20) for r in run) for run in group)
                       for group in (a,b)])
    write(out/'paths.json',json.loads(json.dumps(raw,default=lambda x:[x.real,x.imag])))
    write(out/'recheck.json',dict(commit=commit(),source=PIN,prior=digest(prior/'paths.json'),
                                  seed=86,specs=specs,row=row,log=log))
    print(row)


if __name__=='__main__':
    if sys.argv[1]=='confirm':
        confirm(Path(sys.argv[2]),int(sys.argv[3]))
    else:
        {'audit':audit,'ray':ray}[sys.argv[1]](Path(sys.argv[2]))
