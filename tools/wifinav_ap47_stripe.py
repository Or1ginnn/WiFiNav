"""Independent CPU ray budgets for a narrow ridge and two recovery spans of AP47 example 08."""
import base64
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import os
import sqlite3
import sys

import numpy as np


def main():
    assert __debug__ and os.environ.get('CUDA_VISIBLE_DEVICES') == ''
    os.environ['WIFINAV_RAY_VARIANT'] = 'llvm_ad_mono_polarized'
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    import wifinav_ap47 as a
    from wifinav_radio_fast import initialize
    from wifinav_ray_union import collect, distinct, power
    from audit_objectnav_ap_receiver import make_scene, TX_DBM, WAVELENGTH
    from wifinav_channel import MODEL, FREQUENCIES, passband_taps
    from sionna.rt.constants import InteractionType
    initialize()
    root = a.directory(6)
    r = a.verified(root)
    name = 'QaLdnwvtxbs.L1:16'
    key = 'QaLdnwvtxbs.L1.125'
    assert str(r['rows'][name]['safe']['ap']) == '125'
    f = a.frozen(root, a.read(root))
    g, fid, rx = a.h.trial.inputs(a.h.BASE/'grids', f['jobs'][key], a.h.sources()[0])
    ij = np.rint((rx[:, ::2]-rx[:, ::2].min(axis=0))/.02).astype(int)
    lookup = {tuple(p): i for i, p in enumerate(ij)}
    cells = [(172, z) for z in range(243, 250)]+[(x, 276) for x in range(311, 314)]+[(x, 124) for x in range(82, 85)]
    ix = np.array([lookup[p] for p in cells])
    db = np.full(len(rx), np.nan)
    u = np.ones(len(rx), bool)
    paths = np.zeros(len(rx), int)
    with closing(sqlite3.connect((root/'fine/blocks.sqlite').as_uri()+'?mode=ro', uri=True)) as conn:
        for raw, pin, pool in conn.execute('SELECT data,sha,pool FROM blocks WHERE name=?', (key,)):
            assert sha256(raw).hexdigest() == pin and pool == r['fine']
            with np.load(io.BytesIO(raw)) as z:
                j = z['ids']
                db[j], u[j], paths[j] = z['clean'], z['uncertain'], z['primary'][:, 1]
    assert sha256(db.tobytes()+u.tobytes()).hexdigest() == r['fields'][key]
    out = dict(grid=cells, frozen=db[ix].tolist(), unresolved=u[ix].tolist(), primary_paths=paths[ix].tolist(),
               field=r['fields'][key], model=MODEL, specular=int(InteractionType.SPECULAR), runs={})
    print('frozen', db[ix].round(2), paths[ix], file=sys.stderr)
    with TemporaryDirectory() as tmp:
        world, structure = make_scene(g, Path(tmp))
        check_channel = sys.argv[1:] == ['--channel']
        for rays in ((200000,) if check_channel else (200000, 1000000, 2000000)):
            channels = []
            results = []
            for raw in collect(world, g, fid, rx[ix], (rays, 12, 8), []):
                row = distinct(raw)
                legacy_db = None
                if row:
                    # Fixed array, no receiver timing offset, noise or packet gate.
                    offsets = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
                    delays = np.array([p[2] for p in row])
                    gain = np.array([p[3] for p in row])
                    theta, phi = np.array([(p[4], p[5]) for p in row]).T
                    directions = np.column_stack((np.sin(theta)*np.cos(phi), np.sin(theta)*np.sin(phi)))
                    array = np.exp(2j*np.pi/WAVELENGTH*(offsets @ directions.T))
                    # Keep the legacy sensitivity study reproducible against its archived map.
                    legacy = array @ (gain[:,None]*np.exp(-2j*np.pi*delays[:,None]*FREQUENCIES))
                    legacy_db = float(TX_DBM+10*np.log10(np.mean(abs(legacy)**2)))
                    if check_channel:
                        channels.append(array @ passband_taps(gain, delays))
                top = max(row, key=lambda path: abs(path[3]), default=None)
                results.append(dict(count=len(row), db=power(row) if row else None, legacy_db=legacy_db,
                                    main_db=power([top]) if row else None,
                                    seq=top[0] if row else None, vertices=top[1] if row else None))
            if check_channel:
                h = np.asarray(channels, dtype='<c16')
                assert h.shape == (len(ix), 4, 64)
                clean = TX_DBM+10*np.log10(np.mean(abs(h)**2, axis=(1, 2)))
                power_db = np.asarray([r['db'] for r in results])
                np.testing.assert_allclose(clean, power_db, atol=.001, rtol=0)
                out.update(clean_channel_b64=base64.b64encode(h.tobytes()).decode(), shape=h.shape,
                           delta_vs_archive_db=(clean-db[ix]).tolist(),
                           dtype=h.dtype.str, tx_dbm=TX_DBM, max_error_db=float(abs(clean-power_db).max()))
            out['runs'][rays] = results
            print(rays, [(round(rec['db'], 2), rec['count'], rec['seq']) if rec['count'] else None
                         for rec in results], file=sys.stderr)
    print(json.dumps(out, allow_nan=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
