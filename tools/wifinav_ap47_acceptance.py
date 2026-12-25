"""Verify a frozen AP47 export and write the task table from its source records."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

from wifinav_ap47_policy import RULE, allow_full, paired, stats


MODES = ("original", "first_raw", "first", "raw", "safe")
SCREEN_MODES = ("original", "first", "picks")


def load(path, digest=None):
    raw = path.read_bytes()
    if digest is not None:
        assert sha256(raw).hexdigest() == digest, path
    return json.loads(raw)


def pin(path):
    return sha256(path.read_bytes()).hexdigest()


def counts(rows):
    return dict(n=len(rows), effective=sum(r["strict"] for r in rows),
                passes=sum(r["known"] for r in rows),
                confirmed=sum(r["confirmed"] for r in rows),
                strict_base_pass=sum(r["strict"] and r["base"] == "pass" for r in rows))


def audit(root, partial):
    inventory_file = root/"inventory.json"
    inventory = load(inventory_file)
    inventory_pin = pin(inventory_file)
    gate = load(root/"gate.json")
    assert gate["allowed"] is True and inventory["policy"] == gate["policy"]
    assert inventory["rule"] == RULE and len(inventory["waves"]) == 11
    floors = inventory["floors"]
    assert len(floors) == 75 and sum(len(f["rows"]) for f in floors.values()) == 1000
    assert sorted(k for ff in inventory["waves"] for k in ff) == sorted(floors)
    rows, proofs, locations = {}, {}, {}
    all_screen, merged_screen, table, batches = [], [], [], []
    fine_maps = fine_points = 0
    for i, expected_floors in enumerate(inventory["waves"]):
        p = root/f"wave{i:02d}"
        freeze = load(p/"freeze.json")
        plan = load(p/"plan.json")
        pool = load(p/"screen/pool.json", plan["pool"])
        screen = load(p/"screen.json", freeze["screen"])
        fine = load(p/"fine/pool.json", freeze["fine"])
        assert plan["keys"] == expected_floors and set(expected_floors) == set(pool["floors"]) == set(screen["choices"])
        assert pool["inventory"] == inventory_pin and pool["rule"] == fine["rule"] == RULE
        assert screen["pool"] == plan["pool"] and fine["screen"] == freeze["screen"]
        assert fine["choices"] == screen["choices"]
        complete = (p/"end.json").is_file()
        selected, expected_jobs = {}, set()
        for floor, c in screen["choices"].items():
            b = pool["floors"][floor]
            site_ids = c["sites"]
            jobs = [pool["jobs"][floor+"."+s] for s in site_ids]
            assert 1 <= len(site_ids) <= 3 and site_ids[0] == b["anchor"]
            assert len({tuple(j["site"]["xyz"]) for j in jobs}) == len(site_ids)
            assert len(b["order"]) == floors[floor]["candidates"]
            expected_jobs.update(j["key"] for j in jobs[1:])
            selected[floor] = site_ids
            task_ids = set(floors[floor]["rows"])
            assert task_ids == set(b["lines"]) == set(c["first"]) == set(c["picks"])
            for task in sorted(task_ids, key=int):
                names = (site_ids[0], c["first"][task], c["picks"][task])
                assert set(names) <= set(site_ids)
                scores = [screen["rows"][floor][s][task] for s in names]
                assert all(str(sc["ap"]) == s for sc, s in zip(scores,names))
                item = dict(task=floor+":"+task, scene=floor.rsplit(".",1)[0], floor=floor,
                            wave=p.name, pilot=(i==0), fine_complete=complete)
                for mode, a in zip(SCREEN_MODES,scores):
                    for k in ("ap","strict","known","confirmed","base","gap","saved"):
                        item["5cm_"+mode+"_"+k] = a[k]
                all_screen.append(scores)
                table.append(item)
                if complete:
                    merged_screen.append(scores)
        assert set(fine["jobs"]) == expected_jobs
        n = sum(len(floors[k]["rows"]) for k in expected_floors)
        if not complete:
            assert partial and i != 0
            batches.append(dict(wave=p.name, complete=False, n=n))
            continue
        proof = load(p/"end.json")["report"]
        report = load(p/"report.json", proof)
        refs = load(p/"references.json", report["references"])
        assert report["policy"] == inventory["policy"] and report["screen"] == freeze["screen"]
        assert report["fine"] == freeze["fine"] and set(report["fields"]) == expected_jobs
        assert set(report["floors"]) == set(expected_floors) and len(refs) == n and not rows.keys() & refs.keys()
        assert stats(report["rows"]) == report["summary"] and set(refs) == set(report["rows"])
        for item in table[-n:]:
            name, floor = item["task"], item["floor"]
            task = name.rsplit(":",1)[1]
            r, ref = report["rows"][name], refs[name]
            assert paired(r["original"],r["first_raw"],r["raw"]) == r
            assert r["raw"]["ap"] == item["5cm_picks_ap"] and r["first_raw"]["ap"] == item["5cm_first_ap"]
            assert str(r["safe"]["ap"]) in selected[floor]
            assert ref["base"]["points"] == pool["floors"][floor]["lines"][task]["xy"]
            assert ref["site"]["rank"] == r["safe"]["ap"]
            for mode in MODES:
                for k,v in r[mode].items():
                    item["2cm_"+mode+"_"+k] = v
            item["fallback"] = r["fallback"]
        if i==0:
            assert gate["report"] == proof and gate["summary"] == report["summary"] and allow_full(report["rows"])
        points = sum(j["n"] for j in fine["jobs"].values())
        fine_maps += len(expected_jobs)
        fine_points += points
        batches.append(dict(wave=p.name, complete=True, n=n, new_fine_maps=len(expected_jobs),
                            new_fine_points=points, report=proof))
        rows.update(report["rows"])
        proofs[p.name] = proof
        locations.update(selected)
    assert len({x["task"] for x in table})==len(table)==1000
    aggregate = stats(rows)
    assert not aggregate["safe"]["lost_known"]
    if not partial:
        assert (root/"run.exit").read_text().strip()=="0"
        assert load(root/"report.json")==dict(reports=proofs,locations=locations,inventory=inventory_pin,
                                             rows=rows,summary=aggregate,policy=inventory["policy"])
    elif len(rows)==1000:
        raise ValueError("Full result requires final report and exit verification")
    summary = dict(task_count=len(rows), floor_count=len(locations), site_count=sum(map(len,locations.values())),
                   screen_all={k:counts([s[i] for s in all_screen]) for i,k in enumerate(SCREEN_MODES)},
                   screen_matched={k:counts([s[i] for s in merged_screen]) for i,k in enumerate(SCREEN_MODES)},
                   fine={k:counts([r[k] for r in rows.values()]) |
                          {tag:len(aggregate[k][tag]) for tag in ("gain","loss","lost_known")}
                         for k in MODES},
                   first_fallback=sum(r["first"]!=r["first_raw"] for r in rows.values()),
                   fallback=len(aggregate["fallback"]), changed_assignment=len(aggregate["changes"]),
                   new_fine_maps=fine_maps, new_fine_points=fine_points,batches=batches)
    return summary, table


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export",type=Path)
    parser.add_argument("--partial",action="store_true")
    args = parser.parse_args()
    summary, table = audit(args.export,args.partial)
    fields = list(dict.fromkeys(k for r in table for k in r))
    path = args.export/"tasks.csv"
    with path.with_suffix(".csv.tmp").open("w",encoding="utf-8-sig",newline="") as stream:
        writer = csv.DictWriter(stream,fields)
        writer.writeheader()
        writer.writerows(table)
    path.with_suffix(".csv.tmp").replace(path)
    print(json.dumps(summary,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
