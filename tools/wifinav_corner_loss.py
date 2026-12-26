"""Continuous RSSI loss features for propagation around a blocked floor-plan region."""

import numpy as np
import shapely


def visible(first, second, obstacle):
    """Grazing the boundary is allowed in a geometric diffraction proxy."""
    first, second = np.broadcast_arrays(first, second)
    lines = shapely.linestrings(np.stack((first, second), axis=-2))
    return shapely.relate_pattern(lines, obstacle, "F********")


def corner_features(source, receivers, obstacle):
    """Return a soft turn indicator and log excess path length.

    The source and receivers must be outside the obstacle interior. The
    shortest polyline around the polygon estimates the geometric detour.
    """
    if (not isinstance(obstacle, (shapely.Polygon, shapely.MultiPolygon))
            or obstacle.is_empty or not obstacle.is_valid):
        raise ValueError("expected a valid polygon or multipolygon")
    parts = shapely.get_parts(obstacle)
    if any(p.interiors for p in parts):
        raise ValueError("expected polygons without interior rings")
    vertices = np.concatenate([np.asarray(p.exterior.coords)[:-1] for p in parts])
    nodes = np.concatenate((source[None], vertices))
    if shapely.contains_xy(obstacle, *source) or shapely.contains_xy(obstacle, *receivers.T).any():
        raise ValueError("transmitter or receiver inside corner obstacle")
    a, b = nodes[:, None], nodes[None, :]
    graph = np.where(visible(a, b, obstacle), np.linalg.norm(a - b, axis=-1), np.inf)
    np.fill_diagonal(graph, 0.)
    for via in range(len(nodes)):
        graph = np.minimum(graph, graph[:, via, None] + graph[via, None, :])
    a, b = nodes[:, None], receivers[None, :]
    approach = np.where(visible(a, b, obstacle), np.linalg.norm(a - b, axis=-1), np.inf)
    path = (graph[0, :, None] + approach).min(axis=0)
    direct = np.linalg.norm(source - receivers, axis=1)
    excess = np.maximum(path - direct, 0.)
    if not np.isfinite(excess).all():
        raise ValueError("no visible detour")
    blend = np.minimum(excess, 1.)
    turn = blend ** 2 * (3. - 2. * blend)
    return np.column_stack((turn, np.log1p(excess)))
