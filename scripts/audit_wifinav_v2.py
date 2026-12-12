"""Reopen pilot assets and verify task identity, STOP, both route solutions and radio reception."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
import math
from pathlib import Path

import numpy as np
from wifinav_v2_train import ROOT, PROFILE, SEED, digest, commit, inputs, load, save, sample, split
from wifinav_v2_routes import Field, STEPS, profile, navigation_mesh_path, prices, solve, samples


def risk_lengths(points, result):
    """Counterfactual lower bound if unknown segments carried no risk."""
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    run = longest = 0.
    pos = 0
    for d, count in zip(lengths, result["counts"]):
        for v in result["samples"][pos:pos+count]:
            run = run + d/count if v is not None and v < -75 else 0.
            longest = max(longest,run)
        pos += count
    return float(longest)


def review_profile(nodes, data, field, step):
    p = dict(data)
    mids = samples(nodes, [(i,i+1) for i in range(len(nodes)-1)],step)[0]
    p["known_longest"] = risk_lengths(nodes, dict(counts=p["counts"],samples=field.values(mids)[0]))
    p["path"] = np.round(nodes[:,[0,2]],5).tolist()
    return p


def audit_scene(args):
    import habitat_sim
    from audit_objectnav_benchmark import physical_check
    from objectnav_floor_protocol import SingleFloor
    from run_objectnav_navmesh_pilot import snap
    base, wireless, paths, item = args
    scene, shard, asset = inputs(item["ref"])
    files = {}
    def record(p):
        files[str(p.relative_to(base))] = digest(p)
        return load(p)
    radios = record(wireless/f"{scene}.radio.json")
    g = record(wireless/f"{scene}.geometry.json")
    results = record(paths/f"{scene}.routes.json")
    pool = record(base/f"{scene}.pool.json")
    assert g["tasks"] == pool["tasks"] and g["source_ref"] == item["ref"]
    expanded = "target" in item
    val = "v1" in item
    if val:
        from wifinav_v2_val import PIN, SEED as VAL_SEED, read_scene, VERSION
        old = read_scene(item["v1"])
        assert g["split"]=="val" and g["config"]["selection_seed"]==VAL_SEED
        assert g["scope"]==VERSION and g["tasks"]==old["tasks"]
        assert g["source_sha256"][g["navmesh"]]==old["source_sha256"][old["navmesh"]]
        assert radios["pool_sha"]==item["pool_sha"] and radios["repair"]
        assert radios["interaction_limit"]==6 and radios["frequency_hz"]==5540000000
        assert g["config"]["rssi_grid_step_m"]==.1
        assert g["config"]["start_snap_max_xz_m"]==.05
    else:
        assert g["split"] == "train" and g["config"]["selection_seed"] == SEED
    assert radios["pool_sha"] == digest(base/f"{scene}.pool.json")
    assert radios["geometry_sha"] == digest(wireless/f"{scene}.geometry.json")
    assert results["radio_sha"] == digest(wireless/f"{scene}.radio.json")
    assert (radios["gate"],radios["tx_dbm"]) == (-84,15)
    repair = radios.get("repair")
    if expanded:
        assert repair and radios["interaction_limit"]==6 and radios["frequency_hz"]==5540000000
        assert g["config"]["scope"]=="v2_train10000" and g["config"]["rssi_grid_step_m"]==.1
    if repair:
        from probe_wifinav_v2_missing import NEW
        if val or expanded:
            if expanded:
                from wifinav_v2_expand_radio import INVENTORY as PIN
            assert repair["source"]==PIN and repair["probe"]==item["probe"]
            assert radios["geometry_sha"]==digest(base/"grids"/f"{scene}.geometry.json")
            layout = record(wireless/"layout.json")
            assert layout["source"]==PIN and layout["checks"][scene]==g["ap_floor_validation"]
        else:
            assert repair["source"]==NEW==digest(base/"audit_mix01/manifest.json")
            assert radios["geometry_sha"] == digest(base/"radio_mix01"/f"{scene}.geometry.json")
        assert (repair["batch"],repair["cap"],repair["rays"]) == (16,400000,50000)
        from wifinav_v2_rebuild import SLOTS, SOLVER_SHA
        assert repair["threads"]==1
        assert repair["slots_per_receiver"]==SLOTS and repair["solver"]==SOLVER_SHA
        assert radios["interaction_limit"] in (3,6)
        assert radios["layout_sha"] == digest(wireless/"layout.json")
        files[str((wireless/"layout.json").relative_to(base))] = radios["layout_sha"]
    else:
        assert radios["interaction_limit"] == 3
    assert abs(g["settings"]["cell_size"]-.05)<1e-6
    for k,h in g["source_sha256"].items():
        assert digest(ROOT/k) == h
    with gzip.open(shard) as f:
        src = json.load(f)
    eps = src["episodes"]
    assert len(eps) == item["rows"] == g["source_episode_count"]
    order = iter(range(len(eps))) if val else sample(eps,scene)
    for rec in g["scope_audit"]:
        assert rec["source_row"] == next(order)
    assert [t["source_row"] for t in g["tasks"]] == [r["source_row"] for r in g["scope_audit"] if r["status"]=="selected"]
    assert len(g["tasks"]) == len(results["tasks"]) == (len(eps) if val else item.get("target",20))
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    tol = g["config"]["floor_tolerance_m"]
    floors, tasks, channels, graphs, packets = {}, [], {}, {}, {}
    for fid, f in g["floors"].items():
        ap, = f["candidates"]
        assert ap["id"] == "AP-01" and g["ap_floor_validation"][fid]["matched"] > 0
        assert abs(ap["xyz"][1]-f["y"]) < tol and finder.is_navigable(ap["xyz"])
        if val:
            from wifinav_v2_layout import BANDS
            prev = old["floors"][fid]
            check = g["ap_floor_validation"][fid]
            assert f["y"]==prev["y"] and f["map"]==prev["map"]
            assert check["previous_xyz"]==prev["candidates"][0]["xyz"]!=ap["xyz"]
            band = item["bands"][scene+"/"+fid]
            assert check["band"]==band
            assert check["legal_rank"] in np.array_split(np.arange(1,check["matched"]+1),3)[BANDS.index(band)]
            assert ap["xyz"]==pool["floors"][fid]["candidates"][check["chosen_rank"]-1]["xyz"]
        if expanded:
            from wifinav_v2_layout import BANDS
            check = g["ap_floor_validation"][fid]
            band = item["bands"][scene+"/"+fid]
            assert band==check["band"] and check["legal_rank"] in np.array_split(
                np.arange(1,check["matched"]+1),3)[BANDS.index(band)]
            assert ap["xyz"]==pool["floors"][fid]["candidates"][check["chosen_rank"]-1]["xyz"]
            if check["pilot"]:
                from wifinav_v2_unknown import PILOT
                with np.load(PILOT/"radio_fix6_04"/f"{scene}.{fid}.npz") as prior, np.load(wireless/f"{scene}.{fid}.npz") as current:
                    assert set(prior.files)==set(current.files)
                    for k in prior.files:
                        assert np.array_equal(prior[k],current[k],equal_nan=True), (scene,fid,k)
        m = f["map"]
        dims = m["height"],m["width"]
        mask = np.unpackbits(np.frombuffer(base64.b64decode(m["walkable_bits"]),dtype=np.uint8),
                             count=math.prod(dims)).reshape(dims)[::2,::2]
        step = 2*m["meters_per_pixel"]
        rows,cols = np.nonzero(mask)
        x,z = m["first_center_xz"]
        xyz = np.column_stack((x+cols*step,np.full(len(rows),f["y"]),z+rows*step))
        meta = radios["floors"][fid]
        if repair:
            cursor = 0
            for start,size,count in meta["history"]:
                assert start == cursor and 0 < size <= repair["batch"] and 0 <= count <= repair["cap"]
                if count < repair["cap"]:
                    cursor += size
            assert cursor == len(xyz)
        path = wireless/f"{scene}.{fid}.npz"
        files[str(path.relative_to(base))] = digest(path)
        field = channels[fid] = Field(path,meta)
        assert meta["mask"] == base64.b64encode(np.packbits(mask)).decode()
        with np.load(path) as data:
            assert np.array_equal(data["xyz"],xyz) and len(xyz)==meta["cells"]
            db, recv = field.db,data["receipt"]
            assert not np.isinf(db).any() and np.array_equal(recv,db>=radios["gate"])
            assert (int(recv.sum()),int(np.isnan(db).sum()),int((db<-84).sum())) == (meta["received"],meta["no_path"],meta["below"])
            h = data["csi"]
            assert h.shape==(len(xyz),4,64) and not h[~recv].any()
            power = radios["tx_dbm"] + 10*np.log10(np.mean(abs(h[recv].astype(complex))**2,axis=(1,2)))
            assert np.isnan(data["measured"][~recv]).all()
            assert np.allclose(power,data["measured"][recv],rtol=0,atol=1e-4)
            if val:
                measured = data["measured"]
                for t in g["tasks"]:
                    if t["floor"]!=fid:
                        continue
                    rows = packets[t["source_row"]] = []
                    for pos in (t["native"][0],t["native"][-1]):
                        gap,idx = field.tree.query(np.asarray(pos)[[0,2]])
                        rec = dict(gap=float(gap),clean=float(db[idx]) if np.isfinite(db[idx]) else None,
                                   measured=None,amplitude=None)
                        if recv[idx]:
                            rec.update(measured=float(measured[idx]),
                                amplitude=np.round(20*np.log10(np.maximum(abs(h[idx].astype(complex)),1e-15)),2).tolist())
                        rows.append(rec)
        heat = np.zeros(mask.shape,dtype=np.uint8)
        # Preserve exact weak/severe class boundaries after integer quantization.
        heat[mask.astype(bool)] = np.where(np.isnan(db),255,np.clip(np.ceil(-db),1,254)).astype(np.uint8)
        texture = record(wireless/f"{scene}.{fid}.texture.json")
        floors[scene+"/"+fid] = dict(ap=ap["xyz"],y=f["y"],texture=texture,
            origin=f["map"]["first_center_xz"],step=step,shape=mask.shape,
            heat=base64.b64encode(heat.tobytes()).decode(),covered=int(np.sum(db>=-67)),
            **{k:meta[k] for k in ("cells","no_path","below","received")})
        graph = results["floors"][fid]
        graphs[fid] = {step: prices(field,np.asarray(graph["points"]),graph["edges"],step) for step in STEPS}
    for t in g["tasks"]:
        fid,row,cat = t["floor"],t["source_row"],t["category"]
        e = eps[row]
        assert e["object_category"]==cat and e["episode_id"]==t["source_episode_id"]
        assert e["start_position"]==t["official_start_position"] and e["start_rotation"]==t["start_rotation"]
        y = g["floors"][fid]["y"]
        rule = SingleFloor(finder,y,tol,.2,500)
        views = rule.viewpoints(src["goals_by_category"][asset.name+"_"+cat])
        start = snap(finder,e["start_position"])
        assert math.dist(t["native"][0],start)<1e-4 and not rule.is_stop(start,views)
        bounds = rule.reference_bounds(start,views,t["native"],t["reference_m"])
        assert bounds[0]==bounds[1] and abs(bounds[0]-t["spl_reference_m"]) < 1e-4
        assert rule.is_stop(t["native"][-1],views) and rule.on_floor(t["native"])
        physical_check(finder,t["native"],y,tol)
        assert not rule.score(start,views,bounds,dict(actions=["stop"],positions=[start,start]))["success"]
        graph,task = results["floors"][fid],results["tasks"][str(row)]
        points = np.array(graph["points"]+task["local"])
        i = len(graph["points"])
        assert np.array_equal(points[[i,-1]],np.asarray(t["native"])[[0,-1]])
        if val or expanded:
            from wifinav_v2_routes import native_chain
            dense,retained = native_chain(np.array(t["native"]),lambda p: physical_check(finder,p,y,tol))
            assert np.array_equal(points[i:],dense) and task["retained_native"]==retained
        assert len(task["solutions"])==2
        flags = []
        row_data = dict(scene=scene,floor=fid,category=cat,row=row,episode=e["episode_id"],views=len(views),spl=bounds[0])
        for ix,step in enumerate(STEPS):
            sol = task["solutions"][ix]
            assert sol["step"]==step
            links = graph["edges"]+task["edges"]
            weights = graphs[fid][step]+prices(channels[fid],points,task["edges"],step)
            _, best = solve(len(points),links,weights,i,len(points)-1)
            assert list(best)==sol["objective"] <= sol["baseline"]
            path = sol["path"]
            assert path[0]==i and path[-1]==len(points)-1
            for name,nodes in (("geo",points[i:]),("radio",points[path])):
                physical_check(finder,nodes.tolist(),y,tol)
                data = profile(channels[fid],nodes,step)
                assert data==sol[name]
                for key,cost in zip(("severe","weak","length"),sol["baseline" if name=="geo" else "objective"]):
                    assert -1e-7<=cost/1e6-data[key]<=len(data["samples"])*1.001e-6
                if ix==0:
                    row_data[name]=review_profile(nodes,data,channels[fid],step)
            a,b = sol["geo"],sol["radio"]
            flags.append([a["severe"]-b["severe"]>=.5,a["weak"]-b["weak"]>=.5,b["longest"]<=2])
        row_data.update(severe_gain=all(f[0] for f in flags), weak_gain=all(f[1] for f in flags),
                        sensitive=flags[0]!=flags[1], gate_flip=flags[0][2]!=flags[1][2])
        if val:
            row_data["packets"] = packets[row]
            assert [p["clean"] for p in packets[row]] == row_data["radio"]["endpoints"]
        if expanded:
            row_data.update(partition=item["partition"],band=item["bands"][scene+"/"+fid])
        tasks.append(row_data)
    return dict(scene=scene,source_ref=item["ref"],files=files,radio_commit=radios["commit"],
                route_commit=results["commit"],propagation=dict(depth=radios["interaction_limit"],repair=repair),
                audit=g["scope_audit"],config=g["config"]),floors,tasks


def main(base,radio,routes,out,workers):
    if not __debug__:
        raise RuntimeError("Assertions are required for the audit")
    inv = load(base/"inventory.json")
    val = "source" in inv
    expanded = inv.get("version")=="wifinav-v2-train10000"
    if val:
        from wifinav_v2_val import PIN, SEED as VAL_SEED, VERSION, assign, original
        frozen = original()
        assert inv["source"]==PIN and inv["profile"]==digest(PROFILE) and inv["seed"]==VAL_SEED
        counts = Counter(s["scene"]+"/"+t["floor"] for s in frozen["scenes"] for t in s["tasks"])
        assert counts==inv["counts"] and inv["allocation"]==assign(counts)
        assert radio.name.startswith("radio")
        probe_path = base/("blocks"+radio.name[5:])/"probe.json"
        probe = load(probe_path)
        assert probe["source"]==PIN and {(s,f) for s,f,*_ in probe["results"]}=={tuple(k.split('/')) for k in counts}
        checks = [v for *_,rs in probe["results"] for v in rs["6"]["checks"].values()]
        assert len(checks)==300 and all(not any(c["changes"]) and c["max_db"]<.01 for c in checks)
        jobs = [(base,radio,routes,dict(inv["scenes"][s["scene"]],v1=s,bands=inv["allocation"],
                                      probe=digest(probe_path))) for s in frozen["scenes"]]
    else:
        parts = inv["partitions"]
        assert parts == split(inv["scenes"],inv["prior"])
        assert set(parts["held"]).isdisjoint(inv["prior"])
        assert len(set(parts["train"]+parts["calibration"]+parts["held"])) == 145
        assert digest(PROFILE)==inv["profile"] and inv["seed"]==SEED
        if expanded:
            from wifinav_v2_expand_radio import INVENTORY, QUARANTINE, allocation
            from wifinav_v2_expand import targets
            counts, labels = allocation(base)
            layout=load(radio/"layout.json")
            assert layout["counts"]==counts and layout["allocation"]==labels
            path=base/("blocks"+radio.name[5:])/"probe.json"
            probe=load(path)
            assert probe["source"]==INVENTORY and layout["source"]==INVENTORY
            assert digest(radio/"layout.json")==digest(base/"grids/layout.json")
            assert layout["commit"]=="20a4fb104e2fb09aa36a1390376a30140d3fb090"
            assert {(s,f) for s,f,*_ in probe["results"]}=={tuple(k.split("/")) for k in counts}
            checks=[c for *_,rows in probe["results"] for c in rows["6"]["checks"].values()]
            assert len(checks)==4*len(counts) and all(not any(c["changes"]) and c["max_db"]<.01 for c in checks)
            jobs=[(base,radio,routes,dict(inv["scenes"][s],bands=labels,probe=digest(path))) for s in targets(parts)]
        else:
            jobs = [(base,radio,routes,inv["scenes"][s]) for s in parts["pilot"]]
    tasks, floors, scenes = [],{},[]
    with ProcessPoolExecutor(workers) as pool:
        for scene, maps, rows in pool.map(audit_scene,jobs):
            scenes.append(scene)
            tasks.extend(rows)
            floors.update(maps)
            print(scene["scene"],len(tasks),flush=True)
    for k in ["radio_commit","route_commit"]:
        assert len({s[k] for s in scenes})==1
    assert all(s["propagation"]==scenes[0]["propagation"] for s in scenes)
    assert len({(t["scene"],t["row"]) for t in tasks})==len(tasks)==(1000 if val else 10000 if expanded else 500)
    if val:
        assert len(floors)==75 and len(scenes)==36 and scenes[0]["radio_commit"]==probe["commit"]
        assert set(floors)==set(inv["allocation"])
    if expanded:
        assert len(scenes)==145 and set(floors)==set(labels)
        assert scenes[0]["radio_commit"]==probe["commit"]
        assert Counter(t["partition"] for t in tasks)==inv["quotas"]
        for scene in scenes:
            scene["partition"]=inv["scenes"][scene["scene"]]["partition"]
            scene["signal_label_exclusion"]=QUARANTINE.get(scene["scene"])
    counts = Counter(t["category"] for t in tasks)
    assert len(counts)==6
    stats = dict(categories=counts,scenes=len(scenes),floors=len(floors),tasks=len(tasks),
        screening=Counter(r["status"] for s in scenes for r in s["audit"]),
        channels={k:sum(f[k] for f in floors.values()) for k in ["cells","received","below","no_path","covered"]},
        **{k:sum(t[k] for t in tasks) for k in ["sensitive","gate_flip","severe_gain","weak_gain"]})
    for name in ("geo","radio"):
        profiles = [t[name] for t in tasks]
        stats[name] = dict(over2=sum(p["longest"]>2 for p in profiles),
              with_missing=sum(p["no_path"]>0 for p in profiles),
              uncertain_gate=sum(p["longest"]>2>=p["known_longest"] for p in profiles),
              max_cell_gap=max(p["max_cell_gap"] for p in profiles),
              **{k:sum(p[k] for p in profiles) for k in ["severe","no_path","weak","length"]})
    stats.update(double_length=sum(t["radio"]["length"]>=2*t["geo"]["length"] for t in tasks),
                 rescued=sum(t["geo"]["longest"]>2>=t["radio"]["longest"] for t in tasks),
                 lost=sum(t["radio"]["longest"]>2>=t["geo"]["longest"] for t in tasks),
                 missing_stop=sum(t["radio"]["endpoints"][1] is None for t in tasks))
    out.mkdir()
    manifest = dict(version="wifinav-v2-train500-pilot", split="train", seed=SEED, commit=commit(),
        inventory_sha=digest(base/"inventory.json"), geometry_commit=inv["commit"],scenes=scenes,
        max_actions=500,stop_radius=.2,steps=STEPS,unknown="separate_conservative_risk",severe=-75,weak=-67,
        longest_limit_m=2,radio_dir=radio.name,routes_dir=routes.name)
    if val:
        manifest.update(version=VERSION,split="val",seed=VAL_SEED,prior_manifest=PIN)
    if expanded:
        manifest.update(version=inv["version"],quotas=inv["quotas"],pilot_manifest=inv["pilot_manifest"],
                        layout_sha=digest(radio/"layout.json"),probe_sha=digest(path),layout_commit=layout["commit"],
                        signal_label_exclusions=QUARANTINE,supervision="finite clean only; never impute unknown")
    save(out/"manifest.json",manifest)
    stats["manifest_sha"]=digest(out/"manifest.json")
    save(out/"audit.json",stats)
    save(out/"review.json",dict(stats=stats,floors=floors,tasks=tasks))
    print(json.dumps(stats,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base",type=Path)
    p.add_argument("radio")
    p.add_argument("routes")
    p.add_argument("out")
    p.add_argument("--workers",type=int,default=12)
    args=p.parse_args()
    main(args.base,args.base/args.radio,args.base/args.routes,args.base/args.out,args.workers)
