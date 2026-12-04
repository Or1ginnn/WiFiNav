#!/usr/bin/env python3
"""Freeze a repair on development before reading disjoint held-out features."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean

from audit_objectnav_frontier_prediction import commit, digest, verified_json, write
from audit_objectnav_rssi_wall_match import DEVELOPMENT_SCENES, DIAGNOSED_SCENES, HOLDOUT_SCENES, KEY, predictions
from audit_objectnav_rssi_wall_repair import read_rows, save_rows
from objectnav_rssi_wall_protection import REPAIRS, TOLERANCE_DB, repaired_forecasts

METHODS_BEFORE = ("legacy", "bridge")


def dataset(folder):
    protocol = json.loads((folder / "protocol.json").read_bytes())
    table = folder / "features.csv"
    assert digest(table) == protocol["feature_sha256"]
    rows = read_rows(table)
    assert len(rows) == len({(r["case"], r["step"], r["candidate"]) for r in rows})
    return rows, protocol


def collect(rows, methods):
    output = []
    for row in rows:
        initial = predictions(row)
        legacy, old_insufficient = initial["legacy"]
        prev, insufficient = initial["bridge"]
        values = {"legacy": legacy, "bridge": prev}
        values.update(repaired_forecasts(row, legacy, prev, insufficient))
        output.append({**{k: row[k] for k in KEY}, "legacy_insufficient": old_insufficient,
                       "repair_insufficient": insufficient, **{m: values[m] for m in methods}})
    return output


def metrics(rows, method):
    error = [abs(float(r["truth_dbm"]) - r[method]) for r in rows]
    initial = [abs(float(r["truth_dbm"]) - r["legacy"]) for r in rows]
    n = len(rows)
    return {"count": n, "within_3": sum(e <= TOLERANCE_DB for e in error),
            "within_5": sum(e <= 5.0 for e in error), "mae_db": mean(error),
            "insufficient": sum(r["legacy_insufficient" if method == "legacy" else "repair_insufficient"] for r in rows),
            "gain_3": sum(a > TOLERANCE_DB >= b for a, b in zip(initial, error)),
            "loss_3": sum(b > TOLERANCE_DB >= a for a, b in zip(initial, error)),
            "gain_5": sum(a > 5.0 >= b for a, b in zip(initial, error)),
            "loss_5": sum(b > 5.0 >= a for a, b in zip(initial, error))}


def summarize(rows, methods):
    scenes = defaultdict(list)
    unique = {}
    for row in rows:
        scenes[row["scene"]].append(row)
        unique.setdefault((row["case"], row["x"], row["z"]), row)
    result = {}
    for name, group in {"all": rows, "first_coordinate": list(unique.values()), **scenes}.items():
        result[name] = {method: metrics(group, method) for method in methods}
    return result


def selection_identity(development):
    return {"development_protocol_sha256": digest(development / "protocol.json"),
            "script_sha256": digest(Path(__file__)),
            "predictor_sha256": digest(Path(__file__).with_name("objectnav_rssi_wall_protection.py")),
            "execution_commit": commit()}


def development(folder, target):
    rows, _ = dataset(folder)
    assert len(rows) == 4275 and {r["scene"] for r in rows} == DEVELOPMENT_SCENES
    methods = (*METHODS_BEFORE, *REPAIRS)
    data = collect(rows, methods)
    scores = summarize(data, methods)
    assert scores["all"]["legacy"]["within_3"] == 2191
    assert scores["all"]["bridge"]["within_3"] == 2511
    order = sorted(DEVELOPMENT_SCENES)

    def rank(method):
        # Equal scene weight keeps repeated examples in one floor from deciding the rule.
        rates = [scores[s][method]["within_3"] / scores[s][method]["count"] for s in order]
        return (mean(rates), scores["first_coordinate"][method]["within_3"],
                scores["all"][method]["within_5"])

    selected = max(REPAIRS, key=rank)
    target.mkdir()
    save_rows(target / "predictions.csv", data)
    write(target / "summary.json", scores)
    write(target / "frozen.json", {**selection_identity(folder), "method": selected,
          "scenes": order, "selection": "Mean scene-specific ±3 dB rate, then unique ±3, then pooled ±5.",
          "summary_sha256": digest(target / "summary.json")})
    print(json.dumps({"selected": selected, "all": scores["all"]}), flush=True)


def external(cohort, folder, source, selection, target):
    fixed = json.loads(selection.read_bytes())
    assert all(fixed[k] == v for k, v in selection_identity(folder).items())
    assert fixed["method"] in REPAIRS
    rows, protocol = dataset(source)
    actual = {r["scene"] for r in rows}
    if cohort == "regression":
        assert actual == HOLDOUT_SCENES and len(rows) == 484
    else:
        assert not actual & (DEVELOPMENT_SCENES | DIAGNOSED_SCENES | HOLDOUT_SCENES)
        manifest = verified_json(source / "manifest.json", protocol["manifest_sha256"])
        assert actual <= set(manifest["scenes"]) and len(manifest["scenes"]) == 5
    methods = (*METHODS_BEFORE, fixed["method"])
    scored = collect(rows, methods)
    result = summarize(scored, methods)
    target.mkdir()
    save_rows(target / "predictions.csv", scored)
    write(target / "summary.json", result)
    write(target / "protocol.json", {"commit": commit(), "cohort": cohort, "scenes": sorted(actual),
          "source_protocol_sha256": digest(source / "protocol.json"), "selection_sha256": digest(selection),
          "methods": methods})
    print(json.dumps(result["all"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("development", "regression", "fresh"))
    parser.add_argument("development", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    if args.mode == "development":
        development(args.development, args.output)
    elif args.source is None or args.selection is None:
        parser.error("External evaluation needs --source and --selection")
    else:
        external(args.mode, args.development, args.source, args.selection, args.output)
