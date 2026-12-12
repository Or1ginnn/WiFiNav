"""Freeze a scene-disjoint ObjectNav Train pilot. No radio observations in selection."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SEED = "wifinav-v2-train-500-01"
RECEIPT = ROOT/"data/_manifests/hm3d_objectnav_v2_episodes.json"
PROFILE = ROOT/"configs/benchmark/objectnav_vlfm_apexnav_pilot.json"


def load(p):
    return json.loads(p.read_bytes())


def save(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, separators=(",", ":"), allow_nan=False)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def commit():
    return subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip()


def inputs(ref):
    scene = Path(ref).name.split(".")[0]
    partition = Path(ref).parts[1]
    if partition not in ("train","val"):
        raise ValueError("Unexpected ObjectNav split")
    shard = ROOT/f"data/datasets/objectnav/hm3d/v2/{partition}/content/{scene}.json.gz"
    asset = ROOT/"data/scene_datasets"/ref
    return scene, shard, asset


def inventory(ref):
    scene, shard, asset = inputs(ref)
    files = [shard, asset, asset.with_suffix(".navmesh"), asset.with_name(scene+".semantic.glb"),
             asset.with_name(scene+".semantic.txt")]
    if any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError(ref)
    hashes = {str(p.relative_to(ROOT)):digest(p) for p in files}
    assert digest(shard) == load(RECEIPT)["files"]["train/content/"+shard.name]["sha256"]
    with gzip.open(shard) as f:
        eps = json.load(f)["episodes"]
    assert {e["scene_id"] for e in eps} == {ref}
    return dict(scene=scene, ref=ref, source_sha256=hashes, rows=len(eps),
                categories=Counter(e["object_category"] for e in eps))


def split(scenes, prior):
    order = sorted(scenes, key=lambda k: sha256((SEED+k).encode()).digest())
    unseen = [s for s in order if s not in prior]
    held = unseen[:20]
    cal = [s for s in order if prior.get(s) == "calibration"]
    cal += unseen[20:35-len(cal)]
    train = [s for s in order if s not in cal+held]
    assert (len(train),len(cal),len(held)) == (110,15,20)
    return dict(train=train, calibration=cal, held=held, pilot=train[:25])


def freeze(out, workers):
    receipt = load(RECEIPT)
    out.mkdir()
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(inventory, sorted(receipt["splits"]["train"]["scene_refs"])))
    counts = Counter()
    for r in rows:
        counts.update(r["categories"])
    assert sum(counts.values()) == 7196434 and len(rows) == 145
    assert counts == receipt["splits"]["train"]["category_counts"]
    val = {Path(s).name.split(".")[0] for s in receipt["splits"]["val"]["scene_refs"]}
    prior = {}
    for path in ["objectnav_train_ap_review_20261124", "objectnav_train_dev_followup_20261128_disjoint",
                 "objectnav_vlfm_20261129_version100/train80"]:
        for s in load(ROOT/"runtime/diagnostics"/path/"manifest.json")["scenes"]:
            prior[s["scene"]] = "dev"
    for r in load(ROOT/"runtime/diagnostics/robot_frontier_cnn_20261208/scale01/manifest.json")["cases"].values():
        if r["scene"] not in val:
            prior[r["scene"]] = r["split"]
    by_scene = {r["scene"]:r for r in rows}
    assert val.isdisjoint(by_scene) and prior.keys() <= by_scene.keys()
    save(out/"inventory.json", dict(seed=SEED, commit=commit(), receipt=digest(RECEIPT), profile=digest(PROFILE),
         scenes=by_scene, total=sum(counts.values()), counts=counts, prior=prior,
         partitions=split(by_scene,prior)))


def sample(eps, scene):
    pools = defaultdict(list)
    for i, e in enumerate(eps):
        pools[e["object_category"]].append(i)
    rng = random.Random(SEED+scene)
    for cat in sorted(pools):
        rng.shuffle(pools[cat])
    while pools:
        cats = sorted(pools)
        rng.shuffle(cats)
        for cat in cats:
            yield pools[cat].pop()
            if not pools[cat]:
                del pools[cat]


def geometry(job):
    import numpy as np
    from audit_objectnav_benchmark import physical_check
    from build_objectnav_ap_smoke import floor_anchors, anchor_ap_candidates, topdown_slice
    from objectnav_floor_protocol import SingleFloor
    from run_objectnav_navmesh_medium import build_mesh
    from run_objectnav_eval import simulator
    from run_objectnav_navmesh_pilot import mesh_settings, snap, horizontal_shift
    from solve_objectnav_rssi_graph import sample_route

    out, item = job
    scene, shard, asset = inputs(item["ref"])
    limit = item.get("target",20)
    config = load(ROOT/"configs/benchmark/objectnav_train_ap_review_v1.json")
    for key in ["episode_pool_per_category","scene_count","task_count","loss_db_per_crossing","reference_rss_1m_dbm"]:
        config.pop(key)
    config.update(selection_seed=SEED, scope="v2_train10000" if "target" in item else "v2_train500", stop_radius_m=.2, ap_candidates_per_floor=1,
                  rssi_grid_step_m=.10)
    with gzip.open(shard) as f:
        src = json.load(f)
    eps = src["episodes"]
    assert digest(shard) == item["source_sha256"][str(shard.relative_to(ROOT))]
    tol = config["floor_tolerance_m"]
    anchors = floor_anchors(eps, tol, sampled_pool=True)
    mesh = out/(scene+".navmesh")
    tasks, floors, audit, cache = [], {}, [], {}
    with simulator(dict(source_ref=item["ref"]), render=False, gpu_device=0, profile=load(PROFILE)) as sim:
        build_mesh(sim, mesh, load(PROFILE))
        finder = sim.pathfinder
        settings = mesh_settings(finder.nav_mesh_settings)
        for row in sample(eps, scene):
            e = eps[row]
            cat = e["object_category"]
            initial = e["start_position"]
            start = snap(finder, initial)
            idx = min(range(len(anchors)),key=lambda k:abs(anchors[k]-initial[1]))
            y, fid = anchors[idx], f"L{idx+1}"
            rec = dict(source_row=row, category=cat, floor=fid, status="start")
            audit.append(rec)
            rule = SingleFloor(finder, y, tol, .2, 500)
            if not all(map(math.isfinite,start)) or horizontal_shift(start,initial) > .05 or not rule.in_band(start):
                continue
            if (fid,cat) not in cache:
                goals = src["goals_by_category"][asset.name+"_"+cat]
                cache[fid,cat] = rule.viewpoints(goals)
            views = cache[fid,cat]
            rec["status"] = "missing_or_initial_stop"
            if not len(views) or rule.is_stop(start, views):
                continue
            rec["status"] = "no_exact_same_floor_reference"
            route = rule.shortest(start, views)
            if route is None or not 0 < route.geodesic_distance < math.inf:
                continue
            path = [p.tolist() for p in route.points]
            if math.dist(path[0],start)>.0001 or not rule.on_floor(path) or not rule.is_stop(path[-1],views):
                continue
            rec["status"] = "surface"
            try:
                physical_check(finder,path,y,tol)
            except ValueError:
                continue
            if fid not in floors:
                top, mask = topdown_slice(finder,y,tol)
                aps = anchor_ap_candidates(finder,top,mask,y,config,center_ranked=True)
                floors[fid] = dict(y=y,map=top,candidates=[a for a in aps if rule.in_band(a["xyz"])])
            rec["status"] = "selected"
            tasks.append(dict(source_row=row, source_episode_id=e["episode_id"], category=cat, floor=fid,
                start_rotation=e["start_rotation"], official_start_position=initial,
                route_xyz=sample_route(path,.15), native=path, reference_m=route.geodesic_distance,
                spl_reference_m=route.geodesic_distance, verified_viewpoints_xyz=[path[-1]]))
            if len(tasks)==limit:
                break
    assert len(tasks)==limit
    rel = str(mesh.relative_to(ROOT))
    save(out/f"{scene}.pool.json", dict(source_ref=item["ref"], split="train", config=config,
         source_episode_count=len(eps), navmesh=rel, settings=settings, tasks=tasks, floors=floors,
         scope_audit=audit, source_sha256={**item["source_sha256"],rel:digest(mesh)}))
    return scene,len(audit),len(floors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    parser.add_argument("--workers",type=int,default=10)
    args = parser.parse_args()
    out = args.out.resolve()
    assert ROOT/"runtime" in out.parents
    freeze(out,args.workers)
    inv = load(out/"inventory.json")
    with ProcessPoolExecutor(args.workers) as pool:
        for report in pool.map(geometry, [(out,inv["scenes"][s]) for s in inv["partitions"]["pilot"]]):
            print(report, flush=True)
