"""Render interpretable coverage estimates with unchanged AP and sample support."""
import json
import sys
from pathlib import Path

import numpy as np

from wifinav_field_report import neighbours
from wifinav_ax210 import profile


def slab(freq=5.21e9,h=.12):
    # Normal incidence, air -> dielectric plate -> air, two interfaces.
    ghz = freq/1.e9
    real = np.array([5.24,1.99,6.31])
    sigma = np.array([.0462,.0047,.0036])*ghz**np.array([.7822,1.0718,1.3394])
    index = np.sqrt(real-1j*sigma/(2*np.pi*freq*8.8541878128e-12))
    interface = (1-index)/(1+index)
    phase = np.exp(-2j*np.pi*freq/299792458*index*np.array([h,.04,.006]))
    transmission = (1-interface**2)*phase/(1-interface**2*phase**2)
    return -20*np.log10(abs(transmission))


def maps(probe, h=.12, *, tx_dbm=None):
    # Nominal free-space loss plus the weighted mean *excess loss* of
    # occupancy probes. This is a dB trend, not received packet energy.
    freq = int(probe['carrier_hz'])
    radio = profile()
    if freq != radio['center_hz']:
        raise ValueError("profile mismatch")
    transmit_dbm = radio['tx_dbm'] if tx_dbm is None else float(tx_dbm)
    if not np.isfinite(transmit_dbm):
        raise ValueError("transmit power must be finite")
    d = np.linalg.norm(probe['tx']-probe['rx'],axis=1)
    free = transmit_dbm-20*np.log10(4*np.pi*d*freq/299792458)
    c = probe['counts']
    if len(c)<2 or c.shape[1:]!=(len(d),3) or not np.all(d>0.):
        raise ValueError("invalid probe shape or link length")
    loss = slab(freq,h)
    direct = free-c[0]@loss
    trend = free-c[1:].mean(0)@loss
    mw = np.zeros(len(d))
    for chunk in np.array_split(c[1:],12):
        mw += (10**(-(chunk@loss)/10)).sum(0)
    power = free+10*np.log10(mw/(len(c)-1))
    return direct,trend,power


def change(a,b):
    delta = abs(a-b)
    m = (a < -75) | (b < -75)
    return dict(p95=float(np.percentile(delta,95)),peak=float(delta.max()),
                changed=int(np.count_nonzero((a < -75)!=(b < -75))),
                overlap=float(np.sum((a < -75)&(b < -75))/m.sum()) if m.any() else None)


def stats(v,i,j):
    delta = abs(v[i]-v[j])
    return dict(median=float(np.median(v)),min=float(min(v)),max=float(max(v)),
                weak=int(sum(v < -75)),low=int(sum(v < -67)),
                ge10=int(sum(delta>=10)),p95=float(np.percentile(delta,95)),peak=float(max(delta)))


def paired(root,ij,field,trend):
    """Ablation only. A scalar cannot repair wrong angles or missing paths."""
    lookup = {tuple(k):i for i,k in enumerate(ij)}
    raw,adjusted = [],[]
    for k in (0,1):
        path = root.parent/'ax210'
        name = profile()['id']+'-fan-'+('rot90-' if k else '')+'weld-scan-200000-120-1.json'
        data = json.loads((path/name).read_text())
        scan = np.load(path/f'pilot{k}.npz')
        assert data['source_field']==field and data['profile']==profile()
        assert scan['source_field']==field and json.loads(str(scan['profile']))==profile()
        assert scan['valid'].all() and data['turns']==k
        assert np.array_equal(scan['ij'],[s['ij'] for s in data['samples']])
        current = np.array([lookup[tuple(row)] for row in scan['ij']])
        if k==0:
            ids = current
        assert np.array_equal(current,ids)
        # Power baseline with no cross terms. The phase, relative path
        # structure and frequency-selective fading remain in the complex CSI.
        incoherent = np.array([sum(r['real']**2+r['imag']**2 for r in row['rays'])
                               for row in data['samples']])
        scale = 10**((trend[ids]-profile()['tx_dbm'])/10)/incoherent
        h = scan['csi']*np.sqrt(scale[:,None,None,None])
        dbm = profile()['tx_dbm']+10*np.log10(np.mean(abs(h)**2,axis=(1,2,3)))
        np.testing.assert_allclose(dbm,scan['mean_dbm']+10*np.log10(scale),rtol=0,atol=1.e-9)
        raw.append(scan['mean_dbm'])
        adjusted.append(dbm)
        np.savez_compressed(root/f'sensitivity{k}.npz', ij=scan['ij'],bins=scan['bins'],
                            csi=h,dbm=dbm,adjust_db=10*np.log10(scale),trend=trend[ids],
                            profile=scan['profile'],source_field=field)
    def summary(a,b):
        diff = abs(a-b)
        return dict(n=len(a),gt3=int(sum(diff>3)),p95=float(np.percentile(diff,95)),max=float(max(diff)))
    return dict(raw=summary(*raw),scaled=summary(*adjusted)),dict(
        raw=np.round(raw,3).tolist(),scaled=np.round(adjusted,3).tolist(),
        trend=trend[ids].round(3).tolist(),ij=ij[ids].tolist())


def run(root):
    with np.load(root.parent/'scene/signals.npz') as archive:
        origin = dict(archive)
    ij = origin["ij"]-origin["ij"].min(axis=0)
    i,j = neighbours(ij)
    assert len(i)==57047 and len(ij)==29262
    probes = []
    for turn,n in [(0,192),(1,192),(2,192),(0,768)]:
        with np.load(root/f'screens-{turn}-{n}.npz') as z:
            a = dict(z)
        assert a['turn']==turn and len(a['sample'])==n+1
        assert a['field']==origin['field'] and np.array_equal(origin['xyz'],a['xyz'])
        assert a['counts'].shape==(n+1,len(ij),3)
        angle = np.deg2rad([0,90,37][turn])
        c,s = np.cos(angle),np.sin(angle)
        if probes:
            for key in ('tx','rx'):
                np.testing.assert_allclose(a[key],probes[0][key]@np.array([[c,s,0],[-s,c,0],[0,0,1]]),
                                           rtol=0,atol=1.e-7)
        probes.append(a)
    ref = probes[0]
    with np.load(root.parent/'signal/lines.npz') as lines:
        assert lines['field']==ref['field']
        np.testing.assert_allclose(lines['rx'],ref['rx'])
        np.testing.assert_allclose(lines['tx'],ref['tx'])
        direct_los = (ref['counts'][0].sum(axis=-1)==0)
        los_mismatch = int(np.count_nonzero(direct_los!=(lines['tags']<0).all(axis=1)))
    hard,model,power = maps(ref)
    r90,r37,fine = [maps(q)[1] for q in probes[1:]]
    all_maps = dict(baseline=origin['trial'],direct=hard,estimate=model,
                    fine=fine,mean_power=power,thin=maps(ref,.10)[1],thick=maps(ref,.15)[1])
    for y in all_maps.values():
        assert np.isfinite(y).all()
    qa,scans = paired(root,ij,ref['field'],model)
    info = dict(field=str(ref['field']),slab_db=slab().tolist(),los_disagreement=los_mismatch,
                rotation90=change(model,r90),rotation37=change(model,r37),resolution=change(model,fine),
                n=len(ij),edges=len(i),by_map={k:stats(v,i,j) for k,v in all_maps.items()},csi=qa)
    (root/'results.json').write_text(json.dumps(info,indent=2,allow_nan=False)+'\n')
    np.savez_compressed(root/'coverage.npz',**all_maps,ij=ij,xyz=ref['xyz'],tx=ref['tx'],
                        rx=ref['rx'],source_field=ref['field'],carrier_hz=ref['carrier_hz'])
    # Only measured support. Neither interpolation nor a display filter is used.
    ix = np.full(ij.max(0)[::-1]+1,-1)
    ix[tuple(ij.T[::-1])] = np.arange(len(ij))
    ap = (ref['tx'][:2]-ref['rx'][0,:2])*np.array([1.,-1.])/.02+ij[0]
    data = dict(grid=ix.tolist(),ap=ap.tolist(),info=info,scans=scans,
                maps={key:v.tolist() for key,v in all_maps.items()})
    if (root/'campus-view.json').exists():
        data['office'] = json.loads((root/'campus-view.json').read_text())
        data['office']['summary'] = json.loads((root/'campus.json').read_text())
    page = Path(__file__).with_suffix('.html.in')
    if page.exists():
        (root/'index.html').write_text(page.read_text().replace('__FIELDS__',json.dumps(
            data,allow_nan=False,separators=(',',':'))))
    print(json.dumps(info,indent=2))


if __name__=="__main__":
    run(Path(sys.argv[1]))
