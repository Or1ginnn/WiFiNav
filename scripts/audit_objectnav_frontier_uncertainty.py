#!/usr/bin/env python3
"""Measure three-way RSSI decisions on archived VLFM frontier endpoints."""
import argparse
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA = {
    "frontiers": "9a133432e6be7109cfb5de389e9879116544743aa5dd1a4aed4c47ea8ddaaf89",
    "local_evidence": "52721b2fad8cf4b5b7e3aa0f5ed1c05a75344cc3bca1aa6d4ffa531ca089cd73",
}
THRESHOLD_DBM = -75.
DISTANCE_SCALE_M = 1.5
TARGETS = (90, 75, 60)


def read_verified(path, name, encoding):
    data = path.read_bytes()
    if sha256(data).hexdigest() != SOURCE_SHA[name]:
        raise ValueError(f"Frozen input changed: {path}")
    return data.decode(encoding)


def load_rows(frontiers, local_evidence):
    source = json.loads(read_verified(local_evidence, "local_evidence", "utf-8"))
    evidence = {(task["case"], d["step"], index): candidate
                for task in source["tasks"] for d in task["decisions"]
                for index, candidate in enumerate(d["candidates"], 1)}
    assert source["threshold_dbm"] == THRESHOLD_DBM
    rows = []
    for row in csv.DictReader(read_verified(frontiers, "frontiers", "utf-8-sig").splitlines()):
        key = row["case"], int(row["step"]), int(row["candidate"])
        local = evidence.pop(key)
        assert local["endpoint_xyz"][::2] == [float(row["x"]), float(row["z"])]
        assert local["truth_dbm"] == float(row["truth_dbm"])
        margin = abs(float(row["estimated_ap"]) - THRESHOLD_DBM)
        ap_unknown = float(row["unknown_fraction"]) if row["unknown_fraction"] else 1.
        near = local["nearest_measurement_m"]
        local_unknown = local["mean_unknown_fraction"]
        blocked = local["observed_blocked_links"] / local["support_cells"]
        uncertainty = 1. + near / DISTANCE_SCALE_M + ap_unknown + local_unknown + blocked
        # The archived local-map support queries the original VLFM frontier.
        rows.append({**row, "nearest_history_m": near, "local_unknown": local_unknown,
                     "snap_distance_m": local["snap_distance_m"],
                     "blocked_history_fraction": blocked, "margin": margin, "support_score": margin / uncertainty,
                     "baseline": "safe" if float(row["estimated_ap"]) >= THRESHOLD_DBM else "weak"})
    return rows


def coverage_cutoff(values, percent):
    ordered = sorted(values, reverse=True)
    return ordered[math.ceil(len(ordered) * percent / 100) - 1]


def add_decisions(rows, scenes):
    cutoffs = {}
    for scene in scenes:
        held_out = [row for row in rows if row["scene"] == scene]
        other_scenes = [row for row in rows if row["scene"] != scene]
        cutoffs[scene] = {}
        for target in TARGETS:
            threshold = coverage_cutoff([r["support_score"] for r in other_scenes], target)
            cutoffs[scene][str(target)] = threshold
            method, control = f"support_{target}", f"matched_margin_{target}"
            for row in held_out:
                row[method] = row["baseline"] if row["support_score"] >= threshold else "unknown"
                row[control] = "unknown"
            # The matched comparison uses the same scene-level count retrospectively.
            count = sum(row[method] != "unknown" for row in held_out)
            ranked = sorted(held_out, key=lambda row: -row["margin"])
            for row in ranked[:count]:
                row[control] = row["baseline"]
    return cutoffs


def summarize(rows, method):
    confusion = {actual: dict.fromkeys(("safe", "weak", "unknown"), 0)
                 for actual in ("safe", "weak")}
    for row in rows:
        actual = "weak" if float(row["truth_dbm"]) < THRESHOLD_DBM else "safe"
        confusion[actual][row[method]] += 1
    weak, safe = confusion["weak"], confusion["safe"]
    assert sum(weak.values()) + sum(safe.values()) == len(rows)
    decidable = len(rows) - weak["unknown"] - safe["unknown"]
    return {
        "candidates": len(rows), "decidable": decidable, "coverage": decidable / len(rows) if rows else None,
        "weak_as_safe": weak["safe"], "safe_as_weak": safe["weak"],
        "weak_correct": weak["weak"], "safe_correct": safe["safe"],
        "weak_held": weak["unknown"], "safe_held": safe["unknown"],
    }


def write_json(path, content):
    with path.open("x", encoding="utf-8") as file:
        json.dump(content, file, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
        file.write("\n")


def run(frontiers, local_evidence, output):
    rows = load_rows(frontiers, local_evidence)
    scenes = sorted({row["scene"] for row in rows})
    assert len(rows) == 4719 and len(scenes) == 4 and len({r["case"] for r in rows}) == 17
    protocol = {
        "execution_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_sha256": SOURCE_SHA, "threshold_dbm": THRESHOLD_DBM, "distance_scale_m": DISTANCE_SCALE_M,
        "nominal_percentages": TARGETS, "scenes": scenes, "prediction": "estimated_ap",
        "calibration": "Fit score cutoffs on other scenes' score distribution. No labels used.",
        "comparison": "Retrospective exact per-scene coverage match on absolute RSSI margin. Stable source-order ties.",
    }
    output.mkdir()
    write_json(output / "protocol.json", protocol)
    cutoffs = add_decisions(rows, scenes)
    methods = ("baseline", *(name for p in TARGETS for name in (f"support_{p}", f"matched_margin_{p}")))
    groups = {"all": rows, "through_25": [r for r in rows if int(r["step"]) <= 25],
              "snap_within_5cm": [r for r in rows if r["snap_distance_m"] <= .05],
              **{scene: [r for r in rows if r["scene"] == scene] for scene in scenes},
              **{case: [r for r in rows if r["case"] == case] for case in sorted({r["case"] for r in rows})}}
    summary = {key: {name: summarize(group, name) for name in methods} for key, group in groups.items()}
    assert summary["all"]["baseline"]["weak_as_safe"] == 782
    for scene in scenes:
        for target in TARGETS:
            assert (summary[scene][f"support_{target}"]["decidable"]
                    == summary[scene][f"matched_margin_{target}"]["decidable"])
    write_json(output / "summary.json", {"cutoffs": cutoffs, "metrics": summary})
    with (output / "frontiers.csv").open("x", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({key: summary[key] for key in ("all", "through_25")}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontiers", type=Path, required=True)
    parser.add_argument("--local-evidence", type=Path, required=True)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.frontiers, args.local_evidence, args.output)
