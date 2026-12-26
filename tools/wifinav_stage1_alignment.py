"""Check stored two-chain phase before/after power alignment, on verified links."""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from wifinav_supp_merge import pin, read, require


def phase_delta(raw, aligned):
    """Circular absolute error of the tone-summed RX1 vs RX0 phase in degrees."""
    require(raw.shape == aligned.shape and raw.ndim == 4 and raw.shape[1:3] == (2, 1),
            'expected valid links x two RX x one stream x tones')
    def cross(h):
        h = h.astype(np.complex128)
        return np.sum(h[:, 1, 0] * h[:, 0, 0].conj(), axis=-1)
    a, b = cross(raw), cross(aligned)
    require(np.all(np.isfinite(a)) and np.all(np.isfinite(b)), 'nonfinite correlation')
    valid = (np.abs(a) > 0) & (np.abs(b) > 0)
    return np.abs(np.angle(b[valid] * a[valid].conj(), deg=True))


def aggregate(parts):
    counts = sum((r[0] for r in parts), Counter())
    delta = np.concatenate([r[1] for r in parts])
    require(len(delta) > 0, 'no defined antenna phases')
    return dict(counts=dict(counts), phase_pairs=len(delta),
                undefined=counts['usable']-len(delta),
                phase_p95_deg=float(np.percentile(delta, 95)),
                phase_max_deg=float(np.max(delta)),
                large_fraction=counts['large']/counts['usable'])


def audit(path, digest):
    data = read(path, digest)
    require(data['csi_verified'] and len(data['tasks']) == data['totals']['tasks'],
            'combined verification missing')
    seen, parts = set(), {}
    for task in data['tasks']:
        name = task['task']
        require(name not in seen, 'duplicate task')
        seen.add(name)
        group = task['source_split']
        root = Path(data['sources'][group]['root'])
        check = read(root/task['check'])
        packet = root/task['packet']
        pin(packet, check['packets'])
        with np.load(packet, allow_pickle=False) as z:
            require(name == str(z['task']) == check['task'], 'task mismatch')
            valid = z['valid']
            delta = phase_delta(z['raw_csi'][valid], z['csi'][valid])
            large = np.abs(z['correction_db'][valid]) > 20
            retry = z['through'][valid]
            single = z['paths'][valid] == 1
            require(np.array_equal(z['single_path'][valid], single) and
                    np.array_equal(z['large_correction'][valid], large), 'incorrect flags')
            counts = Counter(tasks=1, usable=int(valid.sum()), large=int(large.sum()),
                             through=int(retry.sum()), single_path=int(single.sum()),
                             retry_and_large=int((retry & large).sum()),
                             single_and_large=int((single & large).sum()),
                             tasks_with_large=int(large.any()))
            require(counts['usable'] and (not len(delta) or delta.max() < .001),
                    'check power calibration and inter-antenna phase: '+name)
            parts.setdefault(group, []).append((counts, delta))
    parts['all'] = [r for rows in parts.values() for r in rows]
    summary = {k: aggregate(v) for k, v in parts.items()}
    counts = summary['all']['counts']
    ref = data['verified_counts']
    require(all(counts[k] == ref[k] for k in ('usable', 'through', 'single_path'))
            and counts['large'] == ref['up20']+ref['down20']
            and counts['large']+counts['through']-counts['retry_and_large'] == ref['caution'],
            'combined totals mismatch')
    return dict(script_sha=pin(Path(__file__)), index_sha=digest, groups=summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    parser.add_argument('digest')
    print(json.dumps(audit(**vars(parser.parse_args())), sort_keys=True, allow_nan=False))
