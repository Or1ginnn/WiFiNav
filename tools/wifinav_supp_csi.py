"""Freeze, trace and independently replay the 56 training-scene tasks.

Run via wifinav_supp_run.sh. The original 944-task manifest is read-only.
Only the supplemental archive and its own workers use the new fingerprints.
"""
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import time

import numpy as np

import wifinav_stage1_batch as original
import wifinav_stage1_verify as verifier
from wifinav_scene_quality import checked, load, sha
from wifinav_screen_probes import approved_overlay
from wifinav_stage1_support import summarize


def for_supplement(module, pins):
    """Give the reused kernels their own module globals. Preserve all 944 pins."""
    spec = importlib.util.spec_from_file_location('supp_' + module.__name__, module.__file__)
    copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copy)
    copy.ASSETS = pins['manifest_sha']
    copy.SUPPORT = pins['support_sha']
    copy.QUALITY = pins['quality_sha']
    return copy


def cohort(old, new):
    for key in ('schema', 'center_hz', 'probes', 'grid_m', 'tx_height_m', 'rx_height_m'):
        if new[key] != old[key]:
            raise ValueError('different radio or sampling profile: ' + key)
    ids = [t['task'] for t in old['tasks'] + new['tasks']]
    if (len(old['tasks']) != 944 or len(new['tasks']) != 56 or len(set(ids)) != 1000
            or set(new['floors']) != {t['floor'] for t in new['tasks']}
            or len({Path(t['file']).stem for t in new['tasks']}) != 56):
        raise ValueError('expected 944 + 56 distinct tasks and output keys')
    scenes = {k.split('.')[0] for k in new['floors']}
    if scenes.intersection(k.split('.')[0] for k in old['floors']):
        raise ValueError('scene overlap with validation tasks')
    return sorted(scenes)


def check_lineage(root, old, m, pins):
    """Join both manifests back to the published split and pre-simulation AP plan."""
    split = load(root/'split_index.json')
    selection = load(checked(root/'selection.json', split['selection_sha']))
    val = checked(root/'val1000.jsonl', split['outputs']['val1000.jsonl'])
    with val.open() as stream:
        pairs = [(row['task'], row['source_split']) for row in map(json.loads, stream)]
    supplemental = [t['task'] for t in m['tasks']]
    expected = [(t['task'], 'val') for t in old['tasks']] + [(k, 'train') for k in supplemental]
    if (sorted(pairs) != sorted(expected) or sorted(supplemental) !=
            sorted(t['task'] for t in selection['tasks'] if t['source_split'] == 'train')):
        raise ValueError('published 1,000-task split disagrees with radio tasks')
    plan = load(root/'rssi-plan.json')
    assignments = load(checked(root/'assign.json', plan['assign_sha']))
    if (plan['reference_sha'] != original.ASSETS or plan['selection_sha'] != split['selection_sha']
            or plan['quality_sha'] != pins['quality_sha'] or plan['mask_sha'] != m['source']['mask_sha']
            or set(assignments) != set(supplemental)
            or any(t[k] != v for t in m['tasks'] for k, v in assignments[t['task']].items())):
        raise ValueError('RSSI plan or AP assignments disagree with CSI inputs')
    pins.update(split_sha=sha(root/'split_index.json'), rssi_plan_sha=sha(root/'rssi-plan.json'))


def check_floor(root, key, info, source, mask, allowed):
    if info['file'] != 'fields/' + key + '.npz':
        raise ValueError('unexpected field path')
    f = original.read(checked(root/'assets'/info['file'], info['sha256']))
    sites = info['sites']
    tx = np.array([source['sites'][i] for i in sites]) + [0., 1.6, 0.]
    grid = np.load(checked(Path(source['grid']), source['sha'])) + [0., .6, 0.]
    if (f['floor'] != key or f['center_hz'] != 5210000000 or f['probes'] != 192
            or len(set(sites)) != len(sites) or not set(sites).issubset(allowed)
            or not np.array_equal(f['sites'], sites) or not np.array_equal(tx, info['tx'])
            or not np.array_equal(f['tx'], tx) or not np.array_equal(f['xyz'], grid)
            or not np.array_equal(f['valid'], mask) or mask.dtype != bool
            or f['gains'].shape != (len(sites), len(grid)) or not np.isfinite(f['gains']).all()):
        raise ValueError('changed field, grid, support or APs: ' + key)
    return f


def check_task(root, t, field, field_sha, decision):
    key, tid = t['task'].split(':')
    n, m = t['samples'], len(t['sites'])
    if (key != t['floor'] or tid not in decision['kept'] or tid in decision['excluded']
            or t['file'] != f'inputs/{key}_{tid}.npz' or n <= 0 or m not in (1, 2)
            or t['links'] != n*m or len(set(t['sites'])) != m
            or len(t['powers']) != m or not set(t['powers']) <= {9, 15, 21}):
        raise ValueError('invalid task or AP assignment: ' + t['task'])
    x = original.load_x(root, t)
    slots, grid = x['slots'], x['grid']
    if (x['field_sha'] != field_sha or not np.array_equal(x['tx'], t['tx'])
            or not np.array_equal(slots, t['slots']) or (slots < 0).any() or (grid < 0).any()
            or not np.array_equal(field['sites'][slots], x['sites'])
            or not np.array_equal(field['tx'][slots], x['tx'])
            or not np.array_equal(field['valid'][grid], x['grid_valid'])
            or x['grid_valid'].sum() != t['valid_samples'] or not x['valid'].any()
            or not np.array_equal(field['gains'][slots][:, grid].T + x['powers'], x['trend'])
            or not np.isclose(x['step'].sum(), t['length_m'], rtol=0, atol=1.e-6)
            or x['step'].max() > .020000001):
        raise ValueError('field or geometry replay failed: ' + t['task'])
    delta = np.linalg.norm((x['rx'] - field['xyz'][grid])[:, ::2], axis=1)
    np.testing.assert_allclose(delta, x['grid_delta'], atol=1.e-10, rtol=0)
    return summarize(x['grid_valid'], x['support_valid'], x['step'], m)[0]


def inspect(root, base):
    """Derive the expected denominators before looking at the channel outputs."""
    old = load(checked(base/'assets/manifest.json', original.ASSETS))
    checked(original.CONFIG, original.RADIO)
    assets, q = root/'assets', root/'quality'
    m = load(assets/'manifest.json')
    scenes = cohort(old, m)
    mask = load(checked(q/'valid_cells.json', m['source']['mask_sha']))
    qa = load(checked(q/'quality.json', mask['quality_sha']))
    inputs = load(checked(q/'input.json', qa['input_sha']))
    pins = dict(schema='wifinav.supp56.csi.v1', base_manifest_sha=original.ASSETS,
                manifest_sha=sha(assets/'manifest.json'), support_sha=sha(root/'support.npz'),
                radio_sha=original.RADIO, quality_sha=mask['quality_sha'], scene_sha={},
                seed=original.SEED, rays=original.RAYS, batch=original.BATCH, tasks=len(m['tasks']))
    check_lineage(root, old, m, pins)
    for name in scenes:
        path = q/(name + '.json')
        files = load(path)['files']
        src, = [k for k in files if k.endswith('.basis.glb')]
        if '/train/' not in src or not src.endswith('/' + name + '.basis.glb'):
            raise ValueError('expected a training scene: ' + src)
        approved_overlay(q, dict(source_ref=src.removeprefix('data/scene_datasets/'),
                                 source_sha256=files))
        pins['scene_sha'][name] = sha(path)
    counts = Counter()
    with np.load(root/'support.npz') as exact, np.load(checked(q/'valid_cells.npz', mask['mask_sha'])) as grids:
        if sorted(exact.files) != sorted(t['task'] for t in m['tasks']):
            raise ValueError('support and task IDs differ')
        for key, info in m['floors'].items():
            decision = qa['decisions'][key]
            if inputs[key]['files'] != load(q/(key.split('.')[0] + '.json'))['files']:
                raise ValueError('scene and floor inputs differ')
            f = check_floor(root, key, info, inputs[key], grids[key], decision['usable_sites'])
            if f['source_sha'] != pins['rssi_plan_sha'] or f['mask_sha'] != m['source']['mask_sha']:
                raise ValueError('field source or mask mismatch')
            for t in m['tasks']:
                if t['floor'] == key:
                    counts.update(check_task(root, t, f, info['sha256'], decision))
    if any(m['total'][k] != v for k, v in [('tasks', 56), ('samples', counts['samples']),
                                          ('links', counts['links'])]):
        raise ValueError('manifest totals')
    report = load(root/'support.json')
    if (any(report[k] != pins[k] for k in ('manifest_sha', 'support_sha', 'tasks'))
            or report['grid_mask_sha'] != m['source']['mask_sha']
            or any(report['counts'][k] != v for k, v in counts.items())):
        raise ValueError('geometry denominators differ from support report')
    pins.update(counts=counts, support_report_sha=sha(root/'support.json'))
    return m, pins


def freeze(root, pins):
    archive = root/'csi_freeze.json'
    if not archive.exists():
        if any(any((root/key).glob('*')) for key in ('checks', 'packets', 'taps')):
            raise ValueError('refusing to freeze after channel generation')
        with archive.open('x') as out:
            json.dump(pins, out, allow_nan=False, indent=2, sort_keys=True)
    if load(archive) != pins:
        raise ValueError('frozen inputs changed')


def verify(root, m, pins, mode):
    b, v = for_supplement(original, pins), for_supplement(verifier, pins)
    rows, pending = verifier.inventory(root, m)
    counts, maxima, groups = Counter(), Counter(), Counter()
    errors, verified = [], []
    deviations = {'raw_dbm': [], 'aligned_dbm': []}
    start = time.monotonic()
    for t, key, c in rows:
        counts.update(c['counts'])
        groups['+'.join(map(str, sorted(t['powers'])))] += 1
        if mode == 'status':
            continue
        try:
            x = b.load_x(root, t)
            z, d = (b.read(checked(root/sub/(key + '.npz'), c[sub])) for sub in ('taps', 'packets'))
            if b.audit(d, t) != c['counts'] or not np.array_equal(d['single_path'], d['paths'] == 1):
                raise ValueError('changed counts or single-path flags')
            for k, value in v.reconstruct(x, z, d).items():
                maxima[k] = max(maxima[k], value)
            for k in deviations:
                deviations[k].append(np.abs(d[k] - d['trend'])[d['valid']])
            verified.append(c)
        except Exception as exc:
            errors.append(dict(task=t['task'], error=str(exc)[:400]))
    expected = pins['counts']
    complete = (len(verified) == len(rows) == 56 and not pending and not errors
                and counts['links'] == expected['links'] and not counts['unresolved']
                and counts['geometry_excluded'] == expected['either_missing_links']
                and counts['usable'] == expected['both_valid_links'])
    floors = {t['floor'] for t, _, _ in rows}
    summary = dict(tasks=len(rows), all_tasks=len(m['tasks']), verified=len(verified), pending=len(pending),
                   floors=len(floors), scenes=len({k.split('.')[0] for k in floors}), by_power=groups,
                   counts=counts, errors=errors, complete=complete, max_errors=maxima,
                   manifest_sha=pins['manifest_sha'], support_sha=pins['support_sha'],
                   quality_sha=pins['quality_sha'], freeze_sha=sha(root/'csi_freeze.json'),
                   check_seconds=round(time.monotonic() - start, 3))
    if mode != 'status':
        summary['trend_mae_db'] = {k: float(np.mean(np.concatenate(values)))
                                   for k, values in deviations.items() if sum(map(len, values))}
        dest = root/('final.json' if mode == 'final' else 'snapshot.json')
        b.write_json(dest, dict(summary=summary, remaining=pending, rows=verified))
    print(json.dumps(summary, allow_nan=False), flush=True)
    if errors or (mode == 'final' and not complete):
        raise SystemExit(1)
    return summary


def main(root, base, mode):
    m, pins = inspect(root, base)
    if mode == 'freeze':
        freeze(root, pins)
        print(json.dumps(pins, sort_keys=True))
        return
    if load(root/'csi_freeze.json') != pins:
        raise ValueError('frozen inputs changed')
    if mode == 'worker':
        if not os.environ.get('CUDA_VISIBLE_DEVICES', '').startswith('GPU-'):
            raise ValueError('use wifinav_supp_run.sh to acquire an idle GPU')
        b = for_supplement(original, pins)
        b.generate(root, root/'quality', b.order(m['tasks'], 0, 1), 0, 0)
    else:
        verify(root, m, pins, mode)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('base', type=Path)
    parser.add_argument('mode', choices=('freeze', 'worker', 'status', 'replay', 'final'))
    main(**vars(parser.parse_args()))
