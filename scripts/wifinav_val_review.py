"""Local review of the original and recomputed validation fields and paths."""
import base64
from collections import Counter
import json
from pathlib import Path
import sys
import numpy as np

from wifinav_val_complete import BASE, REF, REF_SHA, SETTINGS, ROOT, checked, load, digest


def xz(points):
    return np.asarray(points)[:,[0,2]].round(5).tolist()


def export(dest):
    manifest = load(dest/"manifest.json")
    data = load(checked(dest/"comparison.json",manifest["comparison"]))
    protocol = load(checked(dest/"protocol.json",manifest["protocol"]))
    assert protocol["settings"]["config"] == SETTINGS
    ref = load(checked(REF/"manifest.json",REF_SHA))
    details = {(r["stem"],r["row"]):r for r in data["rows"]}
    order = load(BASE/"audit01/review.json")
    assert order["stats"]["manifest_sha"] == SETTINGS["source"]
    summaries = Counter()
    floors, paths = {}, {}
    originals = load(checked(BASE/"audit01/manifest.json",SETTINGS["source"]))
    for stem,sha in manifest["routes"].items():
        s,f = stem.split(".")
        files = protocol["files"][s]
        def src(name):
            return checked(dest/name,files[name])
        before = load(checked(REF/(stem+".json"),ref["files"][stem]))
        updated = load(checked(dest/"routes"/(stem+".json"),sha))
        g = load(src(f"radio01/{s}.geometry.json"))
        spec = g["floors"][f]
        m = spec["map"]
        texture = load(BASE/f"radio01/{stem}.texture.json")
        rec = next(r for r in originals["scenes"] if r["scene"]==s)
        checked(BASE/f"radio01/{stem}.texture.json",rec["files"][f"radio01/{stem}.texture.json"])
        geom = {r["source_row"]:r for r in g["tasks"]}
        with np.load(src(f"radio01/{stem}.npz")) as a:
            cell = np.rint((a["xyz"][:,[0,2]]-m["first_center_xz"])/.1).astype(int)
            assert (cell>=0).all() and len(np.unique(cell,axis=0))==len(cell)
            w,h = cell.max(axis=0)+1
            values = np.zeros((h,w),dtype="<f4")
            modes = np.zeros((h,w),dtype="u1")
            x,z = cell.T
            values[z,x] = a["clean"]
            modes[z,x] = a["method"]+1
            summaries.update(map(int,a["method"]))
            floors[stem] = dict(texture=texture,center=m["first_center_xz"],ap=spec["candidates"][0]["xyz"],
                                size=values.shape,methods=base64.b64encode(modes).decode(),
                                power=base64.b64encode(values).decode())
        for old,new in zip(before["tasks"],updated["tasks"]):
            row = old["row"]
            assert old["row"]==new["row"] and details[stem,row]["after"]==new["radio"]
            paths[stem,row]=dict(original=xz(old["route"]),current=xz(new["route"]),
                                 geo=xz(geom[row]["native"]))
    tasks=[]
    for t in order["tasks"]:
        key = t["scene"]+"."+t["floor"],t["row"]
        tasks.append(dict(category=t["category"],**details.pop(key),**paths.pop(key)))
    assert not details and not paths and len(tasks)==1000
    return dict(tasks=tasks,floors=floors,counts=[summaries[i] for i in range(7)],stats=data["stats"],
                sha=digest(dest/"manifest.json"))


def add_stress(raw,folder):
    test=load(folder/"stress.json")
    meta=load(checked(folder/"files.json",test["files"]))
    schedule=load(checked(folder/"schedule.json",meta["schedule"]))
    assert schedule["source"]["manifest"]==raw["sha"]
    assert schedule["config"]["samples"]==1000000
    raw["stress"]=test["stats"]
    raw["stress_sha"]=digest(folder/"stress.json")
    rows={(stem,row,label):(value,rec) for stem,row,label,value,rec in test["results"]}
    assert len(rows)==len(test["results"])==2000
    for t in raw["tasks"]:
        for label in ("fixed","after"):
            v,d=rows.pop((t["stem"],t["row"],label))
            assert v["length"]==t[label]["length"] and v["no_path"]==0
            t[label+"_stress"]=dict(longest=v["longest"],**d)
    for label in ("fixed","after"):
        assert sum(t[label+"_stress"]["sensitive"] for t in raw["tasks"])==test["stats"][label+"_sensitive"]
        assert sum(t[label+"_stress"]["longest"]<=2 for t in raw["tasks"])==test["stats"][label+"_pass"]


def render(stream, target, stress=None):
    raw=json.load(stream)
    assert len(raw["tasks"])==1000 and len(raw["floors"])==75 and sum(raw["counts"])==301576
    if stress:
        add_stress(raw,stress)
    page=Path(__file__).with_suffix(".html").read_text()
    shared=Path(__file__).with_name("wifinav_v2_review.html").read_text()
    style=shared[shared.index("<style>"):shared.index("</style>")+8]
    page=page.replace("__STYLE__",style).replace("__PAYLOAD__",json.dumps(raw,separators=(",",":")).replace("<",r"\u003c"))
    with target.open("x",encoding="utf8") as file:
        file.write(page)


if __name__=="__main__":
    if sys.argv[1]=="export":
        print(json.dumps(export(Path(sys.argv[2])),allow_nan=False,separators=(",",":")))
    elif sys.argv[1]=="render":
        render(sys.stdin,Path(sys.argv[2]),Path(sys.argv[3]) if len(sys.argv)>3 else None)
    else:
        raise ValueError("Use export or render")
