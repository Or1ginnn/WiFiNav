"""Compare two query-to-history attention layers with uniform pooling on frozen frontiers."""
import argparse
import base64
import gzip
import json
from pathlib import Path
import subprocess

import numpy as np
import torch
from torch import nn

from pilot_robot_distance_prior import DistancePredictor, FIT_SHA, digest, fit_curve
from pilot_robot_frontier_train import (
    SEED, features, first_per_cell, fit_predictor, metrics, oracle_ap_coordinates, read, save,
)

PRIOR_SHA = "277cf25d7801f3d9585d2fce5ec54cfbe00bbb0d44d1f788ea099df85a7ac6af"
TRAIN_SHA = "1b90e407c3978c9788921d68aba38bdd76f82560138c2df20a2812588ecc8786"
WIDTH, HEADS, EPOCHS = 32, 4, 30
WARMUP_STEPS = 20
METHODS = ("raw_mean", "uniform", "cnn", "transformer")


class Snapshot:
    """Only the robot's current occupied/free/unknown map is available here."""
    def __init__(self, view):
        self.state = np.frombuffer(base64.b64decode(view["state_b64"]), np.uint8).reshape(view["shape"])
        self.origin = np.asarray(view["first_center_xz"])
        self.inverse_axes = np.linalg.inv([view["column_step_xz"], view["row_step_xz"]])
        self.spacing = view["step_m"] / 2

    def paths(self, starts, end):
        # Sample the same line representation as observed_link for many starts at once.
        starts = np.asarray(starts)
        delta = np.asarray(end) - starts
        distances = np.linalg.norm(delta, axis=1)
        counts = np.maximum(1, np.ceil(distances / self.spacing).astype(int))
        owner = np.repeat(np.arange(len(starts)), counts)
        offsets = np.cumsum(counts) - counts
        progress = (np.arange(len(owner)) - offsets[owner] + .5) / counts[owner]
        xy = starts[owner] + progress[:, None] * delta[owner]
        col, row = np.rint((-xy[:, ::-1] - self.origin) @ self.inverse_axes).astype(int).T
        h, w = self.state.shape
        inside = (col >= 0) & (row >= 0) & (col < w) & (row < h)
        states = np.zeros(len(row), dtype=np.uint8)
        states[inside] = self.state[row[inside], col[inside]]
        occupied = states == 2
        previous = np.r_[False, occupied[:-1]]
        previous[offsets] = False
        runs = np.add.reduceat((occupied & ~previous).astype(int), offsets)
        free = np.add.reduceat((states == 1).astype(int), offsets) / counts
        unknown = np.add.reduceat((states == 0).astype(int), offsets) / counts
        return np.column_stack([np.log1p(runs), distances * free / 6.4, distances * unknown / 6.4])


def packet_prefix(history, step, ap, snapshot, csi=None):
    prefix = [(t, xy, db) for t, xy, db in history if t <= step]
    if not any(db is not None for _, _, db in prefix):
        return None
    pts = np.asarray([xy for _, xy, _ in prefix])
    observed = np.array([db is not None for _, _, db in prefix])
    rssi = np.array([db if db is not None else 0. for _, _, db in prefix])
    age = np.array([step - t for t, _, _ in prefix])
    context = np.column_stack([np.where(observed, (rssi + 70) / 15, 0), observed,
                               np.log1p(age) / 5, (ap - pts) / 6.4, snapshot.paths(pts, ap)])
    if csi is not None:
        bearings = [csi[t] for t, _, _ in prefix]
        context = np.column_stack([context, radio_features(pts, ap, bearings)])
    return pts, context, float(rssi[observed].mean())



RADIO_DIMS = 7


def radio_features(points, ap, bearings):
    """Encode direction and agreement with a prior packet at a different position."""
    features = np.zeros((len(points), RADIO_DIMS), dtype=np.float32)
    usable = []
    for i, bearing in enumerate(bearings):
        if bearing is None:
            continue
        delta = ap - points[i]
        reference = np.arctan2(*delta[::-1])
        alignment = bearing - reference
        features[i, :5] = [1., np.cos(bearing), np.sin(bearing), np.cos(alignment), np.sin(alignment)]
        for prev, prev_alignment in reversed(usable):
            if np.linalg.norm(points[i]-points[prev]) >= .25:
                features[i, 5:] = [1., np.cos(alignment-prev_alignment)]
                break
        usable.append((i, alignment))
    return features


def matched_bearings(history, csi_file):
    replay = read(csi_file)
    samples = replay["samples"]
    if len(samples) != len(history):
        raise ValueError(f"CSI/RSSI schedule mismatch in {csi_file}")
    bearings = {}
    for (step, pos, db), (csi_step, csi_pos, angle, received) in zip(history, samples):
        if (step, pos, db is not None) != (csi_step, csi_pos, received):
            raise ValueError(f"CSI/RSSI row mismatch in {csi_file} at step {step}")
        if angle is not None and (not received or not np.isfinite(angle)):
            raise ValueError(f"Invalid CSI angle in {csi_file} at step {step}")
        bearings[step] = angle
    return bearings


def encode_candidate(query, robot, ap, snapshot, prefix, prior):
    pts, context, raw_mean = prefix
    ap_delta = ap - query
    distance = np.linalg.norm(ap_delta)
    base = prior["intercept"] + prior["slope"] * np.log10(max(1., distance))
    q = np.r_[(robot - query) / 6.4, ap_delta / 6.4, distance / 6.4,
              snapshot.paths(query[None], ap)[0]]
    tokens = np.column_stack([context[:, :8], (pts - query) / 6.4, snapshot.paths(pts, query),
                              context[:, 8:]])
    return q.astype(np.float32), tokens.astype(np.float32), base, raw_mean


def load_examples(data, split, prior, selected=None, *, cnn=None, cnn_fit_rows=None, min_step=0,
                  csi_dir=None):
    specs = {k:v for k,v in read(data/"manifest.json")["cases"].items() if v["split"] == split}
    aps, coord = oracle_ap_coordinates(data, specs)
    rows, examples, cnn_planes, cnn_aux, cnn_rows = [], [], [], [], []

    def flush():
        if cnn_rows:
            with torch.inference_mode():
                pred = cnn(torch.from_numpy(np.stack(cnn_planes)), torch.from_numpy(np.stack(cnn_aux)))
            for j, value in zip(cnn_rows, pred.tolist()):
                rows[j]["cnn"] = value
            cnn_rows.clear()
            cnn_planes.clear()
            cnn_aux.clear()

    for case, spec in specs.items():
        history = read(data/f"{case}.rx.json")
        times = [r[0] for r in history]
        if times != sorted(set(times)):
            raise ValueError(f"History packet schedule changed for {case}")
        bearings = matched_bearings(history, csi_dir/f"{case}.csi.json") if csi_dir else None
        labels = {(t, n):(v, reason) for t, n, v, reason in read(data/f"{case}.labels.json")}
        ap = np.array(aps[case])
        with gzip.open(data/f"{case}.maps.gz","rt") as stream:
            for line in stream:
                step, robot, view = json.loads(line)
                snap = Snapshot(view)
                prefix = packet_prefix(history, step, ap, snap, bearings)
                for n, xy in enumerate(view["frontier_xy"]):
                    truth, reason = labels.pop((step, n))
                    if step < min_step or (selected is not None and (case, step, n) not in selected):
                        continue
                    row = dict(case=case, scene=spec["scene"], step=step, ordinal=n, query=xy,
                               truth=truth, reason=reason, status="no_packet" if prefix is None else "observed")
                    row.update(dict.fromkeys(METHODS))
                    rows.append(row)
                    if prefix is None:
                        continue
                    query = np.array(xy)
                    q, tokens, base, row["raw_mean"] = encode_candidate(query, robot, ap, snap, prefix, prior)
                    examples.append((len(rows)-1, q, tokens, base))
                    if cnn is not None or (cnn_fit_rows is not None and truth is not None):
                        plane, aux, _, _ = features(query, robot, view, history, step)
                        aux = np.r_[aux, q[2:5]]
                        if cnn_fit_rows is not None:
                            cnn_fit_rows[len(rows)-1] = (plane, aux)
                        else:
                            cnn_planes.append(plane)
                            cnn_aux.append(aux)
                            cnn_rows.append(len(rows)-1)
                            if len(cnn_rows) == 64:
                                flush()
        if labels:
            raise ValueError(f"Unmatched labels for {case}")
    flush()
    return rows, examples, coord


class PoolBlock(nn.Module):
    def __init__(self, attention):
        super().__init__()
        self.attention = attention
        self.q = nn.Linear(WIDTH, WIDTH)
        self.k = nn.Linear(WIDTH, WIDTH)
        self.v = nn.Linear(WIDTH, WIDTH)
        self.out = nn.Linear(WIDTH, WIDTH)
        self.norm1 = nn.LayerNorm(WIDTH)
        self.norm2 = nn.LayerNorm(WIDTH)
        self.ff = nn.Sequential(nn.Linear(WIDTH, 2*WIDTH), nn.GELU(), nn.Linear(2*WIDTH, WIDTH))

    def forward(self, query, history, present):
        b, length, _ = history.shape
        heads = lambda x: x.reshape(b, -1, HEADS, WIDTH//HEADS).transpose(1, 2)
        if self.attention:
            logits = (heads(self.q(query)) @ heads(self.k(history)).transpose(-1,-2)) / (WIDTH//HEADS)**.5
            weights = logits.masked_fill(~present[:, None, None, :], -torch.inf).softmax(-1)
        else:
            weights = (present / present.sum(1, keepdim=True))[:, None, None, :]
        pooled = (weights @ heads(self.v(history))).reshape(b, WIDTH)
        hidden = self.norm1(query + self.out(pooled))
        return self.norm2(hidden + self.ff(hidden))


class PacketPredictor(nn.Module):
    def __init__(self, query_dim, token_dim, attention, radio_dims=0):
        super().__init__()
        self.query = nn.Linear(query_dim, WIDTH)
        self.tokens = nn.Sequential(nn.Linear(token_dim, WIDTH), nn.GELU(), nn.Linear(WIDTH, WIDTH))
        self.blocks = nn.ModuleList([PoolBlock(attention) for _ in range(2)])
        self.readout = nn.Linear(WIDTH, 1)
        self.token_dim = token_dim
        self.radio = nn.Linear(radio_dims, WIDTH, bias=False) if radio_dims else None
        if self.radio is not None:
            nn.init.zeros_(self.radio.weight)

    def forward(self, query, tokens, mask, base):
        hidden = self.query(query)
        if self.radio is None:
            history = self.tokens(tokens)
        else:
            embedded = self.tokens[0](tokens[..., :self.token_dim]) + self.radio(tokens[..., self.token_dim:])
            history = self.tokens[2](self.tokens[1](embedded))
        for block in self.blocks:
            hidden = block(hidden, history, mask)
        return base + 10 * self.readout(hidden).flatten()


def tensors(examples, device):
    ids, queries, seqs, bases = zip(*examples)
    data = nn.utils.rnn.pad_sequence([torch.from_numpy(s) for s in seqs], batch_first=True)
    valid = torch.arange(data.size(1))[None, :] < torch.tensor([len(s) for s in seqs])[:, None]
    return list(ids), tuple(t.to(device) for t in (
        torch.from_numpy(np.stack(queries)), data, valid, torch.tensor(bases, dtype=torch.float32)))


def predict(model, package):
    model.eval()
    with torch.inference_mode():
        return torch.cat([model(*parts) for parts in zip(*(t.split(128) for t in package))])


def fit_packet_predictor(model, train_inputs, truth, val_inputs, val_truth, weights):
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001)
    generator = torch.Generator().manual_seed(SEED)
    best, curve, best_epoch = float("inf"), [], None
    for epoch in range(1,EPOCHS+1):
        model.train()
        for ids_ in torch.randperm(len(truth), generator=generator).split(32):
            batch = [inp[ids_] for inp in train_inputs]
            pred = model(*batch)
            loss = nn.functional.smooth_l1_loss(pred, truth[ids_], beta=3.)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
        mae = (predict(model, val_inputs)-val_truth).abs().mean().item()
        curve.append(mae)
        if mae < best:
            best, best_epoch = mae, epoch
            torch.save(model.state_dict(), weights)
        if epoch%5 == 0:
            print(weights.stem,epoch,"calibration MAE",round(mae,3),flush=True)
    return dict(best_epoch=best_epoch, calibration_mae=curve, weights=digest(weights))


def train(data, out, prior, device):
    if digest(data/"manifest.json") != TRAIN_SHA or digest(data/"model/fit_rows.json") != FIT_SHA:
        raise ValueError("Original training cohort changed")
    original = read(data/"model/fit_rows.json")
    ordered = [tuple(key) for key in original if key[1] >= WARMUP_STEPS]
    cnn_train = {}
    rows, examples, coord = load_examples(data, "train", prior, set(ordered),
                                          cnn_fit_rows=cnn_train, min_step=WARMUP_STEPS)
    positions = {(row["case"], row["step"], row["ordinal"]): i for i, row in enumerate(rows)}
    lookup = {entry[0]: entry for entry in examples}
    if len(original) != 5000 or len(ordered) != len(lookup) or len(lookup) != len(cnn_train):
        raise ValueError("Frozen training subset differs")
    train_examples = [lookup[positions[key]] for key in ordered]
    ids, train_inputs = tensors(train_examples, device)
    truth = torch.tensor([rows[i]["truth"] for i in ids], device=device)
    query_features, packets, present, _ = train_inputs
    distances = query_features[:, 4] * 6.4
    intercept, slope = fit_curve(distances.cpu().numpy(), truth.cpu().numpy())
    distance_base = intercept + slope * torch.log10(distances.clamp_min(1.))
    train_inputs = (query_features, packets, present, distance_base)
    prior = dict(intercept=intercept, slope=slope)
    cnn_calibration = {}
    val_rows, val_ex, _ = load_examples(data, "calibration", prior,
                                        cnn_fit_rows=cnn_calibration, min_step=WARMUP_STEPS)
    val_ids, val_inputs = tensors([e for e in val_ex if val_rows[e[0]]["truth"] is not None], device)
    val_truth = torch.tensor([val_rows[i]["truth"] for i in val_ids], device=device)
    out.mkdir()
    save(out/"fit_rows.json", ordered)
    save(out/"calibration_rows.json", [(val_rows[i]["case"], val_rows[i]["step"], val_rows[i]["ordinal"])
                                       for i in val_ids])
    info = dict(commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(), torch=torch.__version__,
                seed=SEED, training_rows=len(ids), calibration_rows=len(val_ids), min_step=WARMUP_STEPS,
                original_fit_rows_sha=FIT_SHA, fit_rows_sha=digest(out/"fit_rows.json"),
                calibration_rows_sha=digest(out/"calibration_rows.json"), distance_prior=prior,
                manifest_sha=TRAIN_SHA, coordinate_check=coord, device=device, models={})
    for name in ("uniform","transformer"):
        torch.manual_seed(SEED)
        model = PacketPredictor(train_inputs[0].size(-1), train_inputs[1].size(-1), name=="transformer").to(device)
        info["models"][name] = fit_packet_predictor(model, train_inputs, truth, val_inputs,
                                                    val_truth, out/f"{name}.pt")
    torch.manual_seed(SEED)
    cnn = DistancePredictor(intercept, slope).to(device)
    if device == "cuda":
        cnn.maps[-1] = nn.AvgPool2d(3, stride=3)
    cnn_dir = out/"cnn"
    cnn_dir.mkdir()
    train_planes, train_aux = zip(*(cnn_train[i] for i in ids))
    val_planes, val_aux = zip(*(cnn_calibration[i] for i in val_ids))
    train_x, train_a, val_x, val_a = (torch.from_numpy(np.stack(values)).to(device)
                                     for values in (train_planes, train_aux, val_planes, val_aux))
    epoch, curve = fit_predictor(cnn, train_x, train_a, truth, val_x, val_a, val_truth, cnn_dir)
    info["models"]["cnn"] = dict(best_epoch=epoch, calibration_mae=curve, weights=digest(cnn_dir/"best.pt"))
    save(out/"training.json",info)


def evaluate(data, out, prior, checkpoint, split, label, report_dir):
    train_info = read(out/"training.json")
    if "distance_prior" in train_info:
        prior = train_info["distance_prior"]
        checkpoint = out/"cnn/best.pt"
        expected = train_info["models"]["cnn"]["weights"]
    else:
        expected = prior["models"]["distance_residual"]["weights"]
    if digest(checkpoint) != expected:
        raise ValueError("CNN checkpoint mismatch")
    cnn = DistancePredictor(prior["intercept"], prior["slope"])
    cnn.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
    cnn.eval()
    rows, examples, coord = load_examples(data, split, prior, cnn=cnn,
                                          min_step=train_info.get("min_step", 0))
    ids, inputs = tensors(examples, "cpu")
    for name in ("uniform","transformer"):
        if digest(out/f"{name}.pt") != train_info["models"][name]["weights"]:
            raise ValueError(f"{name} checkpoint mismatch")
        model = PacketPredictor(inputs[0].size(-1), inputs[1].size(-1), name=="transformer")
        model.load_state_dict(torch.load(out/f"{name}.pt",map_location="cpu",weights_only=True))
        for j,v in zip(ids,predict(model,inputs).tolist()):
            rows[j][name]=v
    post = [r for r in rows if r["step"] >= WARMUP_STEPS]
    scopes = dict(post=post, unique=first_per_cell(post))
    for scene in sorted({r["scene"] for r in rows}):
        scopes[scene] = [r for r in post if r["scene"]==scene]
    report_dir.mkdir(exist_ok=True)
    save(report_dir/f"{label}.predictions.json",rows)
    save(report_dir/f"{label}.report.json",dict(scorer_commit=subprocess.check_output(
        ["git","rev-parse","HEAD"],text=True).strip(), training_commit=train_info["commit"], manifest=digest(data/"manifest.json"),coordinates=coord,
        scenes=sorted({r["scene"] for r in rows}), tasks=len({r["case"] for r in rows}),
        scopes={s:{m:metrics(rs,m) for m in METHODS} for s,rs in scopes.items()}))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=["train","evaluate"])
    p.add_argument("data", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--report-dir",type=Path,help="Fresh scoring directory when reusing frozen weights")
    p.add_argument("--split",default="new")
    p.add_argument("--label",default="holdout")
    p.add_argument("--device",choices=["cpu","cuda"],default="cpu")
    args=p.parse_args()
    torch.set_num_threads(3)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    source = args.data.parent/"distance_fit02"
    if digest(source/"training.json") != PRIOR_SHA:
        raise ValueError("Frozen distance prior changed")
    prior = read(source/"training.json")
    if args.stage=="train":
        train(args.data,args.out,prior,args.device)
    else:
        evaluate(args.data,args.out,prior,source/"distance_residual/best.pt",args.split,args.label,args.report_dir or args.out)
