"""Fixed Train pilot diagnostics. Revisit only originally unknown cells on scoring-sensitive paths and at STOP."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from collections import defaultdict
import multiprocessing
from pathlib import Path
import numpy as np

from wifinav_v2_train import save, load, digest, commit
from wifinav_v2_unknown import PILOT, PILOT_SHA
from wifinav_v2_rebuild import isolate_receivers, CAP
from wifinav_v2_routes import Field, samples, STEPS

TRIALS = {'repeat':(6,50000), 'more_rays':(6,200000), 'more_interactions':(9,50000)}


def collect():
    p=PILOT/'audit_fix6_04'
    assert digest(p/'manifest.json')==PILOT_SHA
    m=load(p/'manifest.json')
    wire=PILOT/m['radio_dir']
    tasks=load(p/'review.json')['tasks']
    cells=defaultdict(set)
    stops,paths=[],[]
    for rec in m['scenes']:
        s=rec['scene']
        rs=load(PILOT/m['routes_dir']/f'{s}.routes.json')
        for f,meta in load(wire/f'{s}.radio.json')['floors'].items():
            field=Field(wire/f'{s}.{f}.npz',meta)
            for t in tasks:
                if (t['scene'],t['floor'])!=(s,f):
                    continue
                r=t['radio']
                if r['endpoints'][1] is not None and not r['known_longest']<=2<r['longest']:
                    continue
                task=rs['tasks'][str(t['row'])]
                pts=np.array(rs['floors'][f]['points']+task['local'])[task['solutions'][0]['path']]
                if r['endpoints'][1] is None:
                    idx=int(field.tree.query(pts[-1,[0,2]])[1])
                    assert np.isnan(field.db[idx])
                    cells[s,f].add(idx)
                    stops.append((s,f,idx))
                if r['known_longest']<=2<r['longest']:
                    mid,d,_,n=samples(pts,[(i,i+1) for i in range(len(pts)-1)],STEPS[0])
                    indices=field.tree.query(mid[:,[0,2]])[1]
                    keys=[(s,f,int(i)) for i in indices]
                    values=field.db[indices]
                    cells[s,f].update(map(int,indices[np.isnan(values)]))
                    paths.append((s,t['row'],keys,values,np.repeat(d,n)))
    assert len(stops)==75 and len(paths)==56
    return cells,stops,paths,wire


def trial(job):
    from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH
    folder,wire,s,f,ids=job
    folder.mkdir()
    g=load(wire/f'{s}.geometry.json')
    with np.load(wire/f'{s}.{f}.npz') as src:
        xyz=src['xyz'][ids]
        assert np.isnan(src['clean'][ids]).all()
    world,structure=make_scene(g,folder)
    ant=np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    row=dict(case=f'probe/{s}/{f}',floor=f)
    calls=[]
    def run(pts,depth,rays):
        count=[]
        _,_,ev=simulate(world,structure,g,row,pts,np.broadcast_to(ant,(len(pts),4,2)),
             max_interactions=depth,deterministic=True,consolidate_rays=True,
             ray_samples=rays,path_limit=CAP,candidate_counts=count)
        calls.append([depth,rays,len(pts),count[0]])
        if count[0]>=CAP:
            assert len(pts)>1, calls[-1]
            h=len(pts)//2
            return run(pts[:h],depth,rays)+run(pts[h:],depth,rays)
        assert len(ev)==len(pts)
        return [r['clean_dbm'] for r in ev]
    data={k:[v for i in range(0,len(ids),16) for v in run(xyz[i:i+16],*opts)] for k,opts in TRIALS.items()}
    save(folder/'result.json',dict(scene=s,floor=f,ids=ids,calls=calls,values=data))
    return {(s,f,i):dict(zip(data,row)) for i,row in zip(ids,zip(*data.values()))}


def longest(mask,d):
    segments=np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2)
    return max([float(d[a:b].sum()) for a,b in segments] or [0.])


def summarize(out,cells,stops,paths,data):
    assert set(data)=={(s,f,i) for (s,f),ids in cells.items() for i in ids}
    report=dict(manifest=PILOT_SHA,script=digest(Path(__file__)),dependencies=commit(),
                samples=len(data),floors=len(cells),fixed_routes=len(paths),missing_stop=len(stops),trials={})
    for name,opts in TRIALS.items():
        values=np.array([r[name] for r in data.values()],float)
        stop=np.array([data[k][name] for k in stops],float)
        results=[]
        for scene,row,keys,raw,d in paths:
            db=np.array([data[k][name] if np.isnan(v) else v for k,v in zip(keys,raw)],float)
            low=longest(db<-75,d)
            high=longest((db<-75)|np.isnan(db),d)
            results.append(dict(scene=scene,row=row,lower=low,upper=high))
        report['trials'][name]=dict(settings=opts,found=int(np.isfinite(values).sum()),
                 still_severe=int((values<-75).sum()),received=int((values>=-84).sum()),
                 stops_found=int(np.isfinite(stop).sum()),stops_received=int((stop>=-84).sum()),
                 resolved_over=sum(r['lower']>2 for r in results),resolved_pass=sum(r['upper']<=2 for r in results),
                 uncertain=sum(r['lower']<=2<r['upper'] for r in results))
        save(out/(name+'.json'),results)
    save(out/'summary.json',report)
    print(report)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--workers',type=int,default=10)
    a=p.parse_args()
    if not __debug__:
        raise RuntimeError('Checks required')
    a.out.mkdir()
    cells,stops,paths,wire=collect()
    jobs=[(a.out/f'{s}.{f}.{i}',wire,s,f,sorted(ids)[i:i+64])
          for (s,f),ids in cells.items() for i in range(0,len(ids),64)]
    data={}
    print(len(jobs),len(cells),sum(map(len,cells.values())),flush=True)
    with ProcessPoolExecutor(a.workers,initializer=isolate_receivers,mp_context=multiprocessing.get_context('spawn')) as pool:
        for block in pool.map(trial,sorted(jobs,key=lambda j:-len(j[-1]))):
            data.update(block)
            print(len(data),flush=True)
    summarize(a.out,cells,stops,paths,data)
