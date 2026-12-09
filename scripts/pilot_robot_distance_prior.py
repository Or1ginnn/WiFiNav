"""Matched test of a train-only log-distance prior and a learned correction."""
import argparse
import hashlib
from pathlib import Path
import subprocess

import numpy as np
import torch
from pilot_robot_frontier_train import (SEED, Predictor, first_per_cell, fit_predictor,
    labeled, load_data, metrics, oracle_ap_coordinates, read, save)

FIT_SHA = "f0bcf9b48aef801310bd7f66880cfdb58ba6b68aed73893405d86158ab53f614"
BASE_SHA = "db9b75e4546de83abba89c497d94b49c207b4fe3bb236d87cc54cde290d77ad0"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fit_curve(distance, truth):
    logd = np.log10(np.maximum(1., np.asarray(distance, dtype=float)))
    slope, _ = np.polyfit(logd, np.asarray(truth), 1)
    slope = min(0., float(slope))
    return float(np.mean(truth - slope*logd)), slope


class DistancePredictor(Predictor):
    def __init__(self, intercept, slope):
        super().__init__(use_ap=True)
        self.intercept, self.slope = intercept, slope

    def reference_rssi(self, aux):
        return self.intercept + self.slope * torch.log10((aux[:,6]*6.4).clamp_min(1.))


def train(data, out, device):
    out.mkdir()
    specs = read(data/"manifest.json")["cases"]
    aps, check = oracle_ap_coordinates(data,specs)
    fit_file = data/"model/fit_rows.json"
    if digest(fit_file) != FIT_SHA:
        raise ValueError("Frozen training list differs")
    rows,x,a,idx = load_data(data,specs,"train",aps)
    lookup = {(rows[j]["case"],rows[j]["step"],rows[j]["ordinal"]):i for i,j in enumerate(idx)}
    selected = [lookup[tuple(k)] for k in read(fit_file)]
    x,a,y = labeled((rows,x,a,idx),selected)
    calib = labeled(load_data(data,specs,"calibration",aps))
    intercept,slope = fit_curve(a[:,6].numpy()*6.4,y.numpy())
    tensors = [t.to(device) for t in (x,a,y,*calib)]
    records = {}
    for name in ("nearest_residual","distance_residual"):
        target = out/name
        target.mkdir()
        torch.manual_seed(SEED)
        model = Predictor(use_ap=True) if name=="nearest_residual" else DistancePredictor(intercept,slope)
        # Fixed 65x65 inputs yield a 9x9 final map. Its 3x3 pooling bins do not overlap.
        if device == "cuda":
            model.maps[-1] = torch.nn.AvgPool2d(3, stride=3)
        epoch,errors = fit_predictor(model.to(device),*tensors,target)
        records[name] = dict(best_epoch=epoch,calibration_mae=errors,weights=digest(target/"best.pt"))
    save(out/"training.json",dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
         manifest=digest(data/"manifest.json"), fit_rows_sha=FIT_SHA, training_count=len(selected),
         device=device,torch=torch.__version__,coordinates=check,seed=SEED,intercept=intercept,slope=slope,models=records))


def evaluate(data, out, split):
    fit = read(out/"training.json")
    specs = read(data/"manifest.json")["cases"]
    aps, check = oracle_ap_coordinates(data,specs)
    rows,x,a,idx = load_data(data,specs,split,aps)
    curve = DistancePredictor(fit["intercept"],fit["slope"])
    methods = ["formula","archived","nearest_residual","distance_residual"]
    for row in rows:
        row.update(dict.fromkeys(methods))
    for i,j in enumerate(idx):
        rows[j]["formula"] = curve.reference_rssi(a[i:i+1]).item()
    for name in methods[1:]:
        if name=="archived":
            weights = out.parent/"oracle_ap01/best.pt"
            expected = BASE_SHA
        else:
            weights = out/name/"best.pt"
            expected = fit["models"][name]["weights"]
        if digest(weights) != expected:
            raise ValueError("Checkpoint mismatch")
        model = curve if name=="distance_residual" else Predictor(use_ap=True)
        model.load_state_dict(torch.load(weights,map_location="cpu"))
        model.eval()
        with torch.no_grad():
            predictions = torch.cat([model(i,j) for i,j in zip(x.split(64),a.split(64))]).tolist()
        for j,pred in zip(idx,predictions):
            rows[j][name]=pred
    post = [r for r in rows if r["step"]>=20]
    scopes = {"post":post,"unique":first_per_cell(post)}
    scopes.update({s:[r for r in post if r["scene"]==s] for s in sorted({r["scene"] for r in rows})})
    save(out/f"{split}.predictions.json",rows)
    save(out/f"{split}.report.json",dict(manifest=digest(data/"manifest.json"),coordinates=check,
         scopes={key:{m:metrics(rs,m) for m in methods} for key,rs in scopes.items()}))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=["train","test","fresh","new"])
    p.add_argument("data",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    args=p.parse_args()
    torch.set_num_threads(3)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    if args.stage=="train":
        train(args.data,args.out,args.device)
    else:
        evaluate(args.data,args.out,args.stage)
