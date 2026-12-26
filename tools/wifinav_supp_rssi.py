"""Freeze the 56 train assignments before evaluating any 2 cm signal.

Use the original 944-task power histogram only. A site is a transmitter
coordinate, and a slot indexes the corresponding per-site gain row. Heights
are already included in the Habitat XYZ arrays from wifinav_supp_geo.py.
"""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
from itertools import product
import multiprocessing
import os
from pathlib import Path
import time

import numpy as np

import wifinav_scene_sweep as sweep
from wifinav_physical_fields import BATCH, chunks, publish, surfaces
from wifinav_quality_mask import valid_cells
from wifinav_scene_quality import checked, load, save, sha
from wifinav_wide_fields import expand

REFERENCE = 'ac546fc59cee4c37fd573d233953c2aa199ac82370e29ca9732c58028097a6a3'
SEED = 20261226
HZ = 5_210_000_000
PROBES = 192
COORDS = 'Habitat XYZ metres, Y up, antenna heights included. GLB = (X,-Z,Y).'


def rank(*keys):
    return hashlib.sha256('|'.join(map(str, (SEED, *keys))).encode()).digest()


def quotas(reference):
    """Round single/dual and per-radio totals, then minimize power-pair L1 error."""
    hist = Counter(tuple(sorted(t['powers'])) for t in reference)
    if len(reference) != 944 or set(hist) != {
            (9,), (15,), (21,), (9, 9), (9, 15), (9, 21), (15, 15), (15, 21), (21, 21)}:
        raise ValueError('unexpected reference power bins')
    bins = sorted(hist, key=lambda k: (len(k), k))
    num = [56*hist[k] for k in bins]
    singles = round(sum(num[:3])/944)
    radios = 112-singles
    counts = Counter(p for t in reference for p in t['powers'])
    target = {p: round(radios*c/counts.total()) for p, c in counts.items()}
    candidates = []
    for x in product(*(range(n//944, (n+943)//944+1) for n in num)):
        if sum(x) != 56 or sum(x[:3]) != singles:
            continue
        if any(sum(k.count(p)*v for k, v in zip(bins, x)) != target[p] for p in target):
            continue
        candidates.append((sum(abs(v*944-n) for v, n in zip(x, num)), x))
    if not candidates:
        raise ValueError('no feasible integer rounding')
    return dict(zip(bins, min(candidates)[1]))


def groups(tasks, target):
    """Split floors into up to three balanced groups, retaining exact global quotas."""
    floors = defaultdict(list)
    for t in tasks:
        key, row = t['task'].split(':')
        if t['floor'] != key or not row.isdecimal() or t['task'] in floors[key]:
            raise ValueError('bad or duplicate task')
        floors[key].append(t['task'])
    if len(tasks) != sum(target.values()):
        raise ValueError('task count differs from quotas')
    keys = sorted(floors, key=lambda k: (-len(floors[k]), rank('floor', k)))
    bins = sorted(target, key=lambda k: rank('powers', k))

    # Hamilton rounding apportions single-radio tasks proportionally by floor.
    n = len(tasks)
    ns = sum(target[b] for b in bins if len(b) == 1)
    singles = {k: ns*len(floors[k])//n for k in keys}
    order = sorted(keys, key=lambda k: (-(ns*len(floors[k]) % n), rank('single', k)))
    for k in order[:ns-sum(singles.values())]:
        singles[k] += 1

    @lru_cache(None)
    def pack(i, remaining):
        if i == len(keys):
            return () if not any(remaining) else None
        key = keys[i]
        single = singles[key]
        dual = len(floors[key])-single
        one = [j for j, b in enumerate(bins) if len(b) == 1 and remaining[j] >= single]
        two = [j for j, b in enumerate(bins) if len(b) == 2 and remaining[j]]
        # Balance the two dual groups and prefer different power combinations.
        # A repeated combination would still use disjoint transmitter positions.
        pairs = sorted(product(two, repeat=2), key=lambda x: x[0] == x[1])
        for lo in range(dual//2, 0, -1):
            for a, b in pairs:
                for c in one:
                    counts = ((a, dual-lo), (b, lo), (c, single))
                    rem = list(remaining)
                    for j, count in counts:
                        rem[j] -= count
                    if min(rem) < 0:
                        continue
                    rest = pack(i+1, tuple(rem))
                    if rest is not None:
                        return (counts,)+rest
        return None

    if any(singles[k] < 1 or len(floors[k])-singles[k] < 2 for k in keys):
        raise ValueError('need one single and two dual groups per supplement floor')
    arrangement = pack(0, tuple(target[k] for k in bins))
    if arrangement is None:
        raise ValueError('cannot fit quotas within three layouts per floor')
    result = {}
    for key, layouts in zip(keys, arrangement):
        rows = sorted(floors[key], key=lambda t: rank('task', t))
        result[key] = []
        start = 0
        for j, count in layouts:
            result[key].append((rows[start:start+count], bins[j]))
            start += count
    return result


def layouts(key, grouped, candidates):
    """Take the anchor followed by the most spatially dispersed alternatives."""
    assignments = {}
    active = []
    for i, (rows, powers) in enumerate(grouped):
        slots = list(range(len(active), len(active)+len(powers)))
        sites = [candidates[j] for j in slots if j < len(candidates)]
        if len(sites) != len(slots):
            raise ValueError(f'not enough verified sites: {key}')
        active.extend(sites)
        if rank('order', key, i)[0] % 2:
            powers = powers[::-1]
        name = '+'.join(f'{site}@{p}' for site, p in zip(sites, powers))
        for task in rows:
            assignments[task] = dict(floor=key, assigned=name, sites=sites, slots=slots,
                                     powers=list(powers))
    return assignments, active


def geometry(root, key, record, allowed):
    path = root/'geo'/(key+'.npz')
    with np.load(path, allow_pickle=False) as z:
        xyz, valid, tx, sites = z['xyz'], z['valid'], z['tx'], z['sites'].tolist()
        anchor = str(z['anchor'])
    grid = checked(Path(record['grid']), record['sha'])
    if (not sites or len(sites) != len(set(sites)) or set(sites) != set(allowed)
            or anchor != record['anchor'] or anchor not in sites
            or xyz.shape != (record['n'], 3) or not np.isfinite(xyz).all()
            or tx.shape != (len(sites), 3) or not np.isfinite(tx).all()
            or valid.dtype != bool or not valid.any()
            or not np.array_equal(xyz, np.load(grid, allow_pickle=False)+[0., .6, 0.])
            or not np.array_equal(tx, np.array([record['sites'][s] for s in sites])+[0., 1.6, 0.])
            or not np.array_equal(valid, valid_cells(root/'quality', key, grid))):
        raise ValueError(f'coordinate, site or support mismatch: {key}')
    return expand(record, sites), dict(zip(sites, tx.tolist())), int(valid.sum())


def freeze(root, reference):
    if (sweep.PROBES, sweep.FREQ, BATCH) != (PROBES, HZ, 5120):
        raise ValueError('unexpected physical settings')
    q = root/'quality'
    quality = load(q/'quality.json')
    records = load(checked(q/'input.json', quality['input_sha']))
    selection = load(root/'selection.json')
    target = quotas(load(checked(reference, REFERENCE))['tasks'])
    grouped = groups(selection['tasks'], target)
    geo = load(root/'geo/manifest.json')
    if (set(grouped) != set(geo['floors']) or geo['partition'] != 'train'
            or geo['grid_m'] != .02 or geo['rx_height_m'] != .6 or geo['ap_height_m'] != 1.6
            or geo['source']['quality_sha'] != sha(q/'quality.json')):
        raise ValueError('wrong supplement geometry or receiver heights')
    assignments, floors = {}, {}
    for key, parts in sorted(grouped.items()):
        rec = records[key]
        checked(root/'geo'/(key+'.npz'), geo['floors'][key]['sha256'])
        ids = {task.split(':')[1] for rows, _ in parts for task in rows}
        if ids != set(quality['decisions'][key]['kept']) or ids != set(rec['paths']):
            raise ValueError(f'task cohort changed: {key}')
        allowed = quality['decisions'][key]['usable_sites']
        candidates, tx, usable = geometry(root, key, rec, allowed)
        by_task, sites = layouts(key, parts, candidates)
        for item in by_task.values():
            item['tx'] = [tx[k] for k in item['sites']]
        assignments.update(by_task)
        floors[key] = dict(candidates=candidates, sites=sites, tx=[tx[k] for k in sites],
                           cells=rec['n'], valid_cells=usable, grid_sha=rec['sha'],
                           geo_sha=sha(root/'geo'/(key+'.npz')), files=rec['files'])
    if Counter(tuple(sorted(t['powers'])) for t in assignments.values()) != target:
        raise ValueError('different assignment distribution')
    save(root/'assign.json', assignments)
    plan = dict(seed=SEED, reference_sha=REFERENCE, selection_sha=sha(root/'selection.json'),
                quality_sha=sha(q/'quality.json'), mask_sha=sha(q/'valid_cells.json'),
                assign_sha=sha(root/'assign.json'), script_sha=sha(Path(__file__)),
                center_hz=HZ, probes=PROBES, grid_m=.02, floors=floors,
                quotas={'+'.join(map(str, k)): n for k, n in target.items()})
    save(root/'rssi-plan.json', plan)
    return plan, assignments


@lru_cache(maxsize=1)
def context(root, key, plan_sha):
    plan = load(checked(root/'rssi-plan.json', plan_sha))
    row = plan['floors'][key]
    scene, labels, convert, pin, sources = surfaces(root/'quality', key.split('.')[0])
    if pin != plan['quality_sha'] or sources != row['files']:
        raise ValueError('scene revision changed')
    with np.load(checked(root/'geo'/(key+'.npz'), row['geo_sha']), allow_pickle=False) as z:
        return scene, labels, convert(row['tx'], 0.), convert(z['xyz'], 0.)


def block(job):
    root, key, plan_sha, slot, lo, hi = job
    surface, tags, tx, rx = context(root, key, plan_sha)
    values = sweep.gains(surface, tags, tx[slot], rx[lo:hi])
    if values.shape != (hi-lo,) or not np.isfinite(values).all():
        raise ValueError('invalid physical output')
    return slot, lo, hi, values


def replay(root, key, pin, gains):
    """Recompute an evenly spaced subset from crossing counts in one probe batch."""
    from wifinav_coverage import slab
    from wifinav_screen_probes import counts, disk
    surface, tags, tx, rx = context(root, key, pin)
    idx = np.unique(np.linspace(0, len(rx)-1, 32, dtype=int))
    sample = rx[idx]
    error = 0.
    for i, p in enumerate(tx):
        wave = 299792458./HZ
        crossings = counts(surface, tags, p, np.tile(sample, (PROBES, 1)), wave,
                           np.repeat(disk(PROBES), len(idx), axis=0))
        free = 20*np.log10(wave/(4*np.pi*np.linalg.norm(sample-p, axis=1)))
        ref = free-crossings.reshape(PROBES, len(idx), 3).mean(0)@slab(HZ, .12)
        np.testing.assert_allclose(ref, gains[i, idx], rtol=0., atol=1.e-8)
        error = max(error, float(abs(ref-gains[i, idx]).max()))
    return len(idx)*len(tx), error


def field(root, key, pin, metadata, mask_sha, pool):
    filename = f'fields/{key}.npz'
    path = root/'assets'/filename
    with np.load(checked(root/'geo'/(key+'.npz'), metadata['geo_sha']), allow_pickle=False) as z:
        xyz, valid = z['xyz'], z['valid']
    sites = metadata['sites']
    shape = (len(sites), len(valid))
    if path.exists():
        with np.load(path, allow_pickle=False) as previous:
            gains = previous['gains']
    else:
        gains = np.full(shape, np.nan)
        jobs = [(root, key, pin, i, lo, hi) for i in range(len(sites))
                for lo, hi in chunks(len(valid))]
        for i, lo, hi, values in pool.imap_unordered(block, jobs):
            gains[i, lo:hi] = values
    if gains.shape != shape or gains.dtype != np.float64 or not np.isfinite(gains).all():
        raise ValueError(f'missing gains for {key}')
    sample_count, error = replay(root, key, pin, gains)
    gain_sha = hashlib.sha256(gains.astype('<f8', copy=False).tobytes()).hexdigest()
    # graph_sha binds the supplement geometry bundle, which contains the 2 cm
    # sample coordinates. No radio-dependent navigation graph is consulted.
    data = dict(floor=key, xyz=xyz, valid=valid, tx=metadata['tx'], sites=sites,
                gains=gains, center_hz=HZ, probes=PROBES, coords=COORDS, field_sha=gain_sha,
                grid_sha=metadata['grid_sha'], mask_sha=mask_sha, graph_sha=metadata['geo_sha'],
                source_sha=pin)
    if not path.exists():
        publish(path, **data)
    with np.load(path, allow_pickle=False) as z:
        if set(z.files) != set(data) or any(not np.array_equal(z[k], v) for k, v in data.items()):
            raise ValueError(f'failed replay: {key}')
    return dict(file=filename, sha256=sha(path), cells=len(valid), valid_cells=int(valid.sum()),
                field_sha=gain_sha, sites=sites, tx=metadata['tx'], replay_links=sample_count,
                max_replay_error_db=error)


def main(root, reference, workers):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or workers < 1:
        raise ValueError('CPU only: set CUDA_VISIBLE_DEVICES to the empty string')
    start = time.monotonic()
    plan, tasks = freeze(root, reference)
    pin = sha(root/'rssi-plan.json')
    (root/'assets/fields').mkdir(exist_ok=True, parents=True)
    print('frozen', pin, plan['quotas'], flush=True)
    floors = {}
    with multiprocessing.get_context('spawn').Pool(workers) as pool:
        for key, row in plan['floors'].items():
            info = field(root, key, pin, row, plan['mask_sha'], pool)
            floors[key] = info
            print('verified', key, len(info['sites']), info['cells'], info['max_replay_error_db'],
                  round(time.monotonic()-start, 1), flush=True)
    checked(root/'rssi-plan.json', pin)
    checked(root/'assign.json', plan['assign_sha'])
    checked(root/'selection.json', plan['selection_sha'])
    total = dict(tasks=len(tasks), floors=len(floors),
                 single=sum(len(t['sites']) == 1 for t in tasks.values()),
                 dual=sum(len(t['sites']) == 2 for t in tasks.values()),
                 powers=Counter(p for t in tasks.values() for p in t['powers']),
                 sites=sum(len(f['sites']) for f in floors.values()),
                 candidates=sum(len(f['candidates']) for f in plan['floors'].values()),
                 cells=sum(f['cells'] for f in floors.values()),
                 valid_cells=sum(f['valid_cells'] for f in floors.values()),
                 gains=sum(f['cells']*len(f['sites']) for f in floors.values()),
                 replay_links=sum(f['replay_links'] for f in floors.values()),
                 max_replay_error_db=max(f['max_replay_error_db'] for f in floors.values()))
    save(root/'rssi.json', dict(plan_sha=pin, assign_sha=plan['assign_sha'], total=total,
                                floors=floors))
    print(total, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('reference', type=Path, help='Original 944-task assets/manifest.json')
    parser.add_argument('--workers', type=int, default=12)
    main(**vars(parser.parse_args()))
