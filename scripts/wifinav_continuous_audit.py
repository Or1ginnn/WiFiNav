"""Fixed-endpoint, paired audit of the selected Train layouts. No policy execution."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from check_wifinav_cell_boundaries import cells
from wifinav_continuous import TICKS_PER_M, guarded_peak, connect, solve, search, PRECISION, LIMIT
from wifinav_radio_speed import BASE, PIN, ROOT, commit, digest, load, save
from wifinav_v2_route5 import measure, key
from wifinav_val_complete import checked

PARENT = ROOT/"runtime/diagnostics/wifinav_continuous_20261215"


def extend(graph, points, field, edges, blocked, recovery):
    for j in range(0,len(edges),4096):
        batch = [e for e in edges[j:j+4096] if e not in blocked]
        if not batch:
            continue
        parts = cells(points,batch,field.tree,field.db)
        for a,b in batch:
            connect(graph,a,b,parts[a,b],recovery)


def task_run(shared, entry, task):
    from audit_objectnav_benchmark import physical_check
    from wifinav_v2_routes import legal
    from wifinav_val_replan import sensitivity
    field, uncertain, finder, rule, y, tol, base, adj, raw, recovery = shared
    points = np.vstack((base,task["local"]))
    a, b = len(base),len(points)-1
    geo, prior = points[a:],points[entry["path"]]
    assert np.array_equal(geo[[0,-1]], prior[[0,-1]])
    assert np.array_equal(geo[[0,-1]], np.array(raw["native"])[[0,-1]])
    assert np.array_equal(prior, entry["route"]) and raw["spl_reference_m"]==entry["reference_m"]
    assert rule.is_stop(geo[-1],np.array(raw["verified_viewpoints_xyz"]))
    g, prev = measure(field,geo), measure(field,prior)
    def longest(p,score):
        if not recovery:
            return score["longest"]
        parts = cells(p,[(i,i+1) for i in range(len(p)-1)],field.tree,field.db)
        return guarded_peak((pair for values in parts.values() for pair in values),recovery)

    gp, op = longest(geo,g),longest(prior,prev)
    graph = adj.copy()+[[] for _ in geo]
    blocked = set(map(tuple,entry["blocked"]))
    more = sorted(set(key(*e) for e in entry["extra"])-blocked)
    touched = {u for e in more for u in e if u<a}
    for u in touched:
        graph[u] = list(graph[u])
    for u,v in blocked:
        for i,j in ((u,v),(v,u)):
            graph[i] = [e for e in graph[i] if e[0]!=j]
    extend(graph,points,field,more,blocked,recovery)
    # Local native path and prior reference were already certified. All other
    # selected segments must also pass the bidirectional no-sliding check.
    certified = {key(i,i+1) for i in range(a,b)}
    certified.update(key(i,j) for i,j in zip(entry["path"],entry["path"][1:]))
    physical_check(finder,geo.tolist(),y,tol)
    physical_check(finder,prior.tolist(),y,tol)
    rejected = []
    while True:
        (path,cost),lo,cap = solve(graph,a,b,min(gp,op),points)
        bad = set()
        for u,v in zip(path,path[1:]):
            pair = key(u,v)
            if pair not in certified:
                if legal(finder,points[u],points[v],y,tol):
                    certified.add(pair)
                else:
                    bad.add(pair)
        if not bad:
            break
        rejected.extend(sorted(bad))
        for u,v in bad:
            for i,j in ((u,v),(v,u)):
                graph[i] = [e for e in graph[i] if e[0]!=j]
    # Reverse plain Dijkstra on the remaining superset. A path of matching
    # cost passed the physical checks above, so no untested edge can improve it.
    reverse = search(graph,b,a,cap)
    assert reverse and abs(cost-reverse[1])<1e-7
    if lo is not None:
        assert lo>=LIMIT and cap-lo<=PRECISION and not search(graph,b,a,lo,existence=True)
    route = points[path]
    physical_check(finder,route.tolist(),y,tol)
    now = measure(field,route)
    npk = longest(route,now)
    assert abs(cost-now["length"])<1e-7 and npk<=cap+1e-9
    assert (lo is None)==(npk<=LIMIT)
    for baseline,peak in ((g,gp),(prev,op)):
        if peak<=LIMIT:
            assert lo is None and cost<=baseline["length"]+1e-7
    gs = sensitivity(field,geo,uncertain)
    rs = sensitivity(field,route,uncertain)
    return dict(row=entry["row"],category=entry["category"],geo=g,old=prev,new=now,
                peaks=[gp,op,npk],path=path,route=route.tolist(),lo=lo,hi=cap,rejected=rejected,
                repeated=len(path)-len(set(path)),geo_bounds=gs,new_bounds=rs)


def run(job):
    import habitat_sim
    from objectnav_floor_protocol import SingleFloor
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import Field
    out, stem, label, sha, repair, recovery = job
    folder = BASE/label
    scene,fid = stem.split(".")
    meta = load(checked(folder/"result.json",sha))

    def source(name):
        return checked(folder/name,meta["files"][name])

    geom = load(source("channel/"+scene+".geometry.json"))
    raw = {r["source_row"]:r for r in geom["tasks"] if r["floor"]==fid}
    old = load(source("graph/"+scene+".routes.json"))["tasks"]
    ref = load(checked(folder/"new"/(stem+".json"),meta["sha"]))
    assert [r["row"] for r in ref["tasks"]]==[r["row"] for r in meta["rows"]]
    with np.load(checked(folder/"new"/(stem+".npz"),ref["graph_sha"])) as z:
        base = z["points"]
        edges = [key(*e) for e in z["edges"].tolist()]
    name = "channel/"+stem+".npz"
    field = Field(source(name),dict(sha256=meta["files"][name]))
    with np.load(folder/name) as z:
        uncertain = z["method"]>=3
        xyz = z["xyz"]
    moved = 0
    if repair:
        root, pin = repair
        m = load(checked(root/(label+".json"),pin))
        with np.load(checked(root/(label+".npz"),m["sha"])) as data:
            ix = data["indices"]
            assert np.array_equal(data["xyz"], xyz[ix]) and len(set(ix))==len(ix)
            moved = int(np.sum((field.db[ix]<-75)!=(data["clean"]<-75)))
            field.db[ix] = data["clean"]
            uncertain[ix] = data["uncertain"]
    y, tol = geom["floors"][fid]["y"],geom["config"]["floor_tolerance_m"]
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(geom)))
    rule = SingleFloor(finder,y,tol,.2,500)
    adj = [[] for _ in base]
    extend(adj,base,field,edges,set(),recovery)
    rows = []
    for entry in ref["tasks"]:
        row = entry["row"]
        result = task_run((field,uncertain,finder,rule,y,tol,base,adj,raw[row],recovery),entry,old[str(row)])
        if not repair:
            assert result["geo"]==entry["geo"] and result["old"]==entry["radio"]
        rows.append(result)
    file = out/(label+".json")
    save(file,dict(rows=rows,changed=moved,uncertain=int(uncertain.sum())))
    print(label,len(rows),moved,flush=True)
    return label,digest(file)


def summarize(rows):
    out = {}
    for k in ("geo","old","new"):
        out[k] = dict(over=sum(r[k]["longest"]>2 for r in rows),
                      length=sum(r[k]["length"] for r in rows),
                      severe=sum(r[k]["severe"] for r in rows),
                      peak=sum(r[k]["longest"] for r in rows))
    out.update(repeated=sum(r["repeated"]>0 for r in rows),
               rescued=sum(r["geo"]["longest"]>2>=r["new"]["longest"] for r in rows),
               lost=sum(r["geo"]["longest"]<=2<r["new"]["longest"] for r in rows),
               robust=sum(r["geo_bounds"]["best"]>2>=r["new_bounds"]["worst"] for r in rows),
               sensitive=sum(r["new_bounds"]["sensitive"] for r in rows))
    return out


def main(out, repair, workers, recovery):
    if not __debug__ or out.parent!=PARENT or workers<1:
        raise ValueError("Fresh output under the diagnostic directory required")
    src = load(checked(BASE/"manifest.json",PIN))
    floors = load(checked(BASE/"summary.json",src["summary"]))["floors"]
    root = PARENT/"refine01"
    patch = load(checked(root/"manifest.json",repair))["files"] if repair else None
    jobs = []
    for f in floors:
        key = f["stem"]+".%02d"%(f["selected"]+1)
        jobs.append((out,f["stem"],key,src["files"][key],(root,patch[key]) if patch else None,recovery))
    out.mkdir()
    save(out/"config.json",dict(commit=commit(),input=PIN,repair=repair,workers=workers,recovery=recovery,
         script=digest(Path(__file__)),solver=digest(Path(__file__).with_name("wifinav_continuous.py")),
         recovery_ticks_per_m=TICKS_PER_M,threshold=-75,cap_m=LIMIT,fallback_precision_m=PRECISION))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        files = dict(pool.map(run,jobs))
    rows = [r for k,v in files.items() for r in load(checked(out/(k+".json"),v))["rows"]]
    assert len(files)==10 and len(rows)==184
    report = summarize(rows)
    if recovery:
        report["guarded_over"] = [sum(r["peaks"][j]>LIMIT for r in rows) for j in range(3)]
    if not repair:
        assert report["geo"]["over"]==46 and report["old"]["over"]==10
    save(out/"summary.json",report)
    save(out/"manifest.json",dict(files=files,config=digest(out/"config.json"),
                                   summary=digest(out/"summary.json")))
    print(report)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination",type=Path)
    cli.add_argument("--repair",help="SHA256 of the converged sample manifest")
    cli.add_argument("--workers",type=int,default=6)
    cli.add_argument("--recovery",type=float,choices=(0.,.05),default=0.)
    args = cli.parse_args()
    main(args.destination.resolve(),args.repair,args.workers,args.recovery)
