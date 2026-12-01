"""Point RSSI prediction using the same historical samples with or without map evidence."""
import numpy as np

NEIGHBORS = 12
DISTANCE_SCALE_M = 1.5
OBSTACLE_WEIGHT = .5
UNKNOWN_FRACTION_WEIGHT = .5


def predict_frontier_rssi(cells, candidates, observed_map, *, include_support=False):
    """Predict at the supplied candidate coordinates, using no endpoint labels."""
    if not cells:
        raise ValueError("Frontier prediction requires a current or past RSSI observation")
    xy = np.asarray([p for p, _ in cells])
    measured = np.asarray([rssi for _, rssi in cells])
    candidates = np.asarray(candidates)
    distances = np.linalg.norm(candidates[:, None, :] - xy[None, :, :], axis=-1)
    indexes = np.argsort(distances, axis=1, kind="stable")[:, :NEIGHBORS]
    results = []
    for target, whole, nearest in zip(candidates, distances, indexes):
        distance = whole[nearest]
        radio = measured[nearest]
        base = np.exp(-(distance - distance.min()) / DISTANCE_SCALE_M)
        blocked, unknown = observed_map.trace(target[None, :], xy[nearest])
        blocked, unknown = blocked[0], unknown[0]
        fraction = np.divide(unknown, distance, out=np.zeros_like(unknown), where=distance > 0.)
        adjusted = base * OBSTACLE_WEIGHT ** blocked * UNKNOWN_FRACTION_WEIGHT ** fraction
        result = {
            "history_dbm": float(np.average(radio, weights=base)),
            "local_map_dbm": float(np.average(radio, weights=adjusted)),
            "nearest_measurement_m": float(distance.min()),
            "support_cells": len(nearest), "observed_blocked_links": int(np.count_nonzero(blocked)),
            "mean_unknown_fraction": float(fraction.mean()),
        }
        if include_support:
            result["support"] = [
                {"xz": xy[i].tolist(), "rssi_dbm": float(measured[i]), "distance_m": float(d),
                 "obstacle_segments": int(hits), "unknown_fraction": float(unknown_ratio),
                 "history_weight": float(hw), "map_weight": float(mw)}
                for i, d, hits, unknown_ratio, hw, mw in zip(
                    nearest, distance, blocked, fraction, base / base.sum(), adjusted / adjusted.sum())
            ]
        results.append(result)
    return results
