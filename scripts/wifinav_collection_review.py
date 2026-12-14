"""Emit compact per-floor / per-task review data from a verified Train run, render HTML locally."""
import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

import numpy as np

from wifinav_collect import ROOT, BASE, PACKAGE, INDEX, REF, check, verified, load, digest
from wifinav_native_inputs import native_frames, training_targets

TEMPLATE = Path(__file__).with_name("wifinav_collection_review.html")


def encode(obj):
    raw = json.dumps(obj, ensure_ascii=True, allow_nan=False, separators=(",",":")).encode()
    return base64.b64encode(gzip.compress(raw, compresslevel=5, mtime=0)).decode()


def b64(array):
    return base64.b64encode(np.ascontiguousarray(array).tobytes()).decode()


def xz(points):
    return np.asarray(points,dtype=float).reshape(-1,3)[:,[0,2]].round(4).tolist()


def map_delta(view, previous):
    """Lossless changes on the VLFM grid, including cells becoming unknown."""
    h,w=view["shape"]
    state=np.frombuffer(base64.b64decode(view["state_b64"],validate=True),np.uint8).reshape(h,w)
    check(not (state>2).any() and (state==1).sum()==view["known_free"] and
          (state==2).sum()==view["known_obstacle"],"Unexpected map state")
    check(view["step_m"]==.05 and np.allclose([view["column_step_xy"],view["row_step_xy"]],
                                              [[0,-.05],[.05,0]]),"Map axes")
    origin=np.array(view["first_center_xy"])*[20,-20]
    r,c=np.rint(origin).astype(int)
    check(np.allclose([r,c],origin,atol=1e-5,rtol=0),"Unaligned crop")
    prior=np.zeros_like(state)
    if previous is not None:
        y,x,old=previous
        i,j=max(r,y),max(c,x)
        a,b=min(r+h,y+old.shape[0]),min(c+w,x+old.shape[1])
        if i<a and j<b:
            prior[i-r:a-r,j-c:b-c]=old[i-y:a-y,j-x:b-x]
    idx=np.flatnonzero(prior!=state)
    changes=np.diff(idx,prepend=0)*4+state.ravel()[idx]
    stamp=[int(r),int(c),h,w,b64(changes.astype("<u4"))]
    return stamp,(r,c,state)


def packet_plot(csi, received, radio):
    check(csi.shape == (len(received),4,64), "Unexpected CSI shape")
    check(np.array_equal(received,np.isfinite(radio)) and not np.any(csi[~received]),"Bad packet mask")
    power = abs(csi[received].astype(complex))**2
    check(np.allclose(15+10*np.log10(power.mean(axis=(1,2))),radio[received],atol=1.e-4,rtol=0), "Bad packet power")
    # 1 dB per level. This heat map never replaces the raw complex measurements.
    return b64(np.clip(np.rint(15+10*np.log10(np.maximum(power,1e-15)))+120,0,155).astype('u1'))


def floor_data(files, scene, floor, ref, pins):
    def read(suffix):
        key=f"radio02/{scene}{suffix}"
        return verified(BASE/key,files[key])
    key=scene+"."+floor
    geom=load(read(".geometry.json"))
    data=geom["floors"][floor]
    texture=load(read(f".{floor}.texture.json"))
    geo=data["map"]
    meters=texture["meters_per_pixel"]
    left=texture["top_left_xz"]
    check(np.allclose(np.asarray(geo["first_center_xz"])-geo["meters_per_pixel"]/2,left,atol=.001),
          "Texture not aligned")
    ref_floor=load(verified(ref/(key+".json"), pins[key]))
    check(ref_floor["scene"]==scene and ref_floor["floor"]==floor and ref_floor["partition"]=="train","Wrong reference")
    with np.load(read(f".{floor}.npz")) as radio:
        xyz=radio["xyz"][:,[0,2]]
        cells=np.rint((xyz-geo["first_center_xz"])/.10).astype(int)
        check(np.allclose(xyz,np.asarray(geo["first_center_xz"])+cells*.10,atol=.001),"Off-grid RF")
        w,h=cells.max(axis=0)+1
        grid=np.zeros((h,w),np.uint8)
        # 0 = outside, 1 = unresolved, 2..202 = -160..40 dBm
        grid[cells[:,1],cells[:,0]]=np.where(np.isfinite(radio["clean"]),
            np.clip(np.rint(radio["clean"])+162,2,202),1)
    output=dict(key=key,origin=left,mpp=meters,width=texture["width"],height=texture["height"],
                image=texture["rgba_webp_base64"],grid=b64(grid),size=grid.shape,center=geo["first_center_xz"],
                ap=xz([data["candidates"][0]["xyz"]])[0])
    return output,{t["source_row"]:t for t in geom["tasks"]},{t["row"]:t for t in ref_floor["tasks"]}


def detail(folder, item, ref, verified_row):
    nav=load(folder/"navigation.json")
    tr,score=nav["trace"],nav["score"]
    check(not tr["labeled_frames"] and not tr["observed_rssi_samples"] and not tr["observed_rssi_missing"],"Policy leak")
    check(score["termination"] in ("success","budget","floor_violation","invalid_stop"),"Incomplete trajectory")
    points=np.asarray(tr["positions"])[:,[0,2]]
    start=points[0]
    _,y,_,w=item["start_rotation"]
    angle=2*np.arctan2(y,w)
    c,s=np.cos(angle),np.sin(angle)
    axes=np.array([[-s,-c],[-c,s]])
    ev=load(folder/"radio.eval.json")
    clean=np.asarray(ev["clean"],float)
    with np.load(folder/"history.npz") as h:
        pose,rx,rssi=h["pose"],h["received"],h["rssi"]
        check(h["actions"].tolist()==tr["actions"] and np.array_equal(clean>=-84,rx),"Observation mismatch")
        heat=packet_plot(h["csi"],rx,rssi)
    n=len(rx)
    check(n==len(points)-1==len(tr["actions"]) and np.allclose(start+pose[:,:2]@axes,points[:-1],atol=.001,rtol=0),
          "Native pose drift")
    observations=[[round(float(v),3) if ok else None,round(float(t),3) if np.isfinite(t) else None]
                  for ok,v,t in zip(rx,rssi,clean)]
    status=Counter()
    qs=[]
    weights=training_targets(folder)
    labels={(i,j):(reason,v) for i,j,reason,v,_ in load(folder/"labels.json")}
    per_step={}; locations=set()
    previous=None
    maps={}
    for i,_,view,_ in native_frames(folder):
        maps[i],previous=map_delta(view,previous)
        frame=[]
        ids=np.flatnonzero(rx[:i+1])[::-1]
        for j,p in enumerate(view["frontier_xy"]):
            reason,v=labels.pop((i,j))
            status[reason]+=1
            pos=(start+p@axes).round(4).tolist()
            index=None
            if v is not None:
                value,wt=weights.pop((i,j))
                check(v==value and i>=20, "Warmup or label mismatch")
                key=tuple(np.rint(np.array(p)/.2))
                first=key not in locations
                locations.add(key)
                t=int(ids[np.argmin(np.linalg.norm(pose[ids,:2]-p,axis=1))]) if len(ids) else None
                index=len(qs)
                qs.append([i,j,*pos,round(v,3),t,round(wt,7),int(first),int(v<-75),
                           int(t is not None and v < -75 <= rssi[t])])
            frame.append([*pos,index,reason,*np.around(p,4).tolist()])
        per_step[i]=frame
    counts=verified_row["counts"]
    check(not labels and not weights and len(qs)==counts.get("usable",0) and len(locations)==counts.get("unique",0),
          "Missing or duplicate frontier")
    check(sum(row[-1] and row[-3] for row in qs)==counts.get("new_miss",0),"Miss count differs")
    estimates={}
    for step,r in verified_row["ap"]["body"].items():
        if r["xy_m"] is not None:
            xy=(start+r["xy_m"]@axes).round(4).tolist()
        else:
            xy=None
        estimates[step]=[xy,r["status"],r["views"],r["error_m"]]
    end=estimates[str(n-1)]
    summary=dict(term=score["termination"],length=round(score["length_m"],3),steps=n,
                 collisions=tr["collisions"],rx=int(rx.sum()),missing=int((~np.isfinite(clean)).sum()),
                 low=int(np.sum(clean<-84)),raw=sum(status.values()),usable=len(qs),unique=len(locations),
                 paired=sum(q[5] is not None for q in qs),
                 warmup=status["warmup"],off=status["off_mesh"],unknown=status["unknown"],
                 weak=counts.get("weak",0),miss=counts.get("new_miss",0),ap=end[3],state=end[1],
                 corrected=len(ev["target_changes"])+len(ev["exact_receivers"]))
    check(summary["steps"]==summary["rx"]+summary["low"]+summary["missing"],"Packet partition")
    check(len(qs)+summary["warmup"]+summary["off"]+summary["unknown"]==summary["raw"],"Candidate partition")
    check(list(maps)==list(range(0,n,3)),"Missing VLFM snapshot")
    return summary,dict(track=points.round(4).tolist(),actions=tr["actions"],r=observations,csi=heat,queries=qs,
           maps=maps,pose=pose.astype(float).round(5).tolist(),
           frames=per_step,geo=xz(item["route_xyz"]),route=xz(ref["route"]),views=xz(item["verified_viewpoints_xyz"]),
           ap=estimates,targets=ev["target_changes"],receivers=ev["exact_receivers"],score=score)


def export(body, verification, expected):
    meta=load(body/"manifest.json")
    pin=digest(body/"manifest.json")
    audit=load(verification)
    source=ROOT/meta["source"]
    original=load(verified(source/"manifest.json",meta["source_sha"]))
    check(meta["radio"]=="body_array_v1" and audit["manifest"]==pin and meta["warmup"]==20
          and meta["gate_dbm"]==-84 and meta["map_source"]=="vlfm_native_xy_v1"
          and original["model"]==meta["model"] and original["profile"]==meta["profile"], "Wrong verification")
    check(len(audit["rows"])==len(meta["tasks"])==expected and original["tasks"][:expected]==meta["tasks"],"Wrong sample")
    check(len({(t["scene"],t["row"]) for t in meta["tasks"]})==expected,"Repeated task")
    check(original["index"]==INDEX and original["reference"]==load(REF)["train"],"Unexpected split")
    idx=load(verified(PACKAGE/"index.json",INDEX))
    scenes={entry["scene"]:entry["files"] for entry in load(verified(BASE/"audit03/manifest.json",idx["manifest"]))["scenes"]}
    ref=ROOT/original["reference"]["root"]
    pins=load(verified(ref/"manifest.json",original["reference"]["manifest"]))["files"]
    summaries=[None]*expected
    groups={}
    for i,t in enumerate(meta["tasks"]):
        check(t["partition"]=="train","Wrong split")
        groups.setdefault((t["scene"],t["floor"]),[]).append((i,t))
    for (scene,floor),tasks in groups.items():
        data,items,routes=floor_data(scenes[scene],scene,floor,ref,pins)
        print(data["key"],encode(data))
        for i,t in tasks:
            f=body/"tasks"/f"{i:05d}"
            done=load(f/"done.json")
            check(done["manifest"]==pin and done["task"]==t and done["index"]==i,"Mismatched task")
            for file,h in done["sha"].items():
                verified(f/file,h)
            row=audit["rows"][i]
            item=items[t["row"]]
            check(row["scene"]==scene and item["category"]==t["category"] and item["floor"]==floor,"Wrong geometry")
            summary,record=detail(f,item,routes[t["row"]],row)
            summaries[i]=dict(id=i,**t,**summary)
            print(i,encode(record))
    for field,metric in [("steps","states"),("rx","rx"),("missing","unknown"),("low","below"),
                         ("usable","usable"),("unique","unique"),("weak","weak"),("miss","new_miss")]:
        check(sum(row[field] for row in summaries)==audit["counts"].get(metric,0),"Report mismatch: "+field)
    info=dict(tasks=summaries,raw=meta["source_sha"],body=pin,verification=digest(verification),
              commit=original["commit"],sim=meta["commit"],model=meta["model"]["policy_revision"],
              counts=audit["counts"],summary=audit["summary"])
    print("index",json.dumps(info,allow_nan=False,separators=(",",":")))


def render(inp, path):
    assets={}
    info=None
    for line in inp:
        key,data=line.strip().split(" ",1)
        if key=="index":
            info=json.loads(data)
        else:
            check(key not in assets, "Repeated asset")
            assets[key]=data
    check(info is not None, "Incomplete export")
    required={str(t["id"]) for t in info["tasks"]}|{t["scene"]+"."+t["floor"] for t in info["tasks"]}
    check(required==set(assets),"Missing assets")
    for k,v in assets.items():
        json.loads(gzip.decompress(base64.b64decode(v,validate=True)))
    template=TEMPLATE.read_text()
    content=json.dumps([info,assets],separators=(",",":")).replace("<","\\u003c")
    check(template.count("__PAYLOAD__")==1,"Missing template marker")
    with path.open("x",encoding="utf-8") as out:
        out.write(template.replace("__PAYLOAD__",content))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    jobs=parser.add_subparsers(dest="mode", required=True)
    e=jobs.add_parser("export")
    e.add_argument("body",type=Path)
    e.add_argument("verification",type=Path)
    e.add_argument("expected",type=int)
    r=jobs.add_parser("render")
    r.add_argument("output",type=Path)
    args=parser.parse_args()
    if args.mode=="export":
        export(args.body,args.verification,args.expected)
    else:
        render(sys.stdin,args.output)
