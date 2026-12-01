#!/usr/bin/env python3
"""Test motion-induced CSI bearing on the original ten VLFM trajectories."""
import argparse
import hashlib
import math
from pathlib import Path
import subprocess

import numpy as np
from scipy.interpolate import RegularGridInterpolator

from audit_objectnav_ap_grid import search_grid
from audit_objectnav_ap_reproduction import CELL_M, PINS, StructuralRays, write
from audit_objectnav_vlfm_maps import MANIFEST_SHA, PRIOR, PRIOR_SHA, ROOT, SOURCE, STEPS, verified_json
from audit_objectnav_ap_local_map import SEARCH_MARGIN_M, RADIO_HEIGHT_DIFFERENCE_M

BASELINE = ROOT / "runtime/diagnostics/objectnav_ap_vlfm_maps_20261201/results.json"
BASELINE_SHA = "e258567e48deb27cb9fca18a04d8047de3e21296f2c2ef036d2eb6fab741347b"
FREQUENCY_HZ = 5.54e9
WAVELENGTH_M = 299792458 / FREQUENCY_HZ
SPATIAL_STEP_M = .005
WINDOW_M = .50
MIN_WINDOWS = 2
MIN_SAMPLES_PER_WINDOW = 25
SNR_DB = 3.
RSSI_WEIGHT = .15
CHANNELS = ("ideal_direct", "noisy_direct", "blocked_unavailable")
METHODS = ("rssi_only", "local_map", *(f"{m}_{channel}" for channel in CHANNELS for m in ("csi", "fusion")))


def densify(xyz):
    """Interpolate moving segments in arc length; no synthetic samples during turns in place."""
    distance = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xyz[:, [0, 2]], axis=0), axis=1))]
    distinct = np.r_[True, np.diff(distance) > 1e-9]
    arc = np.arange(0., distance[-1] + 1e-9, SPATIAL_STEP_M)
    return arc, np.column_stack([np.interp(arc, distance[distinct], axis[distinct]) for axis in xyz.T])


def synthesize(arc, xyz, ap, radio, seed):
    """Apply Dijkstra's reciprocal direct-path model. AP truth stays in the sensor."""
    vertical = radio.config["ap_height_above_floor_m"] - radio.config["rx_height_above_floor_m"]
    if vertical != RADIO_HEIGHT_DIFFERENCE_M:
        raise ValueError("Changed height offset")
    ranges, crossings = radio.links(ap, xyz)
    # Timestamp proxies are based on the paper's speed, using interpolated positions.
    t = arc / .188
    clock = 2 * np.pi * (10. * t + .02 * np.sin(2 * np.pi * .7 * t))
    phase = -2 * np.pi * ranges / WAVELENGTH_M
    forward = np.exp(1j * (phase + clock)) / ranges
    backward = np.exp(1j * (phase - clock)) / ranges
    gaussian = np.random.default_rng(seed).standard_normal((len(xyz), 4))
    scale = ranges * math.sqrt(2 * 10**(SNR_DB/10))
    noise_forward = (gaussian[:, 0] + 1j * gaussian[:, 1]) / scale
    noise_backward = (gaussian[:, 2] + 1j * gaussian[:, 3]) / scale
    ideal = forward * backward
    measured = (forward + noise_forward) * (backward + noise_backward)
    present = np.asarray([not line for line in crossings])
    # Use the same noisy observations when available. No reflected signal is generated.
    return dict(zip(CHANNELS, (ideal, measured, np.where(present, measured, 0j))))


def bearing_profiles(arc, xy, measurements):
    """Compute windowed Bartlett profiles, retaining all azimuth peaks."""
    azimuth = np.deg2rad(np.arange(-180, 181, 2))
    elevation = np.deg2rad(np.arange(0, 91, 5))
    directions = np.column_stack((np.cos(azimuth), np.sin(azimuth)))
    planar = (directions[:, None, :] * np.cos(elevation)[None, :, None]).reshape(-1, 2)
    profiles = []
    for start in np.arange(0., arc[-1] - WINDOW_M + 1e-9, WINDOW_M):
        mask = (arc >= start) & (arc < start + WINDOW_M) & (np.abs(measurements) > 0)
        if np.count_nonzero(mask) < MIN_SAMPLES_PER_WINDOW:
            continue
        positions = xy[mask]
        extent = np.linalg.norm(np.ptp(positions, axis=0))
        if extent < .12:
            continue
        center = positions.mean(axis=0)
        values = measurements[mask]
        steering = np.exp(-4j * np.pi / WAVELENGTH_M * (planar @ (positions - center).T))
        power = (np.abs(steering @ values) / np.abs(values).sum())**2
        profile = power.reshape(len(azimuth), len(elevation))
        profiles.append((center, RegularGridInterpolator((azimuth, elevation), profile),
                         float(profile.max())))
    return profiles


def locate(positions, readings, bounds, profiles, calibration, *, fuse=False):
    if len(profiles) < MIN_WINDOWS:
        return None, None
    ref, decay = calibration
    def loss(candidates):
        terms = []
        for center, spectrum, peak in profiles:
            delta = candidates - center
            az = np.arctan2(delta[:, 1], delta[:, 0])
            el = np.arctan2(RADIO_HEIGHT_DIFFERENCE_M, np.linalg.norm(delta, axis=1))
            relative_power = spectrum(np.column_stack((az, el))) / peak
            terms.append(1. - relative_power)
        errors = np.mean(terms, axis=0)
        if fuse:
            distance = np.sqrt(np.sum((candidates[:, None, :] - positions)**2, axis=2)
                               + RADIO_HEIGHT_DIFFERENCE_M**2)
            modeled = ref - 10. * decay * np.log10(distance)
            errors += RSSI_WEIGHT * np.minimum(((modeled - readings) / 6.)**2, 9.).mean(axis=1)
        return errors
    best, value, _ = search_grid(bounds, loss)
    return best.tolist(), float(value)


def evaluate_task(row, archive, geometry, trace, radio, calibration):
    key = row["case"]
    ap, = geometry["floors"][row["floor"]]["candidates"]
    truth = ap["xyz"][::2]
    results = {}
    previous_sensor = None
    for step in STEPS:
        if str(step) not in archive["checkpoints"]:
            continue
        prior = archive["checkpoints"][str(step)]
        if prior["ap_xz_truth"] != truth:
            raise ValueError(f"AP truth changed: {key}")
        xyz = np.asarray(trace[:step + 1])
        if not np.array_equal(xyz[:, [0, 2]], np.asarray(archive["positions_xz"][:step+1])):
            raise ValueError(f"Trajectory changed: {key}")
        arc, samples = densify(xyz)
        positions = xyz[:, [0, 2]]
        _, ids = np.unique(np.floor(positions / CELL_M), axis=0, return_index=True)
        rssi = np.asarray(archive["rssi_dbm"][:step+1])[ids]
        seed = int.from_bytes(hashlib.sha256(f"csi-ap-20261201:{key}".encode()).digest()[:8], "big")
        sensor = synthesize(arc, samples, ap["xyz"], radio, seed)
        if previous_sensor is not None and any(
                not np.allclose(sensor[k][:len(previous_sensor[k])], previous_sensor[k], rtol=0., atol=1e-10)
                for k in CHANNELS):
            raise ValueError(f"CSI observations changed in the common prefix: {key}")
        previous_sensor = sensor
        bounds = (positions.min(axis=0) - SEARCH_MARGIN_M, positions.max(axis=0) + SEARCH_MARGIN_M)
        estimates = {m: prior["estimated_xz"][m] for m in METHODS[:2]}
        metadata = {}
        for channel in CHANNELS:
            views = bearing_profiles(arc, samples[:, [0, 2]], sensor[channel])
            metadata[channel] = {"samples": int(np.count_nonzero(sensor[channel])), "windows": len(views),
                                 "peaks": [peak for _, _, peak in views]}
            for name, fuse in (("csi", False), ("fusion", True)):
                label = f"{name}_{channel}"
                estimates[label], value = locate(positions[ids], rssi, bounds, views, calibration, fuse=fuse)
                metadata[channel][f"{name}_objective"] = value
        results[str(step)] = {"ap": truth, "estimates": estimates,
                              "errors_m": {m: None if p is None else math.dist(p, truth) for m, p in estimates.items()},
                              "sample_count": len(arc), "path_length_m": float(arc[-1]),
                              "truth_in_search_bounds": bool(np.all(bounds[0] <= truth) and np.all(truth <= bounds[1])),
                              "observations": metadata, "trajectory_xz": positions.tolist()}
    return {"case": key, "scene": row["scene"], "floor": row["floor"], "checkpoints": results}


def aggregate(tasks, step):
    rows = [t["checkpoints"][str(step)] for t in tasks if str(step) in t["checkpoints"]]
    result = {}
    for method in METHODS:
        available = [r for r in rows if r["errors_m"][method] is not None]
        errors = [r["errors_m"][method] for r in available]
        matched_rssi = [r["errors_m"]["rssi_only"] for r in available]
        result[method] = {"available": len(available), "median_m": float(np.median(errors)) if errors else None,
                          "within_2m": sum(e <= 2 for e in errors), "max_m": max(errors, default=None),
                          "paired_rssi_median_m": float(np.median(matched_rssi)) if matched_rssi else None}
    return {"eligible": len(rows), "methods": result}


def run(output):
    import drjit as dr
    dr.set_thread_count(2)
    manifest = verified_json(PRIOR / "manifest.json", MANIFEST_SHA)
    baseline = verified_json(BASELINE, BASELINE_SHA)
    if (baseline["source_manifest_sha256"], baseline["source_results_sha256"]) != (MANIFEST_SHA, PRIOR_SHA):
        raise ValueError("Locators differ in their source cohort")
    observations = {t["case"]: t for t in baseline["tasks"]}
    trace = {t["case"]: t["trace"]["positions"] for t in verified_json(SOURCE / "results.json", PINS["results.json"])
             if t["track"] == "no_signal"}
    tasks, radios = [], {}
    calibration = tuple(baseline["calibration"][k] for k in ("reference_dbm", "path_loss_exponent"))
    for row in manifest["cases"]:
        key = row["case"]
        geometry = verified_json(SOURCE / key / "geometry.json", row["source"]["geometry_sha256"])
        if row["scene"] not in radios:
            radios[row["scene"]] = StructuralRays(geometry)
        item = evaluate_task(row, observations.pop(key), geometry, trace[key], radios[row["scene"]], calibration)
        tasks.append(item)
        print(key, list(item["checkpoints"]), flush=True)
    if observations or len(tasks) != 10 or sum(len(r["checkpoints"]) for r in tasks) != 18:
        raise ValueError("Unexpected cohort membership")
    write(output, {"execution_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                   "reference_doi": "10.48550/arXiv.2410.01398", "baseline_sha256": BASELINE_SHA,
                   "manifest_sha256": MANIFEST_SHA, "source": manifest["source"],
                   "settings": {"frequency_hz": FREQUENCY_HZ, "spatial_step_m": SPATIAL_STEP_M, "window_m": WINDOW_M,
                                "min_windows": MIN_WINDOWS, "snr_db": SNR_DB, "rssi_weight": RSSI_WEIGHT},
                   "summary": {str(step): aggregate(tasks, step) for step in STEPS}, "tasks": tasks})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
