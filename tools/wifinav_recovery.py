"""Recovery v2: identical continuous-segment transitions for graph search and replay."""
from collections import Counter
from heapq import heappush, heappop
import math

import numpy as np

from wifinav_spatial import pieces

METRIC = 'span-or-forward-5cm-v2'
COS = math.cos(math.radians(90.01))
RESET = .05 - 1.e-10
EPS = 1.e-9


def recovered(gap):
    # Older prefixes have already been tested. Only the new endpoint can
    # complete a diameter or a non-reversing suffix.
    p = gap[-1]
    if any(math.dist(x,p) >= RESET for x in gap[:-1]):
        return True
    total = 0.
    directions = []
    for i in range(len(gap)-1, 0, -1):
        x,y = gap[i]
        a,b = gap[i-1]
        size = math.hypot(x-a,y-b)
        if size <= 1.e-10:
            continue
        dx,dy = (x-a)/size,(y-b)/size
        if any(dx*u+dy*v < COS for u,v in directions):
            break
        total += size
        if total >= RESET:
            return True
        directions.append((dx,dy))
    return False


def advance(tail, gap, intervals):
    """tail includes the pending good portion. Charge it only on a relapse."""
    maximum = 0.
    for bad,d,start,end in intervals:
        if not d:
            continue
        if bad:
            tail += d
            maximum = max(maximum,tail)
            gap = ()
        elif tail:
            gap = (gap or (start,)) + (end,)
            if recovered(gap):
                tail,gap = 0.,()
            else:
                tail += d
    return tail,gap,maximum


def peak(points, weak, lengths):
    if len(points)!=len(weak)+1 or len(weak)!=len(lengths) or not len(weak):
        raise ValueError('incomplete route')
    if not np.isfinite(points).all() or not np.isfinite(lengths).all() or np.min(lengths)<0:
        raise ValueError('invalid segment')
    return float(advance(0.,(),zip(weak,lengths,points,points[1:]))[2])


def score(parts, db, uncertain):
    points,ids,d = parts
    assert np.isfinite(db[ids]).all() and uncertain.dtype==bool
    bad = db[ids] < -75
    mask = uncertain[ids]
    mid = peak(points,bad,d)
    low,high = (peak(points,bad & ~mask,d),peak(points,bad | mask,d)) if mask.any() else (mid,mid)
    assert low <= mid+EPS and mid <= high+EPS
    return dict(peak=mid, low=low, high=high, length=float(d.sum()), exposed=float(d[bad].sum()),
                verdict='pass' if high<=2+EPS else 'fail' if low>2+EPS else 'unknown')


def bounds(parts, db, mask):
    result = score(parts,db,mask)
    return dict(direct_m=float(parts[2][mask[parts[1]]].sum()),best=result['low'],
                worst=result['high'],sensitive=result['verdict']=='unknown')


def segments(p,q,length,runs):
    """Keep the exact endpoints, including when an edge has several radio cells."""
    if length==0:
        return ()
    a,b = p[0],p[2]
    c,d = q[0],q[2]
    x = a,b
    offset = 0.
    intervals = []
    for i,(bad,step) in enumerate(runs):
        offset += step
        f = offset/length
        y = (c,d) if i+1==len(runs) else (a+f*(c-a),b+f*(d-b))
        intervals.append((bad,step,x,y))
        x = y
    if abs(length-offset)>1.e-8:
        raise ValueError('incomplete edge')
    return intervals


def search(graph, start, goal, cap, points, max_labels=600000, *, prices=None, lower=None):
    """Shortest simple path under a cap. Relax visits, then track every repeated
    node/position of the tentative optimum. Each relaxation includes all legal
    simple paths. Return only when its optimum is itself simple.
    """
    # Optional additive travel prices must not replace physical metres in
    # advance(). lower is an admissible bound on the remaining travel price.
    coords = [tuple(p) for p in points]
    tracked = {}
    while True:
        def flags(u):
            return tracked.get(u,0), tracked.get(coords[u],0)
        node,position = flags(start)
        # A good-only chain shorter in span than the reset may zigzag forever.
        # Record its vertices until reset/relapse. No simple path loses a move.
        initial = start,(),node|position,()
        labels = [(initial,0.,0.,-1)]
        best = {initial:{0.:0.}}
        queue = [(0.,0)]
        while queue:
            _,i = heappop(queue)
            state,tail,cost,parent = labels[i]
            u,gap,visited,chain = state
            if best[state].get(tail)!=cost:
                continue
            if u==goal:
                path = []
                while i!=-1:
                    path.append(labels[i][0][0])
                    i=labels[i][3]
                path.reverse()
                positions=[coords[v] for j,v in enumerate(path) if not j or coords[v]!=coords[path[j-1]]]
                repeated=[v for seq in (path,positions) for v,n in Counter(seq).items() if n>1]
                if not repeated:
                    return path,cost
                for v in repeated:
                    assert v not in tracked
                    tracked[v]=1<<len(tracked)
                break
            for v,d,runs,reset in graph[u]:
                assert reset==.05
                if v==start or v==u:
                    continue
                nbit,pbit = flags(v)
                if visited & nbit or (coords[u]!=coords[v] and visited & pbit):
                    continue
                end,rest,maximum=advance(tail,gap,segments(coords[u],coords[v],d,runs))
                if maximum>cap+EPS:
                    continue
                if rest and not maximum:
                    if v in chain:
                        continue
                    suffix=chain+(v,)
                else:
                    suffix=(v,) if rest else ()
                next_state=v,rest,visited|nbit|pbit,suffix
                weight=d if prices is None else prices[u,v]
                if not math.isfinite(weight) or weight+1.e-10<d:
                    raise ValueError("edge price must cover physical length")
                price=cost+weight
                frontier=best.setdefault(next_state,{})
                if any(t<=end and c<=price for t,c in frontier.items()):
                    continue
                for t,c in list(frontier.items()):
                    if end<=t and price<=c:
                        del frontier[t]
                frontier[end]=price
                if len(labels)>=max_labels:
                    raise RuntimeError('recovery state budget exhausted, no certificate')
                h=math.dist(coords[v],coords[goal]) if lower is None else lower[v]
                heappush(queue,(price+h,len(labels)))
                labels.append((next_state,end,price,i))
        else:
            return None


def solve(graph,start,goal,upper,points):
    answer=search(graph,start,goal,2.,points)
    if answer:
        return answer,None,2.
    lo,hi=2.,upper
    if not hi>lo or not search(graph,start,goal,hi,points):
        raise ValueError('no verified simple upper-bound path')
    while hi-lo>1.e-4:
        mid=(lo+hi)/2
        if search(graph,start,goal,mid,points):
            hi=mid
        else:
            lo=mid
    return search(graph,start,goal,hi,points),lo,hi


def extend(graph, points, field, edges, blocked, recovery):
    from wifinav_chords import cpu_cells
    from wifinav_continuous import connect
    for j in range(0,len(edges),4096):
        batch=[e for e in edges[j:j+4096] if e not in blocked]
        for (a,b),parts in cpu_cells(points,batch,field.tree,field.db).items():
            connect(graph,a,b,parts,recovery)


def task_run(shared,entry,task):
    """Run on the supplied overlay. A verified edge never authorizes another task."""
    from audit_objectnav_benchmark import physical_check
    from wifinav_v2_routes import legal
    from wifinav_v2_route5 import key,measure
    field,mask,finder,rule,y,tol,base,adj,raw,recovery=shared
    points=np.vstack((base,task['local']))
    start,goal=len(base),len(points)-1
    geo,prior=points[start:],points[entry['path']]
    assert np.array_equal(geo[[0,-1]],prior[[0,-1]])
    assert np.array_equal(geo[[0,-1]],np.array(raw['native'])[[0,-1]])
    assert np.array_equal(prior,entry['route']) and raw['spl_reference_m']==entry['reference_m']
    assert rule.is_stop(geo[-1],np.array(raw['verified_viewpoints_xyz']))
    graph=adj.copy()+[[] for _ in geo]
    blocked=set(map(tuple,entry['blocked']))
    more=sorted(set(key(*e) for e in entry['extra'])-blocked)
    for u in {i for e in more+list(blocked) for i in e if i<start}:
        graph[u]=[e for e in graph[u] if key(u,e[0]) not in blocked]
    extend(graph,points,field,more,blocked,recovery)
    certified={key(i,i+1) for i in range(start,goal)}
    certified.update(key(i,j) for i,j in zip(entry['path'],entry['path'][1:]))
    for ref in (geo,prior):
        physical_check(finder,ref.tolist(),y,tol)
    geo_parts=pieces(geo,field.tree)
    gp=score(geo_parts,field.db,mask)['peak']
    op=score(pieces(prior,field.tree),field.db,mask)['peak']
    rejected=[]
    while True:
        (path,cost),lo,cap=solve(graph,start,goal,max(gp,op),points)
        bad=set()
        for u,v in zip(path,path[1:]):
            e=key(u,v)
            if e not in certified:
                if legal(finder,points[u],points[v],y,tol):
                    certified.add(e)
                else:
                    bad.add(e)
        if not bad:
            break
        rejected.extend(sorted(bad))
        for u,v in bad:
            for i,j in ((u,v),(v,u)):
                graph[i]=[e for e in graph[i] if e[0]!=j]
    reverse=search(graph,goal,start,cap,points)
    assert reverse and abs(cost-reverse[1])<1e-7
    if lo is not None:
        assert cap-lo<=1e-4 and search(graph,goal,start,lo,points) is None
    route=points[path]
    physical_check(finder,route.tolist(),y,tol)
    parts=pieces(route,field.tree)
    npk=score(parts,field.db,mask)['peak']
    g,prev,now=[measure(field,ref) for ref in (geo,prior,route)]
    assert abs(cost-now['length'])<1.e-7 and npk<=cap+EPS
    assert (lo is None)==(npk<=2.+EPS)
    return dict(row=entry['row'],category=raw['category'],geo=g,old=prev,new=now,
                peaks=[gp,op,npk],path=path,route=route.tolist(),lo=lo,hi=cap,
                rejected=rejected,repeated=0,metric=METRIC,
                geo_bounds=bounds(geo_parts,field.db,mask),new_bounds=bounds(parts,field.db,mask))
