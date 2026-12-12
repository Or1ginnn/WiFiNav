"""Generate an offline, self-contained v1/v2 comparison with one entry per validation task."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from wifinav_v2_train import load, digest
from wifinav_v2_val import PIN, assign


def render(folder,output):
    a,b,layout,run,stats = [load(folder/(k+".json")) for k in ("legacy","review","layout","rescore","audit")]
    assert stats==b["stats"] and run["manifest"]==stats["manifest_sha"]
    assert a["source"]==layout["source"]==PIN
    assert len(a["tasks"])==len(b["tasks"])==1000
    assert a["floors"].keys()==b["floors"].keys() and len(b["floors"])==75
    first = {(t["scene"],t["source_row"]):i for i,t in enumerate(a["sample"],1)}
    history = {(t["scene"],t["row"]):t for t in run["rows"]}
    assert len(history)==957 and len(first)==20
    totals = Counter()
    counts = Counter()
    shifts = {}
    for k,f in a["floors"].items():
        g = b["floors"][k]
        assert f["texture"]==g.pop("texture") and f["origin"]==g["origin"]
        shifts[k] = math.dist(f["ap"][::2],g["ap"][::2])
    for left,right in zip(a["tasks"],b["tasks"]):
        assert all(left[k]==right[k] for k in ("scene","row","category","floor"))
        for j in (0,-1):
            assert math.dist(left["radio"]["path"][j],right["radio"]["path"][j])<.0001
        counts[right["scene"]+"/"+right["floor"]] += 1
        key=(right["scene"],right["row"])
        right["history"]=history.pop(key,None)
        right["legacy_id"]=first.pop(key,None)
        x,y=left["radio"]["longest"],right["radio"]["longest"]
        totals[("pass" if x<=2 else "over")+"_"+("pass" if y<=2 else "over")]+=1
    assert not first and not history and layout["allocation"]==assign(counts)
    bands=Counter(layout["allocation"][k] for k,n in counts.items() for _ in range(n))
    info=dict(validation=True,original=PIN,updated=run["manifest"],allocation=layout["allocation"],
              groups={k:dict(tasks=n) for k,n in bands.items()},all=dict(counts=totals),shifts=shifts,history=run["summary"],
              inputs={k:digest(folder/(k+".json")) for k in ("legacy","review","layout","rescore","audit")})
    bundle=json.dumps(dict(before=a,after=b,report=info),separators=(",",":"),allow_nan=False)
    template=Path(__file__).with_name("wifinav_v2_pair.html").read_text(encoding="utf8")
    js=Path(__file__).with_name("wifinav_val.js").read_text(encoding="utf8")
    assert template.count("/* VAL_REVIEW */")==1
    template=template.replace("/* VAL_REVIEW */",js).replace("500 条任务 AP 布局对比","验证集 1,000 条 · v1 / v2")
    template=template.replace("TRAIN 500","VALIDATION　/　1,000").replace("AP 布局调整前后对比","验证集审阅　v1 与 v2")
    template=template.replace("新布局","v2 AP 分区").replace("布局与路线","版本与路线").replace("新位置 · 最长","v2 AP · 最长")
    with output.open("x",encoding="utf8") as file:
        file.write(template.replace("__DATA__",bundle.replace("<",r"\u003c")))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    render(args.folder,args.output)
