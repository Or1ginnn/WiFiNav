#!/usr/bin/env python3
"""Scene-held-out tests of continuous RSSI and binary weak-signal forecasts."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT = Path(__file__).resolve().parents[1]
DIAG = ROOT / "runtime/diagnostics"
NEIGHBORS_SHA = "a633a93c499adefdd1d8c8b59fcecb9ef54e909bf4e043e6b6d752c3e32b1a1b"
EVIDENCE_SHA = "387b8f40aaf0648a628905e824fe8752e05aef545014fabff41a9ef67cc71fed"
GEOMETRY_SHA = {
    "GsQBY83r3hb": "6b1ed86e1eb83cbf7de22b3cd3d2f0f2db7a4875d5ba48248d50aa603d4f337b",
    "U3oQjwTuMX8": "3e9c73681a6f808fcde4c50f5d06817ed8bf40c484681dbcb0df7209dd8ac5d3",
    "ggNAcMh8JPT": "af44a6ab7b9f66171c5153ea3eb109d27b6505f2d9be91ea9ab362cf030a20a4",
    "qk9eeNeR4vw": "ca1c0beac0dfbcd5e195b996428ccd944ff9c6edf196e4caead7b1daa43f9482",
}
THRESHOLD_DBM = -75.
TARGET = .70
RIDGE = .20
LOGISTIC_PENALTY = .10
TRAINED = ("ridge_dbm", "logistic_rssi", "logistic_geometry")
POLICIES = ("distance", "propem", "calibrated_distance", "calibrated_propem", *TRAINED)
FEATURES = ("ap_dbm", "ap_minus_history", "propem_minus_ap", "nearest_history_m",
            "ap_unknown", "local_unknown", "history_blocked_fraction", "ap_observed_crossings",
            "local_anchor_count", "ap_unavailable", "ap_provisional", "fixed_wall_adjustment")


def payload(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"Input drift: {path}")
    return data


def read_rows(diagnostics):
    ns = diagnostics / "objectnav_frontier_neighbors_20261204/attempt01/frontiers.csv"
    us = diagnostics / "objectnav_frontier_uncertainty_20261204/attempt02/frontiers.csv"
    evidence = {(r["case"], r["step"], r["candidate"]): r for r in
                csv.DictReader(io.StringIO(payload(us, EVIDENCE_SHA).decode("utf-8-sig")))}
    geometry = {}
    for scene, expected in GEOMETRY_SHA.items():
        path = diagnostics / f"objectnav_frontier_obstruction_20261204/attempt01/{scene}.json"
        for task in json.loads(payload(path, expected))["cases"]:
            for d in task["decisions"]:
                for target in d["candidates"]:
                    geometry[(task["case"], str(d["step"]), str(target["ordinal"]))] = (
                        target["geometry"]["estimated_visible"], target["endpoint_xz"])
    rows, features = [], []
    for row in csv.DictReader(io.StringIO(payload(ns, NEIGHBORS_SHA).decode("utf-8-sig"))):
        key = row["case"], row["step"], row["candidate"]
        local = evidence.pop(key)
        map_data, endpoint = geometry.pop(key)
        assert endpoint == [float(row["x"]), float(row["z"])]
        assert all(row[n] == local[n] for n in ("scene", "ap_status", "truth_dbm", "x", "z"))
        estimate, history = (float(local[n]) for n in ("estimated_ap", "history"))
        assert abs(estimate - float(row["estimated_ap"])) < 1e-9
        propem = float(row["propem"])
        ap_unknown = map_data["end_unknown_fraction"] if map_data is not None else 1.
        observed_hits = map_data["end_hit_count"] if map_data is not None else 0
        wall_adjustment = map_data["end_adjustment_db"] if map_data is not None else 0.
        features.append([
            estimate, estimate - history, propem - estimate, float(local["nearest_history_m"]),
            ap_unknown, float(local["local_unknown"]), float(local["blocked_history_fraction"]), observed_hits,
            int(row["matched_count"]), row["ap_status"] == "unavailable", row["ap_status"] == "provisional",
            wall_adjustment,
        ])
        rows.append(row)
    assert len(rows) == 4719 and not evidence and not geometry
    values = np.asarray(features, dtype=float)
    assert np.isfinite(values).all()
    return rows, values


def fit_weights(rows, indices):
    keys = [(rows[i]["scene"], rows[i]["case"], rows[i]["x"], rows[i]["z"]) for i in indices]
    repeats = Counter(keys)
    unique_in_scene = Counter(key[0] for key in repeats)
    weights = np.array([1. / (repeats[key] * unique_in_scene[key[0]]) for key in keys])
    return weights / weights.sum()


def predict(method, rows, x, truth, train, test):
    if method == "calibrated_distance":
        return -x[test, 0]
    if method == "calibrated_propem":
        return -(x[test, 0] + x[test, 2])

    columns = 3 if method == "logistic_rssi" else x.shape[1]
    train_x, test_x = x[train, :columns], x[test, :columns]
    weights = fit_weights(rows, train)
    mean = np.average(train_x, axis=0, weights=weights)
    std = np.sqrt(np.average((train_x - mean) ** 2, axis=0, weights=weights))
    scale = np.where(std > 1e-6, std, 1.)
    fit = np.column_stack((np.ones(len(train)), (train_x - mean) / scale))
    out = np.column_stack((np.ones(len(test)), (test_x - mean) / scale))
    penalty = np.r_[0., np.ones(columns)]
    if method == "ridge_dbm":
        residual = truth[train] - train_x[:, 0]
        coef = np.linalg.solve(fit.T @ (weights[:, None] * fit) + RIDGE * np.diag(penalty),
                               fit.T @ (weights * residual))
        return -(test_x[:, 0] + out @ coef)

    target = truth[train] < THRESHOLD_DBM
    class_mass = weights[target].sum()
    assert 0. < class_mass < 1.
    weights = weights / (2. * np.where(target, class_mass, 1. - class_mass))

    def objective(coef):
        logits = fit @ coef
        loss = weights @ (np.logaddexp(0., logits) - target * logits)
        gradient = fit.T @ (weights * (expit(logits) - target))
        return loss + .5 * LOGISTIC_PENALTY * (coef @ (penalty * coef)), gradient + LOGISTIC_PENALTY * penalty * coef

    fitted = minimize(objective, np.zeros(columns + 1), jac=True, method="L-BFGS-B")
    if not fitted.success:
        raise RuntimeError(fitted.message)
    return out @ fitted.x


def calibrate(scores, weak, scenes):
    """Maximize the lower of scene-averaged weak recall and overall accuracy."""
    subsets = [scenes == scene for scene in sorted(set(scenes))]
    candidates = np.r_[np.nextafter(scores.max(), np.inf), np.unique(scores)]
    best = None
    for threshold in candidates:
        chosen = scores >= threshold
        recall = np.mean([chosen[mask & weak].mean() for mask in subsets])
        accuracy = np.mean([(chosen[mask] == weak[mask]).mean() for mask in subsets])
        rank = (min(recall, accuracy), recall + accuracy, float(threshold))
        if best is None or rank > best:
            best = rank
    return best[-1]


def evaluate(rows, features, truth):
    scene_ids = np.array([r["scene"] for r in rows])
    weak = truth < THRESHOLD_DBM
    scores = {"distance": -features[:, 0], "propem": -(features[:, 0] + features[:, 2])}
    decisions = {name: truth_scores > -THRESHOLD_DBM for name, truth_scores in scores.items()}
    methods = ("calibrated_distance", "calibrated_propem", *TRAINED)
    scores.update({m: np.zeros(len(rows)) for m in methods})
    decisions.update({m: np.zeros(len(rows), dtype=bool) for m in methods})
    thresholds = {}
    for scene in sorted(set(scene_ids)):
        test = np.flatnonzero(scene_ids == scene)
        train = np.flatnonzero(scene_ids != scene)
        training_scenes = sorted(set(scene_ids[train]))
        thresholds[scene] = {}
        for method in methods:
            calibration = np.empty(len(train))
            for inner_scene in training_scenes:
                within = scene_ids[train] == inner_scene
                calibration[within] = predict(method, rows, features, truth, train[~within], train[within])
            cutoff = calibrate(calibration, weak[train], scene_ids[train])
            thresholds[scene][method] = cutoff
            scores[method][test] = predict(method, rows, features, truth, train, test)
            decisions[method][test] = scores[method][test] >= cutoff
    return scores, decisions, thresholds


def metrics(guess, truth, dbm):
    weak = truth < THRESHOLD_DBM
    n_weak = int(weak.sum())
    n_safe = len(weak) - n_weak
    result = {"count": len(weak), "actual_weak": n_weak, "correct_weak": int(np.count_nonzero(guess & weak)),
              "correct_safe": int(np.count_nonzero(~guess & ~weak))}
    result["weak_recall"] = result["correct_weak"] / n_weak if n_weak else None
    result["safe_recall"] = result["correct_safe"] / n_safe if n_safe else None
    result["accuracy"] = (result["correct_weak"] + result["correct_safe"]) / len(weak)
    if dbm is not None:
        errs = np.abs(dbm - truth)
        result.update(mae_db=float(errs.mean()), within_5db=float((errs <= 5.).mean()))
    return result


def write(path, content):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(content, stream, sort_keys=True, separators=(",", ":"), allow_nan=False)
        stream.write("\n")


def run(output, diagnostics):
    rows, x = read_rows(diagnostics)
    truth = np.array([float(r["truth_dbm"]) for r in rows])
    scene_ids = np.array([r["scene"] for r in rows])
    output.mkdir()
    write(output / "protocol.json", {
        "execution_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_neighbors": NEIGHBORS_SHA, "source_uncertainty": EVIDENCE_SHA, "source_geometry": GEOMETRY_SHA,
        "threshold_dbm": THRESHOLD_DBM, "target_accuracy_and_weak_recall": TARGET, "coverage": 1.,
        "features": FEATURES, "ridge": RIDGE, "logistic_penalty": LOGISTIC_PENALTY,
        "protocol": "Outer scene held out. Cutoff uses inner leave-scene-out training predictions only. "
                    "Fit weights equalize scenes and repeated task coordinates. No labels from the held-out scene.",
    })
    scores, decisions, thresholds = evaluate(rows, x, truth)
    signals = {"distance": -scores["distance"], "propem": -scores["propem"],
               "calibrated_distance": -scores["distance"], "calibrated_propem": -scores["propem"],
               "ridge_dbm": -scores["ridge_dbm"]}
    unique = {}
    for i, row in enumerate(rows):
        unique.setdefault((row["case"], row["x"], row["z"]), i)
    groups = {"all": np.arange(len(rows)), "first_coordinate": np.array(list(unique.values())),
              "through_25": np.flatnonzero([int(r["step"]) <= 25 for r in rows]),
              **{scene: np.flatnonzero(scene_ids == scene) for scene in sorted(set(scene_ids))}}
    summary = {name: {m: metrics(decisions[m][idx], truth[idx], signals[m][idx] if m in signals else None)
                      for m in POLICIES} for name, idx in groups.items()}
    assert summary["all"]["distance"]["correct_weak"] == 487 and summary["all"]["distance"]["correct_safe"] == 3163
    assert summary["all"]["propem"]["correct_weak"] == 485
    write(output / "summary.json", {"groups": summary, "thresholds": thresholds})
    with (output / "frontiers.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        columns = ("scene", "case", "step", "candidate", "x", "z", "truth_dbm", "estimated_ap", "propem")
        writer = csv.writer(stream)
        writer.writerow((*columns, *(f"{m}_weak" for m in POLICIES), "ridge_dbm", "logistic_rssi_score", "logistic_geometry_score"))
        for i, row in enumerate(rows):
            writer.writerow((*[row[c] for c in columns], *(int(decisions[m][i]) for m in POLICIES),
                             signals["ridge_dbm"][i], scores["logistic_rssi"][i], scores["logistic_geometry"][i]))
    print(json.dumps(summary["all"], sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--diagnostics", type=Path, default=DIAG)
    args = parser.parse_args()
    run(args.output, args.diagnostics)
