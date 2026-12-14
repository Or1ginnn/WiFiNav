"""Actual 5 cm planning on every candidate, paired comparisons and leave-one-task-out."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import shutil

import numpy as np
from wifinav_ap160 import (ROOT, PIN, WIRE, ROUTES, RULES, BLOCK, CAP, checked, plan, source,
                           digest, load, save, commit, chunkname)
from wifinav_v2_route5 import build, measure, CONFIG
from wifinav_v2_routes import Field
from wifinav_val_replan import sensitivity
from audit_wifinav_route5 import inspect


def classify(geo, radio, geobest, radioworst):
    if not geobest<=geo+1e-6 or not radio<=radioworst+1e-6:
        raise ValueError("Invalid exposure bounds")
    category=("both" if radio>2 else "rescue") if geo>2 else ("lost" if radio>2 else "ok")
    return category,geobest>2>=radioworst


def metrics(rows):
    n=len(rows)
    counts={k:sum(r["kind"]==k for r in rows) for k in ("ok","rescue","both","lost")}
    assert sum(counts.values())==n and n>0
    return dict(n=n,**counts,robust=sum(r["robust"] for r in rows),
                margin=sum(r["geobest"]>2.05 and r["radioworst"]<=1.95 for r in rows),
                short=sum(r["robust"] and r["radio"]["length"]<=1.5*r["geo"]["length"] for r in rows),
                over2x=sum(r["radio"]["length"]>=2*r["geo"]["length"] for r in rows),
                lower=sum(r["geo"]["severe"]-r["radio"]["severe"]>=.5 for r in rows),
                extra=sum(r["radio"]["length"]-r["geo"]["length"] for r in rows),
                geo_severe=sum(r["geo"]["severe"] for r in rows),
                radio_severe=sum(r["radio"]["severe"] for r in rows))


def pick(candidates):
    first=candidates[0]
    cap=max(first["both"],first["n"]//5)
    allowed=[i for i,c in enumerate(candidates) if c["both"]<=cap]
    return min(allowed,key=lambda i:(-candidates[i]["robust"],candidates[i]["both"],
                                     round(candidates[i]["extra"],9),i))


def compare(sets):
    keys=[r["row"] for r in sets[0]]
    if len(sets)!=16 or len(set(keys))!=len(keys) or any([r["row"] for r in group]!=keys for group in sets):
        raise ValueError("Mismatched AP tasks")
    stats=[metrics(group) for group in sets]
    chosen=pick(stats)
    hold=[pick([metrics(group[:i]+group[i+1:]) for group in sets]) for i in range(len(keys))]
    return dict(selected=chosen,loo=hold,stats=stats)


def project(job):
    root,out,f,j,blocks=job
    stem,s,fid=f["stem"],f["scene"],f["fid"]
    folder=out/(stem+f".{j+1:02d}")
    folder.mkdir()
    for path in ("channel","graph","new"):
        (folder/path).mkdir()
    rec=dict(scene=s,partition="train",files={})
    g=load(source(f["rec"],f"{WIRE}/{s}.geometry.json"))
    g["floors"][fid]["candidates"]=[f["anchors"][j]]
    g["ap_floor_validation"]={fid:dict(legal=f["legal"],anchor=f["anchors"][j])}
    g["config"]["ap_candidates_per_floor"]=1
    save(folder/"channel"/(s+".geometry.json"),g)
    shutil.copyfile(source(f["rec"],f"{ROUTES}/{s}.routes.json"),folder/"graph"/(s+".routes.json"))
    with np.load(source(f["rec"],f"{WIRE}/{stem}.npz")) as z:
        xyz=z["xyz"]
    assert len(xyz)==f["sites"]
    power=[]
    modes=[]
    saturations=0
    for i in range(0,len(xyz),BLOCK):
        name=chunkname(f,j,i)
        meta=load(checked(root/"blocks"/(name+".json"),blocks[name]))
        if meta["counts"] is None:
            assert meta["origin"]=="recertified"
        else:
            assert all(c<(1200000 if phase==4 else CAP) or size>1 for phase,size,c in meta["counts"])
            saturations+=sum(c>=(1200000 if phase==4 else CAP) for phase,_,c in meta["counts"])
        with np.load(checked(root/"blocks"/(name+".npz"),meta["sha"])) as z:
            assert len(z["clean"])==len(z["method"])==meta["n"]==min(BLOCK,len(xyz)-i)
            assert np.bincount(z["method"],minlength=5).tolist()==meta["source"]
            power.append(z["clean"])
            modes.append(z["method"])
    db=np.concatenate(power)
    method=np.concatenate(modes)
    assert np.all(np.isfinite(db)) and np.isin(method,[1,2,3,4]).all()
    channel=f"channel/{stem}.npz"
    with (folder/channel).open("xb") as file:
        np.savez_compressed(file,xyz=xyz,clean=db,method=method)
    rec["files"]={name:digest(folder/name) for name in
                  (f"channel/{s}.geometry.json",f"graph/{s}.routes.json",channel)}
    _,sha=build((folder,folder/"new","channel","graph",rec,fid,f["rows"]))
    checked_rows,_=inspect((folder/"new",stem,sha,f["rows"],folder,"channel","graph",rec))
    field=Field(folder/channel,dict(sha256=rec["files"][channel]))
    base=load(folder/"graph"/(s+".routes.json"))["tasks"]
    solution=load(folder/"new"/(stem+".json"))["tasks"]
    rows=[]
    assert len(checked_rows)==len(solution)==len(f["rows"])
    for r in solution:
        geo=np.array(base[str(r["row"])]["local"])
        radio=np.array(r["route"])
        assert np.array_equal(geo[[0,-1]],radio[[0,-1]])
        assert measure(field,geo)==r["geo"] and r["geo"]["no_path"]==r["radio"]["no_path"]==0
        gs=sensitivity(field,geo,method>=3)
        rs=sensitivity(field,radio,method>=3)
        kind,robust=classify(r["geo"]["longest"],r["radio"]["longest"],gs["best"],rs["worst"])
        rows.append(dict(row=r["row"],category=r["category"],geo=r["geo"],radio=r["radio"],
                         geobest=gs["best"],radioworst=rs["worst"],kind=kind,robust=robust,
                         gdirect=gs["direct_m"],rdirect=rs["direct_m"]))
    save(folder/"result.json",dict(files=rec["files"],sha=sha,rows=rows,
         mode=np.bincount(method,minlength=5).tolist(),cap_split=saturations))
    return folder.name,digest(folder/"result.json")


def assemble(out,p,pins):
    tab=[]
    total=dict(old=[],chosen=[],loo=[])
    modes=np.zeros(5,int)
    splits=0
    for f in p["floors"]:
        sets=[]
        for j in range(16):
            key=f["stem"]+f".{j+1:02d}"
            v=load(checked(out/key/"result.json",pins[key]))
            sets.append(v["rows"])
            modes+=v["mode"]
            splits+=v["cap_split"]
        comparison=compare(sets)
        tab.append(dict(stem=f["stem"],**comparison))
        total["old"].extend(sets[0])
        total["chosen"].extend(sets[comparison["selected"]])
        total["loo"].extend(sets[j][i] for i,j in enumerate(comparison["loo"]))
    assert len(tab)==10 and all(len(rows)==184 for rows in total.values())
    results={k:metrics(v) for k,v in total.items()}
    transitions={k:dict(gained=sum(a["robust"] and not b["robust"] for a,b in zip(total[k],total["old"])),
                        lost=sum(b["robust"] and not a["robust"] for a,b in zip(total[k],total["old"])))
                 for k in ("chosen","loo")}
    return dict(floors=tab,stats=results,changes=transitions,modes=modes.tolist(),logged_cap_split=splits)


def main(root,out,workers):
    p=plan(root)
    meta=load(root/"radio.json")
    assert meta["schedule"]==digest(root/"schedule.json")
    recovery=load(checked(root/"recovery.json",meta["recovery"]))
    assert meta["schedule"]==recovery["schedule"]
    assert len(meta["blocks"])==16*sum((f["sites"]+BLOCK-1)//BLOCK for f in p["floors"])
    assert __debug__ and ROOT/"runtime/diagnostics" in out.parents
    out.mkdir()
    save(out/"protocol.json",dict(commit=commit(),solver=p["commit"],recovery=recovery["commit"],source=PIN,
         radio=digest(root/"radio.json"),config=RULES,planner=CONFIG,script=digest(Path(__file__))))
    pins={}
    with ProcessPoolExecutor(workers) as pool:
        jobs=[pool.submit(project,(root,out,f,j,meta["blocks"])) for f in reversed(p["floors"]) for j in range(16)]
        for future in as_completed(jobs):
            key,sha=future.result()
            pins[key]=sha
    assert len(pins)==160
    data=assemble(out,p,pins)
    save(out/"summary.json",data)
    save(out/"manifest.json",dict(files=pins,protocol=digest(out/"protocol.json"),
                                  summary=digest(out/"summary.json")))
    print("Verified",digest(out/"manifest.json"),data["stats"],flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--workers",type=int,default=32)
    args=cli.parse_args()
    main(args.root.resolve(),args.out.resolve(),args.workers)
