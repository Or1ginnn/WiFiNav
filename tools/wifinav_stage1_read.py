"""Read one zero-based Stage 1 receiver sample, retaining all APs in archive order."""
import argparse
import json
from pathlib import Path

import numpy as np


def read_sample(path, index=0):
    """Return aligned complex CSI [AP, RX, stream, tone] and masks in the same AP order.

    valid gates CSI and aligned_dbm. geometry_valid gates the coverage field trend.
    phase_valid additionally requires nonzero cross-correlation of the two RX chains.
    """
    with np.load(path, allow_pickle=False) as z:
        valid = z['valid']
        n, m = valid.shape
        if not 0 <= index < n:
            raise IndexError(f'expected 0 <= index < {n}, got {index}')
        out = dict(task=str(z['task']), index=index, center_hz=int(z['center_hz']),
                   valid=valid[index], sites=z['sites'], powers=z['powers'], tx=z['tx'], bins=z['bins'])
        for key in ('rx', 's', 'baseline_yaw', 'grid_valid', 'support_valid', 'geometry_valid',
                    'trend', 'aligned_dbm', 'paths', 'through', 'caution', 'large_correction',
                    'correction_db', 'single_path'):
            out[key] = z[key][index]
        h = z['csi']
        if (h.shape != (n, m, 2, 1, 242) or not np.iscomplexobj(h) or
                out['tx'].shape != (m, 3) or out['sites'].shape != (m,) or
                out['powers'].shape != (m,) or out['bins'].shape != (242,)):
            raise ValueError('unexpected AP or CSI axes')
        out['csi'] = h[index].copy()

    ok, geo = out['valid'], out['geometry_valid']
    h = out['csi'].astype(np.complex128)
    if (ok.dtype != bool or geo != (out['grid_valid'] & out['support_valid']) or
            (ok.any() and not geo) or not np.array_equal(ok, out['paths'] > 0) or
            not np.all(np.isfinite(out['trend']) == geo) or
            not np.all(np.isfinite(h[ok])) or not np.all(np.isnan(h[~ok])) or
            not np.all(np.isnan(out['aligned_dbm'][~ok]))):
        raise ValueError('inconsistent sample masks')
    # Check the two chains in linear power units before converting to dBm.
    energy = np.mean(np.abs(h[ok])**2, axis=(1, 2, 3))
    if (np.any(energy <= 0) or not np.allclose(out['powers'][ok] + 10*np.log10(energy),
                                              out['aligned_dbm'][ok], rtol=0, atol=1e-5)):
        raise ValueError('CSI and same-frame power disagree')
    cross = np.sum(h[:, 1, 0] * h[:, 0, 0].conj(), axis=-1)
    out['phase_valid'] = ok & (np.abs(cross) > 0)
    out['phase_deg'] = np.where(out['phase_valid'], np.angle(cross, deg=True), np.nan)
    return out


def describe(sample):
    """JSON-friendly metadata. Omit receive power and phase when the link is missing."""
    rows = []
    for j, site in enumerate(sample['sites']):
        ok = bool(sample['valid'][j])
        notes = []
        if not sample['grid_valid']:
            notes.append('最近网格无效')
        if not sample['support_valid']:
            notes.append('采样位置未通过地面支撑检查')
        if sample['geometry_valid'] and not ok:
            notes.append('未求得传播路径')
        if sample['through'][j]:
            notes.append('尝试了穿透补算')
        if sample['large_correction'][j]:
            notes.append('功率修正绝对值超过 20 dB')
        if sample['single_path'][j]:
            notes.append('仅一条路径，对齐功率由覆盖趋势决定')
        if ok and not sample['phase_valid'][j]:
            notes.append('天线互相关为零，相位未定义')
        rows.append(dict(site=str(site), tx_xyz_m=sample['tx'][j].tolist(),
                         tx_dbm=float(sample['powers'][j]), valid=ok,
                         trend_dbm=float(sample['trend'][j]) if sample['geometry_valid'] else None,
                         aligned_dbm=float(sample['aligned_dbm'][j]) if ok else None,
                         phase_rx1_minus_rx0_deg=(float(sample['phase_deg'][j])
                                                  if sample['phase_valid'][j] else None),
                         paths=int(sample['paths'][j]), caution=bool(sample['caution'][j]), notes=notes))
    return dict(task=sample['task'], index=sample['index'], arc_m=float(sample['s']),
                rx_xyz_m=sample['rx'].tolist(), center_hz=sample['center_hz'],
                geometry_valid=bool(sample['geometry_valid']), csi_axes=['AP', 'RX', 'stream', 'tone'],
                csi_shape=list(sample['csi'].shape), aps=rows,
                note='Habitat XYZ 米，Y 轴向上。每台 AP 独立列出。接收功率和相位来自未做实机校准的干净信道。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packet', type=Path, help='packets/<task>.npz')
    parser.add_argument('--index', type=int, default=0, help='zero-based receiver sample')
    args = parser.parse_args()
    try:
        sample = read_sample(args.packet, args.index)
    except (OSError, KeyError, ValueError, IndexError) as exc:
        parser.error(str(exc))
    print(json.dumps(describe(sample), ensure_ascii=False, allow_nan=False, indent=2))
