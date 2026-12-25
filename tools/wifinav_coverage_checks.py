"""Check held-out office profiles and the cost of reusing a fixed link geometry."""
import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np

from wifinav_campus_holdout import SCREENS


def profiles(grid):
    """Maximal complete rows/columns, excluding approximate partitions and gaps."""
    xy = grid[:, :2].astype(int)
    np.testing.assert_array_equal(xy, grid[:, :2])
    keep = np.ones(len(xy), bool)
    for k, a, lo, hi, _ in SCREENS:
        keep &= ~((xy[:, k]*3 == round(10*a)) & (xy[:, 1-k]*3 >= round(10*lo))
                  & (xy[:, 1-k]*3 <= round(10*hi)))
    for k in (0, 1):
        for fixed in np.unique(xy[:, 1-k]):
            ids = np.flatnonzero(keep & (xy[:, 1-k] == fixed))
            ids = ids[np.argsort(xy[ids, k])]
            coords = xy[ids, k]*3  # decimetres
            split = np.diff(coords) != 3
            for axis, a, lo, hi, _ in SCREENS:
                if axis == k and round(10*lo) <= fixed*3 <= round(10*hi):
                    split |= (coords[:-1] < round(10*a)) & (coords[1:] > round(10*a))
            for ix in np.split(ids, np.flatnonzero(split)+1):
                if len(ix) >= 8:
                    yield grid[ix]


def longest(values):
    """Conservative span in grid steps between consecutive sub-threshold centres."""
    weak = np.asarray(values) < -75.
    changes = np.flatnonzero(np.diff(np.r_[False, weak, False].astype(int)))
    return max(0, int((changes[1::2]-changes[::2]).max(initial=0))-1)


def confusion(actual, pred):
    return dict(n=len(actual), positive=int(actual.sum()),
                hit=int((actual & pred).sum()), false_alarm=int((~actual & pred).sum()),
                missed=int((actual & ~pred).sum()))


def point_summary(rows, col):
    y, p = rows[:, 2], rows[:, col]
    d = abs(p-y)
    return dict(mae=float(d.mean()), p95=float(np.percentile(d, 95)),
                within5=int((d<=5).sum()), within10=int((d<=10).sum()),
                weak=confusion(y < -75, p < -75))


def check_office(folder):
    path = folder/"campus-view.json"
    views = json.loads(path.read_text())
    grids = [np.array(g) for g in views["grids"]]
    rows = np.concatenate(grids)
    blind = rows[rows[:, 6] == 0]
    assert len(grids) == 10 and len(rows) == 8761 and len(blind) == 6509
    # Inputs were rounded to four decimals. Verify no threshold ties were introduced.
    for data, col in [(rows, 3), (blind, 5)]:
        assert np.min(abs(data[:, col]+75)) > .00005
        assert np.min(abs(abs(data[:, col]-data[:, 2])-5)) > .00005
        assert np.min(abs(abs(data[:, col]-data[:, 2])-10)) > .00005
    lines = [a for g in grids for a in profiles(g)]
    unseen = [a for a in lines if not a[:, 6].any()]
    def compare(group, col):
        spans = np.array([[longest(line[:, i]) for i in [2, col]] for line in group])
        return dict(confusion(spans[:, 0] >= 7, spans[:, 1] >= 7),
                    max_measured_span_m=round(float(spans[:, 0].max())*.30, 2))
    points = dict(all=point_summary(rows, 3), matched=point_summary(blind, 3),
                  calibrated=point_summary(blind, 5))
    full = json.loads((folder/"campus.json").read_text())["uncertainty"]
    for key, source in zip(("all","matched","calibrated"), ("no_target","restricted","with_target")):
        result, ref = points[key], full[source]
        assert abs(result["mae"]-ref["mae"])<.000051
        a, b = result["weak"], ref["median"]
        assert (a["hit"], a["false_alarm"], a["missed"]) == (b["tp"], b["fp"], b["fn"])
    return dict(input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                points=points, per_ap=[point_summary(g,3) for g in grids],
                lines=dict(all=compare(lines, 3), matched=compare(unseen, 3),
                           calibrated=compare(unseen, 5)))


def check_time(folder):
    from wifinav_coverage import slab
    # Timed replay after loading geometry once. Change wall loss, not the AP/mesh.
    with np.load(folder/"screens-0-192.npz") as z:
        freq = int(z["carrier_hz"])
        counts = z["counts"][1:]
        d = np.linalg.norm(z["tx"]-z["rx"],axis=1)
    with np.load(folder/"coverage.npz") as z:
        target = [z[k] for k in ("thin","estimate","thick")]
    free = 15 - 20*np.log10(4*np.pi*d*freq/299792458.)
    features = counts.mean(axis=0)
    times = []
    for trial in range(11):
        start = time.perf_counter()
        for i in range(99):
            rss = free - features @ slab(freq, (.10, .12, .15)[i%3])
            weak = np.count_nonzero(rss < -75.)
            if trial == 0:
                np.testing.assert_allclose(rss,target[i%3],rtol=0,atol=1.e-9)
                assert weak == np.count_nonzero(target[i%3] < -75.)
        if trial:
            times.append((time.perf_counter()-start)*1000/99)
    logs = [row.split() for f in (folder.parent/"floor").glob("w*.log")
            for row in f.read_text().splitlines()]
    assert sum(int(r[1]) for r in logs) == len(d) == 29262
    assert len(logs)==len({r[0] for r in logs})==183
    assert sorted(int(r[0]) for r in logs)==list(range(0,len(d),160))
    screen = (folder/"s0-192.log").read_text().splitlines()[-1].split()
    assert screen[:3]==["complete",str(len(d)),"192"]
    return dict(points=len(d), worker_max_s=max(float(r[-1]) for r in logs),
                probe_s=float(screen[-1]), warm_ms_median=float(np.median(times)),
                warm_ms_range=[min(times),max(times)])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("--timing", action="store_true")
    args = cli.parse_args()
    out = check_office(args.folder)
    if args.timing:
        out["timing"] = check_time(args.folder)
    print(json.dumps(out,indent=2,allow_nan=False))
