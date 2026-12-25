"""Replay measured UVic robot routes with and without geometric turn loss."""

import argparse
from collections import defaultdict
import csv
from itertools import combinations
import json
from pathlib import Path

import numpy as np
from openpyxl import load_workbook
import shapely

from wifinav_corner_loss import corner_features
from wifinav_field_validation import features, regression, score
from wifinav_nexus5_rss_validation import med_no_sentinel


BASE = "partial"
TURN = "partial_corner"
LABELS = ("measured", BASE, TURN)
MAX_GAP = .75
WEAK = -75.
LONG = 2.
# Simplification of the large central block in Hoang et al., Fig. 1a.
# Registered to the reference-position scatter in the released floor map.
CORE = shapely.Polygon([(6.15, -11.1), (19.6, -11.1), (19.6, 2.7),
                       (10.8, 2.7), (10.8, .25), (6.15, .25)])


def five_columns(header):
    return [index for index, value in enumerate(header) if "5g" in str(value).lower()]


def group_readings(rows, columns, chronological=False):
    groups = defaultdict(list)
    previous = None
    index = -1
    for row in rows:
        if row[0] is None:
            continue
        xy = tuple(float(v) for v in row[:2])
        if xy != previous:
            index += 1
        previous = xy
        key = (index, xy) if chronological else (0, xy)
        groups[key].append([float(row[j]) for j in columns])
    xy = np.array([key[1] for key in groups])
    values = np.array([med_no_sentinel(np.asarray(scans)) for scans in groups.values()])
    return xy, values


def load_data(root, nexus4_reference):
    workbook = load_workbook(nexus4_reference, read_only=True, data_only=True)
    rows = iter(workbook.worksheets[0].values)
    header, macs = next(rows), next(rows)
    cols = five_columns(header)
    ref4 = group_readings(rows, cols)
    workbook.close()
    paths = {}
    for i in range(1, 5):
        folder = root / "Nexus4_Data"
        with (folder / f"Test{i}_Full_Original.csv").open(newline="") as stream:
            rows = csv.reader(stream)
            names, interfaces = next(rows), next(rows)
            ids = five_columns(names)
            if [interfaces[c] for c in ids] != [macs[c] for c in cols]:
                raise ValueError("Nexus4 AP identity mismatch")
            paths[f"Nexus4_Test{i}"] = (ref4, *group_readings(rows, ids, True))
    folder = root / "Nexus5_Data"
    with (folder / "Database_Nexus5_11APs.csv").open(newline="") as stream:
        rows = csv.reader(stream)
        header5, macs5 = next(rows), next(rows)
        cols5 = [macs5.index(macs[c]) for c in cols]
        if set(cols5) != set(five_columns(header5)):
            raise ValueError("Nexus5 AP frequency labels mismatch")
        ref5 = group_readings(rows, cols5)
    with (folder / "RoundTest_Sep10.csv").open(newline="") as stream:
        paths["Nexus5_loop"] = (ref5, *group_readings(csv.reader(stream), cols5, True))
    return [header[c] for c in cols], paths


def source_proxy(xy, values):
    # Maximise the median of the five closest reference readings. Using a
    # sampled coordinate keeps the proxy outside the solid interior.
    distance = np.linalg.norm(xy[:, None] - xy[None, :], axis=2)
    nearby = np.argsort(distance, axis=1, kind="stable")[:, :5]
    return xy[np.argmax(np.median(values[nearby], axis=1))]


def link_design(source, xy, obstacle):
    wall = [[(tuple(a), tuple(b))] for a, b in zip(obstacle.exterior.coords,
                                                 list(obstacle.exterior.coords)[1:])]
    # Use the same source proxy and wall model for both ablations.
    distance = np.linalg.norm(xy - source, axis=1)
    design = np.ones((len(xy), 3))
    design[:, 1] = -10. * np.log10(np.maximum(distance, .5))
    nonzero = distance > 1.e-9
    design[:, 2] = 0.
    design[nonzero, 2] = features(source, xy[nonzero], wall, 5.2e9)[:, 3]
    return np.column_stack((design, -corner_features(source, xy, obstacle)))


def fit_reference(ref, obstacle):
    xy, labels = ref
    inside = shapely.contains_xy(obstacle, *xy.T)
    fits = []
    for values in labels.T:
        use = np.isfinite(values) & ~inside
        ap = source_proxy(xy[use], values[use])
        x = link_design(ap, xy[use], obstacle)
        fits.append((ap, regression(x[:, :3], values[use]), regression(x, values[use])))
    return fits


def forecasts(xy, y, fits, obstacle):
    keep = ~shapely.contains_xy(obstacle, *xy.T)
    q = [y.copy(), np.full(y.shape, np.nan), np.full(y.shape, np.nan)]
    for j, (source, coefficients, turn_coefficients) in enumerate(fits):
        x = link_design(source, xy[keep], obstacle)
        q[1][keep, j] = x[:, :3] @ coefficients
        q[2][keep, j] = x @ turn_coefficients
    known = np.isfinite(q[0]) & keep[:, None]
    return np.where(known[None, :, :], np.array(q), np.nan)


def intervals(edges, arc):
    boundaries = np.flatnonzero(np.diff(np.r_[False, edges, False]))
    return [(float(arc[a]), float(arc[b])) for a, b in boundaries.reshape(-1, 2)]


def profile(series, arc, valid_gap):
    length = np.diff(arc)
    known = valid_gap & np.isfinite(series[:-1]) & np.isfinite(series[1:])
    weak = known & (series[:-1] < WEAK) & (series[1:] < WEAK)
    runs = intervals(weak, arc)
    span = max((hi - lo for lo, hi in runs), default=0.)
    possible = max((hi - lo for lo, hi in intervals(weak | ~known, arc)), default=0.)
    total = length[known].sum()
    mean = np.dot(length[known], (series[:-1][known] + series[1:][known]) / 2.) / total if total else None
    return dict(longest_m=span, possible_longest_m=possible,
                weak_total_m=float(length[weak].sum()), weak_segments_m=runs,
                supported_m=float(total), mean_dbm=None if mean is None else float(mean))


def long_iou(reference, forecast):
    true = [s for s in reference if s[1]-s[0] > LONG]
    estimated = [s for s in forecast if s[1]-s[0] > LONG]
    overlaps = []
    for i, (a, b) in enumerate(true):
        for j, (c, d) in enumerate(estimated):
            inter = max(0., min(b, d) - max(a, c))
            result = inter / (b-a + d-c - inter)
            if result >= .5:
                overlaps.append((result, i, j))
    used_true, used_pred = set(), set()
    for _, i, j in sorted(overlaps, reverse=True):
        if i not in used_true and j not in used_pred:
            used_true.add(i)
            used_pred.add(j)
    return len(true), len(estimated), len(used_true)


def route_profiles(xy, values, continuous=True):
    gap = np.linalg.norm(np.diff(xy, axis=0), axis=1)
    arc = np.r_[0., np.cumsum(gap)]
    return [profile(series, arc, (gap <= MAX_GAP) & continuous) for series in values]


def pair_routes(xy, values, names, labels=LABELS):
    """Select eight near-equidistant anchors using geometry before scoring."""
    closure = float(np.linalg.norm(xy[0] - xy[-1]))
    if closure > .5:
        raise ValueError("loop has different start and finish locations")
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    locations = np.linspace(0., arc[-1] + closure, 8, endpoint=False)
    anchors = np.abs(locations[:, None] - arc).argmin(axis=1)
    rows = []
    for i, j in combinations(anchors, 2):
        slices = [np.arange(i, j + 1), np.r_[np.arange(i, -1, -1), np.arange(len(xy) - 1, j - 1, -1)]]
        lengths = [float(np.linalg.norm(np.diff(xy[ids], axis=0), axis=1).sum()) for ids in slices]
        if lengths[1] < lengths[0]:
            slices.reverse()
            lengths.reverse()
        if lengths[0] < 5. or lengths[1] - lengths[0] < 1.:
            continue
        for radio, name in enumerate(names):
            short, long = [route_profiles(xy[ids], values[:, ids, radio], abs(np.diff(ids)) == 1)
                           for ids in slices]
            if short[0]["supported_m"] < .8 * lengths[0] or long[0]["supported_m"] < .8 * lengths[1]:
                continue
            rows.append(dict(start_sample=int(i), goal_sample=int(j), ap=name,
                             start_xy=xy[i].tolist(), goal_xy=xy[j].tolist(), gap_m=closure,
                             short_m=lengths[0], detour_m=lengths[1],
                             shortest=dict(zip(labels, short)), alternative=dict(zip(labels, long))))
    return rows


def ranking(shortest, alternative):
    # Protocol: take the shortest admissible route. If both fail, report
    # this outcome rather than designating an infeasible communication optimum.
    if shortest["possible_longest_m"] <= LONG:
        return "shortest"
    if shortest["longest_m"] <= LONG:
        return "undecidable"
    if alternative["possible_longest_m"] <= LONG:
        return "alternative"
    return "both_fail" if alternative["longest_m"] > LONG else "undecidable"


def summarise_routes(routes, label):
    a, b = (np.array([row[k]["longest_m"] for row in routes]) for k in ("measured", label))
    positive, predicted = a > LONG, b > LONG
    segments = np.array([long_iou(row["measured"]["weak_segments_m"], row[label]["weak_segments_m"])
                         for row in routes])
    return dict(routes=len(routes), longest_mae_m=float(abs(a-b).mean()), positive=int(positive.sum()),
                hit=int((positive & predicted).sum()), missed=int((positive & ~predicted).sum()),
                false_alarm=int((~positive & predicted).sum()),
                segment_true=int(segments[:, 0].sum()), segment_pred=int(segments[:, 1].sum()),
                segment_match_iou50=int(segments[:, 2].sum()))


def pair_summary(pairs, label):
    shortest, alternative = ("shortest", "alternative")
    metrics = {}
    for key in ("mean_dbm", "longest_m", "weak_total_m"):
        a, b = (np.array([r[alternative][m][key]-r[shortest][m][key] for r in pairs])
                for m in ("measured", label))
        separated = abs(a) >= (3. if key == "mean_dbm" else 1.)
        metrics[key] = dict(delta_mae=float(abs(a-b).mean()), ordered=int(sum((a*b > 0.) & separated)),
                            distinct=int(separated.sum()))
    a, b = ([ranking(row[shortest][k], row[alternative][k]) for row in pairs] for k in ("measured", label))
    metrics["selection"] = dict(agreed=sum(x == y and x != "undecidable" for x, y in zip(a, b)),
                                cases=len(a)-a.count("undecidable"),
                                measured_undecidable=a.count("undecidable"),
                                predicted_undecidable=b.count("undecidable"),
                                actual_alternative=a.count("alternative"),
                                predicted_alternative=b.count("alternative"),
                                alternative_hit=sum(x == y == "alternative" for x, y in zip(a, b)))
    return metrics


def run(root, nexus4_reference, output, inset=0., holdout_radius=0.):
    output.mkdir(parents=True, exist_ok=True)
    names, paths = load_data(root, nexus4_reference)
    geometry = CORE.buffer(-inset, join_style="mitre") if inset else CORE
    calibration = {}
    rows, routes, points, pairs = [], [], [], []
    for name, (reference, xy, measured) in paths.items():
        device = name.split("_")[0]
        if device not in calibration:
            if holdout_radius > 0.:
                query = np.concatenate([track for key, (_, track, _) in paths.items()
                                        if key.split("_")[0] == device])
                distance = np.linalg.norm(reference[0][:, None] - query[None, :], axis=-1)
                keep = distance.min(axis=1) > holdout_radius
                reference = reference[0][keep], reference[1][keep]
            calibration[device] = fit_reference(reference, geometry)
        values = forecasts(xy, measured, calibration[device], geometry)
        points.append(values[:, np.isfinite(values[0])])
        for j, ap in enumerate(names):
            profile_row = dict(zip(LABELS, route_profiles(xy, values[:, :, j])))
            routes.append(dict(route=name, ap=ap, **profile_row))
            rows.extend((name, ap, i, *p, *v) for i, (p, v) in enumerate(zip(xy, values[:, :, j].T)))
        if name == "Nexus5_loop":
            pairs = pair_routes(xy, values, names)
    with (output / "profile.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("route", "radio", "sample", "x", "y", *LABELS))
        writer.writerows(rows)
    all_points = np.concatenate(points, axis=1)
    for filename, result in (("routes.json", routes), ("pairs.json", pairs)):
        (output / filename).write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return dict(available=len(rows), compared=all_points.shape[1], inset_m=inset,
                holdout_radius_m=holdout_radius,
                calibration={dev: [dict(source=src.tolist(), old=old.tolist(), new=new.tolist())
                                   for src, old, new in fits] for dev, fits in calibration.items()},
                points={label:score(all_points[0], all_points[i]) for i, label in enumerate(LABELS) if i},
                routes={label:summarise_routes(routes, label) for label in (BASE, TURN)},
                by_device={dev:{label:summarise_routes([r for r in routes if r["route"].startswith(dev)], label)
                                for label in (BASE, TURN)} for dev in calibration},
                pairs={label:pair_summary(pairs, label) for label in (BASE, TURN)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("nexus4_reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--inset", type=float, default=0.)
    parser.add_argument("--holdout-radius", type=float, default=0.)
    args = parser.parse_args()
    print(json.dumps(run(args.dataset, args.nexus4_reference, args.output, args.inset, args.holdout_radius),
                     indent=2, allow_nan=False))
