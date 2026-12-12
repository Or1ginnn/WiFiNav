"""Check three paired reviews, rescore the frozen original route and count recovered cells."""
from pathlib import Path
import argparse
from collections import Counter
from itertools import combinations
import numpy as np

from wifinav_v2_train import load, digest, save, commit
from wifinav_v2_routes import Field, profile, STEPS
from wifinav_v2_layout import BANDS, assign
from compare_wifinav_v2 import changes, key
from probe_wifinav_v2_missing import NEW


def transitions(a,b):
    assert len(a)==len(b)
    found = np.isnan(a) & np.isfinite(b)
    return Counter(found=int(found.sum()),lost=int((np.isnan(b)&np.isfinite(a)).sum()),
                   found_received=int((found & (b>=-84)).sum()),found_ok75=int((found & (b>=-75)).sum()),
                   found_ok67=int((found & (b>=-67)).sum()),
                   cross75=int(((a>=-75)!=(b>=-75)).sum()),cross84=int(((a>=-84)!=(b>=-84)).sum()))


def verify_pair(a,b):
    assert len(a["tasks"])==len(b["tasks"])==500
    for left,right in zip(a["tasks"],b["tasks"]):
        for k in ("scene","floor","category","row","episode","views","spl"):
            assert left[k]==right[k]
        for k in ("path","length","counts"):
            assert left["geo"][k]==right["geo"][k]
        for j in (0,-1):
            assert left["radio"]["path"][j]==right["radio"]["path"][j]
    assert set(a["floors"])==set(b["floors"])
    for k,f in a["floors"].items():
        for field in ("ap","y","cells","shape","texture","origin","step"):
            assert f[field]==b["floors"][k][field]


def compare(base,tag,target):
    if not __debug__:
        raise RuntimeError("Assertions required")
    audits = [base/"audit_mix01"]+[base/f"audit_fix{d}_{tag}" for d in (3,6)]
    assert digest(audits[0]/"manifest.json")==NEW
    manifests = [load(p/"manifest.json") for p in audits]
    reviews = [load(p/"review.json") for p in audits]
    ids = [digest(p/"manifest.json") for p in audits]
    probe = base/f"rebuild_{tag}/probe.json"
    checks = load(probe)
    assert checks["source"]==NEW and len(checks["results"])==46
    tests = [c for *_,rs in checks["results"] for r in rs.values() for c in r["checks"].values()]
    assert len(tests)==368 and all(not any(c["changes"]) and c["max_db"]<.01 for c in tests)
    layout = load(base/"radio_mix01/layout.json")
    counts = Counter(map(key,reviews[0]["tasks"]))
    assert assign(counts)==layout["allocation"]
    totals, fixed = [], []
    transitions_by_floor = {}
    for i,(m,r) in enumerate(zip(manifests,reviews)):
        assert r["stats"]["manifest_sha"]==ids[i] and len(m["scenes"])==25
        verify_pair(reviews[0],r)
        for k in ("inventory_sha","geometry_commit","max_actions","stop_radius","steps","unknown","severe","weak","longest_limit_m"):
            assert m[k]==manifests[0][k]
        totals.append(dict(max_candidates=0,splits=0,batches=0))
        fixed.append(Counter())
    for triple in zip(*(m["scenes"] for m in manifests)):
        scene = triple[0]["scene"]
        radios, wires = [], []
        for i,rec in enumerate(triple):
            assert rec["scene"]==scene and rec["config"]==triple[0]["config"]
            for path,h in rec["files"].items():
                assert digest(base/path)==h
            root = base/manifests[i]["radio_dir"]
            radio = load(root/f"{scene}.radio.json")
            assert radio["interaction_limit"]==(3,3,6)[i]
            if i:
                assert radio["commit"]==checks["commit"]
                assert radio["repair"]["probe"]==digest(probe)
                assert radio["geometry_sha"]==wires[0]["geometry_sha"]
                assert radio["layout_sha"]==wires[0]["layout_sha"]
            radios.append(root)
            wires.append(radio)
        source = load(base/manifests[0]["routes_dir"]/f"{scene}.routes.json")
        for fid in wires[0]["floors"]:
            fields = []
            for i,(root,w) in enumerate(zip(radios,wires)):
                meta = w["floors"][fid]
                field = Field(root/f"{scene}.{fid}.npz",meta)
                if i:
                    assert np.array_equal(field.tree.data,fields[0].tree.data)
                    sizes = [h[2] for h in meta["history"]]
                    totals[i]["max_candidates"] = max(totals[i]["max_candidates"],max(sizes))
                    totals[i]["splits"] += sum(x>=400000 for x in sizes)
                    totals[i]["batches"] += len(sizes)
                fields.append(field)
            transitions_by_floor[scene+"/"+fid] = {str(i)+str(j):transitions(fields[i].db,fields[j].db)
                                                     for i,j in combinations(range(3),2)}
            for t in reviews[0]["tasks"]:
                if t["scene"]!=scene or t["floor"]!=fid:
                    continue
                orig = source["tasks"][str(t["row"])]
                nodes = np.array(source["floors"][fid]["points"]+orig["local"])[orig["solutions"][0]["path"]]
                for i,field in enumerate(fields):
                    p = profile(field,nodes,STEPS[0])
                    if i==0:
                        assert p==orig["solutions"][0]["radio"]
                    fixed[i].update(dict(tasks=1,over2=int(p["longest"]>2),severe=p["severe"],
                                         missing=p["no_path"],length=p["length"]))
    assert len(transitions_by_floor)==46 and all(v["tasks"]==500 for v in fixed)
    pairs = {}
    for i,j in combinations(range(3),2):
        k = str(i)+str(j)
        rows = list(zip(reviews[i]["tasks"],reviews[j]["tasks"]))
        cell = Counter()
        for tr in transitions_by_floor.values():
            cell.update(tr[k])
        assert cell["found"]-cell["lost"]==reviews[i]["stats"]["channels"]["no_path"]-reviews[j]["stats"]["channels"]["no_path"]
        pairs[k] = dict(all=changes(rows),cells=cell,groups={
            band:changes([p for p in rows if layout["allocation"][key(p[0])]==band]) for band in BANDS})
    save(target,dict(commit=commit(),versions=ids,review_sha=[digest(p/"review.json") for p in audits],
                     solver_commit=checks["commit"],probe=digest(probe),maximum_db=max(t["max_db"] for t in tests),
                     allocation=layout["allocation"],floors=Counter(layout["allocation"].values()),
                     solver=totals,fixed=fixed,by_floor=transitions_by_floor,pairs=pairs))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("tag")
    p.add_argument("output")
    a = p.parse_args()
    compare(a.base,a.tag,a.base/a.output)
