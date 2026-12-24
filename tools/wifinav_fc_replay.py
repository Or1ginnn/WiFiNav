"""Recombine cached paths, recover clean CSI, and score the two frozen routes of example 08."""
import gzip
import json
from pathlib import Path
import sys
import time

import numpy as np

from objectnav_receiver_v2 import unique_rays
from wifinav_channel import MODEL, FREQUENCIES, WAVELENGTH, TX_DBM, passband_taps
from wifinav_fc_scene import KEY, NAME
from wifinav_recovery import score


def channel(rays,primary):
    a = np.array([complex(*r[3]) for r in rays])
    d = np.array([r[2] for r in rays])
    t,p = np.array([(r[4],r[5]) for r in rays],np.float32 if primary else float).T
    if primary:
        seq = np.zeros((12,len(rays)),int)
        vertices = np.zeros((12,len(rays),3))
        for i,(types,xyz,*_) in enumerate(rays):
            if types:
                seq[:len(types),i] = types
                vertices[:len(types),i] = xyz
        keep = unique_rays(seq,vertices,d,np.array([r[6] for r in rays],bool))
        assert keep.sum()==primary
        a,d,t,p = (v[keep] for v in (a,d,t,p))
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    directions = np.column_stack((np.sin(t)*np.cos(p),np.sin(t)*np.sin(p)))
    array = np.exp(2j*np.pi/WAVELENGTH*(sides@directions.T))
    old = array @ (a[:,None]*np.exp(-2j*np.pi*d[:,None]*FREQUENCIES))
    new = array @ passband_taps(a,d)
    db = TX_DBM + 10*np.log10(np.mean(abs(np.stack([old,new]))**2,axis=(1,2)))
    return db,new,len(a)


def run(out):
    from wifinav_fc_evaluate import compare
    info = json.loads((out/'paths.json').read_text())
    assert (info['model'],info['name'],info['key'])==(MODEL,NAME,KEY)
    ids = np.array(sorted(int(k) for k in info['frozen']))
    assert len(ids)==1533
    old,new,frozen = np.full((3,ids.max()+1),np.nan)
    u = np.zeros(len(old),bool)
    frozen[ids] = [info['frozen'][str(i)] for i in ids]
    rows = {}
    extra = calls = 0
    for group,total in [('primary',3),('hard',5)]:
        for j in range(total):
            with gzip.open(out/f'{group}-{j}-{total}.json.gz') as stream:
                v = json.load(stream)
            assert v['field']==info['field'] and v['model']==MODEL
            extra += v['counts']['extra']
            calls += v['stats']['repair_calls']
            for i,ray,count,unknown,clean in zip(*(v[k] for k in ['ids','rays','first','u','db']),strict=True):
                assert i not in rows and ray and (count==0)==(group=='hard')
                rows[i] = ray,int(count),bool(unknown),clean
    assert sorted(rows)==ids.tolist()
    h,counts,errors = [],[],[]
    start = time.perf_counter()
    for i in ids:
        ray,n,u[i],value = rows[i]
        (old[i],new[i]),matrix,count = channel(ray,n)
        h.append(matrix)
        counts.append(count)
        errors.append(abs(value-new[i]))
    duration = time.perf_counter()-start
    assert max(errors)<.0001
    assert np.max(abs(old[ids]-new[ids])[np.array(counts)==1])<1.e-7
    np.savez_compressed(out/'clean08.npz',ids=ids,csi=np.stack(h),counts=counts,
                        xyz=np.load(out/'positions.npz')['xyz'][ids],uncertain=u[ids],
                        old=old[ids],new=new[ids],frozen=frozen[ids],model=MODEL,field=info['field'])
    stats = dict(archive=compare(frozen[ids],old[ids]),phase=compare(old[ids],new[ids]),extra=extra,
                 single=counts.count(1),uncertain=int(u.sum()),error=max(errors),seconds=duration,repair_calls=calls)
    lines = {}
    print(stats)
    for arm,row in info['lines'].items():
        xy,ix,ds = [np.array(row[k]) for k in ('xy','ids','lengths')]
        q = lines[arm] = dict(lengths=ds.tolist(),points=xy.tolist())
        for key,db in [('archive',frozen),('old',old),('new',new)]:
            v = score((xy,ix,ds),db,u if key=='new' else np.zeros_like(u))
            print(arm,key,v)
            q[key] = dict(v,db=db[ix].tolist())
    (out/'result08.json').write_text(json.dumps(dict(name=NAME,model=MODEL,field=info['field'],lines=lines,
                                                    stats=stats),allow_nan=False))


if __name__=='__main__':
    assert __debug__
    run(Path(sys.argv[1]))
