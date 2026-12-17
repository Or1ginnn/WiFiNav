"""Train AP proposal by structural occlusion. Only map probes enter the ranking."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
from pathlib import Path
import sys

import numpy as np

import wifinav_retest_radio as radio
from wifinav_grid2 import ROOT,checked,load,digest,commit,write
from wifinav_retest_verify import longest

OLD=ROOT/'runtime/diagnostics/wifinav_retest_20261217'
SPLIT='48f946df065ff399f874a805c95293ae21868324d5f942bd1391494692a075d4'
PREV='6ad575aeaaeef57c45cd481e922a2123f728b78bca6d779334134686c47e8a95'
SEED='site-20261217'


def geometry(root):
    folder=root/'geo'
    earlier=load(checked(OLD/'geo/split.json',SPLIT))
    seen=set(earlier['excluded'])|{e[1] for e in earlier['selected']}
    selected=radio.sample([r for r in earlier['pool'] if r[1] not in seen])
    assert len({s for n,s,f,c in selected}-seen)==10
    sub,sha=radio.PINS['train']
    assert sha==earlier['source']
    refs={r['scene']:r for r in load(checked(radio.NEW/sub/'manifest.json',sha))['scenes']
          if r['partition']=='train' and not r['signal_label_exclusion']}
    jobs=[(folder,(s+'.'+f,False,refs[s],n)) for _,s,f,n in selected]
    folder.mkdir()
    write(folder/'split.json',dict(source=sha,prior=SPLIT,excluded=sorted(seen),selected=selected))
    with ProcessPoolExecutor(6) as workers:
        files=dict(workers.map(radio.geometry,jobs))
    write(folder/'manifest.json',dict(commit=commit(),files=files,split=digest(folder/'split.json')))


def part(z,e):
    j=e['line']
    a,b=z['offset'][j:j+2]
    return z['pts'][a+j:b+j+1],z['length'][a:b],z['ids'][a:b]


def probe_ids(probes,z):
    return np.unique(np.concatenate([part(z,e)[2] for g in probes for e in g]))


def screen(probes,z,dist,hits):
    # Heuristic only, never used as a WiFi label or as final eligibility.
    out=[]
    for range_m in (4.,6.,8.):
        bad=(hits>=2)&(dist>=range_m)
        passed=short=changes=0
        cover=set()
        for g in probes:
            p,d,ix=part(z,g[0])
            base=longest(p,d,bad[ix])
            if base<=2:
                passed+=1
                continue
            good=False
            channels=set()
            for e in g[1:]:
                q,w,j=part(z,e)
                alt=longest(q,w,bad[j])
                good |= alt<=2
                if base>2.05 and alt<=1.95:
                    channels.update(e['islands'])
            passed+=int(good)
            if channels:
                cover.update(channels)
                changes+=1
                short+=int(d.sum()<=10.)
        out.append(dict(over=len(probes)-passed,change=changes,short=short,groups=len(cover)))
    return out


def shortlist(key,stats):
    # Penalize projected losses one for one. Exact screening has a hard veto.
    base=stats[0]
    def rank(j):
        s=stats[j]
        loss=sum(max(0,x['over']-y['over']) for x,y in zip(s,base))
        value=sum(x['short']+x['change'] for x in s)
        return loss-value,-sum(x['groups'] for x in s),-value,j
    ranked=sorted((i for i in stats if i),key=rank)
    picks=ranked[:2]
    if len(ranked)>2:
        picks.append(min(ranked[2:],key=lambda j:hashlib.sha256(f'{SEED}/{key}/{j}'.encode()).digest()))
    return [0,*picks]


def positions(k,info,z):
    from wifinav_ap_preview import check_mesh, zones, choose
    from run_objectnav_ap_radio import physical_mesh
    s,f=k.split('.')
    g=load(checked(ROOT/info['geometry'],info['sha']))
    assert g['split']=='train'
    orig,=g['floors'][f]['candidates']
    pool=load(checked(ROOT/info['pool'],info['pool_sha']))['floors'][f]['candidates']
    old,=[i for i,e in enumerate(pool) if e['xyz']==orig['xyz']]
    xyz=np.array([e['xyz'] for e in pool])
    ground,vertical,space,roof=check_mesh(physical_mesh(ROOT/'data/scene_datasets'/g['source_ref'])[0],xyz)
    area,d=zones(z['ground'],xyz[:,::2])
    valid=ground & vertical & space & roof & (d<=.03) & (abs(xyz[:,1]-g['floors'][f]['y'])<=.28)
    if not valid[old]:
        raise ValueError('original failed geometry '+k)
    bands=np.full(len(xyz),-1)
    for b,ix in enumerate(np.array_split(np.flatnonzero(ground),3)):
        bands[ix]=b
    ids=[old]
    if any(e['islands'] for group in info['probes'] for e in group[1:]):
        ids=choose(xyz[:,::2],old,valid,bands,area)
    return g,[dict(index=i,xyz=pool[i]['xyz']) for i in ids]


def plan(root):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    from audit_objectnav_ap_reproduction import StructuralRays
    dr.set_thread_count(3)
    out=root/'fresh'
    out.mkdir()
    jobs=[]
    audit={}
    for k in load(root/'geo/manifest.json')['files']:
        info,z=radio.read(root/'geo',k)
        g,sites=positions(k,info,z)
        probes=info['probes']
        ids=probe_ids(probes,z)
        scores={}
        world=StructuralRays(g)
        for j,site in enumerate(sites):
            ranges,groups=world.links_many([site['xyz']],z['rx'][ids])
            dist=np.full(len(z['rx']),np.nan)
            hits=np.full(len(z['rx']),-1)
            dist[ids]=ranges[0]
            hits[ids]=[len(b) for b in groups]
            assert np.isfinite(dist[ids]).all()
            scores[j]=screen(probes,z,dist,hits)
        picks=shortlist(k,scores)
        audit[k]=dict(sites=sites,proxies=scores,shortlist=picks)
        for j in picks:
            jobs.append(dict(key=k,j=j,site=sites[j]))
        print(k,len(sites),picks,flush=True)
    write(out/'screen.json',audit)
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(radio.__file__)),scope='fresh',
          geo=digest(root/'geo/manifest.json'),screen=digest(out/'screen.json'),selector=digest(Path(__file__)),
          jobs=jobs,seed=86,primary=[200000,12],specs=radio.SPECS))
    print(len(jobs),digest(out/'plan.json'))


if __name__=='__main__':
    cmd,folder=sys.argv[1:]
    {'geometry':geometry,'plan':plan}[cmd](Path(folder))
