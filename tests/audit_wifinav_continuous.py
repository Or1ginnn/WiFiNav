"""Verify frozen inputs, paired route scores and sensitivity to brief recoveries."""
import argparse
from pathlib import Path

import numpy as np

from check_wifinav_cell_boundaries import cells, metrics
from wifinav_continuous_audit import BASE, PARENT, PIN, checked, load, measure, summarize
from wifinav_v2_routes import Field

ORIGINAL = "2b7cf3b36ca59d2bd7dfa46c525409432acc39e3e3aaeebdec3d79827b5b1df3"


def read(folder,pin):
    manifest = load(checked(folder/"manifest.json",pin))
    config = load(checked(folder/"config.json",manifest["config"]))
    report = load(checked(folder/"summary.json",manifest["summary"]))
    return config,report,{key:load(checked(folder/(key+".json"),sha))
                          for key,sha in manifest["files"].items()}


def gaps(field, route, score):
    pieces = cells(route,[(i,i+1) for i in range(len(route)-1)],field.tree,field.db)
    runs = []
    for values in pieces.values():
        for db,d in values:
            if d<=0:
                continue
            if runs and runs[-1][0]==(db>=-75):
                runs[-1][1]+=d
            else:
                runs.append([db>=-75,d])
    def peak(gap):
        return metrics([(0 if good and (d>=gap or j in (0,len(runs)-1)) else -80,d)
                        for j,(good,d) in enumerate(runs)])[-1]
    assert abs(peak(0)-score["longest"])<1e-8
    return [gap for gap in (0.01,0.05,0.10) if score["longest"]<=2<peak(gap)]


def audit(folder, pin):
    assert __debug__
    config,result,patch = read(folder,pin)
    guard,guard_report,guarded = read(PARENT/"guard02",
        "c74bc6930110401107e96cf818f673f35ee360d0c6f3fcdb71fed9ae13031c64")
    assert guard["recovery"]==.05 and guard["repair"]==config["repair"] and guard["input"]==PIN
    oldconfig,prior,before = read(PARENT/"base01",ORIGINAL)
    assert config["solver"]==oldconfig["solver"] and config["input"]==oldconfig["input"]==PIN
    overlay = PARENT/"refine01"
    _,radio,updates = read(overlay,config["repair"])
    assert list(patch)==list(before) and len(patch)==10
    src = load(checked(BASE/"manifest.json",PIN))
    flips = {k:{g:[] for g in (.01,.05,.10)} for k in ("geo","old","new")}
    changed,labels,sites = [],[],0
    rows, guarded_rows = [], []
    guard_changes = 0
    for key,meta in updates.items():
        checked(overlay/(key+".jsonl"),meta["raw"])
        base = BASE/key
        scene,level,_ = key.split(".")
        rec = load(checked(base/"result.json",src["files"][key]))
        gname = "graph/"+scene+".routes.json"
        tasks = load(checked(base/gname,rec["files"][gname]))["tasks"]
        ref = load(checked(base/"new"/(scene+"."+level+".json"),rec["sha"]))
        name = "channel/"+scene+"."+level+".npz"
        field = Field(base/name,dict(sha256=rec["files"][name]))
        with np.load(checked(overlay/(key+".npz"),meta["sha"])) as z:
            ix = z["indices"]
            assert np.array_equal(field.tree.data[ix],z["xyz"][:,[0,2]])
            assert np.isfinite(z["clean"]).all()
            field.db[ix] = z["clean"]
            sites += len(ix)
        triples = (patch[key]["rows"],before[key]["rows"],ref["tasks"],guarded[key]["rows"])
        assert len(set(map(len,triples)))==1
        for r,b,old,h in zip(*triples):
            rows.append(r)
            guarded_rows.append(h)
            guard_changes += h["path"]!=r["path"]
            assert h["row"]==r["row"] and h["old"]==r["old"] and h["geo"]==r["geo"]
            i = len(rows)
            assert r["row"]==b["row"]==old["row"]
            if b["path"]!=r["path"]:
                changed.append(i)
            if any((r[k]["longest"]>2)!=(b[k]["longest"]>2) for k in flips):
                labels.append(i)
            geo = np.asarray(tasks[str(r["row"])]["local"])
            route = np.asarray(h["route"])
            assert np.array_equal(route[[0,-1]],geo[[0,-1]])
            assert measure(field,route)==h["new"] and .05 not in gaps(field,route,h["new"])
            assert (h["lo"] is None)==(h["peaks"][2]<=2)
            for k,p in zip(flips,(geo,np.asarray(old["route"]),np.asarray(r["route"]))):
                assert np.array_equal(p[[0,-1]],geo[[0,-1]]) and measure(field,p)==r[k]
                for gap in gaps(field,p,r[k]):
                    flips[k][gap].append(i)
    assert sites==radio["total"]==117 and len(rows)==184 and result==summarize(rows)
    over = [sum(r["peaks"][j]>2 for r in guarded_rows) for j in range(3)]
    assert guard_report==dict(summarize(guarded_rows),guarded_over=over)
    print("guard changes",guard_changes,"over",over,"rejected",sum(len(h["rejected"]) for h in guarded_rows))
    assert prior==summarize([r for v in before.values() for r in v["rows"]])
    print("signal threshold changes",sum(v["changed"] for v in patch.values()),
          "route changes",changed,"label changes",labels)
    print("interior recovery sensitivity", {k:{g:len(ids) for g,ids in v.items()} for k,v in flips.items()})
    print("5 cm new",flips["new"][.05])
    print("5 cm rescue remains",sum(r["geo"]["longest"]>2>=r["new"]["longest"]
          and i not in flips["new"][.05] for i,r in enumerate(rows,1)))
    print("fallback",[(i,round(r["new"]["longest"],5)) for i,r in enumerate(rows,1) if r["lo"]])
    print("task 140",[(k,rows[139][k]["length"],rows[139][k]["longest"]) for k in flips])
    print("rejected",sum(len(r["rejected"]) for r in rows))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("pin")
    args = parser.parse_args()
    audit(args.folder,args.pin)
