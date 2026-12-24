"""Independent spatial evaluation on Mendeley Data doi:10.17632/6x9xnbn6yr.1.

Credit: S. N. Sugandha, S. K. Debnath and P. Mostofa, CC BY 4.0. Inputs are the original
two numeric tables. Extracting only numeric values and using a spatial split.
"""
from pathlib import Path
import numpy as np, json, zipfile, hashlib
import xml.etree.ElementTree as ET

def room_data(root):
    rows = []
    for i, sha in enumerate(("058a1fea365dc542b13293e6e6c738bd2e77be0a614f718de01d9c0e4e41bae8",
                             "48a4d9e5d14851deb3a68a94eeb0f6fb2836e1fe8223373582ae003b8229094a"),1):
        f = root/f"Final-ap-{i} dataset.xlsx"
        assert hashlib.sha256(f.read_bytes()).hexdigest()==sha
        with zipfile.ZipFile(f) as z:
            sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            for r in sheet.findall(".//{*}row")[1:]:
                v = [x.findtext("{*}v") for x in r.findall("{*}c")]
                if not any(v):
                    continue
                assert len(v)==7
                rows.append([i,*map(float,v[1:])])
    return np.array(rows).T

def distances(x,y):
    return np.linalg.norm(x[:,None,:]-y[None,:,:],axis=2)


def evaluate(train, test, data):
    ap,x,y,u,v,r,d = data
    xy = np.column_stack((u,v))
    design = np.column_stack((np.ones(len(ap)),-10*np.log10(np.maximum(d,1.))))
    coeff = np.linalg.lstsq(design[train],r[train],rcond=None)[0]
    base = design@coeff
    residual = r-base
    # Shared, in-building residual model. Select exponential covariance
    # parameters from within-AP training pairs only.
    pairs = []
    for site in [1,2]:
        ix = train&(ap==site)
        i,j = np.triu_indices(ix.sum(),1)
        dist = np.linalg.norm(xy[ix][i]-xy[ix][j],axis=1)
        pairs.append(np.stack([dist, .5*(residual[ix][i]-residual[ix][j])**2]))
    dist,gamma = np.hstack(pairs)
    bins = np.arange(.5,8.01,.5)
    dg = []
    for a,b in zip(bins,bins[1:]):
        ok = (dist>=a)&(dist<b)
        if ok.sum()>=10:
            dg.append((dist[ok].mean(),gamma[ok].mean()))
    t,z = np.array(dg).T
    # Nonnegative nugget and spatial variance, including boundary cases.
    candidates = []
    for scale in np.geomspace(.4,10,100):
        model = np.column_stack((np.ones(len(t)),1-np.exp(-t/scale)))
        for keep in [[0,1],[1],[0]]:
            pars = np.zeros(2)
            pars[keep] = np.linalg.lstsq(model[:,keep],z,rcond=None)[0]
            if min(pars)>=0:
                candidates.append((np.mean((model@pars-z)**2),scale,*pars))
    _,scale,nugget,variance = min(candidates)
    pred = base.copy()
    for site in [1,2]:
        tr,ev = train&(ap==site), test&(ap==site)
        kernel = variance*np.exp(-distances(xy[tr],xy[tr])/scale)
        kernel += (nugget+1.e-6)*np.eye(tr.sum())
        k = variance*np.exp(-distances(xy[ev],xy[tr])/scale)
        pred[ev] += k@np.linalg.solve(kernel,residual[tr])
    def score(a):
        diff = a[test]-r[test]
        return dict(mae=float(abs(diff).mean()),rmse=float(np.sqrt((diff**2).mean())),
                    p95=float(np.percentile(abs(diff),95)),bias=float(diff.mean()))
    return dict(train=int(train.sum()),test=int(test.sum()),p0=float(coeff[0]),n=float(coeff[1]),
                range_m=float(scale),residual_sd=float(variance**.5),nugget_sd=float(nugget**.5),
                ldpl=score(base),corrected=score(pred))


def run(root):
    data=room_data(root)
    ap,x,y,u,v,r,d=data
    far = d>1.
    assert len(d)==1628 and far.sum()==1618 and np.max(abs(np.hypot(u-x,v-y)-d))<.0051
    north = (u<=22.4)&(v>=9.62)&far
    assert north.sum()==454
    # Anchor one of each four grid intersections. Both APs have the same spatial split.
    anchor = (np.rint(u/.80).astype(int)%2==0)&(np.rint(v/.74).astype(int)%2==0)
    return dict(north=evaluate(far&~north,north,data),
                grid=evaluate(far&anchor,far&~anchor,data))


if __name__=="__main__":
    import sys
    print(json.dumps(run(Path(sys.argv[1])),indent=2,allow_nan=False))
