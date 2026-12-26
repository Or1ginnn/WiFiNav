"""Freeze per-AP 2 cm fields and geometric sample coordinates, without navigation labels.

Run from the project root with the quality, graph, wide-search and output folders.
The position/power assignments come exclusively from the pinned 944-task table.
"""
import argparse
from collections import defaultdict, Counter
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_joint_inputs import sample
from wifinav_wide_routes import checked_floor, digest, MASK

TASKS = '474a711565779cb3eae2a2a12501936fc809995cb6b532bab9bd53e4613aaac4'
# SHA256 over sorted "<floor> <field_sha>\n" entries in W's checked headers.
FIELDS = '8675be33536c87118cfe53e698c9e8a55030e315cab32ef6bdd169849876b2eb'
CENTER_HZ = 5_210_000_000
COORDS = 'Habitat XYZ metres, Y up, antenna heights included. GLB = (X,-Z,Y).'


def save(path, **arrays):
    with path.open('xb') as f:
        np.savez(f, **arrays)
    with np.load(path, allow_pickle=False) as z:
        if set(z.files) != set(arrays) or any(
                not np.array_equal(z[k], v) for k, v in arrays.items()):
            raise ValueError(f'failed replay: {path}')
    return digest(path)


def assignment(label, sites, menu):
    pairs = [pair.split('@') for pair in label.split('+')]
    ids = [sites.index(k) for k, _ in pairs]
    powers = [int(p) for _, p in pairs]
    code = tuple(v for pair in zip(ids, powers) for v in pair)
    if len(ids) == 1:
        code += (-1, 0)
    if code not in menu:
        raise ValueError(f'unknown assignment: {label}')
    return ids, powers


def coordinates(path, tree, valid, gains, powers, length):
    if not np.isfinite(path).all() or len(path) < 2:
        raise ValueError('invalid geometric path')
    leg = sample(path, 0)
    if not np.isclose(leg['step'].sum(), length, atol=1.e-6, rtol=0):
        raise ValueError('shortest path length mismatch')
    delta, grid = tree.query(leg['rx'][:, ::2])
    # Keep the original receiver index even when the nearest cell is flagged.
    trend = gains[:, grid].T + powers
    if not np.isfinite(trend).all():
        raise ValueError('missing per-AP coverage')
    return dict(**leg, grid=grid, grid_delta=delta, valid=valid[grid], trend=trend)


def export_floor(job):
    q, c, w, out, key, rows = job
    header, inp, tree, data, gains, valid, menu = checked_floor(
        argparse.Namespace(floor=key, quality=q, graph=c, out=w))
    if set(data[2]) != set(rows):
        raise ValueError(f'different task cohort for {key}')
    with np.load(w/'fine'/(key+'.npz'), allow_pickle=False) as z:
        if int(z['probes']) != 192 or str(z['choice_sha']) != digest(w/'choice'/(key+'.json')):
            raise ValueError('field configuration changed')
    assignments = {tid: assignment(label, header['sites'], menu)
                   for tid, (label, _) in rows.items()}
    active = sorted({i for ids, _ in assignments.values() for i in ids})
    sites = [header['sites'][i] for i in active]
    tx = np.array([inp['sites'][i] for i in sites]) + [0., 1.6, 0.]
    xyz = np.load(inp['grid'], allow_pickle=False) + [0., .6, 0.]
    field = gains[active]
    if not all(np.isfinite(a).all() for a in (tx, xyz, field)):
        raise ValueError('nonfinite active field')
    filename = f'fields/{key}.npz'
    pin = save(out/filename, floor=key, xyz=xyz, valid=valid, tx=tx, sites=sites,
               gains=field, center_hz=CENTER_HZ, probes=192, coords=COORDS,
               field_sha=header['field_sha'], grid_sha=inp['sha'], mask_sha=MASK,
               graph_sha=header['graph_sha'], source_sha=header['source'])
    info = dict(file=filename, sha256=pin, cells=len(valid), valid_cells=int(valid.sum()),
                field_sha=header['field_sha'], sites=sites, tx=tx.tolist())
    tasks = []
    for tid, (label, length) in rows.items():
        u, _, base = data[2][tid]
        path = np.vstack([data[0], u])[base]
        ids, powers = assignments[tid]
        slots = [active.index(i) for i in ids]
        task_sites = [sites[i] for i in slots]
        leg = coordinates(path, tree, valid, field[slots], powers, length)
        file = f'inputs/{key}_{tid}.npz'
        task = key+':'+tid
        sha = save(out/file, task=task, tx=tx[slots], sites=task_sites, powers=powers,
                   slots=slots, field_sha=pin, center_hz=CENTER_HZ, **leg)
        n = len(leg['grid'])
        tasks.append(dict(task=task, floor=key, assigned=label, file=file, sha256=sha,
                          slots=slots, sites=task_sites, powers=powers, tx=tx[slots].tolist(),
                          length_m=length, samples=n, links=n*len(slots),
                          valid_samples=int(leg['valid'].sum()),
                          max_grid_delta=float(leg['grid_delta'].max())))
    print(key, len(tasks), len(sites), flush=True)
    return key, info, tasks


def main(q, c, w, out, workers):
    source = w/'report/tasks.csv'
    if digest(source) != TASKS:
        raise ValueError('unrecognized assignment table')
    groups = defaultdict(dict)
    with source.open() as f:
        for row in csv.DictReader(f):
            key, tid = row['task'].split(':')
            if tid in groups[key]:
                raise ValueError('duplicate task')
            groups[key][tid] = row['assigned'], float(row['short_length'])
    out.mkdir(parents=True, exist_ok=True)
    if (out/'manifest.json').exists():
        raise FileExistsError(out/'manifest.json')
    for name in ('fields', 'inputs'):
        (out/name).mkdir()
    floors, tasks = {}, []
    jobs = [(q, c, w, out, key, rows) for key, rows in sorted(groups.items())]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for key, info, items in pool.map(export_floor, jobs):
            floors[key] = info
            tasks.extend(items)
    pins = ''.join(f"{key} {v['field_sha']}\n" for key, v in floors.items())
    if hashlib.sha256(pins.encode()).hexdigest() != FIELDS or len(tasks) != 944:
        raise ValueError('source fields or task count changed')
    total = dict(tasks=len(tasks), floors=len(floors),
                 scenes=len({k.split('.')[0] for k in floors}),
                 sites=sum(len(v['sites']) for v in floors.values()),
                 single=sum(len(t['sites']) == 1 for t in tasks),
                 dual=sum(len(t['sites']) == 2 for t in tasks),
                 powers=Counter(p for t in tasks for p in t['powers']),
                 cells=sum(v['cells'] for v in floors.values()),
                 valid_cells=sum(v['valid_cells'] for v in floors.values()),
                 samples=sum(t['samples'] for t in tasks),
                 links=sum(t['links'] for t in tasks),
                 valid_samples=sum(t['valid_samples'] for t in tasks),
                 valid_links=sum(t['valid_samples']*len(t['sites']) for t in tasks),
                 all_valid_tasks=sum(t['valid_samples'] == t['samples'] for t in tasks),
                 max_grid_delta=max(t['max_grid_delta'] for t in tasks))
    manifest = dict(schema='wifinav.stage1.v1', coords=COORDS, center_hz=CENTER_HZ,
                    grid_m=.02, tx_height_m=1.6, rx_height_m=.6, probes=192,
                    usage='Geometric shortest path, 3D arc midpoints <= 2 cm for sampling only.',
                    replay='trend_dBm = gains[slots][:,grid].T + powers_dBm. '
                           'Nearest XZ grid. valid=False marks geometry outside QA support.',
                    source=dict(quality=str(q), graph=str(c), wide=str(w), tasks_sha=TASKS,
                                fields_sha=FIELDS, mask_sha=MASK, script_sha=digest(__file__)),
                    total=total, floors=floors, tasks=tasks)
    with (out/'manifest.json').open('x') as f:
        json.dump(manifest, f, indent=2, allow_nan=False)
    print(json.dumps(total), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('q', 'c', 'w', 'out'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--workers', type=int, default=4)
    main(**vars(parser.parse_args()))
