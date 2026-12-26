"""WSR held-out test of shared reflected-field gains (CPU, receive chain A).

Use the frozen phase of each path, then reweight whole first/second bounce
fields relative to LOS. Coefficients describe effective multipath amplitude,
not a passive wall's reflection coefficient. No real power or phase is used
to rescale individual test packets.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_cone_probe import channel
from wifinav_wsr_probe import F, N, REV, curvature, feature, power, verified
from wifinav_wsr_spectral import equalize, fit_profile

GRID = [(x / 4, y / 4) for x in range(7) for y in range(11)]


def build(parts, pair, profile):
    """Combine LOS, first, and second reflections. Preserve raw model power."""
    if (len(parts) != 3 or len(pair) != 2 or np.any(np.asarray(pair) < 0)
            or any(x.shape != parts[0].shape for x in parts)):
        raise ValueError('invalid components or weights')
    raw = sum(parts)
    candidate = parts[0] + pair[0] * parts[1] + pair[1] * parts[2]
    h = equalize(candidate, profile)
    h *= 10.**((power(raw)-power(h))[:, None]/20.)
    if not np.all(np.isfinite(h)) or not np.all(abs(h) > 0):
        raise ValueError('degenerate channel')
    return h


def score(measured, h, base):
    if measured.shape != h.shape or not np.all(abs(measured).any(axis=1)):
        raise ValueError('invalid measured packet')
    valid = abs(measured) > 0
    def quantiles(x):
        s = np.nanstd(np.where(valid, feature(x), np.nan), axis=1)
        return np.percentile(s, np.arange(10, 100, 10))
    qm, qh = quantiles(measured), quantiles(h)
    c = curvature(h)*curvature(measured).conj()
    return dict(packets=len(measured), measured_db=qm.tolist(), model_db=qh.tolist(),
                spread_quantile_mae_db=float(np.mean(abs(qm-qh))),
                tone_mae_db=float(np.mean(abs(feature(h)-feature(measured))[valid])),
                curvature_mae_deg=float(abs(np.angle(c[abs(c)>0], deg=True)).mean()),
                phase_change_p50_deg=float(np.median(abs(np.angle(h*base.conj(), deg=True)))),
                max_power_change_db=float(abs(power(base)-power(h)).max()))


def fit(m, parts):
    """Two prespecified objectives. Inputs consist solely of training packets."""
    raw = sum(parts)
    profile = fit_profile(m, raw)
    rows = {g: score(m, build(parts, g, profile), raw) for g in GRID}
    ceiling = rows[1., 1.]['tone_mae_db']
    def rank(g):
        return (rows[g]['spread_quantile_mae_db'], rows[g]['tone_mae_db'], g)
    constrained = [g for g in GRID if rows[g]['tone_mae_db'] <= ceiling]
    gains = dict(profile=(1., 1.), constrained=min(constrained, key=rank),
                 spread=min(GRID, key=rank))
    return profile, gains, {k: rows[v] for k, v in gains.items()}


def split(m, components, fit_keys, test_keys):
    def pool(keys, region):
        return (np.vstack([m[k][region] for k in keys]),
                [np.vstack([components[k][i][region] for k in keys]) for i in range(3)])
    profile, gains, train = fit(*pool(fit_keys, slice(0, 5*N)))
    # Separate sensitivity test: how much of the response follows the
    # transmitter ID? For cross-layout transfer use ONLY matching IDs in A.
    per_tx = {}
    for key in test_keys:
        source = key if key in fit_keys else next(k for k in fit_keys if k[1:] == key[1:])
        per_tx[key] = fit_profile(m[source][:5*N], sum(components[source])[:5*N])
    def evaluate(keys):
        measured, parts = pool(keys, slice(5*N, 10*N))
        raw = sum(parts)
        result = dict(base=score(measured, raw, raw))
        individual = np.vstack([equalize(sum(components[k])[5*N:], per_tx[k]) for k in keys])
        result['separate'] = score(measured, individual, raw)
        for name, g in gains.items():
            h = build(parts, g, profile)
            if abs(power(h)-power(raw)).max() > 1e-9:
                raise ValueError('packet power changed')
            result[name] = score(measured, h, raw)
        return result
    return dict(fit_keys=fit_keys, test_keys=test_keys, profile_db=profile.tolist(),
                gains=gains, train=train, individual_db={k: v.tolist() for k, v in per_tx.items()},
                overall=evaluate(test_keys),
                by_site={k: evaluate([k]) for k in test_keys})


def run(root):
    keys = [f'{g}{i}' for g in 'AB' for i in [2, 3, 4]]
    manifest = json.loads((root/'run_record.json').read_text())
    inputs, m, parts = {}, {}, {}
    for key in keys:
        for path in (f'scenes/{key}.npz', f'nimbus/{key}.npz'):
            inputs[path] = hashlib.sha256((root/path).read_bytes()).hexdigest()
            if inputs[path] != manifest['outputs'][path]:
                raise ValueError('changed input '+path)
        cfg = json.loads((root/'scenes'/(key+'.json')).read_text())
        with np.load(root/'scenes'/(key+'.npz')) as rec:
            np.testing.assert_array_equal(rec['xyz'], cfg['rx'])
            np.testing.assert_array_equal(rec['loc'], np.arange(1, 11).repeat(N))
            m[key] = rec['h']
        reference, count = verified(root, key, 'nimbus')
        zero, one, two = [channel(cfg, .5, max_order=i) for i in range(3)]
        np.testing.assert_array_equal(zero[1][:, 0], np.ones(10*N))
        np.testing.assert_array_equal(two[1].sum(axis=1), count)
        np.testing.assert_allclose(two[0], reference, atol=1e-14, rtol=0)
        parts[key] = (zero[0], one[0]-zero[0], two[0]-one[0])
    return dict(source=manifest['commit'], rev=REV, inputs_sha256=inputs,
                offsets_hz=F.tolist(), fit_tracks=[1, 2, 3, 4, 5], test_tracks=[6, 7, 8, 9, 10],
                quantiles=list(range(10, 100, 10)), grid=GRID,
                heldout=split(m, parts, keys, keys), transfer=split(m, parts, keys[:3], keys[3:]))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    args.output.write_text(json.dumps(run(args.root), indent=2, allow_nan=False)+'\n')
