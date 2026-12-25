"""Compare RSSI fit upgrades while holding out APs and official test points."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

import numpy as np

from wifinav_field_validation import features, regression, score
from wifinav_lidar_rss_validation import WALLS, design as old_office_design, read_archive
from wifinav_rss_holdout import distances
from wifinav_sod_coverage_check import design, records, residual_scale


OFFICE_MODELS = ("partial_existing","glass_separate","glass_and_turn","glass_turn_depth","glass_soft_turn")


def office_design(links):
    x=old_office_design(links)[:,[0,1,3]]
    glass=np.array([features(src,rx.reshape(1,2),[WALLS[3]],mhz*1.e6)[0,3]
                    for _,_,_,src,rx,_,mhz in links])
    src=np.array([r[3] for r in links])
    rx=np.array([r[4] for r in links])
    # The documented branch corridor begins past the 11 m corner.
    # Both turn features are symmetric in the link endpoints.
    bend=(src[:,1]>11.) != (rx[:,1]>11.)
    depth=np.log1p(np.maximum(0.,np.maximum(src[:,1],rx[:,1])-11.))
    u=np.clip((np.column_stack((src[:,1],rx[:,1]))-10.)/2.,0.,1.)
    weight=u*u*(3.-2.*u)
    soft_turn=np.abs(weight[:,0]-weight[:,1])
    x=np.column_stack([x,x[:,2]-glass,glass,-bend.astype(float),-depth*bend,
                       -soft_turn,-depth*soft_turn])
    return {
        "partial_existing":x[:,:3],
        "glass_separate":x[:,[0,1,3,4]],
        "glass_and_turn":x[:,[0,1,3,4,5]],
        "glass_turn_depth":x[:,[0,1,3,4,5,6]],
        "glass_soft_turn":x[:,[0,1,3,4,7,8]],
    },bend


def paired_mae(y, baseline, candidate, groups):
    # Resample whole APs to account for spatial dependence within an AP.
    _,idx=np.unique(groups,return_inverse=True)
    counts=np.bincount(idx)
    sums=np.bincount(idx,weights=abs(y-candidate)-abs(y-baseline))
    rng=np.random.default_rng(123)
    sample=rng.integers(len(counts),size=(4000,len(counts)))
    means=sums[sample].sum(1)/counts[sample].sum(1)
    return dict(groups=len(counts),delta=float(sums.sum()/counts.sum()),
                interval95=np.quantile(means,[.025,.975]).tolist())


def evaluate_office(root, output=None):
    links,_,_=read_archive(root)
    fields,bend=office_design(links)
    y=np.asarray([a[-2] for a in links])
    ap=np.asarray([a[1] for a in links])
    out={key:np.empty_like(y,dtype=float) for key in (*OFFICE_MODELS,"nested")}
    # Route is not observed. Scores below are for links at measured locations.
    risk=np.zeros(len(y))
    chosen=Counter()
    for t in np.unique(ap):
        test=ap==t
        other=~test
        errors=[]
        errors_by_model={}
        for key,x in fields.items():
            model=regression(x[other],y[other])
            out[key][test]=x[test]@model
            residual=np.empty(len(y[other]))
            for a in np.unique(ap[other]):
                train=other&(ap!=a)
                val=other&(ap==a)
                inner=regression(x[train],y[train])
                residual[ap[other]==a]=y[val]-x[val]@inner
            errors.append(float(np.mean(abs(residual))))
            errors_by_model[key]=residual
        key=OFFICE_MODELS[int(np.argmin(errors))]
        chosen[key]+=1
        out["nested"][test]=out[key][test]
        # Empirical residual distribution estimated by inner AP holdout.
        # Only use the same turn class when it has >=20 examples.
        yhat=out[key][test]
        train_res=errors_by_model[key]
        for j,k in enumerate(np.flatnonzero(test)):
            sel=bend[other]==bend[k]
            eps=train_res[sel] if sel.sum()>=20 else train_res
            risk[k]=float(np.mean(eps+yhat[j]<-75.))
    scores={key:dict(all=score(y,pred),branch=score(y[bend],pred[bend]),
                     off_branch=score(y[~bend],pred[~bend])) for key,pred in out.items()}
    weak=y<-75.
    risk_scores={str(t):dict(alerts=int((risk>=t).sum()),hit=int((weak&(risk>=t)).sum()),
                             false_alarm=int((~weak&(risk>=t)).sum()),
                             missed=int((weak&(risk<t)).sum())) for t in (.2,.5)}
    paired=paired_mae(y,out["partial_existing"],out["nested"],ap)
    if output is not None:
        with output.open("w", newline="") as stream:
            writer=csv.writer(stream)
            writer.writerow(("setup","ap_site","receiver","ap_x","ap_y","rx_x","rx_y",
                             "rssi_dbm","mhz","bend","weak_risk",*out))
            for link, is_bend, probability, predictions in zip(links,bend,risk,zip(*out.values())):
                setup,site,receiver,src,rx,rssi,mhz=link
                writer.writerow((setup,site,receiver,*src,*rx,rssi,mhz,is_bend,probability,*predictions))
    return dict(links=len(y),ap_sites=len(np.unique(ap)),branch_links=int(bend.sum()),
                selected=dict(chosen),scores=scores,risks=risk_scores,paired=paired)


SOD_MODELS=("existing_exponential","near_idw","matern_residual","local_slope_matern","local_level_matern")


def cov_matern(distance,length):
    z=np.sqrt(3.)*distance/length
    return (1.+z)*np.exp(-z)


def prediction(model, xy, d, y, query, query_r, prior):
    z=design(d)
    q=design(query_r)
    if model=="local_slope_matern":
        # Shrink the local path-loss exponent to the independent building prior.
        # The intercept is then estimated at this AP from local readings.
        local=regression(z,y)
        prior=(prior+local)/2.
    level=z@prior
    mu=q@prior
    if model=="local_level_matern":
        # Stationary spatial baseline plus empirical measured local variation.
        level=np.zeros_like(level)
        mu=np.zeros_like(mu)
    offset=np.median(y-level)
    residual=y-level-offset
    cross_d=distances(query,xy)
    if model=="near_idw":
        kk=min(6,len(xy))
        ids=np.argsort(cross_d,axis=1)[:,:kk]
        dist=np.take_along_axis(cross_d,ids,axis=1)
        weights=1./(dist**2+.20**2)
        adjustment=(weights*residual[ids]).sum(1)/weights.sum(1)
        # Preserve the independent distance trend where spatial support is weak.
        adjustment*=np.exp(-np.maximum(0.,dist[:,0]-1.)/5.)
    else:
        var,scale=residual_scale(xy,residual)
        dd=distances(xy,xy)
        if model=="existing_exponential":
            k=np.exp(-dd/scale)
            cross=np.exp(-cross_d/scale)
        else:
            k=cov_matern(dd,1.25*scale)
            cross=cov_matern(cross_d,1.25*scale)
        cov=.9*var*k+.1*var*np.eye(len(xy))
        adjustment=.9*var*cross@np.linalg.solve(cov,residual)
    return mu+offset+adjustment


def spatial_splits(xy):
    # Each inner tuning candidate sees the same calibration/test coordinates.
    # Checkerboard masks estimate nearby interpolation. Geographic quadrants
    # guard against selecting models that only do well near anchor locations.
    grid=np.floor((xy-xy.min(0))/1.5).astype(int)
    checker=(grid.sum(1)%4)
    centre=np.median(xy,axis=0)
    quadrants=(xy[:,0]>=centre[0]).astype(int)+2*(xy[:,1]>=centre[1])
    for label,buckets in (("near",checker),("blocked",quadrants)):
        for b in np.unique(buckets):
            val=buckets==b
            if val.sum()>=2 and (~val).sum()>=8:
                yield label,~val,val


def select_candidate(rec,prior):
    costs={}
    for model in SOD_MODELS:
        group={"near":[],"blocked":[]}
        for label,fit,val in spatial_splits(rec["a"]):
            p=prediction(model,rec["a"][fit],rec["d"][fit],rec["y"][fit],
                         rec["a"][val],rec["d"][val],prior)
            group[label].extend(abs(rec["y"][val]-p))
        used=[np.mean(v) for v in group.values() if v]
        costs[model]=float(np.mean(used)) if used else float("inf")
    return min(costs,key=costs.get)


def sparse_anchors(xy, distance_to_ap, count):
    nearest=np.argsort(distance_to_ap,kind="stable")[:count]
    spread=[nearest[0]]
    separation=distances(xy,xy[spread])[:,0]
    while len(spread)<count:
        spread.append(int(np.argmax(separation)))
        separation=np.minimum(separation,distances(xy,xy[spread[-1:]])[:,0])
    return nearest,np.asarray(spread)


def evaluate_sod(root,out=None):
    inputs,meta=records(root)
    data=[]
    sparse=[]
    chosen=Counter()
    for rec in inputs:
        pool=[a for a in inputs if a["building"]!=rec["building"] and a["band"]==rec["band"]]
        independent=regression(np.concatenate([design(z["d"]) for z in pool]),
                               np.concatenate([z["y"] for z in pool]))
        candidate=select_candidate(rec,independent)
        chosen[(rec["band"],candidate)]+=1
        ps=[prediction(model,rec["a"],rec["d"],rec["y"],rec["rx"],rec["dist"],independent)
            for model in SOD_MODELS]
        pick=ps[SOD_MODELS.index(candidate)]
        data.extend((rec["building"],rec["mac"],rec["band"],*xy,ref,truth,candidate,*v)
                    for xy,ref,truth,v in zip(rec["rx"],rec["near"],rec["target"],zip(*ps,pick)))
        if rec["band"]==5:
            nearest,spread=sparse_anchors(rec["a"],rec["d"],6)
            measured=[]
            for idx in (nearest,spread):
                xy=rec["a"][idx]
                estimate=prediction("existing_exponential",xy,rec["d"][idx],rec["y"][idx],
                                    rec["rx"],rec["dist"],independent)
                measured.append((estimate,distances(rec["rx"],xy).min(1)))
            sparse.extend((rec["building"]+"/"+rec["mac"],actual,*a,*b)
                          for actual,a,b in zip(rec["target"],zip(*measured[0]),zip(*measured[1])))
    metrics={}
    paired={}
    for band in (24,5):
        for subset in ("all","far"):
            # Relative distance is computed using only that AP's calibration locations.
            points=[r for r in data if r[2]==band and (subset=="all" or r[5]>=2.)]
            y=np.asarray([r[6] for r in points])
            v=np.asarray([r[8:] for r in points])
            metrics[f"{band}_{subset}"]={k:score(y,v[:,i]) for i,k in enumerate((*SOD_MODELS,"nested"))}
            groups=[r[0]+"/"+r[1] for r in points]
            paired[f"{band}_{subset}"]=paired_mae(y,v[:,0],v[:,-1],groups)
    radios=[r[0] for r in sparse]
    y,p1,d1,p2,d2=np.asarray([r[1:] for r in sparse]).T
    sparse_scores=dict(near_ap=score(y,p1),spread=score(y,p2),
                       median_nearest_m=[float(np.median(d1)),float(np.median(d2))],
                       paired=paired_mae(y,p1,p2,radios))
    if out:
        with out.open("w",newline="") as f:
            w=csv.writer(f)
            w.writerow(("site","radio","band","east","north","nearest_anchor_m","rssi_dbm","selected",
                       *SOD_MODELS,"nested"))
            w.writerows(data)
    return dict(official_inputs=meta,n=len(data),selected={f"{b}_{m}":n for (b,m),n in chosen.items()},
                metrics=metrics,paired=paired,six_anchors_5=sparse_scores)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("office","sod"))
    p.add_argument("dataset",type=Path)
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    evaluate=evaluate_office if args.mode=="office" else evaluate_sod
    result=evaluate(args.dataset,args.csv)
    print(json.dumps(result,indent=2,allow_nan=False))
