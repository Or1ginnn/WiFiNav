"""UVic audit for measured within-stop variation and the effects of RSSI errors.

The nominal-power cases assume an extruded floor plan, fixed wall loss and
antenna heights. AP coordinates are survey proxies in every model. The walk
readings are exclusively for scoring, including the repeatability diagnostics.
"""

import argparse
from collections import Counter
import csv
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path

import numpy as np
import shapely

from wifinav_5g_corner_validation import (
    CORE, WEAK, five_columns, load_data, pair_routes, pair_summary, ranking,
    route_profiles, summarise_routes,
)
from wifinav_5g_shared_ap_check import references
from wifinav_5g_spatial_transfer import METHODS, fit_except, isolate, predict
from wifinav_coverage import slab
from wifinav_field_validation import score
from wifinav_nexus5_rss_validation import med_no_sentinel
from wifinav_screen_probes import disk, links

FREQ = 5.21e9
POWER = (9, 15, 21)
SIGNAL = 'shared_six_local'
FROZEN = tuple(f'fixed_{p}' for p in POWER)
LABELS = ('measured', *METHODS, *FROZEN, 'fixed_six', 'survey_only', 'survey_corner',
          'survey_fixed', 'first_half', 'last_half')


def wall_hits(start, end, walls, travelled, previous, merge=.20):
    """Intersect 3D probes with vertical wall planes clipped to the given edges."""
    delta = end - start
    length = np.linalg.norm(delta, axis=1)
    hits = []
    for a, b in walls:
        u = b - a
        cross = lambda x, y: x[..., 0] * y[..., 1] - x[..., 1] * y[..., 0]
        den = cross(delta, u)
        active = abs(den) > 1.e-12
        divisor = np.where(active, den, 1.)
        rel = a - start[:, :2]
        t = cross(rel, u) / divisor
        along = cross(rel, delta) / divisor
        valid = active & (t >= 0) & (t < 1) & (along >= 0) & (along <= 1)
        d = travelled + t * length
        hits.append(np.where(valid & (d > .0001), d, np.inf))
    count = np.zeros(len(start), dtype=int)
    for d in np.sort(hits, axis=0):
        finite = np.isfinite(d)
        count += finite & (d > previous + merge)
        previous[finite] = d[finite]
    travelled += length
    return count


def fixed_gain(src, xy, obstacle=CORE):
    """Use the frozen 192-probe model on vertical walls of the UVic core."""
    src = np.r_[src, 1.6]
    rx = np.column_stack((xy, np.full(len(xy), .6)))
    coords = np.array(obstacle.exterior.coords)
    walls = list(zip(coords, coords[1:]))
    points = np.repeat(rx, 192, axis=0)
    path = iter(links(src, points, 299792458. / FREQ, np.tile(disk(192), (len(xy), 1))))
    start = next(path)
    total = np.zeros(len(points))
    previous = np.full(len(points), -np.inf)
    travelled = np.zeros(len(points))
    for end in path:
        total += wall_hits(start, end, walls, travelled, previous)
        start = end
    free = -20 * np.log10(4 * np.pi * np.linalg.norm(rx - src, axis=1) * FREQ / 299792458.)
    return free - slab(FREQ, .12)[0] * total.reshape(-1, 192).mean(axis=1)


def spatial(xy, positions, residual):
    """Previous Nexus5 kernel, used only on independent reference data."""
    d = np.linalg.norm(xy[:, None, :] - positions[None, :, :], axis=2)
    w = np.exp(-.5 * np.square(d / .65)) * (d <= 1.5)
    fallback = residual[d.argmin(axis=1)].copy()
    return np.divide(w @ residual, w.sum(axis=1), out=fallback, where=w.sum(axis=1) > 0)


def forecast(xy, record, fits):
    source, design, rss, anchors, positions = record
    gain = fixed_gain(source, xy)
    ref_gain = fixed_gain(source, positions)
    intercept = np.median(rss[anchors] - ref_gain[anchors])
    fitted = predict(xy, record, fits)
    level = np.median(rss[anchors] - design[anchors, 1:] @ fits[5])
    residual = rss - (level + design[:, 1:] @ fits[5])
    return np.vstack([fitted, *[gain + p for p in POWER], gain + intercept,
                      spatial(xy, positions, rss),
                      fitted[METHODS.index('shared_six')] + spatial(xy, positions, residual),
                      gain + spatial(xy, positions, rss - ref_gain)])


def stops(root, name, aps, xy, expected):
    device, walk = name.split('_')
    folder = root / f'{device}_Data'
    if device == 'Nexus5':
        with (folder / 'Database_Nexus5_11APs.csv').open(newline='') as file:
            header = next(csv.reader(file))
        source = folder / 'RoundTest_Sep10.csv'
    else:
        source = folder / f'{walk}_Full_Original.csv'
    with source.open(newline='') as file:
        reader = csv.reader(file)
        if device != 'Nexus5':
            header = next(reader)
            next(reader)
        ids = [header.index(ap) for ap in aps]
        if set(ids) != set(five_columns(header)):
            raise ValueError('radio mismatch')
        positions, scans = [], []
        for p, rows in groupby(reader, key=lambda row: tuple(map(float, row[:2]))):
            positions.append(p)
            scans.append(np.array([[float(r[j]) for j in ids] for r in rows]))
    np.testing.assert_array_equal(xy, positions)
    np.testing.assert_array_equal(expected, [med_no_sentinel(s) for s in scans])
    return scans


def halves(scans):
    first, last = [], []
    for s in scans:
        if len(s) < 2:
            raise ValueError('need two observations')
        mid = len(s) // 2
        first.append(med_no_sentinel(s[:mid]))
        last.append(med_no_sentinel(s[mid:]))
    return np.array([first, last])


def describe(y, p):
    keep = np.isfinite(y) & np.isfinite(p)
    y, p = y[keep], p[keep]
    stats = score(y, p)
    stats['median_abs'] = float(np.median(abs(p - y)))
    stats['within3'] = float((abs(p - y) <= 3.).mean())
    stats['within10'] = float((abs(p - y) <= 10.).mean())
    stats['rmse'] = float(np.sqrt(np.mean((p - y)**2)))
    for label, mask in (('near', abs(y - WEAK) <= 5.), ('far', abs(y - WEAK) > 5.)):
        stats[label] = dict(n=int(mask.sum()), flips=int(np.sum((p[mask] < WEAK) != (y[mask] < WEAK))))
    return stats


def assess(pairs):
    out = []
    for r in pairs:
        a, b = r['shortest'], r['alternative']
        result = {key: ranking(a[key], b[key]) for key in LABELS}
        out.append(dict(ap=r['ap'], start=r['start_sample'], goal=r['goal_sample'], result=result,
                        longest={key: [a[key]['longest_m'], b[key]['longest_m']] for key in LABELS}))
    return out


def run(root, dest, radius=.25):
    names, paths = load_data(root, root / 'Nexus4_Data/UpdatedDatabase_24Jan2018_Full.xlsx')
    isolated, counts = isolate(paths, radius)
    survey = references(isolated)
    folds = [fit_except(survey, target) for target in range(len(names))]
    tracks, profile, routes, pairs, per_scan, samples = [], [], [], [], [], Counter()
    for name, (_, xy, actual) in paths.items():
        scans = stops(root, name, names, xy, actual)
        samples.update(map(len, scans))
        keep = ~shapely.contains_xy(CORE, *xy.T)
        values = np.full((len(LABELS), *actual.shape), np.nan)
        for j, record in enumerate(survey[name.split('_')[0]]):
            values[1:-2, keep, j] = forecast(xy[keep], record, folds[j])
        values[0, keep] = actual[keep]
        values[-2:] = halves(scans)
        values[:, ~np.isfinite(values[0])] = np.nan
        tracks.append(values)
        if name == 'Nexus5_loop':
            pairs = pair_routes(xy, values, names, LABELS)
        for j, ap in enumerate(names):
            data = route_profiles(xy, values[:, :, j])
            routes.append(dict(route=name, ap=ap, **dict(zip(LABELS, data))))
            for i, (pt, readings, estimates) in enumerate(zip(xy, scans, values[:, :, j].T)):
                profile.append([name, ap, i, *pt, *estimates])
                # Predict individual readings in the second half from only the first.
                tail = readings[len(readings)//2:, j]
                if np.isfinite(estimates[-2]):
                    per_scan.extend((v, estimates[-2], estimates[LABELS.index(SIGNAL)])
                                    for v in tail if v != -100 and np.isfinite(v))
    values = np.concatenate(tracks, axis=1)
    if not np.isfinite(values[1:-2, np.isfinite(values[0])]).all():
        raise ValueError('incomplete prediction')
    y = values[0]
    levels = np.asarray(per_scan).T
    both = np.isfinite(values[-2]) & np.isfinite(values[-1])
    paired = assess(pairs)
    results = dict(
        input_hashes={str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
                      for p in sorted(root.glob('*/*')) if p.suffix in ('.csv', '.xlsx')},
        survey=counts, exclude_m=radius, scans_per_stop=dict(samples), measured_n=int(np.isfinite(y).sum()),
        eligible_by_device={k:[len(record[2]) for record in entries] for k, entries in survey.items()},
        missing=int((~np.isfinite(y)).sum()),
        split_half=describe(values[-1], values[-2]),
        model_on_second_half=describe(values[-1, both], values[LABELS.index(SIGNAL), both]),
        first_half_on_later_scans=describe(levels[0], levels[1]),
        model_on_later_scans=describe(levels[0], levels[2]),
        methods={label: dict(points=describe(y, values[i]), routes=summarise_routes(routes, label),
                             pairs=pair_summary(pairs, label)) for i, label in enumerate(LABELS[1:-2], 1)},
        choice_counts={label: dict(Counter(row['result'][label] for row in paired)) for label in LABELS},
        choice_errors=[r for r in paired if r['result']['measured'] != 'undecidable'
                       and r['result']['measured'] != r['result'][SIGNAL]],
        detours=[r for r in paired if r['result']['measured'] == 'alternative'],
        by_ap={ap: describe(y[:, j], values[LABELS.index(SIGNAL), :, j]) for j, ap in enumerate(names)})
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / 'profile.csv').open('w', newline='') as output:
        table = csv.writer(output)
        table.writerow(['route', 'ap', 'sample', 'x', 'y', *LABELS])
        table.writerows(profile)
    for file, records in [('routes', routes), ('pairs', paired), ('summary', results)]:
        (dest / (file + '.json')).write_text(json.dumps(records, allow_nan=False, indent=2) + '\n')
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--radius', type=float, default=.25)
    args = parser.parse_args()
    summary = run(args.source, args.output, args.radius)
    print(summary['methods'][SIGNAL])
