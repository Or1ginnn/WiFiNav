"""Audit and compare publicly mapped APs in two Coverage@CS-KAU areas.

Plan locations were read from the 1600-pixel renders of the two supplied PDFs.
The trace tables identify BSSIDs and power but provide no per-record channel.
Match only exact BSSIDs. The two frequency choices bracket a sensitivity check.
"""
import hashlib
import json
from pathlib import Path
import re
import sys

import numpy as np

from wifinav_field_validation import features, regression, score


# Map badges on page 2 of WiFi_AP_Locations.pdf. Public fixture BSSIDs are hashed
# before publishing the fixture. Coordinates and ordering are fixed by the maps.
AP_PX = [(782,94),(971,103),(1286,102),(662,245),(988,248),(1312,246),(919,352),
         (674,498),(997,498),(1324,529),(588,668),(909,668),(1134,654)]
AP_PINS = [
    "f0cc8163a87d8cf3535f5ba13ae2c27f0cb15c6ef0c37a9b02bc79821a1d15bb",
    "72553abd343648cca4cb7bdbc7878f3545360a306bb8da1c0c35655ef0fcc375",
    "8ac520ed9a74bb788e09f4f03b55b1cf82e27b05aafa3f88664eac68e08d2160",
    "a99882507584aaa89513184248ca89f50afa5850a417aa630c44fa0672c21cc1",
    "b163da94b7b62e97f93eefa3f8b12939c5bb1d11b937cae353c7a1cb153b10b7",
    "932fdd2592d02f54177395543c0085c89f1f40b1babd75cbeda5cc87d7a70682",
    "f8a2a96f791cac23d482c49c765f261a0f8f833757169293fe9bea814ce6b6e4",
    "b0f549966f6fc557691dc684f00dc2afd47e6cd178fd201316a41d7be422e37a",
    "d38a5285475cbfc2739746a5cde322d7b0f8bcac3c3f52c2ccb399992e2f885a",
    "900ede87e4fb8193a18a5f726c521ad42c647b90967c334c0a299f145d6496a3",
    "f871f712c1c623a17ea2937706c23ecff6c1ea4886e6480e59e8daaca7f434c7",
    "5c5c25531d9efa0289e00b531f1a7de315ba495f74ad084bcf0103c3446a629d",
    "7d5cab5f1710a051fea3cc8c9fa685951f63b9d25b0e117b8761a7034d2b76c3"
]
# Independent architectural landmarks from both maps. First four register the
# plans. Remaining points check the registration field away from the fit.
REGISTER_RX = [(512,9),(1459,9),(512,562),(1459,562)]
REGISTER_AP = [(548,41),(1380,41),(548,599),(1380,599)]
CHECK_RX = [(719,9),(1089,129),(1254,562),(141,911),(1459,911)]
CHECK_AP = [(729,41),(1054,161),(1197,599),(221,951),(1380,951)]
# Blue-green measurement markers, measurement area and index.
LAB = {1:(977,350),2:(956,350),4:(896,350),6:(912,339),7:(957,322),
       8:(926,323),10:(942,307),12:(957,290),14:(897,290),16:(911,273)}
LOUNGE = {2:(625,702),8:(650,729),14:(675,756),17:(625,783),23:(675,813),
          25:(625,841),30:(628,868),37:(675,890),39:(563,756),43:(562,866)}
# Visible major structures only. Doors, furniture and wall materials are
# unresolved. Glass partition in the large study area is the x=582 screen.
HORIZONTAL = [(9,512,1459),(129,512,719),(129,880,1089),(129,1254,1459),
              (260,512,630),(360,512,620),(462,512,620),
              (260,881,970),(361,882,991),(462,882,990),
              (260,1254,1372),(360,1254,1360),(462,1254,1360),
              (562,141,1459),(680,552,617),(680,643,715),(911,141,1459)]
VERTICAL = [(512,9,562),(630,261,557),(719,9,562),(881,9,562),
            (1003,261,557),(1089,9,562),(1254,129,560),(1372,261,557),(1459,9,912),
            (550,681,911),(582,718,908),(715,681,911)]


def register():
    src,dst = np.array(REGISTER_RX), np.array(REGISTER_AP)
    slopes = np.array([np.polyfit(src[:,k],dst[:,k],1) for k in (0,1)])
    def site_px(p):
        return np.asarray(p)*slopes[:,0]+slopes[:,1]
    pixel_error=np.linalg.norm(site_px(CHECK_RX)-CHECK_AP,axis=1)
    scale = np.array([(1441-140)/100,(917-21)/60])
    return (lambda p:site_px(p)/scale), np.array(AP_PX)/scale, pixel_error


def parse_trace(path):
    out={}
    text=path.read_text().lower()
    chunks=re.split(r'ap mac address:\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*\n',text)
    for addr,raw in zip(chunks[1::2],chunks[2::2]):
        assert addr.count(":")==5
        values=np.array([int(x.strip()) for x in raw.splitlines() if re.fullmatch(r'-\d+',x.strip())])
        assert len(values) and (-125<=values).all() and (values<0).all()
        out[hashlib.sha256(addr.encode()).hexdigest()]=values
    assert out
    return out


def evaluate(root):
    site, transmitters, err = register()
    walls = [[(site((a,y)),site((b,y)))] for y,a,b in HORIZONTAL]
    walls += [[(site((x,a)),site((x,b)))] for x,a,b in VERTICAL]
    probes=[]
    readings=[]
    for area,filepattern,locations in ((0,"*carl-w*.txt",LAB),(1,"*open-space*.txt",LOUNGE)):
        matched=set()
        for path in sorted(root.glob(filepattern)):
            idx=int(re.search(r'_point_(\d+)_',path.name)[1])
            xy=site(locations[idx])
            matched.add(idx)
            trace=parse_trace(path)
            for j,(tx,digest) in enumerate(zip(transmitters,AP_PINS)):
                values=trace.get(digest)
                if values is not None and len(values)>=5 and np.linalg.norm(tx-xy)>1.:
                    probes.append((area,j,xy))
                    readings.append([np.median(values),len(values),np.median(abs(values-np.median(values)))])
        assert matched==set(locations)
    region, ids = [np.asarray(a) for a in zip(*[(r,j) for r,j,_ in probes])]
    measured,n,mad = np.array(readings).T
    by_band={}
    for frequency in (2.4e9,5.21e9):
        X=np.concatenate([features(transmitters[j],p[None,:],walls,frequency) for _,j,p in probes])
        # Hold out one AP entirely: scan reports and positions of all retained
        # receiver locations remain observation devices, not fitted transmitters.
        res={}
        d=np.array([np.linalg.norm(transmitters[j]-p) for _,j,p in probes])
        known=np.zeros(len(d),dtype=bool)
        for j in np.unique(ids):
            jj=np.flatnonzero(ids==j)
            known[jj[np.argsort(d[jj],kind="stable")[:2]]]=True
        for cols,key in [([0,1],"distance"),([0,1,2],"hard"),([0,1,3],"partial")]:
            yhat=np.zeros_like(measured)
            for j in np.unique(ids):
                test=ids==j
                coef=regression(X[~test][:,cols],measured[~test])
                yhat[test]=X[test][:,cols]@coef
            corrected=yhat.copy()
            for j in np.unique(ids):
                match=ids==j
                a=match&known
                corrected[match]+=np.median(measured[a]-yhat[a])
            res[key]=dict(all=score(measured,yhat),
                          two_anchors_prior=score(measured[~known],yhat[~known]),
                          two_anchors_after=score(measured[~known],corrected[~known]),
                          laboratory=score(measured[region==0],yhat[region==0]),
                          lounge=score(measured[region==1],yhat[region==1]))
        by_band[str(frequency)]=res
    return dict(pairs=len(measured),aps=len(np.unique(ids)),beacons=int(n.sum()),
                lab=int((region==0).sum()),lounge=int((region==1).sum()),
                weak75=int((measured<-75).sum()),median_site_mad_db=float(np.median(mad)),
                registration_error_pixels=err.tolist(), frequency_is_known=False,checks=by_band)


if __name__=="__main__":
    print(json.dumps(evaluate(Path(sys.argv[1])),indent=2,allow_nan=False))
