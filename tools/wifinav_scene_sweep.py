"""Geometry-selected AP and effective-power sweeps on fixed shortest walks."""
import argparse
from collections import defaultdict
from itertools import product
from pathlib import Path

import numpy as np

from wifinav_scene_quality import checked, load, path_samples, save, sha
from wifinav_screen_probes import add_walls, approved_overlay, counts, disk
from wifinav_coverage import slab
from wifinav_spatial import peak

FREQ = 5210000000
SETTINGS = (9,15,21)
PROBES = 192


def locations(record, allowed):
    """Keep the original AP, then cover space without reading RSSI or routes."""
    xyz = {i:np.array(record['sites'][i])[::2] for i in allowed}
    if len(xyz) < 3 or record['anchor'] not in xyz:
        raise ValueError('insufficient verified sites for a balanced trial')
    chosen = [record['anchor']]
    while len(chosen) < 3:
        def key(i):
            return min(np.linalg.norm(xyz[i]-xyz[j]) for j in chosen), -int(i)
        chosen.append(max(xyz.keys()-set(chosen), key=key))
    return chosen


def gains(surface, tags, tx, rx):
    offsets = disk(PROBES)
    free = -20*np.log10(4*np.pi*np.linalg.norm(rx-tx,axis=1)*FREQ/299792458.)
    total = np.zeros((len(rx),3), np.int32)
    for start in range(0, PROBES, 12):
        batch = offsets[start:start+12]
        result = counts(surface,tags,tx,np.tile(rx,(len(batch),1)),299792458./FREQ,
                        np.repeat(batch,len(rx),axis=0))
        total += result.reshape(len(batch),len(rx),3).sum(0,dtype=np.int32)
    return free-(total/PROBES)@slab(FREQ)


def simulate(out, name):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from run_objectnav_ap_radio import habitat_to_glb, semantic_geometry
    quality = load(out/'quality.json')
    checked(out/'input.json', quality['input_sha'])
    if name in quality['blocked_scenes']:
        print('excluded', name)
        return
    record = load(out/(name+'.json'))
    inputs = load(out/'input.json')
    files = record['files']
    paths = {k:checked(Path(k), v) for k,v in files.items()}
    source = next(k for k in paths if k.endswith('.basis.glb'))
    patch, pin = approved_overlay(out, dict(source_ref=source.removeprefix('data/scene_datasets/'),
                                            source_sha256=files))
    stem = source.removesuffix('.basis.glb')
    raw, labels, _ = semantic_geometry(paths[stem+'.semantic.glb'], paths[stem+'.semantic.txt'])
    surface, tags = add_walls(raw, labels, patch)
    dest = out/'sweep'
    dest.mkdir(exist_ok=True)
    for k in record['floors']:
        r = inputs[k]
        allowed = quality['decisions'][k]
        sites = locations(r, allowed['usable_sites'])
        tx = habitat_to_glb([r['sites'][i] for i in sites], 1.6)
        y = np.load(checked(Path(r['grid']),r['sha']), mmap_mode='r')[0,1]
        ids = sorted(allowed['kept'],key=int)
        if not ids:
            continue
        walks = [path_samples(r['paths'][i], y)[0] for i in ids]
        rx = np.concatenate([(p[1:]+p[:-1])*.5 for p in walks])+[0.,0.,.6]
        x = np.stack([gains(surface,tags,t,rx) for t in tx])
        delta = np.zeros_like(x)
        if len(patch):
            delta = x-np.stack([gains(raw,labels,t,rx) for t in tx])
        if not np.isfinite(x).all() or not np.isfinite(delta).all():
            raise ValueError(k)
        with (dest/(k+'.npz')).open('xb') as handle:
            np.savez_compressed(handle, ids=ids, sites=sites, gains=x, delta=delta, quality_sha=pin,
                                offsets=disk(PROBES), freq=FREQ)
        print(k,sites,x.shape,abs(delta).max(),flush=True)


def evaluate(g, lengths, points):
    rows = np.array(list(product([0,*SETTINGS], repeat=3))[1:])
    # 0 means off. At the first midpoint choose the strongest, then switch at 3 dB.
    rss = np.where(rows[:,:,None]>0, g[None,:,:]+rows[:,:,None], -np.inf)
    best = rss.argmax(axis=1)
    idx = np.arange(len(rows))
    active = best[:,0]
    serving = np.empty_like(best)
    for i in range(g.shape[1]):
        candidate = best[:,i]
        diff = rss[idx,candidate,i]-rss[idx,active,i]
        active = np.where(diff>=3., candidate, active)
        serving[:,i] = active
    values = rss[idx[:,None],serving,np.arange(g.shape[1])]
    return [(''.join(f'{j:02}' for j in row), peak(points, v < -75., lengths),
             float(lengths[v < -75.].sum()), int(np.count_nonzero(np.diff(a))))
            for row,v,a in zip(rows,values,serving)]


def summarize(out):
    pin = sha(out/'quality.json')
    quality = load(out/'quality.json')
    inp = load(checked(out/'input.json',quality['input_sha']))
    runs = defaultdict(lambda: dict(n=0,over2=0,weak_m=0.,handoffs=0))
    summary = dict(floors=0, routes=0, samples=0, peak_change_db=0., changed_gt_01db=0,
                   quality_sha=pin, sites={}, layouts=runs, freq=FREQ, probes=PROBES)
    for k, allow in quality['decisions'].items():
        if not allow['kept']:
            continue
        with np.load(out/'sweep'/(k+'.npz'),allow_pickle=False) as z:
            if (str(z['quality_sha']) != pin or z['freq'] != FREQ or not np.array_equal(z['offsets'],disk(PROBES))
                    or z['ids'].tolist() != sorted(allow['kept'],key=int)
                    or z['sites'].tolist() != locations(inp[k], allow['usable_sites'])):
                raise ValueError(k)
            summary['floors'] += 1
            summary['sites'][k] = z['sites'].tolist()
            g = z['gains']
            delta = abs(z['delta'])
            summary['samples'] += g.size
            summary['changed_gt_01db'] += int((delta > .01).sum())
            summary['peak_change_db'] = max(summary['peak_change_db'], float(delta.max()))
            offset = 0
            for j in z['ids'].tolist():
                points,d = path_samples(inp[k]['paths'][j],0.)
                n = len(d)-1
                summary['routes'] += 1
                for layout,longest,weak,hops in evaluate(g[:,offset:offset+n],np.diff(d),points[:,:2]):
                    r = runs[layout]
                    r['n'] += 1
                    r['over2'] += int(longest>2+1.e-9)
                    r['weak_m'] += weak
                    r['handoffs'] += hops
                offset += n
            if g.shape != (3,offset):
                raise ValueError(k)
    if len(runs) != 63 or any(v['n'] != quality['totals']['kept'] for v in runs.values()):
        raise ValueError('incomplete layouts')
    save(out/'sweep.json', summary)
    print(summary['floors'],summary['routes'],summary['samples'],summary['peak_change_db'])


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--scene')
    a = p.parse_args()
    if a.scene:
        simulate(a.out, a.scene)
    else:
        summarize(a.out)
