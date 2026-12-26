"""Score front/back errors after a completed ESPARGOS reciprocal location run.

This command reads frozen predictions and published coordinates. It never calls
the locator, calibrates a phase convention, changes a prediction or overwrites
a previous output. Only for retrospective analysis.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_reverse_csi import (BASELINE, CENTER, FC, RIGHT, early, inputs,
                                 records)


def wrong_side(xy, axis, truth, estimate):
    """Fraction with opposite signed projections on the array normal.

    Each mobile pose defines its own line parallel to the two-element baseline.
    In the ideal 2D LOS model, mirroring a source in this line preserves that
    pose's phase difference. A match here is suggestive, not proof of cause.
    """
    normal = np.array([-axis[1], axis[0]])
    true_side = np.sign((xy-truth) @ normal)
    pred_side = np.sign((xy-estimate) @ normal)
    return float(np.mean(true_side*pred_side < 0))


def phase_residual(xy, axis, truth, h):
    """Median absolute wrapped phase residual in degrees under nominal LOS."""
    delta = xy-truth
    expected = (np.sum(delta*axis, axis=1)*2*np.pi*FC*BASELINE/299792458
                / np.sqrt(np.sum(delta**2, axis=1)+.2**2))
    error = np.angle(early(h)*np.exp(-1j*expected))
    return float(np.median(np.abs(np.degrees(error))))


def diagnose(folder):
    rows = json.loads((folder/'results.json').read_text())
    indexed = {(r['file'], r['group'], r['array']): r for r in rows}
    if not rows or len(rows) != len(indexed):
        raise ValueError('missing or duplicate predictions')
    for stem in sorted({r['file'] for r in rows}):
        for group, buf, ids in inputs(folder, stem):
            _, pos, h, _ = records(buf)
            xy = pos[ids, :2]
            digest = hashlib.sha256(buf).hexdigest()
            for j, axis in enumerate(RIGHT):
                row = indexed.pop((stem, group, j+1))
                if row['sha256'] != digest or row['used'] != len(ids):
                    raise ValueError('mismatched data or packet count')
                row['phase_median_deg'] = phase_residual(xy, axis, CENTER[j], h[ids, j])
                row['joint_wrong_side_fraction'] = wrong_side(
                    xy, axis, CENTER[j], row['estimate']['joint'])
    if indexed:
        raise ValueError('unrecognized prediction groups')
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path, help='raw ranges and frozen results.json')
    parser.add_argument('out', type=Path, help='new diagnostics JSON file')
    args = parser.parse_args()
    results = diagnose(args.folder)
    with args.out.open('x') as dest:
        json.dump(results, dest, indent=2, allow_nan=False)
    for name in sorted({r['group'] for r in results}):
        subset = [r for r in results if r['group'] == name]
        opposite = sum(r['joint_wrong_side_fraction'] == 1. for r in subset)
        large = [r for r in subset if r['error_m']['joint'] > 5.]
        same = sum(r['joint_wrong_side_fraction'] == 1. for r in large)
        print(f'{name}: opposite at every pose {opposite}/{len(subset)}, '
              f'among errors > 5 m {same}/{len(large)}')
