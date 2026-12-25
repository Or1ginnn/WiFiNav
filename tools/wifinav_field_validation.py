"""Cross-AP and spatially held-out checks for empirical indoor coverage."""
import argparse
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path

import numpy as np

from wifinav_campus_holdout import SCREENS, condition, edges
from wifinav_coverage_checks import confusion, longest
from wifinav_rss_holdout import room_data
from wifinav_screen_probes import disk


# Approximate segments digitised from CampusRSSI/floor-plan.png, in metres.
# Segments in the same row represent one obstacle (e.g. a concrete pillar).
def rectangle(x0, x1, y0, y1):
    return [((x0,y0),(x1,y0)), ((x1,y0),(x1,y1)), ((x1,y1),(x0,y1)), ((x0,y1),(x0,y0))]


def segment(k, a, lo, hi):
    return [(lo,a),(hi,a)] if k else [(a,lo),(a,hi)]


PLANS = {
    "freeObs_9.6x9.9": ((9.6,9.9), [rectangle(1.22,2.37,7.62,8.79)]),
    "lowObs_6.6x9.9": ((6.6,9.9), [[((4.2,0),(4.2,4.4))], [((4.2,5.6),(4.2,9.9))]]),
    "mediumObs_9.9x9.9": ((9.9,9.9), [
        *[[segment(*s)] for s in [(1,3.0,0,1.35),(0,1.35,3,5.7),(1,5.7,0,8.4),
                                  (0,2.7,3,5.7),(1,3.0,3.5,5.2),(0,5.2,3,5.7),
                                  (1,3.0,5.95,7.1),(0,8.4,4.5,5.7),
                                  (1,8.4,0,8.4),(0,1.35,5.7,8.4),
                                  (0,8.4,6.55,8.65),(0,8.4,9.35,9.9)]],
        [((7.1,3.0),(8.4,4.5))],
        rectangle(0,.9,8.4,9.9), rectangle(4.0,5.35,0,.9), rectangle(7.0,8.85,0,.9)
    ]),
    "highObs_10.8x12": ((10.8,12.), [[segment(*s[:4])] for s in SCREENS]),
}

GEOMETRIES = ("distance","hard","partial")
MODES = ("distance","hard","partial","distance_residual","partial_residual","partial_draw")


def paths(source, xy, frequency, count=192):
    dx = xy - source
    d = np.linalg.norm(dx,axis=1)
    tangent = dx[:,[1,0]]*np.array([1.,-1.])/d[:,None]
    scale = np.sqrt(d*299792458./frequency)[:,None]*tangent
    shift = scale[:,None,:]*np.r_[0.,disk(count)[:,0]][None,:,None]
    return [source + t*dx[:,None,:]+np.sqrt(t*(1-t))*shift for t in (0.,.2,.5,.8,1.)]


def crosses(a,b,c,d):
    """Strict crossing. Tangency at a sampled pivot counts on the outgoing side."""
    v, w = b-a, np.asarray(d)-c
    q = np.asarray(c)-a
    cross = lambda x,y: x[...,0]*y[...,1]-x[...,1]*y[...,0]
    determinant = cross(v,w)
    den = np.where(abs(determinant)>1.e-10,determinant,1.)
    t,u = cross(q,w)/den,cross(q,v)/den
    return (abs(determinant)>1.e-10)&(t>=0.)&(t<1.)&(u>=0.)&(u<=1.)


def features(source, xy, obstacles, frequency=2.4e9):
    path = paths(source,xy,frequency)
    n = np.zeros((len(xy),path[0].shape[1]),dtype=int)
    for obstacle in obstacles:
        hit = np.zeros(n.shape,dtype=bool)
        for c,d in obstacle:
            for a,b in zip(path,path[1:]):
                hit |= crosses(a,b,c,d)
        n += hit
    dist = np.linalg.norm(xy-source,axis=1)
    return np.column_stack((np.ones(len(xy)),-10*np.log10(dist),-n[:,0],-n[:,1:].mean(axis=1)))


def regression(x,y):
    """Constrain distance exponent and average wall loss to be nonnegative."""
    best = None
    for size in range(x.shape[1]):
        for idx in combinations(range(1,x.shape[1]),size):
            ix = (0,*idx)
            w = np.linalg.lstsq(x[:,ix],y,rcond=None)[0]
            if (w[1:]<0.).any():
                continue
            err = np.mean((x[:,ix]@w-y)**2)
            if best is None or err < best[0]:
                pars = np.zeros(x.shape[1])
                pars[list(ix)] = w
                best = err,pars
    return best[1]


def score(y,p,th=-75.):
    delta = p-y
    return dict(mae=float(abs(delta).mean()),bias=float(delta.mean()),
                p95=float(np.percentile(abs(delta),95)),within5=float((abs(delta)<=5).mean()),
                weak=confusion(y<th,p<th))


def campus_data(root, room):
    dims,walls = PLANS[room]
    root = root/room
    ap = np.loadtxt(root/"aploc.csv",delimiter=",")
    a = np.loadtxt(root/"nodeloc_ss.csv",delimiter=",",skiprows=1)
    assert a.shape[1] == len(ap)+6
    xy=a[:,4:6]
    raw = a[(xy>=0.).all(axis=1)&(xy<=dims).all(axis=1)]
    rows = np.unique(raw,axis=0)
    xy,ix,n = np.unique(rows[:,4:6],axis=0,return_inverse=True,return_counts=True)
    ix = ix.ravel()
    selected = n>=10
    med = np.array([np.median(rows[ix==j,6:],axis=0) for j in np.flatnonzero(selected)])
    xy = xy[selected]
    out = []
    for j,source in enumerate(ap):
        y = med[:,j]
        good = (np.linalg.norm(xy-source,axis=1)>1.)&np.isfinite(y)&(y<0.)&(y>=-110.)
        points = xy[good]
        out.append((points,features(source,points,walls),y[good]))
    return out,dict(raw=len(raw),distinct=len(rows),positions=len(xy),aps=len(ap))


def covariance(xy, var, span):
    d = np.linalg.norm(xy[:,None,:]-xy[None,:,:],axis=2)
    return var*np.exp(-d/span)


def train_means(train):
    dx, y = map(np.concatenate,zip(*[(x,y) for _,x,y in train]))
    which = ([0,1],[0,1,2],[0,1,3])
    return [(col,regression(dx[:,col],y)) for col in which]


def residual_params(train, model, step=.3):
    col,w = model
    sse = []
    adj = []
    for xy,x,y in train:
        residual = y-x[:,col]@w
        sse.extend(residual)
        i,j = edges(xy)
        adj.extend(residual[i]-residual[j])
    var = np.mean(np.square(sse))
    rho = np.clip(1-np.mean(np.square(adj))/(2*var),.01,.99)
    return float(var),float(-step/np.log(rho))


def line_indices(xy,walls):
    """Straight cardinal profiles with no mapped wall crossed and no grid gap."""
    g = np.rint(xy/.3).astype(int)
    np.testing.assert_allclose(xy,g*.3,rtol=0,atol=1.e-6)
    for k in (0,1):
        for fixed in np.unique(g[:,1-k]):
            ids = np.flatnonzero(g[:,1-k]==fixed)
            ids = ids[np.argsort(g[ids,k])]
            a,b = xy[ids[:-1]],xy[ids[1:]]
            cut = np.diff(g[ids,k])!=1
            for wall in walls:
                for c,d in wall:
                    cut |= crosses(a,b,c,d) | crosses(b,a,c,d)
            for group in np.split(ids,np.flatnonzero(cut)+1):
                if len(group)>=8:
                    yield group


def evaluate_campus(room, data):
    blocks,info = data
    _,walls = PLANS[room]
    # Fixed 2x2 bins, split in the middle of the dimensions. No target-region
    # data from ANY AP enter the held-region fits or their covariances.
    centre = np.asarray(PLANS[room][0])/2
    quadrant = lambda xy: 2*(xy[:,0]>=centre[0])+(xy[:,1]>=centre[1])
    def take(block, mask):
        return tuple(a[mask] for a in block)
    rng = np.random.default_rng(86)
    table=defaultdict(list)
    line_table=defaultdict(list)
    variations=[]
    for held,(xy,x,y) in enumerate(blocks):
        train=[b for j,b in enumerate(blocks) if j!=held]
        models=train_means(train)
        const=[x[:,col]@w for col,w in models]
        table["held_ap"].append(np.column_stack([y,*const]))
        g=np.rint(xy/.30).astype(int)
        anchor=(g%2==0).all(axis=1)
        var,L = residual_params(train,models[2])
        cov=covariance(xy,var,L)
        # Independent 32 draws, used only for marginal spatial variation.
        sim=const[2][:,None]+np.linalg.cholesky(cov)@rng.normal(size=(len(y),32))
        a,b=edges(xy)
        variations.append((abs(y[a]-y[b]),abs(const[2][a]-const[2][b]),abs(sim[a]-sim[b]).ravel()))
        vd,Ld = residual_params(train,models[0])
        calibrated=condition(const[2],cov,anchor,y[anchor])[0]
        dist=condition(const[0],covariance(xy,vd,Ld),anchor,y[anchor])[0]
        table["sparse_anchors"].append(np.column_stack([y[~anchor],*[a[~anchor] for a in const],dist,calibrated,sim[~anchor,0]]))
        cal=const[2].copy()
        cal[~anchor]=calibrated
        for ids in line_indices(xy,walls):
            line_table["all"].append([longest(z[ids])>=7 for z in [y,*const]])
            if not anchor[ids].any():
                line_table["no_anchor"].append([longest(z[ids])>=7 for z in [y,*const,cal]])
        for area in range(4):
            region=quadrant(xy)==area
            if not region.any():
                continue
            restricted=[take(b,quadrant(b[0])!=area) for b in train]
            mean_models=train_means(restricted)
            pred=[x[:,col]@w for col,w in mean_models]
            table["held_ap_and_region"].append(np.column_stack([y[region],*[p[region] for p in pred]]))
            # Same anchor grid as before, but no anchor anywhere in the target quadrant.
            keep=anchor&~region
            use=region|keep
            local=[]
            for k in (0,2):
                v,l=residual_params(restricted,mean_models[k])
                local.append(condition(pred[k][use],covariance(xy[use],v,l),keep[use],y[keep])[0])
            table["held_region_anchors"].append(np.column_stack([y[region],*[s[region] for s in pred],*local]))
    out={}
    for k,arr in table.items():
        y,*c=np.concatenate(arr).T
        out[k]={tag:score(y,p) for tag,p in zip(MODES,c)}
    for k,arr in line_table.items():
        y,*c=np.asarray(arr).T
        out[k]={tag:confusion(y,p) for tag,p in zip((*GEOMETRIES,"partial_residual"),c)}
    out["adjacent"]={name:np.percentile(np.concatenate(xs),[50,95]).tolist()
                    for name,xs in zip(("measured","partial","partial_draws"),zip(*variations))}
    return info|out

def transfer_campus(all_rooms):
    """Fit on three full layout areas and evaluate on the fourth."""
    results={}
    for room, (blocks, _) in all_rooms.items():
        train=[b for k,(items,_) in all_rooms.items() if k!=room for b in items]
        fit=train_means(train)
        var,scale=residual_params(train,fit[2])
        groups=[]
        for xy,x,y in blocks:
            pred=[x[:,col]@w for col,w in fit]
            anchors=(np.rint(xy/.30).astype(int)%2==0).all(axis=1)
            # Only this alternative gets measured points from the test area.
            cal,_=condition(pred[2],covariance(xy,var,scale),anchors,y[anchors])
            groups.append(np.column_stack([y[~anchors],*[a[~anchors] for a in pred],cal]))
        truth,*values=np.concatenate(groups).T
        results[room]={key:score(truth,p) for key,p in zip((*GEOMETRIES,"partial_local"),values)}
    return results


def evaluate_5ghz(root):
    ap,sx,sy,x,y,rss,dist=room_data(root)
    keep=dist>1.
    ap,sx,sy,x,y,rss,dist=[a[keep] for a in (ap,sx,sy,x,y,rss,dist)]
    xy=np.column_stack((x,y))
    g=np.rint(xy/np.array([.80,.74])).astype(int)
    anchors=(g%2==0).all(axis=1)
    design=np.column_stack((np.ones(len(xy)),-10*np.log10(dist)))
    # Entire rectangular tiles, with matched partitions across both APs.
    area=(x>=10).astype(int)+(x>=20)+3*(y>=11.10)
    reports=defaultdict(list)
    for tx in (1,2):
        is_ap=ap==tx
        for district in np.unique(area):
            inz=area==district
            target=is_ap&inz
            if not target.any():
                continue
            # A never-seen AP AND location tile. The same geometry-only means
            # are compared against local and outside-tile conditional models.
            train=(~is_ap)&(~inz)
            coef=regression(design[train],rss[train])
            mu=design@coef
            residual=rss[train]-mu[train]
            a,b=np.triu_indices(train.sum(),1)
            dd=np.linalg.norm(xy[train][a]-xy[train][b],axis=1)
            gamma=.5*(residual[a]-residual[b])**2
            empirical=[]
            for lo in np.arange(.5,8.,.5):
                mask=(dd>=lo)&(dd<lo+.5)
                if mask.sum()>=10:
                    empirical.append((dd[mask].mean(),gamma[mask].mean()))
            z,v=np.asarray(empirical).T
            fits=[]
            for lengthscale in np.geomspace(.4,10,100):
                var=np.column_stack([np.ones(len(z)),1-np.exp(-z/lengthscale)])
                w=regression(var,v)
                if w[0]<0.:
                    w=np.array([0.,max(0.,np.dot(var[:,1],v)/np.sum(var[:,1]**2))])
                fits.append((np.mean((var@w-v)**2),lengthscale,*w))
            _,scale,nugget,variance=min(fits)
            for label,seen,query in [
                    ("held_region_anchors",is_ap&anchors&(~inz),target&(~anchors)),
                    ("sparse_anchors",is_ap&anchors,target&(~anchors))]:
                use=seen|query
                cov=covariance(xy[use],variance,scale)+(nugget+1.e-6)*np.eye(use.sum())
                pred,_=condition(mu[use],cov,seen[use],rss[seen])
                reports[label].append(np.column_stack((rss[query],mu[query],pred)))
            reports["held_ap_and_region"].append(np.column_stack((rss[target],mu[target])))
    result={}
    for key,parts in reports.items():
        y,*c=np.concatenate(parts).T
        result[key]={m:score(y,p)|{"weak67":confusion(y<-67.,p<-67.)}
                     for m,p in zip(("distance","distance_residual"),c)}
    return dict(n=len(xy),ap=2,range_dbm=[float(rss.min()),float(rss.max())],
                weak75=int((rss<-75.).sum()),**result)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("campus_root", type=Path)
    p.add_argument("mendeley_root", type=Path)
    p.add_argument("--room",choices=list(PLANS))
    args=p.parse_args()
    rooms=[args.room] if args.room else PLANS
    all_rooms={r:campus_data(args.campus_root,r) for r in rooms}
    out=dict(campus={r:evaluate_campus(r,data) for r,data in all_rooms.items()},
             five_ghz=evaluate_5ghz(args.mendeley_root))
    if len(all_rooms)==4:
        out["transfer"]=transfer_campus(all_rooms)
    print(json.dumps(out,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
