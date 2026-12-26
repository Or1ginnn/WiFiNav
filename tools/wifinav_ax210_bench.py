"""Held-out common-input RX phase experiment, 4TU ch44. No AP locations."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from wifinav_rx_calibration import (Layout, fit_reference, relative, residual,
                                    quantiles, simulate_reference_noise)

BINS = tuple(np.r_[-28:0, 1:29])
LAYOUT = Layout('4TU-v4-ch44-same-input-AX210-0-1', 5220000000, 20000000, BINS)


def continuity(z, ns):
    """Preserve initial branch, reset at gaps. No absolute phase or pose oracle.

    This is only a bench diagnostic. Over the air a true channel can change.
    """
    t = np.diff(ns)
    if z.ndim != 2 or len(ns) != len(z) or np.any(t <= 0):
        raise ValueError('paired CSI must be time ordered')
    cos = (z[1:]*z[:-1].conj()).real.mean(axis=1)
    flips = (cos < -.90) & (t <= 5000000)
    sign = np.r_[1, np.where(flips, -1, 1)].cumprod()
    anchors = np.maximum.accumulate(np.r_[0, np.where(t > 5000000, np.arange(1, len(z)), 0)])
    return sign*sign[anchors], int(flips.sum())


def read(path):
    with np.load(path, allow_pickle=False) as f:
        if (f['channel'] != 44 or f['bandwidth_mhz'] != 20
                or not np.array_equal(f['subcarrier_idx'], BINS)):
            raise ValueError('layout mismatch')
        t, keys, warm, h = (f[k] for k in ('timestamp_ns', 'meta_id', 'warmup', 'csi'))
    groups = []
    for key in np.unique(keys):
        idx = np.flatnonzero(keys == key)
        idx = idx[np.argsort(t[idx])]
        if not np.all(warm[idx] == warm[idx[0]]) or np.any(np.diff(t[idx]) <= 0):
            raise ValueError('mixed or unordered record')
        groups.append((str(key), bool(warm[idx[0]]), t[idx], h[idx]))
    return sorted(groups, key=lambda row: row[2][0])


def stats(segments):
    zz = np.concatenate([s['z'] for s in segments])
    out = dict(frames=len(zz), blocks=len(segments), missing=int((zz == 0).sum()),
               transitions=sum(s['transitions'] for s in segments),
               negative_starts=sum(bool(s['negative'][0]) for s in segments),
               negative_frames=sum(int(s['negative'].sum()) for s in segments))
    for key in ('z', 'scalar', 'tone', 'tracked', 'known_input'):
        a = np.concatenate([s[key] for s in segments])
        out[key] = residual(a)
        out[key]['over90'] = int((a.real < 0).sum())
        out[key]['packet_mean'] = residual(a.mean(axis=1))
    return out


def anchor_test(segments):
    """Reserve 32 known-input packets at each burst start. Do not score them."""
    values, unanchored, fixed, total, anchored = [], [], [], 0, 0
    for s in segments:
        total += max(0, len(s['z'])-32)
        gaps = np.flatnonzero(np.diff(s['ns']) > 5000000)
        end = gaps[0]+1 if len(gaps) else len(s['z'])
        if end <= 32:
            continue
        initial = s['tracked'][:32].mean().real
        if abs(initial) < .9:
            continue
        values.append(s['tracked'][32:end]*np.sign(initial))
        unanchored.append(s['tracked'][32:end])
        fixed.append(s['tone'][32:end])
        anchored += 1
    out = dict(available=total, blocks=anchored, scored=0)
    if values:
        v = np.concatenate(values)
        out.update(scored=len(v), residual=residual(v), over90=int((v.real < 0).sum()),
                   tracked=residual(np.concatenate(unanchored)), tone=residual(np.concatenate(fixed)))
    return out


def across_break(path, profile):
    """Hold the last known branch of a warmup over the following recording gap."""
    pairs = {}
    with np.load(path, allow_pickle=False) as f:
        groups = dict(zip(f['meta_id'], f['schedule_name']))
    for key, warm, ns, h in read(path):
        v = relative(profile.apply(h, LAYOUT), LAYOUT)
        pairs.setdefault(groups[key], {})[warm] = (ns, v)
    gaps, bad = [], 0
    for pair in pairs.values():
        t0, a = pair[True]
        t1, b = pair[False]
        gaps.append(float(t1[0]-t0[-1])/1e9)
        bad += int(a[-32:].mean().real*b[:32].mean().real < 0)
    return dict(gaps_s=quantiles(gaps), changed=bad)


def evaluate(tail, extra=None):
    groups = read(tail)
    _, flag, t0, h0 = groups[0]
    if not flag or len(h0) != 498:
        raise ValueError('unexpected reference')
    n = len(h0)//2
    ref = h0[:n]
    profile = fit_reference(ref, LAYOUT, known_phase_rad=np.zeros(56))
    if not profile.stable():
        raise ValueError('unstable reference')
    z0 = relative(ref, LAYOUT)
    scalar = np.exp(1j*np.angle(z0.mean()))
    out = dict(reference_frames=n, scalar_deg=float(np.angle(scalar, deg=True)),
               concentration=quantiles(profile.r), min_r=float(profile.r.min()),
               phi_deg=np.angle(profile.response, deg=True).tolist(),
               training_noise=residual(z0*profile.response.conj()),
               sha256={tail.name: hashlib.sha256(tail.read_bytes()).hexdigest()})
    groups[0] = (groups[0][0], flag, t0[n:], h0[n:])
    sets = [('tail', groups)]
    if extra:
        extra_groups = read(extra)
        out['other_break'] = across_break(extra, profile)
        if set(g[0] for g in groups) & set(g[0] for g in extra_groups):
            raise ValueError('repeated group')
        sets.append(('other', extra_groups))
        out['sha256'][extra.name] = hashlib.sha256(extra.read_bytes()).hexdigest()
    rows = []
    rng = np.random.default_rng(44)
    for label, samples in sets:
        for warm in [True, False]:
            segments = []
            for key, kind, ns, h in samples:
                if warm != kind:
                    continue
                z = relative(h, LAYOUT)
                tone = relative(profile.apply(h, LAYOUT), LAYOUT)
                track, switches = continuity(tone, ns)
                # Known test fixture only! Ambiguous for ordinary moving channels.
                neg = tone.mean(axis=1).real < 0
                item = dict(z=z, ns=ns, tone=tone, scalar=z*scalar.conj(), negative=neg,
                            transitions=switches, tracked=tone*track[:, None],
                            known_input=tone*np.where(neg, -1., 1.)[:, None])
                rows.append(dict(subset=label, warm=warm, id=key, **stats([item])))
                segments.append(item)
            if segments:
                report = stats(segments)
                # Measured, same-setting empirical stochastic phase response.
                # Simulate only within-state noise. No use of sign labels in sampling.
                clean = np.ones((report['frames'], 2, len(BINS)), complex)
                synthetic = simulate_reference_noise(clean, LAYOUT, profile, ref, rng)
                report['resampled_noise'] = residual(relative(profile.apply(synthetic, LAYOUT), LAYOUT))
                report['initial_32'] = anchor_test(segments)
                out[label+('_warmup' if warm else '_perturbed')] = report
    out['rows'] = rows
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('tail', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--extra', type=Path)
    a = p.parse_args()
    result = evaluate(a.tail, a.extra)
    with a.out.open('x') as f:
        json.dump(result, f, indent=2, allow_nan=False)
    print('scalar', result['scalar_deg'], 'min R', result['min_r'])
    for k, v in result.items():
        if isinstance(v, dict) and 'frames' in v:
            print(k, [v[key] for key in ['frames', 'blocks', 'negative_starts', 'negative_frames',
                                         'transitions', 'missing']])
            print(v['initial_32'])
            for mode in ('z', 'scalar', 'tone', 'tracked', 'known_input', 'resampled_noise'):
                print(mode, *(round(v[mode][s], 3) for s in ('median', 'p95', 'mean')),
                      v[mode].get('over90', '-'))
