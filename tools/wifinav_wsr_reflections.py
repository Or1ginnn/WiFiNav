"""WSR LOS CPU ablation with fixed geometry and 1/2/3 specular bounces.

All gains are physical slab values. Fit a single RSSI offset per TX and
layout per model at L1-L5, with no fit to the CSI spectra. No GPU required.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_cone_probe import channel
from wifinav_wsr_probe import N, REV, metrics, power, verified


def compare(y, observed, model):
    """Arrays ordered A2..A4,B2..B4 then ten tracks, N packets in each."""
    boundary = 5*N
    if y.shape != (6, 2*boundary) or observed.shape != model.shape or model.shape[:2] != y.shape:
        raise ValueError('unexpected layout or track count')
    offset = np.array([np.median(t[:boundary]-power(h[:boundary]))
                       for t, h in zip(y, model)])

    def evaluate(idx, shifts):
        n = model.shape[-1]
        return metrics(y[idx, boundary:].ravel(),
                       observed[idx, boundary:].reshape(-1, n),
                       model[idx, boundary:].reshape(-1, n),
                       np.repeat(shifts, boundary))

    return dict(calibration_db=offset.tolist(), heldout=evaluate(slice(None), offset),
                transfer=evaluate(slice(3, 6), offset[:3]),
                per_site=[evaluate(i, [offset[i]]) for i in range(len(offset))])


def run(root):
    manifest = json.loads((root/'run_record.json').read_text())
    digest = hashlib.sha256((root/'results.json').read_bytes()).hexdigest()
    if digest != manifest['sha256']['results.json']:
        raise ValueError('unexpected previous score file')
    baseline = json.loads((root/'results.json').read_text())
    keys = [f'{g}{i}' for g in 'AB' for i in (2, 3, 4)]
    if baseline['rev'] != REV or baseline['order'] != keys:
        raise ValueError('different WSR subset')
    by_site = []
    y, measured = [], []
    for key in keys:
        for path in (f'scenes/{key}.npz', f'nimbus/{key}.npz'):
            if hashlib.sha256((root/path).read_bytes()).hexdigest() != manifest['outputs'][path]:
                raise ValueError('changed input '+path)
        cfg = json.loads((root/'scenes'/(key+'.json')).read_text())
        with np.load(root/'scenes'/(key+'.npz')) as rec:
            np.testing.assert_array_equal(rec['xyz'], cfg['rx'])
            np.testing.assert_array_equal(rec['loc'], np.arange(1, 11).repeat(N))
            y.append(rec['r'])
            measured.append(rec['h'])
        old, count = verified(root, key, 'nimbus')
        by_site.append((cfg, old, count))

    out = dict(rev=REV, source_commit=manifest['commit'], order=keys, method='cpu_specular',
               train_tracks=[1, 2, 3, 4, 5], test_tracks=[6, 7, 8, 9, 10], scores={})
    previous = None
    for depth in (1, 2, 3):
        responses, counts = [], []
        for cfg, old, old_count in by_site:
            h, orders, _ = channel(cfg, .5, max_order=depth)
            if depth == 2:
                np.testing.assert_array_equal(orders.sum(axis=1), old_count)
                np.testing.assert_allclose(h, old, rtol=0, atol=1e-14)
            if not np.isfinite(h).all() or not np.all(orders[:, 0] == 1):
                raise ValueError('invalid channel or missing LOS')
            responses.append(h)
            counts.append(orders)
        counts = np.stack(counts)
        if previous is not None:
            np.testing.assert_array_equal(counts[..., :-1], previous)
        previous = counts
        score = compare(np.stack(y), np.stack(measured), np.stack(responses))
        score['path_counts'] = counts.sum(axis=(0, 1)).tolist()
        if depth == 2:
            for group in ('heldout', 'transfer'):
                for k, v in baseline['methods']['nimbus'][group].items():
                    np.testing.assert_allclose(score[group][k], v, atol=1e-9, rtol=0)
        out['scores'][str(depth)] = score
        print(depth, score['path_counts'], score['heldout'], flush=True)
    return out


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    args.output.write_text(json.dumps(run(args.root), indent=2, allow_nan=False)+'\n')
