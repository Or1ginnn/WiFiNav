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


if __name__=="__main__":
    render(*map(Path,sys.argv[1:]))
