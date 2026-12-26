"""Test RSSI transfer with a whole transmitter region AND a power setting held out.

Each test link is predicted from geometry. Neither that link at another power nor
its reverse can appear in the fit. The explicitly labelled pilot variants get
a power correction from separate transmitters, never test-site measurements.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import shapely

from wifinav_corner_loss import corner_features
from wifinav_field_validation import features, regression, score
from wifinav_rss_fit_check import paired_mae


# Node numbers in the R2labMapGeneric grid (r2lab 0.13.2). Centre spacing and
# simplified 2D obstructions from Fig. 2, Towards Reproducible Wireless
# Experiments Using R2lab. Axes point right and down, origin at node 1.
GRID = np.array([[1, 6, 11, 16, 19, 23, 26, 31, 0],
                 [2, 7, 12,  0, 20,  0, 27, 32, 0],
                 [3, 8, 13, 17, 21, 24, 28, 33, 0],
                 [4, 9, 14, 18, 22, 25, 29, 34, 36],
                 [5,10, 15,  0,  0,  0, 30, 35, 37]])
II, JJ = np.nonzero(GRID)
ORDER = GRID[II, JJ].argsort()
XY = np.column_stack((JJ[ORDER] * 1.36, II[ORDER] * 1.35))
REGION = JJ[ORDER] // 3
POWERS = np.array([5, 9, 14])
RADIOS = [(c, m) for c in (1, 11) for m in (1, 3, 7)]
MODELS = ("distance_nominal", "partial_nominal", "turn_nominal",
          "turn_constant", "turn_slope", "distance_pilot", "partial_pilot", "turn_pilot")


def obstacles():
    # Two 30 cm columns. The recess along the bottom and right top notch
    # are approximated relative to the grid. No fitted obstacle positions.
    dx, dy = 1.36, 1.35
    pillars = [shapely.box(i*dx-.15, dy-.15, i*dx+.15, dy+.15) for i in (3, 5)]
    return shapely.MultiPolygon([*pillars,
                                 shapely.box(2.85*dx, 3.90*dy, 5.15*dx, 5*dy),
                                 shapely.box(7.48*dx, -dy, 9*dx, 1.83*dy)])


def setup(channel):
    obstacle = obstacles()
    walls = [list(zip(p.exterior.coords, list(p.exterior.coords)[1:])) for p in obstacle.geoms]
    x = np.zeros((len(XY), len(XY), 5))
    for i, source in enumerate(XY):
        others = np.arange(len(XY)) != i
        points = XY[others]
        links = features(source, points, walls, (2407 + 5*channel) * 1.e6)
        x[i, others] = np.column_stack((links[:, [0, 1, 3]], -corner_features(source, points, obstacle)))
    return x


def load(directory):
    y = np.full((len(RADIOS), len(POWERS), len(XY), len(XY)), np.nan)
    hashes = {}
    for k, (channel, mask) in enumerate(RADIOS):
        for j, power in enumerate(POWERS):
            path = directory / f"t{power}-r1-a{mask}-ch{channel}.txt"
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            seen = set()
            for row in path.read_text().splitlines():
                s, r, value, *chains = row.split()
                a, b = [int(site.split(".")[-1])-1 for site in (s, r)]
                v = float(value)
                if (not 0 <= a < len(XY) or not 0 <= b < len(XY) or (a, b) in seen
                        or len(chains) != int(mask).bit_count() or not np.isfinite(v)):
                    raise ValueError(f"invalid or duplicate R2lab record: {path.name}")
                seen.add((a, b))
                if a == b or v == -100.:
                    continue
                if not -100. < v < 0.:
                    raise ValueError("invalid aggregate RSSI")
                y[k, j, a, b] = v
            if len(seen) != len(XY)**2:
                raise ValueError(f"incomplete grid: {path.name}")
    if len(set(hashes.values())) != len(hashes):
        raise ValueError("repeated sweep file")
    return y, hashes


def pilots(train_pairs):
    """One known link for each of six different training transmitters.

    Pick transmitters by node ID and the nearest available reference receiver.
    Only availability at the two training levels is visible to this function.
    """
    sources = np.flatnonzero(train_pairs.any(axis=1))
    if len(sources) < 6:
        raise ValueError("fewer than six external sources")
    src = sources[np.linspace(0, len(sources)-1, 6, dtype=int)]
    distance = np.linalg.norm(XY[src, None] - XY, axis=-1)
    rx = np.argmin(np.where(train_pairs[src], distance, np.inf), axis=1)
    return src, rx


def fit_shared(groups, width):
    # Eliminate separate radio/intercept effects; share one loss vector
    # across all six hardware/channel combinations. Paired mean RSSI is
    # at the midpoint of the two non-test settings.
    xx, yy = [], []
    for x, y in groups:
        f = x[:, 1:width]
        xx.append(f - f.mean(0))
        yy.append(y - y.mean())
    x = np.concatenate(xx)
    coef = regression(np.column_stack((np.ones(len(x)), x)), np.concatenate(yy))[1:]
    levels = np.array([(y-x[:, 1:width]@coef).mean() for x, y in groups])
    return coef, levels


def anchor_controls(reference, base, src, held):
    """Additional site calibration, scored only at non-anchor receivers.

    At the lower training power, estimate a TX shift with outgoing
    measurements to six external anchors, and RX shifts with incoming
    measurements from them. Do not read other links at either held endpoint.
    """
    if len(set(src)) != 6 or held[src].any():
        raise ValueError("anchors must be distinct and outside the test region")
    outgoing = reference[:, src] - base[:, src]
    incoming = reference[src, :] - base[src, :]
    test_rx = np.ones(len(XY), dtype=bool)
    test_rx[src] = False
    # Median of available anchors. At <3 observations fall back to zero
    # for that endpoint, retaining the test link in the paired evaluation.
    def offsets(rows):
        return np.array([np.nanmedian(row) if np.isfinite(row).sum() >= 3 else 0. for row in rows])

    tx = offsets(outgoing[held])[:, None]
    rx = offsets(incoming.T)[None, :]
    return tx, rx, test_rx


def fold(x, y, region, index):
    held = REGION == region
    allowed = ~held[:, None] & ~held[None, :]
    a, b = np.delete(np.arange(len(POWERS)), index)
    pairs = allowed & np.isfinite(y[:, a]) & np.isfinite(y[:, b])
    base = (y[:, a] + y[:, b]) / 2.
    change = POWERS[index] - (POWERS[a] + POWERS[b]) / 2.
    groups = [(v[m], level[m]) for v, level, m in zip(x, base, pairs)]
    fit = {w: fit_shared(groups, w) for w in (2, 3, 5)}
    predictions = np.full((len(RADIOS), len(MODELS), len(XY), len(XY)), np.nan)
    site = np.full((len(RADIOS), 2, len(XY), len(XY)), np.nan)
    detail = []
    for k, (channel, mask) in enumerate(RADIOS):
        s, r = pilots(pairs[k])
        differences = y[k, index, s, r] - base[k, s, r]
        if np.isfinite(differences).sum() < 4:
            raise ValueError("insufficient calibration coverage")
        correction = np.nanmedian(differences)
        slope = np.median((y[k, b]-y[k, a])[pairs[k]]) / (POWERS[b]-POWERS[a])
        d, p, t = [levels[k] + x[k, held, :, 1:w] @ coef for w, (coef, levels) in fit.items()]
        values = np.array([d+change, p+change, t+change, t, t+change*max(slope, 0.),
                           d+correction, p+correction, t+correction])
        predictions[k][:, held] = values
        coef, levels = fit[5]
        trend = levels[k] + x[k, :, :, 1:] @ coef
        lower = trend - slope*(POWERS[b]-POWERS[a])/2
        tx, rx, test_rx = anchor_controls(y[k, a], lower, s, held)
        site[k][:, held] = np.where(test_rx, [t+correction+tx, t+correction+tx+rx], np.nan)
        detail.append(dict(channel=channel, mask=mask, train_links=int(pairs[k].sum()),
                           pilots=np.column_stack((s+1, r+1)).tolist(),
                           valid_pilots=int(np.isfinite(differences).sum()),
                           nominal_shift=float(change), pilot_shift=float(correction),
                           slope=float(slope)))
    record = dict(held_nodes=(np.flatnonzero(held)+1).tolist(), held_power=int(POWERS[index]),
                  fit={w: dict(coef=c.tolist(), levels=l.tolist()) for w, (c, l) in fit.items()},
                  radio=detail)
    return predictions, site, record


def power_response(y):
    shifts = {}
    for (channel, mask), observed in zip(RADIOS, y):
        complete = observed[:, np.isfinite(observed).all(0)]
        shifts[f"{channel}/{mask}"] = dict(
            common_links=complete.shape[1],
            median_change_db={f"{POWERS[a]}-{POWERS[b]}": float(np.median(complete[b]-complete[a]))
                              for a, b in ((0, 1), (1, 2), (0, 2))})
    return shifts


def run(directory, output):
    y, hashes = load(directory)
    design = {c: setup(c) for c in (1, 11)}
    x = np.array([design[c] for c, _ in RADIOS])
    pred = np.full((len(MODELS), *y.shape), np.nan)
    site = np.full((2, *y.shape), np.nan)
    records = []
    for region in np.unique(REGION):
        ids = np.flatnonzero(REGION == region)
        for index in range(len(POWERS)):
            values, extra, record = fold(x, y, region, index)
            pred[:, :, index][:, :, ids] = values.swapaxes(0, 1)[:, :, ids]
            site[:, :, index][:, :, ids] = extra.swapaxes(0, 1)[:, :, ids]
            records.append(record)

    ok = np.isfinite(y)
    if not np.isfinite(pred[:, ok]).all():
        raise ValueError("some observed links have no prediction")
    k, j, s, r = np.nonzero(ok)
    target, estimate = y[ok], pred[:, ok]
    c, m = np.array(RADIOS)[k].T
    power = POWERS[j]
    output.mkdir(parents=True, exist_ok=True)
    with (output/"links.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["channel", "mask", "setting_dbm", "tx", "rx", "rssi_dbm",
                         *MODELS, "tx_pilot", "tx_rx_pilot"])
        writer.writerows(zip(c, m, power, s+1, r+1, target, *estimate, *site[:, ok]))

    def describe(use):
        return {name: score(target[use], column[use]) for name, column in zip(MODELS, estimate)}

    missing = ~ok & ~np.eye(len(XY), dtype=bool)
    use = ok & np.isfinite(site).all(axis=0)
    endpoint = dict(nominal=score(y[use], pred[2][use]), external=score(y[use], pred[-1][use]),
                    tx=score(y[use], site[0][use]), tx_rx=score(y[use], site[1][use]))
    return dict(folds=records, sha256=hashes, observed=int(ok.sum()), missing=int(missing.sum()),
                power_response=power_response(y), calibrated_endpoints=endpoint,
                missing_predicted_weak={name: int((v[missing] < -75).sum()) for name, v in zip(MODELS, pred)},
                overall=describe(np.ones(len(s), dtype=bool)),
                by_power={int(p): describe(power == p) for p in POWERS},
                by_region={int(a): describe(REGION[s] == a) for a in np.unique(REGION)},
                by_radio={f"{ch}/{mask}": describe((c==ch)&(m==mask)) for ch, mask in RADIOS},
                by_tx={int(a+1): describe(s == a) for a in np.unique(s)},
                paired_pilot_minus_nominal=paired_mae(target, estimate[2], estimate[-1], s))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = run(args.source, args.output)
    (args.output / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
