"""Radio-aware route references on a finite graph with an independent cost check."""
import argparse
from pathlib import Path
import math
import numpy as np

from wifinav_v2_train import load, save, commit, digest
from solve_objectnav_rssi_graph import navigation_mesh_path, shortcut_pairs, GRID_M
from check_objectnav_graph_optimum import independent_cost
from connectivity_vln.benchmark.constrained_route import lexicographic_route

STEPS = (.01875, .0375)


class Field:
    """Nearest sampled walkable cell. No propagation path is a distinct outage, never a dBm label."""
    def __init__(self, path, info):
        from scipy.spatial import cKDTree
        if digest(path) != info["sha256"]:
            raise ValueError("Channel file changed")
        with np.load(path) as data:
            self.tree = cKDTree(data["xyz"][:,[0,2]])
            self.db = data["clean"]

    def values(self, xyz):
        gap, idx = self.tree.query(np.ascontiguousarray(xyz[:,[0,2]]))
        return self.db[idx], gap


def samples(points, edges, step):
    pairs = np.array(edges, dtype=int)
    begin = points[pairs[:,0]]
    vector = points[pairs[:,1]]-begin
    lengths = np.linalg.norm(vector,axis=1)
    count = np.maximum(1,np.ceil(lengths/step).astype(int))
    owner = np.repeat(np.arange(len(count)),count)
    offsets = count.cumsum()-count
    t = (np.arange(len(owner))-offsets[owner]+.5)/count[owner]
    mid = begin[owner]+vector[owner]*t[:,None]
    return mid, lengths/count, offsets, count


def prices(field, points, edges, step):
    mid, length, starts, count = samples(points,edges,step)
    db, _ = field.values(mid)
    unit = np.ceil(length*1e6).astype(np.int64)
    cost = [np.add.reduceat((np.isnan(db)|(db<limit)).astype(np.int64),starts)*unit
            for limit in (-75,-67)]
    return list(zip(cost[0].tolist(),cost[1].tolist(),(unit*count).tolist()))


def profile(field, nodes, step):
    edges = [(i,i+1) for i in range(len(nodes)-1)]
    mid,length,_,count = samples(nodes,edges,step)
    dist = np.repeat(length,count)
    values,gap = field.values(mid)
    endpoints, endpoint_gap = field.values(nodes[[0,-1]])
    missing = np.isnan(values)
    severe = (values<-75) | missing
    weak = (values<-67) | missing
    runs = np.flatnonzero(np.diff(np.r_[False,severe,False])).reshape(-1,2)
    longest = max([float(dist[a:b].sum()) for a,b in runs] or [0.])
    known = (values<-67) & (dist>0)
    mean = float(np.average(values[known],weights=dist[known])) if known.any() else None
    return dict(length=float(dist.sum()),severe=float(dist[severe].sum()),weak=float(dist[weak].sum()),
                longest=longest, no_path=float(dist[missing].sum()),weak_mean=mean,
                max_cell_gap=float(max(gap.max(),endpoint_gap.max())),
                endpoints=[None if np.isnan(x) else float(x) for x in endpoints],
                counts=count.tolist(),samples=[None if np.isnan(x) else round(float(x),4) for x in values])


def solve(n, edges, costs, start, end, check=True):
    neighbors=[[] for _ in range(n)]
    for i,(a,b) in enumerate(edges):
        neighbors[a].append((b,i))
        neighbors[b].append((a,i))
    path,cost = lexicographic_route(neighbors,costs,start,end)
    if check and independent_cost(n,edges,costs,start,end) != cost:
        raise ValueError("Independent solver disagrees")
    return [start]+[v for _,v,_ in path],cost


def legal(finder, p, q, floor, tol):
    for x,y in ((p,q),(q,p)):
        end = finder.try_step_no_sliding(x,y)
        if not np.isfinite(end).all() or math.hypot(end[0]-y[0],end[2]-y[2])>.01:
            return False
    # A successful step and on-floor samples alone do not imply that
    # NavMesh routing can traverse the chord at its Euclidean cost.
    from audit_objectnav_benchmark import physical_check
    try:
        physical_check(finder,[p.tolist(),q.tolist()],floor,tol)
    except ValueError:
        return False
    return True


def floor_graph(finder, floor, tol, field):
    from connectivity_vln.navigation.weighted_planner import NavmeshRiskPlanner
    planner = NavmeshRiskPlanner(finder,floor,resolution=GRID_M,floor_tolerance=tol)
    points = planner.positions.astype(float)
    edges = [(i,j) for i,links in enumerate(planner.edges) for j,_ in links
             if j>i and legal(finder,points[i],points[j],floor,tol)]
    costs = {step:prices(field,points,edges,step) for step in STEPS}
    return planner,edges,costs


def native_chain(native, check):
    """Densify only if all resulting segments pass the same native geometry check."""
    local, retained = [], []
    for i,(a,b) in enumerate(zip(native,native[1:])):
        points = np.linspace(a,b,max(1,math.ceil(math.dist(a,b)/.3))+1)
        try:
            check(points.tolist())
        except ValueError:
            # Habitat can route a full edge yet reject a projected interior endpoint.
            # Re-test the original segment, never bypass the geometry check.
            if len(points)==2:
                raise
            check([a.tolist(),b.tolist()])
            retained.append(i)
            points = [a,b]
        local.extend(points[:-1])
    local.append(native[-1])
    return local, retained


def task_graph(finder, floor, tol, field, graph, task):
    from audit_objectnav_benchmark import physical_check
    planner, shared, base = graph
    native = np.array(task["native"])
    local, retained = native_chain(native,lambda pts: physical_check(finder,pts,floor,tol))
    start = len(planner.positions)
    points = np.vstack((planner.positions,local))
    end = len(points)-1
    native_edges = [(i,i+1) for i in range(start,end)]
    extra = list(native_edges)
    for i in range(start,end+1):
        for j,_ in planner._attach(points[i].astype(np.float32)):
            if legal(finder, points[i],points[j],floor,tol):
                extra.append((i,j))
    # Add physically verified straight links on the first two solutions.
    known = set(tuple(sorted(pair)) for pair in shared+extra)
    for _ in range(2):
        costs = base[STEPS[0]]+prices(field,points,extra,STEPS[0])
        path,_ = solve(len(points),shared+extra,costs,start,end,False)
        added = 0
        for a,b in shortcut_pairs(points[path],start_stride=1,final=True):
            pair = tuple(sorted((path[a],path[b])))
            if pair not in known:
                known.add(pair)
                if legal(finder,points[pair[0]],points[pair[1]],floor,tol):
                    extra.append(pair)
                    added += 1
        if not added:
            break
    results = []
    for step in STEPS:
        additional = prices(field,points,extra,step)
        path,cost = solve(len(points),shared+extra,base[step]+additional,start,end)
        baseline = tuple(map(int,np.sum(additional[:len(native_edges)],axis=0)))
        assert cost <= baseline
        if cost == baseline:
            path=list(range(start,end+1))
        route = points[path]
        physical_check(finder,route.tolist(),floor,tol)
        assert np.array_equal(route[[0,-1]],native[[0,-1]])
        geo = profile(field,points[start:],step)
        radio = profile(field,route,step)
        for p,c in ((geo,baseline),(radio,cost)):
            for k,x in zip(("severe","weak","length"),c):
                assert -1e-7 <= x/1e6-p[k] <= len(p["samples"])*1.001e-6
        results.append(dict(step=step, path=path, objective=cost, baseline=baseline,
                            geo=geo, radio=radio))
    return dict(local=points[start:].tolist(),edges=extra,solutions=results,retained_native=retained)


def main(batch,out,scene):
    import habitat_sim
    radio = load(batch/f"{scene}.radio.json")
    source = batch/f"{scene}.geometry.json"
    assert digest(source) == radio["geometry_sha"]
    g = load(source)
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(g)))
    tol=g["config"]["floor_tolerance_m"]
    result = dict(commit=commit(),radio_sha=digest(batch/f"{scene}.radio.json"),floors={},tasks={})
    for fid,f in g["floors"].items():
        field = Field(batch/f"{scene}.{fid}.npz",radio["floors"][fid])
        floor = f["y"]
        graph = floor_graph(finder,floor,tol,field)
        result["floors"][fid] = dict(points=graph[0].positions.tolist(),edges=graph[1])
        for t in g["tasks"]:
            if t["floor"]!=fid:
                continue
            result["tasks"][t["source_row"]] = task_graph(finder,floor,tol,field,graph,t)
            print(scene,fid,t["source_row"],flush=True)
    save(out/f"{scene}.routes.json",result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("radio",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("scene")
    args=p.parse_args()
    main(args.radio,args.out,args.scene)
