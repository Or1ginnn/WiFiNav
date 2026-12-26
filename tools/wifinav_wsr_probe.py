"""Prepare and evaluate the 5.54 GHz Harvard WSR LOS probe. No fitted map values."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

REV = '7c8cb67c8dff9553e39f65552c0de4bf427ba42c'
LIST_SHA256 = '6db4f4cd1699332df57592311d7ace5208a476c032b717b73124d4fab411149b'
MACS = {2: '00216a3f175a', 3: '00216a30d23c', 4: '00216ab26efa'}
FC = 5.54e9
TONES = np.r_[np.arange(-28, 0, 2), -1, np.arange(1, 28, 2), 28]
F = TONES * 312500.
C = 299792458.
N = 48


def decode(raw):
    """WSR's 38-byte CSI header, one stream, three RX chains, Intel 5300."""
    complete, tail = divmod(len(raw), 233)
    packet = np.frombuffer(raw, 'u1', count=233*complete).reshape(-1, 233)
    q = packet[:, 3:]
    if (not complete or (packet[:, :3] != [0, 231, 187]).any()
            or (q[:, 8:10] != [3, 1]).any() or (q[:, 16:18] != [192, 0]).any()
            or (q[:, 18:20] != [1, 1]).any() or (q[:, 15] & 3).any()):
        raise ValueError('unexpected WSR 20 MHz packet or antenna mapping')
    sec = q[:, 20:28].copy().view('<u4')
    if (sec[:, 1] >= 1e6).any():
        raise ValueError('invalid receive clock')
    t = sec @ [1., 1e-6]
    mac = q[:, 28:34]
    tx = np.zeros(complete, int)
    for k, addr in MACS.items():
        tx[(mac == np.frombuffer(bytes.fromhex(addr), 'u1')).all(axis=1)] = k
    if not tx.all():
        raise ValueError('unknown transmitter')
    r = q[:, 10:13]
    rss = 10*np.log10(np.where(r > 0, 10.**(r/10.), 0.).sum(axis=1)) - 44 - q[:, 14]
    # Each subcarrier starts with 3 padding bits, then signed 8-bit IQ for A/B/C.
    start = np.arange(30)*51 + 3
    def iq(bit):
        byte, shift = divmod(bit, 8)
        word = q[:, 38+byte].astype(np.uint16) | (q[:, 39+byte].astype(np.uint16) << 8)
        return (word >> shift).astype('u1').view('i1').astype(float)
    h = iq(start) + 1j*iq(start+8)
    if not np.isfinite(rss).all():
        raise ValueError('RSSI missing')
    return t, tx, rss, h, tail, int((r.argmax(axis=1) == 0).sum())


def align(pose, times):
    """Allow only short, bracketed interpolation within the RX clock."""
    p = pose[pose[:, 0].argsort(kind='stable')]
    i = np.clip(np.searchsorted(p[:, 0], times), 1, len(p)-1)
    dt = p[i, 0]-p[i-1, 0]
    inside = (times >= p[0, 0]) & (times <= p[-1, 0])
    valid = inside & (dt > 0) & (dt <= .020)
    xyz = np.column_stack([np.interp(times, p[:, 0], col) for col in p[:, 1:].T])
    return valid, xyz, int(inside.sum()), int((np.diff(pose[:, 0]) < 0).sum())


def surfaces(shift=0.):
    """Axis-aligned approximation to Dataset-1.png. No fitted RF observations."""
    # Digitised fiducials from the authors' floor map. Door on +X stays open.
    left, right = -6.1, 3.35 + shift
    top, end = -5.4, 4.5
    walls = []
    def add(vertices):
        walls.append(dict(xyz=vertices, eps_r=5.31, sigma=.1, thickness=.12))
    for x, y, u, v in [(top,left,top,right), (top,right,end,right),
                       (end,right,end,.6), (end,-.6,end,-4.), (end,-4.,1.5,-4.),
                       (1.5,-4.,1.5,left), (1.5,left,top,left)]:
        add([[x,y,0], [u,v,0], [u,v,3], [x,y,3]])
    for z in (0, 3):
        add([[top,left,z], [end,left,z], [end,right,z], [top,right,z]])
    return walls


def prepare(root):
    out = root/'scenes'
    out.mkdir(exist_ok=True)
    sources = {}
    if hashlib.sha256((root/'files.tsv').read_bytes()).hexdigest() != LIST_SHA256:
        raise ValueError('unexpected source manifest for '+REV)
    for line in (root/'files.tsv').read_text().splitlines():
        digest, name = line.split()
        file = root/'raw'/name
        raw = file.read_bytes()
        if hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest() != digest:
            raise ValueError(f'input mismatch {name}')
        sources.setdefault(file.parent, []).append(file)
    if len(sources) != 20:
        raise ValueError('expected two configurations and ten tracks each')
    summary = []
    for setting in 'AB':
        tracks = {k: [] for k in MACS}
        fixed = None
        for loc in range(1, 11):
            files, = [files for folder, files in sources.items()
                      if folder.name.endswith(f'_{setting}_L{loc}')]
            data, = [f for f in files if f.suffix == '.dat']
            csv, = [f for f in files if f.suffix == '.csv']
            ref, = [f for f in files if f.suffix == '.json']
            if csv.stem != data.stem.replace('csi_rx_', 'rx_trajectory_')+'_':
                raise ValueError('capture time mismatch')
            cfg = json.loads(ref.read_text())
            txs = {k: [cfg['true_tx_positions']['value'][f'tx{k}']['position'][a]
                       for a in 'xyz'] for k in MACS}
            if (cfg['channel']['value'] != 108 or cfg['true_rx_position']['value'] != loc
                    or (fixed is not None and txs != fixed)):
                raise ValueError(f'channel or position mismatch in {ref}')
            fixed = txs
            t, tx, r, h, tail, main = decode(data.read_bytes())
            pose = np.loadtxt(csv, delimiter=',', usecols=range(5))
            pose[:, 0] += pose[:, 1]*1e-9
            ok, xyz, inside, backwards = align(pose[:, [0, 2, 3, 4]], t)
            summary.append(dict(group=setting, loc=loc, complete=len(t), tail_bytes=tail,
                                inside=inside, matched=int(ok.sum()), strongest_a=main,
                                reversals=backwards, file=data.name))
            for k in MACS:
                valid = np.flatnonzero(ok & (tx == k))
                if len(valid) < N:
                    raise ValueError(f'insufficient matches {data} {k} {len(valid)}')
                ids = valid[t[valid].argsort()][np.linspace(0, len(valid)-1, N).round().astype(int)]
                tracks[k].append((xyz[ids], r[ids], h[ids], t[ids], ids, np.full(N, loc)))
        for k in MACS:
            x, r, h, times, ids, locs = map(np.concatenate, zip(*tracks[k]))
            label = f'{setting}{k}'
            np.savez_compressed(out/(label+'.npz'), xyz=x, r=r, h=h, time=times, ids=ids, loc=locs)
            for tag, shift in [('', 0.), ('shift_', .05)]:
                scene = dict(fc_hz=FC, offset_hz=F.tolist(), tx=fixed[k], rx=x.tolist(),
                             tx_dbm=0., tx_power_known=False, walls=surfaces(shift))
                (out/(tag+label+'.json')).write_text(json.dumps(scene)+'\n')
    (root/'audit.json').write_text(json.dumps(summary, indent=2)+'\n')
    print({k: sum(row[k] for row in summary) for k in
           ['complete', 'inside', 'matched', 'strongest_a', 'reversals']})


def power(h):
    return 10*np.log10(np.mean(np.abs(h)**2, axis=1))


def feature(h):
    # Remove packet gain, not multipath. Raw 5300 zero bins carry no phase.
    amplitude = np.abs(h)
    return 20*np.log10(np.maximum(1e-8, amplitude))-power(h)[:, None]


def curvature(h):
    # Equal frequency spacing (2.5 MHz legs) removes common and linear phase.
    i = np.arange(len(TONES)-8)
    i = i[(TONES[i+4]-TONES[i] == 8) & (TONES[i+8]-TONES[i+4] == 8)]
    return h[:, i]*h[:, i+8]*h[:, i+4].conj()**2


def spread(h):
    """Median across packets of within-CSI amplitude spread on available tones."""
    amp = 20*np.log10(np.where(abs(h) == 0, np.nan, abs(h)))
    return float(np.median(np.nanstd(amp, axis=1)))


def metrics(y, meas, h, offset):
    predicted = power(h)+offset
    residual = predicted-y
    amp = abs(feature(h)-feature(meas))
    phase = curvature(h)*curvature(meas).conj()
    mask = abs(phase) > 0
    err = abs(np.angle(phase[mask], deg=True))
    # Only the real recording determines which tone observations are missing.
    if np.any((abs(curvature(meas)) > 0) & ~mask):
        raise ValueError('missing simulated phase')
    return dict(n=len(y), mae_db=float(np.mean(abs(residual))),
                p90_db=float(np.percentile(abs(residual), 90)),
                track_mae_db=float(np.mean(abs(residual.reshape(-1, N).mean(axis=1)))),
                tone_mae_db=float(np.mean(amp[abs(meas) > 0])),
                phase_mae_deg=float(err.mean()), phase_p95_deg=float(np.percentile(err, 95)),
                phase_n=len(err), tones_n=int((abs(meas) > 0).sum()),
                spread_db=spread(np.where(abs(meas) > 0, h, 0)),
                measured_spread_db=spread(meas))


def verified(root, key, method, shifted=False):
    stem = ('shift_' if shifted else '')+key
    raw = (root/'scenes'/(stem+'.json')).read_bytes()
    cfg = json.loads(raw)
    if cfg['fc_hz'] != FC or not np.array_equal(cfg['offset_hz'], F):
        raise ValueError('unexpected frequency')
    if method in ('friis', 'constant'):
        distance = np.linalg.norm(np.subtract(cfg['rx'], cfg['tx']), axis=1)[:, None]
        h = C/(4*np.pi*FC*distance)*np.exp(-2j*np.pi*distance*(FC+F)/C)
        return (np.ones_like(h) if method == 'constant' else h), np.ones(len(h), int)
    with np.load(root/method/(stem+'.npz')) as z:
        if str(z['scene_sha256']) != hashlib.sha256(raw).hexdigest():
            raise ValueError('wrong scene '+str(key))
        h, count = z['h'].astype(complex), z['count']
        if (h.shape != (len(cfg['rx']), len(F)) or count.shape != (len(h),)
                or not np.all(count > 0) or not np.isfinite(h).all()
                or not np.all(np.abs(h) > 0)):
            raise ValueError(f'incomplete {method} {stem}')
        return h, count


def score(root):
    keys = [f'{s}{k}' for s in 'AB' for k in MACS]
    y, meas, loc = [], [], []
    for key in keys:
        with np.load(root/'scenes'/(key+'.npz')) as rec:
            scene = json.loads((root/'scenes'/(key+'.json')).read_bytes())
            if not np.array_equal(scene['rx'], rec['xyz']):
                raise ValueError('RX coordinate mismatch')
            np.testing.assert_array_equal(rec['loc'], np.arange(1, 11).repeat(N))
            y.append(rec['r'])
            meas.append(rec['h'])
            loc.append(rec['loc'])
    y, meas = np.vstack(y), np.stack(meas)
    fit = np.flatnonzero(loc[0] <= 5)
    test = np.flatnonzero(loc[0] >= 6)
    audit = json.loads((root/'audit.json').read_text())
    results = dict(rev=REV, order=keys, methods={}, diagnostics={}, raw_totals={
        field: sum(r[field] for r in audit) for field in
        ('complete', 'tail_bytes', 'inside', 'matched', 'strongest_a', 'reversals')})
    models = ['constant', 'friis', 'sionna', 'witwin', 'witwin_iso', 'nimbus']
    if (root/'vct_kernel').is_dir():
        models.append('vct_kernel')
    ref, ref_count = map(np.stack, zip(*(verified(root, k, 'nimbus') for k in keys)))
    for method in models:
        h, count = map(np.stack, zip(*(verified(root, k, method) for k in keys)))
        changed = np.stack([verified(root, k, method, True)[0] for k in keys])
        residual = y-power(h.reshape(-1, len(F))).reshape(y.shape)
        offset = np.median(residual[:, fit], axis=1)
        # Leave all packets from one full RX track out, never split one track.
        loo = []
        for held in range(1, 11):
            select = loc[0] == held
            calibration = np.median(residual[:, ~select], axis=1, keepdims=True)
            loo.append(abs(residual[:, select]-calibration))
        def evaluate(idx, pred, calibration):
            return metrics(y[idx][:, test].ravel(), meas[idx][:, test].reshape(-1, 30),
                           pred[idx][:, test].reshape(-1, 30), np.repeat(calibration, len(test)))
        all_keys = np.arange(len(keys))
        result = dict(calibration_db=offset.tolist(),
                      heldout=evaluate(all_keys, h, offset),
                      loo_mae_db=float(np.mean(loo)),
                      per_site={k: evaluate([i], h, offset[i:i+1]) for i, k in enumerate(keys)},
                      transfer=evaluate([3, 4, 5], h, offset[:3]),
                      transfer_mae_db_by_tx=[evaluate([j+3], h, offset[j:j+1])['mae_db']
                                             for j in range(3)],
                      wall_shift=evaluate(all_keys, changed, offset))
        results['methods'][method] = result
        if method in models[2:]:
            def p(a):
                return power(a.reshape(-1, 30))
            delta = abs(p(changed)-p(h))
            results['diagnostics'][method] = dict(
                paths=int(count.sum()), same_path_counts=int((ref_count == count).sum()),
                avg_power_diff_cone_db=float(abs(p(ref)-p(h)).mean()),
                p95_power_shift_db=float(np.percentile(delta, 95)),
                avg_power_shift_db=float(delta.mean()), n=len(delta))
            if method == 'sionna':
                other, paths = map(np.stack, zip(*(verified(root, k, 'seed731') for k in keys)))
                results['seed_check'] = dict(n=int(count.size), changed=int((paths != count).sum()),
                                             max_abs_h=float(abs(other-h).max()),
                                             max_power_db=float(abs(p(other)-p(h)).max()))
    (root/'results.json').write_text(json.dumps(results, indent=2, allow_nan=False)+'\n')
    for k, row in results['methods'].items():
        print(k, *(round(row['heldout'][m], 5) for m in
                   ['mae_db', 'track_mae_db', 'tone_mae_db', 'phase_mae_deg']),
              'transfer', round(row['transfer']['mae_db'], 5),
              'shift', round(row['wall_shift']['mae_db'], 5))
    print(results['diagnostics'])
    return results


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare', 'score'))
    p.add_argument('root', type=Path)
    args = p.parse_args()
    (prepare if args.action == 'prepare' else score)(args.root)
