"""Render two immutable reviews locally, sharing floor textures."""
import json
from pathlib import Path
import sys

from wifinav_v2_train import load, digest


def render(old,new,summary,target):
    report=load(summary)
    if digest(old)!=report["old_review_sha"] or digest(new)!=report["new_review_sha"]:
        raise ValueError("Mismatched review files")
    before,after=load(old),load(new)
    for k,f in after["floors"].items():
        if f.pop("texture")!=before["floors"][k]["texture"]:
            raise ValueError("Floor texture changed")
    payload=json.dumps(dict(before=before,after=after,report=report),separators=(",",":"),allow_nan=False)
    template=Path(__file__).with_name("wifinav_v2_pair.html").read_text(encoding="utf8")
    with target.open("x",encoding="utf8") as file:
        file.write(template.replace("__DATA__",payload.replace("<",r"\u003c")))


def render_repair(reviews, summary, target):
    """Embed three verified field variants. The HTML never needs the raw CSI files."""
    report = load(summary)
    if len(reviews)!=3 or [digest(p) for p in reviews]!=report["review_sha"]:
        raise ValueError("Mismatched propagation reviews")
    batches = [load(p) for p in reviews]
    if [b["stats"]["manifest_sha"] for b in batches]!=report["versions"]:
        raise ValueError("Manifest mismatch")
    for b in batches[1:]:
        for k,f in b["floors"].items():
            if f.pop("texture")!=batches[0]["floors"][k]["texture"]:
                raise ValueError("Floor texture changed")
    payload = json.dumps(dict(batches=batches,report=report),separators=(",",":"),allow_nan=False)
    template = Path(__file__).with_name("wifinav_v2_pair.html").read_text(encoding="utf8")
    template = template.replace("500 条任务 AP 布局对比","500 条任务 · 无线仿真复核").replace(
        "AP 布局调整前后对比","无线仿真修复对照").replace("新布局","AP 分区").replace(
        "新位置 · 最长","AP 分区 · 最长").replace("布局与路线","版本与路线").replace(
        "新版","右图").replace("新旧无线参考路长","无线参考路长差").replace("调整后从","右图从")
    with target.open("x",encoding="utf8") as file:
        file.write(template.replace("__DATA__",payload.replace("<",r"\u003c")))


if __name__=="__main__":
    if sys.argv[1:2]==["--repair"] and len(sys.argv)==7:
        render_repair(list(map(Path,sys.argv[2:5])),Path(sys.argv[5]),Path(sys.argv[6]))
    else:
        render(*map(Path,sys.argv[1:]))
