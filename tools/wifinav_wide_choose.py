"""Freeze 5 cm proposals, independent of this run's 2 cm outcomes."""
from pathlib import Path
import argparse
import json
import os
import numpy as np

from wifinav_physical_graph import digest


def choose(codes, score, new=12, extra_pairs=64):
    single=codes[:,2]<0
    old=(codes[:,0]<3)&(codes[:,2]<3)
    site_sets=[set(v for v in pair if v>=0) for pair in codes[:,::2].tolist()]
    hit=(score>=1).astype(np.int32)
    # Integer arithmetic makes withholding a task exact even in a tie.
    value=np.rint(1000*score).astype(np.int64)
    strength=np.where(hit,value,0)
    bonus=np.where(hit,0,value)
    total=hit.sum(1)
    weights=strength.sum(1)
    explore=bonus.sum(1)
    index=np.arange(len(codes))
    categories={'one':single,'two':~single,'both':index>=0}
    plans={}
    menu=set(index[old].tolist())
    for name,mask in categories.items():
        for label,allowed in [('wide',mask),('base',mask&old)]:
            keys=index[allowed]
            def best(n,margin,partial):
                return int(keys[np.lexsort((keys,-partial[keys],-margin[keys],-n[keys]))[0]])
            held=[best(total-hit[:,j],weights-strength[:,j],explore-bonus[:,j])
                  for j in range(score.shape[1])]
            # Complementary layouts, including the top layout even on empty floors.
            greedy=[]
            missing=np.ones(score.shape[1],bool)
            for _ in range(3):
                n=hit[:,missing].sum(1)
                k=best(n,strength[:,missing].sum(1),explore)
                if greedy and n[k]==0:
                    break
                greedy.append(k)
                missing[hit[k].astype(bool)]=False
            plans[label+'_'+name]=dict(held=held,greedy=greedy)
            menu.update(held+greedy)
    # Include all sites needed for the blinded and the full-floor 5 cm choices.
    used=set().union(*(site_sets[i] for i in menu))
    # Fill the rest by saturating the value of repeatedly hitting the same task.
    # Rank single-site and two-site opportunities separately for diversity.
    limit=max(len(used),3+new)
    for turn in range(2*limit):
        if len(used)>=limit:
            break
        want=single if turn%2==0 else ~single
        possible=np.isin(codes[:,0],list(used)) & (single|np.isin(codes[:,2],list(used)))
        covered=hit[want&possible].sum(0)
        relevance=(np.where(hit,value,bonus*.35)/(1+covered)).sum(1)
        missing=(~np.isin(codes[:,0],list(used))).astype(int)+(~single & ~np.isin(codes[:,2],list(used)))
        eligible=want & (missing>0) & (missing<=limit-len(used))
        if not eligible.any():
            continue
        i=int(np.argmax(np.where(eligible,relevance/np.maximum(1,missing),-1.)))
        if relevance[i]<=0:
            if turn%2==1:
                break
            continue
        menu.add(i)
        used.update(site_sets[i])
    # Re-evaluate all three powers of every promoted site as a single AP.
    menu.update(index[single & np.isin(codes[:,0],list(used))].tolist())
    pairs=index[(~single) & np.isin(codes[:,0],list(used)) & np.isin(codes[:,2],list(used))]
    if len(pairs):
        counts=hit[[i for i in menu if not single[i]]].sum(0)
        vals=np.where(hit[pairs],value[pairs],bonus[pairs]*.3)
        unused=~np.isin(pairs,list(menu))
        for _ in range(extra_pairs):
            # Prefer robust alternatives to previously covered power settings.
            val=(vals/(1+counts)).sum(1)
            row=int(np.argmax(np.where(unused,val,-1.)))
            if not unused[row] or val[row]<=0:
                break
            i=int(pairs[row])
            menu.add(i)
            unused[row]=False
            counts+=hit[i]
    return dict(menu=sorted(menu),used=sorted(used),plans=plans)


def run(w):
    inventory=json.loads((w/'inventory.json').read_bytes())
    (w/'choice').mkdir(exist_ok=True)
    for k,r in inventory['floors'].items():
        path=w/'screen'/(k+'.npz')
        dest=w/'choice'/(k+'.json')
        if not path.exists() or dest.exists():
            continue
        with np.load(path) as z:
            codes=z['codes']
            a=z['score']
            if (z['sites'].tolist()!=r['sites'] or sorted(z['ids'].tolist())!=sorted(r['tasks'])
                    or a.shape!=(r['layouts'],len(r['tasks'])) or
                    digest(w/'coarse'/(k+'.npz'))!=str(z['field_sha'])):
                raise ValueError(k)
            data=choose(codes,a)
            data.update(key=k,ids=z['ids'].tolist(),sites=r['sites'],screen_sha=digest(path),
                        codes=codes[data['menu']].tolist())
        tmp=dest.with_suffix('.tmp.'+str(os.getpid()))
        tmp.write_text(json.dumps(data,sort_keys=True)+'\n')
        os.replace(tmp,dest)
        print(k,len(data['used']),len(data['menu']),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('w',type=Path)
    run(**vars(p.parse_args()))
