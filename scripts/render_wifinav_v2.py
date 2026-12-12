"""Local, offline report for the audited Train 500 pilot. No large binary artifacts in Git."""
from pathlib import Path
import json
import sys


def render(data, target):
    payload = data.read_text(encoding="utf-8")
    bundle = json.loads(payload)
    expanded="parts" in bundle
    if expanded:
        assert bundle["stats"]["tasks"]==10000 and len(bundle["tasks"])==110
        assert len({r["scene"] for r in bundle["tasks"]})==len(bundle["floors"])==110
        assert all(r["partition"]=="train" for r in bundle["tasks"])
    else:
        assert len(bundle["tasks"])==500 and len(bundle["floors"])==46
        assert bundle["stats"]["screening"]=={"selected":500,"no_exact_same_floor_reference":1}
    source = Path(__file__).with_name("wifinav_v2_review.html").read_text(encoding="utf-8")
    if expanded:
        source=source.replace("Train 500","Train 10,000").replace("TRAIN 500","TRAIN 10,000")
        source=source.replace("室内找物与 Wi-Fi 覆盖审阅","训练集审阅 · 每场景一例")
    with target.open("x",encoding="utf-8") as f:
        f.write(source.replace("__REVIEW_JSON__",payload.replace("<",r"\u003c")))


if __name__=="__main__":
    render(Path(sys.argv[1]),Path(sys.argv[2]))
