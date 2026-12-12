"""Scene-disjoint training, calibration and held-out tasks, fixed before any radio queries."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from wifinav_v2_train import ROOT, PROFILE, RECEIPT, commit, digest, geometry, load, save, split
from wifinav_v2_unknown import PILOT, PILOT_SHA

PIN = '01bcf3aab2913d9e03f6c4898de0ccf8857035d8cbbb0320f53a8ba3b70c4fce'
QUOTAS = {'train':7500,'calibration':1000,'held':1500}
VERSION = 'wifinav-v2-train10000'


def targets(parts):
    result={}
    for name,total in QUOTAS.items():
        scenes = parts[name]
        n, extra=divmod(total,len(scenes))
        for i,s in enumerate(scenes):
            assert s not in result
            result[s]=(name,n+int(i<extra))
    return result


def build(base,workers,review):
    prior=load(review)
    assert prior['train']['manifest']==PILOT_SHA and prior['train']['summary']['affected']==56
    assert prior['val']['summary']['affected']==68 and prior['traces']['summary']['affected']==91
    assert digest(PILOT/'inventory.json')==PIN
    inv=load(PILOT/'inventory.json')
    assert digest(PROFILE)==inv['profile'] and digest(RECEIPT)==inv['receipt']
    assert inv['partitions']==split(inv['scenes'],inv['prior'])
    ns=targets(inv['partitions'])
    assert set(ns)==set(inv['scenes']) and len(ns)==145
    inv.update(version=VERSION,commit=commit(),parent_inventory=PIN,pilot_manifest=PILOT_SHA,
               prior_review=digest(review),quotas=QUOTAS)
    for s,(unit,n) in ns.items():
        inv['scenes'][s].update(partition=unit,target=n)
    assert ROOT/'runtime' in base.parents
    base.mkdir()
    save(base/'inventory.json',inv)
    with ProcessPoolExecutor(workers) as pool:
        jobs={s:pool.submit(geometry,(base,inv['scenes'][s])) for s in ns}
        for s,f in jobs.items():
            print(f.result(),flush=True)
    for s in inv['partitions']['pilot']:
        assert load(base/f'{s}.pool.json')['tasks'][:20]==load(PILOT/f'{s}.pool.json')['tasks']
    print('VERIFIED',sum(n for _,n in ns.values()),digest(base/'inventory.json'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path)
    p.add_argument('review',type=Path)
    p.add_argument('--workers',type=int,default=32)
    if not __debug__:
        raise RuntimeError('Assertions required')
    a=p.parse_args()
    build(a.base.resolve(),a.workers,a.review)
