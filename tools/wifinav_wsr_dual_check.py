"""Inspect WSR Intel 5300 chain metadata without treating it as antenna geometry."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_wsr_probe import LIST_SHA256, REV, decode


def header(raw):
    times, _, _, _, tail, _ = decode(raw)
    h = np.frombuffer(raw, 'u1', count=len(times)*233).reshape(-1, 233)[:, 3:]
    perm = (h[:, 15, None] >> np.array([0, 2, 4])) & 3
    if not np.all(np.sort(perm, axis=1) == np.arange(3)):
        raise ValueError('ambiguous chain permutation')
    return h[:, 8:10], h[:, 10:13].astype(int), perm, tail


def position_columns(text):
    # Empty fields at the end of these CSV lines are not heading data.
    rows = [line.strip().rstrip(',').split(',') for line in text.splitlines() if line.strip()]
    if not rows or any(len(r) != 5 for r in rows) or not np.isfinite(np.asarray(rows, float)).all():
        raise ValueError('expected two time fields plus xyz')
    return len(rows)


def run(root):
    listing = (root/'files.tsv').read_bytes()
    if hashlib.sha256(listing).hexdigest() != LIST_SHA256:
        raise ValueError('wrong WSR source list')
    groups, trajectories, packets, tail = [], {}, set(), 0
    for line in listing.decode().splitlines():
        oid, name = line.split()
        path = root/'raw'/name
        raw = path.read_bytes()
        if hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest() != oid:
            raise ValueError('changed source file '+name)
        if path.suffix == '.dat':
            channels, rssi, perm, remainder = header(raw)
            groups.append((channels, rssi, perm))
            tail += remainder
            packets.add(path.parent)
        elif path.suffix == '.csv':
            trajectories[path.parent] = position_columns(raw.decode())
    if len(groups) != 20 or len(packets) != 20 or packets != set(trajectories):
        raise ValueError('incomplete matched dataset')
    counts, rss, perms = [np.vstack(c) for c in zip(*groups)]
    order, n = np.unique(perms, axis=0, return_counts=True)
    difference = {}
    for j, name in enumerate(('B', 'C'), 1):
        valid = (rss[:, 0] > 0) & (rss[:, j] > 0)
        difference['A_minus_'+name] = dict(
            pairs=int(valid.sum()), median_db=float(np.median(rss[valid, 0]-rss[valid, j])))
    return dict(revision=REV, manifest_sha256=LIST_SHA256, complete_packets=len(counts),
                tail_bytes=tail, trajectory_files=len(trajectories), rows=sum(trajectories.values()),
                columns=['seconds', 'nanoseconds', 'x', 'y', 'z'],
                nrx_ntx=np.unique(counts, axis=0).tolist(),
                permutations_zero_based=[dict(order=p.tolist(), packets=int(v))
                                         for p, v in zip(order, n)],
                strongest_or_tied_a=int((rss[:, 0] == rss.max(axis=1)).sum()),
                chain_power_difference=difference,
                hardware_reference='https://arxiv.org/pdf/2109.12205#page=4',
                decoder='https://github.com/Harvard-REACT/WSR-Toolbox-cpp/blob/main/src/WSR_Util.cpp#L277',
                verified_dual_baseline=False,
                reason='Single antenna documented. Position logs lack antenna baseline attitude.')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    with args.output.open('x') as f:
        json.dump(run(args.root), f, indent=2, allow_nan=False)
