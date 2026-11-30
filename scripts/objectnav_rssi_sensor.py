"""Sample the frozen propagation model at the evaluator's current pose."""
import argparse
from contextlib import redirect_stdout
import json
import math
from pathlib import Path
import subprocess
import sys


class PointRSSI:
    """One CPU ray-tracing process per scene. The policy receives only a scalar."""

    def __init__(self, interpreter, geometry, env):
        self.command = [str(interpreter), __file__, str(geometry)]
        self.env = env

    def __enter__(self):
        self.worker = subprocess.Popen(self.command, env=self.env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True)
        if self.worker.stdout.readline().strip() != "ready":
            self.__exit__(None, None, None)
            raise RuntimeError("CPU RSSI sensor did not start")
        return self

    def __exit__(self, *_):
        self.worker.stdin.close()
        self.worker.stdout.close()
        try:
            self.worker.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.worker.kill()
            self.worker.wait()

    def _request(self, floor, positions):
        self.worker.stdin.write(json.dumps([floor, positions], allow_nan=False) + "\n")
        self.worker.stdin.flush()
        line = self.worker.stdout.readline()
        if not line:
            raise RuntimeError("CPU RSSI sensor stopped before answering")
        return json.loads(line)

    def sample(self, floor, position):
        return self.sample_many(floor, [position.tolist()])[0]

    def sample_many(self, floor, positions):
        values = self._request(floor, positions)
        if (not isinstance(values, list) or len(values) != len(positions)
                or any(v is not None and (not isinstance(v, (int, float)) or not math.isfinite(v)) for v in values)):
            raise ValueError("Invalid RSSI sample")
        return values


def serve(geometry, output):
    import drjit as dr
    from run_objectnav_ap_radio import ROOT, habitat_to_glb, semantic_geometry, signal_for_anchor

    dr.set_thread_count(2)
    asset = ROOT / "data/scene_datasets" / geometry["source_ref"]
    stem = asset.name.removesuffix(".basis.glb")
    scene, tags, _ = semantic_geometry(asset.with_name(stem + ".semantic.glb"),
                                       asset.with_name(stem + ".semantic.txt"))
    anchors = {}
    for floor, params in geometry["floors"].items():
        ap, = params["candidates"]
        anchors[floor] = ap["xyz"]
    config = geometry["config"]
    cache = {}
    print("ready", file=output, flush=True)
    for line in sys.stdin:
        floor, positions = json.loads(line)
        keys = [(floor, *position) for position in positions]
        missing = dict.fromkeys(key for key in keys if key not in cache)
        if missing:
            receiver = habitat_to_glb([key[1:] for key in missing], config["rx_height_above_floor_m"])
            values, _ = signal_for_anchor(scene, tags, anchors[floor], receiver, config)
            cache.update((key, float(value) if math.isfinite(value) else None) for key, value in zip(missing, values))
        print(json.dumps([cache[key] for key in keys], allow_nan=False), file=output, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", type=Path)
    args = parser.parse_args()
    output = sys.stdout
    with redirect_stdout(sys.stderr):
        serve(json.loads(args.geometry.read_bytes()), output)
