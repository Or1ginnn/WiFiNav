#!/usr/bin/env python3
"""Compare point-RSSI forecasts and freeze a winner before external validation."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import numpy as np
import scipy
import sklearn
from sklearn.ensemble import ExtraTreesClassifier, ExtraTreesRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import HuberRegressor
from sklearn.preprocessing import StandardScaler

from audit_objectnav_frontier_risk_accuracy import fit_weights

ROOT = Path(__file__).resolve().parents[1]
TOLERANCE = 3.
TARGET = .70
SEED = 20261204
BASE = ("distance_dbm", "propem_dbm", "nearest_dbm", "modal_dbm", "gp_dbm", "ray_dbm", "matched_dbm")
TRAINED = ("bias", "huber", "extra_trees", "boosted_median", "modal_residual", "learned_selector")
HYBRID = "local_support_selector"
FEATURES = (*BASE, "anchor_spread", "nearest_m", "nearest_bridge_hits", "nearest_bridge_unknown_m",
            "matched_count", "observed_hits", "unknown_m", "occupied_m", "ap_distance_m", "robot_distance_m")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load_csv(path):
    with path.open(encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    matrix = np.array([[float(r[n]) for n in FEATURES] for r in rows])
    labels = np.array([float(r["truth_dbm"]) for r in rows])
    assert np.isfinite(matrix).all() and np.isfinite(labels).all()
    assert len({(r["case"], r["step"], r["candidate"]) for r in rows}) == len(rows)
    return rows, matrix, labels


def train_features(matrix):
    out = matrix.copy()
    # Use a common physical reference and each method's correction relative to it.
    out[:, 1:len(BASE)] -= out[:, :1]
    return out


def predict(method, rows, matrix, truth, train, test_matrix):
    if method in BASE:
        return test_matrix[:, BASE.index(method)]
    if method == HYBRID:
        index = {name: i for i, name in enumerate(FEATURES)}
        close_clear = ((test_matrix[:, index["nearest_m"]] <= 1.5)
                       & (test_matrix[:, index["nearest_bridge_hits"]] == 0)
                       & (test_matrix[:, index["nearest_bridge_unknown_m"]] <= .25))
        result = np.where(close_clear, test_matrix[:, index["nearest_dbm"]], test_matrix[:, index["modal_dbm"]])
        return np.where(test_matrix[:, index["matched_count"]] >= 2, test_matrix[:, index["matched_dbm"]], result)
    residual = truth[train] - matrix[train, 0]
    weight = fit_weights(rows, train) * len(train)
    train_x, test_x = train_features(matrix[train]), train_features(test_matrix)
    if method == "learned_selector":
        # Regress each fixed predictor's chance of hitting ±3 dB using only other scenes.
        order = [BASE.index(m) for m in ("modal_dbm", "nearest_dbm", "gp_dbm", "propem_dbm",
                                         "distance_dbm", "ray_dbm", "matched_dbm")]
        hit = np.abs(matrix[train][:, order] - truth[train, None]) <= TOLERANCE
        model = ExtraTreesRegressor(n_estimators=96, max_depth=5, min_samples_leaf=20,
                                    random_state=SEED, n_jobs=1)
        model.fit(train_x, hit.astype(float), sample_weight=weight)
        best = np.asarray(order)[np.argmax(model.predict(test_x), axis=1)]
        return test_matrix[np.arange(len(test_matrix)), best]
    if method == "bias":
        trial = np.arange(-8., 8.01, .25)
        hits = np.abs(residual[:, None] - trial[None, :]) <= TOLERANCE
        best = max(range(len(trial)), key=lambda i: (weight @ hits[:, i], -abs(trial[i])))
        return test_matrix[:, 0] + trial[best]
    if method == "modal_residual":
        # Approximate the conditional residual distribution on a 2 dB grid.
        levels = (2. * np.rint(residual / 2.)).astype(int)
        model = ExtraTreesClassifier(n_estimators=96, max_depth=6, min_samples_leaf=12,
                                     random_state=SEED, n_jobs=1)
        model.fit(train_x, levels, sample_weight=weight)
        centers = np.arange(-40., 41.)
        valid = np.abs(model.classes_[:, None] - centers[None, :]) <= TOLERANCE
        mass = model.predict_proba(test_x) @ valid
        # Prefer smaller corrections on exact probability ties.
        best = np.argmax(mass - 1e-12 * np.abs(centers), axis=1)
        return test_matrix[:, 0] + centers[best]
    if method == "huber":
        scaling = StandardScaler().fit(train_x, sample_weight=weight)
        train_x, test_x = scaling.transform(train_x), scaling.transform(test_x)
        model = HuberRegressor(epsilon=1.35, alpha=.1, max_iter=500)
    elif method == "extra_trees":
        model = ExtraTreesRegressor(n_estimators=96, max_depth=6, min_samples_leaf=12,
                                    random_state=SEED, n_jobs=1)
    elif method == "boosted_median":
        model = HistGradientBoostingRegressor(loss="absolute_error", max_iter=130, max_leaf_nodes=12,
                                              min_samples_leaf=20, l2_regularization=1., random_state=SEED)
    else:
        raise ValueError(f"Unknown method: {method}")
    model.fit(train_x, residual, sample_weight=weight)
    return test_matrix[:, 0] + model.predict(test_x)


def report(truth, predictions):
    results = {}
    for name, predicted in predictions.items():
        error = np.abs(predicted - truth)
        hits = int(np.count_nonzero(error <= TOLERANCE))
        results[name] = {"count": len(truth), "within_3db": hits, "hit_rate": hits / len(truth),
                         "within_5db": int(np.count_nonzero(error <= 5.)),
                         "mae_db": float(error.mean()), "p90_db": float(np.quantile(error, .9)),
                         "passes": hits / len(truth) >= TARGET}
    return results


def summarize(rows, truth, predictions):
    scenes = np.array([r["scene"] for r in rows])
    unique = {}
    for i, row in enumerate(rows):
        unique.setdefault((row["case"], row["x"], row["z"]), i)
    groups = {"all": np.arange(len(rows)), "first_coordinate": np.array(list(unique.values())),
              **{s: np.flatnonzero(scenes == s) for s in sorted(set(scenes))}}
    return {name: report(truth[ix], {m: v[ix] for m, v in predictions.items()})
            for name, ix in groups.items()}


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, allow_nan=False, separators=(",", ":"), sort_keys=True)
        f.write("\n")


def artifacts(output, rows, truth, predictions):
    summary = summarize(rows, truth, predictions)
    write(output / "summary.json", summary)
    columns = ("scene", "case", "step", "candidate", "x", "z", "truth_dbm")
    with (output / "predictions.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow((*columns, *predictions))
        for i, row in enumerate(rows):
            writer.writerow((*[row[k] for k in columns], *(float(p[i]) for p in predictions.values())))
    print(json.dumps(summary["all"], sort_keys=True))
    return summary


def identity(development):
    return {"development_sha256": digest(development), "code_sha256": digest(Path(__file__)),
            "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "tolerance_db": TOLERANCE, "target_rate": TARGET, "features": FEATURES, "seed": SEED,
            "numpy": np.__version__, "scipy": scipy.__version__, "sklearn": sklearn.__version__}


def development(source, output):
    rows, x, truth = load_csv(source)
    assert len(rows) == 4275
    scenes = np.array([r["scene"] for r in rows])
    assert len(set(scenes)) == 4
    methods = (*BASE, HYBRID, *TRAINED)
    output.mkdir()
    protocol = {**identity(source), "methods": methods, "coverage": 1.,
                "split": "Leave one entire scene out. Reweight repeat task coordinates and scenes in fits.",
                "selection": "Highest pooled within-three-dB count, then lower MAE. Freeze before holdout."}
    write(output / "protocol.json", protocol)
    predictions = {m: np.empty(len(rows)) for m in methods}
    for scene in sorted(set(scenes)):
        train = np.flatnonzero(scenes != scene)
        test = np.flatnonzero(scenes == scene)
        for name in methods:
            predictions[name][test] = predict(name, rows, x, truth, train, x[test])
    summary = artifacts(output, rows, truth, predictions)
    assert summary["all"]["distance_dbm"]["within_3db"] == 1889
    assert summary["all"]["propem_dbm"]["within_3db"] == 2001
    winner = max(methods, key=lambda m: (summary["all"][m]["within_3db"], -summary["all"][m]["mae_db"]))
    write(output / "frozen_selection.json", {**protocol, "selected": winner, "scenes": sorted(set(scenes)),
                                             "development_summary_sha256": digest(output / "summary.json")})


def holdout(source, external, selection, output):
    fixed = json.loads(selection.read_bytes())
    current = identity(source)
    for key in ("development_sha256", "code_sha256", "tolerance_db", "target_rate", "numpy", "scipy", "sklearn"):
        assert fixed[key] == current[key]
    rows, x, truth = load_csv(source)
    eval_rows, eval_x, eval_truth = load_csv(external)
    assert len(rows) == 4275 and len(eval_rows) == 1234
    assert not {r["scene"] for r in eval_rows} & set(fixed["scenes"])
    methods = tuple(dict.fromkeys(("distance_dbm", "propem_dbm", fixed["selected"])))
    output.mkdir()
    write(output / "protocol.json", {**current, "methods": methods, "frozen_selection_sha256": digest(selection),
                                      "external_sha256": digest(external), "coverage": 1.})
    predictions = {m: predict(m, rows, x, truth, np.arange(len(rows)), eval_x) for m in methods}
    artifacts(output, eval_rows, eval_truth, predictions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("development", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--external", type=Path)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    if args.external is None:
        development(args.development, args.output)
    elif args.selection is None:
        parser.error("--selection is required for the independent test")
    else:
        holdout(args.development, args.external, args.selection, args.output)
