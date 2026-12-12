"""Score trusted Habitat action traces, or verify STOP and replay consistency on the Train pilot."""
import argparse
import gzip
import json
from pathlib import Path

import numpy as np

from wifinav_v2_train import load, digest, inputs, commit, ROOT
from wifinav_v2_routes import Field, profile, navigation_mesh_path, STEPS


def score(prepared, field, trace):
    episode, rule, views, bounds = prepared
    answer = rule.score(episode["start_position"],views,bounds,trace)
    xyz = np.asarray(trace["positions"][:answer["scored_actions"]+1],dtype=float)
    if len(xyz)==1:
        xyz = np.repeat(xyz,2,axis=0)
    p = profile(field,xyz,STEPS[0])
    answer["risk"] = {k:v for k,v in p.items() if k not in ("counts","samples")}
    answer["communication_success"] = int(answer["success"] and p["longest"]<=2.)
    return answer


def read_scene(manifest, base, rec):
    import habitat_sim
    from objectnav_floor_protocol import prepare
    name = rec["scene"]
    folder = base/manifest["radio_dir"]
    def checked(path):
        if digest(path) != rec["files"][str(path.relative_to(base))]:
            raise ValueError("Input differs from the audited manifest")
        return load(path)
    g = checked(folder/f"{name}.geometry.json")
    wire = checked(folder/f"{name}.radio.json")
    _,shard,_ = inputs(g["source_ref"])
    if digest(shard)!=g["source_sha256"][str(shard.relative_to(ROOT))]:
        raise ValueError("Episode input changed")
    with gzip.open(shard) as file:
        src = json.load(file)
    finder = habitat_sim.PathFinder()
    if not finder.load_nav_mesh(str(navigation_mesh_path(g))):
        raise ValueError("Missing navigation mesh")
    fields = {fid:Field(folder/f"{name}.{fid}.npz",meta) for fid,meta in wire["floors"].items()}
    g["config"]["start_snap_max_xz_m"] = .05
    for t in g["tasks"]:
        prepared = prepare(finder,g,src,t,action_budget=manifest["max_actions"])
        yield t,prepared,fields[t["floor"]]


def check_stops(job):
    m, base, rec = job
    checked = 0
    for t,prepared,field in read_scene(m,base,rec):
        start = prepared[0]["start_position"]
        stop = t["native"][-1]
        early = score(prepared,field,dict(actions=["stop"],positions=[start,start]))
        assert early["termination"]=="invalid_stop" and not early["communication_success"]
        # Unit probe at the valid viewpoint, not a rollout from the start.
        _,rule,views,bounds = prepared
        end = rule.score(stop,views,bounds,dict(actions=["stop"],positions=[stop,stop]))
        assert end["success"] and abs(bounds[0]-t["spl_reference_m"])<1e-4
        checked += 1
    return checked


def main(path, trace, workers=1):
    if not __debug__:
        raise RuntimeError("Scoring checks required")
    m = load(path)
    from wifinav_v2_val import VERSION,PIN
    expected = {("wifinav-v2-train500-pilot","train"):500,(VERSION,"val"):1000}.get((m["version"],m["split"]))
    if (m["version"],m["split"])==("wifinav-v2-train10000","train"):
        from wifinav_v2_expand_radio import INVENTORY, QUOTAS
        assert m["inventory_sha"]==INVENTORY==digest(path.parent.parent/"inventory.json") and m["quotas"]==QUOTAS
        expected=sum(QUOTAS.values())
    if not expected or digest(path)!=load(path.with_name("audit.json"))["manifest_sha"]:
        raise ValueError("Expected audited WiFiNav v2 manifest")
    if expected==1000 and m["prior_manifest"]!=PIN:
        raise ValueError("Unexpected source validation set")
    if trace is not None:
        for rec in m["scenes"]:
            if trace["scene"]==rec["scene"]:
                for t,prepared,field in read_scene(m,path.parent.parent,rec):
                    if trace["source_row"]==t["source_row"]:
                        return score(prepared,field,trace)
        raise ValueError("No task matching scene and source_row")
    jobs=[(m,path.parent.parent,rec) for rec in m["scenes"]]
    if workers>1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(workers) as pool:
            checked=sum(pool.map(check_stops,jobs))
    else:
        checked=sum(map(check_stops,jobs))
    assert checked==expected
    return dict(commit=commit(),manifest=digest(path),rejected_at_start=checked,accepted_at_viewpoint=checked)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    parser.add_argument("--trace",type=Path)
    parser.add_argument("--workers",type=int,default=1)
    args = parser.parse_args()
    print(json.dumps(main(args.manifest,load(args.trace) if args.trace else None,args.workers),allow_nan=False))
