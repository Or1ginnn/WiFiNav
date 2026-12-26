"""CampusRSSI High-Obs, leave one transmitter out without local calibration.

Use the original campus-view.json from wifinav_campus_holdout.py. Only the AP
and grid coordinates determine the inputs. Check the split and physics baseline
against the archive. No calibrated values or simulated draws enter the models.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_campus_holdout import wall_features


SEEDS = (17, 29, 43)
HIDDEN = (32, 16)
BATCH = 256
EPOCHS = 32
LR = .003
# Input column indices. The intercept is implicit in each MLP.
FEATURES = ("minus_10_log_distance", "minus_hall_hits", "minus_divider_hits",
            "tx_x", "tx_y", "rx_x", "rx_y")
MODELS = {"mlp_probes": (0, 1, 2), "mlp_xy": (0, 3, 4, 5, 6),
          "mlp_xy_probes": tuple(range(len(FEATURES)))}


def load(path):
    archive = json.loads(path.read_text())
    if len(archive["ap"]) != 10 or len(archive["grids"]) != 10:
        raise ValueError("expected all 10 High-Obs APs")
    blocks, baseline = [], []
    for ap, rows in zip(archive["ap"], archive["grids"]):
        rows = np.asarray(rows, float)
        grid = rows[:, :2].astype(int)
        xy = grid * .30
        if not np.array_equal(grid, rows[:, :2]) or len(np.unique(grid, axis=0)) != len(grid):
            raise ValueError("non-integral or duplicate grid cell")
        # Reconstruct the legacy non-anchor scoring mask from geometry alone.
        mask = (grid % 2 != 0).any(axis=1)
        np.testing.assert_array_equal(mask, rows[:, 6] == 0)
        tx = np.asarray(ap)
        # Match decimal metres from the original CSV on partition boundaries.
        xy = np.round(xy, 1)
        soft = wall_features(tx, xy)[:, [1, 4, 5]]
        x = np.column_stack([soft, np.broadcast_to(tx, xy.shape), xy])
        blocks.append((x, rows[:, 2], mask))
        baseline.append(rows[mask, 3])
    if sum(len(y) for _, y, _ in blocks) != 8761 or sum(map(len, baseline)) != 6509:
        raise ValueError("unexpected archive or split")
    return blocks, np.concatenate(baseline)


def mlp(train_x, train_y, query, seed):
    """Two ReLU layers, standardized train inputs and labels, MSE and Adam."""
    rng = np.random.default_rng(seed)
    center, spread = train_x.mean(axis=0), train_x.std(axis=0)
    spread[spread < 1e-8] = 1.
    x = ((train_x-center)/spread).astype(np.float32)
    q = ((query-center)/spread).astype(np.float32)
    mean, scale = train_y.mean(), max(train_y.std(), 1e-8)
    y = ((train_y-mean)/scale).astype(np.float32)
    params = []
    widths = (x.shape[1], *HIDDEN, 1)
    for a, b in zip(widths, widths[1:]):
        w = rng.normal(0., np.sqrt(2./a), size=(a, b)).astype(np.float32)
        params.extend((w, np.zeros(b, np.float32)))
    w1, b1, w2, b2, w3, b3 = params

    def forward(inp):
        h = np.maximum(0., inp @ w1 + b1)
        g = np.maximum(0., h @ w2 + b2)
        return h, g, (g @ w3 + b3)[:, 0]

    first = [np.zeros_like(w) for w in params]
    second = [np.zeros_like(w) for w in params]
    step = 0
    for _ in range(EPOCHS):
        idx = rng.permutation(len(x))
        for start in range(0, len(x), BATCH):
            ids = idx[start:start+BATCH]
            data = x[ids]
            h, g, pred = forward(data)
            dout = 2. * (pred-y[ids])[:, None] / len(ids)
            dg = (dout @ w3.T) * (g > 0)
            dh = (dg @ w2.T) * (h > 0)
            grads = (data.T @ dh, dh.sum(0), h.T @ dg, dg.sum(0),
                     g.T @ dout, dout.sum(0))
            step += 1
            for w, m, v, grad in zip(params, first, second, grads):
                m *= .9
                m += .1 * grad
                v *= .999
                v += .001 * grad**2
                w -= LR * (m/(1-.9**step)) / (np.sqrt(v/(1-.999**step)) + 1e-8)
    return mean + scale * forward(q)[2].astype(float)


def predict(blocks, held, seeds):
    """Fit and scale on the other APs only. The held-out labels are never read."""
    train = [block for j, block in enumerate(blocks) if j != held]
    x = np.concatenate([a for a, _, _ in train])
    y = np.concatenate([b for _, b, _ in train])
    held_x, _, mask = blocks[held]
    q = held_x[mask]
    coef = np.linalg.lstsq(np.c_[np.ones(len(x)), x[:, :3]], y, rcond=None)[0]
    out = {"physics": np.c_[np.ones(len(q)), q[:, :3]] @ coef}
    for name, cols in MODELS.items():
        for seed in seeds:
            out[f"{name}_{seed}"] = mlp(x[:, cols], y, q[:, cols], seed)
    return out


def metrics(y, pred):
    error = abs(pred-y)
    weak, flagged = y < -75., pred < -75.
    return dict(n=len(y), mae_db=float(error.mean()),
                rmse_db=float(np.sqrt(np.mean(error**2))),
                p95_db=float(np.percentile(error, 95)),
                within_5db=float(np.mean(error <= 5.)),
                weak=int(weak.sum()), tp=int(sum(weak & flagged)),
                fp=int(sum(~weak & flagged)), fn=int(sum(weak & ~flagged)))


def run(path, output):
    blocks, expected = load(path)
    results, rows = [], []
    for j, (x, y, mask) in enumerate(blocks):
        pred = predict(blocks, j, SEEDS)
        results.append(pred)
        rows.append(np.column_stack([np.full(mask.sum(), j), x[mask, 5:], y[mask]]))
    ap, rx_x, rx_y, y = np.concatenate(rows).T
    merged = {key: np.concatenate([r[key] for r in results]) for key in results[0]}
    np.testing.assert_allclose(merged["physics"], expected, rtol=0., atol=.000051)
    # Report both single-seed results and dBm prediction averages, matching R2Lab.
    from wifinav_rss_fit_check import paired_mae
    for name in MODELS:
        merged[name] = np.mean([merged[f"{name}_{s}"] for s in SEEDS], axis=0)
    summary = {
        "ensemble": "arithmetic mean of three separately trained predictions in dBm",
        "paired_vs_physics": {key: paired_mae(y, merged["physics"],merged[key],ap) for key in MODELS},
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "dataset": "CampusRSSI High-Obs 2.4 GHz, original location medians including duplicate records",
        "tx_power_dbm": None,
        "protocol": "Train on all eligible sites of 9 other APs. Score only original non-anchor sites of the held AP. Same office.",
        "archive_max_abs_diff_db": float(np.max(abs(merged["physics"]-expected))),
        "network": dict(seeds=SEEDS, hidden=HIDDEN, epochs=EPOCHS, batch=BATCH, lr=LR,
                        inputs={k: [FEATURES[i] for i in v] for k, v in MODELS.items()}),
        "pooled": {k: metrics(y, p) for k, p in merged.items()},
        "folds": {j: {k: metrics(y[ap == j], p[ap == j]) for k, p in merged.items()}
                  for j in range(len(blocks))},
        "seed_summary": {},
    }
    for name in MODELS:
        keys = [f"{name}_{s}" for s in SEEDS]
        mean = {k: float(np.mean([summary["pooled"][key][k] for key in keys]))
                for k in ("mae_db", "rmse_db", "p95_db", "within_5db", "tp", "fp", "fn")}
        mean["mae_sd_db"] = float(np.std([summary["pooled"][k]["mae_db"] for k in keys]))
        mean["aps_lower_mae"] = [j for j, fold in summary["folds"].items()
                                 if np.mean([fold[k]["mae_db"] for k in keys]) < fold["physics"]["mae_db"]]
        summary["seed_summary"][name] = mean
    output.mkdir(parents=True, exist_ok=True)
    (output/"summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False)+"\n")
    with (output/"predictions.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["ap", "x_m", "y_m", "measured_dbm", *merged])
        writer.writerows(zip(ap.astype(int), rx_x, rx_y, y, *merged.values()))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = run(args.view, args.output)
    print(json.dumps(dict(physics=report["pooled"]["physics"], **report["seed_summary"]),
                     indent=2, allow_nan=False))
