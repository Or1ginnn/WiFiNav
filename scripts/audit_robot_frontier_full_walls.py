"""Matched path-loss residuals with observed obstacles or complete structural geometry."""
import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from audit_objectnav_ap_local_map import ObservedMap
from audit_objectnav_ap_reproduction import StructuralRays
from audit_objectnav_frontier_prediction import commit, digest, verified_json, write
from pilot_robot_frontier_data import inputs

METHODS = ("local_walls", "full_walls")
MIN_STEP = 20
WEAK_DBM = -75


def key(row):
    return row["case"], row["step"], row["ordinal"]


def case_rows(root, case, candidates, walls, prior):
    spec, geom, trace = inputs(root, case)
    floor = geom["floors"][spec["floor"]]
    ap, = floor["candidates"]
    start = np.asarray(trace["positions"][0])
    rotation = Rotation.from_quat(geom["tasks"][0]["start_rotation"])
    ap_local = -rotation.inv().apply(np.asarray(ap["xyz"])-start)[[2, 0]]
    history = json.loads((root/f"{case}.rx.json").read_text())
    valid = [(step, xy) for step,xy,rssi in history if rssi is not None]
    world = {(t,n): xyz for t,n,xyz,ok in json.loads((root/f"{case}.eval.json").read_text())["checks"] if ok}
    with gzip.open(root/f"{case}.maps.gz","rt") as fp:
        snapshots = {step:view for step,_,view in map(json.loads,fp) if step >= MIN_STEP}

    # Preserve the physical position associated with each received packet.
    addresses = sorted({tuple(world[r["step"],r["ordinal"]]) for r in candidates} |
                       {tuple(trace["positions"][t]) for t,_ in valid})
    _, rays = walls.links(ap["xyz"], np.asarray(addresses))
    complete = {xyz:len(groups) for xyz,groups in zip(addresses,rays)}

    def distance_prior(xy):
        distance = np.linalg.norm(np.asarray(xy)-ap_local, axis=-1)
        return prior["intercept"] + prior["slope"] * np.log10(np.maximum(1.,distance))

    rows = []
    for row in candidates:
        step, ordinal = row["step"], row["ordinal"]
        query = np.asarray(row["query"])
        xyz = np.asarray(world[step,ordinal])
        local_query = -rotation.inv().apply(xyz-start)[[2, 0]]
        if not np.allclose(query,local_query,atol=1e-5):
            raise ValueError(f"Query coordinate mismatch {case}/{step}/{ordinal}")
        prefix = [(t,xy,rssi) for t,xy,rssi in history if t <= step and rssi is not None]
        if not prefix:
            rows.append({**row, "base":None})
            continue
        closest = min(prefix,key=lambda p: np.linalg.norm(np.asarray(p[1])-query))
        packet_step, packet_xy, packet_rssi = closest
        packet_xyz = tuple(trace["positions"][packet_step])
        view = snapshots[step]
        observed = ObservedMap(view)
        receiver_xz = -np.asarray([query,packet_xy])[:,::-1]
        counts, unknown = observed.trace(-ap_local[None,::-1], receiver_xz)
        count_q, count_rx = (int(v) for v in counts[0])
        full_q, full_rx = complete[tuple(xyz)], complete[packet_xyz]
        base = float(distance_prior(query) + packet_rssi - distance_prior(packet_xy))
        rows.append({**row,"base":base,"packet_step":packet_step,"packet_rssi":packet_rssi,
                     "local_counts":[count_q,count_rx],"local_unknown_m":unknown[0].tolist(),
                     "full_counts":[full_q,full_rx]})
    return rows


def extract(source, candidates, prior):
    grouped = defaultdict(list)
    for row in candidates:
        grouped[row["case"]].append(row)
    by_scene = defaultdict(list)
    specs = json.loads((source/"manifest.json").read_text())["cases"]
    for case in grouped:
        by_scene[specs[case]["scene"]].append(case)
    for scene,cases in sorted(by_scene.items()):
        first = inputs(source,cases[0])[1]
        walls = StructuralRays(first)
        for case in cases:
            yield from case_rows(source,case,grouped[case],walls,prior)
        print(scene,len(cases),"wall comparisons",flush=True)


def fit(rows, count_name):
    valid = [r for r in rows if r["base"] is not None]
    x = np.array([r[count_name][0]-r[count_name][1] for r in valid])
    y = np.array([r["truth"]-r["base"] for r in valid])
    # The fitted shared loss is nonnegative. Retain the same intercept and Huber recipe.
    coef = least_squares(lambda p: p[0]-p[1]*x-y, [0.,2.], bounds=([-np.inf,0.],np.inf),
                         loss="huber", f_scale=3.)
    return coef.x.tolist()


def snapshot_selected(source, fit_keys):
    grouped = defaultdict(set)
    for case,t,n in fit_keys:
        grouped[case].add((t,n))
    for case,keys in grouped.items():
        with gzip.open(source/f"{case}.maps.gz","rt") as fp:
            snapshots = {t:view for t,_,view in map(json.loads,fp) if t >= MIN_STEP}
        labels = {(t,n):v for t,n,v,_ in json.loads((source/f"{case}.labels.json").read_text())}
        for t,n in sorted(keys):
            yield dict(case=case,step=t,ordinal=n,query=snapshots[t]["frontier_xy"][n],truth=labels[t,n])


def report(rows, fields):
    scores = {}
    for f in fields:
        known = [r for r in rows if r[f] is not None]
        scores[f] = dict(known=len(known), hit3=sum(abs(r[f]-r["truth"])<=3 for r in known),
                         hit5=sum(abs(r[f]-r["truth"])<=5 for r in known),
                         false_safe=sum(r["truth"] < WEAK_DBM <= r[f] for r in known),
                         false_weak=sum(r[f] < WEAK_DBM <= r["truth"] for r in known))
    return scores


def main(base, out):
    training = base/"scale01"
    holdout = base/"transformer_holdout01"
    frozen = base/"transformer_postwarm01"
    fit_path = frozen/"fit_rows.json"
    fit_keys = verified_json(fit_path,"29381097653a6773ab84e696182eaf7f2d8d7f4c752dc8978b5664de0163d1f2")
    previous = json.loads((frozen/"holdout.predictions.json").read_text())
    unique = {}
    for row in previous:
        cell = tuple(round(value/.2) for value in row["query"])
        unique.setdefault((row["case"],cell),row)
    target = {key(r) for r in unique.values() if r["truth"] is not None and
              r["transformer"] is not None and r["truth"] < WEAK_DBM <= r["transformer"]}
    if len(fit_keys)!=4049 or len(target)!=17 or min(t for _,t,_ in fit_keys)<MIN_STEP:
        raise ValueError("Frozen cohort changed")
    out.mkdir()
    prior = json.loads((frozen/"training.json").read_text())["distance_prior"]
    train_rows = list(extract(training,snapshot_selected(training,fit_keys),prior))
    if len(train_rows)!=4049 or any(r["base"] is None for r in train_rows):
        raise ValueError("All frozen training rows must have matched packets")
    models = {name:fit(train_rows,count) for name,count in zip(METHODS,("local_counts","full_counts"))}
    write(out/"training.json",dict(commit=commit(), fit_rows=digest(fit_path), models=models, distance_prior=prior))
    rows = list(extract(holdout,[r for r in previous if r["truth"] is not None],prior))
    for row in rows:
        row["target_17"] = key(row) in target
        for name,count in zip(METHODS,("local_counts","full_counts")):
            bias,loss = models[name]
            row[name] = None if row["base"] is None else row["base"]+bias-loss*(row[count][0]-row[count][1])
    target_rows = [r for r in rows if r["target_17"]]
    location_keys = {key(r) for r in unique.values()}
    fields = ("transformer","base",*METHODS)
    write(out/"predictions.json",rows)
    summary = dict(cases17=target_rows,models=models,train_manifest=digest(training/"manifest.json"),
        eval_manifest=digest(holdout/"manifest.json"), source_predictions=digest(frozen/"holdout.predictions.json"),
        scores=report(rows,fields), unique=report([r for r in rows if key(r) in location_keys],fields),
        targeted=report(target_rows,fields))
    write(out/"summary.json",summary)
    print(json.dumps(summary["targeted"]),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    main(args.base,args.out)
