"""Train one bounded CNN and compare with the closest packet at identical raw queries."""
import argparse
import base64
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import torch
from torch import nn

SIDE, CELL = 65, .20
GRID = np.stack(np.meshgrid(np.arange(SIDE)-SIDE//2,np.arange(SIDE)-SIDE//2),axis=-1)*CELL
SEED = 31871


def read(path):
    return json.loads(path.read_text())


def save(path,value):
    with path.open("x") as f:
        json.dump(value,f,allow_nan=False)


def features(query,robot,view,history,step):
    """The only input boundary. All coordinates are forward/left in the reset frame."""
    query = np.asarray(query)
    plane = np.zeros((5,SIDE,SIDE),np.float32)
    # snapshot's synthetic X,Z origin and yaw are zero: X=-left, Z=-forward.
    xz = -(query+GRID)[...,::-1]
    axes = np.array([view["column_step_xz"],view["row_step_xz"]])
    uv = np.rint((xz-view["first_center_xz"]) @ np.linalg.inv(axes)).astype(int)
    col,row = uv[...,0],uv[...,1]
    state = np.frombuffer(base64.b64decode(view["state_b64"]),dtype=np.uint8).reshape(view["shape"])
    inside = (col>=0)&(row>=0)&(col<state.shape[1])&(row<state.shape[0])
    for channel,value in enumerate([1,2]):
        plane[channel,inside] = state[row[inside],col[inside]] == value
    observed = float(plane[:2].sum()/SIDE**2)
    cells,good = {},[]
    for t,xy,db in history:
        if t>step:
            break
        dx,dy = np.rint((np.array(xy)-query)/CELL).astype(int)+SIDE//2
        if db is not None:
            good.append((float(np.linalg.norm(np.array(xy)-query)),db,xy))
        if 0<=dy<SIDE and 0<=dx<SIDE:
            if db is None:
                plane[4,dy,dx] += 1
            else:
                cells.setdefault((dy,dx),[]).append(db)
                plane[3,dy,dx] += 1
    for (dy,dx),values in cells.items():
        plane[2,dy,dx] = (np.median(values)+70)/15
    plane[3:] = np.log1p(plane[3:])
    if not good:
        return plane,None,None,"insufficient"
    distance,nearest,_ = min(good,key=lambda item:item[0])
    count = len({tuple(np.rint(np.array(p)/CELL)) for _,_,p in good})
    support = "normal" if distance<=2 and count>=3 and observed>=.15 else "rough"
    aux = np.array([*((np.asarray(robot)-query)/6.4),distance/6.4,(nearest+70)/15],dtype=np.float32)
    return plane,aux,float(nearest),support


class Predictor(nn.Module):
    def __init__(self):
        super().__init__()
        self.maps = nn.Sequential(nn.Conv2d(5,16,3,2,1),nn.ReLU(),
                                  nn.Conv2d(16,32,3,2,1),nn.ReLU(),
                                  nn.Conv2d(32,32,3,2,1),nn.ReLU(),nn.AdaptiveAvgPool2d((3,3)))
        self.head = nn.Sequential(nn.Linear(32*9+4,48),nn.ReLU(),nn.Linear(48,1))

    def forward(self,x,aux):
        residual = self.head(torch.cat((self.maps(x).flatten(1),aux),dim=1)).flatten()
        return aux[:,3]*15-70 + residual*10


def load_data(out, specs, split):
    rows, xs, auxs, indexes = [],[],[],[]
    for case,spec in specs.items():
        if spec["split"] != split:
            continue
        history = read(out/f"{case}.rx.json")
        assert [r[0] for r in history] == sorted({r[0] for r in history})
        labels = {(t,n):(v,reason) for t,n,v,reason in read(out/f"{case}.labels.json")}
        with gzip.open(out/f"{case}.maps.gz","rt") as stream:
            for line in stream:
                step,robot,view = json.loads(line)
                for n,query in enumerate(view["frontier_xy"]):
                    x,a,b,status = features(query,robot,view,history,step)
                    truth,reason = labels.pop((step,n))
                    rows.append(dict(case=case,scene=spec["scene"],step=step,ordinal=n,query=query,
                                     baseline=b,status=status,truth=truth,reason=reason,cnn=None))
                    if a is not None:
                        indexes.append(len(rows)-1)
                        xs.append(x)
                        auxs.append(a)
        assert not labels
    return rows,torch.tensor(np.asarray(xs)),torch.tensor(np.asarray(auxs)),indexes


def select_training_rows(rows, indexes, specs, count):
    """Retain every eligible pilot row; sample extras without inspecting signal magnitude."""
    eligible = [i for i,j in enumerate(indexes) if rows[j]["truth"] is not None]
    prior = [i for i in eligible if specs[rows[indexes[i]]["case"]].get("reused")]
    if not len(prior) <= count <= len(eligible):
        raise ValueError(f"Need {count} training rows, found {len(eligible)} including {len(prior)} pilot rows")
    prior_set = set(prior)
    def rank(i):
        r = rows[indexes[i]]
        key = f'frontier-5k-01/{r["case"]}/{r["step"]}/{r["ordinal"]}'
        return hashlib.sha256(key.encode()).digest()
    extra = sorted((i for i in eligible if i not in prior_set), key=rank)
    return sorted(prior + extra[:count-len(prior)])


def labeled(data, selected=None):
    rows,x,aux,idx = data
    valid = [i for i,j in enumerate(idx) if rows[j]["truth"] is not None] if selected is None else selected
    if not valid:
        raise ValueError("No scoreable predictions on split")
    return x[valid],aux[valid],torch.tensor([rows[idx[i]]["truth"] for i in valid],dtype=torch.float32)


def metrics(rows,field):
    valid = [r for r in rows if r["truth"] is not None]
    emitted = [r for r in valid if r[field] is not None]
    errors = np.array([abs(r[field]-r["truth"]) for r in emitted])
    return dict(raw=len(rows),scoreable=len(valid),emitted=len(emitted),hit3=int(sum(errors<=3)),
                hit5=int(sum(errors<=5)),mae=float(errors.mean()) if len(errors) else None,
                weak=sum(r["truth"] < -75 for r in valid),false_safe=sum(r["truth"] < -75 <= r[field] for r in emitted),
                false_weak=sum(r[field] < -75 <= r["truth"] for r in emitted),
                weak_abstain=sum(r["truth"] < -75 and r[field] is None for r in valid),
                reasons=dict(Counter(r["reason"] for r in rows)),support=dict(Counter(r["status"] for r in valid)))


def first_per_cell(rows):
    unique = {}
    for row in rows:
        cell = tuple(np.rint(np.asarray(row["query"]) / CELL).astype(int))
        unique.setdefault((row["case"], cell), row)
    return list(unique.values())


def main(out):
    target = out/"model"
    target.mkdir()
    manifest = read(out/"manifest.json")
    specs = manifest["cases"]
    torch.manual_seed(SEED)
    torch.set_num_threads(3)
    torch.use_deterministic_algorithms(True)
    train = load_data(out,specs,"train")
    calib = load_data(out,specs,"calibration")
    selected = None
    if "training_count" in manifest:
        rows, _, _, indexes = train
        selected = select_training_rows(rows, indexes, specs, manifest["training_count"])
        keys = [(rows[indexes[i]]["case"], rows[indexes[i]]["step"], rows[indexes[i]]["ordinal"]) for i in selected]
        save(target/"fit_rows.json", keys)
    x,a,y = labeled(train, selected)
    vx,va,vy = labeled(calib)
    model = Predictor()
    optim = torch.optim.AdamW(model.parameters(),lr=.001)
    best,epochs = float("inf"),[]
    for epoch in range(1,31):
        model.train()
        for ids in torch.randperm(len(x)).split(32):
            pred = model(x[ids],a[ids])
            loss = nn.functional.smooth_l1_loss(pred,y[ids],beta=3.)
            optim.zero_grad()
            loss.backward()
            optim.step()
        model.eval()
        with torch.no_grad():
            error = (model(vx,va)-vy).abs().mean().item()
        epochs.append(error)
        if error<best:
            best,best_epoch = error,epoch
            torch.save(model.state_dict(),target/"best.pt")
    model.load_state_dict(torch.load(target/"best.pt",map_location="cpu"))
    model.eval()
    summary = {"commit":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
               "manifest_sha256":hashlib.sha256((out/"manifest.json").read_bytes()).hexdigest(),
               "weights_sha256":hashlib.sha256((target/"best.pt").read_bytes()).hexdigest(),
               "seed":SEED,"torch":torch.__version__,"best_epoch":best_epoch,"calibration_mae":epochs,
               "cases":{k:v["split"] for k,v in specs.items()},"splits":{}}
    splits = {"train": train, "calibration": calib, "test": load_data(out,specs,"test")}
    pilot = None
    if any(s["split"] == "fresh" for s in specs.values()):
        splits["fresh"] = load_data(out,specs,"fresh")
        pilot_path = Path(__file__).resolve().parents[1]/"runtime/diagnostics/robot_frontier_cnn_20261208/run01/model/best.pt"
        digest = hashlib.sha256(pilot_path.read_bytes()).hexdigest()
        if digest != "9cec39204c324b098a78e8070894b0cf8f404229d4a385cf1f0babdf887861f5":
            raise ValueError("Unexpected pilot weights")
        pilot = Predictor()
        pilot.load_state_dict(torch.load(pilot_path,map_location="cpu"))
        pilot.eval()
        summary["pilot_sha256"] = digest
        summary["fit_rows_sha256"] = hashlib.sha256((target/"fit_rows.json").read_bytes()).hexdigest()
    summary["fitted_rows"] = len(y)
    for name,data in splits.items():
        rows,xx,aa,idx = data
        with torch.no_grad():
            preds = torch.cat([model(i,j) for i,j in zip(xx.split(64),aa.split(64))]).tolist()
        for j,p in zip(idx,preds):
            rows[j]["cnn"] = p
        methods = ["baseline","cnn"]
        if pilot is not None and name in ("test","fresh"):
            with torch.no_grad():
                old_preds = torch.cat([pilot(i,j) for i,j in zip(xx.split(64),aa.split(64))]).tolist()
            for row in rows:
                row["pilot_cnn"] = None
            for j,prediction in zip(idx,old_preds):
                rows[j]["pilot_cnn"] = prediction
            methods.append("pilot_cnn")
        after_warmup = [row for row in rows if row["step"] >= 20]
        scopes = {"after_warmup": after_warmup, "after_warmup_first_per_20cm": first_per_cell(after_warmup),
                  "all": rows, "first_per_20cm": first_per_cell(rows),
                  "first25": [row for row in rows if row["step"] < 25]}
        for scene in sorted({r["scene"] for r in rows}):
            scopes[scene] = [r for r in rows if r["scene"]==scene]
        summary["splits"][name] = {s:{m:metrics(group,m) for m in methods} for s,group in scopes.items()}
        save(target/f"{name}.predictions.json",rows)
    save(target/"summary.json",summary)
    print(json.dumps(summary["splits"]["test"]["after_warmup"],indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    main(p.parse_args().output)
