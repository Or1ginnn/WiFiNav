#!/usr/bin/env python3
"""Apply episode-scoped AP tracking to frozen chronological CSI fits."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median

from objectnav_receiver_v2 import APTrack


def metrics(errors):
    returned = [err for err in errors if err is not None]
    return {
        "eligible": len(errors), "returned": len(returned),
        "within_2m": sum(err <= 2. for err in returned),
        "over_2m": sum(err > 2. for err in returned),
        "max_m": max(returned, default=None), "median_m": median(returned) if returned else None,
    }


def score(timeline, truth, checkpoints):
    tracker = APTrack()
    result = {}
    snapshots, persisted = defaultdict(list), defaultdict(list)
    for row in timeline:
        step = row["step"]
        old = row["released_xz"]
        current = tracker.update(step, old, row["details"])
        retained = current["point_xz"]
        current["error_m"] = math.dist(retained, truth) if retained is not None else None
        old_error = math.dist(old, truth) if old is not None else None
        persisted["v2"].append(old_error)
        persisted["tracked"].append(current["error_m"])
        if step in checkpoints:
            result[str(step)] = current
            for stage in (["final", str(step)] if step == checkpoints[-1] else [str(step)]):
                snapshots[stage].append((old_error, current["error_m"]))
    if len(result) != len(checkpoints):
        raise ValueError("Missing checkpoint result")
    return result, snapshots, persisted


def audit(source, output):
    raw = source.read_bytes()
    inputs = json.loads(raw)
    cases = []
    stats, series = defaultdict(list), defaultdict(list)
    keys = set()
    for case in inputs["cases"]:
        key = (case["cohort"], case["case"])
        if key in keys or case["checkpoints"][-1] != case["last"]:
            raise ValueError(f"Invalid replay case: {key}")
        keys.add(key)
        result, summary, streams = score(case["timeline"], case["truth_xz"], case["checkpoints"])
        cases.append({k: case[k] for k in ("cohort", "case", "scene", "last", "truth_xz", "observation_sha256")}
                     | {"checkpoints": result})
        for stage, values in summary.items():
            stats[key[0], stage].extend(values)
        for version, values in streams.items():
            series[key[0], version].extend(values)
    cohorts = sorted({cohort for cohort, _ in keys})
    summary = {}
    for cohort in cohorts:
        summary[cohort] = {stage: {"v2": metrics([p[0] for p in stats[cohort, stage]]),
                                    "tracked": metrics([p[1] for p in stats[cohort, stage]])}
                           for stage in ("25", "50", "final")}
        summary[cohort]["all_invocations"] = {mode: metrics(series[cohort, mode]) for mode in ("v2", "tracked")}
    with output.open("x", encoding="utf-8") as f:
        json.dump({
            "candidate_sha256": sha256(raw).hexdigest(), "source_experiments": inputs["sources"],
            "settings": {"agreement_m": APTrack.AGREEMENT_M, "min_confirmation_score": APTrack.MIN_CONFIRMATION_SCORE},
            "cases": cases, "summary": summary,
        }, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidates", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    audit(args.candidates, args.output)
