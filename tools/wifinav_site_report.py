"""Export sparse map overlays on the server. Build the self-contained HTML locally."""
from pathlib import Path
import sys
import base64

import numpy as np

from wifinav_grid2 import checked, load, digest, write
from wifinav_site import part,probe_ids
from wifinav_site_audit import PLAN
from wifinav_retest_radio import read
from wifinav_retest_assess import data
from wifinav_train_check import metrics
from wifinav_recovery import score


def pack(a):
    return base64.b64encode(a.tobytes()).decode()


def floor_map(ground):
    origin=ground.min(axis=0)
    ij=np.rint((ground-origin)/.02).astype(int)
    assert np.max(abs(ground-(origin+.02*ij)))<1e-5
    grid=np.zeros(ij.max(axis=0)[::-1]+1,np.uint8)
    grid[ij[:,1],ij[:,0]]=1
    assert grid.sum()==len(ground)
    return dict(origin=origin.tolist(),shape=list(grid.shape),mask=pack(np.packbits(grid)))


def line(z,e):
    p,d,_=part(z,e)
    xy=np.rint(1000*p).astype(int)
    # Coordinates are for drawing only. Keep the geometry bends.
    steps=np.diff(xy,axis=0)
    bends=np.any(steps[1:]!=steps[:-1],axis=1)
    return xy[np.r_[True,bends,True]].tolist()


def example(z,probes,stats):
    # First known detour in map probe order. If none, show a diagnostic pair.
    def rank(j):
        r=stats[j]
        return (not r['channel'],not any(e['islands'] for e in probes[j]),
                r['status']!='unknown',len(probes[j])==1,j)
    j=min(range(len(stats)),key=rank)
    r=stats[j]
    idx=[i for i,v in enumerate(r['options'],1) if probes[j][i]['islands']]
    if not idx:
        idx=list(range(1,len(probes[j])))
    best=min(idx,key=lambda i:(r['options'][i-1]['high'],i)) if idx else None
    return dict(id=j,detour=r['channel'],lines=[probes[j][i] for i in (0,best) if i is not None])


def reasons(groups,stats):
    """Partition tested pairs with two corridors. Always distinguish uncertainty."""
    counts=dict(direct=0,margin=0,other=0,uncertain=0,detour=0)
    for g,t in zip(groups,stats):
        alt=[p for e,p in zip(g[1:],t['options']) if e['islands']]
        if not alt:
            continue
        if t['base']['high']<=2.+1.e-9:
            counts['direct']+=1
        elif t['base']['high']<=2.05:
            counts['margin']+=1
        elif min(s['low'] for s in alt)>1.95:
            counts['other']+=1
        elif t['channel']:
            counts['detour']+=1
        else:
            counts['uncertain']+=1
    return counts


def export(root,target):
    assert not target.exists()
    cross=load(root/'audit/summary.json')
    results=load(checked(root/'scores/summary.json',cross['score']))
    plan=load(checked(root/'fresh/plan.json',PLAN))
    screens=load(checked(root/'fresh/screen.json',plan['screen']))
    selected=load(checked(root/'scores/choices.json',results['choices']))
    assert results['plan']==PLAN and cross['cross']['summary']==cross['score']
    floors=[]
    for k,screen in screens.items():
        info,z=read(root/'geo',k)
        probes=info['probes']
        result=results['results'][k]
        ids=probe_ids(probes,z)
        xy=np.rint(z['rx'][ids,::2]*1000).astype('<i4')
        folder=dict(key=k,site=screen['sites'],grid=floor_map(z['ground']),result=result,
                    xy=pack(xy),options=[])
        fields={}
        examples=[]
        for i,job in enumerate(plan['jobs']):
            if job['key']!=k:
                continue
            j=job['j']
            files={}
            (v,u),_,_=data(root,'fresh',i,z,files,plan_pin=PLAN)
            assert files[i]==results['files'][str(i)]
            fields[j]=(v,u)
            report,details=metrics(probes,z,v,u,scorer=score)
            assert report==selected[k]['after'][str(j)]
            examples.append(example(z,probes,details))
            # 0 = unstable, 1 = severe, 2 = weak, 3 = normal, 4 = strong
            strength=np.where(u[ids],0,1+np.searchsorted([-75.,-67.,-55.],v[ids],side='right'))
            folder['options'].append(dict(j=j,report=report,reasons=reasons(probes,details),
                                        signal=pack(strength.astype(np.uint8))))
        for op,ex in zip(folder['options'],examples):
            paths=[]
            for e in ex['lines']:
                p,d,ix=part(z,e)
                vals=[]
                for v,u in [fields[0],fields[op['j']]]:
                    m=score((p,ix,d),v,u)
                    vals.append([m['low'],m['high']])
                paths.append(dict(points=line(z,e),length=float(d.sum()),limits=vals))
            op['pair']=dict(id=ex['id']+1,detour=ex['detour'],paths=paths)
        floors.append(folder)
    write(target,dict(floors=floors,totals=results['totals'],gate=results['gate'],counts=results['counts'],
                      hash=cross['score'],stats=cross['counter']))
    print(digest(target),target.stat().st_size)


def render(source,target):
    template=Path(__file__).with_suffix('.html').read_text(encoding='utf-8')
    assert template.count('@@DATA@@')==1 and not target.exists()
    target.write_text(template.replace('@@DATA@@',source.read_text().replace('</','<\\/')),encoding='utf-8')


if __name__=='__main__':
    cmd,src,out=sys.argv[1:]
    {'export':export,'render':render}[cmd](Path(src),Path(out))
