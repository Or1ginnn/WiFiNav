"""Freeze 30/40/30 AP placement per partition, retaining all pilot anchors."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from pathlib import Path
import random

import numpy as np
from wifinav_v2_train import ROOT, load, save, digest, commit
from wifinav_v2_expand import QUOTAS, VERSION, targets
from wifinav_v2_unknown import PILOT, PILOT_SHA
from wifinav_v2_layout import BANDS, pick, SEED

INVENTORY = 'ed695ac0b190d61c3e96c7c1d67e442e6603b2ac9a78862cd52dd7a51f9ffbec'
QUARANTINE = {'xAHnY3QzFUN':'30575 nonblack faces not matched to annotations'}
LAYOUT_SEED = 'wifi-v2-train10000-ap-01'


def subset(keys,counts,n):
    # Stable shuffled subset sum, based only on the number of tasks on each floor.
    found={0:()}
    for key in keys:
        for v in list(found):
            if v+counts[key]<=n:
                found.setdefault(v+counts[key],found[v]+(key,))
        if n in found:
            return set(found[n])
    return None


def allocate(counts,frozen,total,part):
    assert sum(counts.values())==total and total%10==0 and frozen.keys()<=counts.keys()
    used=Counter()
    for k,v in frozen.items():
        used[v]+=counts[k]
    keys=sorted(counts.keys()-frozen.keys())
    rng=random.Random(LAYOUT_SEED+'/'+part)
    for _ in range(1000):
        rng.shuffle(keys)
        center=subset(keys,counts,3*total//10-used['center'])
        if center is None:
            continue
        edge=subset([k for k in keys if k not in center],counts,3*total//10-used['edge'])
        if edge is not None:
            result=dict(frozen)
            for k in keys:
                result[k]='center' if k in center else 'edge' if k in edge else 'middle'
            assert [sum(counts[k] for k in counts if result[k]==band) for band in BANDS]==[n*total//10 for n in (3,4,3)]
            return result
    raise ValueError(f'No exact allocation for {part}')


def allocation(base):
    assert digest(base/'inventory.json')==INVENTORY
    inv=load(base/'inventory.json')
    assert inv['version']==VERSION and digest(PILOT/'audit_fix6_04/manifest.json')==PILOT_SHA
    pilot=load(PILOT/'audit_fix6_04/manifest.json')
    old=PILOT/pilot['radio_dir']
    for r in pilot['scenes']:
        for name,sha in r['files'].items():
            if name.endswith(('.geometry.json','layout.json','.pool.json')):
                assert digest(PILOT/name)==sha
    frozen=load(old/'layout.json')['allocation']
    counts=Counter()
    for s,(name,n) in targets(inv['partitions']).items():
        g=load(base/f'{s}.pool.json')
        assert len(g['tasks'])==n and inv['scenes'][s]['partition']==name
        if s in inv['partitions']['pilot']:
            assert g['tasks'][:20]==load(PILOT/f'{s}.pool.json')['tasks']
        counts.update(s+'/'+t['floor'] for t in g['tasks'])
    assert frozen.keys()<=counts.keys()
    labels={}
    for part,total in QUOTAS.items():
        c={k:n for k,n in counts.items() if k.split('/')[0] in inv['partitions'][part]}
        labels.update(allocate(c,{k:frozen[k] for k in c if k in frozen},total,part))
    assert labels.keys()==counts.keys()
    return counts,labels


def layout(job):
    import drjit as dr
    from run_objectnav_ap_radio import floor_grid,physical_mesh,floor_matches,FLOOR_ALIGNMENT_TOLERANCE_M,Textures,render_floor
    dr.set_thread_count(1)
    base,s,labels=job
    folder=base/'grids'
    p=base/f'{s}.pool.json'
    g=load(p)
    asset=ROOT/'data/scene_datasets'/g['source_ref']
    physical=physical_mesh(asset)
    textures=Textures(asset.read_bytes(), ROOT/'runtime/tools/basisu_v1_60/decode_basis_ppm')
    old=PILOT/'radio_fix6_04'/f'{s}.geometry.json'
    prior=load(old)['floors'] if old.exists() else {}
    wire=dict(pool_sha=digest(p),frequency_hz=5540000000,tx_dbm=15,gate=-84,floors={})
    checks={}
    for fid,f in g['floors'].items():
        k=s+'/'+fid
        candidates=f['candidates']
        legal=np.flatnonzero(floor_matches(physical[0],[a['xyz'] for a in candidates],FLOOR_ALIGNMENT_TOLERANCE_M))
        band=labels[k]
        i=pick(k,band,legal)
        f['candidates']=[dict(candidates[i],id='AP-01')]
        if fid in prior:
            assert f==prior[fid], k
        checks[fid]=dict(band=band,matched=len(legal),candidate_count=len(candidates),chosen_rank=i+1,
                         legal_rank=legal.tolist().index(i)+1,seed=SEED,pilot=fid in prior)
        mask,step,xyz=floor_grid(f,.10)
        with (folder/f'{s}.{fid}.npz').open('xb') as stream:
            np.savez(stream,xyz=xyz)
        save(folder/f'{s}.{fid}.texture.json',render_floor(physical,f['map'],textures))
        wire['floors'][fid]=dict(cells=len(xyz),shape=mask.shape,step=step,
            mask=base64.b64encode(np.packbits(mask).tobytes()).decode())
    g['ap_floor_validation']=checks
    path=folder/f'{s}.geometry.json'
    save(path,g)
    wire['geometry_sha']=digest(path)
    save(folder/f'{s}.radio.json',wire)
    return s,checks


def build(base,workers):
    counts,labels=allocation(base)
    folder=base/'grids'
    folder.mkdir()
    scenes=load(base/'inventory.json')['scenes']
    print('Allocated',len(counts),Counter(labels.values()),flush=True)
    checks={}
    with ProcessPoolExecutor(workers,mp_context=multiprocessing.get_context('spawn')) as pool:
        for s,c in pool.map(layout,[(base,s,labels) for s in scenes]):
            checks[s]=c
            print(len(checks),s,flush=True)
    assert sum(f['pilot'] for c in checks.values() for f in c.values())==46
    save(folder/'layout.json',dict(checks=checks,counts=counts,allocation=labels,source=INVENTORY,
            pilot=PILOT_SHA,seed=LAYOUT_SEED,commit=commit()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path)
    p.add_argument('stage',choices=['layout','generate'])
    p.add_argument('--workers',type=int,required=True)
    p.add_argument('--tag',default='01')
    a=p.parse_args()
    base=a.base.resolve()
    if not __debug__ or digest(base/'inventory.json')!=INVENTORY:
        raise ValueError('Need verified inventory with checks enabled')
    if a.stage=='layout':
        build(base,a.workers)
    else:
        from wifinav_v2_val import generate
        generate(base,a.workers,a.tag,pin=INVENTORY)
