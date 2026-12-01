"""Point RSSI prediction using the same historical samples with or without map evidence."""
import math

import numpy as np

NEIGHBORS = 12
DISTANCE_SCALE_M = 1.5
OBSTACLE_WEIGHT = .5
UNKNOWN_FRACTION_WEIGHT = .5


def predict_frontier_rssi(cells, candidates, observed_map):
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
        results.append({
            "history_dbm": float(np.average(radio, weights=base)),
            "local_map_dbm": float(np.average(radio, weights=adjusted)),
            "nearest_measurement_m": float(distance.min()),
            "support_cells": len(nearest), "observed_blocked_links": int(np.count_nonzero(blocked)),
            "mean_unknown_fraction": float(fraction.mean()),
        })
    return results
