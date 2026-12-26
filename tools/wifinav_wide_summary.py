"""Compare fixed proposals and within-menu maxima without mixing the denominators."""
import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import numpy as np

from wifinav_physical_summary import validate, write_csv, sha, METRICS
from wifinav_wide_compare import run as compare
from wifinav_wide_choose import choose

GROUPS=('one','two','both')


def optimal(hit, keys):
    """Exact max coverage on shortlisted menus, with ties settled by menu order."""
    masks={}
    for k in keys:
        mask=sum(1<<int(j) for j in np.flatnonzero(hit[k]))
        masks.setdefault(mask,int(k))
    # A strict subset can always be replaced by a superset on the same floor.
    reduced=[]
    for m in sorted(masks,key=lambda m:-bin(m).count('1')):
        if m and not any((m|x)==x for x in reduced):
            reduced.append(m)
    prev=(0,[int(keys[0])])
    out=[]
    for i in (1,2,3):
        for chosen in combinations(reduced,i):
            union=0
            for m in chosen:
                union|=m
            count=bin(union).count('1')
            if count>prev[0]:
                prev=count,[masks[m] for m in chosen]
        out.append(prev)
    return out


def profile(scores,codes,menu,hits,raw,rescued,policy):
    """Index all masks by global 5 cm code number, each column by task on this floor."""
    cols=np.arange(hits.shape[1])
    greedy=policy['greedy']
    held=policy['held']
    if not set(greedy+held)<=set(menu):
        raise ValueError('missing frozen proposal')
    assignment=np.array(greedy)[np.argmax(scores[greedy],axis=0)]
    best=optimal(hits,menu)
    n=hits.shape[1]
    count=Counter(n=n,trials=len(menu)*n,
        held=int(hits[held,cols].sum()),held_rescue=int(rescued[held,cols].sum()),
        frozen1=int(hits[greedy[0]].sum()),frozen3=int(hits[assignment,cols].sum()),
        frozen3_rescue=int(rescued[assignment,cols].sum()),
        frozen3_union=int(hits[greedy].any(0).sum()),any=int(hits[menu].any(0).sum()),
        any_raw=int(raw[menu].any(0).sum()),any_rescue=int(rescued[menu].any(0).sum()),
        coarse3=int((scores[greedy]>=1).any(0).sum()),
        coarse_assigned=int((scores[assignment,cols]>=1).sum()),
        coarse1=int((scores[greedy[0]]>=1).sum()),
        best1=best[0][0],best2=best[1][0],best3=best[2][0])
    assert (count['best1']<=count['best2']<=count['best3']<=count['any']<=n and
            count['frozen3']<=count['frozen3_union']<=count['best3'] and
            count['frozen1']<=count['best1'])
    return count, [int(i) for i in assignment],best


def label(code,sites):
    i,p,j,q=code
    a=sites[i]+'@'+str(p)
    return a if j<0 else a+'+'+sites[j]+'@'+str(q)


def summarize(w,old,out,partial=False):
    check=compare(old,w,partial)
    if not check['matched']:
        raise ValueError('baseline mismatch')
    index=json.loads((w/'inventory.json').read_bytes())
    totals={mode+'_'+name:Counter() for mode in ('base','wide') for name in GROUPS}
    trials=Counter()
    decisions=[]
    selected=[]
    floors=[]
    details=[]
    state=Counter()
    gains=Counter()
    err=0.
    assigned_rows=[]
    for k,inv in index['floors'].items():
        if k in check['missing']:
            continue
        r=json.loads((w/'solved'/(k+'.json')).read_bytes())
        replay=json.loads((w/'checks'/(k+'.json')).read_bytes())
        err=max(err,replay['max_error'])
        choice=w/'choice'/(k+'.json')
        d=json.loads(choice.read_bytes())
        sc=w/'screen'/(k+'.npz')
        with np.load(sc) as z:
            codes=z['codes']
            score=z['score']
            ids=z['ids'].tolist()
            sites=z['sites'].tolist()
        if (ids!=d['ids'] or sites!=inv['sites'] or sites!=r['sites']
                or sha(sc)!=d['screen_sha'] or d['codes']!=r['codes']
                or codes[d['menu']].tolist()!=r['codes']):
            raise ValueError('inconsistent frozen proposal')
        with np.load(w/'fine'/(k+'.npz')) as z:
            if str(z['choice_sha'])!=sha(choice) or int(z['probes'])!=192:
                raise ValueError('field provenance')
        if not partial:
            generated=choose(codes,score)
            if any(d[x]!=v for x,v in generated.items()):
                raise ValueError('menu replay mismatch')
        menu=np.array(d['menu'])
        old_mask=(codes[:,0]<3)&(codes[:,2]<3)
        single=codes[:,2]<0
        name_of=lambda h:label(codes[h],sites)
        hits=np.zeros_like(score,dtype=bool)
        pending=np.zeros_like(hits)
        raw=np.zeros_like(hits)
        rescued=np.zeros_like(hits)
        state.update(floors=1,tasks=len(ids),sites=len(sites),promoted=len(d['used']),
                     cells=inv['cells']*len(sites),full48=int(len(sites)==48))
        trials.update(coarse=len(codes)*len(ids),coarse_single=int(single.sum())*len(ids))
        for j,tid in enumerate(ids):
            row=r['tasks'][tid]['layouts']
            for h in menu:
                code=codes[h]
                rec=row[','.join(map(str,code))]
                c,opt=validate(rec)
                trials.update(c)
                pending[h,j]=rec['state'] in ('budget','loop') and rec['base']['masked']==0.
                hits[h,j]=c['strict']
                raw[h,j]=c['raw_strict']
                rescued[h,j]=c['rescued']
                if not partial:
                    recout=dict(task=k+':'+tid,layout=name_of(h),single=int(single[h]),
                                old=int(old_mask[h]),score5=float(score[h,j]),
                                status=rec['state'],strict=c['strict'],rescued=c['rescued'],
                                raw=c['raw_strict'],masked=c['masked'],gap=rec['gap'],path=rec['path'])
                    for label_,values in [('base',rec['base']),('optimal',opt)]:
                        recout.update({label_+'_'+x:values[x] if values else None for x in METRICS})
                    details.append(recout)
        counts={}
        data=[dict(task=k+':'+tid) for tid in ids]
        for tag,policy in d['plans'].items():
            mode,name=tag.split('_')
            allowed=(old_mask if mode=='base' else codes[:,0]>=0)
            if name!='both':
                allowed=allowed & (single if name=='one' else ~single)
            keys=menu[allowed[menu]]
            count,assigned,best=profile(score,codes,keys,hits,raw,rescued,policy)
            count.update(coarse_any=int((score[allowed]>=1).any(0).sum()))
            count.update(best3_possible=optimal(hits|pending,keys)[-1][0],
                         any_possible=int((hits[keys]|pending[keys]).any(0).sum()),
                         pending_frozen=int(pending[assigned,np.arange(len(ids))].sum()),
                         pending_held=int(pending[policy['held'],np.arange(len(ids))].sum()))
            totals[tag].update(count)
            counts[tag]=dict(count)
            frozen=policy['greedy']
            selected.append(dict(floor=k,group=tag,**count,
                    frozen=' | '.join(map(name_of,frozen)),best=' | '.join(map(name_of,best[2][1]))))
            bestmenu=best[2][1]
            for j,rec in enumerate(data):
                h=policy['held'][j]
                i=assigned[j]
                rec[tag+'_held']=int(hits[h,j])
                rec[tag+'_frozen3']=int(hits[i,j])
                rec[tag+'_best3']=int(hits[bestmenu,j].any())
                rec[tag+'_any']=int(hits[keys,j].any())
                if tag=='wide_both':
                    rec['assigned']=name_of(i)
                    rec['held_layout']=name_of(h)
                    rec['assigned_rescue']=int(rescued[i,j])
                    rec['held_rescue']=int(rescued[h,j])
                    result=r['tasks'][ids[j]]['layouts'][','.join(map(str,codes[i]))]
                    rec['assigned_gap_m']=result['gap']
                    rec['state']=result['state']
                    rec['masked']=int(result['masked'])
                    rec['coarse_pass']=int(score[i,j]>=1)
                    opt=validate(result)[1]
                    for prefix,values in [('short',result['base']),('optimal',opt)]:
                        rec.update({prefix+'_'+x:values[x] if values else None for x in METRICS})
                    if hits[i,j]:
                        assigned_rows.append((result['gap'],opt['length']-result['base']['length'],
                            result['base']['exposed']-opt['exposed'],result['base']['peak']-opt['peak']))
                    good=keys[hits[keys,j]]
                    rec['example']=name_of(good[0]) if len(good) else ''
        for row in data:
            for stat in ('held','frozen3','best3','any'):
                x=row['wide_both_'+stat]-row['base_both_'+stat]
                gains[stat+'_new']+=int(x>0)
                gains[stat+'_lost']+=int(x<0)
            gains['double_extra']+=int(row['wide_two_any'] and not row['wide_one_any'])
            gains['single_extra']+=int(row['wide_one_any'] and not row['wide_two_any'])
        decisions.extend(data)
        floors.append(dict(floor=k,n=len(ids),sites=len(sites),promoted=len(d['used']),
                           configs=len(menu),counts=counts))
    if not partial and (trials['coarse']!=index['trials'] or state['tasks']!=944 or
                        trials['n']!=len(details) or state['floors']!=70 or
                        totals['base_both']['any']!=330):
        raise ValueError('incomplete cohort')
    if assigned_rows:
        state['median_gap_added_saved_peak']=np.median(assigned_rows,axis=0).tolist()
    state['assignment']=dict(Counter(x['state'] for x in decisions))
    state['coarse_retained']=sum(x['coarse_pass']*x['wide_both_frozen3'] for x in decisions)
    state['improved_floors']=sum(r['counts']['wide_both']['frozen3']>r['counts']['base_both']['frozen3'] for r in floors)
    state['declined_floors']=sum(r['counts']['wide_both']['frozen3']<r['counts']['base_both']['frozen3'] for r in floors)
    out.mkdir(exist_ok=True,parents=True)
    summary=dict(status=state,trials=trials,groups=totals,delta=gains,err=err,floors=floors)
    for key,rows in [('tasks',decisions),('floor_choices',selected),('pairs',details)]:
        if rows:
            write_csv(out/(key+'.csv'),rows)
    for key,doc in [('summary',summary),('compare',check)]:
        (out/(key+'.json')).write_text(json.dumps(doc,sort_keys=True,allow_nan=False)+'\n')
    for k in ('status','trials','groups','delta','err'):
        print(k,summary[k],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('w','old','out'):
        p.add_argument(key,type=Path)
    p.add_argument('--partial',action='store_true')
    summarize(**vars(p.parse_args()))
