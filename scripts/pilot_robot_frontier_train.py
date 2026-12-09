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


def local_ap_position(start_xyz, rotation_xyzw, ap_xyz):
    """Undo the episode's initial orientation; body forward is -Z, left is -X."""
    from scipy.spatial.transform import Rotation
    rotation = Rotation.from_quat(rotation_xyzw)
    if not np.allclose(rotation.apply([0,1,0]), [0,1,0], atol=1e-6):
        raise ValueError("Expected a level reset frame")
    body = rotation.inv().apply(np.asarray(ap_xyz) - start_xyz)
    return -body[[2,0]]


def oracle_ap_coordinates(out, specs):
    coords, counts, worst = {}, 0, 0.
    root = Path(__file__).resolve().parents[1]
    for case, spec in specs.items():
        asset = root/spec["asset"]
        if hashlib.sha256(asset.read_bytes()).hexdigest() != spec["assets_sha256"]:
            raise ValueError(f"Asset changed for {case}")
        data = read(asset)
        geom = data["geometry"]
        ap, = geom["floors"][spec["floor"]]["candidates"]
        start = np.asarray(data["trace"]["positions"][0])
        rotation = geom["tasks"][0]["start_rotation"]
        xy = local_ap_position(start, rotation, ap["xyz"])
        coords[case] = xy.tolist()
        # Independent check against every world query frozen by the original Habitat scorer.
        world = {(t,n):np.asarray(q)[[0,2]] for t,n,q,_ in read(out/f"{case}.eval.json")["checks"]}
        with gzip.open(out/f"{case}.maps.gz","rt") as stream:
            for line in stream:
                t,_,view = json.loads(line)
                for n,q in enumerate(view["frontier_xy"]):
                    target = world.pop((t,n))
                    xy_target = local_ap_position(start,rotation,[target[0], start[1],target[1]])
                    gap = abs(np.linalg.norm(xy-q)-np.linalg.norm(np.asarray(ap["xyz"])[[0,2]]-target))
                    worst = max(worst, float(np.linalg.norm(xy_target-q)), float(gap))
                    counts += 1
        if world or worst > 1e-5:
            raise ValueError(f"Query/AP transform mismatch: {case}, {worst}")
    return coords, {"checked_queries":counts, "max_error_m":worst}


def observed_link(query, ap, view):
    """Integrate along the entire segment using the current map. Outside is unknown."""
    delta = np.asarray(ap) - query
    distance = float(np.linalg.norm(delta))
    count = max(1, int(np.ceil(distance / (view["step_m"] / 2))))
    fractions = (np.arange(count) + .5) / count
    xy = query + fractions[:,None] * delta
    xz = -xy[:,::-1]
    axes = np.asarray([view["column_step_xz"], view["row_step_xz"]])
    col,row = np.rint((xz - view["first_center_xz"]) @ np.linalg.inv(axes)).astype(int).T
    grid = np.frombuffer(base64.b64decode(view["state_b64"]),np.uint8).reshape(view["shape"])
    inside = (row>=0)&(col>=0)&(row<grid.shape[0])&(col<grid.shape[1])
    state = np.zeros(count,np.uint8)
    state[inside] = grid[row[inside],col[inside]]
    occupied = state == 2
    runs = np.count_nonzero(occupied & ~np.r_[False,occupied[:-1]])
    return np.array([np.log1p(runs), distance*np.mean(state==1)/6.4,
                     distance*np.mean(state==0)/6.4],np.float32)


def csi_alignment(samples, query, ap, step):
    # Match the nearest received historical packet, using the same tie rule as RSSI.
    available = [(xy,angle) for t,xy,angle,received in samples if t <= step and received]
    xy,angle = min(available,key=lambda item: np.linalg.norm(np.asarray(item[0])-query))
    if angle is None:
        return [0.,0.]
    delta = np.asarray(ap) - xy
    length = np.linalg.norm(delta)
    return [float(delta @ [np.cos(angle),np.sin(angle)] / length),1.] if length > 1e-8 else [0.,0.]


class Predictor(nn.Module):
    def __init__(self, use_ap=False, link_dims=0):
        super().__init__()
        self.maps = nn.Sequential(nn.Conv2d(5,16,3,2,1),nn.ReLU(),
                                  nn.Conv2d(16,32,3,2,1),nn.ReLU(),
                                  nn.Conv2d(32,32,3,2,1),nn.ReLU(),nn.AdaptiveAvgPool2d((3,3)))
        self.head = nn.Sequential(nn.Linear(32*9+4,48),nn.ReLU(),nn.Linear(48,1))

        self.ap_weights = nn.Parameter(torch.zeros(48,3+link_dims)) if use_ap else None

    def reference_rssi(self, aux):
        return aux[:,3]*15-70

    def forward(self,x,aux):
        hidden = self.head[0](torch.cat((self.maps(x).flatten(1),aux[:,:4]),dim=1))
        if self.ap_weights is not None:
            hidden = hidden + nn.functional.linear(aux[:,4:], self.ap_weights)
        residual = self.head[2](self.head[1](hidden)).flatten()
        return self.reference_rssi(aux) + residual*10


def load_data(out, specs, split, aps=None, link=False, csi_dir=None):
    rows, xs, auxs, indexes = [],[],[],[]
    for case,spec in specs.items():
        if spec["split"] != split:
            continue
        history = read(out/f"{case}.rx.json")
        assert [r[0] for r in history] == sorted({r[0] for r in history})
        samples = read(csi_dir/f"{case}.csi.json")["samples"] if csi_dir else None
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
                        if aps is not None:
                            delta = np.asarray(aps[case])-query
                            a = np.concatenate((a, np.asarray([*delta,np.linalg.norm(delta)],np.float32)/6.4))
                        if link:
                            a = np.concatenate((a,observed_link(query,aps[case],view)))
                        if samples is not None:
                            alignment = csi_alignment(samples,query,aps[case],step)
                            a = np.append(a,np.float32(alignment))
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


def fit_predictor(model, x, a, y, vx, va, vy, target):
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
    return best_epoch, epochs


def main(out, oracle_output=None, link=False, csi_dir=None):
    if (link and not oracle_output) or (csi_dir and not link):
        raise ValueError("Link inputs require oracle AP, and CSI requires link inputs")
    target = oracle_output or out/"model"
    target.mkdir()
    manifest = read(out/"manifest.json")
    specs = manifest["cases"]
    aps = None
    if oracle_output:
        if manifest.get("training_count") != 5000:
            raise ValueError("Expected frozen 5k cohort")
        aps, check = oracle_ap_coordinates(out,specs)
        save(target/"coordinates.json",dict(episode_ap_xy=aps, **check))
    torch.manual_seed(SEED)
    torch.set_num_threads(3)
    torch.use_deterministic_algorithms(True)
    train = load_data(out,specs,"train",aps,link,csi_dir)
    calib = load_data(out,specs,"calibration",aps,link,csi_dir)
    selected = None
    if "training_count" in manifest:
        rows, _, _, indexes = train
        selected = select_training_rows(rows, indexes, specs, manifest["training_count"])
        keys = [(rows[indexes[i]]["case"], rows[indexes[i]]["step"], rows[indexes[i]]["ordinal"]) for i in selected]
        if oracle_output and list(map(list,keys)) != read(out/"model/fit_rows.json"):
            raise ValueError("Training rows differ from the frozen comparison")
        save(target/"fit_rows.json", keys)
    x,a,y = labeled(train, selected)
    vx,va,vy = labeled(calib)
    model = Predictor(use_ap=aps is not None, link_dims=3*int(link)+2*int(bool(csi_dir)))
    best_epoch, epochs = fit_predictor(model, x, a, y, vx, va, vy, target)
    summary = {"commit":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
               "manifest_sha256":hashlib.sha256((out/"manifest.json").read_bytes()).hexdigest(),
               "weights_sha256":hashlib.sha256((target/"best.pt").read_bytes()).hexdigest(),
               "seed":SEED,"torch":torch.__version__,"best_epoch":best_epoch,"calibration_mae":epochs,
               "cases":{k:v["split"] for k,v in specs.items()},"splits":{}}
    splits = {"train": train, "calibration": calib, "test": load_data(out,specs,"test",aps,link,csi_dir)}
    pilot = None
    if any(s["split"] == "fresh" for s in specs.values()):
        splits["fresh"] = load_data(out,specs,"fresh",aps,link,csi_dir)
        pilot_path = Path(__file__).resolve().parents[1]/"runtime/diagnostics/robot_frontier_cnn_20261208/run01/model/best.pt"
        if oracle_output:
            pilot_path = out/"model/best.pt"
        digest = hashlib.sha256(pilot_path.read_bytes()).hexdigest()
        expected = "9cec39204c324b098a78e8070894b0cf8f404229d4a385cf1f0babdf887861f5"
        if oracle_output:
            expected = "a709aee93373e9886f011873f576fb7913bdbab1b3bd459e005b04c3d444d8ba"
        if digest != expected:
            raise ValueError("Unexpected pilot weights")
        pilot = Predictor()
        pilot.load_state_dict(torch.load(pilot_path,map_location="cpu"))
        pilot.eval()
        summary["pilot_sha256"] = digest
        summary["fit_rows_sha256"] = hashlib.sha256((target/"fit_rows.json").read_bytes()).hexdigest()
    summary["observed_link"] = link
    summary["csi_dir"] = str(csi_dir) if csi_dir else None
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
    p.add_argument("--oracle-ap-output", type=Path)
    p.add_argument("--observed-link",action="store_true")
    p.add_argument("--csi-dir",type=Path)
    args = p.parse_args()
    main(args.output, args.oracle_ap_output,args.observed_link,args.csi_dir)
