"""Can a recovered Train case pass without leaving the near route's 50 cm band?"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree
from wifinav_link import (SRC, RADIO, load, checked, digest, collect, inputs, grid_at,
                           attach, Engine, nav, traversable, weights, solve, matrix, simple,
                           evidence, EPS, write, commit)
from wifinav_detour import sample

PIN = '1cbdfe1e5295ad10c2f29cc40fb8673db2aacdcc1ff9f4d073c8fd0a03d2d82f'


def run(args):
    from wifinav_v2_routes import legal
    root, key, j, rows = args
    info,g,fid,_ = inputs(key)
    finder,y,tol = nav(info,g,fid)
    src = {str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
    engine = Engine(root/'segments.so',False)
    z = grid_at(key)
    tree = cKDTree(z['xyz'][:,::2])
    db,u,_ = collect(root.parent/'radio01',j,z)
    out = {}
    for i,r in rows.items():
        # Every point on either line lies within 1 cm of a sample. A witness
        # under .49 m suffices. For nonexistence, relax to .51 m at vertices.
        near = np.asarray(r['base']['points'])
        kd = cKDTree(sample(near)[0])
        def upper(q):
            return float(kd.query(sample(q)[0])[0].max()+.01)
        if upper(np.asarray(r['alt']['points'])) <= .5:
            out[i]=dict(kind='inside',via='blue')
            continue
        p,e,geo=attach(z['p'],z['ij'],src[i])
        e=np.vstack((z['ij'],traversable(finder,p,e[len(z['ij']):])))
        d=kd.query(np.nan_to_num(p[:,::2]),distance_upper_bound=.52)[0]
        def valid(a,b):
            return legal(finder,p[a],p[b],y,tol)
        out[i]=dict(kind='uncertain')
        for width,worst in [(.51,False),(.46,True)]:
            edges=e[(d[e]<=width+1.e-9).all(axis=1)]
            v=np.where(u,-85. if worst else -75.,db)
            cost=weights(engine,p,edges,tree,v)
            try:
                ans=solve(p,matrix(edges,cost,len(p)),geo[0],geo[-1],valid,(tree,v,2.,engine))
            except RuntimeError as exc:
                if 'budget exhausted' not in str(exc):
                    raise
                continue
            if ans is None:
                if not worst:
                    out[i]=dict(kind='outside')
                    break
                continue
            q=p[ans[0],::2]
            val=evidence(p,ans[0],tree,db,u)
            if val['high']<=2.+EPS and upper(q)<=.5 and simple(q):
                out[i]=dict(kind='inside',via='witness',length=val['length'],peak=val['high'],
                            bound=upper(q),points=q.tolist())
                break
        print(key,i,out[i]['kind'],flush=True)
    return j,out


def main(root):
    doc=load(checked(root/'review.json',PIN))
    checked(root.parent/'radio01/plan.json',RADIO)
    jobs=[]
    for key,f in doc['floors'].items():
        for arm in f['arms'].values():
            rows={i:r for i,r in arm['rows'].items() if r['alt'] and r['base']['verdict']=='fail'}
            if rows:
                jobs.append((root,key,arm['j'],rows))
    with ProcessPoolExecutor(8) as pool:
        cases=dict(pool.map(run,jobs))
    path=root.parent/'corridor.json'
    assert not path.exists()
    write(path,dict(review=PIN,commit=commit(),cases=cases))
    print(digest(path))


if __name__=='__main__':
    main(Path(sys.argv[1]))
