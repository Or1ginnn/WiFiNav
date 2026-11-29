"""Run the frozen Habitat checks in independent task partitions."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess

from solve_objectnav_rssi_graph import ROOT, certify_sampled_surface, validate_graph_geometry


def verify_partition(job):
    geometry, graph, keys, sampled_surface = job
    included = {graph["tasks"][key]["floor"] for key in keys}
    subset = {
        **graph,
        "floors": {key: floor for key, floor in graph["floors"].items() if key in included},
        "tasks": {key: graph["tasks"][key] for key in keys},
    }
    check = certify_sampled_surface if sampled_surface else validate_graph_geometry
    return check(geometry, subset)


def task_partitions(tasks, count):
    groups = [[] for _ in range(min(count, len(tasks)))]
    loads = [0] * len(groups)
    order = sorted(tasks, key=lambda key: len(tasks[key]["edges"]), reverse=True)
    for key in order:
        group = min(range(len(groups)), key=loads.__getitem__)
        groups[group].append(key)
        loads[group] += len(tasks[key]["edges"]) + 1
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geometry", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate-graph", type=Path)
    mode.add_argument("--certify-sampled-surface", type=Path)
    parser.add_argument("--task-workers", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if (ROOT / "runtime") not in output.parents or output.exists() or args.task_workers < 1:
        parser.error("Expected a new file below runtime")
    geometry_raw = args.geometry.read_bytes()
    geometry = json.loads(geometry_raw)
    graph_raw = (args.validate_graph or args.certify_sampled_surface).read_bytes()
    graph = json.loads(graph_raw)
    digest = hashlib.sha256(geometry_raw).hexdigest()
    if graph["geometry_sha256"] != digest:
        raise ValueError("Graph does not match the frozen geometry")
    for name, expected in geometry["source_sha256"].items():
        if name.endswith(".navmesh") and hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Frozen navmesh changed: {name}")
    sampled_surface = args.certify_sampled_surface is not None
    groups = task_partitions(graph["tasks"], args.task_workers)
    if not groups:
        raise ValueError("Expected at least one task to validate")
    if {task["floor"] for task in graph["tasks"].values()} != graph["floors"].keys():
        raise ValueError("Expected a task on every floor in the graph")
    floors, tasks = {}, {}
    metadata = None
    with ProcessPoolExecutor(max_workers=len(groups)) as pool:
        jobs = ((geometry, graph, keys, sampled_surface) for keys in groups)
        for part in pool.map(verify_partition, jobs):
            common = {key: value for key, value in part.items() if key not in ("floors", "tasks")}
            if metadata is None:
                metadata = common
            if common != metadata:
                raise ValueError("Partitions returned incompatible metadata")
            for key, floor in part["floors"].items():
                if floors.setdefault(key, floor) != floor:
                    raise ValueError(f"Partitions disagree on shared floor {key}")
            if not tasks.keys().isdisjoint(part["tasks"]):
                raise ValueError("Tasks overlap between partitions")
            tasks.update(part["tasks"])
    if floors.keys() != graph["floors"].keys() or tasks.keys() != graph["tasks"].keys():
        raise ValueError("Partitions did not return every floor and task")
    result = {**graph, **metadata, "floors": {key: floors[key] for key in graph["floors"]},
              "tasks": {key: tasks[key] for key in graph["tasks"]}}
    prefix = "sampled_surface_input_graph_sha256" if sampled_surface else "validated_input_graph_sha256"
    result[prefix] = hashlib.sha256(graph_raw).hexdigest()
    result["geometry_sha256"] = digest
    result["execution_commit"] = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    with output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, separators=(",", ":"), allow_nan=False)


if __name__ == "__main__":
    main()
