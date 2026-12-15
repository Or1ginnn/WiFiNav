"""Shortest walk under a cap on each consecutive low-RSSI interval."""
import math
from heapq import heappop, heappush

LIMIT = 2.
PRECISION = .0001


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


def connect(graph, a, b, parts):
    d, pre, post, peak, whole = segment(parts)
    graph[a].append((b,d,pre,post,peak,whole))
    graph[b].append((a,d,post,pre,peak,whole))


def search(graph, start, goal, cap, coords=None, existence=False):
    """A shorter arrival can have a longer uninterrupted outage.

    Retain every nondominated (distance, severe tail) pair. For feasibility
    alone the smaller tail always dominates, independently of distance.
    """
    best = {start:{0.:0.}}
    labels = [(start,0.,0.,-1)]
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
        for v,d,pre,post,peak,whole in graph[u]:
            if peak > cap or tail+pre > cap:
                continue
            end = tail+d if whole else post
            price = cost+d
            front = best.setdefault(v,{})
            if any(t<=end and (existence or c<=price) for t,c in front.items()):
                continue
            for t in list(front):
                if end<=t and (existence or price<=front[t]):
                    del front[t]
            front[end] = price
            priority = end if existence else price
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
