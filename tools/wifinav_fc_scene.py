"""Isolated fixed-path replay, AP47 wave 06. Do not write into the production cache."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import gzip
import io
import json
import os
import sqlite3
import sys
import time

import numpy as np

NAME, KEY = 'QaLdnwvtxbs.L1:16', 'QaLdnwvtxbs.L1.125'


def inputs(out):
    import wifinav_ap47 as a
    from scipy.spatial import cKDTree
    from wifinav_trade_tasks import attach
    from wifinav_spatial import pieces
    from wifinav_recovery import peak
    from wifinav_channel import MODEL
    root = a.directory(6)
    plan = a.read(root)
    f, report = a.frozen(root, plan), a.verified(root)
    floor = KEY.rsplit('.', 1)[0]
    pair = a.load(a.checked(root/'references.json', report['references']))[NAME]
    assert pair['site'] == f['jobs'][KEY]['site'] and report['rows'][NAME]['safe']['ap'] == 125
    g, fid, xyz = a.h.trial.inputs(a.h.BASE/'grids', f['jobs'][KEY], a.h.sources()[0])
    tree = cKDTree(xyz[:, ::2])
    task, = [t for t in g['tasks'] if t['floor']==fid and str(t['source_row'])=='16']
    with np.load(a.checked(a.h.PRE/'base01'/(floor+'.npz'), plan['floors'][floor]['graph'])) as graph:
        p, _, _ = attach(graph['p'], graph['edges'], np.array(task['native']))
    lookup = {}
    for x,y,z in p:
        lookup.setdefault((x,z), set()).add(y)
    db = np.full(len(xyz), np.nan)
    u, count = np.ones(len(xyz), bool), np.full(len(xyz), -1)
    with closing(sqlite3.connect((root/'fine/blocks.sqlite').as_uri()+'?mode=ro', uri=True)) as con:
        for raw,pin,pool in con.execute("SELECT data,sha,pool FROM blocks WHERE name=?", (KEY,)):
            assert sha256(raw).hexdigest()==pin and pool==report['fine']
            with np.load(io.BytesIO(raw)) as z:
                j = z['ids']
                db[j],u[j],count[j] = z['clean'],z['uncertain'],z['primary'][:,1]
    assert sha256(db.tobytes()+u.tobytes()).hexdigest()==report['fields'][KEY]
    lines = {}
    for arm in ('base','alt'):
        points = []
        for x,z in pair[arm]['points']:
            y, = lookup[x,z]
            points.append((x,y,z))
        xy,ids,ds = pieces(np.asarray(points),tree)
        assert not u[ids].any() and abs(peak(xy,db[ids]<-75,ds)-pair[arm]['peak'])<1.e-7
        lines[arm] = dict(xy=xy.tolist(),ids=ids.tolist(),lengths=ds.tolist())
    ids = np.unique(np.concatenate([r['ids'] for r in lines.values()]))
    assert len(ids)==1533 and np.sum(count[ids]==0)==83
    np.savez(out/'positions.npz', xyz=xyz, ids=ids, count=count)
    (out/'geometry.json').write_text(json.dumps(g))
    data = dict(key=KEY, name=NAME, field=report['fields'][KEY], fid=fid, lines=lines, model=MODEL,
                frozen={int(i):float(db[i]) for i in ids}, site=pair['site'])
    (out/'paths.json').write_text(json.dumps(data,allow_nan=False))


def run(out, group, part, total):
    assert os.environ.get('CUDA_VISIBLE_DEVICES')==''
    os.environ['WIFINAV_RAY_VARIANT'] = 'llvm_ad_mono_polarized'
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    import wifinav_radio_fast as fast
    import wifinav_ray_union as rays
    import wifinav_ray_convergence as cv
    from wifinav_batch2 import grouping
    from wifinav_through import recover
    from wifinav_grid2 import compute,validate
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_channel import MODEL
    fast.initialize()
    dr.set_thread_count(4 if group=='hard' else 2)
    info = json.loads((out/'paths.json').read_text())
    assert info['model']==MODEL and info['name']==NAME
    g = json.loads((out/'geometry.json').read_text())
    with np.load(out/'positions.npz') as source:
        xyz,ids,count = (source[k] for k in ('xyz','ids','count'))
    ids = np.array_split(ids[(count[ids]==0)==(group=='hard')], total)[part]
    power, evaluate = fast.powers, cv.evaluate
    target = out/f'{group}-{part}-{total}.json.gz'
    assert not target.exists()
    primary, repairs, events = [], [], []
    def pack(row):
        return [[seq,coords,d,[gain.real,gain.imag],a,b,s] for seq,coords,d,gain,a,b,s in row]

    def snapshot(paths, timing):
        primary.extend(pack(r) for r in rays.extract(paths,len(timing)))
        return power(paths,timing)

    def record(straight, a, b):
        repairs.append(pack(cv.partition(straight, a+b)))
        return evaluate(straight,a,b)

    start = time.monotonic()
    def log(spec, positions, result):
        print('ray batch',spec[0],len(positions),round(time.monotonic()-start,2),flush=True)

    with TemporaryDirectory(dir=out) as tmp:
        world, structure = make_scene(g,Path(tmp))
        with grouping('pair'), recover(events), patch.object(fast,'powers',snapshot), patch.object(cv,'evaluate',record):
            collect = cv.collect
            def traced(w,geom,fid,pos,spec,calls):
                v = collect(w,geom,fid,pos,spec,calls)
                log(spec,pos,v)
                return v
            with patch.object(cv,'collect',traced):
                data, stats = compute(world,g,info['fid'],xyz[ids])
        counts = validate(data,len(ids))
    assert len(primary)==len(ids)
    # compute() evaluates up to 32 hard points first, then their retries in order.
    cursor = 0
    for start_ix in range(0,len(data['hard']),32):
        positions = data['hard'][start_ix:start_ix+32]
        for i in positions:
            primary[i] = repairs[cursor]
            cursor += 1
        for i in positions[data['retry'][start_ix:start_ix+32]]:
            primary[i] = repairs[cursor]
            cursor += 1
    assert cursor==len(repairs)
    result = dict(model=MODEL, field=info['field'], ids=ids.tolist(), rays=primary,
                  db=data['clean'].tolist(), u=data['uncertain'].tolist(),
                  first=data['primary'][:,1].tolist(), counts=counts, stats=stats)
    writing = target.with_suffix('.tmp')
    with gzip.open(writing,'xt') as stream:
        json.dump(result,stream,allow_nan=False,separators=(',',':'))
    writing.rename(target)
    print('complete',target.name,counts,round(time.monotonic()-start,2),flush=True)


if __name__=='__main__':
    assert __debug__
    folder = Path(sys.argv[1])
    if sys.argv[2]=='inputs':
        inputs(folder)
    else:
        assert sys.argv[2] in ('primary','hard')
        run(folder,sys.argv[2],int(sys.argv[3]),int(sys.argv[4]))
