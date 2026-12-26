"""Frequency selectivity and RMS delay spread for both routes of the frozen ten-task pilot."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


PILOT_SHA256 = '4f701d419218838be17e95bdc536fae168e7d9c695823976c7274b6113db778b'
BINS = np.r_[-122:-1, 2:123]
# The pilot excludes DC and ±1. Use only common frequency offsets, no interpolation.
GROUPS = {'full242': BINS, 'center54': BINS[abs(BINS) <= 28],
          'common28': np.r_[-28:0:2, 3:28:2, 28]}


def spectral(h, bins):
    """Per-link, per-chain amplitude standard deviation in dB, ddof=0."""
    if not np.array_equal(bins, BINS) or h.shape[-1] != len(BINS):
        raise ValueError('unexpected VHT80 bins')
    amp = np.abs(h.astype(np.complex128))
    if not np.all(np.isfinite(amp) & (amp > 0)):
        raise ValueError('nonfinite or zero bin')
    db = 20*np.log10(amp)
    return np.stack([np.std(db[..., np.isin(bins, g)], axis=-1)
                     for g in GROUPS.values()], axis=-1)


def delay_ns(taps, ptr, counts):
    """Convert AP-major paths to [sample, AP] energy-weighted RMS delays."""
    if (ptr.shape != (counts.size+1,) or ptr[0] != 0 or ptr[-1] != len(taps)
            or (counts < 1).any() or not np.array_equal(np.diff(ptr), counts.T.ravel())):
        raise ValueError('invalid AP-major path table')
    energy = np.sum(taps[:, :2]**2, axis=1)
    t = taps[:, 2]*1e9
    total = np.add.reduceat(energy, ptr[:-1])
    if (total <= 0).any() or not np.isfinite(taps).all() or (t < 0).any():
        raise ValueError('invalid path energy or delay')
    mean = np.add.reduceat(energy*t, ptr[:-1])/total
    residual = t - np.repeat(mean, np.diff(ptr))
    rms = np.sqrt(np.add.reduceat(energy*residual**2, ptr[:-1])/total)
    return rms.reshape(counts.T.shape).T


def summarize(spread):
    return dict(links=len(spread), per_rx_median_db=np.median(spread, axis=0).tolist(),
                pooled_median_db=np.median(spread, axis=(0, 1)).tolist(),
                pooled_p90_db=np.percentile(spread, 90, axis=(0, 1)).tolist())


def audit(root):
    manifest = (root/'inputs/manifest.json').read_bytes()
    if hashlib.sha256(manifest).hexdigest() != PILOT_SHA256:
        raise ValueError('unexpected pilot manifest')
    rows, by_task = [], {}
    for item in json.loads(manifest)['pilot']:
        name = item['task'].split(':')[0]+'.npz'
        with np.load(root/'fixed'/name) as z, np.load(root/'packets'/name) as x:
            if (str(z['source']) != item['sha256'] or str(x['source']) != item['sha256']
                    or str(x['task']) != item['task'] or not x['valid'].all()
                    or z['carrier'] != 5_210_000_000 or z['seed'] != 86 or z['rotate']
                    or x['trace_seed'] != 86 or x['rotated']):
                raise ValueError('unexpected source, seed, rotation or invalid link')
            counts = x['paths']
            rms = delay_ns(z['taps'], z['offsets'], counts)
            if counts.size != item['links'] or x['csi'].shape != (*counts.shape, 2, 1, 242):
                raise ValueError('invalid CSI dimensions')
            values, raw = (spectral(x[k].reshape(-1, 2, 242), x['bins'])
                           for k in ('csi', 'raw_csi'))
            by_task[item['task']] = summarize(values)
            rows.append((values, rms.ravel(), counts.ravel(), np.repeat(x['route'], counts.shape[1]),
                         abs(raw-values).max()))
    values, rms, count, route = [np.concatenate(col) for col in list(zip(*rows))[:4]]
    masks = {'single': count == 1, '2_to_4': (count >= 2) & (count <= 4), '5_plus': count >= 5,
             'shortest': route == 0, 'legacy': route == 1, 'lt1ns': rms < 1,
             '1_to_lt3ns': (rms >= 1) & (rms < 3), '3_to_lt10ns': (rms >= 3) & (rms < 10),
             'ge10ns': rms >= 10}
    return dict(manifest_sha256=PILOT_SHA256, group_order=list(GROUPS), center_hz=5_210_000_000,
                bin_hz=312_500, bins={k: v.tolist() for k, v in GROUPS.items()},
                all=summarize(values), by_task=by_task,
                groups={k: summarize(values[m]) for k, m in masks.items()},
                rms_delay_ns_p50_p90=np.percentile(rms, [50, 90]).tolist(),
                max_spread_change_after_alignment_db=float(max(row[-1] for row in rows)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(audit(args.root), indent=2, allow_nan=False)+'\n')
