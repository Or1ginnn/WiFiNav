"""Standalone CPU cross-check of the AP47 legacy combiner against Sionna RT 2.2.0."""
from contextlib import closing
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import numpy as np


def replay(paths, timing):
    import wifinav_radio_fast as fast
    from objectnav_receiver_v2 import unique_rays
    from sionna.rt.constants import InteractionType
    from audit_objectnav_ap_receiver import FREQUENCIES, FREQUENCY, TX_DBM, WAVELENGTH
    actual = fast.powers(paths, timing)
    ar, ai = paths.a
    gain = np.asarray(ar)[:, 0, 0, 0, :].astype(float)+1j*np.asarray(ai)[:, 0, 0, 0, :].astype(float)
    t, theta, phi = [np.asarray(x)[:, 0, :].astype(float) for x in (paths.tau, paths.theta_r, paths.phi_r)]
    valid = np.asarray(paths.valid)[:, 0, :]
    types = np.asarray(paths.interactions)[:, :, 0, :]
    vertices = np.asarray(paths.vertices)[:, :, 0, :, :]
    cir, tau = paths.cir(normalize_delays=False, out_type='numpy')
    cfr = paths.cfr(FREQUENCIES, normalize_delays=False, normalize=False, out_type='numpy')
    offsets = np.array([[-1, -1], [-1, 1], [1, -1], [1, 1]])*WAVELENGTH/4

    def dbm(h):
        return float(TX_DBM+10*np.log10(np.mean(np.abs(h)**2)))

    for i, (saved, size) in enumerate(actual):
        ix = np.flatnonzero(valid[i])
        if not len(ix):
            yield None
            continue
        # Reference 1: unmodified Sionna receive element, all paths, before custom de-duplication.
        delay = t[i, ix]
        freq = np.exp(-2j*np.pi*delay[:, None]*FREQUENCIES)
        taps = gain[i, ix, None]*freq
        correct = taps*np.exp(-2j*np.pi*FREQUENCY*delay[:, None])
        reference = cfr[i, 0, 0, 0, 0, :].astype(complex)
        rel = lambda h: float(np.linalg.norm(h-reference)/np.linalg.norm(reference))
        # Reference 2: same de-duplication and virtual antenna geometry for all three variants.
        seq = types[:, i, ix]
        keep = unique_rays(seq, vertices[:, i, ix, :], t[i, ix], np.any(seq & InteractionType.SPECULAR, axis=0))
        idx = ix[keep]
        assert len(idx) == size and np.array_equal(t[i, idx], tau[i, 0, idx])
        th, ph = theta[i, idx], phi[i, idx]
        direction = np.column_stack((np.sin(th)*np.cos(ph), np.sin(th)*np.sin(ph)))
        array = np.exp(2j*np.pi/WAVELENGTH*(offsets @ direction.T))
        # A common packet timing error is unit modulus per subcarrier. Exclude it for
        # this power test. Do not use the synthetic clock offset as propagation delay.
        raw = array @ taps[keep]
        new = array @ correct[keep]
        official = array @ (cir[i, 0, 0, 0, idx, 0, None].astype(complex)*freq[keep])
        inc = float(TX_DBM+10*np.log10(np.sum(abs(gain[i, idx])**2)))
        dominant = idx[np.argmax(abs(gain[i, idx]))]
        strongest = [int(v) for v in types[:, i, dominant] if v]
        assert abs(saved-dbm(new)) < .002
        yield dict(top=strongest, paths=size, legacy=dbm(raw), offset_only=dbm(raw), with_fc=dbm(new),
                   production=saved,
                   from_cir=dbm(official), incoherent=inc, old_rel=rel(taps.sum(axis=0)),
                   new_rel=rel(correct.sum(axis=0)))


def run(cases, section=False):
    assert __debug__ and os.environ.get('CUDA_VISIBLE_DEVICES') == ''
    os.environ['WIFINAV_RAY_VARIANT'] = 'llvm_ad_mono_polarized'
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import wifinav_ap47 as a
    import wifinav_radio_fast as fast
    from audit_objectnav_ap_receiver import make_scene
    from run_objectnav_ap_radio import habitat_to_glb
    fast.initialize()
    grid = a.h.sources()[0]
    for i, name in sorted(cases, key=lambda e: not e[1].startswith('QaLdnwvtxbs.')):
        if section and not name.startswith('QaLdnwvtxbs.'):
            continue
        d = a.directory(i)
        r = a.verified(d)
        key = name.split(':')[0]+'.'+str(r['rows'][name]['safe']['ap'])
        job = a.frozen(d, a.read(d))['jobs'][key]
        g, fid, xyz = a.h.trial.inputs(a.h.BASE/'grids', job, grid)
        vals = np.full(len(xyz), np.nan)
        valid = np.zeros(len(xyz), bool)
        u = np.ones(len(xyz), bool)
        with closing(sqlite3.connect((d/'fine/blocks.sqlite').as_uri()+'?mode=ro', uri=True)) as conn:
            for raw, pin, pool in conn.execute('SELECT data,sha,pool FROM blocks WHERE name=?', (key,)):
                assert sha256(raw).hexdigest() == pin and pool == r['fine']
                with np.load(io.BytesIO(raw)) as z:
                    ids = z['ids']
                    vals[ids], u[ids] = z['clean'], z['uncertain']
                    valid[ids] = np.isfinite(z['primary'][:, 0])
        assert sha256(vals.tobytes()+u.tobytes()).hexdigest() == r['fields'][key]
        rng = np.random.default_rng(20261224)
        uniform = rng.choice(np.flatnonzero(valid), size=48, replace=False)
        near = np.setdiff1d(np.flatnonzero(valid & (abs(vals+75)<=3)), uniform)
        batches = [('uniform', uniform), ('threshold', rng.choice(near, size=16, replace=False))]
        if name.startswith('QaLdnwvtxbs.'):
            xy = xyz[:, ::2]
            ij = np.rint((xy-xy.min(axis=0))/.02).astype(int)
            lookup = {tuple(v): j for j, v in enumerate(ij)}
            cells = [(172, z) for z in range(243, 250)]+[(x, 276) for x in range(311, 314)]+[(x, 124) for x in range(82, 85)]
            batches.insert(0, ('audit13', np.array([lookup[p] for p in cells])))
        if section:
            # A 12 cm transect on a fixed horizontal plane. No ground truth or interpolation.
            center = xyz[lookup[172, 246]]
            assert np.max(np.abs(xyz[[lookup[172, z] for z in range(243,250)], 1]-center[1])) < 1.e-5
            dense = np.repeat(center[None, :], 121, axis=0).astype(float)
            dense[:, 2] += np.arange(-60, 61)/1000
            group_ids = np.arange(len(xyz), len(xyz)+121)
            xyz = np.vstack((xyz, dense))
            batches = [batches[0], ('transect',group_ids)]
        cfg = g['config']
        tx = habitat_to_glb([job['site']['xyz']], cfg['ap_height_above_floor_m'])[0]
        assert g['floors'][fid]['candidates'][0]['xyz'] == job['site']['xyz']
        with TemporaryDirectory() as tmp:
            world, structure = make_scene(g, Path(tmp))
            def batch(ix):
                try:
                    rx = habitat_to_glb(xyz[ix], cfg['rx_height_above_floor_m'])
                    paths, slots = fast.solve_once(world, rx, tx, fast.WIDE, [])
                except fast.Saturated:
                    assert len(ix) > 1
                    for sub in np.array_split(ix, 2):
                        yield from batch(sub)
                else:
                    yield from replay(paths, slots)

            budgets = (200000, 1000000, 2000000) if section else (200000,)
            for rays, (group, group_ids) in ((n, b) for n in budgets for b in batches):
                if group == 'transect' and rays == 2000000:
                    continue
                fast.RAYS = rays
                for j in range(0, len(group_ids), 16):
                    ix = group_ids[j:j+16]
                    for k, record in zip(ix, batch(ix), strict=True):
                        extra = dict(mm=int(k-len(vals))-60) if group == 'transect' else dict(frozen=float(vals[k]))
                        print(json.dumps(dict(name=name, group=group, index=int(k), rays=rays, **extra,
                                              compare=record), allow_nan=False), flush=True)
                print(group, rays, 'done', file=sys.stderr)
            print(name, 'complete', file=sys.stderr)
            del world, structure


if __name__ == '__main__':
    from wifinav_ap47_gallery import CASES
    run(CASES, '--section' in sys.argv)
