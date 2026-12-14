"""Verified, compact, offline AP review. Export on the server and render locally."""
import base64
import json
from pathlib import Path
import sys
import numpy as np
from wifinav_ap160 import WIRE,source,plan,checked,load,digest
from wifinav_ap160_routes import assemble


def points(p):
    return np.array(p)[:,[0,2]].round(5).tolist()


def pack(a,dtype):
    return base64.b64encode(np.array(a,dtype=dtype).tobytes()).decode("ascii")


def export(root,out):
    manifest=load(out/"manifest.json")
    protocol=load(checked(out/"protocol.json",manifest["protocol"]))
    radio=load(checked(root/"radio.json",protocol["radio"]))
    checked(root/"schedule.json",radio["schedule"])
    p=plan(root)
    summary=load(checked(out/"summary.json",manifest["summary"]))
    assert summary==assemble(out,p,manifest["files"])
    floors=[]
    for f,table in zip(p["floors"],summary["floors"]):
        stem,s,fid=f["stem"],f["scene"],f["fid"]
        assert stem==table["stem"]
        tex=load(source(f["rec"],f"{WIRE}/{stem}.texture.json"))
        g=load(source(f["rec"],f"{WIRE}/{s}.geometry.json"))
        center=g["floors"][fid]["map"]["first_center_xz"]
        aps=[]
        for j,ap in enumerate(f["anchors"]):
            key=f"{stem}.{j+1:02d}"
            d=out/key
            v=load(checked(d/"result.json",manifest["files"][key]))
            r=load(checked(d/"new"/(stem+".json"),v["sha"]))
            name="channel/"+stem+".npz"
            with np.load(checked(d/name,v["files"][name])) as z:
                xyz=z["xyz"]
                if j==0:
                    ref=xyz
                    uv=(ref[:,[0,2]]-center)/.1
                    cells=np.rint(uv).astype(int)
                    assert np.max(abs(cells-uv))<1e-4 and np.min(cells)>=0
                    w,h=(cells.max(axis=0)+1).tolist()
                    ids=cells[:,1]*w+cells[:,0]
                    assert len(np.unique(ids))==len(ids)
                assert np.array_equal(xyz,ref)
                power=pack(z["clean"],"<f4")
                method=pack(z["method"],"u1")
            if j==0:
                name=f"graph/{s}.routes.json"
                geo=load(checked(d/name,v["files"][name]))["tasks"]
                tasks=[dict(row=t["row"],category=t["category"],geo=points(geo[str(t["row"])]["local"]))
                       for t in v["rows"]]
            traces=[]
            for item,entry,task in zip(v["rows"],r["tasks"],tasks):
                assert entry["row"]==item["row"]==task["row"] and item["radio"]==entry["radio"]
                def measures(label):
                    return {k:item[label][k] for k in ["longest","length","severe"]}
                traces.append(dict(path=points(entry["route"]),geo=measures("geo"),radio=measures("radio"),
                                   **{k:item[k] for k in ("kind","robust","geobest","radioworst","gdirect","rdirect")}))
            assert len(traces)==len(f["rows"])
            aps.append(dict(ap=ap,power=power,method=method,traces=traces,**table["stats"][j]))
        floors.append(dict(stem=stem,band=f["band"],y=g["floors"][fid]["y"],texture=tex,center=center,
                           cells=pack(ids,"<u4"),size=[w,h],aps=aps,tasks=tasks,
                           selected=table["selected"],loo=table["loo"]))
    return dict(floors=floors,stats=summary["stats"],changes=summary["changes"],modes=summary["modes"],
                manifest=digest(out/"manifest.json"),schedule=radio["schedule"],protocol=protocol)


def render(data,path):
    assert len(data["floors"])==10 and sum(len(f["tasks"]) for f in data["floors"])==184
    assert all(len(f["aps"])==16 for f in data["floors"])
    page=Path(__file__).with_suffix(".html").read_text()
    assert page.count("__PAYLOAD__")==1
    with path.open("x",encoding="utf8") as stream:
        stream.write(page.replace("__PAYLOAD__",json.dumps(data,ensure_ascii=False,allow_nan=False,
                                                           separators=(",",":")).replace("<",r"\u003c")))


if __name__=="__main__":
    if sys.argv[1]=="export":
        print(json.dumps(export(Path(sys.argv[2]),Path(sys.argv[3])),separators=(",",":"),allow_nan=False))
    elif sys.argv[1]=="render":
        render(json.load(sys.stdin),Path(sys.argv[2]))
    else:
        raise ValueError("Expected export or render")
