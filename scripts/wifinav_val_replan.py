"""Apply a verified Val radio overlay and replan, without changing frozen v2 assets."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import shutil
import numpy as np

from wifinav_val_complete import (BASE, OLD, REF, REF_SHA, checked, SETTINGS, inventory,
                                  ROOT, save, load, digest, commit, CHUNK, CAP)
from wifinav_v2_route5 import prepare, build, measure, CONFIG
from wifinav_v2_routes import Field
from audit_wifinav_route5 import inspect
from wifinav_val_refine import REFINE, apply_refinement


def check_channel(data):
    v,obs,rx,h = (data[k] for k in ("clean","measured","receipt","csi"))
    assert np.isfinite(v).all() and np.array_equal(v>=-84,rx)
    assert np.array_equal(np.isfinite(obs),rx) and not h[~rx].any()
    db = 15+10*np.log10(np.mean(abs(h[rx].astype(complex))**2,axis=(1,2)))
    assert np.allclose(db,obs[rx],rtol=0,atol=1e-4)


def merge_floor(root, dest, stem, ids, rec, refine, extra):
    name = "radio01/"+stem+".npz"
    with np.load(checked(BASE/name,rec["prior"][name])) as original:
        data = dict(original)
        shape = data["clean"].shape
        for k in ("dense","deep","retry1","retry2","through"):
            data[k] = np.full(shape,np.nan)
        for k in ("method","hits"):
            data[k] = np.zeros(shape,np.int32)
        for start in range(0,len(ids),CHUNK):
            p = root/"blocks"/f"{stem}.{start}.json"
            info = load(p)
            assert info["stem"]==stem and info["start"]==start
            assert all(n<CAP or size>1 for mode,pos,size,n in info["counts"])
            with np.load(checked(p.with_suffix(".npz"),info["sha"])) as block:
                index = ids[start:start+CHUNK]
                assert np.array_equal(block["index"],index)
                for key in ("clean","measured","csi","method","hits","dense","deep","retry1","retry2","through"):
                    data[key][index] = block[key]
                data["receipt"][index] = block["clean"]>=-84
        mode = data["method"]
        assert np.array_equal(mode>0,np.isnan(original["clean"]))
        for k in original.files:
            assert np.array_equal(data[k][mode==0],original[k][mode==0],equal_nan=True)
        for j,key in enumerate(("dense","deep","retry1","retry2","through"),1):
            mask = mode==j
            assert np.array_equal(data["clean"][mask],data[key][mask])
            assert not np.isfinite(data[key][mode>j]).any()
        assert (mode<=5).all() and np.isfinite(data["through"][ids]).all()
    apply_refinement(refine,stem,extra,data)
    check_channel(data)
    with (dest/name).open("xb") as stream:
        np.savez_compressed(stream,**data)
    rec["files"][name] = digest(dest/name)


def sensitivity(field, path, direct):
    real = field.db
    try:
        field.db = np.where(direct,np.nan,real)
        p = measure(field,path)
        return dict(direct_m=p["no_path"], worst=p["longest"], best=p["known_longest"],
                    sensitive=p["longest"]>2>=p["known_longest"])
    finally:
        field.db = real


def verify(job):
    dest,rec,stem,rows,new_sha,old_sha = job
    name = "radio01/"+stem+".npz"
    args = (dest/"routes",stem,new_sha,rows,dest,"radio01","routes02",rec)
    validated,_ = inspect(args)
    old = load(checked(REF/(stem+".json"),old_sha))
    updated = load(dest/"routes"/(stem+".json"))
    original = Field(OLD/(stem+".npz"),dict(sha256=rec["prior"][name]))
    field = Field(dest/name,dict(sha256=rec["files"][name]))
    with np.load(dest/name) as z:
        check_channel(z)
        direct = z["method"]==6
    records=[]
    assert len(old["tasks"])==len(updated["tasks"])==len(validated)
    for a,b in zip(old["tasks"],updated["tasks"]):
        assert all(a[k]==b[k] for k in ("row","category","floor","reference_m"))
        p,q = np.array(a["route"]),np.array(b["route"])
        assert np.array_equal(p[[0,-1]],q[[0,-1]])
        assert measure(original,p)==a["radio"]
        fixed = measure(field,p)
        assert fixed["no_path"]==b["radio"]["no_path"]==0
        assert fixed["longest"] <= a["radio"]["longest"]+1.e-6
        records.append(dict(stem=stem,row=a["row"],before=a["radio"],fixed=fixed,
                            after=b["radio"],fixed_test=sensitivity(field,p,direct),
                            after_test=sensitivity(field,q,direct)))
    return records


def summary(rows):
    out = dict(n=len(rows))
    original = [v for v in rows if v["before"]["longest"]>2>=v["before"]["known_longest"]]
    out["affected"]=len(original)
    for name in ("before","fixed","after"):
        out[name] = dict(passed=sum(r[name]["longest"]<=2 for r in rows),
                         saved65=sum(r[name]["longest"]<=2 for r in original),
                         lost=sum(r[name]["longest"]>2>=r["before"]["longest"] for r in rows),
                         gained=sum(r["before"]["longest"]>2>=r[name]["longest"] for r in rows),
                         missing=sum(r[name]["no_path"]>0 for r in rows),
                         means={k:float(np.mean([r[name][k] for r in rows]))
                                for k in ("length","severe","longest","no_path")})
        if name!="before":
            tests=[r[name+"_test"] for r in rows]
            out[name].update(through=len([t for t in tests if t["direct_m"]>0]),
                             sensitive=sum(t["sensitive"] for t in tests),
                             lower_pass=sum(t["worst"]<=2 for t in tests),
                             upper_pass=sum(t["best"]<=2 for t in tests))
    out["worse_cost"]=sum(r["after"]["cost"]>r["fixed"]["cost"] for r in rows)
    out["fixed_to_after_loss"]=sum(r["fixed"]["longest"]<=2<r["after"]["longest"] for r in rows)
    return out

def main(root,refine,dest,workers):
    assert __debug__ and ROOT/"runtime/diagnostics" in dest.parents
    cfg=load(root/"settings.json")
    assert cfg["config"]==SETTINGS and not cfg["pilot"]
    assert cfg["script"]==digest(Path(__file__).with_name("wifinav_val_complete.py"))
    extra=load(refine/"manifest.json")
    evidence=load(checked(refine/"protocol.json",extra["protocol"]))
    assert evidence["config"]==REFINE and evidence["input_sha"]==digest(root/"settings.json")
    assert evidence["blocks"]=={p.name:digest(p) for p in (root/"blocks").glob("*.json")}
    _,floors=inventory()
    src,raw_jobs=prepare(BASE,"val",False)
    old=load(checked(REF/"manifest.json",REF_SHA))
    assert set(floors)==set(old["files"])
    dest.mkdir()
    for name in ("radio01","routes02","routes"):
        (dest/name).mkdir()
    for rec in src["scenes"]:
        rec["prior"]=rec["files"]
        s=rec["scene"]
        rec["files"]={}
        for name in (f"radio01/{s}.geometry.json",f"routes02/{s}.routes.json"):
            sha=rec["prior"][name]
            shutil.copyfile(checked(BASE/name,sha),dest/name)
            rec["files"][name]=sha
        for stem,ids in floors.items():
            if stem.split(".")[0]==s:
                merge_floor(root,dest,stem,ids,rec,refine,extra)
    tasks={rec["scene"]+"."+fid:rows for _,rec,fid,rows in raw_jobs}
    assert len(tasks)==75 and sum(map(len,tasks.values()))==1000
    protocol=dict(commit=commit(),routes=CONFIG,settings=cfg,inputs=str(root.relative_to(ROOT)),
                  refinement=dict(path=str(refine.relative_to(ROOT)),config=REFINE,sha=digest(refine/"manifest.json")),
                  tasks=tasks,files={r["scene"]:r["files"] for r in src["scenes"]})
    save(dest/"protocol.json",protocol)
    jobs=[(dest,dest/"routes","radio01","routes02",rec,fid,rows) for _,rec,fid,rows in raw_jobs]
    with ProcessPoolExecutor(workers) as pool:
        pins=dict(pool.map(build,jobs))
        checks=[]
        for _,rec,fid,rows in raw_jobs:
            stem=rec["scene"]+"."+fid
            checks.append((dest,rec,stem,rows,pins[stem],old["files"][stem]))
        result=[r for group in pool.map(verify,checks) for r in group]
    assert len(result)==len({(v["stem"].split(".")[0],v["row"]) for v in result})==1000
    stats=summary(result)
    assert stats["before"]["passed"]==924 and stats["affected"]==65
    save(dest/"comparison.json",dict(stats=stats,rows=result))
    save(dest/"manifest.json",dict(protocol=digest(dest/"protocol.json"),routes=pins,
                                   comparison=digest(dest/"comparison.json")))
    print("Verified",digest(dest/"manifest.json"),stats,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("refine",type=Path)
    parser.add_argument("dest",type=Path)
    parser.add_argument("--workers",type=int,default=24)
    args=parser.parse_args()
    main(args.root.resolve(),args.refine.resolve(),args.dest.resolve(),args.workers)
