"""AP47: retry missing straight rays with per-component float32 underflow checks.

Run in a dedicated process with the pinned AP47 environment. Geometry, solver,
power calculations and the original queue (including lock indexes) stay fixed.
"""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import io
import json
import sqlite3
import sys
from unittest.mock import patch

import numpy as np

import wifinav_through as through

FIRST_REPAIR = '7e9d9eb97a0533450303e0052bb964e067a3091d4df32fa8076e8d7220380738'
LIMIT = np.sqrt(float(np.finfo(np.float32).tiny))
TAG = 'direct_component_v2'
TARGETS = {
    3: ('dense', 'HY1NcmCgn3n.L1.569@36864', 49040),
    4: ('side', 'BAbdmeyTvMZ.L1.211@0', 8853),
}
INVENTORY = '0300d32c73599f0815bb68f386dde94762c99cf75e1cdd1b16fc0ba323db7a5f'


def legacy_tiny(real, imag):
    """Reproduce the original receipt predicate even after the shared fix."""
    norm = np.hypot(np.asarray(real, dtype=np.float64), np.asarray(imag, dtype=np.float64))
    return (norm > 0) & (norm < LIMIT)


component_tiny = through.tiny


def split_proof(records, xyz, hard):
    legacy, extra = [], []
    for r in records:
        x, y = r['real'], r['imag']
        if legacy_tiny(x, y):
            legacy.append(r)
            continue
        if not component_tiny(x, y) or not 0 <= r['depth'] <= 32:
            raise ValueError('not a finite component underflow')
        hit, = np.flatnonzero(np.all(xyz == r['xyz'], axis=1))
        if hit not in hard or any(u['offset'] == hit for u in extra):
            raise ValueError('unexpected direct receiver')
        extra.append(dict(r, offset=int(hit)))
    return legacy, extra


@contextmanager
def repair(pool):
    # Keep v1 receipts readable by already-running workers. Save *all* v2
    # evidence separately in the same atomic SQLite receipt as its radio data.
    original = pool.trial.compute
    previous = pool.recover

    @contextmanager
    def collect(evidence):
        records = []

        def compute(world, g, fid, xyz):
            data, stats = original(world, g, fid, xyz)
            legacy, extra = split_proof(records, xyz, data['hard'])
            evidence.extend(legacy)
            if extra:
                stats = dict(stats)
                stats[TAG] = dict(code=sha256(Path(__file__).read_bytes()).hexdigest(),
                                  rows=extra)
                print(TAG, extra, flush=True)
            return data, stats

        # The original recover() only retries empty direct rows at (0,32,16).
        # It rejects empty, multiple, reflective, zero and unexpected gains.
        with patch.object(through, 'tiny', component_tiny), previous(records), \
             patch.object(pool.trial, 'compute', compute):
            yield

    with patch.object(pool, 'recover', collect):
        yield


@contextmanager
def select_unit(queue_module, index, exclude=False):
    original = queue_module.claim

    @contextmanager
    def choose(lock, i):
        if (i == index) == exclude:
            yield False
        else:
            with original(lock, i) as acquired:
                yield acquired

    with patch.object(queue_module, 'claim', choose):
        yield


def control(ap, d, p, key, point):
    """Cross-check the failed ray and its neighbors using the same scene/GPU."""
    from tempfile import TemporaryDirectory
    ap.start()
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_ray_union import collect
    g, fid, xyz = ap.h.trial.inputs(d/'screen', p['jobs'][key], ap.h.sources()[0])
    ids = np.arange(max(0,point-8), min(len(xyz),point+8))
    with TemporaryDirectory(dir=ap.ROOT) as tmp:
        world, structure = make_scene(g, Path(tmp))
        def run():
            with through.precise_check():
                return collect(world,g,fid,xyz[ids],(0,32,16),[])
        with patch.object(through,'tiny',legacy_tiny):
            before = run()
        with patch.object(through,'tiny',component_tiny):
            after = run()
        assert len(before) == len(after) == len(ids)
        assert [int(j) for j,a,b in zip(ids,before,after) if a != b] == [point]
        slot, = np.flatnonzero(ids == point)
        ray, = after[slot]
        gain = ray[3]
        assert not before[slot] and not ray[6] and len(ray[0]) <= 32
        assert component_tiny(gain.real,gain.imag) and not legacy_tiny(gain.real,gain.imag)
        print('control',key,point,'unchanged',len(ids)-1,'gain',gain,'depth',len(ray[0]))


def check(ap, d, p, stage, unit, point, slots):
    key, ids = slots[unit]
    base = d/'screen'
    pool = ap.digest(base/'pool.json')
    xyz = np.load(ap.checked(base/(key.rsplit('.',1)[0]+'.npy'), p['jobs'][key]['rx']))
    seen = np.zeros(len(xyz),bool)
    found = []
    with sqlite3.connect('file:'+str(base/'blocks.sqlite')+'?mode=ro',uri=True) as c:
        for pin,raw,hsh,blob in c.execute('select pool,receipt,sha,data from blocks where name=?',(key,)):
            assert pool == pin and sha256(blob).hexdigest() == hsh
            meta = json.loads(raw)
            with np.load(io.BytesIO(blob)) as z:
                ix = z['ids']
                assert len(ix) == len(np.unique(ix)) == meta['points']
                assert ix.min() >= 0 and ix.max() < len(seen) and not seen[ix].any()
                seen[ix] = True
                assert ap.h.pool.validate(z,len(ix)) == meta['counts']
                assert all(component_tiny(r['real'],r['imag']) for r in meta['repair'])
                item = meta['stats'].get(TAG)
                if not item:
                    continue
                assert item['code'] in {FIRST_REPAIR, sha256(Path(__file__).read_bytes()).hexdigest()}
                assert split_proof(item['rows'],xyz[ix],z['hard']) == ([],item['rows'])
                for event in item['rows']:
                    offset = event['offset']
                    pos, = np.flatnonzero(z['hard'] == offset)
                    print('receipt',key,ix[offset],hsh,event,'dBm',z['clean'][offset],
                          'echoes',z['echoes'][pos],'uncertain',z['uncertain'][offset])
                    found.append(int(ix[offset]))
    assert seen[ids].all() and point in found
    with sqlite3.connect('file:'+str(d/'progress.sqlite')+'?mode=ro',uri=True) as c:
        assert c.execute('select count(*) from done where stage=? and unit=?',(stage,unit)).fetchone() == (1,)
    print('verified unit',unit,len(ids),flush=True)


def main(mode, i):
    import wifinav_ap47 as ap
    import wifinav_ap_100_queue as queue_module
    assert __debug__ and ap.digest(ap.ROOT/'inventory.json') == INVENTORY
    ap.manifest()
    stage, unit, point = TARGETS[i]
    d = ap.directory(i)
    p = ap.read(d)
    slots = ap.queue(d,p,stage)[1]
    key, ids = slots[unit]
    assert point in ids
    if mode == 'control':
        control(ap,d,p,key,point)
        return
    if mode in ('repair','assist'):
        with select_unit(queue_module,list(slots).index(unit),mode=='assist'), repair(ap.h.pool):
            ap.worker(d,p,stage,False)
        if mode == 'assist':
            return
    elif mode != 'check':
        raise ValueError(mode)
    check(ap,d,p,stage,unit,point,slots)


if __name__ == '__main__':
    main(sys.argv[1],int(sys.argv[2]))
