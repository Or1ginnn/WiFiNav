"""Verified offline Val access. Keep old scores reproducible and never expose fields to the agent."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from wifinav_val_complete import BASE, ROOT, checked, load, SETTINGS, commit
from wifinav_val_refine import REFINE
from wifinav_val_replan import check_channel, CONFIG, Field
from score_wifinav_v2 import read_scene, score


def read_index():
    pin=load(ROOT/"configs/benchmark/wifinav_val_completion.json")
    root=ROOT/pin["root"]
    manifest=load(checked(root/"manifest.json",pin["manifest"]))
    protocol=load(checked(root/"protocol.json",manifest["protocol"]))
    if (protocol["settings"]["config"]!=SETTINGS or protocol["settings"]["pilot"]
            or protocol["routes"]!=CONFIG or protocol["refinement"]["config"]!=REFINE
            or set(protocol["tasks"])!=set(manifest["routes"]) or len(manifest["routes"])!=75
            or sum(map(len,protocol["tasks"].values()))!=1000):
        raise ValueError("Expected full Val overlay")
    return root,manifest,protocol


def read_floor(index,stem):
    root,manifest,protocol=index
    s,f=stem.split(".")
    name=f"radio01/{stem}.npz"
    path=checked(root/name,protocol["files"][s][name])
    floor=load(checked(root/"routes"/(stem+".json"),manifest["routes"][stem]))
    assert (s,f)==(floor["scene"],floor["floor"])
    assert [v["row"] for v in floor["tasks"]]==protocol["tasks"][stem]
    with np.load(path) as data:
        check_channel(data)
        direct=data["method"]==6
    field=Field(path,dict(sha256=protocol["files"][s][name]))
    return field,direct,floor["tasks"]


def evaluate_scene(job):
    rec,trace=job
    src=load(checked(BASE/"audit01/manifest.json",SETTINGS["source"]))
    index=read_index()
    cache={}
    count=0
    for t,prepared,_ in read_scene(src,BASE,rec):
        row=t["source_row"]
        if trace is not None and trace["source_row"]!=row:
            continue
        stem=rec["scene"]+"."+t["floor"]
        if stem not in cache:
            cache[stem]=read_floor(index,stem)
        field,direct,entries=cache[stem]
        ref,=[r for r in entries if r["row"]==row]
        assert ref["reference_m"]==t["spl_reference_m"]
        if trace is not None:
            answer=score(prepared,field,trace)
            from wifinav_val_replan import sensitivity
            xy=np.array(trace["positions"][:answer["scored_actions"]+1],dtype=float)
            if len(xy)<2:
                xy=np.repeat(xy,2,axis=0)
            answer["exact_cells_diagnostic"]=sensitivity(field,xy,direct)
            return answer
        start=prepared[0]["start_position"]
        early=score(prepared,field,dict(actions=["stop"],positions=[start,start]))
        assert early["termination"]=="invalid_stop" and not early["communication_success"]
        _,rule,views,bounds=prepared
        stop=ref["route"][-1]
        assert rule.score(stop,views,bounds,dict(actions=["stop"],positions=[stop,stop]))["success"]
        assert abs(bounds[0]-ref["reference_m"])<1e-4
        count+=1
    if trace is not None:
        raise ValueError("Unknown task row")
    return count


def main(workers,trace):
    if not __debug__:
        raise RuntimeError("Verification requires assertions")
    src=load(checked(BASE/"audit01/manifest.json",SETTINGS["source"]))
    if trace is not None:
        rec,=[r for r in src["scenes"] if r["scene"]==trace["scene"]]
        return evaluate_scene((rec,trace))
    with ProcessPoolExecutor(workers) as pool:
        n=sum(pool.map(evaluate_scene,[(r,None) for r in src["scenes"]]))
    assert n==1000
    return dict(rejected_at_start=n,accepted_at_reference=n)


if __name__=="__main__":
    import json
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trace",type=Path,help="Single trusted trace, original scorer with updated field")
    p.add_argument("--workers",type=int,default=8)
    args=p.parse_args()
    result=main(args.workers,load(args.trace) if args.trace else None)
    print(json.dumps(dict(commit=commit(),source=load(ROOT/"configs/benchmark/wifinav_val_completion.json"),
                          result=result),allow_nan=False))
