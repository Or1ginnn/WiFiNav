"""Check metric compatibility before accepting a reference, including the saved-file audit."""
import math
import numpy as np

from wifinav_spatial import pieces, score


def forward_run(xz, reset=.05):
    """Sensitivity check only. Credit a bend if no two legs point backwards."""
    directions=[]
    total=0.
    for step in np.diff(xz,axis=0):
        d=math.hypot(*step)
        if d<1e-10:
            continue
        direction=step/d
        # Longest suffix whose horizontal directions all make angles <= 90 degrees.
        drop=0
        for i,(unit,_) in enumerate(directions):
            if np.dot(direction,unit)<-1e-8:
                drop=i+1
        if drop:
            directions=directions[drop:]
            total=math.fsum(s for _,s in directions)
        total+=d
        directions.append((direction,d))
        if total>=reset-1e-10:
            return True
    return False


def bend_peak(parts,db):
    """Allow a continuous, non-reversing 5 cm turn as an additional way to recover."""
    pts,ids,d=parts
    since=best=0.
    start=None
    gap=0.
    for i,bad in enumerate(db[ids]<-75):
        if bad:
            if start is not None:
                if gap>=.05-1e-10 and (math.dist(pts[start],pts[i])>=.05-1e-10
                        or forward_run(pts[start:i+1])
                        or any(math.dist(p,q)>=.05-1e-10 for j,p in enumerate(pts[start:i])
                               for q in pts[start+j+1:i+1])):
                    since=0.
                else:
                    since+=gap
            since+=d[i]
            best=max(best,since)
            start=None
            gap=0.
        elif since:
            if start is None:
                start=i
            gap+=d[i]
    return float(best)


def accept(result, spatial):
    """Never promote a walk with repeated nodes or unresolved spatial feasibility."""
    if len(result['path'])!=len(result['route']) or len(set(result['path']))!=len(result['path']):
        raise ValueError('repeated or missing route node')
    # Overlaid grids may connect different node IDs at exactly the same point.
    # A zero-length join has no recovery credit. A later return is a real cycle.
    coords=[tuple(pt) for pt in result['route']]
    visited=[pt for i,pt in enumerate(coords) if i==0 or pt!=coords[i-1]]
    if len(set(visited))!=len(visited):
        raise ValueError('repeated route coordinate')
    if spatial['verdict']=='unknown':
        raise ValueError('ambiguous spatial feasibility')
    if (result['lo'] is None)!=(spatial['verdict']=='pass'):
        raise ValueError('spatial recovery changes route feasibility')
    if spatial['peak']>result['hi']+1e-9:
        raise ValueError('spatial peak exceeds solver bound')
    return spatial


def verify(field,uncertain,result):
    data=pieces(np.asarray(result['route']),field.tree)
    import wifinav_recovery as recovery
    if result.get('metric')==recovery.METRIC:
        return accept(result,recovery.score(data,field.db,uncertain))
    return accept(result,score(data,field.db,uncertain))
