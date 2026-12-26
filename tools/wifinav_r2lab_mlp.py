"""Jointly hold out an R2Lab transmitter region and one setting.

Only the two non-test power settings on links with both ends outside the
test region may enter a fit. The optional previous CSV is checked *after*
inference. No pilot readings or endpoint calibration are used.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_crossed_transfer import POWERS, RADIOS, REGION, XY, fit_shared, load, setup
from wifinav_field_validation import score
from wifinav_rss_fit_check import paired_mae

SEEDS = (11, 29, 47)
CONFIG = dict(hidden=32, epochs=50, batch=256, rate=0.004)
BASELINES = ("distance_nominal", "partial_nominal", "turn_nominal", "turn_constant", "turn_slope")
NETWORKS = ("direct", "residual", "direct_xy", "residual_xy", "residual_fixed_power")


def gradients(x, target, parameters):
    """Gradient of half the mean squared error for a ReLU hidden layer."""
    w, b, v, c = parameters
    z = np.maximum(x @ w + b, 0.)
    delta = (z @ v + c - target) / len(x)
    dz = np.outer(delta, v) * (z > 0.)
    return x.T @ dz, dz.sum(axis=0), z.T @ delta, delta.sum(keepdims=True)


def mlp(x, target, test, seed, *, hidden, epochs, batch, rate):
    """Training-only scaling, fixed epochs and Adam without validation-based stopping."""
    centre, scale = x.mean(axis=0), x.std(axis=0)
    scale = np.where(scale < 1e-9, 1., scale)
    x, test = (x - centre) / scale, (test - centre) / scale
    offset, unit = target.mean(), max(target.std(), 1e-9)
    target = (target - offset) / unit
    rng = np.random.default_rng(seed)
    d = x.shape[1]
    params = [rng.normal(0., np.sqrt(2./d), (d, hidden)), np.zeros(hidden),
              rng.normal(0., 1./np.sqrt(hidden), hidden), np.zeros(1)]
    first = [np.zeros_like(p) for p in params]
    second = [np.zeros_like(p) for p in params]
    step = 0
    for _ in range(epochs):
        order = rng.permutation(len(x))
        for start in range(0, len(x), batch):
            idx = order[start:start+batch]
            step += 1
            grad = gradients(x[idx], target[idx], params)
            for p, m, s, g in zip(params, first, second, grad):
                m *= .9
                m += .1 * g
                s *= .999
                s += .001 * g * g
                p -= (rate / (1-.9**step)) * m / (np.sqrt(s / (1-.999**step)) + 1.e-8)
    w, b, v, c = params
    return offset + unit * (np.maximum(test @ w + b, 0.) @ v + c)


def split(y, region, setting):
    held = REGION == region
    other = np.flatnonzero(np.arange(len(POWERS)) != setting)
    allowed = ~held[:, None] & ~held[None, :] & ~np.eye(len(XY), dtype=bool)
    paired = np.isfinite(y[:, other]).all(axis=1) & allowed
    train = np.zeros(y.shape, dtype=bool)
    train[:, other] = paired[:, None]
    test = np.zeros_like(train)
    # Predict the entire non-self grid before looking at test availability.
    test[:, setting] = held[:, None] & ~np.eye(len(XY), dtype=bool)
    return other, paired, np.nonzero(train), np.nonzero(test)


def design(x, ids):
    k, j, s, r = ids
    # One-hot radio configuration, four geometry terms, numeric dBm and
    # optional transmitter/receiver coordinates. No node IDs or RSSI inputs.
    return np.column_stack((np.eye(len(RADIOS))[k], x[k, s, r, 1:],
                            POWERS[j], XY[s], XY[r]))


def predict_fold(x, y, region, setting, seeds=SEEDS, config=CONFIG):
    other, paired, train, test = split(y, region, setting)
    a, b = other
    groups, slopes = [], []
    for k, mask in enumerate(paired):
        lo, hi = y[k, a][mask], y[k, b][mask]
        groups.append((x[k][mask], (lo + hi) / 2.))
        slopes.append(max(np.median(hi-lo) / (POWERS[b]-POWERS[a]), 0.))
    centre = POWERS[other].mean()

    def trend(ids, coef, levels):
        k, _, s, r = ids
        return levels[k] + x[k, s, r, 1:1+len(coef)] @ coef

    k, j, _, _ = test
    change = POWERS[j] - centre
    out = {}
    for width, name in zip((2, 3), BASELINES[:2]):
        out[name] = trend(test, *fit_shared(groups, width)) + change
    # Width 5 is the shared geometry predictor with partial obstruction and turns.
    coef, levels = fit_shared(groups, 5)
    out["turn_constant"] = trend(test, coef, levels)
    out["turn_nominal"] = out["turn_constant"] + change
    out["turn_slope"] = out["turn_constant"] + np.array(slopes)[k] * change
    base = trend(train, coef, levels) + (POWERS[train[1]] - centre)
    features, query = design(x, train), design(x, test)
    for name in NETWORKS:
        residual = name.startswith("residual")
        # Last five columns are setting, Tx xy, Rx xy. A fixed-power residual
        # never sees the setting, so only the nominal term can respond to dBm.
        stop = None if name.endswith("_xy") else -4
        if name == "residual_fixed_power":
            stop = -5
        target = y[train] - base if residual else y[train]
        for seed in seeds:
            value = mlp(features[:, :stop], target, query[:, :stop], seed, **config)
            out[f"{name}_{seed}"] = value + out["turn_nominal"] if residual else value
        out[name] = np.mean([out[f"{name}_{s}"] for s in seeds], axis=0)
    record = dict(region=int(region), held_power=int(POWERS[setting]),
                  held_nodes=(np.flatnonzero(REGION == region)+1).tolist(),
                  train_powers=POWERS[other].tolist(), train_rows=len(train[0]),
                  train_links_by_radio=paired.sum(axis=(1, 2)).tolist())
    return test, out, record


def check_previous(path, ids, truth, predicted):
    """Fail on a different ordered set of test keys, RSSI or previous baseline values."""
    old = np.genfromtxt(path, names=True, delimiter=",")
    k, j, s, r = ids
    keys = np.column_stack((np.asarray(RADIOS)[k], POWERS[j], s+1, r+1, truth))
    cols = ("channel", "mask", "setting_dbm", "tx", "rx", "rssi_dbm")
    if not np.array_equal(keys, np.column_stack([old[n] for n in cols])):
        raise ValueError("old and new test rows differ")
    worst = float(np.max([np.max(np.abs(predicted[n] - old[n])) for n in BASELINES]))
    if not np.isfinite(worst) or worst > 1.e-9:
        raise ValueError("previous baseline predictions changed")
    return dict(rows=len(truth), max_abs_error=worst, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def run(source, output, previous=None):
    y, hashes = load(source)
    channels = {c: setup(c) for c in (1, 11)}
    x = np.array([channels[c] for c, _ in RADIOS])
    pred, folds = {}, []
    seen = np.zeros(y.shape, dtype=bool)
    for region in np.unique(REGION):
        for j in range(len(POWERS)):
            ids, result, audit = predict_fold(x, y, region, j)
            if seen[ids].any():
                raise ValueError("overlapping test folds")
            seen[ids] = True
            for name, values in result.items():
                if name not in pred:
                    pred[name] = np.full(y.shape, np.nan)
                pred[name][ids] = values
            audit["scored"] = int(np.isfinite(y[ids]).sum())
            folds.append(audit)
    if not (seen == ~np.eye(len(XY), dtype=bool)).all() or any(
            not np.isfinite(arr[seen]).all() for arr in pred.values()):
        raise ValueError("incomplete or nonfinite predictions")
    mask = np.isfinite(y)
    k, j, s, r = np.nonzero(mask)
    truth = y[mask]
    values = {key: arr[mask] for key, arr in pred.items()}
    check = check_previous(previous, (k,j,s,r), truth, values) if previous else None
    output.mkdir(exist_ok=True, parents=True)
    with (output/"links.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["channel", "mask", "setting_dbm", "tx", "rx", "rssi_dbm", *values])
        ch, antenna = np.array(RADIOS)[k].T
        writer.writerows(zip(ch, antenna, POWERS[j], s+1, r+1, truth, *values.values()))

    def describe(use, names=(*BASELINES, *NETWORKS)):
        return {name: score(truth[use], values[name][use]) for name in names}

    by_tx = {int(t+1): describe(s == t, values) for t in np.unique(s)}
    seed_metrics = {}
    for name in NETWORKS:
        columns = [values[f"{name}_{seed}"] for seed in SEEDS]
        errors = np.array([np.abs(v - truth).mean() for v in columns])
        seed_metrics[name] = dict(mean_mae=float(errors.mean()), sd_mae=float(errors.std(ddof=1)),
                                  min_mae=float(errors.min()), max_mae=float(errors.max()),
                                  tx_improved_vs_nominal=sum(
                                      row[name]["mae"] < row["turn_nominal"]["mae"]
                                      for row in by_tx.values()))
    return dict(config=CONFIG, seeds=SEEDS, seed_metrics=seed_metrics, ensemble="arithmetic mean of seed predictions in dBm",
                folds=folds, previous=check, sha256=hashes, observed=len(s),
                missing=int((seen & ~mask).sum()),
                overall=describe(slice(None), values),
                by_power={int(p): describe(POWERS[j] == p, values) for p in POWERS},
                by_tx=by_tx,
                by_region={int(t): describe(REGION[s] == t) for t in np.unique(REGION)},
                by_radio={f"{c}/{m}": describe(k == n) for n, (c, m) in enumerate(RADIOS)},
                paired_vs_turn_nominal={name: paired_mae(truth, values["turn_nominal"], values[name], s)
                                        for name in NETWORKS})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, help="Previous links.csv for strict parity checks")
    args = parser.parse_args()
    summary = run(args.source, args.output, args.previous)
    (args.output/"summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False)+"\n")
