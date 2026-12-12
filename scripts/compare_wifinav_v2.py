"""Check the original and relocated Train 500 datasets as paired experiments."""
import argparse
import base64
from collections import Counter
import math
from pathlib import Path
import statistics

from wifinav_v2_layout import assign, BANDS, OLD, SEED
from wifinav_v2_train import digest, load, save, commit


def key(t):
    return t["scene"]+"/"+t["floor"]


def changes(pairs):
    def summarize(side):
        rows = [p[side] for p in pairs]
        radio = [r["radio"] for r in rows]
        return dict(geo_over2=sum(r["geo"]["longest"]>2 for r in rows),
                    radio_over2=sum(r["longest"]>2 for r in radio),
                    uncertain=sum(r["longest"]>2>=r["known_longest"] for r in radio),
                    rescued=sum(r["geo"]["longest"]>2>=r["radio"]["longest"] for r in rows),
                    gain=sum(r["severe_gain"] for r in rows),
                    length=sum(r["length"] for r in radio),
                    severe=sum(r["severe"] for r in radio),
                    missing=sum(r["no_path"] for r in radio))
    cross=Counter()
    for old,new in pairs:
        a,b=old["radio"],new["radio"]
        cross[("pass" if a["longest"]<=2 else "over")+"_"+("pass" if b["longest"]<=2 else "over")] += 1
        if a["longest"]<=2<b["known_longest"]:
            cross["known_lost"]+=1
        if b["longest"]<=2<a["known_longest"]:
            cross["known_rescued"]+=1
    return dict(tasks=len(pairs),old=summarize(0),new=summarize(1),counts=cross)


def pair(before,after,layout):
    assert before["stats"]["manifest_sha"]==OLD==layout["original"]
    assert before["floors"].keys()==after["floors"].keys()
    counts=Counter(map(key,before["tasks"]))
    assert counts==layout["counts"] and assign(counts)==layout["allocation"]
    assert layout["seed"]==SEED
    shifts={}
    for k,f in before["floors"].items():
        g=after["floors"][k]
        s,fid=k.split("/")
        check=layout["checks"][s][fid]
        assert check["previous_xyz"]==f["ap"] and check["band"]==layout["allocation"][k]
        rank=check["legal_rank"]-1
        size,extra=divmod(check["matched"],3)
        i=BANDS.index(check["band"])
        start=i*size+min(i,extra)
        assert start<=rank<start+size+(i<extra)
        for field in ("texture","origin","step","shape","cells","y"):
            assert f[field]==g[field]
        assert all(bool(x)==bool(y) for x,y in zip(base64.b64decode(f["heat"]),base64.b64decode(g["heat"])))
        shifts[k]=math.dist(f["ap"][::2],g["ap"][::2])
        assert shifts[k]>0
    assert len(before["tasks"])==len(after["tasks"])==500
    pairs=list(zip(before["tasks"],after["tasks"]))
    for a,b in pairs:
        for field in ("scene","floor","category","row","episode","views","spl"):
            assert a[field]==b[field]
        for field in ("path","length","counts"):
            assert a["geo"][field]==b["geo"][field]
        for idx in (0,-1):
            assert a["radio"]["path"][idx]==b["radio"]["path"][idx]
    result=dict(original=OLD,updated=after["stats"]["manifest_sha"],allocation=layout["allocation"],
                floors=Counter(layout["allocation"].values()),shifts=shifts,
                median_shift=statistics.median(shifts.values()),all=changes(pairs),groups={})
    for band in BANDS:
        result["groups"][band]=changes([p for p in pairs if layout["allocation"][key(p[0])]==band])
    return result


def verify(base, updated, out):
    old=base/"audit01"
    previous=load(old/"manifest.json")
    new=load(updated/"manifest.json")
    for field in ("inventory_sha","geometry_commit","max_actions","stop_radius","steps","unknown","severe","weak","longest_limit_m"):
        assert previous[field]==new[field]
    assert digest(old/"manifest.json")==OLD
    folder=base/new["radio_dir"]
    layout=load(folder/"layout.json")
    for a,b in zip(previous["scenes"],new["scenes"]):
        s=a["scene"]
        assert s==b["scene"] and a["config"]==b["config"]
        records=[]
        for record,manifest in [(a,previous),(b,new)]:
            files=record["files"]
            for path,h in files.items():
                assert digest(base/path)==h
            radio=base/manifest["radio_dir"]
            g=load(radio/f"{s}.geometry.json")
            w=load(radio/f"{s}.radio.json")
            records.append((g,w))
        (g1,w1),(g2,w2)=records
        for field in ("tasks","scope_audit","settings","source_sha256","config","navmesh"):
            assert g1[field]==g2[field]
        assert g2["ap_floor_validation"]==layout["checks"][s]
        assert w2["layout_sha"]==digest(folder/"layout.json")
        for field in ("frequency_hz","interaction_limit","tx_dbm","gate","pool_sha"):
            assert w1[field]==w2[field]
    result=pair(load(old/"review.json"),load(updated/"review.json"),layout)
    assert result["updated"]==digest(updated/"manifest.json")
    result.update(commit=commit(),layout_sha=digest(folder/"layout.json"),
                  old_review_sha=digest(old/"review.json"),new_review_sha=digest(updated/"review.json"))
    save(out,result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("updated")
    p.add_argument("out")
    args=p.parse_args()
    verify(args.base,args.base/args.updated,args.base/args.out)
