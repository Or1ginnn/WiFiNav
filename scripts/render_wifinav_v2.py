"""Local, offline report for the audited Train 500 pilot. No large binary artifacts in Git."""
from pathlib import Path
import json
import sys


def render(data, target):
    payload = data.read_text(encoding="utf-8")
    bundle = json.loads(payload)
    assert len(bundle["tasks"])==500 and len(bundle["floors"])==46
    assert bundle["stats"]["screening"]=={"selected":500,"no_exact_same_floor_reference":1}
    source = Path(__file__).with_name("wifinav_v2_review.html").read_text(encoding="utf-8")
    with target.open("x",encoding="utf-8") as f:
        f.write(source.replace("__REVIEW_JSON__",payload.replace("<",r"\u003c")))


if __name__=="__main__":
    render(Path(sys.argv[1]),Path(sys.argv[2]))
