"""Read-only check of archived cohorts, not a predictor or an input to navigation."""
from collections import Counter
import csv
import gzip
import json
import math
from statistics import median

from wifinav_collect import check, verified, load, ROOT, WARMUP
from wifinav_v2_references import references

U = ROOT/"runtime/diagnostics"
H = U/"robot_frontier_cnn_20261208"
FIT = H/"transformer_postwarm01"


def drift(folder, keys, predictions=None):
    """Join the actual fit/evaluation keys to archived radio coordinates and executed poses."""
    specs = load(folder/"manifest.json")["cases"]
    by_task = {}
    for key,step,index in keys:
        by_task.setdefault(key,[]).append((step,index))
    by_gap = {"over20cm":Counter(),"other":Counter()}
    gaps, impacted, history, nearest_bad = [], set(), 0, 0
    for key,rows in by_task.items():
        spec = specs[key]
        data = load(verified(ROOT/spec["asset"],spec["assets_sha256"]))
        trace = data["trace"]
        q = data["geometry"]["tasks"][0]["start_rotation"]
        yaw = 2*math.atan2(q[1],q[3])
        s,c = math.sin(yaw),math.cos(yaw)
        x0,_,z0 = trace["positions"][0]
        for name,sha in spec.get("artifact_sha256",{}).items():
            verified(folder/name,sha)
        packets = load(folder/f"{key}.rx.json")
        error = {}
        for step,(f,left),_ in packets:
            x,_,z = trace["positions"][step]
            error[step] = math.hypot(x0-s*f-c*left-x,z0-c*f+s*left-z)
        labels = {(t,j):v for t,j,v,_ in load(folder/f"{key}.labels.json")}
        queries = {}
        with gzip.open(folder/f"{key}.maps.gz","rt") as frames:
            for line in frames:
                t,_,view = json.loads(line)
                for j,point in enumerate(view["frontier_xy"]):
                    queries[t,j] = point
        for t,j in rows:
            check(labels[t,j] is not None, "Scored missing label")
            gaps.append(error[t])
            if error[t] > .2:
                impacted.add(key)
            # Was any available packet position wrong, even if the agent later returned?
            observed = [(i,xy) for i,xy,r in packets if i<=t and r is not None]
            if observed:
                history += int(any(error[i]>.2 for i,_ in observed))
                query = queries[t,j]
                i,_ = min(observed,key=lambda p:math.dist(query,p[1]))
                nearest_bad += int(error[i]>.2)
            if predictions is not None:
                r = predictions[key,t,j]
                check(r["truth"] == labels[t,j] and r["query"] == queries[t,j], "Prediction mismatch")
                stats = by_gap["over20cm" if error[t]>.2 else "other"]
                stats["rows"] += 1
                for model in ("cnn","transformer"):
                    pred = r[model]
                    stats[model+"_hit3"] += int(pred is not None and abs(pred-r["truth"])<=3)
                    stats[model+"_hit5"] += int(pred is not None and abs(pred-r["truth"])<=5)
                pred = r["transformer"]
                if r["truth"] < -75:
                    stats["severe"] += 1
                    stats["miss"] += int(pred is not None and pred>=-75)
                    stats["abstain"] += int(pred is None)
    return dict(by_gap=by_gap if predictions is not None else None,tasks=len(by_task), scenes=len({specs[k]["scene"] for k in by_task}),
                rows=len(gaps),over20cm=sum(g>.2 for g in gaps),over1m=sum(g>1 for g in gaps),
                affected_tasks=len(impacted),history_over20cm=history,nearest_over20cm=nearest_bad,
                median_m=median(gaps),max_m=max(gaps))


def archive():
    root = U/"objectnav_vlfm_20261129_val957"
    summary = load(root/"summary.json")
    seen, success = set(),0
    for scene,sha in summary["scene_result_sha256"].items():
        for row in load(verified(root/"scenes"/scene/"results.json",sha)):
            check(row["track"]=="no_signal" and row["scene"]==scene, "Unexpected baseline")
            key = (scene,row["trace"]["source_row"])
            check(key not in seen, "Repeated task")
            seen.add(key)
            success += row["navigation"]["success"]
    check((len(seen),success)==(summary["all"]["episodes"],summary["all"]["successes"]), "Summary")
    ap = load(U/"objectnav_robot_ap_20261208/replay01/results.json")
    ap_checks = {}
    for label in ("25","final"):
        outcomes = Counter()
        for case in ap["cases"]:
            step = str(case["last"]) if label=="final" else label
            errors = [case[k][step]["error_m"] for k in ("actions","ideal_relative_pose")]
            outcomes["/".join("none" if e is None else "hit" if e<=2 else "far" for e in errors)] += 1
        ap_checks[label] = outcomes
    early = U/"objectnav_rssi_unknown_scale_20261205/attempt04"
    early_result = load(verified(early/"summary.json",load(early/"audit.json")["summary_sha256"]))
    trials = list(early_result["cases"].values())
    numeric = U/"objectnav_frontier_numeric_20261204/development01"
    with (numeric/"features.csv").open(encoding="utf-8-sig") as f:
        points = list(csv.DictReader(f))
    check(len(points)==load(numeric/"protocol.json")["count"],"Numeric pilot count")
    return dict(numeric=[len(points),len({r["case"] for r in points}),len({r["scene"] for r in points})],baseline=[len(seen),success],ap=ap_checks,early=[len(trials),sum(t["frames"] for t in trials),
                max(t["pose_drift_m"] for t in trials)],reference_counts={
                    split:sum(1 for _ in references(split)) for split in ("train","val")})


def main():
    folder = H/"scale01"
    meta = load(FIT/"training.json")
    verified(folder/"manifest.json",meta["manifest_sha"])
    delta = load(H/"delta_fit01/metadata.json")
    check((delta["fit_sha"],delta["cal_sha"]) == (meta["fit_rows_sha"],meta["calibration_rows_sha"]),
          "Delta uses different input rows")
    original = load(verified(folder/"model/fit_rows.json",meta["original_fit_rows_sha"]))
    train = load(verified(FIT/"fit_rows.json",meta["fit_rows_sha"]))
    check(sorted(train)==sorted(k for k in original if k[1]>=WARMUP), "Training keys")
    calibration = load(verified(FIT/"calibration_rows.json",meta["calibration_rows_sha"]))
    result = dict(original=drift(folder,original),train=drift(folder,train),calibration=drift(folder,calibration))
    for split,run in [("previous","distance_holdout01"),("holdout","transformer_holdout01")]:
        rows = load(FIT/(split+".predictions.json"))
        keys = [(r["case"],r["step"],r["ordinal"]) for r in rows if r["truth"] is not None]
        lookup = {(r["case"],r["step"],r["ordinal"]):r for r in rows}
        check(len(lookup)==len(rows), "Duplicate prediction keys")
        result[split] = drift(H/run,keys,lookup)
    result.update(archive())
    print(json.dumps(result,allow_nan=False))


if __name__ == "__main__":
    main()
