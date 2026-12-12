"""Prepare the validation comparison and optionally rescore the frozen NoSignal trajectories."""
import argparse
import base64
from collections import Counter
import math
from pathlib import Path
import numpy as np

from wifinav_v2_train import ROOT, load, save, digest, commit
from wifinav_v2_val import PIN, V1, VERSION, original
from wifinav_v2_routes import STEPS, samples
from score_wifinav_v2 import read_scene, score
from audit_wifinav_v2 import risk_lengths

RUN = ROOT/"runtime/diagnostics/objectnav_vlfm_20261129_val957"
TRACE_PIN = "6843dc58fd703283c50ba838d2b4ae2a7e0465e64940e6e35e820b944fe2b137"


def archived_profile(p,points,counts):
    assert len(p["samples_dbm"])==sum(counts)+1
    assert len(counts)==len(points)-1 and p["missing_points"]==0
    x=np.array(p["samples_dbm"])
    return dict(path=np.round(np.asarray(points)[:,[0,2]],5).tolist(),counts=counts,
                samples=np.round((x[1:]+x[:-1])/2,3).tolist(),endpoints=[x[0],x[-1]],
                length=p["length_m"],weak=p["weak_length_m"],severe=p["outage_length_m"],
                no_path=0,longest=p["longest_outage_m"],known_longest=p["longest_outage_m"])


def archived_scene(rec,base):
    scene=rec["scene"]
    for name,h in rec["files"].items():
        assert digest(V1/name)==h
    g=load(V1/f"{scene}.geometry.json")
    old=load(V1/f"{scene}.radio.json")["radio"]["floors"]
    refs=load(V1/f"{scene}.rssi_reference.json")["tasks"]
    tasks=load(base/f"{scene}.pool.json")["tasks"]
    floors,rows={},[]
    for fid,entry in old.items():
        f=g["floors"][fid]
        data=entry["candidates"]["AP-01"]
        grid=np.frombuffer(base64.b64decode(data["grid_int8"]),np.int8)
        shape=entry["height"],entry["width"]
        valid=grid!=-128
        covered=np.unpackbits(np.frombuffer(base64.b64decode(data["covered_bits"]),np.uint8),count=len(grid))
        assert math.prod(shape)==len(grid)
        # The legacy map rounded RSSI, but recorded the coverage boundary separately.
        heat=np.where(valid,np.where(covered,np.clip(-grid,1,67),np.clip(-grid,68,127)),0).astype(np.uint8)
        floors[scene+"/"+fid]=dict(shape=shape,origin=f["map"]["first_center_xz"],step=entry["grid_step_m"],
                cells=int(valid.sum()),covered=int(covered.sum()),no_path=0,ap=f["candidates"][0]["xyz"],
                heat=base64.b64encode(heat.tobytes()).decode(),texture=entry["cutaway"])
    for t in tasks:
        row=t["source_row"]
        ref=refs[str(row)]["AP-01"]
        pts=np.array(t["native"])
        assert np.allclose(pts[[0,-1]],np.array(ref["route_xyz"])[[0,-1]],atol=1e-4,rtol=0)
        segments=samples(pts,[(i,i+1) for i in range(len(pts)-1)],STEPS[0])[-1].tolist()
        alternate="baseline_route_xyz" in ref
        if alternate:
            pts=np.array(ref["baseline_route_xyz"])
            segments=[1]*(len(pts)-1)
        geo=archived_profile(ref["baseline_profile"],pts,segments)
        radio=archived_profile(ref["profile"],ref["route_xyz"],[1]*(len(ref["route_xyz"])-1))
        rows.append(dict(scene=scene,row=row,floor=t["floor"],category=t["category"],geo=geo,radio=radio,alternate=alternate))
    return floors,rows


def legacy(base,target):
    frozen=original()
    floors,rows={},[]
    for rec in frozen["scenes"]:
        f,t=archived_scene(rec,base)
        floors.update(f)
        rows.extend(t)
    assert len(rows)==1000 and len(floors)==75
    assert sum(r["radio"]["longest"]>2 for r in rows)==105
    assert sum(r["geo"]["longest"]>2 for r in rows)==135
    save(target,dict(tasks=rows,floors=floors,source=PIN,commit=commit(),sample=frozen["review_sample"]))


def replay(base,audit,out):
    m=load(audit/"manifest.json")
    sha=digest(audit/"manifest.json")
    assert m["version"]==VERSION and sha==load(audit/"audit.json")["manifest_sha"]
    assert digest(RUN/"results.json")==TRACE_PIN
    records=load(RUN/"results.json")
    traces={(r["scene"],r["trace"]["source_row"]):r for r in records}
    assert len(traces)==len(records)==957
    rows=[]
    for rec in m["scenes"]:
        s=rec["scene"]
        for t,prepared,field in read_scene(m,base,rec):
            row=t["source_row"]
            r=traces.pop((s,row),None)
            if not r:
                continue
            assert r["track"]=="no_signal" and r["communication"]["available"]
            nav=score(prepared,field,r["trace"])
            for k,v in r["navigation"].items():
                assert nav[k]==v,(s,row,k,v,nav[k])
            old=r["communication"]["longest_outage_m"]
            risk=nav["risk"]
            xyz=np.array(r["trace"]["positions"][:nav["scored_actions"]+1])
            if len(xyz)==1:
                xyz=np.repeat(xyz,2,axis=0)
            mids,_,_,counts=samples(xyz,[(i,i+1) for i in range(len(xyz)-1)],STEPS[0])
            known=risk_lengths(xyz,dict(samples=field.values(mids)[0],counts=counts))
            rows.append(dict(scene=s,row=row,success=nav["success"],spl=nav["spl"],termination=nav["termination"],
                   old=old,new=risk["longest"],known=known,missing=risk["no_path"],severe=risk["severe"],
                   joint=nav["communication_success"],length=nav["length_m"],gap=risk["max_cell_gap"]))
    assert not traces and len(rows)==957
    summary=dict(n=len(rows),success=sum(r["success"] for r in rows),spl=sum(r["spl"] for r in rows)/len(rows),
        old=sum(r["success"] and r["old"]<=2 for r in rows),new=sum(r["joint"] for r in rows),
        gained=sum(r["joint"] and r["old"]>2 for r in rows),
        lost=sum(r["success"] and r["old"]<=2<r["new"] for r in rows),
        uncertain=sum(r["success"] and r["known"]<=2<r["new"] for r in rows),
        terminations=Counter(r["termination"] for r in rows),max_gap=max(r["gap"] for r in rows))
    assert summary["success"]==585 and summary["old"]==439
    save(out,dict(commit=commit(),manifest=sha,source=TRACE_PIN,summary=summary,rows=rows))
    print(summary)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("target")
    p.add_argument("--audit")
    args=p.parse_args()
    if args.audit:
        replay(args.base,args.base/args.audit,args.base/args.target)
    else:
        legacy(args.base,args.base/args.target)
