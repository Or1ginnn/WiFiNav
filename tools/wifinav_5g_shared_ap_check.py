"""Check shared propagation coefficients on previously held-out 5 GHz APs."""

import argparse
import json
from pathlib import Path

import numpy as np
import shapely

from wifinav_5g_corner_validation import (
    CORE, link_design, load_data, pair_routes, pair_summary, route_profiles, source_proxy, summarise_routes,
)
from wifinav_field_validation import regression, score
from wifinav_rss_fit_check import sparse_anchors
from wifinav_rss_holdout import distances
from wifinav_sod_coverage_check import residual_scale


METHODS = ("per_ap_full", "per_ap_six", "shared_six", "shared_full", "shared_six_local")
REFERENCE = "measured"


def shared_loss(training):
    # Eliminate one free RSSI offset per device and source before fitting
    # common nonnegative distance, obstruction and corner coefficients.
    predictors, response = [], []
    for x, y in training:
        predictors.append(x[:, 1:] - x[:, 1:].mean(axis=0))
        response.append(y - y.mean())
    x = np.concatenate(predictors)
    return regression(np.column_stack((np.ones(len(x)), x)), np.concatenate(response))[1:]


def forecast(x, anchor_features, anchor_rss, loss):
    # The AP-specific reference RSSI is the intercept. An actual transmit
    # power change affects this intercept by the same dB under fixed gain.
    reference_dbm = np.median(anchor_rss - anchor_features[:, 1:] @ loss)
    return reference_dbm + x[:, 1:] @ loss


def local_adjustment(query, anchors, residual):
    _, span = residual_scale(anchors, residual)
    # Same exponential correlation and nugget used in the SODIndoorLoc check.
    cov = .9 * np.exp(-distances(anchors, anchors) / span) + .1 * np.eye(len(anchors))
    cross = .9 * np.exp(-distances(query, anchors) / span)
    return cross @ np.linalg.solve(cov, residual)


def references(paths):
    datasets = {}
    for route, ((xy, values), _, _) in paths.items():
        device = route.split("_")[0]
        if device in datasets:
            continue
        outside = ~shapely.contains_xy(CORE, *xy.T)
        datasets[device] = []
        for observed in values.T:
            valid = outside & np.isfinite(observed)
            points = xy[valid]
            y = observed[valid]
            src = source_proxy(points, y)
            x = link_design(src, points, CORE)
            distance = np.linalg.norm(points - src, axis=1)
            _, anchors = sparse_anchors(points, distance, 6)
            datasets[device].append((src, x, y, anchors, points))
    return datasets


def evaluate(root, workbook):
    names, paths = load_data(root, workbook)
    data = references(paths)
    fold = []
    for radio in range(len(names)):
        # Leave out the RF interface from both devices.
        training = [(x, y) for rows in data.values() for i, (_, x, y, _, _) in enumerate(rows) if i != radio]
        fold.append(shared_loss(training))

    route_rows, all_points = [], []
    labels = (REFERENCE, *METHODS)
    for name, (_, xy, actual) in paths.items():
        device = name.split("_")[0]
        keep = ~shapely.contains_xy(CORE, *xy.T)
        values = np.full((1 + len(METHODS), *actual.shape), np.nan)
        values[0, keep] = actual[keep]
        for radio, (src, ref, obs, inds, points) in enumerate(data[device]):
            x = link_design(src, xy[keep], CORE)
            local_x, local_y = ref[inds], obs[inds]
            values[1, keep, radio] = x @ regression(ref, obs)
            values[2, keep, radio] = x @ regression(local_x, local_y)
            values[3, keep, radio] = forecast(x, local_x, local_y, fold[radio])
            values[4, keep, radio] = forecast(x, ref, obs, fold[radio])
            residual = local_y - forecast(local_x, local_x, local_y, fold[radio])
            values[5, keep, radio] = values[3, keep, radio] + local_adjustment(xy[keep], points[inds], residual)
        values[:, ~np.isfinite(values[0])] = np.nan
        all_points.append(values[:, np.isfinite(values[0])])
        for j, ap in enumerate(names):
            details = route_profiles(xy, values[:, :, j])
            route_rows.append(dict(route=name, ap=ap, **dict(zip(labels, details))))
        if name == "Nexus5_loop":
            pairs = pair_routes(xy, values, names, labels)

    tested = np.concatenate(all_points, axis=1)
    return dict(n=tested.shape[1], radios=names, shared_coefficients=[x.tolist() for x in fold],
                points={label:score(tested[0], tested[i]) for i, label in enumerate(METHODS, start=1)},
                routes={label:summarise_routes(route_rows, label) for label in METHODS},
                pairs={label:pair_summary(pairs, label) for label in METHODS})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("nexus4_reference", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.dataset, args.nexus4_reference), indent=2, allow_nan=False))
