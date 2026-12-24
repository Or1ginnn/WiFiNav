"""Compare a fixed 2 cm field before/after rotating the entire 3D experiment."""
from pathlib import Path
import json
import sys

import numpy as np


def coverage(ij, db, radius=5):
    """Mean mW on a disc. Reject segments touching any missing grid cell.

    At a corner crossing require both side neighbours too. This only checks
    continuity of the sampled support, not RF occlusion or wall identity.
    """
    assert radius>=0 and np.all(np.isfinite(db)) and len(db)==len(ij)
    x,y = ij.T + radius
    index = np.full((x.max()+radius+1,y.max()+radius+1),-1)
    index[x,y] = np.arange(len(x))
    assert np.array_equal(index[x,y],np.arange(len(x)))
    power = 10.**(np.asarray(db,dtype=float)/10)
    total = np.zeros_like(power)
    count = np.zeros(len(x),int)
    for dx in range(-radius,radius+1):
        for dy in range(-radius,radius+1):
            if dx*dx+dy*dy>radius**2:
                continue
            # Exact segment/cell intersection using separating axes x,y
            # and the line normal (-dy,dx).
            ok = np.ones(len(x),bool)
            for i in range(min(dx,0),max(dx,0)+1):
                for j in range(min(dy,0),max(dy,0)+1):
                    if 2*abs(dy*i-dx*j)<=abs(dx)+abs(dy):
                        ok &= index[x+i,y+j]>=0
            total[ok] += power[index[x[ok]+dx,y[ok]+dy]]
            count += ok
    return 10*np.log10(total/count[:,None] if total.ndim==2 else total/count)


def compare(a,b):
    delta = abs(a-b)
    assert np.all(np.isfinite(delta))
    return dict(n=len(delta),median=float(np.median(delta)),p95=float(np.percentile(delta,95)),
                peak=float(np.max(delta)),gt3=int(sum(delta>3)),gt6=int(sum(delta>6)),
                weak0=int(sum(a < -75)),weak1=int(sum(b < -75)),both=int(sum((a < -75)&(b < -75))),
                flips=int(sum((a < -75)!=(b < -75))))


def combine(root, signal, turns, budget, parts, subset):
    name = ('probe-' if subset else '') + ('rot90-' if turns else '')
    name += f'weld-full-tile-{budget}-120-1'
    ids = np.arange(len(signal['trial']))
    if subset:
        ids = np.sort(np.random.default_rng(20261224).choice(ids,384,replace=False))
    rows = []
    for part,idx in enumerate(np.array_split(ids,parts)):
        with np.load(root/f'{name}-{part}-{parts}.npz') as z:
            assert z['field']==signal['field'] and z['model']==signal['model']
            assert np.array_equal(z['ids'],idx) and z['turns']==turns
            assert z['probe']==subset and z['budget']==budget
            assert np.all(z['count']>=z['diff']) and np.all(z['count']>0)
            rows.append(z['db'])
    return ids,np.concatenate(rows)


def transect(root, s, grid, faces, masks):
    from wifinav_ray_union import power
    def read(file):
        data = json.loads((root/file).read_text())
        assert data['field']==s['field']
        return data
    ids = grid[90:150,290]
    assert ids.min()>=0
    ms = read('fan-mirror.json')['rows']
    assert len(ms)==len(ids)
    for i,m in zip(ids,ms):
        expected = sorted(p['face'] for p in m['paths'] if p['tag']=='door')
        assert sorted(faces[masks[:,i]])==expected
    results = []
    for budget in (200000,1000000):
        for turns in (0,1):
            prefix = 'fan-'+('rot90-' if turns else '')
            src = read(f'{prefix}weld-scan-{budget}-120-1.json')
            assert src['budget']==budget and src['turns']==turns and src['model']==s['model']
            assert len(src['samples'])==len(ids)
            values,deleted,matched = [],[],[]
            for j,(a,m) in enumerate(zip(src['samples'],ms)):
                assert a['grid_z']==m['grid_z']==90+j
                door = [p['point'] for p in m['paths'] if p['tag']=='door']
                row = [(r['types'],r['vertices'],r['tau'],complex(r['real'],r['imag']),
                        r['theta'],r['phi']) for r in a['rays']]
                def is_door(r):
                    if r[0]!=[1]:
                        return False
                    x,y,z = r[1][0]
                    v = [y,-x,z] if turns else [x,y,z]
                    return any(np.linalg.norm(np.subtract(v,p))<.01 for p in door)
                remaining = [r for r in row if not is_door(r)]
                matched.append(len(row)-len(remaining))
                assert matched[-1]<=len(door)<=1
                values.append(power(row))
                assert abs(values[-1]-a['db'])<1.e-6
                deleted.append(power(remaining))
                if j==56:
                    # The 146th z index has an unusually short double bounce.
                    ablated = [r for r in row if r[0]==[1,1] and
                               np.linalg.norm(np.subtract(*r[1]))<.015]
                    assert len(ablated)==turns
                    outlier = dict(db=values[-1],removed=power([r for r in row if r not in ablated]))
                    if ablated:
                        outlier['spacing_mm'] = float(np.linalg.norm(np.subtract(*ablated[0][1]))*1000)
            mask = np.asarray(matched)>0
            delta = np.abs(np.subtract(values,deleted))[mask]
            results.append(dict(budget=budget,turns=turns,db=values,removed=deleted,
                                found=matched,n=int(sum(mask)),median=float(np.median(delta)),
                                peak=float(max(delta)),outlier=outlier))
    return ids,results

def report(root):
    with np.load(root.parent/'scene/signals.npz') as f:
        s = dict(f)
    assert len(s['trial'])==29262 and str(s['model'])=='sionna22-carrier-v1'
    ij = s['ij']-s['ij'].min(0)
    x,z = ij.T
    grid = np.full((z.max()+1,x.max()+1),-1)
    grid[z,x] = np.arange(len(x))
    with np.load(root/'door.npz') as door:
        assert door['field']==s['field'] and np.array_equal(door['xyz'],s['xyz'])
        masks,faces = door['visible'],door['faces']
    ids,scans = transect(root,s,grid,faces,masks)
    _,b = combine(root,s,1,200000,24,0)
    a = s['trial']
    q,repeat = combine(root,s,0,200000,2,1)
    _,hi = combine(root,s,0,1000000,6,1)
    _,rot = combine(root,s,1,1000000,6,1)
    assert np.allclose(a[q],repeat,rtol=0,atol=1.e-5)
    for full,c in zip([a,b],scans[:2]):
        assert np.allclose(full[ids],c['db'],rtol=0,atol=1.e-5)
    stats = dict(field=str(s['field']),raw=compare(a,b),repeat=compare(a[q],repeat),
                 rotation20=compare(a[q],b[q]),rotation100=compare(hi,rot),
                 budget0=compare(a[q],hi),budget90=compare(b[q],rot),
                 doors=[dict(face=int(f),count=int(m.sum())) for f,m in zip(faces,masks)],
                 scans=[{k:d for k,d in row.items() if k not in ('db','removed','found')}
                        for row in scans])
    local = (x>=205)&(x<347)&(z>=78)&(z<154)
    stats['window'] = compare(a[local],b[local])
    layers = [a,b]
    for r in (5,10):
        p,t = coverage(ij,np.column_stack((a,b)),r).T
        stats[f'avg{r*2}'] = compare(p,t)
        stats[f'avg{r*2}']['change0'] = compare(p,a)
        stats[f'avg{r*2}']['window'] = compare(p[local],t[local])
        layers.extend([p,t])
    for k in ('raw','avg10','avg20'):
        print(k,stats[k])
    (root/'metrics.json').write_text(json.dumps(stats,allow_nan=False,indent=2)+'\n')
    data = dict(stats=stats,scans=scans,grid=grid.tolist(),layers=np.around(layers,3).tolist(),
                doors=(np.array([1,2,4])@masks).tolist())
    page = Path(__file__).with_suffix('.html.in').read_text()
    (root/'index.html').write_text(page.replace('__DATA__',json.dumps(data,allow_nan=False,separators=(',',':'))))


if __name__=='__main__':
    report(Path(sys.argv[1]))
