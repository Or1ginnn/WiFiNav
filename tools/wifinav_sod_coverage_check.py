"""Test calibrated coverage on SODIndoorLoc's three measurement buildings."""
import argparse
import csv
from pathlib import Path
import json

import numpy as np

from wifinav_field_validation import regression, score
from wifinav_rss_holdout import distances


BUILDINGS=("CETC331","HCXY","SYL")
KEYS=["FloorID","ECoord","NCoord"]


def records(root):
    import openpyxl
    import pandas as pd
    book=openpyxl.load_workbook(root/"Information of pre-installed APs.xlsx",read_only=True,data_only=True)
    result=[]
    info={}
    for name in BUILDINGS:
        p=root/name
        if name=="CETC331":
            tf,ef=p/f"Training_{name}.csv",p/f"Testing_{name}.csv"
        else:
            tf,ef=p/f"Training_{name}_AP_30.csv",p/f"Testing_{name}_AP.csv"
        train,test=pd.read_csv(tf),pd.read_csv(ef)
        assert train.BuildingID.nunique()==test.BuildingID.nunique()==1
        info[name]=dict(train_scans=len(train),test_scans=len(test),
                        train_points=len(train[KEYS].drop_duplicates()),
                        test_points=len(test[KEYS].drop_duplicates()))
        for site,e,n,f,mac24,hz24,mac5,hz5 in list(book[name].values)[1:]:
            if site is None:
                continue
            for band,mac,frequency in ((24,mac24,hz24),(5,mac5,hz5)):
                if not isinstance(mac,str) or mac not in train or mac not in test:
                    continue
                frequency=int(frequency)
                assert 2400<=frequency<=2499 if band==24 else 5000<=frequency<=5900
                def measure(table):
                    rows=table.loc[table.FloorID==int(f),["ECoord","NCoord",mac]].copy()
                    # 100 is the documented missed-detection sentinel.
                    rows.loc[(rows[mac]>0)|(rows[mac]<-110),mac]=np.nan
                    raw=rows.groupby(["ECoord","NCoord"])[mac].agg(["median","count"]).reset_index()
                    raw=raw[np.isfinite(raw["median"])]
                    xy=raw[["ECoord","NCoord"]].to_numpy()
                    y=raw["median"].to_numpy()
                    d=np.linalg.norm(xy-np.array([e,n]),axis=1)
                    ok=d>1.
                    return xy[ok],y[ok],d[ok],raw["count"].to_numpy()[ok]
                a,obs,d,count=measure(train)
                b,target,dd,count_test=measure(test)
                if len(a)<10 or len(b)==0:
                    continue
                near=distances(b,a).min(axis=1)
                # Exclude exact or near-duplicate coordinates, even if the
                # official table treats the two as distinct test locations.
                keep=near>.05
                if keep.any():
                    result.append(dict(building=name,mac=mac,band=band,floor=int(f),
                                       a=a,y=obs,d=d,rx=b[keep],target=target[keep],
                                       dist=dd[keep],near=near[keep],count=count_test[keep],
                                       train_scans=int(count.sum())))
    book.close()
    return result,info


def design(d):
    return np.column_stack([np.ones(len(d)),-10*np.log10(d)])


def residual_scale(loc,residual):
    # Fit an exponential covariance from calibration locations only. Use a
    # finite nugget to avoid fitting scan-level receiver heterogeneity.
    var=max(float(np.mean(residual**2)),.25)
    i,j=np.triu_indices(len(loc),1)
    ds=np.linalg.norm(loc[i]-loc[j],axis=1)
    gamma=.5*(residual[i]-residual[j])**2
    bins=np.arange(0.,17.,1.)
    curves=[(ds[m].mean(),gamma[m].mean()) for mn,mx in zip(bins,bins[1:])
            if (m:=(ds>=mn)&(ds<mx)).sum()>=8]
    if not curves:
        return var,3.
    ds,g=np.asarray(curves).T
    ks=np.geomspace(.75,18.,48)
    loss=np.mean((var*(1-.90*np.exp(-ds[:,None]/ks[None,:]))-g[:,None])**2,axis=0)
    return var,float(ks[loss.argmin()])


def run(root,output=None):
    rooms,info=records(root)
    rows=[]
    for a in rooms:
        # Physical distance baseline fit on the other two buildings only.
        pool=[b for b in rooms if b["building"]!=a["building"] and b["band"]==a["band"]]
        x,y=(np.concatenate([design(b["d"]) for b in pool]),np.concatenate([b["y"] for b in pool]))
        prior=regression(x,y)
        train=design(a["d"])@prior
        raw=design(a["dist"])@prior
        offset=np.median(a["y"]-train)
        residual=a["y"]-train-offset
        var,scale=residual_scale(a["a"],residual)
        cov=.9*var*np.exp(-distances(a["a"],a["a"])/scale)+.1*var*np.eye(len(residual))
        cross=.9*var*np.exp(-distances(a["rx"],a["a"])/scale)
        local=raw+offset+cross@np.linalg.solve(cov,residual)
        rows.extend((a["building"],a["floor"],a["mac"],a["band"],*xy,q,ng,n,baseline,shifted,fit)
                    for xy,q,ng,n,baseline,shifted,fit in zip(a["rx"],a["target"],a["near"],a["count"],raw,raw+offset,local))
    metrics={}
    for scope in (*BUILDINGS,"all","far_2m"):
        for band in (24,5):
            sel=[r[6:] for r in rows if (r[0]==scope or scope=="all" or (scope=="far_2m" and r[7]>=2.)) and r[3]==band]
            if not sel:
                continue
            actual,_,_,base,cal,spatial=np.asarray(sel).T
            metrics[f"{scope}_{band}"]={k:score(actual,v) for k,v in
                                         (("distance_transfer",base),("local_ap_offset",cal),("local_residual",spatial))}
    if output:
        with output.open("w",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(("building","floor","radio","band","x","y","measured","nearest_reference_m","scans",
                             "distance_transfer","local_ap_offset","local_residual"))
            writer.writerows(rows)
    return dict(sources=info,radios=len(rooms),radios_5ghz=sum(r["band"]==5 for r in rooms),
                measured_pairs=len(rows),results=metrics)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--csv",type=Path)
    args=parser.parse_args()
    print(json.dumps(run(args.directory,args.csv),indent=2,allow_nan=False))
