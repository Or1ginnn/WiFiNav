"""Read-only audit of a frozen AP policy against exact uniform choices on new map pairs."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys

import numpy as np

from wifinav_grid2 import checked, load
from wifinav_position_compare import geometry, pairs, score
from wifinav_swap_follow import PILOT, screen

REVIEW = "37b9deb7aa8f02ce6a7b93178fc188125ed150ee2ee04047524506fcb2194354"
SEEDS = ("wifi-blind-audit-20261219-A", "wifi-blind-audit-20261219-B")
COLS = ("n", "material", "change", "saved_half", "over", "unknown", "same", "local")


def endpoints(line):
    return tuple(sorted((line[0], line[-1])))


def heldout(k, p, mat):
    seen = set()
    for data in screen.reads(k):
        assert np.allclose(p, data["nodes"], atol=1e-6, rtol=0)
        seen.update(endpoints(r["base"]["ids"]) for r in data["rows"])
    for seed in SEEDS:
        panel = []
        for part, _, line in pairs(mat, k, seed):
            pair = endpoints(line)
            if pair not in seen:
                panel.append((part, line))
                seen.add(pair)
        yield panel


def work(args):
    folder, k, sha = args
    root = folder / "screen01"
    pilot = load(checked(root/"fresh/plan.json", PILOT))
    checked(root/"geo/manifest.json", pilot["geo"])
    r = load(checked(folder/"review01"/(k+".json"), sha))
    assert r["key"] == k and r["pilot"] == PILOT
    p, mat, ix, centers = geometry(root, k, "val")
    panels = list(heldout(k, p, mat))
    results = []
    for i, job in enumerate(pilot["jobs"]):
        if job["key"] != k:
            continue
        path = root/"fresh"/str(i)
        meta = load(checked(path/"done.json", r["records"][job["j"]]["receipt"]))
        assert meta["plan"] == PILOT and meta["site"] == job["site"] and job["j"] == len(results)
        with np.load(checked(path/"signals.npz", meta["sha"])) as d:
            assert np.array_equal(d["used"], np.arange(job["n"]))
            db = d["clean"][ix]
            bad = d["mask"][ix] | ~np.isfinite(db)
        values = []
        for panel in panels:
            q = score(p, mat, panel, db, bad, centers)[0]
            values.append([q[c] if c in q else q["kinds"][c] for c in COLS])
        results.append(values)
    assert len(results) == 4
    return k, r["choice"], np.array(results)


def report(data):
    # Count every origin/destination once. Random baselines are expectations, not more trials.
    original = sum(z[0] for _, _, z in data)
    chosen = sum(z[j] for _, j, z in data)
    same = sum(z[1:].mean(axis=0) if j else z[0] for _, j, z in data)
    one = [original + z[i] - z[0] for _, _, z in data for i in range(1, len(z))]
    assert sum(bool(j) for _, j, _ in data) == 1
    return dict(original=original, chosen=chosen, same_floor=same,
                one_move=np.mean(one, axis=0),
                all_move=sum(z[1:].mean(axis=0) for _, _, z in data))


def main(folder):
    review = load(checked(folder/"review01/manifest.json", REVIEW))
    assert review["pilot"] == PILOT and len(review["files"]) == 11
    with ProcessPoolExecutor(6) as pool:
        data = list(pool.map(work, [(folder, k, h) for k, h in sorted(review["files"].items())]))
    print(COLS)
    for k, j, z in data:
        print(k, j, z.sum(axis=1).tolist())
    for name, v in report(data).items():
        print(name, v.round(3).tolist(), v.sum(axis=0).round(3).tolist())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
