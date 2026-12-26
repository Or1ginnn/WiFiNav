"""Recompute the two-seed comparison at fixed receiver positions, for two ray budgets."""
import argparse
import json
from pathlib import Path

import numpy as np

from wifinav_joint_audit import phase_delta, stats
from wifinav_joint import synth
from wifinav_stage1_compare import digest, read, check_saved
from wifinav_stage1_diagnose import C, RADIO, TOL_M, TOL_VECTOR, inspect

PILOT = '4f701d419218838be17e95bdc536fae168e7d9c695823976c7274b6113db778b'
BASE = '2934d80063e018310ec3ec9f9cdfc6555e9f17170c0ae3f567f542f0accd1a26'
TRIAL = '1150d1810678954e0340c061f5e175c3bfad7ba85003dbc4dc4f381f47db7718'
DIRECT = '37ae3cd766e1d8f1d47d3f451891162506a43ccbeef09f8591650388d6f8ef74'


def checked_hashes(folder, expected):
    manifest = folder/'results.sha256'
    if digest(manifest) != expected:
        raise ValueError('unexpected trial')
    return {name: h for h, name in (line.split() for line in manifest.read_text().splitlines())}


def add_straight(x, z, direct):
    """Conservative ablation. Keep any existing near-direct path, including ambiguous ones."""
    if any(not np.array_equal(direct[k], z[k]) for k in
           ('carrier', 'source', 'quality', 'rotate', 'faces')):
        raise ValueError('different geometry or inputs')
    delta = (x['tx'][:, None] - x['rx']).reshape(-1, 3)[:, [0, 2, 1]] * [1, -1, 1]
    dist = np.linalg.norm(delta, axis=1)
    t = direct['taps']
    if (t.shape != (len(dist), 5) or not np.all(np.isfinite(t))
            or not np.array_equal(direct['offsets'], np.arange(len(dist)+1))
            or not direct['through'].all() or np.any(dist <= 0)
            or np.any(np.linalg.norm(t[:, :2], axis=1) == 0)):
        raise ValueError('incomplete direct paths')
    theta, phi = t[:, 3:].T
    vectors = np.column_stack((np.sin(theta)*np.cos(phi), np.sin(theta)*np.sin(phi), np.cos(theta)))
    if (np.any(np.abs(t[:, 2]*C-dist) > TOL_M)
            or np.any(np.linalg.norm(vectors - delta/dist[:, None], axis=1) > TOL_VECTOR)):
        raise ValueError('not a direct path')
    ptr, old = z['offsets'], z['taps']
    if len(ptr) != len(dist)+1 or np.any(np.diff(ptr) <= 0) or ptr[0] or ptr[-1] != len(old):
        raise ValueError('incomplete source paths')
    add = np.minimum.reduceat(old[:, 2]*C, ptr[:-1]) > dist + TOL_M
    taps = np.insert(old, ptr[1:][add], t[add], axis=0)
    offsets = ptr + np.r_[0, np.cumsum(add)]
    return dict(z, taps=taps, offsets=offsets), add


def paired(a, b):
    """Use AP-major order for phases, tap offsets, and packet masks alike."""
    p, left = a
    q, right = b
    error = np.abs(phase_delta(p['csi'], q['csi'])).T.ravel()
    if not np.isfinite(error).all() or not np.allclose(error, np.abs(
            phase_delta(p['raw_csi'], q['raw_csi'])).T.ravel(), rtol=0., atol=.001):
        raise ValueError('undefined or inconsistent phase')
    changed = ((np.abs(left['length']-right['length']) > TOL_M)
               | (np.linalg.norm(left['vector']-right['vector'], axis=1) > TOL_VECTOR))
    return dict(deg=error, changed=changed, through=left['through'] | right['through'],
                power=np.abs(p['aligned_dbm']-q['aligned_dbm']).T.ravel(),
                large=np.abs(left['correction']) > 20)


def summarize(rows):
    def count(mask):
        return int(np.count_nonzero(mask))

    def group(which):
        v = rows['deg'][which]
        if not len(v):
            return dict(n=0, gt90=0)
        return dict(n=len(v), median=float(np.median(v)), p95=float(np.percentile(v, 95)),
                    gt90=count(v > 90))
    high = rows['deg'] > 90
    return dict(all=group(slice(None)), different=group(rows['changed']),
                matched=group(~rows['changed']), no_retry=group(~rows['through']),
                gt90_and_large=count(high & rows['large']), large_86=count(rows['large']),
                power_diff_db=stats(rows['power']))


def run(joint, stage, trial, direct=None):
    source = joint/'inputs/manifest.json'
    previous = stage/'compare.json'
    if digest(source) != PILOT or digest(previous) != BASE:
        raise ValueError('unexpected pilot')
    baseline = json.loads(previous.read_bytes())['trace_sha256']
    hashes = checked_hashes(trial, TRIAL)
    if direct:
        direct_hashes = checked_hashes(direct, DIRECT)
        ablations = []
    paths = {200000: (joint/'fixed', stage/'seedfixed'),
             800000: (trial/'fixed86', trial/'fixed187')}
    summaries, arrays = {}, {}
    for budget, folders in paths.items():
        by_task = {}
        for item in json.loads(source.read_bytes())['pilot']:
            key = item['task']
            f = key.split(':')[0]+'.npz'
            if digest(joint/'inputs'/f) != item['sha256']:
                raise ValueError('changed input')
            x = read(joint/'inputs'/f)
            if x['task'] != key or x['trend'].size != item['links']:
                raise ValueError('wrong sample or AP count')
            points, extended, masks = [], [], []
            base = read(joint/'fixed'/f)
            for seed, folder in zip((86, 187), folders):
                file = folder/f
                expected = (baseline[key]['fixed' if seed == 86 else 'seedfixed']
                            if budget == 200000 else hashes[folder.name+'/'+f])
                if digest(file) != expected:
                    raise ValueError('changed trace')
                z = read(file)
                expected_meta = dict(seed=seed, rays=budget, batch=16, carrier=RADIO['center_hz'],
                                     quality=base['quality'], source=item['sha256'],
                                     faces=base['faces'], rotate=False)
                if (any(not np.array_equal(z[k], v) for k, v in expected_meta.items())
                        or z['batches'].sum() != z['through'].sum()):
                    raise ValueError('changed tracing parameters')
                p = synth(x, z, RADIO)
                if seed == 86 and budget == 200000:
                    check_saved(joint/'packets'/f, p)
                points.append((p, inspect(x, z, p, False)))
                if direct and budget == 200000:
                    candidate = direct/'straight'/f
                    if digest(candidate) != direct_hashes['straight/'+f]:
                        raise ValueError('changed direct trace')
                    aug, mask = add_straight(x, z, read(candidate))
                    packet = synth(x, aug, RADIO)
                    extended.append((packet, inspect(x, aug, packet, False)))
                    masks.append(mask)
            by_task[key] = paired(*points)
            if extended:
                enriched = paired(*extended)
                enriched.update(add86=masks[0], add187=masks[1])
                ablations.append(enriched)
        data = {k: np.concatenate([v[k] for v in by_task.values()]) for k in next(iter(by_task.values()))}
        if len(by_task) != 10 or len(data['deg']) != 7205:
            raise ValueError('not all pilot links represented')
        arrays[budget] = data
        summaries[budget] = dict(total=summarize(data),
                                 tasks={k: summarize(v)['all'] for k, v in by_task.items()})
    low, high = arrays.values()
    common = ~(low['through'] | high['through'])
    for budget, d in arrays.items():
        summaries[budget]['primary_only'] = summarize({k: x[common] for k, x in d.items()})['all']
    output = dict(comparison=summaries, pilot=PILOT, seeds=[86, 187],
                retry_free=int(common.sum()), baseline=BASE, results=digest(trial/'results.sha256'),
                new_gt90=int(((low['deg'] <= 90) & (high['deg'] > 90)).sum()),
                resolved_gt90=int(((low['deg'] > 90) & (high['deg'] <= 90)).sum()),
                task_p95_improved=sum(summaries[800000]['tasks'][k]['p95'] < row['p95']
                                      for k, row in summaries[200000]['tasks'].items()))
    if direct:
        aug = {k: np.concatenate([v[k] for v in ablations]) for k in ablations[0]}
        changed = aug['add86'] | aug['add187']
        for k in low:
            np.testing.assert_array_equal(low[k][~changed], aug[k][~changed])
        output['direct'] = dict(
            results=DIRECT, total=summarize(aug), add86=int(aug['add86'].sum()),
            add187=int(aug['add187'].sum()), changed=int(changed.sum()),
            before=summarize({k: v[changed] for k, v in low.items()})['all'],
            after=summarize({k: v[changed] for k, v in aug.items()})['all'],
            new_gt90=int(((low['deg'] <= 90) & (aug['deg'] > 90)).sum()),
            resolved_gt90=int(((low['deg'] > 90) & (aug['deg'] <= 90)).sum()))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('joint', 'stage', 'trial'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--direct', type=Path, help='Optional straight-path ablation at the lower budget')
    print(json.dumps(run(**vars(parser.parse_args())), indent=2, allow_nan=False))
