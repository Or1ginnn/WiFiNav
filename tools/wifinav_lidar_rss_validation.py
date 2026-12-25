"""Predict real office/corridor RSSI with entire measured AP locations held out."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from itertools import combinations
from pathlib import Path
import re

import numpy as np

from wifinav_field_validation import features, regression, score


# Metric simplification of paper Figure 2a. Positive y points down its page.
# Each obstacle is a group of faces that may be counted at most once per probe.
WALLS = [
    [((-.8,-.70),(-.8,4.4)), ((-.8,4.4),(.15,4.4)), ((.15,4.4),(.15,5.5)),
     ((.15,5.5),(-.8,5.5)), ((-.8,5.5),(-.8,8.7))],
    [((10.65,-.70),(10.65,8.7))],
    [((-.8,-.70),(10.65,-.70))],
    [((-.8,8.7),(10.65,8.7))], # shared glass partition and doors (closed assumption)
    [((-1.7,8.85),(-.8,8.85))],
    [((10.65,8.85),(28.8,8.85))],
    [((-1.7,11.),(24.45,11.)), ((24.45,11.),(24.45,26.4))],
    [((25.55,11.),(28.8,11.)), ((25.55,11.),(25.55,16.65)),
     ((25.55,16.65),(26.35,16.65)), ((26.35,16.65),(26.35,17.65)),
     ((26.35,17.65),(27.45,17.65)), ((27.45,17.65),(27.45,25.25)),
     ((27.45,25.25),(26.55,25.25)), ((26.55,25.25),(26.55,26.4))],
]
COLS = dict(distance=[0,1], hard=[0,1,2], partial=[0,1,3])


def read_archive(root):
    import h5py
    raw=defaultdict(list)
    frequency=Counter()
    with next(root.rglob("RSSI_raw_data.csv")).open(newline="") as f:
        for row in csv.DictReader(f):
            tx=int(row["Setup"])
            power=int(re.fullmatch(r"(-\d+)dBm",row["Strength"])[1])
            mhz=int(re.fullmatch(r"(\d+)MHz",row["Primary Frequency"])[1])
            raw[tx].append((power,mhz))
            frequency[mhz]+=1
    with h5py.File(next(root.rglob("WiFi_RSSI_data*.h5"))) as h:
        labels=h["indices"][:]
        data=h["data"][:]
        ap=h["ap_locations"][:]
        setups=h["setup"][:]
    obs=[]
    excluded_fill=0
    for setup,grid,a,from_ap in zip(setups,labels,data,ap):
        r,c=np.where(grid>0)
        ordered=np.argsort(grid[r,c])
        pos=np.column_stack([c[ordered],r[ordered]])
        index=grid[r[ordered],c[ordered]].astype(int)
        rss=a[r[ordered],c[ordered]]
        raw_values=raw[setup]
        # Reconcile the archive with the author's compiler in RSSI_utils.py.
        # Three setups inserted an interpolated first reading; the compiler
        # repeats the last observed value to bring every setup to length 53.
        start=int(setup in (5,7,14))
        stop=start+len(raw_values)
        np.testing.assert_array_equal(rss[start:stop],[p for p,_ in raw_values])
        if start:
            assert rss[0]==np.mean(rss[1:3])
        assert np.all(rss[stop:]==rss[stop-1])
        excluded_fill+=len(rss)-len(raw_values)
        source=pos[index==from_ap][0]
        for target,k,(level,mhz) in zip(pos[start:stop],index[start:stop],raw_values):
            if np.linalg.norm(source-target)>1.:
                obs.append((int(setup),int(from_ap),int(k),source,target,level,mhz))
    assert excluded_fill==33 and sum(frequency.values())==1027
    return obs,excluded_fill,frequency


def design(links):
    X=[]
    for _,_,_,source,xy,_,mhz in links:
        a=features(source,xy.reshape(1,2),WALLS,mhz*1.e6)[0]
        # Published heights are 1.20 m for the AP and 1.50 m at the phone.
        a[1]=-10*np.log10(np.sqrt(np.square(source-xy).sum()+.30**2))
        X.append(a)
    return np.array(X)


def paired_accuracy(X,y,ap,receiver,cols):
    """Compare two AP positions at a shared measured point. Exclude both APs."""
    matched=correct=weak_trials=weak_correct=0
    for a,b in combinations(np.unique(ap),2):
        test=(ap==a)|(ap==b)
        coef=regression(X[~test][:,cols],y[~test])
        table=defaultdict(list)
        for k,i,observed,sim in zip(receiver[test],ap[test],y[test],X[test][:,cols]@coef):
            table[int(k),int(i)].append((observed,sim))
        for k in np.unique(receiver[test]):
            x=table.get((k,a))
            z=table.get((k,b))
            if not x or not z:
                continue
            obs,pred=np.median(x,axis=0)-np.median(z,axis=0)
            if abs(obs)>=3.:
                matched+=1
                correct+=int(obs*pred>0.)
            q1,q2=np.median(x,axis=0),np.median(z,axis=0)
            if (q1[0]<-75)!=(q2[0]<-75):
                weak_trials+=1
                weak_correct+=int((q1[0]-q2[0])*(q1[1]-q2[1])>0.)
    return dict(pairs=matched,ordered=correct,weak_pairs=weak_trials,weak_ordered=weak_correct)


def run(root,csv_out=None):
    links,dropped,channels=read_archive(root)
    setup,ap,receiver=np.array([r[:3] for r in links]).T
    y=np.array([r[-2] for r in links])
    X=design(links)
    los=(X[:,2]==0)
    forecasts={}
    errors={}
    for model,cols in COLS.items():
        pred=np.empty(len(y))
        for k in np.unique(ap):
            test=ap==k
            coef=regression(X[~test][:,cols],y[~test])
            pred[test]=X[test][:,cols]@coef
        forecasts[model]=pred
        errors[model]=dict(total=score(y,pred),
                           rays_clear=score(y[los],pred[los]),
                           rays_blocked=score(y[~los],pred[~los]),
                           ordering=paired_accuracy(X,y,ap,receiver,cols))
    if csv_out:
        with csv_out.open("w",newline="") as fp:
            w=csv.writer(fp)
            w.writerow(("setup","ap","rx","ap_x","ap_y","rx_x","rx_y","rssi_dbm","freq_mhz",*forecasts))
            w.writerows((k,a,i,*src,*rx,q,mhz,*(round(v[j],4) for v in forecasts.values()))
                        for j,(k,a,i,src,rx,q,mhz) in enumerate(links))
    return dict(n=len(links),measurements=sum(channels.values()),excluded_fill=dropped,channels=channels,
                setups=len(set(setup)),ap_sites=len(set(ap)), clear=int(los.sum()),
                weak=int((y<-75).sum()),errors=errors)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("data",type=Path)
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    print(json.dumps(run(args.data,args.csv),indent=2,allow_nan=False))
