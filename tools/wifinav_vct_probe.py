"""Run NimbusRT's GPU Cone::Intersect primitive with WiFiNav's planar solver.

This adapter does not run the full NimbusRT point cloud solver. Only coarse
cone screening is executed on the GPU. Geometry, visibility and polarization
use wifinav_cone_probe. See wifinav_vct_kernel.cu for compilation instructions.
"""

import argparse
import ctypes as ct
import hashlib
import json
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

import wifinav_cone_probe as planar


def gpu_filter(lib, counters):
    f = lib.vct_screen
    vector = np.ctypeslib.ndpointer(dtype=np.float32, ndim=2, flags="C_CONTIGUOUS")
    mask = np.ctypeslib.ndpointer(dtype=np.uint8, ndim=1, flags="C_CONTIGUOUS")
    f.argtypes = [vector, ct.c_int, vector, ct.c_int, ct.c_float, mask]
    f.restype = ct.c_int

    def screen(face, source, targets, pitch):
        if not len(targets):
            return np.empty(0, dtype=int)
        # Same dyadic leaf cells as the CPU hierarchy. GPU blocks test all
        # leaves directly, so the two conservative candidate sets may differ.
        grid = 2 ** np.ceil(np.log2(np.maximum(face.size / pitch, 1))).astype(int)
        side = face.size / grid
        uv = (np.indices(grid).reshape(2, -1).T + .5) * side
        centers = np.ascontiguousarray((face.origin - source) + uv @ face.axes, dtype=np.float32)
        endpoints = np.ascontiguousarray(targets - source, dtype=np.float32)
        keep = np.empty(len(endpoints), dtype=np.uint8)
        error = f(endpoints, len(endpoints), centers, len(centers), np.linalg.norm(side)/2, keep)
        if error:
            raise RuntimeError(f"vct_screen CUDA error {error}")
        counters["launches"] += 1
        counters["endpoint_queries"] += len(endpoints)
        counters["kept_queries"] += int(keep.sum())
        return np.flatnonzero(keep)

    return screen


def solve(scene, pitch, screen):
    # Compare accepted reflection sequences, receiver IDs and bounce positions,
    # including every pre-deduplication candidate that passed visibility.
    digest = hashlib.sha256()
    trace = planar.paths

    def record(tx, rx, faces, route, size):
        result = trace(tx, rx, faces, route, size)
        _, idx, vertices = result
        key = [len(route), *(faces.index(face) for face in route), len(idx)]
        digest.update(np.asarray(key, dtype="<i8").tobytes())
        digest.update(np.asarray(idx, dtype="<i8").tobytes())
        digest.update(np.asarray(vertices, dtype="<f8").tobytes())
        return result

    with patch.object(planar, "paths", record), patch.object(planar.Face, "cones", screen):
        h, orders, stats = planar.channel(scene, pitch)
    stats["paths_sha256"] = digest.hexdigest()
    return h, orders, stats


def run(file, out, lib, pitch, verify, reference):
    raw = file.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    scene = json.loads(raw)
    counters = dict(launches=0, endpoint_queries=0, kept_queries=0)
    start = time.perf_counter()
    h, orders, stats = solve(scene, pitch, gpu_filter(lib, counters))
    stats.update(method="nimbusrt_cone_intersect_plus_planar", scene=file.stem,
                 seconds=time.perf_counter()-start, pitch_m=pitch, **counters,
                 n_rx=len(h), by_order=orders.sum(axis=0).tolist())
    if not np.isfinite(h).all():
        raise ValueError("Non-finite CSI")
    if verify:
        ref, counts, info = solve(scene, pitch, planar.Face.cones)
        if info["paths_sha256"] != stats["paths_sha256"]:
            raise ValueError("Accepted path geometry changed")
        np.testing.assert_array_equal(counts, orders)
        np.testing.assert_allclose(h, ref, rtol=1e-9, atol=1e-14)
        stats.update(equal_paths=True, max_abs_h_error=float(np.max(abs(h-ref))),
                     cpu_screened_links=info["screened_links"])
    if reference:
        with np.load(reference / (file.stem + ".npz"), allow_pickle=False) as cached:
            if str(cached["scene_sha256"]) != sha:
                raise ValueError("Unexpected reference scene")
            np.testing.assert_array_equal(orders, cached["by_order"])
            np.testing.assert_allclose(h, cached["h"], rtol=1e-9, atol=1e-14)
            p, q = (np.mean(abs(a)**2, axis=1) for a in (h, cached["h"]))
            np.testing.assert_array_equal(p > 0, q > 0)
            live = p > 0
            stats.update(max_cached_h_error=float(np.max(abs(h-cached["h"]))),
                         max_cached_db_error=float(np.max(abs(10*np.log10(p[live]/q[live])),
                                                          initial=0.)))
    np.savez_compressed(out / (file.stem + ".npz"), h=h, count=orders.sum(axis=1),
                        by_order=orders, seconds=stats["seconds"], scene_sha256=sha,
                        metadata=json.dumps(stats))
    print(json.dumps(stats), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scenes", type=Path, nargs="+")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--kernel", required=True, type=Path)
    p.add_argument("--pitch", type=float, default=.5)
    p.add_argument("--verify", action="store_true", help="Compare all paths against CPU screening")
    p.add_argument("--reference", type=Path, help="Directory of previously run CPU results")
    args = p.parse_args()
    if args.pitch <= 0 or not np.isfinite(args.pitch):
        p.error("pitch must be finite and positive")
    lib = ct.CDLL(str(args.kernel.resolve()))
    args.out.mkdir(parents=True, exist_ok=True)
    for file in args.scenes:
        run(file, args.out, lib, args.pitch, args.verify, args.reference)


if __name__ == "__main__":
    main()
