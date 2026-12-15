"""Shortest walk under a cap on each consecutive low-RSSI interval."""
import math
from heapq import heappop, heappush

LIMIT = 2.
PRECISION = .0001
TICKS_PER_M = 10000


def segment(parts):
    """Length, severe prefix, severe suffix, maximum, entirely severe."""
    length = prefix = tail = peak = 0.
    whole = True
    for db, size in parts:
        if not math.isfinite(size) or size < 0 or not math.isfinite(db):
            raise ValueError("Route requires finite classified intervals")
        if not size:
            continue
        length += size
        if db < -75:
            tail += size
            if whole:
                prefix += size
            peak = max(peak, tail)
        else:
            whole = False
            tail = 0.
    return length, prefix, tail, peak, whole


def connect(graph, a, b, parts, recovery=0.):
    d, pre, post, peak, whole = segment(parts)
    if recovery:
        runs = tuple((db < -75, length) for db,length in parts if length>0)
        graph[a].append((b,d,runs,recovery))
        graph[b].append((a,d,runs[::-1],recovery))
    else:
        graph[a].append((b,d,pre,post,peak,whole))
        graph[b].append((a,d,post,pre,peak,whole))


def advance(state, runs, recovery, cap):
    """Do not count a trailing good gap as an outage until weakness resumes.

    since includes pending good distance. need is the distance still required
    to reset. Smaller values of BOTH are better under every continuation.
    """
    since, need = state
    for severe, d in runs:
        if severe:
            since += d
            if since>cap:
                return None
            need = math.ceil(recovery*TICKS_PER_M)
        elif need:
            # Never earn recovery from cycling between virtually identical
            # nodes of overlapping graphs. Quantize only good-distance credit,
            # conservatively per interval. Keep physical path and outage lengths.
            credit = math.floor(d*TICKS_PER_M)
            if credit>=need:
                since, need = 0., 0.
            else:
                since += d
                need -= credit
    return since, need


def guarded_peak(parts, recovery):
    peak = 0.
    state = (0.,0.)
    for db,d in parts:
        if d>0:
            state = advance(state,[(db < -75,d)],recovery,math.inf)
            if db < -75:
                peak = max(peak,state[0])
    return peak


def dominates(x, y):
    return x[0]<=y[0] and x[1]<=y[1]


def search(graph, start, goal, cap, coords=None, existence=False):
    """A shorter arrival can have a longer uninterrupted outage.

    Retain nondominated distance and outage state. For feasibility alone
    distance can be ignored. A pending recovery can span several edges.
    """
    best = {start:{(0.,0.):0.}}
    labels = [(start,0.,(0.,0.),-1)]
    queue = [(0.,0)]
    while queue:
        _, ix = heappop(queue)
        u, cost, tail, parent = labels[ix]
        if best[u].get(tail) != cost:
            continue
        if u==goal:
            path = []
            while ix != -1:
                path.append(labels[ix][0])
                ix = labels[ix][3]
            return path[::-1], cost
        for edge in graph[u]:
            if len(edge)==4:
                v,d,runs,recovery = edge
                end = advance(tail,runs,recovery,cap)
                if end is None:
                    continue
            else:
                v,d,pre,post,peak,whole = edge
                if peak > cap or tail[0]+pre > cap:
                    continue
                end = (tail[0]+d if whole else post, 0.)
            price = cost+d
            front = best.setdefault(v,{})
            if any(dominates(t,end) and (existence or c<=price) for t,c in front.items()):
                continue
            for t in list(front):
                if dominates(end,t) and (existence or price<=front[t]):
                    del front[t]
            front[end] = price
            priority = end[0] if existence else price
            if coords is not None and not existence:
                priority += math.dist(coords[v],coords[goal])
            labels.append((v,price,end,ix))
            heappush(queue,(priority,len(labels)-1))
    return None


def solve(graph, start, goal, upper, coords=None):
    """If infeasible, bracket the smallest feasible cap, then minimize distance."""
    ans = search(graph,start,goal,LIMIT,coords)
    if ans is not None:
        return ans, None, LIMIT
    lo, hi = LIMIT, upper+1e-9
    if not math.isfinite(hi) or hi<=lo or not search(graph,start,goal,hi,existence=True):
        raise ValueError("No verified fallback route within baseline upper bound")
    while hi-lo > PRECISION:
        mid = .5*(lo+hi)
        if search(graph,start,goal,mid,existence=True):
            hi = mid
        else:
            lo = mid
    return search(graph,start,goal,hi,coords), lo, hi
