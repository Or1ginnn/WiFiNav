"""UVic held-out 5 GHz walks with a shared, geometry-only residual network.

The survey is filtered before source estimation. All neural and physical
fits exclude the target radio on both receivers. Target radio references
provide a location proxy, then six anchors per receiver set the level and
local correction. No walk RSSI or transmit-power label enters prediction.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import shapely

from wifinav_5g_corner_validation import (
    CORE, link_design, load_data, pair_routes, pair_summary, ranking, route_profiles,
    summarise_routes,
)
from wifinav_5g_shared_ap_check import forecast, local_adjustment, references
from wifinav_5g_spatial_transfer import fit_except, isolate
from wifinav_field_validation import score
from wifinav_r2lab_mlp import CONFIG, SEEDS, mlp

RADIUS = .25
BASE = ("shared_six", "shared_six_local")
NETWORKS = ("residual", "residual_local")
LABELS = ("measured", *BASE, *NETWORKS, *(f"{name}_{seed}" for name in NETWORKS for seed in SEEDS))


def training_data(data, held):
    """Each training AP has a separate reference level on each receiver."""
    coef = fit_except(data, held)[5]
    features, residuals = [], []
    for records in data.values():
        for j, (_, x, y, idx, _) in enumerate(records):
            if j == held:
                continue
            features.append(x[:, 1:])
            residuals.append(y - forecast(x, x[idx], y[idx], coef))
    return coef, np.concatenate(features), np.concatenate(residuals)


def calibrate(query, features, record, coef, corrections):
    """Anchor-calibrate both predictions, recomputing the remaining local residual."""
    _, ref, rss, idx, points = record
    anchors, y = ref[idx, 1:], rss[idx]
    if len(idx) != 6 or len(np.unique(idx)) != 6:
        raise ValueError("expected six distinct reference anchors")
    a = anchors @ coef + corrections[:len(idx)]
    level = np.median(y - a)
    trend = level + (features[:, 1:] @ coef + corrections[len(idx):])
    return trend, trend + local_adjustment(query, points[idx], y - (level + a))


def predict(query, record, fit):
    source, ref, _, idx, _ = record
    coef, x, target = fit
    features = link_design(source, query, CORE)
    design = np.vstack((ref[idx, 1:], features[:, 1:]))
    physics = calibrate(query, features, record, coef, np.zeros(len(design)))
    pred = dict(zip(BASE, physics))
    for seed in SEEDS:
        correction = mlp(x, target, design, seed, **CONFIG)
        series = calibrate(query, features, record, coef, correction)
        for name, values in zip(NETWORKS, series):
            pred[f"{name}_{seed}"] = values
    for name in NETWORKS:
        pred[name] = np.mean([pred[f"{name}_{seed}"] for seed in SEEDS], axis=0)
    return np.array([pred[k] for k in LABELS[1:]])


def metrics(values, routes, pairs):
    table = values[:, np.isfinite(values[0])]
    if not np.isfinite(table).all():
        raise ValueError("missing predictions on measured support")
    return dict(n=table.shape[1], pairs_n=len(pairs),
                points={k: score(table[0], v) for k, v in zip(LABELS[1:], table[1:])},
                routes={k: summarise_routes(routes, k) for k in LABELS[1:]},
                pairs={k: pair_summary(pairs, k) for k in LABELS[1:]} if pairs else {})


def detours(pairs):
    results = []
    for row in pairs:
        if ranking(row["shortest"]["measured"], row["alternative"]["measured"]) != "alternative":
            continue
        outcomes = {}
        for label in LABELS:
            a, b = row["shortest"][label], row["alternative"][label]
            outcomes[label] = dict(choice=ranking(a, b), short_weak_m=a["longest_m"],
                                   detour_weak_m=b["longest_m"], detour_upper_m=b["possible_longest_m"],
                                   delta_db=b["mean_dbm"] - a["mean_dbm"])
        results.append(dict(ap=row["ap"], start=row["start_sample"], goal=row["goal_sample"],
                            short_m=row["short_m"], detour_m=row["detour_m"], outcomes=outcomes))
    return results


def check_previous(directory, budget, rows, pairs):
    """Compare survey points, sample order, baseline values and all route pair keys."""
    prior = json.loads((directory/"summary.json").read_text())["separated"]
    if prior["survey"] != budget or prior["exclude_at_or_below_m"] != RADIUS:
        raise ValueError("different location estimates, anchor set or exclusion radius")
    previous = directory/"separated"
    with (previous/"profile.csv").open(newline="") as stream:
        observed = list(csv.DictReader(stream))
    if len(rows) != len(observed):
        raise ValueError("different sample count")
    fields = ("x", "y", "measured", *BASE)
    for row, old in zip(rows, observed):
        if row[:3] != (old["route"], old["radio"], int(old["sample"])):
            raise ValueError("sample identity mismatch")
    left = np.array([r[3:3+len(fields)] for r in rows])
    right = np.array([[float(r[f]) for f in fields] for r in observed])
    if not np.allclose(left, right, atol=1.e-9, rtol=0., equal_nan=True):
        raise ValueError("baseline or measured support changed")
    keys = ("ap", "start_sample", "goal_sample", "short_m", "detour_m")
    old_pairs = json.loads((previous/"pairs.json").read_text())
    if [[r[k] for k in keys] for r in pairs] != [[r[k] for k in keys] for r in old_pairs]:
        raise ValueError("route pairs changed")
    return dict(rows=len(rows), pairs=len(pairs), worst_delta=float(np.nanmax(np.abs(left-right))),
                sha256=hashlib.sha256((previous/"profile.csv").read_bytes()).hexdigest())


def evaluate(names, paths, output, previous=None):
    filtered, counts = isolate(paths, RADIUS)
    data = references(filtered)
    fits = [training_data(data, j) for j in range(len(names))]
    budget = {dev: {ap: dict(proxy_xy=src.tolist(), proxy_reference_count=len(y),
                             anchor_xy=points[idx].tolist())
                    for ap, (src, _, y, idx, points) in zip(names, records)}
              for dev, records in data.items()}
    walks, rows, routes, pairs = [], [], [], []
    for name, (_, xy, actual) in paths.items():
        device = name.split("_")[0]
        keep = ~shapely.contains_xy(CORE, *xy.T)
        values = np.full((len(LABELS), *actual.shape), np.nan)
        for j, record in enumerate(data[device]):
            values[1:, keep, j] = predict(xy[keep], record, fits[j])
        values[0, keep] = actual[keep]
        values[:, ~np.isfinite(values[0])] = np.nan
        walks.append(values)
        for j, ap in enumerate(names):
            profiles = route_profiles(xy, values[:, :, j])
            routes.append(dict(route=name, ap=ap, **dict(zip(LABELS, profiles))))
            rows.extend((name, ap, i, *p, *v) for i, (p, v) in enumerate(zip(xy, values[:, :, j].T)))
        if name == "Nexus5_loop":
            pairs = pair_routes(xy, values, names, LABELS)
    check = check_previous(previous, budget, rows, pairs) if previous else None
    joined = np.concatenate(walks, axis=1)
    by_ap = {ap: metrics(joined[:, :, j], [r for r in routes if r["ap"] == ap],
                         [r for r in pairs if r["ap"] == ap]) for j, ap in enumerate(names)}
    results = dict(exclude_at_or_below_m=RADIUS, references=counts, survey=budget, previous=check,
                   config=CONFIG, seeds=SEEDS, ensemble="mean of calibrated dBm predictions",
                   training_rows={ap: len(fit[2]) for ap, fit in zip(names, fits)},
                   shared_coefficients={ap: fit[0].tolist() for ap, fit in zip(names, fits)},
                   overall=metrics(joined, routes, pairs), by_ap=by_ap, measured_detours=detours(pairs))
    output.mkdir(parents=True, exist_ok=True)
    with (output/"profile.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("route", "radio", "sample", "x", "y", *LABELS))
        writer.writerows(rows)
    for filename, result in (("routes.json", routes), ("pairs.json", pairs), ("summary.json", results)):
        (output/filename).write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("nexus4_reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, help="Previous UVic run containing separated/profile.csv")
    args = parser.parse_args()
    evaluate(*load_data(args.dataset, args.nexus4_reference), args.output, args.previous)
