"""Conservative radio-wall candidates on a complete Z-up semantic triangle soup.

Run before selecting radio classes. Supplying the filtered wall mesh alone loses
the evidence needed to distinguish doors, windows and other labelled objects.
Outputs are detached triangle arrays. No source mesh or navigation data changes.
"""
import numpy as np


def _topology(tri):
    # Float32 positions from the GLB. Exact weld, including signed zero, never
    # round either side of a narrow opening onto a common coordinate.
    xyz = tri.reshape(-1, 3).copy()
    xyz[xyz == 0] = 0
    _, vertex = np.unique(xyz.view("V12").ravel(), return_inverse=True)
    vertex = vertex.astype(np.uint32).reshape(-1, 3)
    del xyz
    end = np.roll(vertex, -1, axis=1).ravel()
    start = vertex.ravel()
    keys = (np.minimum(start, end).astype(np.uint64) << 32) | np.maximum(start, end)
    order = np.argsort(keys)
    sorted_keys = keys[order]
    del keys, start, end
    changes = sorted_keys[1:] != sorted_keys[:-1]
    first = np.flatnonzero(np.r_[True, changes])
    count = np.diff(np.r_[first, len(order)])
    del sorted_keys, changes
    pos = first[count == 2]
    a, b = order[pos], order[pos+1]
    neighbor = np.full(len(order), -1, dtype=np.int32)
    neighbor[a], neighbor[b] = b//3, a//3
    boundary = order[first[count == 1]]
    nonmanifold = order[first[count > 2]]
    return vertex, neighbor.reshape(-1, 3), boundary, nonmanifold


def _plane(faces, residual, alignment):
    points = faces.astype(np.float64)
    normal = np.cross(points[:, 1]-points[:, 0], points[:, 2]-points[:, 0])
    length = np.linalg.norm(normal, axis=1)
    if length.min() < 1.e-9:
        return False
    flat = points.reshape(-1, 3)
    centered = flat - flat.mean(0)
    n = np.linalg.eigh(centered.T @ centered)[1][:, 0]
    cosines = (normal @ n) / length
    return (abs(n[2]) <= .25 and np.max(abs(centered @ n)) <= residual
            and (cosines.min() >= alignment or cosines.max() <= -alignment))


def _area(faces):
    cross = np.cross(faces[:, 1]-faces[:, 0], faces[:, 2]-faces[:, 0])
    return float(np.linalg.norm(cross, axis=1).sum(dtype=np.float64)/2)


def _rings(tri, rgb, wall, vertex, boundary, nonmanifold):
    """Isolated three-edge cycles, each backed by three distinct wall faces."""
    ends = np.column_stack((vertex.ravel()[boundary],
                            vertex[boundary//3, (boundary+1)%3]))
    degree = np.bincount(ends.ravel(), minlength=int(vertex.max())+1)
    degree[vertex.ravel()[nonmanifold]] = 0
    degree[vertex[nonmanifold//3, (nonmanifold+1)%3]] = 0
    ok = wall[boundary//3] & (degree[ends] == 2).all(axis=1)
    # Following the boundary in its directed order also requires consistent
    # winding of all three adjacent triangles.
    arcs = {int(i): (int(j), int(e)) for (i, j), e in zip(ends[ok], boundary[ok])}
    for i, (j, e) in arcs.items():
        if i >= j or j not in arcs:
            continue
        k, f = arcs[j]
        if k <= i or k == j or k not in arcs or arcs[k][0] != i:
            continue
        edges = np.array([e, f, arcs[k][1]])
        faces = edges//3
        if len(set(faces)) != 3 or np.ptp(rgb[faces]) != 0:
            continue
        rim = tri[faces]
        points = tri[faces, edges%3].astype(np.float64)
        outside = tri[faces, (edges+2)%3]
        delta = np.roll(points, -1, axis=0)-points
        n = np.cross(delta[0], delta[1])
        # An unwelded T-junction can produce a long, nearly collinear loop.
        # Demand a minimum altitude of 1 mm before treating it as a gap.
        if np.linalg.norm(n) <= .001 * np.linalg.norm(delta, axis=1).max():
            continue
        # A detached whole triangular island would have its adjacent faces
        # INSIDE the contour. Only accept the opposite side at every edge.
        if not (np.cross(delta, outside-points) @ n < 0).all():
            continue
        patch = points[[0, 2, 1]][None].astype(np.float32)
        if _plane(np.concatenate([patch, rim]), .002, .995):
            yield patch


def audit(tri, rgb, wall, unknown):
    """Return additional wall triangles, review-only triangles and counts.

    Inputs are metre coordinates, per-face packed colour IDs, wall mask and
    unknown mask. An unknown nonblack colour is never automatically reassigned.
    Open contours with more than three sides are left entirely untouched.
    """
    tri = np.asarray(tri, dtype=np.float32)
    rgb = np.asarray(rgb)
    wall, unknown = np.asarray(wall, bool), np.asarray(unknown, bool)
    if (tri.ndim != 3 or tri.shape[1:] != (3, 3) or not len(tri)
            or not np.isfinite(tri).all() or any(x.shape != (len(tri),) for x in (wall, unknown, rgb))
            or (wall & unknown).any() or not np.issubdtype(rgb.dtype, np.integer)):
        raise ValueError("expected finite triangles and aligned, disjoint semantic masks")
    vertex, adj, boundary, nonmanifold = _topology(tri)
    stats = dict(boundary_edges=len(boundary), nonmanifold_edges=len(nonmanifold),
                 unknown_faces=int(unknown.sum()), unknown_components=0,
                 surrounded_components=0, relabel_faces=0, filled_triangles=0)
    patch, uncertain = [], []
    todo = unknown.copy()
    for first in np.flatnonzero(unknown):
        if not todo[first]:
            continue
        stats["unknown_components"] += 1
        todo[first] = False
        group, border = [first], []
        for index in group:
            for other in adj[index]:
                if other < 0 or not unknown[other]:
                    border.append(other)
                elif todo[other]:
                    group.append(other)
                    todo[other] = False
        if (len(border) < 3 or min(border) < 0 or not wall[border].all()
                or np.ptp(rgb[border]) != 0 or len(set(border)) < 3):
            continue
        stats["surrounded_components"] += 1
        if not _plane(tri[group+border], .01, .92):
            continue
        islands = tri[group]
        size = np.linalg.norm(np.ptp(islands.reshape(-1, 3), axis=0))
        if size <= .10 and _area(islands) <= .005 and (rgb[group] == 0).all():
            patch.append(islands)
            stats["relabel_faces"] += len(group)
        else:
            uncertain.append(islands)

    for hole in _rings(tri, rgb, wall, vertex, boundary, nonmanifold):
        if np.linalg.norm(np.ptp(hole[0], axis=0)) <= .05 and _area(hole) <= .0008:
            patch.append(hole)
            stats["filled_triangles"] += 1
        else:
            uncertain.append(hole)

    empty = np.empty((0, 3, 3), dtype=np.float32)
    patch = np.concatenate([empty, *patch])
    uncertain = np.concatenate([empty, *uncertain])
    stats.update(patch_faces=len(patch), patch_area_m2=_area(patch),
                 uncertain_faces=len(uncertain), uncertain_area_m2=_area(uncertain))
    return patch, uncertain, stats
