"""Measure raw Intel CSI power against held-out same-frame strength fields.

Only accepts three pinned public CSIKit fixtures. No address, frame contents,
per-packet trace or raw network identifiers are exported. No fitting at test time.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import struct

import numpy as np

from wifinav_ax210_examples import audit_feit, records

SOURCE = 'd2705ab65d179732ec53627469371f23b34e0d7f'
PINS = {
    'intel/rx_7_211206_160817.csi': '5895ee2b7fe6bf37bc65cd2b9b1f57eb41ddb66a7c003838be16f43cd4e164f0',
    'intel/rx_7_211206_160935.csi': '722e6c7e8fd71d89f9d1faff11b86a255dfad31976eace6ad65bea8dc0d5cdf0',
    'feitcsi/VHT80_5500.csi': '9487f2cfd0d9709ca719deec0f1bf15bff5f0fb9fefa4adafa8d5024bcf2f441',
}


def power(iq):
    """Unscaled mean squared IQ across tones, TX and RX. Not dBm."""
    a = np.asarray(iq, dtype=np.float64)
    if (a.ndim not in (3, 4) or a.shape[0] != 2 or a.shape[-1] != 2 or not a.size
            or not np.isfinite(a).all()):
        raise ValueError('invalid IQ')
    energy = np.square(a).sum(axis=-1)
    if not (energy.reshape(2, -1).mean(axis=1) > 0).all():
        raise ValueError('missing chain')
    return float(10 * np.log10(energy.mean()))


def metadata(data):
    """Use MVMExtra v1 addresses only for counting source groups in memory."""
    pos = 0
    while pos < len(data):
        length, _, _, count = struct.unpack_from('<IIHB', data, pos)
        end = pos + 4 + length
        pos += 11
        src = features = None
        for _ in range(count):
            size, n = struct.unpack_from('<IB', data, pos)
            start = pos + 5 + n
            version, = struct.unpack_from('<H', data, start)
            name = data[pos+5:start].rstrip(b'\0')
            payload = data[start+2:pos+4+size]
            if name == b'MVMExtra':
                if version != 1 or len(payload) < 78 or src is not None:
                    raise ValueError('unexpected MVMExtra')
                src = payload[70:76]  # two length bytes, then offset 68
            if name == b'ExtraInfo':
                if version != 1 or features is not None:
                    raise ValueError('unexpected ExtraInfo')
                features, = struct.unpack_from('<I', payload)
            pos += 4 + size
        if src is None or features is None:
            raise ValueError('missing metadata')
        yield src, features
        pos = end


def read_intel(data, groups):
    rows = []
    flags = Counter()
    meta = list(metadata(data))
    for i, (key, ts, levels, iq) in enumerate(records(data)):
        if key not in ((2412, 0, 20, 52), (2412, 1, 20, 56)):
            raise ValueError('waveform mismatch')
        src, feature = meta[i]
        flags[hex(feature)] += 1
        rows.append((key[1], power(iq), levels[0], groups.setdefault(src, len(groups)), ts))
    if len(rows) != len(meta):
        raise ValueError('incomplete file')
    return np.array(rows), dict(flags)


def describe(a):
    y = a[:, 2]
    weak = y < -75
    return dict(n=len(a), sources=len(set(a[:, 3])), zero_time=int((a[:, 4] == 0).sum()),
                weak=int(weak.sum()), weak_sources=len(set(a[weak, 3])),
                below_60=int((y < -60).sum()), median_rssi=float(np.median(y)),
                rssi_min_max=[float(y.min()), float(y.max())],
                iq_db_p05_p95=np.percentile(a[:, 1], [5, 95]).tolist(),
                iq_db_weak_median=float(np.median(a[weak, 1])) if weak.any() else None,
                iq_db_nonweak_median=float(np.median(a[~weak, 1])) if (~weak).any() else None)


def fit(train):
    """One median offset or constant per PHY mode. Uses training rows only."""
    params = {}
    for mode in np.unique(train[:, 0]):
        a = train[train[:, 0] == mode]
        params[int(mode)] = (float(np.median(a[:, 2]-a[:, 1])), float(np.median(a[:, 2])))
    return params


def predict(params, mode, iq_db):
    # No RSSI, time, source identity or test-set statistics in this interface.
    if len(mode) != len(iq_db):
        raise ValueError('inconsistent inputs')
    coefficients = np.array([params[m] for m in mode])
    return dict(raw_offset=iq_db + coefficients[:, 0], constant=coefficients[:, 1])


def metrics(y, pred):
    weak = y < -75
    masked = y < -60
    detected = pred < -75
    err = abs(y-pred)
    return dict(mae=float(err.mean()), p95=float(np.percentile(err, 95)),
                p99=float(np.percentile(err, 99)), max_abs=float(err.max()),
                mae_weak=float(err[weak].mean()) if weak.any() else None,
                mae_below_60=float(err[masked].mean()) if masked.any() else None,
                tp=int((detected & weak).sum()), fp=int((detected & ~weak).sum()),
                fn=int((~detected & weak).sum()), pred_min=float(pred.min()))


def score(train, test):
    params = fit(train)
    predictions = predict(params, test[:, 0], test[:, 1])
    out = dict(train=describe(train), test=describe(test), by_phy={},
               sources_in_both=len(set(train[:, 3]) & set(test[:, 3])),
               params={str(k): dict(offset=x, constant=b) for k, (x, b) in params.items()})
    for label, pred in predictions.items():
        out[label] = metrics(test[:, 2], pred)
    for m, phy in ((0, 'nonht'), (1, 'ht')):
        mask = test[:, 0] == m
        if mask.any():
            out['by_phy'][phy] = dict(test=describe(test[mask]), **{
                k: metrics(test[mask, 2], v[mask]) for k, v in predictions.items()})
    return out


def blocked(rows):
    # Split before any PHY filtering, in physical file order. HT timestamps are zero.
    start = len(rows)*7//10
    end = len(rows)*6//10
    return dict(train_stop=end, test_start=start, guard_rows=start-end,
                result=score(rows[:end], rows[start:]))


def cross_file(a, b):
    """Score every record once with parameters from the other file."""
    pooled = np.vstack((a, b))
    first = predict(fit(b), a[:, 0], a[:, 1])
    second = predict(fit(a), b[:, 0], b[:, 1])
    return {key: metrics(pooled[:, 2], np.concatenate((first[key], second[key])))
            for key in first}


def feit(data):
    """Treat the two unsigned fields as raw indices, without a dBm mapping."""
    pos, rows = 0, []
    while pos < len(data):
        size, = struct.unpack_from('<I', data, pos)
        flags, = struct.unpack_from('<I', data, pos+92)
        if ((flags >> 8) & 7, (flags >> 11) & 7) != (3, 2) or size != 2*242*4:
            raise ValueError('unexpected FeitCSI rate or length')
        raw = struct.unpack_from('<II', data, pos+60)
        iq = np.frombuffer(data, '<i2', offset=pos+272, count=size//2).reshape(2, 242, 2)
        rows.append((*raw, power(iq)))
        pos += 272+size
    a = np.asarray(rows)
    return dict(n=len(a), raw_min=a[:, :2].min(axis=0).tolist(),
                raw_max=a[:, :2].max(axis=0).tolist(),
                iq_db_min_max=[float(a[:, 2].min()), float(a[:, 2].max())])


def run(root):
    files, groups, features = [], {}, {}
    for name, digest in PINS.items():
        path = root / name
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError('wrong fixture: '+name)
        if name.startswith('intel/'):
            a, features[name] = read_intel(raw, groups)
            files.append(a)
        else:
            audit_feit(path)
            vht = feit(raw)
    a, b = files
    return dict(commit=SOURCE, pins=PINS, extra_info_flags=features, intel=describe(np.vstack(files)),
                file_a_to_b=score(a, b), file_b_to_a=score(b, a), held_file_pooled=cross_file(a, b),
                blocked_a=blocked(a), blocked_b=blocked(b), feit_vht80=vht)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    summary = run(args.source)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'hardware.json').write_text(json.dumps(summary, indent=2, allow_nan=False)+'\n')
    print(summary['intel'], summary['feit_vht80'])
    for key in ['file_a_to_b', 'file_b_to_a', 'blocked_a', 'blocked_b']:
        val = summary[key].get('result', summary[key])
        print(key, val['test'], val['raw_offset'], val['constant'])
