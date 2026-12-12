"""Offline frontier distance audit. Run from project root, redirect stdout to JSON."""
import argparse
import collections
import gzip
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median


def read(path):
    return json.loads(path.read_text())


def key(row):
    return row["case"], row["step"], row["ordinal"]


def xz(pos):
    return pos[0], pos[2]


def along(samples, trace, output):
    # First future scheduled sample in each band. Physical poses for audit only.
    for i, (step, _, db) in enumerate(samples):
        if step < 20 or db is None:
            continue
        for distance in (0.25, 0.5, 1.0, 2.0):
            for later, _, value in samples[i+1:]:
                delta = math.dist(xz(trace[step]), xz(trace[later]))
                if abs(delta - distance) <= 0.05:
                    output[distance].append(dict(current=db, truth=value, delta=delta))
                    break
                if delta > distance + 0.05:
                    break


def collect(base, label, folder, movements):
    data = base / folder
    cases = read(data / "manifest.json")["cases"]
    rows = read(base / "transformer_csi_fit01" / f"{label}.predictions.json")
    walls = {}
    if label == "holdout":
        walls = {key(r): r for r in read(base / "frontier_wall_pair01/predictions.json")}
    grouped = collections.defaultdict(list)
    for row in rows:
        grouped[row["case"]].append(row)
    assert grouped.keys() <= cases.keys() and len(set(map(key, rows))) == len(rows)
    result = []
    for case, spec in cases.items():
        trace = read(Path(spec["asset"]))["trace"]["positions"]
        ev = read(data / f"{case}.eval.json")
        points = {(t, n): xz(p) for t, n, p, ok in ev["checks"]}
        hist = read(data / f"{case}.rx.json")
        along(hist, trace, movements)
        with gzip.open(data / f"{case}.maps.gz", "rt") as stream:
            poses = {t: p for t, p, view in map(json.loads, stream)}
        for row in grouped[case]:
            t, q = row["step"], row["query"]
            assert t >= 20
            target = points[t, row["ordinal"]]
            pos = poses[t]
            current = next(s for s in hist if s[0] == t)
            assert math.dist(current[1], pos) < 1e-6
            prefix = [s for s in hist if s[0] <= t and s[2] is not None]
            assert (not prefix) == (row["rssi"] is None) == (row["rssi_csi"] is None)
            record = dict(row, robot=math.dist(q, pos), actual=math.dist(target, xz(trace[t])),
                          current=current[2], near=None, nearest=None, oracle_rx=None)
            if prefix:
                st, xy, db = min(prefix, key=lambda s: math.dist(s[1], q))
                # Oracle uses privileged physical coordinates, for diagnosis only.
                oracle = min(prefix, key=lambda s: math.dist(target, xz(trace[s[0]])))
                record.update(near=math.dist(q, xy), nearest=db, oracle_rx=oracle[2],
                              real_near=math.dist(target, xz(trace[st])), packet_at=st)
                if key(row) in walls:
                    pair = walls[key(row)]
                    assert pair["packet_step"] == st and pair["packet_rssi"] == db
                    record.update(same=pair["full_counts"][0] == pair["full_counts"][1],
                                  full=pair["full_counts"], local=pair["local_counts"])
            result.append(record)
    return result


def metrics(rows, field):
    outputs = [r for r in rows if r[field] is not None]
    errors = [abs(r[field] - r["truth"]) for r in outputs]
    return dict(outputs=len(outputs), hit3=sum(e <= 3 for e in errors),
                hit5=sum(e <= 5 for e in errors), mae=round(mean(errors), 3) if errors else None,
                weak=sum(r["truth"] < -75 for r in outputs),
                missed=sum(r[field] >= -75 > r["truth"] for r in outputs))


def summarize(rows):
    valid = [r for r in rows if r["truth"] is not None]
    return dict(total=len(rows), valid=len(valid), weak=sum(r["truth"] < -75 for r in valid),
                **{f: metrics(valid, f) for f in ("current", "nearest", "oracle_rx", "rssi", "rssi_csi")})


def bands(rows, field):
    return {str(hi): summarize([r for r in rows if lo < r[field] <= hi])
            for lo, hi in ((-1, 1), (1, 2), (2, 4), (4, math.inf))}


def audit(rows):
    valid = [r for r in rows if r["truth"] is not None]
    observed = [r for r in valid if r["near"] is not None]
    return dict(summary=summarize(rows), labels=collections.Counter(r["reason"] for r in rows),
                below_receiver=sum(r["truth"] < -84 for r in valid),
                median_m=dict(all=median(r["robot"] for r in rows),
                              valid=median(r["robot"] for r in valid),
                              physical=median(r["actual"] for r in valid),
                              nearest=median(r["near"] for r in observed)),
                robot=bands(rows, "robot"), nearest=bands(observed, "near"),
                physically_far={str(d): sum(r["near"] <= d < r["real_near"] for r in observed)
                                for d in (0.5, 1)},
                within_half=sum(r["near"] <= .5 for r in observed),
                walls_6_scenes={str(same): summarize([r for r in observed
                                                       if r["near"] <= 1 and r.get("same") == same])
                                for same in (True, False)})


def main(base):
    movements = collections.defaultdict(list)
    folders = {"previous": "distance_holdout01", "holdout": "transformer_holdout01"}
    previous, holdout = [collect(base, name, folder, movements) for name, folder in folders.items()]
    assert {r["scene"] for r in previous}.isdisjoint(r["scene"] for r in holdout)
    rows = previous + holdout
    snapshots = collections.defaultdict(list)
    cells = {}
    for r in sorted(rows, key=key):
        snapshots[r["case"], r["step"]].append(r)
        cells.setdefault((r["case"], *(round(x / .2) for x in r["query"])), r)
    closest = [min(group, key=lambda r: r["robot"]) for group in snapshots.values()]
    sources = [base / f / "manifest.json" for f in folders.values()]
    sources += [base / "transformer_csi_fit01" / f"{name}.predictions.json" for name in folders]
    sources.append(base / "frontier_wall_pair01/predictions.json")
    return dict(inputs={str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
                tasks=len({r["case"] for r in rows}), scenes=len({r["scene"] for r in rows}),
                records=audit(rows), first_cell=audit(list(cells.values())),
                closest=summarize(closest), closest_median=median(r["robot"] for r in closest),
                closest_within_two=sum(r["robot"] <= 2 for r in closest),
                examples=[r for r in rows if key(r) in {
                    ("mv2HUxq3B53.9", 72, 0), ("QaLdnwvtxbs.12", 54, 0)}],
                along={d: dict(pairs=len(seq), **metrics([r for r in seq if r["truth"] is not None],
                                                         "current")) for d, seq in movements.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    print(json.dumps(main(parser.parse_args().base), indent=2, sort_keys=True, allow_nan=False))
