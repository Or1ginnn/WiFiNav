"""Train the same frontier Transformer with the paired radio feature columns masked or visible."""
import argparse
from pathlib import Path
import subprocess

import torch

from pilot_robot_distance_prior import digest
from pilot_robot_frontier_train import SEED, first_per_cell, metrics, read, save
from pilot_robot_frontier_transformer import (
    PacketPredictor, RADIO_DIMS, WARMUP_STEPS, fit_packet_predictor,
    load_examples, predict, tensors,
)

METHODS = ("rssi", "rssi_csi")
FIT_SHA = "29381097653a6773ab84e696182eaf7f2d8d7f4c752dc8978b5664de0163d1f2"
CAL_SHA = "b9d8ea779dbb52947105abab3911d1dd5f0e674bfd9c7033f32bc33ea0fdb13a"
TRIALS = (
    ("previous", "distance_holdout01", "0af46dd87036553c097d56e7342773412ce774e6bcb49e370dab4cc94342734b"),
    ("holdout", "transformer_holdout01", "db2cf8ccdfe491c953bd485b6026f7bc33dae2d875abe75e84060c4bf35037be"),
)


def key(row):
    return row["case"], row["step"], row["ordinal"]


def without_radio(package):
    q, packets, mask, base = package
    packets = packets.clone()
    packets[..., -RADIO_DIMS:] = 0
    return q, packets, mask, base


def new_model(package):
    q, tokens, _, _ = package
    return PacketPredictor(q.size(-1), tokens.size(-1)-RADIO_DIMS, True, RADIO_DIMS)


def prepare(data, split, frozen_rows, history, prior, device):
    expected = [tuple(item) for item in read(frozen_rows)]
    rows, examples, _ = load_examples(data, split, prior, set(expected),
                                     min_step=WARMUP_STEPS, csi_dir=history)
    lookup = {key(rows[e[0]]): e for e in examples}
    if set(lookup) != set(expected) or len(lookup) != len(expected):
        raise ValueError(f"Frozen {split} labels and available radio histories differ")
    ids, package = tensors([lookup[k] for k in expected], device)
    y = torch.tensor([rows[i]["truth"] for i in ids], device=device)
    if not torch.isfinite(y).all():
        raise ValueError("Invalid training or calibration labels")
    return package,y


def matched_false_alarms(rows, fraction):
    """Read the offline ROC at a common false-positive cap on identical emitted points."""
    valid = [r for r in rows if r["truth"] is not None]
    common = [r for r in valid if all(r[m] is not None for m in METHODS)]
    strong = [r for r in common if r["truth"] >= -75]
    weak = [r for r in common if r["truth"] < -75]
    if not strong:
        raise ValueError("Matched false-alarm comparison needs scoreable non-weak points")
    budget = int(len(strong)*fraction)
    results = {}
    for m in METHODS:
        # A tied boundary is handled conservatively. The decision uses a strict less than.
        threshold = sorted(r[m] for r in strong)[budget]
        results[m] = dict(threshold=threshold, false_weak=sum(r[m]<threshold for r in strong),
                          false_safe=sum(r[m]>=threshold for r in weak))
    return dict(fraction=fraction, strong=len(strong), weak=len(weak), budget=budget, results=results,
                weak_abstain=sum(r["truth"] < -75 for r in valid)-len(weak))


def radio_source(path, cases):
    files = {case:digest(path/f"{case}.csi.json") for case in sorted(cases)}
    total,available,masked,mismatch = 0,0,0,0
    for case in files:
        data = read(path/f"{case}.csi.json")
        total += len(data["samples"])
        available += sum(r[2] is not None for r in data["samples"])
        masked += sum(r[2] is None and r[3] for r in data["samples"])
        mismatch += data["availability_differences"]
    return dict(path=str(path), attempts=total, angles=available, masked_received=masked,
                availability_differences=mismatch, sha256=files)


def evaluate(base, out, label, source, expected_digest, prior, models):
    data=base/source
    history=base/"transformer_csi_replay01"/source
    if digest(data/"manifest.json") != expected_digest:
        raise ValueError(f"Evaluation manifest changed for {label}")
    old=read(base/"transformer_postwarm01"/f"{label}.predictions.json")
    rows, examples, check=load_examples(data, "new", prior, min_step=WARMUP_STEPS, csi_dir=history)
    if [(key(r),r["truth"],r["raw_mean"]) for r in rows] != [(key(r),r["truth"],r["raw_mean"]) for r in old]:
        raise ValueError("Paired candidates, labels, or packet history differ")
    ids, package=tensors(examples,"cpu")
    for r in rows:
        r.update(dict.fromkeys(METHODS))
    for i,seq,valid in zip(ids,package[1],package[2]):
        rows[i]["csi_packets"]=int((seq[valid,-RADIO_DIMS]>0).sum())
    for name in METHODS:
        model=new_model(package)
        weights=out/f"{name}.pt"
        if digest(weights) != models[name]["weights"]:
            raise ValueError(f"Weights changed for {name}")
        model.load_state_dict(torch.load(weights,map_location="cpu",weights_only=True))
        comparison=without_radio(package) if name=="rssi" else package
        for i,p in zip(ids,predict(model,comparison).tolist()):
            rows[i][name]=p
    scopes=dict(post=rows,unique=first_per_cell(rows))
    scores={s:{m:metrics(group,m) for m in METHODS} for s,group in scopes.items()}
    matches={s:[matched_false_alarms(group,f) for f in (.05,.10,.15)] for s,group in scopes.items()}
    save(out/f"{label}.predictions.json", rows)
    save(out/f"{label}.report.json",dict(standard=scores, matched=matches, manifest=expected_digest,
         radio=radio_source(history,read(data/"manifest.json")["cases"]), coordinate_check=check))
    print(label,scores["post"],matches["post"][1],flush=True)


def main(base,out,device):
    frozen=base/"transformer_postwarm01"
    fit_rows=frozen/"fit_rows.json"
    cal_rows=frozen/"calibration_rows.json"
    if digest(fit_rows)!=FIT_SHA or digest(cal_rows)!=CAL_SHA:
        raise ValueError("Hot-start training or calibration rows changed")
    src=base/"scale01"
    history=base/"csi1209b"
    prior=read(frozen/"training.json")["distance_prior"]
    tr,y=prepare(src,"train",fit_rows,history,prior,device)
    ca,vy=prepare(src,"calibration",cal_rows,history,prior,device)
    if len(y)!=4049 or len(vy)!=71:
        raise ValueError("Wrong number of frozen training labels")
    out.mkdir()
    models={}
    for m in METHODS:
        torch.manual_seed(SEED)
        model=new_model(tr).to(device)
        X,V=(without_radio(tr),without_radio(ca)) if m=="rssi" else (tr,ca)
        models[m]=fit_packet_predictor(model,X,y,V,vy,out/f"{m}.pt")
    cases={r[0] for f in (fit_rows,cal_rows) for r in read(f)}
    save(out/"training.json",dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
        train_manifest=digest(src/"manifest.json"), fit_sha=FIT_SHA, cal_sha=CAL_SHA, n_train=len(y), n_cal=len(vy),
        min_step=WARMUP_STEPS, distance_prior=prior, models=models, radio=radio_source(history,cases),
        device=device, torch=torch.__version__, seed=SEED))
    for label,source,manifest in TRIALS:
        evaluate(base,out,label,source,manifest,prior,models)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    a=p.parse_args()
    torch.set_num_threads(3)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    main(a.base,a.out,a.device)
