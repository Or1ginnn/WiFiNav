"""Measure adjacent-cell discontinuities with the same traced rays and no spatial filtering."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np

from wifinav_channel import MODEL, TX_DBM, FREQUENCY, FREQUENCIES, WAVELENGTH


def run(out):
    t0 = time.perf_counter()
    with np.load(out/'fields.npz') as z:
        assert z['model']==MODEL
        xy = z['xyz'][:,::2]
        fields = {k:z[k] for k in ('old','new')}
        pin = str(z['field'])
    rows = []
    counts = []
    for row in sorted((s.split() for log in out.glob('w*.log') for s in log.read_text().splitlines()),
                      key=lambda s:int(s[0])):
        start,n,digest,_ = row
        p = out/('%06d.npz'%int(start))
        assert sha256(p.read_bytes()).hexdigest()==digest
        with np.load(p) as z:
            assert str(z['field'])==pin and z['model']==MODEL and len(counts)==int(start)
            counts.extend(np.diff(z['offsets']))
            rows.append(z['paths'])
    rays = np.vstack(rows)
    ptr = np.r_[0,np.cumsum(counts)]
    assert ptr[-1]==len(rays) and len(counts)==len(xy) and min(counts)>0
    load = time.perf_counter()-t0
    # Sum powers of the exact same paths as a control. This does not run a radio map estimator.
    g2 = np.sum(rays[:,:2]**2,axis=1)
    fields['incoherent'] = TX_DBM+10*np.log10(np.add.reduceat(g2,ptr[:-1]))
    fields['dominant'] = TX_DBM+10*np.log10(np.maximum.reduceat(g2,ptr[:-1]))
    begin = time.perf_counter()
    a = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    power = np.zeros(len(xy))
    for j in range(0,len(xy),256):
        ix = ptr[j:j+257]
        re,im,d,t,p = rays[ix[0]:ix[-1]].T
        t,p = t.astype(np.float32),p.astype(np.float32)
        direction = np.column_stack((np.sin(t)*np.cos(p),np.sin(t)*np.sin(p)))
        steer = np.exp(2j*np.pi/WAVELENGTH*(direction@a.T))
        h = (re+1j*im)[:,None]*np.exp(-2j*np.pi*d[:,None]*(FREQUENCY+FREQUENCIES))
        for s in steer.T:
            c = np.add.reduceat(h*s[:,None],ix[:-1]-ix[0],axis=0)
            power[j:j+len(c)] += (abs(c)**2).mean(axis=1)/4
    db = TX_DBM+10*np.log10(power)
    duration = time.perf_counter()-begin
    err = float(abs(db-fields['new']).max())
    assert err<1e-5 and np.array_equal(db<-75,fields['new']<-75)
    ij = np.rint((xy-xy.min(0))/.02).astype(int)
    grid = np.full(ij.max(0)+1,-1)
    grid[tuple(ij.T)] = np.arange(len(xy))
    l = np.r_[grid[:-1,:].ravel(),grid[:,:-1].ravel()]
    r = np.r_[grid[1:,:].ravel(),grid[:,1:].ravel()]
    ok = (l>=0)&(r>=0)
    delta = {k:abs(v[l[ok]]-v[r[ok]]) for k,v in fields.items()}
    result = dict(model=MODEL,field=pin,n=int(ok.sum()),load=load,seconds=duration,error=err)
    for key,d in delta.items():
        result[key] = dict(median=float(np.median(d)),p95=float(np.percentile(d,95)),
                           over10=int((d>=10).sum()),over30=int((d>=30).sum()),
                           shared10=int(((d>=10)&(delta['new']>=10)).sum()))
    print(result)
    (out/'jumps.json').write_text(json.dumps(result,allow_nan=False))


if __name__=='__main__':
    assert __debug__
    run(Path(sys.argv[1]))
