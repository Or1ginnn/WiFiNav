"""Read-only integrity and route exposure audit of the frozen Train repair pilot."""
import numpy as np

from check_wifinav_cell_boundaries import cells
from wifinav_radio_speed import BASE, PIN, ROOT, load
from wifinav_v2_routes import Field
from wifinav_val_complete import checked
from wifinav_val_replan import sensitivity

PARENT = ROOT/"runtime/diagnostics/wifinav_radio_repair_20261215"
PINS = {
    "run01":"4d09d466904b63409b17a1740ea408133eea29b4d2b0ac9ef307f43f68119bf9",
    "run02":"f007d26846806796cdb0f3af1b012f6ba7f94e2fcd2f5bbd12dae72729941867",
    "stress01":"cbfe8346b9de592cc86368ff411d46c6b0585b41461fbb62de897ca0309bc137",
    "stress02":"1b3b93f21f0719333db82238202f6b96a1610cd6c20ded76a7063e2792fc32cf",
    "confirm01":"c4e131873b7a148a5c3db1b261b09afebf0ceb7be456faece8969b0b5a992e24",
    "confirm02":"9a57eb71ce929613dcca10d63112c1bf940524af1680a1d5234913136725ee30",
}


def read(key, name, index):
    root = PARENT/name
    meta = load(checked(root/(key+".json"),index[name][key]))
    with np.load(checked(root/(key+".npz"),meta["sha"])) as archive:
        return dict(archive)


def audit():
    if not __debug__:
        raise ValueError("Assertions required")
    index = {}
    for name, pin in PINS.items():
        root = PARENT/name
        m = load(checked(root/"manifest.json",pin))
        for k in ("config","summary"):
            checked(root/(k+".json"),m[k])
        index[name] = m["files"]
    layout = load(checked(BASE/"manifest.json",PIN))
    assert all(files.keys()==index["run01"].keys() for files in index.values())
    totals, ranges = np.zeros((2,4),int), []
    n = count = 0
    for key in index["run01"]:
        data = []
        for stage in ("run","stress","confirm"):
            a,b = (read(key,stage+suffix,index) for suffix in ("01","02"))
            assert a.keys()==b.keys() and all(np.array_equal(a[k],b[k],equal_nan=True) for k in a)
            data.append(a)
        r,s,c = data
        assert all(np.array_equal(t[k],c[k]) for k in ("indices","xyz") for t in (r,s))
        ix = c["reviewed_indices"]
        valid = np.isfinite(r["primary"][:,0])
        assert np.array_equal(ix,np.flatnonzero(~valid))
        assert np.array_equal(c["final"][valid],r["primary"][valid,0])
        assert np.all(np.isfinite(c["final"]))
        first = np.where(r["method"][ix]==8,np.nan,r["clean"][ix])
        more = np.full((len(ix),2),np.nan)
        more[c["extra_positions"]] = c["extra"]
        draws = np.column_stack((first,s["trials"][:,:,0],more))
        good = np.isfinite(draws)
        votes = good.sum(axis=1)
        assert (votes>0).all() and np.array_equal(votes,c["votes"])
        assert np.array_equal(draws[np.arange(len(ix)),good.argmax(axis=1)],c["final"][ix])
        low = np.nanmin(draws,axis=1)
        high = np.nanmax(draws,axis=1)
        ranges.extend((high-low)[votes>1])
        for j,gate in enumerate((-84,-75,-67)):
            flips = (low<gate)&(high>=gate)
            assert np.array_equal(flips,c["unstable"][:,j])
            assert np.array_equal((votes>=2)&~flips,c["supported"][:,j])
        n += len(valid)
        count += len(ix)
        sites = c["indices"][ix]
        uncertain = sites[~c["supported"][:,1]]
        folder = BASE/key
        meta = load(checked(folder/"result.json",layout["files"][key]))
        channel = "channel/"+key[:-3]+".npz"
        field = Field(folder/channel,dict(sha256=meta["files"][channel]))
        mask = np.isin(np.arange(len(field.db)),uncertain)
        graph = "graph/"+key.split(".")[0]+".routes.json"
        geo = load(checked(folder/graph,meta["files"][graph]))["tasks"]
        radio = load(checked(folder/"new"/(key[:-3]+".json"),meta["sha"]))["tasks"]
        for row in radio:
            for i,coords in enumerate((geo[str(row["row"])]["local"],row["route"])):
                path = np.array(coords)
                edges = [(j,j+1) for j in range(len(path)-1)]
                parts = cells(path,edges,field.tree,np.arange(len(field.db)))
                touched = {v for line in parts.values() for v,length in line if length>0}
                totals[i] += [1,bool(touched.intersection(sites)),bool(touched.intersection(uncertain)),
                              sensitivity(field,path,mask)["sensitive"]]
    assert (n,count)==(3200,117)
    print("points, repaired, multi-budget, median range",n,count,len(ranges),np.median(ranges))
    print("all, touch repaired, touch unsupported, possible 2 m flip",totals.tolist())


if __name__=="__main__":
    audit()
