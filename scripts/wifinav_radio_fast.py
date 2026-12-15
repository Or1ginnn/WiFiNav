"""Offline RSSI only. Reuse Sionna paths across the legacy capacity splits."""
import math
from hashlib import sha256
from pathlib import Path

import numpy as np

from wifinav_v2_rebuild import BATCH, CAP, isolate_receivers

# Only the primary 200k-ray solve. Do not allocate the wide buffer on heavy retries.
RAYS = 200_000
DEPTH = 12
WIDE = 2_000_000
CASE = "offline-power-only"
SEED = int.from_bytes(sha256(CASE.encode()).digest()[:8], "big")


def initialize():
    """Call once in a dedicated worker, after selecting the Mitsuba variant."""
    from sionna.rt.path_solvers import paths, path_solver
    for module, expected in (
        (paths, "5ad56ec10f8587b39fa8db16be6b4264ebd2494ddee56b41224ee07d725b645c"),
        (path_solver, "421c3926a2d9c8dc77c7323752f04d4f9bfba79c5d8a3faa6494806d51a6d71b"),
    ):
        if sha256(Path(module.__file__).read_bytes()).hexdigest() != expected:
            raise RuntimeError("Unverified Sionna path layout")
    isolate_receivers()


def slots(counts, limit=CAP):
    """Recover each receiver's RNG slot in the original recursive split tree."""
    if sum(counts) < limit:
        return list(range(len(counts)))
    if len(counts) < 2:
        raise ValueError("Original singleton would saturate")
    mid = (len(counts) + 1) // 2
    return slots(counts[:mid], limit) + slots(counts[mid:], limit)


def columns(rx, scatter, shape):
    """Invert GPU scatter in stable ray generation order, excluding padding."""
    if (rx.shape != scatter.shape or rx.ndim != 1 or np.any(rx < 0) or np.any(scatter < 0) or
            np.any(rx >= shape[0]) or np.any(scatter >= shape[1])):
        raise ValueError("Unexpected path indices")
    grouped = [scatter[rx == i] for i in range(shape[0])]
    if any(not np.array_equal(np.sort(ids), np.arange(len(ids))) for ids in grouped):
        raise ValueError("Non-unique path index or unexpected padding")
    return grouped


def time_offsets():
    # Match audit_objectnav_ap_receiver.simulate, including intervening noise draws.
    rng = np.random.default_rng(SEED)
    values = []
    for _ in range(BATCH):
        values.append(rng.uniform(60e-9, 100e-9))
        rng.normal(size=(2, 4, 64))
    return values


TIMING = time_offsets()


class Saturated(Exception):
    pass


def solve_once(world, xyz, tx, cap, counts_log):
    from sionna.rt import PathSolver, Receiver, Transmitter
    from audit_objectnav_ap_receiver import TX_DBM
    solver = PathSolver(deterministic=True)
    validate = solver._image_method
    counts = []

    before = len(counts_log)

    def check(*args, **kwargs):
        candidates = kwargs["paths"]
        size = candidates.buffer_size
        counts_log.append((len(xyz), size))
        if size >= cap:
            raise Saturated
        if size >= CAP:
            # Only these batches would have split under the original capacity.
            ids = np.asarray(candidates.target_indices)
            counts.extend(np.bincount(ids, minlength=len(xyz)).tolist())
            if len(counts) != len(xyz) or sum(counts) != size:
                raise ValueError("Unexpected candidate layout")
        return validate(*args, **kwargs)

    solver._image_method = check
    if world.transmitters or world.receivers:
        raise ValueError("Expected a dedicated empty offline scene")
    added = []
    try:
        world.add(Transmitter(name="transmitter", position=tx.tolist(), power_dbm=TX_DBM))
        added.append("transmitter")
        for i, point in enumerate(xyz):
            name = f"rx-{i}"
            world.add(Receiver(name=name, position=point.tolist()))
            added.append(name)
        paths = solver(world, max_depth=DEPTH, max_num_paths_per_src=cap,
                       samples_per_src=RAYS, los=True, specular_reflection=True,
                       refraction=True, diffuse_reflection=False, seed=86)
    finally:
        for name in reversed(added):
            world.remove(name)
    if len(counts_log) != before + 1:
        raise RuntimeError("Missing capacity instrumentation")
    return paths, slots(counts) if counts else list(range(len(xyz)))


def powers(paths, timing):
    """Same 4 x 64 clean channel and deduplication as the offline reference."""
    from audit_objectnav_ap_receiver import FREQUENCIES, TX_DBM, WAVELENGTH
    from objectnav_receiver_v2 import unique_rays
    from sionna.rt.constants import InteractionType
    sides = np.array([[-1, -1], [-1, 1], [1, -1], [1, 1]]) * WAVELENGTH / 4
    good = np.asarray(paths.valid)[:, 0, :]
    if good.shape[0] != len(timing):
        raise ValueError("Unexpected receiver count")
    if not good.size:
        return [(np.nan, 0)] * len(timing)
    ids = columns(np.asarray(paths._rx_ind), np.asarray(paths._path_ind), good.shape)
    if any(not good[i, idx].all() or len(idx) != good[i].sum() for i, idx in enumerate(ids)):
        raise ValueError("Unexpected valid ray count")
    re, im = paths.a
    gains = np.asarray(re)[:, 0, 0, 0, :] + 1j * np.asarray(im)[:, 0, 0, 0, :]
    delays, theta, phi = [np.asarray(x)[:, 0, :] for x in (paths.tau, paths.theta_r, paths.phi_r)]
    types = np.asarray(paths.interactions)[:, :, 0, :]
    vertices = np.asarray(paths.vertices)[:, :, 0, :, :]
    result = []
    for i, idx in enumerate(ids):
        if not len(idx):
            result.append((np.nan, 0))
            continue
        seq = types[:, i, idx]
        keep = unique_rays(seq, vertices[:, i, idx, :], delays[i, idx],
                           np.any(seq & InteractionType.SPECULAR, axis=0))
        chosen = idx[keep]
        t, p = theta[i, chosen], phi[i, chosen]
        directions = np.column_stack((np.sin(t)*np.cos(p), np.sin(t)*np.sin(p)))
        array = np.exp(2j*np.pi/WAVELENGTH * (sides @ directions.T))
        tau = delays[i, chosen] + TIMING[timing[i]]
        taps = gains[i, chosen, None] * np.exp(-2j*np.pi*tau[:, None]*FREQUENCIES)
        power = float(np.mean(np.abs(array @ taps)**2))
        result.append((TX_DBM + 10*math.log10(power) if power else np.nan, len(chosen)))
    return result


def primary(world, geometry, floor, positions, counts_log, *, wide=True):
    """Preserve original order, signal scale and unresolved markers. No packet synthesis."""
    from run_objectnav_ap_radio import habitat_to_glb
    cfg = geometry["config"]
    ap, = geometry["floors"][floor]["candidates"]
    tx = habitat_to_glb([ap["xyz"]], cfg["ap_height_above_floor_m"])[0]
    rx = habitat_to_glb(positions, cfg["rx_height_above_floor_m"])
    cap = WIDE if wide else CAP

    def batch(points):
        try:
            return powers(*solve_once(world, points, tx, cap, counts_log))
        except Saturated:
            if len(points) == 1:
                raise ValueError("Saturated single receiver")
        return [v for part in np.array_split(points, 2) for v in batch(part)]

    return [v for j in range(0, len(rx), BATCH) for v in batch(rx[j:j+BATCH])]
