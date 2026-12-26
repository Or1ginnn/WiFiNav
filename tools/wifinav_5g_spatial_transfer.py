"""UVic 5 GHz AP transfer with a reference exclusion zone around all test tracks.

This tests a shared propagation model conditional on estimating each AP location
from an independent survey. The six anchors calibrate signal level and residuals
only. No logged walk is used as a reference. Power settings are unavailable.
"""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import shapely

from wifinav_5g_corner_validation import (
    CORE, link_design, load_data, pair_routes, pair_summary, ranking, route_profiles, summarise_routes,
)
from wifinav_5g_shared_ap_check import forecast, local_adjustment, references, shared_loss
from wifinav_field_validation import regression, score
from wifinav_rss_fit_check import sparse_anchors


METHODS = ("per_ap_six", "shared_six", "distance_local", "partial_local", "shared_six_local")
LABELS = ("measured", *METHODS)


def isolate(paths, radius):
    """Filter before estimating any source or selecting any calibration point."""
    if radius is not None and (not np.isfinite(radius) or radius < 0):
        raise ValueError("expected a finite nonnegative exclusion radius")
    # Keep walks separate so no fictitious chord joins two different tracks.
    tracks = shapely.MultiLineString([xy for _, xy, _ in paths.values()])
    filtered, counts = {}, {}
    for name, ((ref, rss), xy, actual) in paths.items():
        device = name.split("_")[0]
        distance = shapely.distance(shapely.points(ref), tracks)
        keep = np.ones(len(ref), bool) if radius is None else distance > radius
        eligible = keep & ~shapely.contains_xy(CORE, *ref.T)
        if (np.isfinite(rss[eligible]).sum(axis=0) < 6).any():
            raise ValueError(f"fewer than six calibration locations on {device}")
        counts[device] = dict(before=len(ref), outside_buffer=int(keep.sum()),
                              outside_obstacle_and_buffer=int(eligible.sum()),
                              min_distance_m=float(distance[eligible].min()))
        filtered[name] = ((ref[keep], rss[keep]), xy, actual)
    return filtered, counts


def fit_except(data, target):
    """Omit the target radio on both receivers for every shared loss fit."""
    training = [(x, y) for sources in data.values()
                for i, (_, x, y, _, _) in enumerate(sources) if i != target]
    # First column is the intercept. Add distance, partial obstruction, then both turn terms.
    return {width: shared_loss([(x[:, :width], y) for x, y in training]) for width in (2, 3, 5)}


def nexus4_positions(filtered):
    """Use the same surveyed source proxy on both receivers, refitting geometry and anchors."""
    data = references({key: row for key, row in filtered.items() if key.startswith("Nexus4_")})
    xy, values = filtered["Nexus5_loop"][0]
    outside = ~shapely.contains_xy(CORE, *xy.T)
    data["Nexus5"] = []
    for j, (src, *_) in enumerate(data["Nexus4"]):
        keep = outside & np.isfinite(values[:, j])
        points = xy[keep]
        _, anchors = sparse_anchors(points, np.linalg.norm(points - src, axis=1), 6)
        data["Nexus5"].append((src, link_design(src, points, CORE), values[keep, j], anchors, points))
    return data


def predict(query, record, fits):
    source, ref, rss, anchors, points = record
    x = link_design(source, query, CORE)
    a, y = ref[anchors], rss[anchors]
    out = {"per_ap_six": x @ regression(a, y)}
    for width, label in ((2, "distance_local"), (3, "partial_local"), (5, "shared_six_local")):
        features = a[:, :width]
        trend = forecast(x[:, :width], features, y, fits[width])
        residual = y - forecast(features, features, y, fits[width])
        out[label] = trend + local_adjustment(query, points[anchors], residual)
        if width == 5:
            out["shared_six"] = trend
    return np.asarray([out[name] for name in METHODS])


def metrics(values, routes, pairs):
    finite = np.isfinite(values[0])
    table = values[:, finite]
    if not np.isfinite(table).all():
        raise ValueError("missing predictions on measured support")
    return dict(n=table.shape[1], pairs_n=len(pairs),
                points={name: score(table[0], table[i]) for i, name in enumerate(METHODS, 1)},
                routes={name: summarise_routes(routes, name) for name in METHODS},
                pairs={name: pair_summary(pairs, name) for name in METHODS} if pairs else {})


def detours(pairs):
    rows = []
    for row in pairs:
        outcomes = {}
        for label in LABELS:
            a, b = row["shortest"][label], row["alternative"][label]
            outcomes[label] = dict(choice=ranking(a, b), short_weak_m=a["longest_m"],
                                   detour_weak_m=b["longest_m"], detour_upper_m=b["possible_longest_m"],
                                   delta_db=b["mean_dbm"] - a["mean_dbm"])
        if outcomes["measured"]["choice"] == "alternative":
            rows.append(dict(ap=row["ap"], start=row["start_sample"], goal=row["goal_sample"],
                             short_m=row["short_m"], detour_m=row["detour_m"], outcomes=outcomes))
    return rows


def evaluate(names, paths, radius, output, share_nexus4=False):
    filtered, counts = isolate(paths, radius)
    data = nexus4_positions(filtered) if share_nexus4 else references(filtered)
    folds = [fit_except(data, radio) for radio in range(len(names))]
    budget = {}
    for device, sources in data.items():
        budget[device] = {ap: dict(proxy_xy=src.tolist(), proxy_reference_count=len(y),
                                   anchor_xy=points[inds].tolist())
                          for ap, (src, _, y, inds, points) in zip(names, sources)}
        if share_nexus4:
            for j, ap in enumerate(names):
                budget[device][ap].update(proxy_device="Nexus4", proxy_reference_count=len(data["Nexus4"][j][2]),
                                          calibration_candidates=len(sources[j][2]))
    values_all, rows, routes, pairs = [], [], [], []
    for name, (_, xy, actual) in paths.items():
        device = name.split("_")[0]
        keep = ~shapely.contains_xy(CORE, *xy.T)
        values = np.full((len(LABELS), *actual.shape), np.nan)
        values[0, keep] = actual[keep]
        for j, record in enumerate(data[device]):
            values[1:, keep, j] = predict(xy[keep], record, folds[j])
        values[:, ~np.isfinite(values[0])] = np.nan
        values_all.append(values)
        for j, ap in enumerate(names):
            profiles = route_profiles(xy, values[:, :, j])
            routes.append(dict(route=name, ap=ap, **dict(zip(LABELS, profiles))))
            rows.extend((name, ap, i, *p, *v) for i, (p, v) in enumerate(zip(xy, values[:, :, j].T)))
        if name == "Nexus5_loop":
            pairs = pair_routes(xy, values, names, LABELS)
    joined = np.concatenate(values_all, axis=1)
    by_ap = {ap: metrics(joined[:, :, j], [r for r in routes if r["ap"] == ap],
                         [r for r in pairs if r["ap"] == ap]) for j, ap in enumerate(names)}
    output.mkdir(parents=True, exist_ok=True)
    with (output / "profile.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("route", "radio", "sample", "x", "y", *LABELS))
        writer.writerows(rows)
    for filename, result in (("routes.json", routes), ("pairs.json", pairs)):
        (output / filename).write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return dict(exclude_at_or_below_m=radius, references=counts, survey=budget,
                shared_coefficients={name: {str(k): v.tolist() for k, v in fits.items()}
                                     for name, fits in zip(names, folds)},
                overall=metrics(joined, routes, pairs), by_ap=by_ap, measured_detours=detours(pairs))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("nexus4_reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--radius", type=float, default=.25)
    parser.add_argument("--share-nexus4", action="store_true",
                        help="Use each Nexus4 source estimate for both devices, keeping separate anchors.")
    args = parser.parse_args()
    names, paths = load_data(args.dataset, args.nexus4_reference)
    results = {key: evaluate(names, paths, radius, args.output / key, args.share_nexus4)
               for key, radius in (("original", None), ("separated", args.radius))}
    (args.output / "summary.json").write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")
