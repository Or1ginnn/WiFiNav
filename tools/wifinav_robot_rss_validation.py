"""Compare RSSI coverage predictions to recorded MiR100 robot runs."""
import argparse
import csv
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re

import numpy as np

from wifinav_field_validation import features, regression, score


# Coordinate references come from the published schematic at 1240 px width.
# The AP coordinates themselves come from the authors' metric table.
MARKERS = {
    1:(321,621), 2:(67,484), 3:(213,410), 4:(443,529), 5:(619,626),
    6:(353,620), 7:(738,532), 10:(928,531), 11:(1043,565),
    12:(788,606), 13:(652,346), 14:(754,502), 15:(997,504), 16:(934,290),
}
PIXEL_WALLS = [
    ((52,397),(52,722)), ((53,722),(1198,722)),
    ((53,395),(336,395)), ((336,394),(336,459)),
    ((336,515),(336,665)), ((403,515),(645,515)), ((629,516),(629,720)),
    ((701,515),(786,515)), ((774,515),(774,720)),
    ((838,516),(1074,516)), ((1056,518),(1056,720)),
    ((1128,516),(1198,516)), ((1198,516),(1198,720)),
    ((448,196),(448,424)), ((448,422),(634,422)), ((634,200),(634,422)),
    ((338,313),(448,313)), ((335,193),(335,344)),
    ((742,192),(742,315)), ((1022,301),(1022,393)), ((1022,393),(1198,393)),
]


def hardware(root):
    content = (root/"README.md").read_text()
    rows = re.findall(r"<td>#(\d+)</td>\s*<td>([\d., ]+)</td>\s*<td>[^<]*</td>\s*<td>([^<]*)</td>\s*<td>(\d+)</td>",content)
    mapping = {int(idx):(np.array([float(v) for v in coords.split(",")]), mac.strip().lower(), int(h)/100)
               for idx,coords,mac,h in rows if ":" in mac}
    assert set(mapping) == set(MARKERS)
    pixels = np.array([MARKERS[i] for i in sorted(mapping)])
    xy = np.array([mapping[i][0] for i in sorted(mapping)])
    # Arrows in the diagram are rotated relative to the trajectory coordinate
    # labels. Fit the axis exchange using all documented anchor markers.
    coefficients = np.array([np.polyfit(pixels[:,1],xy[:,0],1),np.polyfit(pixels[:,0],xy[:,1],1)])
    def to_metres(p):
        return np.asarray(p)[...,::-1]*coefficients[:,0]+coefficients[:,1]
    registration = np.linalg.norm(to_metres(pixels)-xy,axis=1)
    walls = [[tuple(to_metres(w))] for w in PIXEL_WALLS]
    return mapping,walls,registration


def read_records(root, mapping):
    by_mac = {mac:i for i,(_,mac,_) in mapping.items()}
    data = []
    skipped = Counter()
    for f in sorted(root.glob("RSSI Dataset/*/*WiFi*.csv")):
        run, last, tlast = -1,None,None
        rows=[]
        with f.open(newline="") as stream:
            for line in csv.DictReader(stream,delimiter=";"):
                date = datetime.fromisoformat(line["TIMESTAMP"])
                # Keep separate chronological passes whenever the label changes.
                tag = line["TRAJ"]
                t = (date-datetime.combine(date.date(),datetime.min.time())).total_seconds()
                if tag!=last or (tlast is not None and (t-tlast>90 or t<tlast)):
                    run+=1
                last,tlast=tag,t
                x,y = float(line["POSITION_X"]),float(line["POSITION_Y"])
                q = float(line["RSSI"])
                idx=by_mac.get(line["MAC_ADDRESS"].lower(),-1)
                if idx<0 or not np.isfinite([x,y,q]).all() or not -110<=q<0:
                    skipped["rss_or_anchor"]+=1
                    idx=-1  # The pose remains a valid part of the robot track.
                rows.append((t,run,idx,x,y,q,tag,date.date().isoformat()))
        data.append((f.name,rows))
    assert len(data)==5
    return data,skipped


def binned_routes(data, step=.50):
    output=[]
    for source,records in data:
        arr=np.array([p[:6] for p in records],dtype=float)
        for run in np.unique(arr[:,1]).astype(int):
            sub=arr[arr[:,1]==run]
            if len(sub)<90:
                continue
            date,tag = next((r[7],r[6]) for r in records if r[1]==run)
            xy = sub[:,3:5]
            # Collapse multiple captured packets per 1 s timestamp to a
            # median pose. No assumption about packet timestamp precision.
            times,idx = np.unique(sub[:,0],return_inverse=True)
            centre=np.array([np.median(xy[idx==i],axis=0) for i in range(len(times))])
            jump=np.linalg.norm(np.diff(centre,axis=0),axis=1)
            # Long pauses and scanner gaps break track reconstruction.
            # Shorter gaps remain visible as empty spatial bins. The
            # distance between observed poses is a chord approximation.
            cut=(np.diff(times)>35)|(jump>3.)
            for segment, ids in enumerate(np.split(np.arange(len(times)),np.flatnonzero(cut)+1)):
                if len(ids)<7:
                    continue
                length=np.r_[0.,np.cumsum(jump[ids[:-1]])]
                if length[-1]<2.:
                    continue
                step_ids=np.floor(length/step).astype(int)
                p=centre[ids]
                s=step_ids[np.searchsorted(ids,idx[np.isin(idx,ids)])]
                readings=sub[np.isin(idx,ids),2:6]
                for k in np.unique(s):
                    xy_k=np.median(p[step_ids==k],axis=0)
                    section=readings[s==k]
                    for ap in np.unique(section[:,0]).astype(int):
                        vals=section[section[:,0]==ap,-1]
                        if ap>=0:
                            output.append((date,source,run,segment,tag,ap,k,*xy_k,float(np.median(vals)),len(vals)))
    return output


def geometry(rows,mapping,walls):
    ap=np.array([r[5] for r in rows])
    xy=np.array([r[7:9] for r in rows])
    out=np.empty((len(xy),4))
    for tag in sorted(mapping):
        select=ap==tag
        src,_,h=mapping[tag]
        # Filter distances <1 m before this call. Vertical heights affect the
        # distance term. The wall footprints approximate full-height screens.
        # Group metre coordinates only for the geometry computation; the
        # recorded positions and route indices remain in the exported data.
        pos,ix = np.unique(xy[select].round(2),axis=0,return_inverse=True)
        x=np.concatenate([features(src,p,walls) for p in np.array_split(pos,max(1,len(pos)//150))]
                         ) if len(pos) else np.empty((0,4))
        if len(pos):
            dist=np.sqrt(np.square(pos-src).sum(1)+(h-.60)**2)
            x[:,1]=-10*np.log10(dist)
            out[select]=x[ix.ravel()]
    return out


def runs(mask, indices, step):
    # A missing RSSI bin breaks the observed run. No sentinel or interpolation.
    n,best=0.,0.
    for i,k in enumerate(indices):
        if not mask[i]:
            n=0.
        elif i and mask[i-1] and indices[i-1]+1==k:
            n+=step
        else:
            n=0.
        best=max(best,n)
    return best


def route_metrics(rows,y,p, threshold=-75.,step=.50):
    from collections import defaultdict
    grouped=defaultdict(list)
    for i,r in enumerate(rows):
        grouped[r[:6]].append(i)
    observed, predicted, groups, medians, tie_ignored=[],[],[],[],0
    for key,indices in grouped.items():
        # Require at least eight recorded bins and 22% observation over
        # the observed interval. Unmeasured bins always break weak spans.
        ii=np.asarray(sorted(indices,key=lambda i:rows[i][6]))
        k=np.array([rows[i][6] for i in ii])
        if len(k)<8 or len(k)/(k[-1]-k[0]+1)<.22:
            continue
        observed.append(runs(y[ii]<threshold,k,step))
        predicted.append(runs(p[ii]<threshold,k,step))
        medians.append((float(np.median(y[ii])),float(np.median(p[ii]))))
        groups.append(key)
    a,b=np.asarray(observed),np.asarray(predicted)
    # Compare separate observed segments only within the same day and AP.
    # This is a communication-risk ordering test, not a same-endpoint task.
    comparable=correct=0
    signal_pairs=signal_ordered=0
    for i,x in enumerate(groups):
        for j in range(i+1,len(groups)):
            u=groups[j]
            if x[0]!=u[0] or x[-1]!=u[-1] or x[4]==u[4]:
                continue
            mm=medians[i][0]-medians[j][0]
            if abs(mm)>=3:
                signal_pairs+=1
                signal_ordered+=int(mm*(medians[i][1]-medians[j][1])>0.)
            if abs(a[i]-a[j])>=1.:
                comparable+=1
                correct+=int((a[i]-a[j])*(b[i]-b[j])>0.)
                tie_ignored+=int(b[i]==b[j])
    weak_a,weak_b=a>2.,b>2.
    return dict(n=len(a),longest_mae=float(abs(a-b).mean()),
                positive=int(weak_a.sum()),hit=int((weak_a&weak_b).sum()),
                false_alarm=int((~weak_a&weak_b).sum()),pairs=comparable,
                concordant=correct,prediction_tie=tie_ignored,
                median_rss_pairs=signal_pairs,median_rss_ordered=signal_ordered)


def short_pairs(raw):
    differences=[]
    for _,data in raw:
        a=np.array([r[:6] for r in data])
        for tx in np.unique(a[:,2]):
            if tx<0:
                continue
            q=a[a[:,2]==tx]
            duration=np.diff(q[:,0])
            distance=np.linalg.norm(np.diff(q[:,3:5],axis=0),axis=1)
            mask=(np.diff(q[:,1])==0)&(duration>=0)&(duration<=1)&(distance>=.015)&(distance<=.025)
            differences.extend(abs(np.diff(q[:,5]))[mask])
    d=np.asarray(differences)
    return dict(n=len(d), ge10=int((d>=10.).sum()), p95=float(np.percentile(d,95)),
                median=float(np.median(d)), max=float(d.max()))


def run(root, view=None):
    mapping,walls,registration=hardware(root)
    raw,skipped = read_records(root,mapping)
    rows=binned_routes(raw)
    rows=[r for r in rows if np.linalg.norm(np.array(r[7:9])-mapping[r[5]][0])>=1.]
    x=geometry(rows,mapping,walls)
    actual=np.array([r[9] for r in rows])
    aps=np.array([r[5] for r in rows])
    days=np.array([r[0] for r in rows])
    results={}
    predictions={}
    for label,cols in [('distance',[0,1]),('hard',[0,1,2]),('partial',[0,1,3])]:
        p=np.zeros_like(actual)
        cal=np.zeros_like(actual)
        for day in np.unique(days):
            for i in sorted(mapping):
                test=(days==day)&(aps==i)
                train=(days!=day)&(aps!=i)
                available=(days!=day)&(aps==i)
                coef=regression(x[train][:,cols],actual[train])
                p[test]=x[test][:,cols]@coef
                cal[test]=p[test]+np.median(actual[available]-x[available][:,cols]@coef)
        for tag,v in ((label,p),(label+"_gain",cal)):
            predictions[tag]=v
            results[tag]=dict(point=score(actual,v),weak_route75=route_metrics(rows,actual,v),
                              weak_route67=route_metrics(rows,actual,v,-67.))
    if view is not None:
        with view.open("w",newline="") as f:
            w=csv.writer(f)
            w.writerow(("day","file","pass","segment","mission","ap_index","bin_0p50m","x","y","measured","packets",*predictions))
            w.writerows((*row,*(round(v[i],4) for v in predictions.values())) for i,row in enumerate(rows))
    return dict(packets=sum(len(v) for _,v in raw),discarded=dict(skipped),
                bins=len(rows),days=sorted(set(days)),anchors=len(set(aps)),
                source_pass_segments=len({r[:5] for r in rows}),registration_m=registration.tolist(),
                short_recorded_pairs=short_pairs(raw),
                results=results)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("dataset",type=Path)
    cli.add_argument("--csv",type=Path)
    args=cli.parse_args()
    print(json.dumps(run(args.dataset,args.csv),indent=2,allow_nan=False))
