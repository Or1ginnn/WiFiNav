"""Recheck parity bounds near three length cutoffs with independent graph lifts."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from wifinav_potential import inputs,nav,read,SRC,attach,traversable,files,BINS
from wifinav_grid2 import checked,load,write,commit,digest

PIN='1d204baae3983f5107d80e2cda953e1e047dd0b418b30ec3c85d3f2dda2819f6'


def control(args):
    root,key=args
    summary=load(checked(root/'summary.json',PIN))
    info,g,fid,_=inputs(key)
    finder,y,tol=nav(info,g,fid)
    _,z=read(SRC,key)
    with np.load(checked(root/(key+'.npz'),summary['clean'][key]['sha'])) as data:
        ij=data['edges']
    rows=[]
    for name,h in summary['files'].items():
        if name.startswith(key+'-'):
            rec=load(checked(root/name,h))
            rows.extend(rec['rows'])
    centers=rec['centers']
    if not centers:
        assert all(r['bound'] is None for r in rows)
        return key,[]
    tasks={t['source_row']:np.array(t['native']) for t in g['tasks'] if t['floor']==fid}
    chosen=[min(rows,key=lambda v:abs(v['bound']/v['length']-b)) for b in BINS]
    checks=[]
    for r in {v['row']:v for v in chosen}.values():
        near=tasks[r['row']]
        p,e,geo=attach(z['p'],ij,near)
        e=np.vstack([ij,traversable(finder,p,e[len(ij):])])
        i,j=e.T
        n=len(p)
        w=np.linalg.norm(p[i]-p[j],axis=1)
        best=np.inf
        for cx,cy in centers:
            def hit(a,b):
                x,y=a[:,0],a[:,2]
                u,v=b[:,0],b[:,2]
                idx=np.flatnonzero((x>cx)!=(u>cx))
                cross=y[idx]+(cx-x[idx])*(v[idx]-y[idx])/(u[idx]-x[idx])>cy
                val=np.zeros(len(x),np.int32)
                val[idx[cross]]=1
                return val
            bits=hit(p[i],p[j])
            ref=int(hit(near[:-1],near[1:]).sum())%2
            mat=csr_matrix((np.tile(w,2),(np.r_[i,i+n],np.r_[j+bits*n,j+(1-bits)*n])),shape=(n*2,)*2)
            best=min(best,dijkstra(mat+mat.T,indices=geo[0])[geo[-1]+n*(1-ref)])
        assert abs(best-r['bound'])<1.e-6
        checks.append(dict(row=r['row'],bound=r['bound'],lift=best))
    return key,checks


if __name__=='__main__':
    folder=Path(sys.argv[1])
    target=folder.parent/'verified.json'
    assert not target.exists()
    with ProcessPoolExecutor(5) as pool:
        results=dict(pool.map(control,[(folder,k) for k in files(SRC)]))
    assert sum(map(len,results.values()))==18
    write(target,dict(commit=commit(),summary=PIN,checks=results))
    print(digest(target))
