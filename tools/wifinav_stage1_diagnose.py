"""Recheck the frozen two-orientation pilot from its taps, independently of synth()."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


C = 299792458.
RADIO = json.loads((Path(__file__).resolve().parents[1] /
                    'configs/wireless/go2_ax210_vht80_pilot.json').read_text())
BINS = np.concatenate([np.arange(lo, hi+1) for lo, hi in RADIO['active_ranges_inclusive']])
HZ = RADIO['center_hz'] + BINS * RADIO['bandwidth_hz'] / RADIO['fft_size']
TOL_M = .001
TOL_VECTOR = .01


def replay(taps, offsets, right, turn):
    """Rebuild both chain responses at absolute tone frequencies in AP-major order."""
    a, b, tau, theta, phi = taps.T
    phi = phi + turn
    vectors = np.column_stack((np.sin(theta)*np.cos(phi), np.sin(theta)*np.sin(phi)))
    c, s = np.cos(turn), np.sin(turn)
    axes = right @ np.array([[c, s], [-s, c]])
    projection = (vectors * np.repeat(axes, np.diff(offsets), axis=0)).sum(axis=1)
    delays = tau[:, None] + projection[:, None] * np.array([.5, -.5]) * RADIO['baseline_m']/C
    h = np.empty((len(right), 2, len(HZ)), complex)
    for k, (lo, hi) in enumerate(zip(offsets, offsets[1:])):
        wave = np.exp(-2j*np.pi*delays[lo:hi, :, None]*HZ)
        h[k] = np.einsum('p,prf->rf', a[lo:hi]+1j*b[lo:hi], wave)
    return h


def cross(h):
    out = np.sum(h[:, 1]*h[:, 0].conj(), axis=-1)
    if not np.all(np.isfinite(out) & (abs(out) > 0)):
        raise ValueError('undefined inter-chain phase')
    return out


def difference(a, b):
    return abs(np.angle(a*b.conj(), deg=True))


def inspect(x, z, p, rotated):
    n, m = x['trend'].shape
    angle = np.pi/2 if rotated else 0.
    if (bool(z['rotate']) != rotated or bool(p['rotated']) != rotated or
            z['quality'] != p['quality'] or z['carrier'] != RADIO['center_hz'] or
            json.loads(str(p['profile'])) != RADIO or not np.array_equal(p['bins'], BINS) or
            not all(np.array_equal(v, p[k]) for k, v in x.items())):
        raise ValueError('input, geometry, orientation or waveform mismatch')
    taps, ptr = z['taps'], z['offsets']
    count = np.diff(ptr)
    if (ptr.shape != (n*m+1,) or ptr[0] != 0 or ptr[-1] != len(taps) or
            np.any(count < 1) or not np.array_equal(count, p['paths'].T.ravel()) or
            not np.array_equal(z['through'], p['through'].T.ravel()) or
            not np.all(np.isfinite(taps)) or not p['valid'].all()):
        raise ValueError('incomplete pilot or path order mismatch')

    # Habitat x,y,z -> GLB x,-z,y. Undo the scene rotation on the arrival vector.
    delta = (x['tx'][:, None] - x['rx']).reshape(-1, 3)[:, [0, 2, 1]] * [1, -1, 1]
    distance = np.linalg.norm(delta, axis=1)
    a, b, t, theta, phi = taps.T
    phi = phi - angle
    direction = np.column_stack((np.sin(theta)*np.cos(phi), np.sin(theta)*np.sin(phi), np.cos(theta)))
    index = np.repeat(np.arange(n*m), count)
    excess = t*C - distance[index]
    if excess.min() < -TOL_M:
        raise ValueError('path shorter than endpoint distance')
    straight = (abs(excess) <= TOL_M) & (
        np.linalg.norm(direction - (delta/distance[:, None])[index], axis=1) <= TOL_VECTOR)
    energy = a*a + b*b
    strongest = np.array([i+np.argmax(energy[i:j]) for i, j in zip(ptr, ptr[1:])])
    summed = np.add.reduceat(energy, ptr[:-1])
    target = 10**((x['trend'] - x['powers']).T.ravel()/10)
    correction = 10*np.log10(target/summed)
    np.testing.assert_allclose(summed, p['tap_energy'].T.ravel(), rtol=1e-12, atol=0)
    np.testing.assert_allclose(correction, p['correction_db'].T.ravel(), rtol=0, atol=1e-10)

    tangent = x['edge_end'] - x['edge_start']
    right = -tangent[:, [2, 0]]
    if rotated:
        right = right[:, ::-1] * [-1, 1]
    right /= np.linalg.norm(right, axis=1)[:, None]
    np.testing.assert_allclose(right, np.column_stack((np.cos(p['baseline_yaw']),
                                                      np.sin(p['baseline_yaw']))), atol=1e-12, rtol=0)
    right = np.tile(right, (m, 1))
    h = replay(taps, ptr, right, 0.)
    metrics = {}
    for key, model in [('raw_csi', h), ('csi', h*np.sqrt(target/summed)[:, None, None])]:
        saved = p[key].transpose(1, 0, 2, 3, 4).reshape(n*m, 2, len(HZ)).astype(complex)
        relative = np.linalg.norm(saved-model, axis=(1, 2))/np.linalg.norm(model, axis=(1, 2))
        if not np.all(relative < 1e-6):
            raise ValueError('complex replay mismatch')
        metrics[key+'_relative_l2'] = relative
    if not rotated:
        metrics['frozen_turn_deg'] = difference(cross(h), cross(replay(taps, ptr, right, np.pi/2)))
    # Negative control: assign endpoint distances in sample-major order to AP-major taps.
    wrong = distance.reshape(m, n).T.ravel()
    return dict(correction=correction, count=count, through=z['through'], phase=cross(saved),
                shortest_excess_m=np.minimum.reduceat(excess, ptr[:-1]),
                wrong_order_short=np.minimum.reduceat(t*C, ptr[:-1]) < wrong-TOL_M,
                straight=np.logical_or.reduceat(straight, ptr[:-1]),
                straight_gt20=np.add.reduceat(energy*straight, ptr[:-1]) > 100*target,
                indirect_gt20=np.add.reduceat(energy*~straight, ptr[:-1]) > 100*target,
                strongest_indirect_gt20=(~straight[strongest]) & (energy[strongest] > 100*target),
                length=t[strongest]*C, vector=direction[strongest], **metrics)


def summary(x, y):
    d, r = x['correction'], y['correction']
    high, low = d > 20, d < -20
    large = high | low
    changed = ((abs(x['length']-y['length']) > TOL_M) |
               (np.linalg.norm(x['vector']-y['vector'], axis=1) > TOL_VECTOR))
    phase = difference(x['phase'], y['phase'])

    def group(mask):
        v = phase[mask]
        if not len(v):
            return dict(n=0)
        return dict(n=len(v), median_deg=float(np.median(v)), p95_deg=float(np.percentile(v, 95)),
                    gt90=int((v > 90).sum()))

    def audit(z):
        return dict(straight=int(z['straight'].sum()), min_excess_m=float(z['shortest_excess_m'].min()),
                    short_if_wrong_order=int(z['wrong_order_short'].sum()),
                    **{k+'_max': float(z[k].max()) for k in ('raw_csi_relative_l2', 'csi_relative_l2')})

    return dict(links=len(d), original=audit(x), rotated=audit(y),
                correction_db=dict(abs_gt20=int(large.sum()), min=float(d.min()), max=float(d.max()),
                    down_gt20=int(low.sum()), straight_alone_gt20=int(x['straight_gt20'].sum()),
                    indirect_alone_gt20=int(x['indirect_gt20'].sum()),
                    strongest_indirect_alone_gt20=int(x['strongest_indirect_gt20'].sum()),
                    up_gt20=int(high.sum()), up_single=int((high & (x['count'] == 1)).sum()),
                    up_repaired=int((high & x['through']).sum()), both_down=int((low & (r < -20)).sum()),
                    both_up=int((high & (r > 20)).sum()),
                    opposite=int((large & (abs(r) > 20) & (d*r < 0)).sum())),
                phase=dict(frozen_turn_max_deg=float(x['frozen_turn_deg'].max()),
                           retraced=group(np.ones(len(d), bool)), strongest_changed=group(changed),
                           strongest_matched=group(~changed), correction_le20=group(~large)))


def diagnose(root):
    pilot = json.loads((root/'inputs/manifest.json').read_text())['pilot']
    paired, tasks = [[], []], {}
    for item in pilot:
        task = item['task']
        name = task.split(':')[0]+'.npz'
        src = root/'inputs'/name
        if hashlib.sha256(src.read_bytes()).hexdigest() != item['sha256'] or task in tasks:
            raise ValueError('wrong or duplicate input')
        with np.load(src) as data:
            x = dict(data)
        if any(not np.array_equal(x[k], item[k]) for k in ('task', 'tx', 'powers', 'sites')):
            raise ValueError('manifest mismatch')
        for i, (trace, packet) in enumerate([('fixed', 'packets'), ('rotfixed', 'packets90')]):
            with np.load(root/trace/name) as data, np.load(root/packet/name) as file:
                z, p = dict(data), dict(file)
            if z['source'] != item['sha256'] or p['source'] != item['sha256']:
                raise ValueError('unpaired trace or packet')
            if not i:
                origin = z
            if any(not np.array_equal(z[k], origin[k]) for k in ('quality', 'faces', 'seed', 'rays')):
                raise ValueError('different geometry or solver parameters')
            paired[i].append(inspect(x, z, p, bool(i)))
        tasks[task] = summary(*(rows[-1] for rows in paired))
    total = summary(*({k: np.concatenate([r[k] for r in rows]) for k in rows[0]} for rows in paired))
    return dict(total=total, tasks=tasks, tolerance_m=TOL_M, unit_vector_tolerance=TOL_VECTOR,
                scope='Straight includes through-wall propagation. Other paths lack interaction labels. '
                      'Energy groups overlap. Rotation tests numerical consistency, not measured accuracy.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, nargs='?', default=Path('runtime/reports/wifinav_joint_20261226'))
    parser.add_argument('output', type=Path, nargs='?',
                        default=Path('runtime/reports/wifinav_stage1_20261226/diagnose.json'))
    args = parser.parse_args()
    result = diagnose(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    print(json.dumps(result['total'], indent=2))
