"""Equal-frame counterfactual on cached center rays, no live robot motion.

Compare two observations at each of five stops (same heading vs orthogonal),
plus ten distinct stops at the original heading. Rotation is noiseless around
the array midpoint, with the same set of paths in both orientations.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from wifinav_ap_phase_pilot import METHODS, locate, phases, report
from wifinav_csi_budget import BASE, PILOT
from wifinav_stage1_compare import digest, read
from wifinav_stage1_diagnose import BINS, RADIO, replay


def samples(n, k):
    if n < k:
        raise ValueError('route too short')
    return np.floor((np.arange(k)+.5)*n/k).astype(int)


def rotated(z, ids, yaw):
    ptr = z['offsets']
    groups = [z['taps'][ptr[j]:ptr[j+1]] for j in ids]
    table = np.r_[0, np.cumsum(list(map(len, groups)))]
    return replay(np.vstack(groups), table, np.column_stack([np.cos(yaw), np.sin(yaw)]), 0.)


def run(joint, stage):
    pilot = (joint/'inputs/manifest.json')
    if digest(pilot) != PILOT or digest(stage/'compare.json') != BASE:
        raise ValueError('unexpected pilot')
    pins = json.loads((stage/'compare.json').read_text())['trace_sha256']
    groups = dict(ten_stops=[], five_repeat=[], five_turn=[])
    for item in json.loads(pilot.read_text())['pilot']:
        key = item['task']
        file = key.split(':')[0]+'.npz'
        files = dict(fixed=joint/'fixed'/file, seedfixed=stage/'seedfixed'/file)
        if any(digest(f) != pins[key][k] for k, f in files.items()):
            raise ValueError('changed rays')
        if digest(joint/'inputs'/file) != item['sha256']:
            raise ValueError('changed poses')
        inputs = read(joint/'inputs'/file)
        raw = [read(f) for f in files.values()]
        if any(z['carrier'] != RADIO['center_hz'] or z['rotate'] for z in raw):
            raise ValueError('inconsistent waveform')
        move = inputs['edge_end']-inputs['edge_start']
        angle = np.arctan2(-move[:, 2], move[:, 0])-np.pi/2
        for ap in range(len(inputs['tx'])):
            for leg in (0, 1):
                indices = np.flatnonzero(inputs['route'] == leg)
                for case, rows in groups.items():
                    if case == 'ten_stops':
                        idx = indices[samples(len(indices), 10)]
                    else:
                        idx = indices[samples(len(indices), 5)].repeat(2)
                    xy = inputs['rx'][idx][:, [0, 2]]*[1., -1.]
                    yaw = angle[idx].copy()
                    if case == 'five_turn':
                        yaw[1::2] += np.pi/2
                    z = np.column_stack([phases(rotated(data, idx+ap*len(move), yaw))
                                         for data in raw])
                    pred = locate(xy, yaw, z).reshape(2, len(METHODS), 2)
                    truth = inputs['tx'][ap, [0, 2]]*[1., -1.]
                    rows.append(dict(task=key, ap=ap, route=leg,
                                     error_m=np.linalg.norm(pred-truth, axis=2).tolist(),
                                     drift_m=np.linalg.norm(pred[0]-pred[1], axis=1).tolist()))
    return dict(pilot=PILOT, base=BASE, methods=METHODS, bins=len(BINS),
                scores={k: report(rows) for k, rows in groups.items()}, rows=groups)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('joint', 'stage', 'output'):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    out = run(args.joint, args.stage)
    args.output.write_text(json.dumps(out, indent=2, allow_nan=False)+'\n')
    for case, table in out['scores'].items():
        print(case, table['early_robust']['both'], table['early_robust']['drift'])
