"""Fill only final shortlist cells for isolated, non-expanding rows on an idle GPU."""
import argparse
from pathlib import Path

import numpy as np

from wifinav_ap_dense import POOL
from wifinav_ap_pool import (CODE, DRIVER, PARENT, PILOT, PILOT_VERSION, Signals, checked,
    commit, digest, load, proxy, rank, require, select, sources, strip, trial)


def ready(cache,n):
    t=cache.p['tasks'][n]
    first=t['order'][0]
    j=cache.p['jobs'][first]
    # A different task could trigger a collision on a shared floor.
    assert sum(x['id'].split(':')[0]==j['floor'] for x in cache.p['tasks'].values())==1
    a=load(cache.dest/'line1.json')
    assert a['pool']==POOL
    rows=a['scores'][n]
    assert list(rows)==t['order'][:24] and sum(v['upper']>=.5 for v in rows.values())>=2
    xyz=np.load(checked(PILOT/'screen'/(j['floor']+'.npy'),j['rx']))
    ids,ds=strip(t['xy'],xyz)
    for k in select(rows)['top']:
        db,u=cache.field(k)
        assert np.isfinite(db[ids[ids>=0]]).all()
        cost=1.+(db<-75)+np.clip((-75.-db)/10.,0.,1.)
        ok=(ids>=0)&~u[ids]&(np.abs(db[ids]+75.)>rank.NEAR_DB)
        rows[k]['contrast']=proxy(np.where(ok,cost[ids],np.inf),ds)
    assert any((r.get('contrast') or 0.)>1e-7 for r in rows.values())
    return select(rows)['hybrid']


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('batch',type=Path)
    cli.add_argument('number',choices=['2','12'])
    cli.add_argument('--slot',type=int,choices=[0,1])
    args=cli.parse_args()
    root=args.batch.resolve()
    require(__debug__ and root.parent==PARENT and commit()==PILOT_VERSION and digest(trial.CODE)==DRIVER,
            'unexpected checkout')
    d=root/'sparse'
    p=load(checked(d/'pool.json',POOL))
    assert p['driver']==digest(CODE)
    cache=Signals(d,p)
    keys=ready(cache,args.number)
    print('fixed',args.number,keys,flush=True)
    if args.slot is None:
        return
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    initialize()
    cache.grid=sources()[0]
    name=keys[args.slot]
    db,_=cache.field(name)
    # Stop early work at the second line shortlist. The coordinator fills any
    # remaining cells after the second lateral check, using the same cache.
    todo=np.flatnonzero(~np.isfinite(db))
    for i in range(0,len(todo),1024):
        if (d/'line2.json').exists() or (d/'rank2.json').exists():
            break
        cache.fill({name:todo[i:i+1024]},'early5')
    print('remaining',name,int(np.isnan(db).sum()),flush=True)
    cache.conn.close()


if __name__=='__main__':
    main()
