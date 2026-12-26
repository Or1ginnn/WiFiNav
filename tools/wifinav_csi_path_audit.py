"""Offline audit of missed dominant paths and disjoint two-seed unions, without changing labels."""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from wifinav_csi_budget import BASE, DIRECT, PILOT, add_straight, checked_hashes
from wifinav_joint import synth
from wifinav_joint_audit import phase_delta
from wifinav_stage1_compare import check_saved, digest, read
from wifinav_stage1_diagnose import C, RADIO, TOL_M, TOL_VECTOR

OLD = 'd26188bc3364adc734838ba07d05089d306ede776103fc49c28d43f636ad1adc'
EXTRA = 'c9e3d58cf8c0245699dae15fbd203817abb3c2f4118944e162daea501a6a982f'


def angles(taps):
    theta, phi = taps[:, 3:].T
    return np.column_stack((np.sin(theta)*np.cos(phi), np.sin(theta)*np.sin(phi), np.cos(theta)))


def rows(meta, raw):
    ptr, seq, xyz, offsets = (meta[k] for k in ('ptr', 'types', 'vertices', 'offsets'))
    if (len(ptr) != len(raw)+1 or ptr[0] or ptr[-1] != len(seq) or np.any(np.diff(ptr) < 0)
            or not np.isin(seq, [1, 4, 8]).all() or xyz.shape != (len(seq), 3)
            or offsets[0] or offsets[-1] != len(raw) or np.any(np.diff(offsets) < 0)
            or not np.isfinite(xyz).all() or not np.isfinite(raw).all()):
        raise ValueError('invalid history')
    kinds = [bytes(seq[a:b]) for a, b in zip(ptr, ptr[1:])]
    coords = [xyz[a:b] for a, b in zip(ptr, ptr[1:])]
    dirs = angles(raw)
    return [list(zip(raw[a:b], dirs[a:b], kinds[a:b], coords[a:b]))
            for a, b in zip(offsets, offsets[1:])]


def match(a, b, factor=1):
    return (abs(a[0][2]-b[0][2])*C <= factor*TOL_M
            and np.linalg.norm(a[1]-b[1]) <= factor*TOL_VECTOR)


def classify(k):
    if 8 in k:
        return 'diffraction_with_reflection' if 1 in k else 'diffraction_without_reflection'
    return ['straight', 'one_reflection', 'multiple_reflections'][min(2, k.count(1))]


def merge(left, right):
    """Only add new paths. A straight segment is unique even when its material tags differ."""
    out = list(left)
    index = {}
    for ray in left:
        index.setdefault(ray[2], []).append(ray)
    for ray in right:
        if classify(ray[2]) == 'straight':
            # The direct solver already filled geometrically absent straight segments.
            continue
        same = index.setdefault(ray[2], [])
        if any(match(ray, r) and np.all(np.linalg.norm(ray[3]-r[3], axis=1) <= .01)
               for r in same):
            continue
        same.append(ray)
        out.append(ray)
    return out


def filled(paths, z):
    # Include the frozen through-only repairs and, for the direct arm, the appended paths.
    data, ptr = z['taps'], z['offsets']
    out = []
    dirs = angles(data)
    for row, lo, hi in zip(paths, ptr, ptr[1:]):
        if not 0 <= hi-lo-len(row) <= 1:
            raise ValueError('unexpected repair count')
        out.append(row + [(data[i], dirs[i], b'', None) for i in range(lo+len(row), hi)])
    return out


def strongest(a):
    return max(a, key=lambda r: r[0][0]**2+r[0][1]**2)


def diagnose(left, right, error):
    counts = Counter()
    for a, b, e in zip(left, right, error):
        if e <= 90:
            continue
        i, j = strongest(a), strongest(b)
        if match(i, j):
            counts['same_strongest'] += 1
            continue
        checks = [(i, b), (j, a)]
        absent = [r for r, alt in checks if not any(match(r, s) for s in alt)]
        counts['absent_'+str(len(absent))] += 1
        if any(not any(match(r, s, 10) for s in alt) for r, alt in checks):
            counts['absent_relaxed'] += 1
        if any(classify(r[2]) != 'straight' for r in absent):
            counts['nonstraight_missing'] += 1
        for r in absent:
            counts['paths_'+classify(r[2])] += 1
    return counts


def metrics(pair):
    a, b = pair
    deg = np.abs(phase_delta(a['csi'], b['csi'])).T.ravel()
    raw = np.abs(phase_delta(a['raw_csi'], b['raw_csi'])).T.ravel()
    if not np.isfinite(deg).all() or not np.allclose(raw, deg, rtol=0, atol=.001):
        raise ValueError('unstable phase calculation')
    return np.column_stack((deg, np.abs(a['aligned_dbm']-b['aligned_dbm']).T.ravel(),
                            np.abs(a['correction_db']).T.ravel(), a['paths'].T.ravel()))


def describe(v, base):
    e, db, gain, n = v.T
    high = e > 90
    earlier = base[:, 0] > 90
    return dict(n=len(v), median=float(np.median(e)), p95=float(np.percentile(e, 95)),
                gt90=int(high.sum()), removed=int((earlier & ~high).sum()),
                added=int((~earlier & high).sum()), power_p95=float(np.percentile(db, 95)),
                correction_gt20=int((gain > 20).sum()), paths_first=int(n.sum()))


def replay(x, z, old, extra, direct):
    mask = np.repeat(~z['through'], np.diff(z['offsets']))
    if not np.array_equal(np.diff(old['offsets']), np.diff(z['offsets'])*(~z['through'])):
        raise ValueError('original tap count mismatch')
    if not len(old['offsets']) == len(extra['offsets']) == x['trend'].size+1:
        raise ValueError('wrong link count')
    main = rows(old, z['taps'][mask])
    other = rows(extra, extra['primary'])
    augmented, _ = add_straight(x, z, direct)
    combined = [merge(a, b) for a, b in zip(filled(main, augmented), other)]
    ptr = np.r_[0, np.cumsum(list(map(len, combined)))]
    union = dict(z, offsets=ptr, taps=np.array([r[0] for row in combined for r in row]))
    return filled(main, z), [synth(x, t, RADIO) for t in (z, augmented, union)]


def run(joint, stage, captures):
    manifest = joint/'inputs/manifest.json'
    ref = stage/'compare.json'
    if digest(manifest) != PILOT or digest(ref) != BASE:
        raise ValueError('changed baseline')
    checks = json.loads(ref.read_text())['trace_sha256']
    hashes = {d: checked_hashes(captures/d, h)
              for d, h in [('.', OLD), ('extra', EXTRA), ('direct', DIRECT)]}
    counts = Counter()
    tasks = {}
    for item in json.loads(manifest.read_text())['pilot']:
        key = item['task']
        f = key.split(':')[0]+'.npz'
        source = joint/'inputs'/f
        if digest(source) != item['sha256']:
            raise ValueError('changed input')
        x = read(source)

        def get(folder, sub, seed):
            name = sub+'/'+f
            path = captures/folder/name
            if digest(path) != hashes[folder][name]:
                raise ValueError('changed history')
            w = read(path)
            if w['source'] != item['sha256'] or w['seed'] != seed:
                raise ValueError('mismatched history')
            return w

        pairs, paths = [], []
        straight = get('direct', 'straight', 86)
        for seed, parent, sub in [(86, joint, 'fixed'), (187, stage, 'seedfixed')]:
            if digest(parent/sub/f) != checks[key][sub]:
                raise ValueError('changed taps')
            z = read(parent/sub/f)
            path, results = replay(x, z, get('.', str(seed), seed),
                                   get('extra', str(seed+202), seed+202), straight)
            if seed == 86:
                check_saved(joint/'packets'/f, results[0])
            pairs.append(results)
            paths.append(path)
        m = [metrics(pair) for pair in zip(*pairs)]
        counts.update(diagnose(*paths, m[0][:, 0]))
        tasks[key] = m
    arrays = [np.concatenate(group) for group in zip(*tasks.values())]
    if len(tasks) != 10 or len(arrays[0]) != 7205:
        raise ValueError('incomplete pilot')
    names = ['original', 'straight', 'union']

    def report(v):
        return {name: describe(data, v[0]) for name, data in zip(names, v)}

    return dict(total=report(arrays), diagnosis=dict(counts),
                tasks={k: report(v) for k, v in tasks.items()},
                p95_better=sum(bool(np.percentile(v[2][:, 0], 95) < np.percentile(v[0][:, 0], 95))
                               for v in tasks.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('joint', 'stage', 'captures'):
        parser.add_argument(name, type=Path)
    print(json.dumps(run(**vars(parser.parse_args())), allow_nan=False, indent=2))
