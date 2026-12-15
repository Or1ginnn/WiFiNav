"""Read-only audit and single-GPU projection, with floor-stratified block resampling."""
import argparse
import numpy as np

from wifinav_grid_timing import (BLOCKS, HARD, PARENT, PIN, SEED, STEPS,
                                  checked, load)


def read(name,pin):
    root = PARENT/name
    m = load(checked(root/'manifest.json',pin))
    cfg = load(checked(root/'config.json',m['config']))
    assert cfg['input']==PIN and cfg['seed']==SEED and cfg['blocks']==BLOCKS
    rows = {}
    for key,sha in m['files'].items():
        meta = load(checked(root/(key+'.json'),sha))
        with np.load(checked(root/(key+'.npz'),meta['sha'])) as z:
            rows[key] = meta,dict(z)
    assert len(rows)==10
    return cfg,rows


def project(weight, primary, rates, hard_cost, seed=SEED):
    """Expected time uses a common miss rate per floor across fine grids.

    weight and primary are floor x step. rates is floor x sampled 16-site
    block. Resampling describes miss sampling variability at fixed cost only.
    """
    initial = (weight*primary).sum(axis=0)
    misses = weight.T @ rates.mean(axis=1)
    total = initial+misses*hard_cost
    rng = np.random.default_rng(seed)
    draws = np.stack([rng.choice(x,(2000,len(x))).mean(axis=1) for x in rates])
    bands = np.percentile(initial[:,None]+hard_cost*(weight.T@draws),[5,95],axis=1)
    return initial,misses,total,bands


def audit(pin,folder='gpu01'):
    cfg,timer = read(folder,pin)
    src,grids = read('grid01',cfg['grid'])
    assert cfg['script']==src['script'] and list(grids)==list(timer)
    assert sum(g['tasks'] for g,_ in grids.values())==184
    weight,first,miss = [],[],[]
    hard,extra,hard_s,extra_s,setup = 0,0,0.,0.,0.
    for i,(key,(g,xyz)) in enumerate(grids.items()):
        t,z = timer[key]
        weight.append([g['cm'][str(c)]['n'] for c in STEPS])
        first.append([t['cm'][str(c)]['primary_s']/(16*BLOCKS) for c in STEPS])
        missing = []
        for cm in STEPS:
            k = str(cm)
            a = z[k]
            assert a.shape==(16*BLOCKS,2) and xyz[k].shape==(16*BLOCKS,3)
            assert len(np.unique(xyz[k],axis=0))==len(a)
            assert np.isfinite(xyz[k]).all() and not np.isinf(a).any()
            bad = np.isnan(a[:,0])
            assert bad.sum()==t['cm'][k]['missing'] and len(a)==t['cm'][k]['sample']
            missing.append(bad.reshape(BLOCKS,16).mean(axis=1))
        miss.append(missing)
        pool = np.concatenate([xyz[k][np.isnan(z[k][:,0])] for k in t['cm']])
        size = min(HARD,len(pool))
        assert t['hard']==size
        if size:
            ids = np.random.default_rng(SEED+i).choice(len(pool),size,replace=False)
            assert np.array_equal(pool[ids],z['xyz'])
            p,n = z['powers'],z['counts']
            assert p.shape==n.shape==(size,3) and np.isfinite(p).all()
            again = ((np.ptp(p,axis=1)>3) | ((p.min(axis=1)<-75)&(p.max(axis=1)>=-75))
                     | (n[:,:2]<=0).any(axis=1))
            assert np.array_equal(np.flatnonzero(again),z['retry'])
            assert t['retry']==len(z['retry'])
            if t['retry']:
                assert z['extended'].shape==(t['retry'],2,3) and np.isfinite(z['extended']).all()
        hard += size
        extra += t['retry']
        hard_s += t['hard_s']
        extra_s += t['retry_s']
        setup += t['setup_s']+t['warm_s']
    w,u,b = map(np.asarray,(weight,first,miss))
    per_miss = (hard_s+extra_s)/hard
    primary,count,total,bands = project(w,u,b.reshape(len(w),-1),per_miss)
    print('setup and warm s',round(setup,3),'hard',hard,round(hard_s,3),
          'additional',extra,round(extra_s,3),'s/miss',round(per_miss,4))
    print('cm n sample_s missing observed_weighted_pct projected_misses first_min full_h p05_h p95_h')
    for j,cm in enumerate(STEPS):
        print(cm,w[:,j].sum(),round(u[:,j].sum()*16*BLOCKS,2),int(b[:,j].sum()*16),
              round(np.average(b[:,j].mean(axis=1),weights=w[:,j])*100,2),round(count[j]),
              round(primary[j]/60,2),round(total[j]/3600,3),*np.round(bands[:,j]/3600,3))
    print('mean first ms/site',np.round(1000*primary/w.sum(axis=0),3))
    print('estimated total miss pct',np.round(100*count/w.sum(axis=0),3))

    return cfg,timer


def compare(a,b):
    src,first = a
    cfg,second = b
    assert src['grid']==cfg['grid'] and src['script']==cfg['script']
    assert list(first)==list(second)
    for key,(meta,data) in first.items():
        right,z = second[key]
        assert meta['calls']==right['calls'] and meta['primary_calls']==right['primary_calls']
        assert data.keys()==z.keys()
        for field,arr in data.items():
            assert np.array_equal(arr,z[field],equal_nan=True),(key,field)
    print('identical coordinates, samples, states, powers and ray counts across both passes')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('gpu_sha')
    cli.add_argument('--second')
    args = cli.parse_args()
    first = audit(args.gpu_sha)
    if args.second:
        compare(first,audit(args.second,'gpu02'))
