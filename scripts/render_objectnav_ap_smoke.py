#!/usr/bin/env python3
"""Embed an AP smoke payload in a self-contained local HTML report."""
import argparse
import base64
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random


REVIEW_GROUPS = (
    "geometric_route_covered",
    "covered_alternative",
    "residual_weak_coverage_with_gain",
    "residual_weak_coverage_other",
)


def review_group(task):
    difficulty = task["communication_difficulty"]
    if difficulty == "residual_weak_coverage":
        return REVIEW_GROUPS[2] if task["signal_changes_route_materially"] else REVIEW_GROUPS[3]
    return difficulty


def stratified_review(manifest, count):
    if manifest["scope"] != "full" or not 1 <= count <= manifest["qualified_episodes"]:
        raise ValueError("Stratified review requires 1 to all qualified tasks from the full benchmark")
    population = [(scene["scene"], task) for scene in manifest["scenes"] for task in scene["tasks"]]
    seed = f'{manifest["rules"]["review_seed"]}-stratified-{count}'
    random.Random(seed).shuffle(population)
    groups = {(scene, task["source_row"]): review_group(task) for scene, task in population}
    group_sizes = Counter(groups.values())
    category_sizes = Counter(task["category"] for _, task in population)
    if len(groups) != manifest["qualified_episodes"] or group_sizes.keys() - set(REVIEW_GROUPS):
        raise ValueError("Incomplete benchmark population or unknown communication class")

    # Share slots evenly between groups until a group runs out of distinct tasks.
    quotas = Counter()
    for _ in range(count):
        group = min((group for group in REVIEW_GROUPS if quotas[group] < group_sizes[group]),
                    key=quotas.__getitem__)
        quotas[group] += 1

    chosen = []
    by_floor, by_scene, by_category, by_group = Counter(), Counter(), Counter(), Counter()
    category_limit = math.ceil(count / len(category_sizes))

    def take(row):
        scene, task = row
        by_floor[scene, task["floor"]] += 1
        by_scene[scene] += 1
        by_category[task["category"]] += 1
        by_group[groups[scene, task["source_row"]]] += 1
        chosen.append((scene, task["source_row"]))
        population.remove(row)

    # Keep every task in a group at or below its quota, then cover floors before
    # revisiting them. Shuffled order breaks ties reproducibly.
    for row in population[:]:
        group = groups[row[0], row[1]["source_row"]]
        if group_sizes[group] == quotas[group]:
            take(row)
    while len(chosen) < count:
        pool = [(scene, task) for scene, task in population
                if by_group[groups[scene, task["source_row"]]] < quotas[groups[scene, task["source_row"]]]]
        available = Counter((scene, task["floor"]) for scene, task in pool)

        def priority(row):
            scene, task = row
            floor = (scene, task["floor"])
            category = task["category"]
            return (by_floor[floor] > 0, by_category[category] >= category_limit,
                    available[floor] if by_floor[floor] == 0 else 0,
                    by_category[category], by_scene[scene], by_floor[floor], category_sizes[category])

        take(min(pool, key=priority))

    selection = {
        "method": "stratified_v1", "seed": seed,
        "sample_groups": dict(by_group), "full_groups": dict(group_sizes),
        "sample_categories": dict(by_category), "full_categories": dict(category_sizes),
    }
    return sorted(chosen), selection


def add_rssi_reference(manifest_path, row, source, radio, *, graph_mode):
    scene = row["scene"]
    suffix = "navmesh_graph" if graph_mode else "refined_routes"
    source_data = manifest_path.with_name(f"{scene}.{suffix}.json").read_bytes()
    verified_formats = ("wifinav-objectnav-rssi-graph-v6", "wifinav-objectnav-rssi-graph-v7")
    audited_formats = ("wifinav-objectnav-rssi-graph-v5", *verified_formats)
    severe_first_formats = ("wifinav-objectnav-rssi-graph-v4", *audited_formats)
    formats = (("wifinav-objectnav-rssi-graph-v2", "wifinav-objectnav-rssi-graph-v3", *severe_first_formats)
               if graph_mode else ("wifinav-objectnav-rssi-reference-v1",))
    hash_field = "graph_sha256" if graph_mode else "proposals_sha256"
    payload = json.loads(manifest_path.with_name(f"{scene}.rssi_reference.json").read_bytes())
    if (payload["format"] not in formats or payload["source_ref"] != source["source_ref"]
            or payload["geometry_sha256"] != row["geometry_sha256"]
            or payload[hash_field] != hashlib.sha256(source_data).hexdigest()
            or payload["tasks"].keys() != {str(task["source_row"]) for task in source["tasks"]}):
        raise ValueError(f"RSSI references do not match the frozen sample: {scene}")
    ratio = payload["max_length_ratio"]
    objective_order = ["weak_length_m", "outage_length_m", "length_m"]
    if payload["format"] in severe_first_formats:
        objective_order = ["outage_length_m", "weak_length_m", "length_m"]
        if payload["objective_order"] != objective_order:
            raise ValueError(f"Unexpected graph cost order: {scene}")
    if payload["format"] in verified_formats and not payload["independent_solver_checked"]:
        raise ValueError(f"Expected independently verified shortcut routes: {scene}")
    for task in source["tasks"]:
        key = str(task["source_row"])
        candidates = radio["floors"][task["floor"]]["candidates"]
        references = payload["tasks"][key]
        if references.keys() != candidates.keys():
            raise ValueError(f"Missing AP-specific references: {scene}/{key}")
        for ap, reference in references.items():
            points = reference["route_xyz"]
            if (not points or len(points) != len(reference["profile"]["samples_dbm"])
                    or not 0 <= reference["selected"] <= reference.get("candidate_count", 1)
                    or (ratio is not None and reference["profile"]["length_m"] > ratio * task["reference_m"] + .001)
                    or any(math.dist(points[i], task["route_xyz"][i]) > .005 for i in (0, -1))):
                raise ValueError(f"Invalid route reference: {scene}/{key}/{ap}")
            if graph_mode and (reference["objective_um"] > reference["baseline_objective_um"]
                               or (ratio is not None and reference["objective_um"][2] > reference["budget_um"])):
                raise ValueError(f"Inconsistent graph optimum: {scene}/{key}/{ap}")
            if "baseline_route_xyz" in reference:
                baseline = reference["baseline_route_xyz"]
                if (payload["format"] not in audited_formats or not baseline
                        or len(baseline) != len(reference["baseline_profile"]["samples_dbm"])
                        or any(math.dist(baseline[i], task["route_xyz"][i]) > .005 for i in (0, -1))):
                    raise ValueError(f"Invalid same-floor geometric reference: {scene}/{key}/{ap}")
            candidates[ap].setdefault("reference_tasks", {})[key] = reference
    fields = ("execution_commit", "max_length_ratio", "sampling_steps_m")
    fields += ("graph_grid_m", "length_unit_m") if graph_mode else ("minimum_gain_m",)
    if payload["format"] in audited_formats:
        fields += ("floor_check_step_m",)
    if payload["format"] in verified_formats:
        fields += ("independent_solver_checked",)
    return {**{name: payload[name] for name in fields}, "objective_order": objective_order}


def assemble(manifest_path, with_routes=False, with_rssi_reference=False, with_rssi_graph=False):
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    config = manifest["config"]
    scenes = manifest["scenes"]
    if len(scenes) != config["scene_count"] or len({row["scene"] for row in scenes}) != len(scenes):
        raise ValueError("Expected a complete, distinct set of frozen scenes")
    geom = {"format": "wifinav-objectnav-ap-review-v1", "split": "train", "scope": config["scope"],
            "config": config, "config_sha256": manifest["config_sha256"], "scene_count": len(scenes),
            "requested": len(scenes) * config["task_count"], "tasks": [], "floors": {}, "scope_audit": [],
            "source_episode_count": 0, "scenes": [], "manifest_sha256": hashlib.sha256(manifest_raw).hexdigest()}
    radio = {"floors": {}}
    route_checks = []
    reference_policy = None
    commits = set()
    for row in scenes:
        scene = row["scene"]
        raw = manifest_path.with_name(f"{scene}.radio.json").read_bytes()
        report = json.loads(raw)
        source = report["geometry"]
        if (report["geometry_sha256"] != row["geometry_sha256"] or source["source_ref"] != row["source_ref"]
                or source["config_sha256"] != geom["config_sha256"] or report["models_called"] != 0
                or source["split"] != "train" or len(source["tasks"]) != config["task_count"]):
            raise ValueError(f"Radio result does not match the frozen train sample: {scene}")
        commits.add(report["radio_commit"])
        geom["scenes"].append({**row, "source_sha256": source["source_sha256"],
                               "radio_sha256": hashlib.sha256(raw).hexdigest(),
                               "alignment": report["radio"]["alignment"], "mesh_faces": report["radio"]["mesh_faces"],
                               "execution_commit": source["execution_commit"]})
        geom["source_episode_count"] += source["source_episode_count"]
        for floor, spec in source["floors"].items():
            identifier = f"{scene}/{floor}"
            geom["floors"][identifier] = {**spec, "source_ref": source["source_ref"], "floor_id": floor}
            radio["floors"][identifier] = report["radio"]["floors"][floor]
        geom["tasks"].extend({**task, "scene": scene, "task_key": f"{scene}:{task['source_row']}",
                              "floor": f"{scene}/{task['floor']}"} for task in source["tasks"])
        geom["scope_audit"].extend({**item, "scene": scene} for item in source["scope_audit"])
        if with_rssi_reference or with_rssi_graph:
            policy = add_rssi_reference(manifest_path, row, source, report["radio"], graph_mode=with_rssi_graph)
            if reference_policy is not None and policy != reference_policy:
                raise ValueError("RSSI references mix policies or execution commits")
            reference_policy = policy
        if with_routes:
            proposals = manifest_path.with_name(f"{scene}.routes.json").read_bytes()
            checks = json.loads(manifest_path.with_name(f"{scene}.route_scores.json").read_bytes())
            geometry_keys = {row["geometry_sha256"], json.loads(proposals)["geometry_sha256"], checks["geometry_sha256"]}
            if len(geometry_keys) != 1 or checks["proposals_sha256"] != hashlib.sha256(proposals).hexdigest():
                raise ValueError(f"Route checks do not match frozen geometry: {scene}")
            route_checks.append((scene, checks, json.loads(proposals)))
    if len(commits) != 1:
        raise ValueError("Radio results mix execution commits")
    result = {"geometry": geom, "radio": radio, "radio_commit": commits.pop(), "models_called": 0}
    if reference_policy is not None:
        result["rssi_reference_policy"] = reference_policy
    if route_checks:
        proof = {"tasks": sum(checks["task_count"] for _, checks, _ in route_checks), "tested": 0, "passed": 0}
        for scene, checks, proposals in route_checks:
            proof["tested"] += len(checks["comparisons"])
            for pair in checks["comparisons"]:
                if not pair["passes"]:
                    continue
                proof["passed"] += 1
                if "example" not in proof:
                    task = next(t for t in proposals["tasks"] if t["source_row"] == pair["source_row"])
                    proof["example"] = {**pair, "task_key": f"{scene}:{pair['source_row']}",
                                        "path_xyz": task["candidates"][pair["candidate_index"]]["path_xyz"]}
        result["route_diagnostic"] = proof
    return result


def assemble_benchmark(manifest_path, review_count=None):
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    if manifest["format"] != "wifinav-objectnav-benchmark-v1" or not manifest["validation"]["passed"]:
        raise ValueError("Expected an accepted benchmark batch")
    config = manifest["config"]
    identity = manifest["identity"]
    sample = [(row["scene"], row["source_row"]) for row in manifest["review_sample"]]
    if (len(set(sample)) != len(sample) or not sample
            or (manifest["scope"] == "full" and len(sample) != manifest["rules"]["review_count"])):
        raise ValueError("Invalid frozen review sample")
    selection = None
    if review_count is not None:
        sample, selection = stratified_review(manifest, review_count)
    sampled_scenes = {scene for scene, _ in sample}
    geom = {"format": "wifinav-objectnav-ap-review-v1", "split": "val", "scope": config["scope"],
            "config": config, "config_sha256": identity["config_sha256"], "scene_count": len(sampled_scenes),
            "requested": len(sample), "tasks": [], "floors": {}, "scope_audit": [], "scenes": [],
            "source_episode_count": manifest["source_episodes"], "manifest_sha256": hashlib.sha256(raw).hexdigest()}
    radio = {"floors": {}}
    selected = {}
    reference_policy = None
    commits = set()
    for row in manifest["scenes"]:
        scene = row["scene"]
        if scene not in sampled_scenes:
            continue
        for suffix in ("radio", "rssi_reference", "navmesh_graph"):
            filename = f"{scene}.{suffix}.json"
            if hashlib.sha256(manifest_path.with_name(filename).read_bytes()).hexdigest() != row["files"][filename]:
                raise ValueError(f"Frozen review input changed: {filename}")
        report = json.loads(manifest_path.with_name(f"{scene}.radio.json").read_bytes())
        source = report["geometry"]
        if (source["split"] != "val" or source["source_ref"] != row["source_ref"]
                or source["config_sha256"] != identity["config_sha256"] or report["models_called"]
                or report["geometry_sha256"] != row["geometry_sha256"]):
            raise ValueError(f"Invalid benchmark review source: {scene}")
        commits.add(report["radio_commit"])
        geom["source_ref"] = row["source_ref"]
        geom["scenes"].append({"scene": scene, "source_ref": row["source_ref"],
                               "mesh_faces": report["radio"]["mesh_faces"]})
        geom["scope_audit"].extend({**item, "scene": scene} for item in source["scope_audit"])
        policy = add_rssi_reference(manifest_path, row, source, report["radio"], graph_mode=True)
        if reference_policy and policy != reference_policy:
            raise ValueError("Review sample mixes incompatible reference policies")
        reference_policy = policy
        kept = {key for name, key in sample if name == scene}
        task_info = {task["source_row"]: task for task in row["tasks"]}
        by_floor = {}
        for task in source["tasks"]:
            key = task["source_row"]
            if key not in kept:
                continue
            fid = task["floor"]
            by_floor.setdefault(fid, set()).add(str(key))
            selected[scene, key] = {**task, "scene": scene, "task_key": f"{scene}:{key}",
                                    "floor": f"{scene}/{fid}", "difficulty": task_info[key]}
            if selection is not None:
                selected[scene, key]["review_group"] = review_group(task_info[key])
        for fid, keys in by_floor.items():
            floor = source["floors"][fid]
            floor_radio = report["radio"]["floors"][fid]
            for ap in floor_radio["candidates"].values():
                for field in ("tasks", "reference_tasks"):
                    ap[field] = {key: value for key, value in ap[field].items() if key in keys}
            name = f"{scene}/{fid}"
            geom["floors"][name] = {**floor, "source_ref": row["source_ref"], "floor_id": fid}
            radio["floors"][name] = floor_radio
    if len(commits) != 1 or selected.keys() != set(sample):
        raise ValueError("Review sample differs from frozen tasks or mixes code versions")
    geom["tasks"] = [selected[key] for key in sample]
    benchmark_review = {"scope": manifest["scope"], "source_episodes": manifest["source_episodes"],
                        "qualified_episodes": manifest["qualified_episodes"], "source_scenes": len(manifest["scenes"]),
                        "review_seed": manifest["rules"]["review_seed"]}
    if selection is not None:
        benchmark_review["stratified"] = selection
    if "geometry_resolution_m" in manifest["validation"]:
        ap_counts = Counter()
        for scene in manifest["scenes"]:
            ap_counts.update(scene.get("ap_selection", {}))
        benchmark_review["migration"] = {
            "cell_height_m": manifest["validation"]["geometry_resolution_m"],
            "stop_radius_m": config["stop_radius_m"],
            "retained_aps": ap_counts["retained"],
            "reselected_aps": ap_counts["reselected"],
            "new_floor_aps": ap_counts["new_floor"],
            "start_snap_max_xz_m": config.get("start_snap_max_xz_m"),
        }
    return {
        "geometry": geom, "radio": radio, "radio_commit": commits.pop(), "models_called": 0,
        "rssi_reference_policy": reference_policy,
        "benchmark_review": benchmark_review,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source_type = parser.add_mutually_exclusive_group(required=True)
    source_type.add_argument("--report", type=Path)
    source_type.add_argument("--manifest", type=Path)
    source_type.add_argument("--benchmark-manifest", type=Path)
    parser.add_argument("--benchmark-review-count", type=int, help="Create a stratified HTML-only review sample")
    parser.add_argument("--with-routes", action="store_true")
    ref_mode = parser.add_mutually_exclusive_group()
    ref_mode.add_argument("--with-rssi-reference", action="store_true")
    ref_mode.add_argument("--with-rssi-graph", action="store_true")
    parser.add_argument("--navmesh-video", type=Path, help="Embed a local MP4 comparison")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.manifest and (args.with_routes or args.with_rssi_reference or args.with_rssi_graph):
        parser.error("Route overlays require --manifest")
    if args.benchmark_review_count is not None and not args.benchmark_manifest:
        parser.error("A stratified sample requires --benchmark-manifest")
    if args.benchmark_manifest:
        report = assemble_benchmark(args.benchmark_manifest, args.benchmark_review_count)
        raw = json.dumps(report, separators=(",", ":"), allow_nan=False).encode()
    elif args.manifest:
        report = assemble(args.manifest, args.with_routes, args.with_rssi_reference, args.with_rssi_graph)
        raw = json.dumps(report, separators=(",", ":"), allow_nan=False).encode()
    else:
        raw = args.report.read_bytes()
        report = json.loads(raw)
    geom = report["geometry"]
    if geom["format"] != "wifinav-objectnav-ap-review-v1" or len(geom["tasks"]) != geom["requested"]:
        raise ValueError("Expected a complete ObjectNav AP smoke report")
    for floor, spec in geom["floors"].items():
        grid = report["radio"]["floors"][floor]
        profiles = grid["candidates"]
        cells = grid["width"] * grid["height"]
        if set(profiles) != {item["id"] for item in spec["candidates"]}:
            raise ValueError(f"Incomplete AP candidates on {floor}")
        tasks = {str(t["source_row"]): t for t in geom["tasks"] if t["floor"] == floor}
        for ap, data in profiles.items():
            if (len(base64.b64decode(data["grid_int8"], validate=True)) != cells
                    or len(base64.b64decode(data["covered_bits"], validate=True)) != (cells + 7) // 8):
                raise ValueError(f"AP {floor}/{ap} has a misaligned heat map or boundary mask")
            if data["tasks"].keys() != tasks.keys() or any(
                len(data["tasks"][key]["samples_dbm"]) != len(task["route_xyz"])
                for key, task in tasks.items()
            ):
                raise ValueError(f"AP {floor}/{ap} is missing a task profile")
    report["report_sha256"] = hashlib.sha256(raw).hexdigest()
    payload = json.dumps(report, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("<", r"\u003c")
    source = Path(__file__).with_name("objectnav_ap_report")
    page = (source / "index.html").read_text(encoding="utf-8")
    for marker, filename in (("__STYLE__", "style.css"), ("__SCRIPT__", "report.js")):
        page = page.replace(marker, (source / filename).read_text(encoding="utf-8"))
    video_source = ""
    if args.navmesh_video:
        video = args.navmesh_video.read_bytes()
        if video[4:8] != b"ftyp":
            parser.error("--navmesh-video must be an MP4")
        encoded_video = base64.b64encode(video).decode("ascii")
        video_source = f'src="data:video/mp4;base64,{encoded_video}"'
    page = page.replace("__NAVMESH_VIDEO_SOURCE__", video_source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # The BOM preserves UTF-8 even when a preview supplies a conflicting charset.
    with args.output.open("x", encoding="utf-8-sig") as handle:
        handle.write(page.replace("__REPORT_JSON__", payload))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
