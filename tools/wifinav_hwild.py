"""Compare within-row receive-chain power contrasts, never calibrate from held-out RSSI."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

REV = 'dc8763d88a3004b0241d60d06f9d32dd0cda3abb'
FILES = {
    'sRE22': '318a15ec4b6237fd3b3d09fce81f097df26375b966f876159c7a6090c667df7c',
    'sRE5': '94710a1287ec9a266665948017dad6c4f2f5101a4256de1c46344e7c029a34b1',
    'sRE6': 'f051f7d83e446020fea60372004eb37acbe6602f1de11724468ba2d8063ce823',
    'sRE7': '5595301c963a34044e6ff8702ac7e468c9fa20cf83b6bd011642ce82df7200fa',
}
PILOT = '4f701d419218838be17e95bdc536fae168e7d9c695823976c7274b6113db778b'


def contrast(csi):
    # [observations, rx chains, frequency bins]. No RSSI or AGC input.
    if csi.ndim != 3 or csi.shape[1] < 2 or not np.iscomplexobj(csi):
        raise ValueError('expected complex multi-chain CSI')
    power = np.mean(np.abs(csi.astype(complex))**2, axis=-1)
    if not np.isfinite(power).all() or np.any(power <= 0):
        raise ValueError('invalid chain power')
    i, j = np.triu_indices(power.shape[1], 1)
    return 10*np.log10(power[:, i]/power[:, j])


def stats(delta):
    v = np.abs(delta)
    return dict(n=v.size, mean_abs=float(v.mean()), median_abs=float(np.median(v)),
                p95_abs=float(np.percentile(v, 95)), gt3=float(np.mean(v > 3)))


def center(v):
    # Descriptive sensitivity only. Never used as a deployable calibration.
    return v-np.median(v, axis=0, keepdims=True)


def measured(folder):
    import h5py
    all_csi, all_rssi, centered, by_ap = [], [], [], {}
    for ap, expected in FILES.items():
        path = folder/f'Office_{ap}_user3_w.mat'
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('unexpected H-WILD sample')
        with h5py.File(path) as f:
            raw = f['features_csi'][:].T
            rssi = f['features_rssi'][:].T
            for k in ('features_agc', 'uwb_coordinate_x', 'uwb_coordinate_y'):
                z = f[k][:]
                if z.shape != (1, 1800) or not np.isfinite(z).all():
                    raise ValueError(k)
        if (raw.shape != (1800, 90) or rssi.shape != (1800, 3)
                or not np.isfinite(rssi).all() or np.any(rssi == 0)):
            raise ValueError('incomplete observations')
        c = contrast((raw['real']+1j*raw['imag']).reshape(-1, 3, 30))
        i, j = np.triu_indices(3, 1)
        r = rssi[:, i]-rssi[:, j]
        by_ap[ap] = dict(csi=stats(c), rssi_steps=stats(r), gap=stats(c-r),
                         median_signed_by_pair=np.median(c, axis=0).tolist(),
                         centered=stats(center(c)))
        all_csi.append(c)
        all_rssi.append(r)
        centered.append(center(c))
    c, r = np.vstack(all_csi), np.vstack(all_rssi)
    return dict(rows=len(c), by_ap=by_ap, csi=stats(c), centered=stats(np.vstack(centered)),
                by_pair=[stats(pair) for pair in c.T], rssi_steps=stats(r), gap=stats(c-r))


def simulated(joint):
    manifest = (joint/'inputs/manifest.json').read_bytes()
    if hashlib.sha256(manifest).hexdigest() != PILOT:
        raise ValueError('unexpected pilot')
    raw, aligned, centered = [], [], []
    for item in json.loads(manifest)['pilot']:
        file = item['task'].split(':')[0]+'.npz'
        with np.load(joint/'packets'/file) as z:
            if (z['task'] != item['task'] or z['source'] != item['sha256']
                    or not z['valid'].all() or z['valid'].size != item['links']
                    or int(z['trace_seed']) != 86 or int(z['rays']) != 200000):
                raise ValueError('inconsistent pilot')
            def channels(key):
                h = z[key]
                if h.shape != z['valid'].shape+(2, 1, 242):
                    raise ValueError('bad dimension')
                return contrast(h.reshape(-1, 2, 242)).reshape(z['valid'].shape)
            a, b = channels('raw_csi'), channels('csi')
            np.testing.assert_allclose(b, z['chain_dbm'][..., 0]-z['chain_dbm'][..., 1],
                                       atol=1e-5, rtol=0)
            raw.append(a.ravel())
            aligned.append(b.ravel())
            centered.append(center(b).ravel())
    a, b = np.concatenate(raw), np.concatenate(aligned)
    if len(b) != 7205 or not np.allclose(a, b, atol=1e-5, rtol=0):
        raise ValueError('invalid sample or change in relative gain')
    return dict(raw=stats(a), aligned=stats(b), centered=stats(np.concatenate(centered)),
                max_change=float(np.max(np.abs(b-a))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('office', type=Path)
    parser.add_argument('joint', type=Path)
    args = parser.parse_args()
    print(json.dumps(dict(revision=REV, hwild=measured(args.office), pilot=simulated(args.joint)),
                     indent=2, allow_nan=False))
