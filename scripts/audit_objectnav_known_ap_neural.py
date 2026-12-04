#!/usr/bin/env python3
"""Small fixed-prefix neural smoke for NeWRF author modules and a relative CSI field."""
import argparse
import base64
from pathlib import Path
import sys

import numpy as np
import torch
from torch import nn

from audit_objectnav_ap_receiver import FREQUENCY, FREQUENCIES, WAVELENGTH, TX_DBM
from audit_objectnav_frontier_prediction import commit, digest, write
from audit_objectnav_known_ap_csi import read, scene_inputs
from objectnav_known_ap_csi import ANGLES, PacketHistory, planar, path_loss, ranges

MIN_PACKETS = 12
STEPS = 256
SEED = 42


def selection(folder):
    selected = []
    for path in sorted(folder.glob("*.json")):
        if path.name == "summary.json":
            continue
        scene = path.stem
        cases = read(path)["cases"]
        eligible = [(r["step"], case["case"]) for case in cases for r in case["rows"]
                    if r["packets"] >= MIN_PACKETS]
        if not eligible:
            continue
        step, key = min(eligible)
        case, = [x for x in cases if x["case"] == key]
        selected.append((scene, case, step, [r for r in case["rows"] if r["step"] == step]))
    return selected


def neural_fields(history, n, ap, height, query, device):
    torch.manual_seed(SEED)
    fixed_scale = np.median(history.readings[:n] + path_loss(ap, history.points[:n], height))

    def features(points):
        xy = points - ap
        freq = np.array([.25, .5, 1., 2.])
        phase = xy[:, :, None] * freq[None, None, :] * np.pi
        data = np.concatenate((xy / 5., np.sin(phase).reshape(len(xy), -1),
                               np.cos(phase).reshape(len(xy), -1)), axis=1)
        return torch.tensor(data, device=device, dtype=torch.float32)

    positions = history.points[:n]
    train, target = features(positions), features(query)
    loss_train = path_loss(ap, positions, height)
    loss_target = path_loss(ap, query, height)
    residual = history.readings[:n] + loss_train - fixed_scale
    delta = planar(ap - positions)
    direction = delta / ranges(positions, ap[None, :], height)
    steering = np.exp(-2j * np.pi / WAVELENGTH *
                      np.einsum("pai,pi->pa", history.offsets[:n], direction))
    relative = history.csi[:n] * steering[..., None]
    relative *= np.exp(-1j * np.angle(relative[:, :1, :]))
    relative *= 10**((loss_train + TX_DBM - fixed_scale) / 20)[:, None, None]
    relative = relative.reshape(n, -1)

    predictions = {}
    for mode, labels in (("neural_rssi", residual[:, None] / 10.),
                         ("neural_relative_csi", np.hstack((relative.real, relative.imag)))):
        torch.manual_seed(SEED)
        y = torch.tensor(labels, device=device, dtype=torch.float32)
        model = nn.Sequential(nn.Linear(train.shape[1], 48), nn.SiLU(), nn.Linear(48, 48),
                              nn.SiLU(), nn.Linear(48, y.shape[1])).to(device)
        optimizer = torch.optim.Adam(model.parameters(), lr=.003, weight_decay=.003)
        for _ in range(STEPS):
            error = (model(train) - y).square().mean()
            optimizer.zero_grad()
            error.backward()
            optimizer.step()
        output = model(target).detach().cpu().numpy()
        if mode == "neural_rssi":
            predicted = output[:, 0] * 10.
        else:
            r, i = np.split(output, 2, axis=1)
            predicted = 10. * np.log10(np.maximum(np.mean(r*r + i*i, axis=1), 1e-9))
        predictions[mode] = fixed_scale - loss_target + predicted
    return predictions


class PrefixLoader:
    def __init__(self, xyz, cfr, bearings):
        self.xyz = xyz.astype(np.float32)
        self.cfr = cfr.astype(np.complex64)
        self.bearings = bearings.astype(np.float32)

    def get_loc_batch(self, _kind, ids):
        return self.xyz[ids]

    def get_aoa_batch(self, ids):
        return self.bearings[ids]

    def get_freq(self):
        # The author synthesizer converts its carrier from GHz to Hz internally.
        return np.float32((FREQUENCY + FREQUENCIES[32]) / 1e9)

    def get_cfr_batch(self, _tx, ids):
        return self.cfr[ids]


def normalized(directions):
    return directions / np.maximum(np.linalg.norm(directions, axis=-1, keepdims=True), 1e-8)


def newrf_core(history, n, ap_xyz, height, packet_xyz, candidates, vendor, device):
    from omegaconf import OmegaConf
    import eval as author_eval
    from pipelines import pipeline
    from ray_gen import RayGenerator
    from utils import init_models

    cfg = OmegaConf.load(vendor / "config/default.yaml")
    cfg.optimizer.use_lr_scheduler = False
    cfg.sampling.n_samples = cfg.sampling.n_samples_hierarchical = 48
    cfg.sampling.num_extra_rays = 3
    cfg.sampling.doa_noise = 0.
    cfg.sampling.far = 15.
    channel = history.csi[:n, 0, 32]
    angles = ANGLES[history.strongest[:n]]
    measured = np.column_stack((np.cos(angles), np.sin(angles), np.zeros(n)))

    def in_radio_frame(xyz):
        return np.column_stack((xyz[:, 0], -xyz[:, 2], xyz[:, 1]))

    origin = in_radio_frame(packet_xyz[:1])[0]
    past = in_radio_frame(packet_xyz) - origin
    query = in_radio_frame(candidates) - origin
    ap = in_radio_frame(ap_xyz[None, :])[0] - origin + [0., 0., height]
    past_directions = np.stack((normalized(ap - past), measured), axis=1)
    loader = PrefixLoader(past, channel, past_directions)
    torch.manual_seed(SEED)
    rng = np.random.default_rng(SEED)
    model, fine, encode, encode_dirs, optimizer, _, synth = init_models(cfg, device)
    loss = lambda p, t: (p-t).abs().square().sum() / t.abs().square().sum().clamp_min(1e-8)
    for _ in range(STEPS):
        ids = rng.choice(n, size=8, replace=False)
        _, error, *_ = pipeline(cfg, ids, loader, model, fine, encode, encode_dirs,
                                optimizer, loss, synth, device, mode="Train")
        if not np.isfinite(error):
            raise ValueError("NeWRF training loss became nonfinite")

    cfg.sampling.perturb = cfg.sampling.perturb_hierarchical = False
    near = np.argmin(np.linalg.norm(query[:, None] - past[None], axis=-1), axis=1)
    forecast = []
    frequency = torch.tensor(loader.get_freq(), device=device)
    for point, direction in zip(query, measured[near], strict=True):
        directions = np.stack((normalized(ap - point), direction))
        generator = RayGenerator(torch.tensor(point, dtype=torch.float32, device=device), cfg, device,
                                 torch.tensor(directions, dtype=torch.float32, device=device))
        origins, rays = generator.get_rays()
        _, predicted = author_eval.pipeline_eval(cfg, frequency, model, fine, origins, rays,
                                                 encode, encode_dirs, synth)
        power = predicted.abs().square().item()
        forecast.append(float(TX_DBM + 10. * np.log10(power)) if power > 0 else None)
    return forecast, float(error)


def run(score, labels, vendor, output):
    device = torch.device("cuda")
    sys.path.insert(0, str(vendor.resolve()))
    rows = []
    for scene, case, step, candidates in selection(score):
        inputs, _ = scene_inputs(scene)
        observation, = [o for s, o, _, _ in inputs if s["case"] == case["case"]]
        floor = read(labels / scene / "labels.json")["floors"][case["floor"]]
        prefix = [s for s in observation["samples"] if s["received"] and s["step"] <= step]
        channel = np.frombuffer(base64.b64decode(observation["csi_base64"]),
                                dtype="<c8").reshape(-1, 4, 64)[:len(prefix)]
        history = PacketHistory(prefix, channel)
        n = history.count(step)
        ap = np.array(floor["ap_xyz"])
        height = floor["height_m"]
        endpoints = np.asarray([row["xyz"] for row in candidates])
        predictions = neural_fields(history, n, ap[::2], height, endpoints[:, ::2], device)
        predictions["newrf_core"], final_nmse = newrf_core(history, n, ap, height,
                                               np.array([s["position_xyz"] for s in prefix]),
                                               endpoints, vendor, device)
        for index, row in enumerate(candidates):
            rows.append({"scene": scene, "case": case["case"], **row, "new_predictions":
                         {m: None if est[index] is None else float(est[index])
                          for m, est in predictions.items()}, "newrf_final_train_nmse": final_nmse})
        print(scene, case["case"], step, n, len(candidates), "NeWRF last batch NMSE", final_nmse, flush=True)
    write(output, {"commit": commit(), "base_scores_sha256": digest(score / "summary.json"),
                   "min_packets": MIN_PACKETS, "fit_steps": STEPS,
                   "seed": SEED, "conditions": "earliest eligible scene step then case key", "rows": rows})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("score", "labels", "vendor", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(args.score, args.labels, args.vendor, args.output)
