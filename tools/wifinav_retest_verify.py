"""Cross-check frozen scores from whole good stretches, without the search state."""
from collections import Counter
from pathlib import Path
import sys

import numpy as np
from scipy.spatial.distance import pdist

from wifinav_grid2 import load, checked, digest, commit, write
from wifinav_spatial import VAL, PIN, pieces
from wifinav_retest_radio import OLD, inputs, read
from wifinav_retest_assess import PINS
from wifinav_v2_routes import Field


def reset(points):
    # Entire good run. Diameter and all pairwise turns are checked separately.
    eps=.05-1.e-10
    if np.linalg.norm(points[-1]-points[0])>=eps or pdist(points).max()>=eps:
        return True
    steps=np.diff(points,axis=0)
    lengths=np.linalg.norm(steps,axis=1)
    valid=lengths>1.e-10
    lengths=lengths[valid]
    unit=steps[valid]/lengths[:,None]
    conflict=unit@unit.T < np.cos(np.deg2rad(90.01))
    for i in range(len(unit)):
        j=i+np.searchsorted(lengths[i:].cumsum(),eps)
        if j<len(unit) and not conflict[i:j+1,i:j+1].any():
            return True
    return False


def longest(p,d,bad):
    if not bad.any():
        return 0.
    bounds=np.flatnonzero(np.diff(np.r_[False,bad,False])).reshape(-1,2)
    total=np.r_[0.,d.cumsum()]
    first=prior=bounds[0,0]
    best=0.
    for start,end in bounds:
        if total[start]-total[prior]>=.05-1.e-10 and reset(p[prior:start+1]):
            first=start
        best=max(best,total[end]-total[first])
        prior=end
    return float(best)


def limits(p,d,v):
    lo=longest(p,d,v < -75)
    hi=longest(p,d,~(v >= -75)) if np.isnan(v).any() else lo
    return lo,hi


def val(root):
    folder=root/'routes01'
    audit=load(checked(folder/'summary.json','20b8ea200cfc4e52856811065dc3f6856cb6ce8f10c7cd63a5a44c568b44b022'))
    m=load(checked(VAL/'manifest.json',PIN))
    uid=set()
    stats=Counter()
    for k,sha in audit['files'].items():
        path=VAL/'fields'/(k+'.npz')
        f=Field(path,dict(sha256=m['files'][k]['sha']))
        with np.load(path) as z:
            masked=np.where(z['uncertain'],np.nan,f.db)
        src=VAL/'navigation_cuda01'/k
        old=load(checked(Path(str(src)+'.json'),load(Path(str(src)+'.done'))['sha']))['rows']
        rows=load(checked(folder/(k+'.json'),sha))
        assert len(rows)==len(old)
        for r,o in zip(rows,old):
            assert r['row']==o['row'] and k==r['key']
            uid.add((k.split('.')[0],r['row']))
            chosen=r.get('solution',o)
            assert o['route'][::len(o['route'])-1]==chosen['route'][::len(chosen['route'])-1]
            assert all(o[t]==chosen[t] for t in ('reference_m','category'))
            assert len(chosen['path'])==len(set(chosen['path']))==len(chosen['route'])
            for name,line,ref in [('original',o,r['same']),('combined',chosen,
                    chosen['replay'] if 'solution' in r else r['unchanged'])]:
                p,ix,d=pieces(np.array(line['route']),f.tree)
                lo,hi=limits(p,d,masked[ix])
                assert abs(lo-ref['low'])<1e-7 and abs(hi-ref['high'])<1e-7
                verdict='pass' if hi<=2+1e-9 else 'fail' if lo>2+1e-9 else 'unknown'
                assert verdict==ref['verdict']
                stats[name+'_'+verdict]+=1
            stats['repairs']+=int('solution' in r)
    assert len(uid)==1000 and stats['repairs']==48 and stats['combined_pass']==963
    return dict(stats)


def classify(z,groups,v):
    def read_line(j):
        a,b=z['offset'][j:j+2]
        return limits(z['pts'][a+j:b+j+1],z['length'][a:b],v[z['ids'][a:b]])
    counts=Counter()
    for group in groups:
        paths=[read_line(e['line']) for e in group]
        if min(hi for lo,hi in paths)<=2+1e-9:
            counts['pass']+=1
        elif min(lo for lo,hi in paths)>2+1e-9:
            counts['over']+=1
        else:
            counts['unknown']+=1
        lo,hi=paths[0]
        around=[t for t,e in zip(paths[1:],group[1:]) if e['islands']]
        if lo>2.05 and any(t[1]<=1.95 for t in paths[1:]):
            counts['gain']+=1
        if lo>2.05 and any(t[1]<=1.95 for t in around):
            counts['change']+=1
        elif hi>2.05 and any(t[0]<=1.95 for t in around):
            counts['possible']+=1
    counts['n']=len(groups)
    return counts


def train(root,scope,folder,*,plan_pin=None):
    pin=plan_pin or PINS[scope]
    audit=load(folder/'summary.json')
    plan=load(checked(root/scope/'plan.json',pin))
    choices=load(checked(folder/'choices.json',audit['choices']))
    total=Counter()
    sides={'a':Counter(),'b':Counter()}
    for i,job in enumerate(plan['jobs']):
        k=job['key']
        info,z=inputs(OLD,k) if scope=='known' else read(root/'geo',k)
        path=root/scope/str(i)
        if not (path/'done.json').exists():
            path=root/(scope+'_retry')/str(i)
        meta=load(checked(path/'done.json',audit['files'][str(i)]))
        assert meta['plan']==pin
        v=np.full(len(z['rx']),np.nan)
        with np.load(checked(path/'signals.npz',meta['sha'])) as data:
            x=data['clean'].copy()
            assert np.isfinite(x[~data['mask']]).all()
            total['missing_after']+=int(np.isnan(x).sum())
            x[data['mask']]=np.nan
            v[data['used']]=x
        stats=classify(z,info['probes'],v)
        total['pairs']+=stats['n']
        ref=choices[k]['after'][str(job['j'])]
        for t in ('n','change','over','unknown','gain'):
            assert stats[t]==ref[t],(k,job['j'],t)
        r=audit['results'][k]
        for name,j in [('a',0),('b',r['j'])]:
            if j==job['j']:
                stats=classify(z,[t['lines'] for t in info['rows']],v)
                for t in ('n','change','over','unknown','gain'):
                    assert stats[t]==r[name][t]
                sides[name].update(stats)
    for side in sides.values():
        assert side['n']==sum(r['a']['n'] for r in audit['results'].values())
    if audit['gate']:
        assert audit['gate']['pending']==sum(s['possible'] for s in sides.values())
    return dict(summary=digest(folder/'summary.json'),checks=total,sides=sides)


if __name__=='__main__':
    root=Path(sys.argv[1])
    out=root/sys.argv[2]
    assert __debug__ and not out.exists()
    report=dict(commit=commit(),routes=val(root),known=train(root,'known',root/'known_scores'),
                fresh=train(root,'fresh',root/sys.argv[3]))
    write(out,report)
    print(report)
