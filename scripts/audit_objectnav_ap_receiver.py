#!/usr/bin/env python3
"""Fixed twenty-task receiver-only AP localization using a simulated multipath channel."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from audit_objectnav_ap_grid import search_grid
from audit_objectnav_ap_reproduction import PINS, StructuralRays
from audit_objectnav_frontier_prediction import SOURCE, commit, digest, verified_json, write
from audit_objectnav_vlfm_maps import MANIFEST_SHA, PRIOR, ROOT

C = 299792458.
FREQUENCY = 5.54e9
WAVELENGTH = C / FREQUENCY
FREQUENCIES = (np.arange(64) - 31.5) * 1.25e6
TX_DBM, RX_NOISE_DBM, MIN_SNR_DB = 15., -90., 6.
RAY_SAMPLES = 50000
METHODS = ("rssi", "csi", "fusion")
CHECKPOINTS = (25, 50)
MIN_SPAN_M = .60
# The frozen ObjectNav protocol rotates 30 degrees per turn.
TURN_DEGREES = 30.
PROFILE = ROOT / "configs/benchmark/objectnav_vlfm_apexnav_pilot.json"
EXPECTED_LAYOUTS = {"GsQBY83r3hb/L1": 5, "U3oQjwTuMX8/L1": 5, "ggNAcMh8JPT/L1": 2,
                    "ggNAcMh8JPT/L2": 4, "qk9eeNeR4vw/L1": 4}


def frozen_geometry(key, entry):
    return verified_json(SOURCE / key / "geometry.json", entry["geometry_sha256"])


def freeze(out, full_trace=False):
    source = verified_json(SOURCE / "manifest.json", PINS["manifest.json"])
    previous = verified_json(PRIOR / "manifest.json", MANIFEST_SHA)
    previous_keys = {row["case"] for row in previous["cases"]}
    grouped = {}
    for case, entry in source["cases"].items():
        task, = frozen_geometry(case, entry)["tasks"]
        key = entry["scene"] + "/" + task["floor"]
        grouped.setdefault(key, []).append({"case": case, "floor": task["floor"], **entry})
    if set(grouped) != set(EXPECTED_LAYOUTS):
        raise ValueError("Source layouts changed")
    rows = []
    for layout, count in EXPECTED_LAYOUTS.items():
        rank = lambda r: (r["case"] not in previous_keys, hashlib.sha256(
            ("wifinav-ap-rx20-v1:" + r["case"]).encode()).digest())
        rows.extend(sorted(grouped[layout], key=rank)[:count])
    if len(rows) != 20 or not previous_keys <= {r["case"] for r in rows}:
        raise ValueError("Frozen sample does not include the original ten")
    write(out, {"execution_commit": commit(), "source_pins": PINS, "selection": EXPECTED_LAYOUTS,
                "source": {k: source[k] for k in ("policy_revision", "profile_sha256", "model_receipt_sha256")},
                "cases": rows, "settings": {"frequency_hz": FREQUENCY, "bandwidth_hz": 80e6,
                "tx_dbm": TX_DBM, "noise_dbm": RX_NOISE_DBM, "min_snr_db": MIN_SNR_DB, "rays": RAY_SAMPLES,
                "max_interactions": 1, "checkpoints": CHECKPOINTS, "receiver_antennas": 4,
                "ap_height_assumption_m": 1., "turn_degrees": TURN_DEGREES, "min_span_m": MIN_SPAN_M,
                             "full_trace": full_trace}})


def make_scene(geometry, scratch):
    import mitsuba as mi
    import trimesh
    structure = StructuralRays(geometry)
    from sionna.rt import ITURadioMaterial, PlanarArray, Scene
    params = mi.traverse(structure.scene.shapes()[0])
    vertices = np.asarray(params["vertex_positions"]).reshape(-1, 3)
    faces = np.asarray(params["faces"]).reshape(-1, 3)
    mesh = scratch / "structure.ply"
    trimesh.Trimesh(vertices=vertices, faces=faces, process=False).export(mesh)
    material = ITURadioMaterial(name="generic-wall", itu_type="concrete", thickness=.12)
    world = Scene(mi_scene=mi.load_dict({"type": "scene", "structure": {"type": "ply",
                                                  "filename": str(mesh), "bsdf": material}}))
    world.frequency = FREQUENCY
    array = PlanarArray(num_rows=1, num_cols=1, pattern="iso", polarization="V")
    world.tx_array = world.rx_array = array
    return world, structure


def receiver_poses(trace, geom, turn_deg, last):
    return sampled_receiver_poses(trace, geom, turn_deg, last)[:3]


def sampled_receiver_poses(trace, geom, turn_deg, last):
    xyz = np.asarray(trace["positions"][:last+1])
    # Keep the first pose in each receiver grid cell using only the prefix.
    _, indexes = np.unique(np.floor(xyz[:, [0, 2]]/.25), axis=0, return_index=True)
    indexes.sort()
    _, qy, _, qw = geom["tasks"][0]["start_rotation"]
    turns = {"turn_left": 1, "turn_right": -1}
    yaw = 2 * math.atan2(qy, qw) + np.deg2rad(turn_deg) * np.cumsum(
        [0, *(turns.get(a, 0) for a in trace["actions"][:last])])
    heading = yaw[indexes]
    # Receiver coordinates use Sionna's projected horizontal axes (Habitat X and -Z).
    exchange = np.column_stack((np.cos(heading), np.sin(heading)))
    orthogonal = np.column_stack((-np.sin(heading), np.cos(heading)))
    sides = np.asarray([[-1, -1], [-1, 1], [1, -1], [1, 1]])
    offsets = (exchange[:, None, :] * sides[None, :, :1]
               + orthogonal[:, None, :] * sides[None, :, 1:]) * WAVELENGTH / 4
    return indexes, xyz[indexes], offsets, heading


def simulate(world, structure, geometry, row, positions, offsets, *, max_interactions=1, deterministic=False, consolidate_rays=False,
             ray_samples=RAY_SAMPLES, specular=True, diagnostic=False, path_limit=RAY_SAMPLES,
             candidate_counts=None, skip_receivers=0, components=None, solver=None, receiver_offsets=None):
    """The complete scene and AP are used only to generate the observation and evaluation strata."""
    from sionna.rt import PathSolver, Receiver, Transmitter
    from sionna.rt.constants import InteractionType
    from run_objectnav_ap_radio import habitat_to_glb

    ap, = geometry["floors"][row["floor"]]["candidates"]
    config = geometry["config"]
    truth = ap["xyz"]
    tx = habitat_to_glb([truth], config["ap_height_above_floor_m"])[0]
    rx = habitat_to_glb(positions, config["rx_height_above_floor_m"])
    _, crossings = structure.links(truth, positions)
    world.add(Transmitter(name="transmitter", position=tx.tolist(), power_dbm=TX_DBM))
    for idx, p in enumerate(rx):
        world.add(Receiver(name=f"rx-{idx}", position=p.tolist()))
    if solver is None:
        solver = PathSolver(deterministic=True) if deterministic else PathSolver()
    if candidate_counts is not None:
        # Sionna RT 2.2, before validation. Fail closed if the instrumentation changes.
        validate = solver._image_method
        def record(*args, **kwargs):
            candidate_counts.append(int(kwargs["paths"].buffer_size))
            return validate(*args, **kwargs)
        solver._image_method = record
    paths = solver(world, max_depth=max_interactions, max_num_paths_per_src=path_limit,
                   samples_per_src=ray_samples, los=True, specular_reflection=specular,
                   refraction=True, diffuse_reflection=False, seed=86)
    a_real, a_imag = paths.a
    gains = np.asarray(a_real)[:, 0, 0, 0, :] + 1j * np.asarray(a_imag)[:, 0, 0, 0, :]
    valid = np.asarray(paths.valid)[:, 0, :]
    interactions = np.asarray(paths.interactions)[:, :, 0, :] if valid.size else np.zeros((0, *valid.shape), dtype=int)
    vertices = np.asarray(paths.vertices)[:, :, 0, :, :] if consolidate_rays and valid.size else None
    delays = np.asarray(paths.tau)[:, 0, :]
    theta, phi = [np.asarray(p)[:, 0, :] for p in (paths.theta_r, paths.phi_r)]
    packets, evidence = [], []
    seed = int.from_bytes(hashlib.sha256(row["case"].encode()).digest()[:8], "big")
    rng = np.random.default_rng(seed)
    # Keep each receiver's original timing and complex noise draws across batch splits.
    if receiver_offsets is None:
        receiver_offsets = range(skip_receivers, skip_receivers+len(gains))
    if len(receiver_offsets) != len(gains) or (skip_receivers and receiver_offsets[0] != skip_receivers):
        raise ValueError("Receiver sequence changed")
    cursor = 0
    for i, gain in enumerate(gains):
        if receiver_offsets[i] < cursor:
            raise ValueError("Receiver offsets must be strictly increasing")
        while cursor < receiver_offsets[i]:
            rng.uniform(60e-9, 100e-9)
            rng.normal(size=(2, offsets.shape[1], len(FREQUENCIES)))
            cursor += 1
        cursor += 1
        kept = valid[i].copy()
        duplicates = 0
        if vertices is not None and kept.any():
            from objectnav_receiver_v2 import unique_rays
            types = interactions[:, i, kept]
            reflected = np.any(types & InteractionType.SPECULAR, axis=0)
            distinct = unique_rays(types, vertices[:, i, kept, :], delays[i, kept], reflected)
            kept[np.flatnonzero(kept)[~distinct]] = False
            duplicates = int((~distinct).sum())
        ch = gain[kept]
        t, p = theta[i][kept], phi[i][kept]
        directions = np.column_stack((np.sin(t)*np.cos(p), np.sin(t)*np.sin(p)))
        array = np.exp(2j*np.pi/WAVELENGTH * (offsets[i] @ directions.T))
        # Unknown packet-wide timing shift does not expose absolute propagation time.
        tau = delays[i][kept] + rng.uniform(60e-9, 100e-9)
        taps = ch[:, None] * np.exp(-2j*np.pi*tau[:, None]*FREQUENCIES)
        clean = array @ taps
        power = float(np.mean(np.abs(clean)**2))
        dbm = TX_DBM + 10*math.log10(power) if power else None
        noise = (rng.normal(size=clean.shape) + 1j*rng.normal(size=clean.shape))
        noise *= 10 ** ((RX_NOISE_DBM-TX_DBM)/20) / math.sqrt(2)
        if components is not None:
            # Private simulator output only. Reuse the very same paths and noise at each yaw.
            components.append((directions, taps, noise))
        available = dbm is not None and dbm >= RX_NOISE_DBM + MIN_SNR_DB
        measured = clean + noise
        # RSSI is derived from the same noisy packet that the CSI estimator receives.
        packets.append((TX_DBM + 10*math.log10(float(np.mean(np.abs(measured)**2))), measured) if available else None)
        evidence.append({"blocked": bool(crossings[i]), "paths": int(kept.sum()), "available": available,
                         "clean_dbm": dbm,
                         "reflection": bool(np.any(interactions[:, i, kept] & InteractionType.SPECULAR)),
                         "refraction": bool(np.any(interactions[:, i, kept] & InteractionType.REFRACTION))})
        if diagnostic:
            valid_paths = interactions[:, i, kept]
            depths = np.count_nonzero(valid_paths,axis=0)
            pure = np.any(valid_paths & InteractionType.REFRACTION,axis=0) & ~np.any(
                valid_paths & InteractionType.SPECULAR,axis=0)
            evidence[-1].update(raw_valid=int(valid[i].sum()), min_depth=int(depths.min()) if len(depths) else None,
                                pure_transmission=int(pure.sum()), nonzero=int(np.count_nonzero(ch)))
        if consolidate_rays:
            evidence[-1]["duplicate_rays_removed"] = duplicates
    for idx in range(len(rx)):
        world.remove(f"rx-{idx}")
    world.remove("transmitter")
    return truth[::2], packets, evidence


def covariance(channel):
    """Approximate earliest detectable component using only the received packet."""
    window = np.hanning(channel.shape[1])
    impulse = np.fft.ifft(channel * window, n=128, axis=1)
    power = (np.abs(impulse)**2).sum(axis=0)
    gate = np.flatnonzero((power >= .35*power.max()) & (np.arange(len(power)) < len(power)//2))
    if not len(gate):
        return None
    # Retain the earliest peak rather than its leading window edge.
    first = int(gate[0])
    peak = first + int(np.argmax(power[first:first+4]))
    taps = impulse[:, max(0, peak-1):peak+2]
    corr = taps @ taps.conj().T
    return corr / np.trace(corr).real


def estimate(positions, offsets, packets, bounds):
    present = np.array([p is not None for p in packets])
    fit_status = "estimated"
    if present.sum() < 3 or np.linalg.norm(np.ptp(positions[present], axis=0)) < MIN_SPAN_M:
        return dict.fromkeys(METHODS), "insufficient_packets_or_motion"
    points = positions[present]
    reading = np.array([p[0] for p in packets if p is not None])
    observed = [covariance(p[1]) if p is not None else None for p in packets]
    reference = TX_DBM + 20*math.log10(WAVELENGTH / (4 * math.pi))

    def costs(candidates, mode):
        range_m = np.sqrt(np.sum((candidates[:, None, :] - points)**2, axis=-1) + 1.)
        errors = np.minimum(((reference - 20*np.log10(range_m) - reading) / 6.)**2, 16.).mean(axis=1)
        if mode == "rssi":
            return errors
        losses = []
        for i, corr in enumerate(observed):
            if corr is None:
                continue
            direction = candidates - positions[i]
            distance = np.sqrt(np.sum(direction**2, axis=1) + 1.)
            planar = direction / distance[:, None]
            wave = np.exp(2j*np.pi/WAVELENGTH * (planar @ offsets[i].T))
            coherence = np.sum(wave.conj() * (wave @ corr.T), axis=1).real / wave.shape[1]
            losses.append(1. - coherence)
        if not losses:
            return np.full(len(candidates), 1e9)
        loss = np.mean(losses, axis=0)
        return loss if mode == "csi" else loss + .08 * errors

    estimates = {"rssi": search_grid(bounds, lambda xy: costs(xy, "rssi"))[0].tolist()}
    csi_points = positions[[v is not None for v in observed]]
    if len(csi_points) < 3 or np.linalg.norm(np.ptp(csi_points, axis=0)) < MIN_SPAN_M:
        estimates.update(csi=None, fusion=None)
        return estimates, "insufficient_angle_observations"
    for method in ("csi", "fusion"):
        estimates[method] = search_grid(bounds, lambda xy: costs(xy, method))[0].tolist()
    return estimates, fit_status


def evaluate(world, structure, row, trajectory, full_trace):
    geometry = frozen_geometry(row["case"], row)
    trace = trajectory["trace"]
    episode_end = trajectory["navigation"]["scored_actions"]
    last = episode_end if full_trace else min(CHECKPOINTS[-1], episode_end)
    indexes, xyz, offsets = receiver_poses(trace, geometry, TURN_DEGREES, last)
    truth, packets, evidence = simulate(world, structure, geometry, row, xyz, offsets)
    return evaluate_packets(row, trace, episode_end, last, indexes, xyz, offsets, truth, packets, evidence)


def evaluate_packets(row, trace, episode_end, last, indexes, xyz, offsets, truth, packets, evidence):
    steps = sorted(set((last, *(i for i in CHECKPOINTS if i <= last))))
    results = {}
    for step in steps:
        use = int(np.searchsorted(indexes, step, side="right"))
        prefix = xyz[:use, [0, 2]].copy()
        prefix[:, 1] *= -1
        bounds = (prefix.min(axis=0) - 8., prefix.max(axis=0) + 8.)
        points, status = estimate(prefix, offsets[:use], packets[:use], bounds)
        estimate_xz = {m: None if p is None else [p[0], -p[1]] for m, p in points.items()}
        results[str(step)] = {"step": step, "status": status, "trajectory_xz": [p[::2] for p in trace["positions"][:step+1]],
                              "sample_count": use, "packets": sum(x["available"] for x in evidence[:use]),
                              "reflection_packets": sum(x["available"] and x["reflection"] for x in evidence[:use]),
                              "refraction_packets": sum(x["available"] and x["refraction"] for x in evidence[:use]),
                              "multi_path_packets": sum(x["available"] and x["paths"] > 1 for x in evidence[:use]),
                              "blocked_points": sum(x["blocked"] for x in evidence[:use]),
                              "blocked_with_packet": sum(x["blocked"] and x["available"] for x in evidence[:use]),
                              "estimates": estimate_xz, "ap": truth,
                              "errors_m": {m: None if p is None else math.dist(truth, p) for m, p in estimate_xz.items()}}
    return {"case": row["case"], "scene": row["scene"], "floor": row["floor"], "category": row["category"],
            "checkpoints": results, "final_step": last, "episode_end_step": episode_end}


def run(manifest_path, scene, out):
    import drjit as dr

    dr.set_thread_count(2)
    manifest = json.loads(manifest_path.read_bytes())
    if manifest["execution_commit"] != commit() or manifest["source_pins"] != PINS:
        raise ValueError("Manifest not generated by this version")
    rows = [r for r in manifest["cases"] if r["scene"] == scene]
    verified_json(PROFILE, manifest["source"]["profile_sha256"])
    trace = {t["case"]: t for t in verified_json(SOURCE / "results.json", PINS["results.json"]) if t["track"] == "no_signal"}
    scratch = out.parent / scene
    scratch.mkdir(exist_ok=False)
    world, structure = make_scene(frozen_geometry(rows[0]["case"], rows[0]), scratch)
    tasks = []
    for row in rows:
        tasks.append(evaluate(world, structure, row, trace[row["case"]], manifest["settings"].get("full_trace", False)))
        print(row["case"], tasks[-1]["final_step"], list(tasks[-1]["checkpoints"]), flush=True)
    write(out, {"manifest_sha256": digest(manifest_path), "execution_commit": commit(), "tasks": tasks})


def metrics(rows):
    result = {}
    for m in METHODS:
        valid = [r for r in rows if r["errors_m"][m] is not None]
        errors = [r["errors_m"][m] for r in valid]
        paired = [r["errors_m"]["rssi"] for r in valid if r["errors_m"]["rssi"] is not None]
        result[m] = {"available": len(valid), "within_2m": sum(e <= 2 for e in errors),
                     "median_m": float(np.median(errors)) if errors else None,
                     "max_m": max(errors, default=None),
                     "paired_rssi_median_m": float(np.median(paired)) if paired else None}
    return {"eligible": len(rows), "methods": result}


def report(manifest_path, folder, out):
    manifest = json.loads(manifest_path.read_bytes())
    sha = digest(manifest_path)
    parts = [json.loads((folder / f"{scene}.json").read_bytes()) for scene in
             sorted({r["scene"] for r in manifest["cases"]})]
    tasks = [t for p in parts for t in p["tasks"]]
    if any(p["manifest_sha256"] != sha or p["execution_commit"] != commit() for p in parts):
        raise ValueError("Version or manifest mismatch")
    if len(tasks) != 20 or {t["case"] for t in tasks} != {r["case"] for r in manifest["cases"]}:
        raise ValueError("Expected the same twenty cases")
    final = [t["checkpoints"][str(t["final_step"])] for t in tasks]
    write(out, {"manifest_sha256": sha, "execution_commit": commit(), "settings": manifest["settings"], "tasks": tasks,
                "summary": {str(s): metrics([t["checkpoints"][str(s)] for t in tasks if str(s) in t["checkpoints"]])
                            for s in CHECKPOINTS} | {"final": metrics(final)},
                "at_final": {"all_blocked": metrics([r for r in final if r["blocked_points"] == r["sample_count"]]),
                             "some_clear": metrics([r for r in final if r["blocked_points"] < r["sample_count"]])}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    for name in ("freeze", "scene", "report"):
        stage = cmd.add_parser(name)
        if name != "freeze":
            stage.add_argument("manifest", type=Path)
        if name == "scene":
            stage.add_argument("scene", choices=sorted({name.split("/")[0] for name in EXPECTED_LAYOUTS}))
        if name == "report":
            stage.add_argument("folder", type=Path)
        if name == "freeze":
            stage.add_argument("--full-trace", action="store_true", help="include the scored episode end")
        stage.add_argument("output", type=Path)
    a = parser.parse_args()
    if a.command == "freeze":
        freeze(a.output, a.full_trace)
    elif a.command == "scene":
        run(a.manifest, a.scene, a.output)
    else:
        report(a.manifest, a.folder, a.output)


if __name__ == "__main__":
    main()
