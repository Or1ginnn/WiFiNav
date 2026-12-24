"""Export ten verified AP47 reference pairs (CPU, read-only) and build offline HTML.

Use 'export' on the simulation host with its frozen PYTHONPATH. Pipe stdout
to a local JSON file, then use 'render DATA OUT' on the review machine.
"""
import base64
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import zipfile
import zlib

# Purposive examples, not a sample for estimating the population hit rate.
CASES = [
    (2, 'svBbv1Pavdk.L1:10'), (2, 'yr17PDCnDDW.L1:14'),
    (4, 'Dd4bFSTQ8gi.L1:10'), (1, '5cdEh9F2hJL.L1:13'),
    (6, 'eF36g7L6Z9M.L1:2'), (9, 'q5QZSEeHe5g.L2:18'),
    (1, 'qyAac8rV8Zk.L2:6'), (6, 'QaLdnwvtxbs.L1:16'),
    (2, 'zt1RVoi7PcG.L2:2'), (9, 'ziup5kvtCCR.L1:6'),
]


def export():
    import numpy as np
    import wifinav_ap47 as a
    from scipy.spatial import cKDTree
    from wifinav_trade_tasks import attach
    from wifinav_link import evidence
    from wifinav_spatial import pieces

    inv = a.manifest()
    pin = a.digest(a.ROOT/'inventory.json')
    assert pin == '0300d32c73599f0815bb68f386dde94762c99cf75e1cdd1b16fc0ba323db7a5f'
    grid = a.h.sources()[0]
    waves = {}
    out = []
    for i, name in CASES:
        floor, idx = name.split(':')
        assert floor in inv['waves'][i]
        if i not in waves:
            root = a.directory(i)
            plan = a.read(root)
            final = a.frozen(root, plan)
            report = a.verified(root)
            ref = a.load(a.checked(root/'references.json', report['references']))
            waves[i] = root, plan, final, report, ref
        root, plan, final, report, ref = waves[i]
        pair = report['rows'][name]
        v, z = pair['safe'], ref[name]
        assert v['strict'] and v['confirmed'] and not pair['fallback']
        assert z['alt']['verdict'] == 'pass' and z['base']['points'][0] == z['alt']['points'][0]
        assert z['base']['points'][-1] == z['alt']['points'][-1]
        key = floor+'.'+str(v['ap'])
        job = final['jobs'][key]
        assert job['site'] == z['site'] and not final['cache']
        # Bypass the production Signals writer/DDL. Only read the sealed DB.
        data = a.h.pool.Signals.__new__(a.h.pool.Signals)
        data.p, data.rxdir, data.fields = final, a.h.BASE/'grids', {}
        data.pin = report['fine']
        with closing(sqlite3.connect((root/'fine/blocks.sqlite').as_uri()+'?mode=ro', uri=True)) as conn:
            data.conn = conn
            db, u = data.field(key)
        field = sha256(db.tobytes()+u.tobytes()).hexdigest()
        assert field == report['fields'][key] and np.isfinite(db).all()
        g, fid, rx = a.h.trial.inputs(data.rxdir, job, grid)
        task, = [t for t in g['tasks'] if t['floor'] == fid and str(t['source_row']) == idx]
        tree = cKDTree(rx[:, ::2])
        with np.load(a.checked(a.h.PRE/'base01'/(floor+'.npz'), plan['floors'][floor]['graph'])) as graph:
            points, _, _ = attach(graph['p'], graph['edges'], np.asarray(task['native']))
        # References store X,Z only. Reattach the original graph heights before
        # computing any distances. Reject ambiguous height lookups.
        heights = {}
        for x, y, zz in points:
            heights.setdefault((x, zz), set()).add(y)
        paths = {}
        for label in ('base', 'alt'):
            r = z[label]
            coords = []
            for x, zz in r['points']:
                y, = heights[x, zz]
                coords.append([x, y, zz])
            coords = np.asarray(coords)
            check = evidence(coords, list(range(len(coords))), tree, db, u)
            assert check['uncertain'] == r['uncertain'] == 0
            assert check['verdict'] == r['verdict']
            for metric in ('length', 'exposed', 'peak', 'min_db', 'covered', 'cost'):
                assert abs(check[metric]-r[metric]) < 1e-7, (name, label, metric)
            path, ids, distances = pieces(coords, tree)
            assert np.isfinite(db[ids]).all()
            paths[label] = dict(length=r['length'], weak=r['exposed'], peak=r['peak'],
                                low=r['min_db'], status=r['verdict'],
                                xy=path.round(6).tolist(), meters=np.cumsum(distances).round(8).tolist(),
                                db=db[ids].round(4).tolist())
        origin = rx[:, ::2].min(axis=0)
        pix = np.rint((rx[:, ::2]-origin)/.02).astype(int)
        assert np.max(np.abs(rx[:, ::2]-origin-.02*pix)) < 1.e-6
        width, height = pix.max(axis=0)+1
        # Palette indices 0 and 1 mean outside sampled floor and unresolved.
        # Bin boundaries include -75 dBm; chart values retain four decimals.
        mask = np.zeros((height, width), dtype=np.uint8)
        mask[pix[:, 1], pix[:, 0]] = np.where(u, 1, np.floor(np.clip(db, -110, -30)+110)+2)
        assert np.count_nonzero(mask) == len(db)
        out.append(dict(wave=i, name=name, category=z['cat'], ap=v['ap'],
                        site=z['site']['xyz'][::2], gap=v['gap'], saved=v['saved'],
                        extra=v['extra_m'], kind=v['kind'], paths=paths, origin=origin.tolist(),
                        width=int(width), height=int(height), unresolved=int(u.sum()),
                        raster=base64.b64encode(zlib.compress(mask.tobytes(), 9)).decode(),
                        pins=dict(field=field, report=a.digest(root/'report.json'),
                                  references=report['references'])))
        print(name, v['kind'], round(v['gap'], 2), 'OK', file=sys.stderr)
    assert len(out) == len({c['name'].split('.')[0] for c in out}) == 10
    print(json.dumps(dict(inventory=pin, cases=out), allow_nan=False, separators=(',', ':')))

def render(source, folder):
    import struct

    def chunk(code, data):
        return (struct.pack('>I', len(data))+code+data+
                struct.pack('>I', zlib.crc32(code+data)))

    doc = json.loads(source.read_text())
    page = Path(__file__).with_suffix('.html.in').read_text()
    assert page.count('@@DATA@@') == 1
    folder.mkdir(parents=True, exist_ok=True)
    cases = doc['cases']
    assert [(r['wave'], r['name']) for r in cases] == CASES
    for index, c in enumerate(cases, 1):
        c['id'] = index
        w, h = c['width'], c['height']
        raw = zlib.decompress(base64.b64decode(c.pop('raster')))
        assert len(raw) == w*h
        # A grayscale PNG stores the bin indices losslessly for browser decoding.
        body = b''.join(b'\x00'+raw[i:i+w] for i in range(0, len(raw), w))
        png = (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 0, 0, 0, 0))+
               chunk(b'IDAT', zlib.compress(body, 9))+chunk(b'IEND', b''))
        c['img'] = base64.b64encode(png).decode()
        for r in c['paths'].values():
            assert len(r['meters']) == len(r['db']) == len(r['xy'])-1
            assert abs(r['meters'][-1]-r['length']) < 1.e-6
        assert abs(c['paths']['base']['weak']-c['paths']['alt']['weak']-c['saved']) < 1.e-6

    def write(name, rows):
        compact = json.dumps(dict(doc, cases=rows), ensure_ascii=False, separators=(',', ':'),
                             allow_nan=False).replace('<', '\\u003c')
        (folder/name).write_text(page.replace('@@DATA@@', compact), encoding='utf-8')

    write('index.html', cases)
    with zipfile.ZipFile(folder/'WiFiNav-10.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.write(folder/'index.html', 'index.html')
        for c in cases:
            name = f"{c['id']:02d}-{c['name'].replace(':', '-')}.html"
            write(name, [c])
            archive.write(folder/name, name)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    if sys.argv[1:] == ['export']:
        export()
    elif len(sys.argv) == 4 and sys.argv[1] == 'render':
        render(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit('use export or render DATA OUT')
