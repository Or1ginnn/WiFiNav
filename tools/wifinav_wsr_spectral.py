"""Diagnostic of stable spectral bias on the 5.54 GHz WSR held-out tracks.

One gain per tone shared by every transmitter, fitted exclusively on L1-L5.
This is a proxy for a stable response, not a hardware calibration for AX210.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_wsr_probe import F, FC, N, REV, TONES, feature, power, verified


def fit_profile(measured, simulated):
    """Pool all calibration packets and discard invalid measured tone bins."""
    if measured.shape != simulated.shape or measured.ndim != 2:
        raise ValueError('paired packet-tone matrices required')
    if (not np.isfinite(measured).all() or not np.isfinite(simulated).all()
            or not np.all(abs(simulated) > 0) or not np.all(abs(measured).any(axis=1))
            or not np.all(abs(measured).any(axis=0))):
        raise ValueError('missing calibration response')
    residual = feature(measured) - feature(simulated)
    return np.nanmedian(np.where(abs(measured) > 0, residual, np.nan), axis=0)


def equalize(h, gain_db):
    """Preserve total packet power and each tone's phase, including across RXs.

    Input shape [packet, ..., tone]. A common scalar is used for every chain
    in a packet. Frequency-weighted aggregate cross-phase can still change.
    """
    if h.ndim < 2 or gain_db.shape != (h.shape[-1],) or not np.isfinite(gain_db).all():
        raise ValueError('invalid spectral profile')
    axes = tuple(range(1, h.ndim))
    modified = h * 10.**(gain_db/20.)
    before = np.sum(abs(h)**2, axis=axes, keepdims=True)
    after = np.sum(abs(modified)**2, axis=axes, keepdims=True)
    if not np.isfinite(after).all() or not (after > 0).all():
        raise ValueError('invalid packet power')
    return modified * np.sqrt(before / after)


def spectral_stats(h, valid):
    """Restrict local curvature to triples with two adjacent 625 kHz steps."""
    db = np.where(valid, feature(h), np.nan)
    delta = np.diff(TONES)
    triples = (delta[:-1] == 2) & (delta[1:] == 2)
    spread = np.nanstd(db, axis=1)
    step = np.diff(db, axis=1)[:, delta == 2]
    bend = np.diff(db, n=2, axis=1)[:, triples]
    return dict(spread_p10_p50_p90_db=np.percentile(spread, [10, 50, 90]).tolist(),
                median_abs_step_db=float(np.nanmedian(abs(step))),
                median_abs_second_difference_db=float(np.nanmedian(abs(bend))),
                valid_triples=int(np.isfinite(bend).sum()))


def evaluate(measured, simulated, gain_db):
    corrected = equalize(simulated, gain_db)
    valid = abs(measured) > 0
    power_delta = np.max(abs(power(simulated)-power(corrected)))
    phase_delta = np.max(abs(np.angle(corrected * simulated.conj(), deg=True)))
    if power_delta > 1e-9 or phase_delta > 1e-9:
        raise ValueError('lost power or per-tone phase')
    result = dict(packets=len(measured), valid_tones=int(valid.sum()),
                  max_power_change_db=float(power_delta),
                  max_tone_phase_change_deg=float(phase_delta),
                  measured=spectral_stats(measured, valid))
    target = feature(measured)
    for name, h in [('base', simulated), ('corrected', corrected)]:
        stats = spectral_stats(h, valid)
        err = abs(feature(h)-target)
        stats['tone_mae_db'] = float(err[valid].mean())
        stats['interior_mae_db'] = float(err[:, 2:-2][valid[:, 2:-2]].mean())
        result[name] = stats
    return result


def evaluate_split(meas, sim, fit_keys, test_keys):
    """A key identifies one layout and TX. Rows are 10 complete tracks of N."""
    for key in set(fit_keys + test_keys):
        if meas[key].shape != (10*N, len(F)) or sim[key].shape != meas[key].shape:
            raise ValueError('track count mismatch')
    def pool(rows, keys, split):
        return np.vstack([rows[k][split] for k in keys])
    train = slice(0, 5*N)
    heldout = slice(5*N, 10*N)
    gain_db = fit_profile(pool(meas, fit_keys, train), pool(sim, fit_keys, train))
    overall = evaluate(pool(meas, test_keys, heldout), pool(sim, test_keys, heldout), gain_db)
    per_site = {k: evaluate(meas[k][heldout], sim[k][heldout], gain_db) for k in test_keys}
    return dict(fit_keys=fit_keys, test_keys=test_keys, gain_db=gain_db.tolist(),
                fit_packets=5*N*len(fit_keys), overall=overall, per_site=per_site)


def score(root):
    manifest = json.loads((root/'run_record.json').read_text())
    def check(path, hashes):
        if hashlib.sha256((root/path).read_bytes()).hexdigest() != hashes[path]:
            raise ValueError('unexpected run artifact '+path)
    check('results.json', manifest['sha256'])
    baseline = json.loads((root/'results.json').read_text())
    keys = [f'{s}{k}' for s in 'AB' for k in (2, 3, 4)]
    if baseline['order'] != keys or baseline['rev'] != REV:
        raise ValueError('WSR source mismatch')
    measured, simulated = {}, {}
    for k in keys:
        check('scenes/'+k+'.npz', manifest['outputs'])
        check('sionna/'+k+'.npz', manifest['outputs'])
        with np.load(root/'scenes'/(k+'.npz')) as rec:
            cfg = json.loads((root/'scenes'/(k+'.json')).read_text())
            np.testing.assert_array_equal(cfg['rx'], rec['xyz'])
            np.testing.assert_array_equal(rec['loc'], np.arange(1, 11).repeat(N))
            measured[k] = rec['h']
        simulated[k] = verified(root, k, 'sionna')[0]
    result = dict(rev=REV, source_commit=manifest['commit'], carrier_hz=FC,
                  offsets_hz=F.tolist(), fit_tracks=[1, 2, 3, 4, 5],
                  test_tracks=[6, 7, 8, 9, 10],
                  heldout=evaluate_split(measured, simulated, keys, keys),
                  transfer=evaluate_split(measured, simulated, keys[:3], keys[3:]))
    for mode in ('heldout', 'transfer'):
        row = result[mode]['overall']
        orig = baseline['methods']['sionna'][mode]
        np.testing.assert_allclose([row['base']['tone_mae_db'],
                                    row['base']['spread_p10_p50_p90_db'][1]],
                                   [orig['tone_mae_db'], orig['spread_db']], atol=1e-9, rtol=0)
        print(mode, json.dumps(row, allow_nan=False))
    return result


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    args.output.write_text(json.dumps(score(args.root), indent=2, allow_nan=False)+'\n')
