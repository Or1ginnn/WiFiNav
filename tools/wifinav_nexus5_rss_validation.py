"""Independent-file coverage check using the five marked 5 GHz Nexus5 columns."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from wifinav_field_validation import score


def med_no_sentinel(v):
    v=np.where(v==-100,np.nan,v)
    return np.array([np.median(q[np.isfinite(q)]) if np.isfinite(q).any() else np.nan for q in v.T])


def longest(mask,dist):
    current,best=0.,0.
    for i,d in enumerate(dist):
        current=current+d if mask[i] and mask[i+1] and d<=.75 else 0.
        best=max(best,current)
    return best


def run(root,out=None):
    folder=root/"Nexus5_Data"
    db=folder/"Database_Nexus5_11APs.csv"
    with db.open(newline="") as f:
        header=next(csv.reader(f))
    cols=np.array([i for i,x in enumerate(header) if "5G" in x.upper()])
    assert cols.tolist()==[5,7,9,11,12]
    chart=np.loadtxt(db,delimiter=",",skiprows=2)
    round_test=np.loadtxt(folder/"RoundTest_Sep10.csv",delimiter=",")
    supplied_mean=np.loadtxt(folder/"MeanRoundTest_Sep10.csv",delimiter=",")
    grouped=round_test.reshape(-1,10,13)
    trial=grouped[:,0,:2]
    assert len(grouped)==119
    np.testing.assert_array_equal(np.broadcast_to(trial[:,None,:],grouped[:,:,:2].shape),grouped[:,:,:2])
    np.testing.assert_array_equal(supplied_mean[:,:2],trial)
    mean_error=abs(supplied_mean[:,2:]-grouped[:,:,2:].mean(axis=1))
    assert mean_error.max()<=.300001

    ref,ix=np.unique(chart[:,:2],axis=0,return_inverse=True)
    v=np.array([med_no_sentinel(chart[ix.ravel()==i][:,cols]) for i in range(len(ref))])
    obs=np.array([med_no_sentinel(g[:,cols]) for g in grouped])
    dist=np.linalg.norm(trial[:,None,:]-ref[None,:,:],axis=2)
    delta=np.linalg.norm(np.diff(trial,axis=0),axis=1)
    x1=[];x2=[]
    for j, q in enumerate(v.T):
        valid=np.isfinite(q)
        d=dist[:,valid]
        nearest=q[valid][d.argmin(axis=1)]
        w=np.exp(-.5*np.square(d/.65))*(d<=1.50)
        k=np.divide(w@q[valid],w.sum(1),out=nearest.copy(),where=w.sum(1)>0)
        x1.append(nearest)
        x2.append(k)
    naive,smooth=np.array(x1).T,np.array(x2).T
    keep=np.isfinite(obs)
    spans=[]
    for j in range(len(cols)):
        actual=np.isfinite(obs[:,j])
        record=dict(ap=header[cols[j]],n=int(actual.sum()),
                    measured_weak=int(np.sum(obs[actual,j]<-75.)),
                    length_measured=longest(actual&(obs[:,j]<-75.),delta),
                    length_nearest=longest(actual&(naive[:,j]<-75.),delta),
                    length_smooth=longest(actual&(smooth[:,j]<-75.),delta))
        spans.append(record)
    if out:
        with out.open("w",newline="") as fp:
            w=csv.writer(fp)
            w.writerow(("point","x","y","ap","observed_packets","measured","nearest","smooth"))
            w.writerows((i+1,*p,header[cols[j]],int((grouped[i,:,cols[j]]!=-100).sum()),obs[i,j],naive[i,j],smooth[i,j])
                        for i,p in enumerate(trial) for j in range(len(cols)))
    return dict(reference_points=len(ref),test_points=len(trial),frequencies=[header[j] for j in cols],
                no_detection_or_floor=int((~keep).sum()),compared=int(keep.sum()),
                mean_file_differences=int((mean_error>.001).sum()),
                nearest=score(obs[keep],naive[keep]),smooth=score(obs[keep],smooth[keep]),
                max_sample_gap_m=float(delta.max()),split_gaps=int((delta>.75).sum()),spans=spans)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset",type=Path)
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    print(json.dumps(run(args.dataset,args.csv),indent=2,allow_nan=False))
