"""Leave one transmitter out on CampusRSSI High-Obs (Yoon et al., You et al.).

Approximate interior partitions digitised from floor-plan.png. No height,
thickness or furniture parameters are fit from the test AP.
"""
import json
from pathlib import Path
import sys

import numpy as np
from wifinav_screen_probes import disk


# Normal axis, intercept, tangential interval, class (hall boundary or partition).
SCREENS = [
    (0, 8.4, 0, 12, 0), (1, 6.3, 0, 8.4, 1),
    (0, 2.4, 3.4, 6.3, 1), (0, 5.2, 3.4, 6.3, 1),
    (1, 3.4, 0, 1.3, 1), (1, 3.4, 2.4, 4.3, 1), (1, 3.4, 5.2, 7.4, 1),
    (1, 2.0, 0, 1.4, 1), (1, 2.0, 2.4, 3.7, 1), (1, 2.0, 4.7, 6.0, 1),
    (0, 2.4, 0, 2.0, 1), (0, 4.7, 0, 2.0, 1), (0, 6.9, 0, 2.0, 1)
]


def wall_features(source, xy):
    d = np.linalg.norm(xy-source,axis=1)
    lateral = (xy-source)[:,[1,0]] * np.array([1.,-1.])/d[:,None]
    displacement = (np.sqrt(d*299792458/2.4e9)[:,None]*lateral)[:,None,:]
    # For vertical walls of unknown height use horizontal projections of
    # the disk probes. Hit each thin screen at most once per probe.
    shift = displacement*np.r_[0.,disk(192)[:,0]][None,:,None]
    path = [source + t*(xy[:,None,:]-source)+np.sqrt(t*(1-t))*shift
            for t in (0.,.2,.5,.8,1.)]
    feats = np.zeros((len(xy),193,2))
    for k,c,low,high,kind in SCREENS:
        hit = np.zeros(shift.shape[:2],bool)
        for a,b in zip(path,path[1:]):
            cross = (a[:,:,k] < c) != (b[:,:,k] < c)
            t = (c-a[:,:,k])/np.where(cross,b[:,:,k]-a[:,:,k],1.)
            y = a[:,:,1-k]+t*(b[:,:,1-k]-a[:,:,1-k])
            hit |= cross & (y>=low) & (y<=high)
        feats[:,:,kind] += hit
    return np.column_stack((np.ones(len(d)), -10*np.log10(d),-feats[:,0],-feats[:,1:].mean(axis=1)))


def edges(xy):
    """Cardinal 30 cm pairs per AP. Proximity does not imply traversability."""
    grid = np.rint(xy/.3).astype(int)
    np.testing.assert_allclose(grid*.3,xy,rtol=0,atol=1.e-6)
    lookup = {tuple(p):i for i,p in enumerate(grid)}
    assert len(lookup)==len(grid)
    return np.array([(i,lookup[v]) for i,(x,y) in enumerate(grid)
                     for v in ((x+1,y),(x,y+1)) if v in lookup],dtype=int).reshape(-1,2).T


def adjacent_summary(a):
    return dict(n=len(a),median=float(np.median(a)),p95=float(np.percentile(a,95)),
                ge10=int((a>=10).sum()))


def fit_shadow(blocks, cols, graph, held):
    """Use only the other transmitters to estimate marginal and lag-1 variance."""
    train = [i for i in range(len(blocks)) if i!=held]
    x,y = [np.concatenate(z) for z in zip(*(blocks[i] for i in train))]
    coef = np.linalg.lstsq(x[:,cols],y,rcond=None)[0]
    diff = []
    for a in train:
        design,r = blocks[a]
        e = r-design[:,cols]@coef
        u,v = graph[a]
        diff.extend(e[u]-e[v])
    var = np.mean((y-x[:,cols]@coef)**2)
    rho = np.clip(1-np.mean(np.square(diff))/(2*var),.01,.99)
    return coef,var,-.30/np.log(rho)


def condition(mean, cov, anchors, readings):
    """Return conditional means/variances only at unmeasured sites."""
    cross = cov[~anchors][:,anchors]
    weights = np.linalg.solve(cov[anchors][:,anchors],cross.T).T
    mu = mean[~anchors]+weights@(readings-mean[anchors])
    var = np.diag(cov)[~anchors]-np.sum(weights*cross,axis=1)
    assert np.all(var>0.)
    return mu,var


def weak_scores(rows):
    from math import erfc
    y,mu,var = np.concatenate(rows).T
    event = y < -75
    p = np.array([.5*erfc(x) for x in (mu+75)/np.sqrt(2*var)])
    out = dict(n=len(event),weak=int(event.sum()),expected=float(p.sum()),
               mae=float(abs(mu-y).mean()),brier=float(((event-p)**2).mean()),
               binary_brier=float(np.mean(event!=(mu < -75))))
    for name,alert in (('median',mu < -75),('p10',p>=.10)):
        tp = int(sum(event&alert))
        out[name] = dict(tp=tp,fp=int(sum(alert))-tp,fn=int(sum(event))-tp)
    return out


def uncertainty(blocks, graph, locations, previews):
    # Pilot only. 30 cm spatial samples do not resolve sub-grid variations.
    rng = np.random.default_rng(86)
    cols = [0,1,4,5]
    raw,matched,sparse,params,sim_edges = [],[],[],[],[]
    total = np.zeros(64,dtype=int)
    for j,(x,y) in enumerate(blocks):
        coef,var,scale = fit_shadow(blocks,cols,graph,j)
        params.append(dict(test_ap=j,variance_db2=float(var),range_m=float(scale)))
        xy = locations[j]
        mu = x[:,cols]@coef
        cov = var*np.exp(-np.linalg.norm(xy[:,None,:]-xy[None,:,:],axis=2)/scale)
        sim = mu[:,None]+np.linalg.cholesky(cov)@rng.normal(size=(len(mu),len(total)))
        i,k = graph[j]
        sim_edges.append(abs(sim[i]-sim[k]))
        total += (sim < -75).sum(0)
        row = np.column_stack((y,mu,np.diag(cov)))
        raw.append(row)
        # A separate experiment, now reveal a fixed subset of target AP sites.
        anchor = (np.rint(xy/.30).astype(int)%2==0).all(axis=1)
        cm,cv = condition(mu,cov,anchor,y[anchor])
        # Local visual comparison only, never part of a model input.
        if previews is not None:
            calibrated = y.copy()
            calibrated[~anchor] = cm
            samples = np.column_stack((np.rint(xy/.30),y,mu,sim[:,0],calibrated,anchor))
            previews.append(samples.round(4).tolist())
        matched.append(row[~anchor])
        sparse.append(np.column_stack((y[~anchor],cm,cv)))
    return dict(no_target=weak_scores(raw),restricted=weak_scores(matched),
                with_target=weak_scores(sparse),params=params,draws=len(total),
                draws_weak_q05_q50_q95=np.percentile(total,[5,50,95]).tolist(),
                draws_adjacent=adjacent_summary(np.concatenate(sim_edges).ravel()))


def run(folder, local_view=None):
    folder = folder/"highObs_10.8x12"
    anchors = np.loadtxt(folder/"aploc.csv", delimiter=",")
    rows = np.loadtxt(folder/"nodeloc_ss.csv",delimiter=",",skiprows=1,usecols=range(4,16))
    keep = ((rows[:,0]>=0)&(rows[:,0]<=10.8)&(rows[:,1]>=0)&(rows[:,1]<=12))
    points,ix,n = np.unique(rows[keep,:2],axis=0,return_inverse=True,return_counts=True)
    ix = ix.ravel()
    values = rows[keep,2:]
    assert np.all(values<0) and len(anchors)==10
    med = np.array([np.median(values[ix==k],axis=0) for k in range(len(n))])
    blocks,adj,truth,locations = [],[],[],[]
    for j,site in enumerate(anchors):
        good = (n>=10)&(np.linalg.norm(points-site,axis=1)>1.)
        x = wall_features(site,points[good])
        blocks.append((x,med[good,j]))
        i,k = edges(points[good])
        adj.append((i,k))
        locations.append(points[good])
        truth.extend(abs(med[good,j][i]-med[good,j][k]))
    out = dict(rows=len(rows),outside=int(sum(~keep)),positions=int(sum(n>=10)),measured=adjacent_summary(np.array(truth)))
    for key,cols in dict(distance=[0,1],hard=[0,1,2,3],soft=[0,1,4,5]).items():
        errors,folds,deltas = [],[],[]
        tp,fp,fn = 0,0,0
        for j,(x,y) in enumerate(blocks):
            train = [v for k,v in enumerate(blocks) if k!=j]
            a,b = [np.concatenate(group) for group in zip(*train)]
            coef = np.linalg.lstsq(a[:,cols],b,rcond=None)[0]
            pred = x[:,cols]@coef
            i,k = adj[j]
            deltas.extend(abs(pred[i]-pred[k]))
            tp += int(((y < -75)&(pred < -75)).sum())
            fp += int(((y >= -75)&(pred < -75)).sum())
            fn += int(((y < -75)&(pred >= -75)).sum())
            e = pred-y
            errors.extend(e)
            folds.append(dict(ap=j,n=len(y),mae=float(np.mean(abs(e))),coef=coef.tolist()))
        e = np.array(errors)
        out[key]=dict(n=len(e),mae=float(abs(e).mean()),rmse=float(np.sqrt((e**2).mean())),
                      p95=float(np.percentile(abs(e),95)),folds=folds,
                      adjacent=adjacent_summary(np.array(deltas)),weak=dict(tp=tp,fp=fp,fn=fn))
    views = [] if local_view else None
    out['uncertainty'] = uncertainty(blocks,adj,locations,views)
    if local_view:
        local_view.write_text(json.dumps(dict(ap=anchors.tolist(),grids=views),allow_nan=False))
    return out


if __name__=="__main__":
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]) if len(sys.argv)>2 else None),indent=2,allow_nan=False))
