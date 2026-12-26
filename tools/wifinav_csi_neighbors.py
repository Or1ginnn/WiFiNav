"""Check whether neighboring receivers offer clues to unmatched dominant ray paths.

This is a retrospective candidate test only. No neighboring fields are combined.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from wifinav_csi_budget import BASE, PILOT, checked_hashes
from wifinav_csi_path_audit import OLD, classify, filled, match, rows, strongest
from wifinav_joint import synth
from wifinav_joint_audit import phase_delta
from wifinav_stage1_compare import check_saved, digest, read
from wifinav_stage1_diagnose import C, RADIO, TOL_M


def hint(ray, row, distance, radius):
    """An interaction sequence and nearby vertices, not a surface-identity test."""
    if classify(ray[2]) == 'straight':
        return False
    return any(ray[2] == other[2] and abs(ray[0][2]-other[0][2])*C <= distance + TOL_M
               and np.all(np.linalg.norm(ray[3]-other[3], axis=1) <= radius) for other in row)


def neighbor(ray, x, paths, idx, offsets, radius):
    n = len(x['rx'])
    ap, i = divmod(idx, n)
    for shift in offsets:
        j = i+shift
        if 0 <= j < n and x['route'][i] == x['route'][j]:
            distance = np.linalg.norm(x['rx'][i]-x['rx'][j])
            if hint(ray, paths[ap*n+j], distance, radius):
                return True
    return False


def search(x, paths, errors):
    result = Counter()
    for idx in np.flatnonzero(errors > 90):
        top = [strongest(side[idx]) for side in paths]
        if match(*top):
            continue
        for ray, original, other in zip(top, paths, paths[::-1]):
            if any(match(ray, proposal) for proposal in other[idx]):
                continue
            result['missing'] += 1
            kind = classify(ray[2])
            result[kind] += 1
            if kind == 'straight':
                continue
            result['indirect'] += 1
            result['depth_gt5'] += int(len(ray[2]) > 5)
            result['multi_reflection_and_diffraction'] += int(8 in ray[2] and ray[2].count(1) >= 2)
            for cm in (2, 5, 10):
                result[f'positive_last_{cm}cm'] += int(neighbor(ray, x, original, idx, [-1], cm/100))
                if cm == 5:
                    result['no_previous'] += int(idx % len(x['rx']) == 0 or
                        x['route'][idx % len(x['rx'])] != x['route'][idx % len(x['rx'])-1])
                    result['positive_either_5cm'] += int(neighbor(ray, x, original, idx, [-1, 1], cm/100))
                for name, offsets in [('last', [-1]), ('either', [-1, 1]), ('previous5', range(-5, 0)),
                                      ('both5', [j for j in range(-5, 6) if j])]:
                    found = neighbor(ray, x, other, idx, offsets, cm/100)
                    result[f'{name}_{cm}cm'] += int(found)
                    if cm == 5 and name == 'last':
                        result[f'{kind}_last'] += int(found)
    return result


def run(joint, stage, capture):
    manifest, ref = joint/'inputs/manifest.json', stage/'compare.json'
    if digest(manifest) != PILOT or digest(ref) != BASE:
        raise ValueError('unexpected data')
    hashes = checked_hashes(capture, OLD)
    baseline = json.loads(ref.read_text())['trace_sha256']
    total, tasks = Counter(), {}
    for item in json.loads(manifest.read_text())['pilot']:
        key = item['task']
        f = key.split(':')[0]+'.npz'
        if digest(joint/'inputs'/f) != item['sha256']:
            raise ValueError('changed coordinates')
        x = read(joint/'inputs'/f)
        if x['task'] != key or len(x['rx']) != len(x['route']):
            raise ValueError('wrong route')
        paths, packets = [], []
        for seed, folder, sub in [(86, joint, 'fixed'), (187, stage, 'seedfixed')]:
            name = f'{seed}/{f}'
            if digest(folder/sub/f) != baseline[key][sub] or digest(capture/name) != hashes[name]:
                raise ValueError('changed path history')
            z, meta = read(folder/sub/f), read(capture/name)
            counts = np.diff(z['offsets'])
            if (meta['source'] != item['sha256'] or meta['seed'] != seed
                    or len(counts) != item['links'] or not np.array_equal(
                        np.diff(meta['offsets']), counts*(~z['through']))):
                raise ValueError('misaligned interaction history')
            primary = z['taps'][np.repeat(~z['through'], counts)]
            paths.append(filled(rows(meta, primary), z))
            p = synth(x, z, RADIO)
            if seed == 86:
                check_saved(joint/'packets'/f, p)
            packets.append(p['csi'])
        errors = np.abs(phase_delta(*packets)).T.ravel()
        if not np.isfinite(errors).all() or len(errors) != item['links']:
            raise ValueError('undefined phase')
        result = search(x, paths, errors)
        result.update(links=len(errors), over90=int((errors > 90).sum()))
        tasks[key] = dict(result)
        total.update(result)
    if len(tasks) != 10 or (total['links'], total['over90'], total['missing']) != (7205, 423, 452):
        raise ValueError('not the original paired sample')
    return dict(total=dict(total), tasks=tasks)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('joint', 'stage', 'capture'):
        parser.add_argument(name, type=Path)
    print(json.dumps(run(**vars(parser.parse_args())), indent=2, allow_nan=False))
