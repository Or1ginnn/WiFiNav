"""Why the two frozen AP0 shortest routes hit the search bounds.

Offline-only diagnostic. Component removal is an oracle sensitivity check,
never a replacement channel. The straight term can itself transmit through walls.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from wifinav_ap_phase_pilot import expected, locate, phases, scores
from wifinav_csi_path_audit import classify, rows
from wifinav_csi_repeat import CONFIRM, PILOT, digest, read, weighted, synth, RADIO
from wifinav_stage1_diagnose import BINS

TASKS = ('DYehNKdT76V.L2:4', '5cdEh9F2hJL.L1:15')


def histories(groups, table, i):
    """Identify the first occurrence of each selected tap by exact solver values."""
    lo, hi = table['offsets'][i:i+2]
    originals = {}
    for g in groups:
        for tap, _, kinds, _ in g[i]:
            if 1 in kinds or 8 in kinds:
                originals.setdefault(tuple(tap), kinds)
    return [b'']+[originals[tuple(t)] for t in table['taps'][lo+1:hi]]


def peak_offset(h, t0):
    """Signed circular lag of the frozen early peak relative to the straight delay."""
    size = 4*RADIO['fft_size']
    impulse = np.zeros((len(h), 2, size), complex)
    impulse[:, :, BINS % size] = h*np.kaiser(245, 5.)[BINS+122]
    impulse = np.fft.ifft(impulse, axis=-1)
    power = np.sum(abs(impulse)**2, axis=1)
    candidates = (power.argmax(axis=1)[:, None]+np.arange(-32, 1)) % size
    local = ((power >= np.roll(power, 1, axis=1)) & (power >= np.roll(power, -1, axis=1))
             & (power >= power.max(axis=1, keepdims=True)*.1))
    hits = np.take_along_axis(local, candidates, axis=1)
    ix = candidates[np.arange(len(h)), hits.argmax(axis=1)]
    cross = impulse[np.arange(len(h)), 1, ix]*impulse[np.arange(len(h)), 0, ix].conj()
    np.testing.assert_allclose(cross/abs(cross), phases(h)[:, 1], atol=1e-10)
    dt = .25/RADIO['bandwidth_hz']
    return ((ix*dt-t0+size*dt/2) % (size*dt)-size*dt/2)*1e9


def evidence(xy, yaw, obs, truth, est):
    scale = 1-np.cos(np.deg2rad(30.))
    candidates = np.stack((truth, est))
    ph = expected(xy, yaw, candidates)
    local = scale/(scale+1-np.real(obs*np.exp(-1j*ph)))
    np.testing.assert_allclose(local.mean(axis=1), scores(xy, yaw, obs[:, None], candidates)[:, 1])
    residual = np.abs(np.angle(obs*np.exp(-1j*ph[0]), deg=True))
    return local[1]-local[0], residual, local.mean(axis=1)


def probe(joint, cap, task, arm, ref, pins):
    file = task.split(':')[0]+'.npz'
    x = read(joint/'inputs'/file)
    sig = digest(joint/'inputs'/file)
    cached = read(cap/'fit'/str(arm[0])/file)
    if cached['source'] != sig or not np.array_equal(cached['seeds'], arm) or x['task'] != task:
        raise ValueError('unexpected input')
    groups = []
    for seed in arm:
        name = str(seed)+'/'+file
        if digest(cap/name) != pins[name]:
            raise ValueError('changed capture')
        q = read(cap/name)
        if q['source'] != sig or q['seed'] != seed:
            raise ValueError('unexpected metadata')
        groups.append(rows(q, q['primary']))
    m = np.flatnonzero(x['route'] == 0)
    xy = x['rx'][m][:, [0, 2]]*[1, -1]
    truth = x['tx'][0, [0, 2]]*[1, -1]
    z = weighted(dict(read(joint/'fixed'/file), **cached), 'late_field')
    ptr, t = z['offsets'], z['taps']
    energy = np.sum(t[:, :2]**2, axis=1)
    strongest = np.array([i+energy[i:j].argmax() for i, j in zip(ptr[m], ptr[m+1])])
    types = [histories(groups, cached, i) for i in m]
    winner = [tags[k] for tags, k in zip(types, strongest-ptr[m])]
    top = np.array([classify(k) for k in winner])
    straight = energy[ptr[m]]/np.add.reduceat(energy, ptr[:-1])[m]
    excess = (t[strongest, 2]-t[ptr[m], 2])*1e9
    obs = []
    controls = ('all', 'straight_only', 'remove_diffracting', 'remove_pure_reflections',
                'remove_late', 'remove_near_indirect')
    for condition in controls:
        taps = t.copy()
        if condition != 'all':
            for i, tags in zip(m, types):
                for k, history in enumerate(tags[1:], start=ptr[i]+1):
                    late = t[k, 2]-t[ptr[i], 2] >= 1/RADIO['bandwidth_hz']
                    drop = {'straight_only': True, 'remove_diffracting': 8 in history,
                            'remove_pure_reflections': 8 not in history,
                            'remove_late': late, 'remove_near_indirect': not late}
                    if drop[condition]:
                        taps[k, :2] = 0
        p = synth(x, dict(z, taps=taps), RADIO)
        h = p['csi'][m, 0, :, 0].astype(complex)
        if condition == 'all':
            lag = peak_offset(h, t[ptr[m], 2])
            rssi = p['aligned_dbm'][m, 0].copy()
        obs.append(phases(h)[:, 1])
    yaw = p['baseline_yaw'][m]
    est = locate(xy, yaw, np.stack(obs, axis=1), half=60.)[1::2]
    errors = np.linalg.norm(est-truth, axis=1)
    np.testing.assert_allclose(errors[0], ref, atol=1e-6, rtol=0)
    gain, delta, score = evidence(xy, yaw, obs[0], truth, est[0])
    def describe(mask):
        if not mask.any():
            return dict(n=0)
        return dict(n=int(mask.sum()), score_gain=float(gain[mask].sum()/len(m)),
                    median_phase_err_deg=float(np.median(delta[mask])),
                    median_rssi_dbm=float(np.median(rssi[mask])),
                    median_peak_lag_ns=float(np.median(lag[mask])))
    return dict(task=task, arm=arm.tolist(), n=len(m), route_length_m=float(np.sum(x['step'][m])),
                span_m=np.ptp(xy, axis=0).tolist(), displacement_m=float(np.linalg.norm(xy[-1]-xy[0])),
                tx_distance_to_center_m=float(np.linalg.norm(truth-xy.mean(axis=0))),
                tx_relative_to_center_m=(truth-xy.mean(axis=0)).tolist(),
                estimate_relative_to_center_m=(est[0]-xy.mean(axis=0)).tolist(),
                direct_power_fraction_median=float(np.median(straight)),
                nominal_height_error_m=float(np.median(x['tx'][0, 1]-x['rx'][m, 1])-1.),
                strongest_excess_ns_p50_p90=np.percentile(excess, [50, 90]).tolist(),
                path_types=dict(Counter(top.tolist())),
                winning_paths_with_through_event=int(sum(4 in k for k in winner if k)),
                by_type={k: describe(top == k) for k in sorted(set(top.tolist()))},
                near_peak=describe(abs(lag) < 12.5), late_peak=describe(lag >= 12.5),
                premature_peak=describe(lag <= -12.5), all=describe(np.ones(len(m), bool)),
                scores_true_and_estimate=score.tolist(),
                oracle_ablation_m=dict(zip(controls, errors.tolist())))


def run(joint, cap):
    if digest(joint/'inputs/manifest.json') != PILOT:
        raise ValueError('changed tasks')
    baseline = json.loads((cap/'fit/confirm0.json').read_text())
    pins = {f: h for h, f in (l.split() for l in (cap/'results.sha256').read_text().splitlines())}
    if baseline['fresh'] != digest(cap/'results.sha256'):
        raise ValueError('different seed run')
    cases = {r['task']: r['errors'] for r in baseline['modes']['late_field']['routes']
             if r['ap'] == 0 and r['leg'] == 0}
    return [probe(joint, cap, key, arm, cases[key][i], pins)
            for key in TASKS for i, arm in enumerate(CONFIRM[0].T)]


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for k in ('joint', 'cap', 'out'):
        cli.add_argument(k, type=Path)
    args = cli.parse_args()
    result = run(args.joint, args.cap)
    with args.out.open('x') as out:
        json.dump(result, out, indent=2, allow_nan=False)
