"""Synthetic hardware stress on the existing pilot, no measured coefficients."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path
import numpy as np
from wifinav_ap_frozen import estimate, radio, verify
from wifinav_rx_calibration import Layout, fit_reference, quantiles, rotate, residual, relative


def hardware(seed):
    layout = Layout('synthetic-v1', 5210000000, 80000000, tuple(radio.BINS))
    template = np.deg2rad(20.)-2*np.pi*radio.BINS*layout.spacing_hz*.5e-9
    rng = np.random.default_rng(seed)
    ref = np.ones((128, 2, 242), complex)
    ref[:, 1] = np.exp(1j*(template+np.deg2rad(rng.normal(0, 2., (128, 1)))))
    profile = fit_reference(ref, layout, known_phase_rad=np.zeros(242))
    return layout, profile, np.exp(1j*template)


def run(item, joint, cache):
    from wifinav_csi_repeat import CONFIRM, weighted
    from wifinav_joint import synth
    from wifinav_stage1_compare import read, digest
    task = item['task']
    f = task.split(':')[0]+'.npz'
    if digest(joint/'inputs'/f) != item['sha256']:
        raise ValueError('changed pilot')
    x, base = read(joint/'inputs'/f), read(joint/'fixed'/f)
    layout, profile, true_g = hardware(20261227)
    rows = []
    for arm in CONFIRM[0].T:
        seed = int(arm[0])
        z = read(cache/'fit'/str(seed)/f)
        if z['source'] != item['sha256'] or not np.array_equal(z['seeds'], arm):
            raise ValueError('changed solver seeds')
        trace = weighted(dict(base, **z, seed=seed), 'late_field')
        p = synth(x, trace, radio.RADIO)
        if not p['valid'].all() or not np.array_equal(p['bins'], radio.BINS):
            raise ValueError('incomplete samples')
        rng = np.random.default_rng([seed, int(item['sha256'][:8], 16)])
        for ap in range(p['csi'].shape[1]):
            for leg in (0, 1):
                m = p['route'] == leg
                h = p['csi'][m, ap, :, 0].astype(complex)
                uncal = rotate(h, true_g)
                uncal[:, 1] *= np.exp(1j*np.deg2rad(rng.normal(0., 2., (len(h), 1))))
                corrected = profile.apply(uncal, layout)
                np.testing.assert_allclose(abs(corrected), abs(h), atol=0., rtol=1e-12)
                errors = {}
                for mode, obs in [('ideal', h), ('biased', uncal), ('corrected', corrected)]:
                    pos = estimate(p['rx'][m][:, [0, 2]]*[1, -1], p['baseline_yaw'][m],
                                   p['s'][m], p['aligned_dbm'][m, ap], obs,
                                   center_hz=layout.center_hz, bandwidth_hz=layout.bandwidth_hz,
                                   bins=layout.bins, baseline_m=.027)
                    errors[mode] = float(np.linalg.norm(pos-p['tx'][ap, [0, 2]]*[1, -1]))
                rows.append(dict(task=task, leg=leg, ap=ap, seed=seed, n=len(h), errors=errors,
                                 residual_deg=residual(relative(corrected, layout)*
                                                       relative(h, layout).conj())))
    return rows


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('joint', 'cache', 'out'):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    lock = verify()
    items = json.loads((args.joint/'inputs/manifest.json').read_text())['pilot']
    with ProcessPoolExecutor(max_workers=6) as pool:
        rows = sum(pool.map(partial(run, joint=args.joint, cache=args.cache), items), [])
    if len(items) != 10 or len(rows) != 60:
        raise ValueError('unexpected pilot')
    out = {}
    for mode in rows[0]['errors']:
        err = np.array([r['errors'][mode] for r in rows])
        out[mode] = dict(**quantiles(err), p90=float(np.percentile(err, 90)),
                         within2=int((err <= 2.).sum()))
    report = dict(kind='synthetic', version=lock['version'], summary_m=out, rows=rows)
    with args.out.open('x') as f:
        json.dump(report, f, allow_nan=False, indent=2)
    print(out)
