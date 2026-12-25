"""Test additive TX-power shifts against independent BLE sector fingerprints."""
import argparse
import csv
from pathlib import Path
import json

import numpy as np

from wifinav_coverage_checks import confusion


POWERS=np.array([-8.,-4.,0.])
FILES=("Tx_8","Tx_4","Tx0")


def read_tables(root):
    maps=[]
    for name in FILES:
        p=root/"data"
        full, floor_a, floor_b = (
            np.loadtxt(p/(name+suffix+".csv"),skiprows=1,delimiter=",")
            for suffix in ("","A","B")
        )
        assert full.shape==(2800,7)
        np.testing.assert_array_equal(full[:700],floor_a)
        np.testing.assert_array_equal(full[700:,:6],floor_b[:,:6])
        np.testing.assert_array_equal(full[700:,6],floor_b[:,6]+7)
        by_sector=[]
        for i in range(1,29):
            a=full[full[:,6]==i,:6]
            assert a.shape==(100,6) and np.all((-110<a)&(a<0.))
            by_sector.append(a)
        maps.append(by_sector)
    return np.array(maps)


def metrics(y,p):
    e=p-y
    mask=y<-75.
    label=p<-75.
    q=confusion(mask.ravel(),label.ravel())
    return dict(mae=float(abs(e).mean()),p95=float(np.quantile(abs(e),.95)),
                bias=float(e.mean()),predicted_weak=int(label.sum()),**q)


def run(root,out=None):
    raw = read_tables(root)
    rss = np.median(raw,axis=2)  # power, sector, beacon
    # Map-to-map tests pair medians by sector and fixed beacon. Repeated
    # packets are not assumed independent or aligned across power levels.
    shifts={}
    for a,b in [(0,1),(1,2),(0,2)]:
        diff=rss[b]-rss[a]
        k=f"{int(POWERS[a])}_to_{int(POWERS[b])}"
        shifts[k]=dict(expected=float(POWERS[b]-POWERS[a]),
                       median_shift=float(np.median(diff)),mean_shift=float(diff.mean()),
                       measured_p05_p95=np.percentile(diff,[5,95]).tolist(),
                       lowering=int((diff<0).sum()),
                       cell_count=int(diff.size),nominal=metrics(rss[b],rss[a]+POWERS[b]-POWERS[a]))
    tests={}
    for h,power in enumerate(POWERS):
        i,j=[k for k in range(len(POWERS)) if k!=h]
        compatible=(rss[j]-rss[i])/(POWERS[j]-POWERS[i])
        slope=float(np.median(compatible))
        anchor=rss[[i,j]].mean(0)
        d=power-POWERS[[i,j]].mean()
        tests[str(int(power))]=dict(fitted_slope=slope, no_power=metrics(rss[h],anchor),
                                   unit_shift=metrics(rss[h],anchor+d),
                                   fitted_shift=metrics(rss[h],anchor+d*slope))
    if out is not None:
        with out.open("w",newline="") as stream:
            w=csv.writer(stream)
            w.writerow(("floor_group","sector","beacon","measured_-8","measured_-4","measured_0","predicted_0_from_-8"))
            for k in range(28):
                place=f"{k+1}A" if k<7 else f"{k-6}B"
                for g in range(6):
                    w.writerow((place[-1],place,f"B{g+1}",*rss[:,k,g].tolist(),rss[0,k,g]+8))
    return dict(scans=3*28*100,beacons=6,per_scan_readings=6,matched_cells=28*6,
                weak_by_measured_power={str(int(p)):int((rss[i]<-75).sum()) for i,p in enumerate(POWERS)},
                measured_shifts=shifts,holdout=tests)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("data",type=Path)
    p.add_argument("--csv",type=Path)
    args=p.parse_args()
    print(json.dumps(run(args.data,args.csv),indent=2,allow_nan=False))
