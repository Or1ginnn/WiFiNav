"""Summarize matched solver probes separately from fixed-route diagnostic scores."""
from collections import Counter
from pathlib import Path
import sys
import numpy as np
from wifinav_v2_train import load,save,commit,digest
from probe_wifinav_v2_missing import NEW,OLD


def change(original,new):
    x=np.array(original,dtype=float)
    y=np.array(new,dtype=float)
    assert x.shape==y.shape
    recovered=np.isnan(x)&np.isfinite(y)
    valid=np.isfinite(x)&np.isfinite(y)
    return dict(points=len(x),missing=int(np.isnan(y).sum()),recovered=int(recovered.sum()),
        to_packet=int(np.sum(recovered&(y>=-84))),to_safe=int(np.sum(recovered&(y>=-75))),
        lost=int(np.sum(np.isfinite(x)&np.isnan(y))),risk_flip_known=int(np.sum(valid&((x<-75)!=(y<-75)))),
        max_db_change=float(np.max(np.abs(x[valid]-y[valid]))) if valid.any() else None)


def summarize(base):
    result=dict(commit=commit(),mixed=NEW,center=OLD,inputs={})
    assert digest(base/"audit_mix01/manifest.json")==NEW and digest(base/"audit01/manifest.json")==OLD
    scenes=load(base/"inventory.json")["partitions"]["pilot"]
    def read(folder,s):
        p=base/folder/(s+".json")
        result["inputs"][str(p.relative_to(base))]=digest(p)
        data=load(p)
        assert data["scene"]==s
        return data
    records=Counter()
    values={}
    subset={}
    caps={}
    raw=Counter()
    for s in scenes:
        a=read("probe01",s)["layouts"]
        b=read("capacity01",s)["layouts"]["mixed"]
        sizes=read("buffer01",s)["floors"]
        stable=read("stability01",s)["floors"]
        for fid,f in a["mixed"].items():
            records.update(f["histogram"])
            assert f["start"]==b[fid]["start"]==stable[fid]["start"]
            for name,rows in sizes[fid].items():
                caps.setdefault(name,[]).extend(rows)
            for name,entry in stable[fid]["experiments"].items():
                caps.setdefault(name,[]).append(entry["retained"])
                subset.setdefault(name,[]).extend(entry["values"])
            values.setdefault("original",[]).extend(f["original"])
            for k,rows in {**f["experiments"],**b[fid]["experiments"]}.items():
                db=[r["clean_dbm"] for r in rows]
                values.setdefault(k,[]).extend(db)
                subset.setdefault(k,[]).extend(db[:16])
                if k=="base":
                    raw.update("no_valid_paths" if r["raw_valid"]==0 else "valid_but_no_power"
                               for r in rows if r["clean_dbm"] is None)
    assert len(values["base"])==5888
    result["missing_by_direct_hits"]=[sum(v for k,v in records.items() if k.endswith("1") and
        min(int(k.split(",")[0]),4)==i) for i in range(5)]
    result["raw_missing"]=raw
    result["probes"]={k:change(values["base"],x) for k,x in values.items()}
    result["stability"]={k:change(subset["cap400"],subset[k]) for k in ["base","batch16","cap800","depth6_cap400"]}
    result["subset_vs_base"]={k:change(subset["base"],subset[k]) for k in ["batch16","cap400","cap800","depth6_cap400"]}
    result["buffers"]={}
    for k,limit in dict(base=50000,limit4=200000,batch16=50000,cap400=400000,cap800=800000,depth6_cap400=400000).items():
        result["buffers"][k]=dict(count=len(caps[k]),full=caps[k].count(limit),max=max(caps[k]))
    for name in ("probe_routes01","probe_small01"):
        rr=[read(name,s) for s in scenes]
        result[name]={}
        for label in ("mixed","center"):
            t=[v for x in rr for v in x["layouts"][label]["tasks"].values()]
            assert len(t)==500
            f=[v for x in rr for v in x["layouts"][label]["floors"].values()]
            out=result[name][label]=dict(
                before=sum(x["before"]>2 for x in t),after=sum(x["after"]>2 for x in t),
                rescued=sum(x["before"]>2>=x["after"] for x in t),lost=sum(x["after"]>2>=x["before"] for x in t),
                missing_before=sum(x["missing_before"] for x in t),missing_after=sum(x["missing_after"] for x in t),
                **{k:sum(x[k] for x in f) for k in ["cells","solved","below","above_severe"]})
            if name=="probe_small01":
                out["known_over"]=sum(x["known_after"]>2 for x in t)
                original,new=[],[]
                for s in scenes:
                    for p in sorted((base/name/s).glob(label+".*.npz")):
                        with np.load(p) as d:
                            original.extend(d["previous"])
                            new.extend(d["db"])
                out["changes"]=change(original,new)
    return result


if __name__=="__main__":
    base=Path(sys.argv[1])
    save(base/sys.argv[2],summarize(base))
