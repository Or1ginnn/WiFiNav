"""Produce per-AP channel samples, with no association, delivery or navigation labels."""
import argparse
from collections import defaultdict
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import traceback

import numpy as np

from wifinav_ax210 import CONFIG, profile, tones
from wifinav_joint import received, synth
from wifinav_joint_trace import batch, world_for

ASSETS = 'ac546fc59cee4c37fd573d233953c2aa199ac82370e29ca9732c58028097a6a3'
QUALITY = '36dcbf6e0e70bf35a31364a7e3587c3b1f02f89ac7541ac775023e44a4b33b89'
RADIO = '30ce6950d0f77c7eff9c9dec75bd64f04bfe5b1408a593d537e2e8719853de17'
SUPPORT = '153455d461ebe13a00c6fbdf64983e82154590accbe9637151b17b7c6bbd6a06'
SEED, RAYS, BATCH = 86, 200000, 16


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def manifest(root):
    f = root/'assets/manifest.json'
    if digest(f) != ASSETS or digest(CONFIG) != RADIO or digest(root/'support.npz') != SUPPORT:
        raise ValueError('unmatched stage 1 inputs or profile')
    return json.loads(f.read_bytes())


def order(tasks, part, parts):
    """Try our own scenes first, then steal unclaimed tasks. Each worker can finish alone."""
    groups = defaultdict(list)
    for t in tasks:
        groups[t['floor'].split('.')[0]].append(t)
    bins = [[] for _ in range(parts)]
    loads = [0]*parts
    def size(g):
        return sum(t['links'] for t in g)
    for g in sorted(groups.values(), key=size, reverse=True):
        i = loads.index(min(loads))
        bins[i].extend(sorted(g, key=lambda t: t['links']))
        loads[i] += size(g)
    return bins[part] + [t for i,b in enumerate(bins) if i != part for t in reversed(b)]


def load_x(root, t):
    path = root/'assets'/t['file']
    if digest(path) != t['sha256']:
        raise ValueError('changed receiver coordinates')
    with np.load(path) as z:
        x = dict(z)
    if (str(x['task']) != t['task'] or x['trend'].shape != (t['samples'],len(t['sites']))
            or x['valid'].shape != (t['samples'],) or x['valid'].dtype != np.bool_
            or int(x['center_hz']) != profile()['center_hz']
            or not np.array_equal(x['powers'], t['powers']) or not np.array_equal(x['sites'], t['sites'])):
        raise ValueError('task mismatch')
    with np.load(root/'support.npz') as masks:
        support=masks[t['task']]
    if support.shape != x['valid'].shape or support.dtype != np.bool_:
        raise ValueError('exact support check')
    x['grid_valid']=x['valid']
    x['support_valid']=support
    x['valid']=x['grid_valid'] & support
    return x


def solve(world, x, t, faces):
    from sionna.rt import Transmitter
    from run_objectnav_ap_radio import habitat_to_glb
    tx, rx = [habitat_to_glb(x[k], 0.) for k in ('tx','rx')]
    log, ptr, rays, repair = [], [0], [], []
    for j,point in enumerate(tx):
        rows = [[] for _ in rx]
        world.add(Transmitter(name='tx',position=point.tolist(),power_dbm=float(x['powers'][j])))
        try:
            for retry in (False,True):
                args = argparse.Namespace(rays=RAYS,seed=SEED,repair=retry)
                ids = [i for i in range(len(rx)) if x['valid'][i] and not rows[i]]
                if retry:
                    repair.extend([not r and bool(v) for r,v in zip(rows,x['valid'])])
                for start in range(0,len(ids),BATCH):
                    idx = ids[start:start+BATCH]
                    found = batch(world,rx[idx],args,log)
                    if len(found) != len(idx):
                        raise ValueError('incomplete batch')
                    for i,r in zip(idx,found):
                        rows[i] = r
        finally:
            world.remove('tx')
        for r in rows:
            rays.extend(r)
            ptr.append(len(rays))
    taps = np.asarray(rays,dtype=float).reshape(-1,5)
    if not np.isfinite(taps).all() or len(ptr) != t['links']+1:
        raise ValueError('invalid tap data')
    return dict(source=t['sha256'], quality=QUALITY, rotate=False, seed=SEED, rays=RAYS,
                carrier=profile()['center_hz'], faces=faces, offsets=np.asarray(ptr),
                through=np.asarray(repair), support_sha=SUPPORT, taps=taps, batches=log)


def packet(x, z):
    # Keep the geometry mask separate from link validity. Do not save legacy
    # association choices or their moving averages from the pilot synthesizer.
    x = dict(x)
    geo = x.pop('valid')
    data = synth(x,z,profile())
    for key in ('serving','rssi20','raw20','route'):
        del data[key]
    data['geometry_valid'] = geo
    data['trend'] = np.where(geo[:,None], x['trend'], np.nan)
    data['single_path'] = data['paths']==1
    data['large_correction'] = abs(data['correction_db'])>20
    data['manifest_sha'] = ASSETS
    data['radio_sha'] = RADIO
    data['support_sha'] = SUPPORT
    return data


def audit(d, t):
    n,m = t['samples'],len(t['powers'])
    valid = d['valid']
    good = np.broadcast_to(d['geometry_valid'][:,None],(n,m))
    if (d['task']!=t['task'] or d['source']!=t['sha256'] or d['quality']!=QUALITY or
            d['radio_sha']!=RADIO or d['manifest_sha']!=ASSETS or d['rotated'] or
            d['trace_seed']!=SEED or d['rays']!=RAYS or
            not np.array_equal(d['powers'],t['powers']) or not np.array_equal(d['sites'],t['sites']) or
            not np.array_equal(d['bins'],tones(profile())) or valid.shape!=(n,m) or
            int(d['grid_valid'].sum())!=t['valid_samples'] or d['support_sha']!=SUPPORT or
            not np.array_equal(d['geometry_valid'],d['grid_valid'] & d['support_valid']) or
            not np.array_equal(valid,d['paths']>0) or (valid & ~good).any() or
            not np.array_equal(np.isfinite(d['trend']),good) or
            not np.array_equal(d['large_correction'],abs(d['correction_db'])>20) or
            not np.array_equal(d['caution'], ~valid | d['through'] | d['large_correction'])):
        raise ValueError('packet provenance or mask mismatch')
    for key,name in [('csi','aligned_dbm'),('raw_csi','raw_dbm')]:
        h=d[key]
        if (h.shape!=(n,m,2,1,242) or not np.isfinite(h[valid]).all()
                or not np.isnan(h[~valid]).all()
                or not np.allclose(received(h,d['powers']),d[name],rtol=0,atol=1e-5,equal_nan=True)):
            raise ValueError('power or CSI mismatch')
    scale=d['correction_db'][valid]
    reference=d['raw_csi'][valid].astype(complex)*10**(scale[:,None,None,None]/20)
    if not np.allclose(reference,d['csi'][valid],rtol=2.e-6,atol=0):
        raise ValueError('complex phase or relative gain changed')
    base=d['powers']+10*np.log10(d['tap_energy'])+d['correction_db']
    if not np.allclose(base[valid],d['trend'][valid],rtol=0,atol=1e-8):
        raise ValueError('long-term power mismatch')
    def cnt(a):
        return int(np.count_nonzero(a))
    return dict(links=n*m, usable=cnt(valid), geometry_excluded=cnt(~good),
                unresolved=cnt(good & ~valid), through=cnt(d['through'] & valid),
                single_path=cnt(d['paths']==1), down20=cnt(scale < -20), up20=cnt(scale > 20),
                caution=cnt(valid & d['caution']))


def save_npz(dst, values):
    tmp=dst.with_suffix('.partial')
    with tmp.open('wb') as f:
        np.savez(f, **values)
    tmp.replace(dst)


def read(path):
    with np.load(path) as z:
        return dict(z)


def write_json(dst, data):
    tmp=dst.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,allow_nan=False,sort_keys=True)+'\n')
    tmp.replace(dst)


def generate(root, q, tasks, limit, stop):
    import mitsuba as mi
    mi.set_variant(os.environ['WIFINAV_RAY_VARIANT'])
    from wifinav_radio_fast import initialize
    initialize()
    if digest(q/'quality.json')!=QUALITY:
        raise ValueError('geometry version')
    for sub in ('taps','packets','checks','pending'):
        (root/sub).mkdir(exist_ok=True)
    scene, world, count, failed = None, None, 0, 0
    for t in tasks:
        if (limit and count>=limit) or (root/'PAUSE').exists() or (stop and time.time()>=stop):
            break
        k=Path(t['file']).stem
        check=root/'checks'/(k+'.json')
        if check.exists():
            continue
        with (root/'pending'/(k+'.lock')).open('a') as lock:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            if check.exists():
                continue
            start=time.monotonic()
            print('begin',t['task'],t['links'],flush=True)
            try:
                x=load_x(root,t)
                tap=root/'taps'/(k+'.npz')
                packet_path=root/'packets'/tap.name
                if not tap.exists():
                    name=t['floor'].split('.')[0]
                    if name!=scene:
                        scene,world=None,None
                        with TemporaryDirectory(dir=root) as scratch:
                            world,pin,faces=world_for(q,name,Path(scratch),profile()['center_hz'],False)
                        if pin!=QUALITY:
                            raise ValueError('quality version')
                        scene=name
                    save_npz(tap,solve(world,x,t,faces))
                z=read(tap)
                if (z['source']!=t['sha256'] or z['quality']!=QUALITY or z['rotate']
                        or z['seed']!=SEED or z['rays']!=RAYS or z['support_sha']!=SUPPORT):
                    raise ValueError('stale trace')
                save_npz(packet_path,packet(x,z))
                info=audit(read(packet_path),t)
                seconds=round(time.monotonic()-start,3)
                write_json(check,dict(task=t['task'],source=t['sha256'],seconds=seconds,
                                      taps=digest(tap),packets=digest(packet_path),counts=info))
                print('ok',t['task'],seconds,info,flush=True)
                count+=1
                failed=0
            except Exception:
                traceback.print_exc()
                scene,world=None,None
                failed+=1
                if failed>=3:
                    raise
    print('finished',count,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('quality',type=Path)
    p.add_argument('--parts',type=int,default=1)
    p.add_argument('--part',type=int,default=0)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--stop',type=int,default=0,help='Unix time to stop at a task boundary')
    a=p.parse_args()
    if not 0<=a.part<a.parts or a.limit<0:
        p.error('invalid partition')
    m=manifest(a.root)
    generate(a.root,a.quality,order(m['tasks'],a.part,a.parts),a.limit,a.stop)


if __name__=='__main__':
    main()
