"""Causal, lightweight CSI and RSSI comparison arms for the known-AP diagnostic."""
from dataclasses import dataclass

import numpy as np
from scipy.optimize import nnls
from scipy.spatial.distance import cdist

from audit_objectnav_ap_receiver import TX_DBM, WAVELENGTH

METHODS = ("free_space", "packet_rssi", "packet_rssi_local", "multiscale_rssi", "relative_csi_field",
           "directional_components", "virtual_source_ekf")
ARRAY = np.array([[-1, -1], [-1, 1], [1, -1], [1, 1]]) * WAVELENGTH / 4
ANGLES = np.linspace(-np.pi, np.pi, 72, endpoint=False)
DIRECTIONS = np.column_stack((np.cos(ANGLES), np.sin(ANGLES)))
REFERENCE_DBM = TX_DBM + 20 * np.log10(WAVELENGTH / (4 * np.pi))
WEAK_DBM = -75.
FIT_MIN = 4
FIELD_SCALES_M = (.5, 2.)
FIELD_RIDGE = .25
ANGLE_GATE = np.deg2rad(20)


def ranges(p, q, height):
    return np.sqrt(cdist(p, q, "sqeuclidean") + height**2)


def wrap(angle):
    return (angle + np.pi) % (2 * np.pi) - np.pi


def bearing(delta):
    return np.arctan2(delta[..., 1], delta[..., 0])


def planar(xz):
    return xz * [1, -1]


def array_offsets(yaw):
    x_axis = np.column_stack((np.cos(yaw), np.sin(yaw)))
    y_axis = np.column_stack((-np.sin(yaw), np.cos(yaw)))
    return ARRAY[None, :, :1] * x_axis[:, None, :] + ARRAY[None, :, 1:] * y_axis[:, None, :]


class PacketHistory:
    def __init__(self, samples, csi):
        seen = [row for row in samples if row["received"]]
        self.steps = np.array([row["step"] for row in seen], dtype=int)
        indices = [row["csi_index"] for row in seen]
        if indices != list(range(len(csi))) or np.any(np.diff(self.steps) <= 0):
            raise ValueError("Packets must be in timestamp and archive index order")
        if not np.isfinite(csi).all():
            raise ValueError("Nonfinite channel")
        self.points = np.asarray([row["position_xyz"][::2] for row in seen]).reshape(-1, 2)
        self.readings = np.array([row["rssi_dbm"] for row in seen])
        self.csi = csi
        fixed_rssi = TX_DBM + 10 * np.log10(np.mean(np.abs(csi)**2, axis=(1, 2)))
        if not np.allclose(self.readings, fixed_rssi, atol=1e-4, rtol=0):
            raise ValueError("CSI and RSSI did not come from the same packet")
        self.offsets = array_offsets(np.deg2rad([row["yaw_deg"] for row in seen]))
        # Project to the best resolved horizontal arrival. Smooth wideband beam power
        # over the recorded tones to avoid dependence on a shared packet timing phase.
        steering = np.exp(2j * np.pi / WAVELENGTH * (self.offsets @ DIRECTIONS.T))
        response = np.einsum("pam,paf->pmf", steering.conj(), csi) / len(ARRAY)
        self.beam = np.mean(np.abs(response)**2, axis=-1)
        self.strongest = np.argmax(self.beam, axis=-1)
        self.cache = {}

    def count(self, step):
        return int(np.searchsorted(self.steps, step, side="right"))

    def direction_models(self, n, ap, height):
        if n not in self.cache:
            points = planar(self.points[:n])
            readings = self.readings[:n]
            angles = ANGLES[self.strongest[:n]]
            strength = self.beam[np.arange(n), self.strongest[:n]]
            proposal = triangulate(points, angles, ap)
            components = [[ap], [ap]]
            for index, location in enumerate(proposal):
                if location is not None:
                    components[index].append(location)
            self.cache[n] = tuple(
                fit_components(points, readings, np.asarray(poles), height, strength)
                for poles in components)
        return self.cache[n]


def path_loss(ap, points, height):
    return 20 * np.log10(ranges(points, ap[None, :], height)[:, 0])


def local_adjustment(local_map, ap, past, targets, weights):
    hits, _ = local_map.trace(ap[None, :], np.concatenate((past, targets)))
    neighbor_hits = weights @ hits[0, :len(past)]
    return -5. * (hits[0, len(past):] - neighbor_hits)


def radial_kernel(distances):
    return np.mean([np.exp(-.5 * (distances / s)**2) for s in FIELD_SCALES_M], axis=0)


def spatial_fields(history, n, ap, height, targets, residual, target_loss):
    points = history.points[:n]
    center = np.median(residual)
    kernel = radial_kernel(cdist(points, points))
    query = radial_kernel(cdist(targets, points))
    weights = np.linalg.solve(kernel + FIELD_RIDGE * np.eye(n), query.T).T
    rssi = center + weights @ (residual - center) - target_loss

    # Remove the known direct array phase and each tone's common phase.
    delta = planar(ap - points)
    expected_direction = delta / ranges(points, ap[None, :], height)
    phase = np.exp(-2j * np.pi / WAVELENGTH *
                   np.einsum("pai,pi->pa", history.offsets[:n], expected_direction))
    corrected = history.csi[:n] * phase[..., None]
    anchor = corrected[:, :1, :]
    relative = corrected * np.exp(-1j * np.angle(anchor))
    normalized = relative * 10**((path_loss(ap, points, height) + TX_DBM - center) / 20)[:, None, None]
    predicted = 1. + weights @ (normalized.reshape(n, -1) - 1.)
    power = np.mean(np.abs(predicted)**2, axis=1)
    csi = center - target_loss + 10 * np.log10(np.maximum(power, 1e-8))
    return rssi, csi


def triangulate(points, angles, ap):
    """Fit the strongest specular track using only estimated historical bearings."""
    i, j = np.triu_indices(len(points), 1)
    headings = np.column_stack((np.cos(angles), np.sin(angles)))
    ray = headings[i]
    other = headings[j]
    delta = points[j] - points[i]
    det = ray[:, 0] * other[:, 1] - ray[:, 1] * other[:, 0]
    active = (np.abs(det) >= .25) & (np.linalg.norm(delta, axis=1) >= .6)
    i, j, ray, other, delta, det = (a[active] for a in (i, j, ray, other, delta, det))
    along = (delta[:, 0] * other[:, 1] - delta[:, 1] * other[:, 0]) / det
    other_along = (delta[:, 0] * ray[:, 1] - delta[:, 1] * ray[:, 0]) / det
    keep = (along >= .15) & (other_along >= .15) & (along <= 25.) & (other_along <= 25.)
    proposals = points[i[keep]] + along[keep, None] * ray[keep]
    proposals = proposals[np.linalg.norm(proposals - ap, axis=1) > 1.]
    if not len(proposals):
        return None, None
    errors = np.abs(wrap(bearing(proposals[:, None, :] - points[None, :, :]) - angles))
    inliers = errors <= ANGLE_GATE
    costs = np.minimum((errors / ANGLE_GATE)**2, 1.).mean(axis=1)
    best = np.argmin(costs)
    accepted = inliers[best]
    if accepted.sum() < max(3, np.ceil(len(points) * .25)):
        return None, None

    normals = np.column_stack((-headings[accepted, 1], headings[accepted, 0]))
    positions = points[accepted]
    track, _, rank, _ = np.linalg.lstsq(normals, np.sum(positions * normals, axis=1), rcond=None)
    if rank < 2 or np.linalg.norm(track - proposals[best]) > 2.:
        track = proposals[best]
    indices = np.flatnonzero(accepted)
    seed = proposals[best]
    # Initialize with the earliest non-parallel accepted pair, then process later angles.
    for first, second in zip(indices, indices[1:]):
        ray_first, ray_second = headings[[first, second]]
        basis = np.column_stack((ray_first, -ray_second))
        if abs(np.linalg.det(basis)) < .25 or np.linalg.norm(points[first] - points[second]) < .6:
            continue
        first_range, second_range = np.linalg.solve(basis, points[second] - points[first])
        if .15 <= first_range <= 25. and .15 <= second_range <= 25.:
            seed = points[first] + first_range * ray_first
            indices = indices[indices > second]
            break
    return track, refine_ekf(seed, points[indices], angles[indices])


def refine_ekf(location, points, angles):
    location = location.copy()
    covariance = np.eye(2) * 4.
    variance = np.deg2rad(10.)**2
    for point, angle in zip(points, angles):
        offset = location - point
        scale = offset @ offset
        if scale < .15**2:
            continue
        error = wrap(angle - bearing(offset))
        if abs(error) > ANGLE_GATE:
            continue
        design = np.array([-offset[1], offset[0]]) / scale
        gain = covariance @ design / (design @ covariance @ design + variance)
        location += gain * error
        update = np.eye(2) - np.outer(gain, design)
        covariance = update @ covariance @ update.T + variance * np.outer(gain, gain)
    return location


@dataclass
class Components:
    poles: np.ndarray
    powers: np.ndarray
    scale_dbm: float

    def forecast(self, points, height):
        power = (1 / ranges(points, self.poles, height)**2) @ self.powers
        return self.scale_dbm + 10 * np.log10(np.maximum(power, 1e-9))


def fit_components(points, readings, poles, height, strength):
    scale = float(np.median(readings))
    power = 10**((readings - scale) / 10)
    weights = np.sqrt(np.clip(strength / np.max(strength), .05, 1.))
    design = 1 / ranges(points, poles, height)**2
    strengths, _ = nnls(design * weights[:, None], power * weights)
    return Components(poles, strengths, scale)


def predict(history, step, ap, height, targets, local_map):
    n = history.count(step)
    target_loss = path_loss(ap, targets, height)
    free = REFERENCE_DBM - target_loss
    result = {**dict.fromkeys(METHODS, free), "packets": n, "virtual_sources": 0,
              "field_fitted": n >= FIT_MIN}
    if not n:
        return result
    past = history.points[:n]
    residual = history.readings[:n] + path_loss(ap, past, height)
    distance = cdist(targets, past)
    weights = np.exp(-distance / 1.5)
    weights /= weights.sum(axis=1, keepdims=True)
    rss = weights @ residual - target_loss
    local = rss + local_adjustment(local_map, ap, past, targets, weights)
    result.update(packet_rssi=rss, packet_rssi_local=local, multiscale_rssi=local,
                  relative_csi_field=local, directional_components=local, virtual_source_ekf=local)
    if n >= FIT_MIN:
        multiscale, csi = spatial_fields(history, n, ap, height, targets, residual, target_loss)
        correction = local - rss
        batch, ekf = history.direction_models(n, planar(ap), height)
        result["multiscale_rssi"] = multiscale + correction
        result["relative_csi_field"] = csi + correction
        result["virtual_sources"] = len(batch.poles) - 1
        if len(batch.poles) > 1:
            result["directional_components"] = batch.forecast(planar(targets), height) + correction
            result["virtual_source_ekf"] = ekf.forecast(planar(targets), height) + correction
    return result


def metrics(rows):
    result = {
        "candidates": len(rows), "without_packets": sum(r["packets"] == 0 for r in rows),
        "no_supported_paths": sum(not r["paths"] for r in rows),
        "with_virtual_source": sum(r["virtual_sources"] > 0 for r in rows),
        "field_fitted": sum(r["field_fitted"] for r in rows),
    }
    for target in ("truth_csi_dbm", "truth_multiwall_dbm"):
        groups = {
            "all_finite": [r for r in rows if r[target] is not None],
            "received_prefix": [r for r in rows if r[target] is not None and r["packets"]],
            "unvisited_received": [r for r in rows if r[target] is not None and r["packets"]
                                    and r["previous_visit_distance_m"] > .25],
            "received_and_occluded": [r for r in rows if r[target] is not None and r["packets"] and r["blocked"]],
            "common_fitted": [r for r in rows if r[target] is not None and r["virtual_sources"]],
        }
        result[target] = {}
        for group, sample in groups.items():
            if not sample:
                result[target][group] = None
                continue
            truth = np.array([r[target] for r in sample])
            scores = {}
            for method in METHODS:
                estimate = np.array([r["predictions"][method] for r in sample])
                error = np.abs(estimate - truth)
                scores[method] = {
                    "mae_db": float(error.mean()), "median_error_db": float(np.median(error)),
                    "within_3": int(np.sum(error <= 3.)), "within_5": int(np.sum(error <= 5.)),
                    "weak_as_safe": int(np.sum((truth < WEAK_DBM) & (estimate >= WEAK_DBM))),
                }
            result[target][group] = {"n": len(sample), "weak": int(np.sum(truth < WEAK_DBM)), "methods": scores}
    return result
