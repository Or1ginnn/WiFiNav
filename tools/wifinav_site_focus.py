"""Previously examined Train floor only. Audit ambiguous stretches; no site changes."""
from collections import Counter
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import numpy as np

from wifinav_site import OLD, PREV, part
from wifinav_retest_radio import read, direct_rows
from wifinav_retest_assess import data
from wifinav_grid2 import ROOT, load, checked, write, archive, commit, digest
from wifinav_recovery import score
from wifinav_train_check import metrics
from wifinav_retest_verify import classify

SPECS=((1200000,20,4),(1600000,20,4))


def focus(groups,z,db,mask,n=128):
    """Priority by number of undecided OD pairs touching a cell; then grid ID."""
    before,rows=metrics(groups,z,db,mask,scorer=score)
    counts=Counter()
    for g,r in zip(groups,rows):
        if r['status']!='unknown':
            continue
        affected=set()
        for e in g:
            ix=part(z,e)[2]
            affected.update(ix[mask[ix]].tolist())
        counts.update(affected)
    ids=sorted(counts,key=lambda x:(-counts[x],x))[:n]
    return before,ids,[counts[i] for i in ids]


def run(dest,j):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    import wifinav_ray_convergence as cv
    initialize()
    assert j in (24,27)
    dest.mkdir()
    q=load(checked(OLD/'fresh_scores02/summary.json',PREV))
    job=load(checked(OLD/'fresh/plan.json',q['plan']))['jobs'][j]
    k=job['key']
    assert k=='mt9H8KcxRKD.L1' and job['j']==j-24
    info,z=read(OLD/'geo',k)
    g=load(checked(ROOT/info['geometry'],info['sha']))
    fid=k.split('.')[1]
    g['floors'][fid]['candidates']=[job['site']]
    files={}
    (v,u),_,_=data(OLD,'fresh',j,z,files)
    assert files[j]==q['files'][str(j)]
    before,ix,frequency=focus(info['probes'],z,v,u)
    assert len(ix)==128 and u[ix].all()
    power=np.full((len(ix),3),np.nan)
    counts=np.full_like(power,-1,dtype=int)
    log=[]
    evidence=[]
    with TemporaryDirectory(dir=dest) as tmp:
        world,structure=make_scene(g,Path(tmp))
        for first in range(0,len(ix),64):
            pts=z['rx'][ix[first:first+64]]
            rows=direct_rows(cv.collect,world,g,fid,pts,log,evidence)
            a,b=[cv.collect(world,g,fid,pts,s,log) for s in SPECS]
            assert len(a)==len(b)==len(rows)==len(pts)
            for i,(x,y,h) in enumerate(zip(a,b,rows),first):
                if h:
                    assert len(h)==1 and not h[0][6]
                    power[i],counts[i]=cv.evaluate(h,[x],[y])
    spread,flip,seen=cv.diagnose(power,counts)
    resolved=seen & ~flip & (spread<=3)
    ids=np.array(ix)[resolved]
    v[ids]=power[resolved,2]
    u[ids]=False
    after,_=metrics(info['probes'],z,v,u,scorer=score)
    check=classify(z,info['probes'],np.where(u,np.nan,v))
    assert all(check[t]==after[t] for t in ['change','gain','over','unknown','n'])
    sha=archive(dest/'signals.npz',ix=ix,frequency=frequency,powers=power,counts=counts,resolved=resolved)
    report=dict(commit=commit(),prior=PREV,job=job,sha=sha,before=before,after=after,locations=len(ix),
                resolved=int(resolved.sum()),seed=86,extra=SPECS,unseen=int((~seen).sum()),
                spread=int((spread>3).sum()),flip=int(flip.sum()),missing=int(np.isnan(power[:,2]).sum()),
                gpu=os.environ['CUDA_VISIBLE_DEVICES'])
    write(dest/'summary.json',report)
    print(report)


if __name__=='__main__':
    run(Path(sys.argv[1]),int(sys.argv[2]))
