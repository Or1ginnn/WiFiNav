"""Estimate AP coordinates from only CSI and receiver poses on the 10-task pilot.

Each (route, radio) is solved independently. No oracle arrival times, floor maps,
AP candidate tables, RSSI, path annotations or TX coordinates enter the fit.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from wifinav_stage1_diagnose import C, RADIO, BINS

K = 2*np.pi*RADIO['center_hz']*RADIO['baseline_m']/C
DZ = RADIO['tx_height_m']-RADIO['rx_height_m']
METHODS = ('wide', 'wide_robust', 'early', 'early_robust')
HALF = 15.


def unit(z):
    a = abs(z)
    if not (np.isfinite(a) & (a > 0)).all():
        raise ValueError('undefined phase')
    return z/a


def phases(h):
    """Original inter-chain cross-power and a simple early peak alternative.

    Select a shared tap, never pick separate arrival times for RX0 and RX1.
    Search 100 ns before the strongest peak in circular time. The absolute
    time offset can vary between packets. An early return can be a reflection.
    """
    if h.shape[1:] != (2, len(BINS)) or not np.isfinite(h).all():
        raise ValueError('expect two RX channels on the pilot bins')
    wide = unit(np.sum(h[:, 1]*h[:, 0].conj(), axis=1))
    size = 4*RADIO['fft_size']
    window = np.kaiser(245, 5.)[BINS+122]
    impulse = np.zeros((len(wide), 2, size), complex)
    impulse[:, :, BINS % size] = h*window
    impulse = np.fft.ifft(impulse, axis=-1)
    power = np.sum(abs(impulse)**2, axis=1)
    strongest = power.argmax(axis=1)
    offsets = np.arange(-32, 1)
    indices = (strongest[:, None]+offsets) % size
    pk = np.take_along_axis(power, indices, axis=1)
    hit = ((pk >= .1*power.max(axis=1)[:, None])
           & (pk >= np.take_along_axis(power, (indices-1) % size, axis=1))
           & (pk >= np.take_along_axis(power, (indices+1) % size, axis=1)))
    row = np.arange(len(wide))
    ix = indices[row, hit.argmax(axis=1)]
    early = unit(impulse[row, 1, ix]*impulse[row, 0, ix].conj())
    return np.column_stack([wide, early])


def expected(xy, yaw, candidates):
    """LOS hypothesis for a horizontal right axis in (Habitat x, -z)."""
    x = candidates[:, 0, None]-xy[:, 0]
    y = candidates[:, 1, None]-xy[:, 1]
    return K*(x*np.cos(yaw)+y*np.sin(yaw))/np.sqrt(x*x+y*y+DZ*DZ)


def scores(xy, yaw, z, candidates):
    # z has a column for each method and each seed. Never mix the seeds.
    scores = []
    scale = 1-np.cos(np.deg2rad(30.))
    for start in range(0, len(candidates), 384):
        ph = expected(xy, yaw, candidates[start:start+384])
        co, si = np.cos(ph), np.sin(ph)
        result = []
        for col in z.T:
            sim = co*col.real+si*col.imag
            result.extend([sim.mean(axis=1), (scale/(scale+1-sim)).mean(axis=1)])
        scores.append(np.stack(result, axis=1))
    return np.vstack(scores)


def square(half, step):
    v = np.arange(-round(half/step), round(half/step)+1)*step
    return np.array(np.meshgrid(v, v)).reshape(2, -1).T


def locate(xy, yaw, z, half=HALF):
    """Offline 2D grid search, with the same known nominal AP height in each method."""
    center = xy.mean(axis=0)
    grid = square(HALF, .30)
    if half > HALF:
        far = square(half, 1.5)
        grid = np.vstack([grid, far[(abs(far) > HALF+1e-8).any(axis=1)]])
    grid += center
    coarse = scores(xy, yaw, z, grid)
    top = grid[coarse.argmax(axis=0)]
    fine = square(.30, .05)
    best = []
    for j, candidate in enumerate(top):
        if (abs(candidate-center) > HALF+1e-8).any():
            pool = candidate + square(1.50, .30)
            pool = pool[np.all(abs(pool-center) <= half+1e-8, axis=1)]
            score = scores(xy, yaw, z[:, j//2:j//2+1], pool)[:, j % 2]
            candidate = pool[score.argmax()]
        pool = candidate + fine
        pool = pool[np.all(abs(pool-center) <= half+1e-8, axis=1)]
        score = scores(xy, yaw, z[:, j//2:j//2+1], pool)[:, j % 2]
        best.append(pool[score.argmax()])
    return np.asarray(best)


def phase_errors(a):
    d = np.abs(np.angle(a[:, :2]*a[:, 2:].conj(), deg=True))
    return {name: dict(n=len(v), p50=float(np.median(v)), p95=float(np.percentile(v, 95)),
                       gt90=int((v > 90).sum())) for name, v in zip(('wide', 'early'), d.T)}


def describe(d):
    return dict(n=len(d), median_m=float(np.median(d)), p90_m=float(np.percentile(d, 90)),
                mean_m=float(np.mean(d)), within1=int((d <= 1).sum()), within2=int((d <= 2).sum()))


def report(rows):
    errors = np.array([r['error_m'] for r in rows])
    diff = np.array([r['drift_m'] for r in rows])
    return {m: dict(seed86=describe(errors[:, 0, j]), seed187=describe(errors[:, 1, j]),
                    both=describe(errors[:, :, j].ravel()), drift=describe(diff[:, j]),
                    improved=int((errors[:, :, j] < errors[:, :, 0]-1e-6).sum()),
                    worse=int((errors[:, :, j] > errors[:, :, 0]+1e-6).sum()))
            for j, m in enumerate(METHODS)}


def run(joint, stage):
    from wifinav_csi_budget import BASE, PILOT
    from wifinav_joint import synth
    from wifinav_stage1_compare import check_saved, check_trace, digest, read
    src, base = joint/'inputs/manifest.json', stage/'compare.json'
    if digest(src) != PILOT or digest(base) != BASE:
        raise ValueError('wrong pilot data')
    pins = json.loads(base.read_text())['trace_sha256']
    records, phasors = [], []
    for item in json.loads(src.read_text())['pilot']:
        name = item['task']
        fn = name.split(':')[0]+'.npz'
        paths = dict(input=joint/'inputs'/fn, fixed=joint/'fixed'/fn, seedfixed=stage/'seedfixed'/fn)
        if any(digest(v) != pins[name][k] for k, v in paths.items()):
            raise ValueError('changed pilot source')
        x = read(paths['input'])
        if name != x['task'] or pins[name]['input'] != item['sha256']:
            raise ValueError('pilot mismatch')
        raw = read(paths['fixed'])
        packets = []
        for kind in ('fixed', 'seedfixed'):
            z = read(paths[kind])
            check_trace(kind, z, raw, item['sha256'], x['trend'].size, RADIO)
            packet = synth(x, z, RADIO)
            if kind == 'fixed':
                check_saved(joint/'packets'/fn, packet)
            if not packet['valid'].all() or not np.array_equal(packet['bins'], BINS):
                raise ValueError('missing links or bins')
            packets.append(packet)
        for ap in range(x['tx'].shape[0]):
            for leg in (0, 1):
                mask = x['route'] == leg
                xy = x['rx'][mask][:, [0, 2]]*[1, -1]
                yaw = packets[0]['baseline_yaw'][mask]
                obs = np.column_stack([phases(p['csi'][mask, ap, :, 0].astype(complex))
                                       for p in packets])
                phasors.append(obs)
                pred = locate(xy, yaw, obs).reshape(2, len(METHODS), 2)
                truth = x['tx'][ap, [0, 2]]*[1, -1]
                records.append(dict(task=name, ap=ap, route=leg, n=len(xy),
                                    outside=bool((abs(truth-xy.mean(axis=0)) > HALF).any()),
                                    error_m=np.linalg.norm(pred-truth, axis=2).tolist(),
                                    drift_m=np.linalg.norm(pred[0]-pred[1], axis=1).tolist(),
                                    estimate_xy=pred.tolist(), target_xy=truth.tolist()))
    obs = np.vstack(phasors)
    if len(obs) != 7205 or len(records) != 30:
        raise ValueError('pilot coverage changed')
    return dict(pilot=PILOT, source=BASE, seeds=[86, 187], methods=METHODS,
                phase=phase_errors(obs), outside=sum(r['outside'] for r in records),
                all_routes=report(records), shortest=report([r for r in records if r['route'] == 0]),
                alternate=report([r for r in records if r['route'] == 1]), records=records)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ['joint', 'stage', 'output']:
        cli.add_argument(key, type=Path)
    args = cli.parse_args()
    result = run(args.joint, args.stage)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    print(result['phase'], 'outside', result['outside'])
    for group in ['all_routes', 'shortest', 'alternate']:
        print(group)
        for label, row in result[group].items():
            print(label, row['both'], 'drift', round(row['drift']['median_m'], 3),
                  'improved/worse', row['improved'], row['worse'])
