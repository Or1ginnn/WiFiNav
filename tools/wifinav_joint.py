"""Paired, noise-free AX210-shaped observations for a fixed benchmark path.

The 3D field specifies long-term gain. Preserve the normalized complex multipath,
including fading, instead of setting every packet's RSSI to the coverage map.
"""
import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np

from wifinav_ax210 import profile, response, tones
from wifinav_recovery import peak


def received(csi, tx_dbm):
    """Clean receive power. Last dimensions are [rx chain, stream, occupied tone]."""
    p = np.mean(np.abs(csi.astype(np.complex128))**2, axis=(-3,-2,-1))
    if np.any(p<=0):
        raise ValueError('zero channel')
    return tx_dbm + 10*np.log10(p)


def align(h, ray_energy, trend, power):
    """One positive, real amplitude factor for the entire array and all tones."""
    ray_energy,trend,power = np.broadcast_arrays(ray_energy,trend,power)
    if np.any(ray_energy<=0) or not np.isfinite(np.broadcast_arrays(ray_energy,trend,power)).all():
        raise ValueError('nonpositive energy or invalid gain')
    correction = trend-power-10*np.log10(ray_energy)
    return h*10**(correction[...,None,None,None]/20), correction


def serving_id(trend, routes):
    """Fixed serving AP selected with the benchmark trend and 3 dB hysteresis."""
    out = np.empty(len(trend),int)
    for i, row in enumerate(trend):
        best = int(row.argmax())
        if not i or routes[i]!=routes[i-1] or row[best]-row[out[i-1]]>=3:
            out[i] = best
        else:
            out[i] = out[i-1]
    return out


def local_mean(db, s, route, serving, width=.20):
    """Centered diagnostic only. Do not cross AP or route boundaries or fill missing points."""
    cuts = np.flatnonzero((np.diff(route)!=0)|(np.diff(serving)!=0))+1
    out = np.full_like(db,np.nan,dtype=float)
    for ids in np.split(np.arange(len(db)),cuts):
        t = s[ids]
        if (np.diff(t)<=0).any():
            raise ValueError('arc order')
        lo = np.searchsorted(t,t-width/2-1e-9)
        hi = np.searchsorted(t,t+width/2+1e-9,side='right')
        # Use small windows directly to avoid subtracting nearly equal cumulative powers.
        p = 10**(db[ids]/10)
        out[ids] = 10*np.log10([np.mean(p[a:b]) for a,b in zip(lo,hi)])
    return out


def bounds(x, db, leg):
    mask = x['route']==leg
    xyz = np.vstack([x['edge_start'][mask][0],x['edge_end'][mask]])[:,::2]
    d = x['step'][mask]
    data = db[mask]
    valid = np.isfinite(data)
    weak = data < -75
    lo = peak(xyz,weak & valid,d)
    hi = peak(xyz,weak | ~valid,d)
    return dict(lo=lo,hi=hi,passes=True if hi<=2.000000001 else False if lo>2.000000001 else None,
                exposed_lo=float(d[weak & valid].sum()), exposed_hi=float(d[weak | ~valid].sum()),
                mean=float(np.average(data,weights=d)) if valid.all() else None)


def synth(x, z, radio):
    n,m = x['trend'].shape
    if int(z['carrier'])!=radio['center_hz'] or z['offsets'].shape!=(n*m+1,):
        raise ValueError('waveform or shape')
    v = x['edge_end']-x['edge_start']
    # Robot forward follows the chord tangent, antenna axis points to its right.
    yaw = np.arctan2(-v[:,2],v[:,0])-np.pi/2+float(z['rotate'])*np.pi/2
    if (np.linalg.norm(v[:,::2],axis=1)<1.e-9).any():
        raise ValueError('undefined heading')
    h = np.full((n,m,2,1,len(tones(radio))),complex(np.nan,np.nan))
    energy = np.full((n,m),np.nan)
    ptr = z['offsets']
    data = z['taps']
    if ptr[0]!=0 or ptr[-1]!=len(data) or (np.diff(ptr)<0).any():
        raise ValueError('broken offset table')
    for k,(a,b) in enumerate(zip(ptr,ptr[1:])):
        if a==b:
            continue
        j,i = divmod(k,n)
        rays = [dict(real=u,imag=w,tau=t,theta=theta,phi=phi) for u,w,t,theta,phi in data[a:b]]
        h[i,j] = response(radio,rays,yaw[i])
        energy[i,j] = np.sum(data[a:b,:2]**2)
    valid = np.isfinite(energy)
    tx = np.broadcast_to(x['powers'],(n,m))
    scale_db = np.full((n,m),np.nan)
    ch = h.copy()
    ch[valid],scale_db[valid] = align(h[valid],energy[valid],x['trend'][valid],tx[valid])
    raw = received(h,tx)
    clean = received(ch,tx)
    serving = serving_id(x['trend'],x['route'])
    use = np.arange(n),serving
    db20 = local_mean(clean[use],x['s'],x['route'],serving)
    raw20 = local_mean(raw[use],x['s'],x['route'],serving)
    per_chain = tx[...,None]+10*np.log10(np.mean(abs(ch)**2,axis=(-2,-1)))
    through = z['through'].reshape(m,n).T
    # A sensitivity flag, not a measured SNR or a hardware receive predicate.
    caution = ~valid | through | (np.abs(scale_db)>20)
    return dict(**x,serving=serving,raw_dbm=raw,aligned_dbm=clean,rssi20=db20,raw20=raw20,
                chain_dbm=per_chain,valid=valid,csi=ch.astype(np.complex64),raw_csi=h.astype(np.complex64),
                through=through,caution=caution,paths=np.diff(ptr).reshape(m,n).T,
                correction_db=scale_db,tap_energy=energy,baseline_yaw=yaw,bins=tones(radio),
                profile=json.dumps(radio,sort_keys=True),trace_seed=z['seed'],rays=z['rays'],
                source=z['source'],quality=z['quality'],rotated=z['rotate'])


def generate(root,src,dest,rotated):
    meta = json.loads((root/'inputs/manifest.json').read_text())
    radio = profile()
    out = root/dest
    out.mkdir(exist_ok=True)
    for item in meta['pilot']:
        f = item['task'].split(':')[0]+'.npz'
        inp = root/'inputs'/f
        if hashlib.sha256(inp.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('bad input hash')
        with np.load(inp) as file, np.load(root/src/f) as archive:
            z,x = dict(archive),dict(file)
            if (str(z['source'])!=item['sha256'] or bool(z['rotate'])!=rotated or
                    int(z['rays'])!=200000 or int(z['seed'])!=86):
                raise ValueError('changed source or solver')
        result = synth(x,z,radio)
        temp = out/(f+'.partial')
        with temp.open('wb') as stream:
            np.savez(stream,**result)
        temp.replace(out/f)
        print(item['task'],result['valid'].sum(),result['valid'].size,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--rotate',action='store_true')
    args=parser.parse_args()
    start=time.monotonic()
    if args.rotate:
        generate(args.root,'rotfixed','packets90',True)
    else:
        generate(args.root,'fixed','packets',False)
    print('synthesis_seconds',time.monotonic()-start)
