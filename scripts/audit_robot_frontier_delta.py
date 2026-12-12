"""Fit paired dBm corrections on frozen labels, and evaluate on the two archived scene groups."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor

from audit_robot_frontier_transformer_csi import CAL_SHA, FIT_SHA, TRIALS, key
from pilot_robot_distance_prior import digest
from pilot_robot_frontier_train import SEED, first_per_cell, metrics, read, save
from pilot_robot_frontier_transformer import Snapshot, TRAIN_SHA, matched_bearings
from robot_frontier_delta import History, METHODS

PARAMS = dict(loss="absolute_error", learning_rate=.06, max_iter=100, max_leaf_nodes=12,
              min_samples_leaf=35, l2_regularization=1., early_stopping=False, random_state=SEED)


def collect(base, rx, source, split, selected, hashes):
    data = base/source
    history = base/"csi1209b" if source == "scale01" else base/"transformer_csi_replay01"/source
    rows, examples = [], []
    for case, spec in read(data/"manifest.json")["cases"].items():
        if spec["split"] != split or (selected is not None and case not in selected):
            continue
        apfile = rx/source/f"{case}.ap.json"
        anglefile = history/f"{case}.csi.json"
        packetfile = data/f"{case}.rx.json"
        labelfile = data/f"{case}.labels.json"
        mapfile = data/f"{case}.maps.gz"
        for f in (apfile, anglefile, packetfile, labelfile, mapfile):
            hashes[str(f)] = digest(f)
        est = read(apfile)
        if est["rx_sha"] != hashes[str(packetfile)]:
            raise ValueError("Changed packet history")
        packets = read(packetfile)
        bearings = matched_bearings(packets, anglefile)
        labels = {(t, n): (v, why) for t, n, v, why in read(labelfile)}
        h = History()
        with gzip.open(mapfile, "rt") as stream:
            for line, (t, pos, db), ap in zip(stream, packets, est["estimates"], strict=True):
                step, robot, view = json.loads(line)
                if step != t or not np.allclose(pos, robot, rtol=0, atol=1e-6):
                    raise ValueError("Receiver and map disagree")
                h.observe(t, pos, db, bearings[t] if ap["matched"] else None, ap)
                if t < 20:
                    continue
                chosen = [(n, xy) for n, xy in enumerate(view["frontier_xy"])
                          if selected is None or (t, n) in selected[case]]
                if not chosen:
                    continue
                frame = h.frame(Snapshot(view))
                for n, xy in chosen:
                    values = frame.encode(xy) if frame else None
                    truth, reason = labels[t, n]
                    row = dict(case=case, step=t, ordinal=n, query=xy, scene=spec["scene"],
                               truth=truth, reason=reason, status=ap["status"],
                               distance=float(np.linalg.norm(np.subtract(xy, pos))),
                               nearest=values["A"][1][7] if values else None)
                    row.update(dict.fromkeys(METHODS))
                    if values:
                        examples.append((len(rows), values))
                    rows.append(row)
    return rows, examples


def matrix(examples, name):
    bases, features = zip(*(entry[name] for i, entry in examples))
    x = np.array(features)
    if not np.isfinite(x).all():
        raise ValueError("Non-finite inputs")
    return np.array(bases), x


def predict(rows, examples, models):
    for name, model in models.items():
        base, x = matrix(examples, name)
        output = base + model.predict(x)
        for (i, _), b, value in zip(examples, base, output):
            rows[i][name] = float(value)
            rows[i]["anchor_"+name] = float(b)


def score(rows):
    valid = [r for r in rows if r["truth"] is not None and r["A"] is not None]
    strong = [r for r in valid if r["truth"] >= -75]
    weak = [r for r in valid if r["truth"] < -75]
    result = {}
    for m in METHODS:
        s = metrics(rows, m)
        if len(valid) != s["emitted"]:
            raise ValueError("Different output coverage")
        if strong:
            threshold = sorted(r[m] for r in strong)[len(strong)//10]
            s["at10"] = dict(threshold=threshold, false_weak=sum(r[m]<threshold for r in strong),
                             false_safe=sum(r[m]>=threshold for r in weak), strong=len(strong), weak=len(weak))
        result[m] = s
    return result


def frozen(path, sha):
    if digest(path) != sha:
        raise ValueError(f"Changed input {path}")
    return read(path)


def controls(rx, src):
    files = sorted((rx/src).glob("*.control.json"))
    rows = [r for path in files for r in read(path) if r[0] >= 20 and r[5]]
    result = {}
    for name, i, j in (("noise",1,2), ("orientation",2,3), ("height",3,4), ("total",1,4)):
        errors = [abs(r[i]-r[j]) for r in rows if r[i] is not None and r[j] is not None]
        result[name] = dict(n=len(errors), hit3=sum(e<=3 for e in errors), mae=float(np.mean(errors)),
                            lost=sum(r[i] is not None and r[j] is None for r in rows))
    return result


def main(base, rx, out):
    out.mkdir()
    frozen_dir = base/"transformer_postwarm01"
    replay = read(rx/"config.json")
    assert len(read(rx/"done.json")) == 29
    for source, sha in [("scale01", TRAIN_SHA)]+[(src, sha) for _, src, sha in TRIALS]:
        assert digest(base/source/"manifest.json") == replay["sources"][source] == sha
    hashes, sets, scenes = {}, {}, set()
    for split, filename, sha, n in (("train","fit_rows",FIT_SHA,4049),
                                    ("calibration","calibration_rows",CAL_SHA,71)):
        keys = frozen(frozen_dir/f"{filename}.json", sha)
        selected = {}
        for case, t, k in keys:
            selected.setdefault(case, set()).add((t,k))
        rows, examples = collect(base, rx, "scale01", split, selected, hashes)
        assert len(rows) == len(examples) == n and min(r["step"] for r in rows) >= 20
        assert {key(r) for r in rows} == set(map(tuple, keys))
        group = {r["scene"] for r in rows}
        assert scenes.isdisjoint(group)
        scenes.update(group)
        sets[split] = rows, examples
    training, tr = sets["train"]
    target = np.array([training[i]["truth"] for i, _ in tr])
    assert np.isfinite(target).all()
    models, weights = {}, {}
    for name in METHODS:
        base_db, features = matrix(tr, name)
        model = HistGradientBoostingRegressor(**PARAMS).fit(features, target-base_db)
        models[name] = model
        path = out/f"{name}.joblib"
        joblib.dump(model, path)
        weights[name] = digest(path)
    cal, ca = sets["calibration"]
    predict(cal, ca, models)
    save(out/"calibration.json", cal)
    # This is descriptive reliability from a small calibration set, not a personal probability.
    reliability = {}
    for tag, close in [("near", True), ("far", False)]:
        group = [r for r in cal if (r["nearest"] <= 2) == close]
        reliability[tag] = score(group)
    save(out/"calibration_report.json", reliability)
    all_rows = []
    for label, source, sha in TRIALS:
        rows, examples = collect(base, rx, source, "new", None, hashes)
        group = {r["scene"] for r in rows}
        assert scenes.isdisjoint(group)
        scenes.update(group)
        previous = read(base/"transformer_csi_fit01"/f"{label}.predictions.json")
        for r, old in zip(rows, previous, strict=True):
            assert (key(r),r["truth"],r["query"]) == (key(old),old["truth"],old["query"])
            assert (old["rssi"] is None) == (r["nearest"] is None)
        predict(rows, examples, models)
        for r in rows:
            r["calibration_band"] = None if r["nearest"] is None else ("near" if r["nearest"]<=2 else "far")
        save(out/f"{label}.predictions.json", rows)
        save(out/f"{label}.json", dict(records=score(rows), unique=score(first_per_cell(rows)),
                                        controls=controls(rx,source)))
        all_rows.extend(rows)
    assert len(all_rows) == len(set(map(key, all_rows))) == 4140
    reports = dict(records=score(all_rows), unique=score(first_per_cell(all_rows)))
    for status in ("confirmed","provisional","unavailable"):
        reports[status] = score([r for r in all_rows if r["status"] == status])
    for k, limit in (("within1",1),("within2",2)):
        reports[k] = score([r for r in all_rows if r["distance"] <= limit])
    reports["scenes"] = {s:score([r for r in all_rows if r["scene"] == s])
                         for s in sorted({r["scene"] for r in all_rows})}
    save(out/"report.json", reports)
    save(out/"metadata.json", dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
         replay=replay, parameters=PARAMS, fit_sha=FIT_SHA, cal_sha=CAL_SHA, sklearn=sklearn.__version__,
         weights=weights, train=len(tr), calibration=len(ca), inputs=hashes,
         ap_status=Counter(r["status"] for r in all_rows if r["truth"] is not None)))
    for m, item in reports["records"].items():
        print(m, item, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "rx", "out"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    main(args.base, args.rx, args.out)
