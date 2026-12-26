"""CPU voxel-cone screening and image refinement on opaque rectangular faces.

Inspired by Vaara et al. https://arxiv.org/abs/2402.13747. This is an
independent planar prototype, not NimbusRT. It uses unfolded specular
cones over wall-aligned surface voxels instead of point clouds, SDF fitting
and GPU marching. Use --verify to compare against exhaustive image tracing.
"""

import argparse
import hashlib
import itertools
import json
import time
from pathlib import Path

import numpy as np


C = 299792458.0
EPS0 = 8.8541878188e-12
TOL = 1e-9


def dot(a, b):
    return np.sum(a * b, axis=-1)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-14)


def vertical(k):
    """Unit vertical polarization projected onto the wave's transverse plane."""
    v = np.array([0., 0., 1.]) - k[:, 2:3] * k
    v[np.linalg.norm(v, axis=1) < 1e-12] = [1., 0., 0.]
    return unit(v)


class Face:
    def __init__(self, row, fc):
        a, b, c, d = np.asarray(row["xyz"], dtype=float)
        u, v = b - a, d - a
        self.size = np.linalg.norm([u, v], axis=1)
        if (np.min(self.size) <= TOL or abs(dot(unit(u), unit(v))) > 1e-6
                or np.linalg.norm(c - a - u - v) > 1e-5):
            raise ValueError("xyz needs four consecutive corners of a nonempty rectangle")
        self.origin = a
        self.axes = np.stack((unit(u), unit(v)))
        self.normal = unit(np.cross(u, v))
        self.eta = row["eps_r"] - 1j * row["sigma"] / (2 * np.pi * fc * EPS0)
        self.kd = 2 * np.pi * fc / C * row["thickness"]

    def image(self, x):
        return x - 2 * dot(x - self.origin, self.normal)[..., None] * self.normal

    def intercept(self, a, b):
        """Intersection inside the open segment, including face edges."""
        denom = dot(b - a, self.normal)
        t = dot(self.origin - a, self.normal) / np.where(abs(denom) > TOL, denom, np.inf)
        p = a + (b - a) * t[..., None]
        uv = (p - self.origin) @ self.axes.T
        hit = (t > TOL) & (t < 1 - TOL) & np.all((uv >= -TOL) & (uv <= self.size + TOL), axis=-1)
        return hit, p

    def cones(self, source, targets, pitch):
        """Keep endpoints within at least one reflected surface voxel cone.

        Each wall-aligned voxel containing a planar patch subtends a cone
        at the mirror source. Use the patch's bounding sphere and recursively
        split the longer axis. A valid reflection must pass every ancestor.
        """
        rays = targets - source
        length = np.linalg.norm(rays, axis=1)
        directions = unit(rays)
        ids = np.arange(len(targets))
        centers = np.broadcast_to(self.origin + self.size @ self.axes / 2, targets.shape)
        size = self.size.copy()
        while len(ids):
            to_center = centers - source
            axial = dot(directions[ids], to_center)
            radius = np.linalg.norm(size) / 2 + TOL
            # Conservative finite-range cone-sphere test, including near field.
            keep = ((np.sum(to_center**2, axis=1) - np.maximum(axial, 0)**2 <= radius**2)
                    & (axial <= length[ids] + radius))
            ids, centers = ids[keep], centers[keep]
            if size.max() <= pitch:
                break
            axis = size.argmax()
            size[axis] /= 2
            step = size[axis] * self.axes[axis] / 2
            centers = np.concatenate((centers + step, centers - step))
            ids = np.tile(ids, 2)
        return np.unique(ids)

    def reflect(self, electric, ki, ko):
        """ITU-R P.2040 single dielectric slab, evaluated at the carrier."""
        cos_i = np.abs(dot(ki, self.normal))
        q = np.sqrt(self.eta - 1 + cos_i**2)
        r_te = (cos_i - q) / (cos_i + q)
        r_tm = (self.eta * cos_i - q) / (self.eta * cos_i + q)
        phase = np.exp(-2j * self.kd * q)

        def slab(r):
            return r * (1 - phase) / (1 - r**2 * phase)

        s = np.cross(ki, self.normal)
        singular = np.linalg.norm(s, axis=1) < 1e-12
        s[singular] = vertical(ki[singular])
        s = unit(s)
        return ((slab(r_te) * dot(electric, s))[:, None] * s
                + (slab(r_tm) * dot(electric, np.cross(s, ki)))[:, None] * np.cross(s, ko))


def paths(tx, rx, faces, route, pitch):
    ids = np.arange(len(rx))
    images = [tx]
    for i, face in enumerate(route):
        images.append(face.image(images[-1]))
        if pitch:
            # Unfold the remaining bounces so identical cone tests apply at each face.
            target = rx[ids]
            for later in reversed(route[i+1:]):
                target = later.image(target)
            ids = ids[face.cones(images[-1], target, pitch)]
    screened = len(ids)
    vertices = [rx[ids]]
    valid = np.ones(len(ids), dtype=bool)
    for face, image in zip(reversed(route), reversed(images[1:])):
        hit, p = face.intercept(image, vertices[0])
        valid &= hit
        vertices.insert(0, p)
    vertices.insert(0, np.broadcast_to(tx, vertices[0].shape))
    for a, b in zip(vertices, vertices[1:]):
        for face in faces:
            valid &= ~face.intercept(a, b)[0]
    return screened, ids[valid], [v[valid] for v in vertices]


def channel(scene, pitch, max_order=2):
    """Trace through max_order specular bounces, including valid A-B-A paths."""
    if max_order not in (0, 1, 2, 3):
        raise ValueError("Expected 0 to 3 reflections")
    fc = float(scene["fc_hz"])
    tx, rx = np.asarray(scene["tx"], float), np.asarray(scene["rx"], float)
    if np.any(np.linalg.norm(rx - tx, axis=1) < TOL):
        raise ValueError("Coincident transmitter and receiver")
    faces = [Face(row, fc) for row in scene["walls"]]
    freq = fc + np.asarray(scene["offset_hz"], float)
    h = np.zeros((len(rx), len(freq)), dtype=complex)
    count = np.zeros((len(rx), max_order+1), dtype=np.int32)
    stats = dict(candidate_links=0, screened_links=0)
    # A path on a seam shared by two faces is counted only once.
    seen = set()
    for order in range(max_order+1):
        for route in itertools.product(faces, repeat=order):
            # A flat surface cannot reflect into itself in one straight segment.
            if any(a is b for a, b in zip(route, route[1:])):
                continue
            screened, ids, vertices = paths(tx, rx, faces, route, pitch)
            stats["candidate_links"] += len(rx)
            stats["screened_links"] += screened
            if not len(ids):
                continue
            if order:
                fixes = np.round(np.column_stack(vertices[1:-1]), 8)
                mask = []
                for i, points in zip(ids, fixes):
                    key = (i, *points)
                    mask.append(key not in seen)
                    seen.add(key)
                ids = ids[mask]
                vertices = [x[mask] for x in vertices]
            segments = np.diff(vertices, axis=0)
            distance = np.linalg.norm(segments, axis=2).sum(axis=0)
            directions = unit(segments)
            electric = vertical(directions[0])
            for face, ki, ko in zip(route, directions, directions[1:]):
                electric = face.reflect(electric, ki, ko)
            gain = dot(electric, vertical(directions[-1])) * C / (4 * np.pi * fc * distance)
            h[ids] += gain[:, None] * np.exp((-2j * np.pi / C) * distance[:, None] * freq)
            count[ids, order] += 1
    return h, count, stats


def run(file, output, pitch=0.5, verify=False):
    raw = file.read_bytes()
    scene = json.loads(raw)
    if pitch <= 0 or not np.isfinite(pitch):
        raise ValueError("pitch must be finite and positive")
    start = time.perf_counter()
    h, orders, stats = channel(scene, pitch)
    stats.update(method="cpu_planar_voxel_cones", seconds=time.perf_counter()-start,
                 pitch_m=pitch, by_order=orders.sum(axis=0).tolist(),
                 n_rx=len(h), missing=int(np.sum(orders.sum(axis=1) == 0)))
    if verify:
        ref, ref_counts, _ = channel(scene, None)
        np.testing.assert_array_equal(orders, ref_counts)
        np.testing.assert_allclose(h, ref, rtol=1e-9, atol=1e-14)
        stats["max_abs_h_error_vs_exhaustive"] = float(np.max(abs(h-ref)))
    np.savez_compressed(output, h=h, count=orders.sum(axis=1), by_order=orders,
                        seconds=stats["seconds"], scene_sha256=hashlib.sha256(raw).hexdigest(),
                        metadata=json.dumps(stats))
    print(file, json.dumps(stats), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scenes", type=Path, nargs="+")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pitch", type=float, default=0.5, help="Maximum surface voxel side (m)")
    p.add_argument("--verify", action="store_true", help="Check that pruning preserves the exact result")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for scene in args.scenes:
        run(scene, args.out / (scene.stem + ".npz"), args.pitch, args.verify)


if __name__ == "__main__":
    main()
