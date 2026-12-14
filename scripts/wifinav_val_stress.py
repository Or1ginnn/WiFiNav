"""Independent 1M-ray sensitivity check of every through-only site on either route set."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
import argparse
import multiprocessing
from collections import defaultdict

import numpy as np

from wifinav_val_complete import (REF, REF_SHA, ROOT, commit, digest, checked, load, save,
                                  isolate_receivers)
from wifinav_val_refine import simulate_floor

STRESS=dict(samples=1000000,cap=1200000,depth=12,seed=86,batch=8)


def touched(field, path, mask):
    from check_wifinav_cell_boundaries import cells
    parts=cells(np.array(path),[(i,i+1) for i in range(len(path)-1)],field.tree,
                np.arange(len(mask)))
    return {i for line in parts.values() for i,length in line if length>0 and mask[i]}


def inputs():
    from wifinav_val_overlay import read_floor, read_index
    index=read_index()
    ref=load(checked(REF/"manifest.json",REF_SHA))
    for stem,pin in ref["files"].items():
        field,mask,updated=read_floor(index,stem)
        orig=load(checked(REF/f"{stem}.json",pin))["tasks"]
        tasks=[]
        ids=set()
        for current,prior in zip(updated,orig):
            assert current["row"]==prior["row"]
            for name,entry in (("fixed",prior),("after",current)):
                ids.update(touched(field,entry["route"],mask))
                tasks.append((name,entry["row"],entry["route"]))
        yield stem,field,mask,np.array(sorted(ids),int),tasks


def prepare(dest):
    assert ROOT/"runtime/diagnostics" in dest.parents
    dest.mkdir()
    targets={s:i.tolist() for s,_,_,i,_ in inputs()}
    save(dest/"schedule.json",dict(commit=commit(),config=STRESS,targets=targets,
         source=load(ROOT/"configs/benchmark/wifinav_val_completion.json")))
    print("sites",sum(map(len,targets.values())),flush=True)


def run(dest,workers):
    settings=load(dest/"schedule.json")
    assert settings["commit"]==commit() and settings["config"]==STRESS
    jobs=[(*s.split("."),np.array(idx[k:k+40]),dest) for s,idx in settings["targets"].items()
          for k in range(0,len(idx),40)]
    files={}
    print("jobs",len(jobs),flush=True)
    with ProcessPoolExecutor(workers,initializer=isolate_receivers,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        for f in as_completed([pool.submit(simulate_floor,j,STRESS) for j in sorted(jobs,key=lambda j:-len(j[2]))]):
            name,meta=f.result()
            files[name]=meta
            print(name,flush=True)
    assert len(files)==len(jobs)
    save(dest/"files.json",dict(files=files,schedule=digest(dest/"schedule.json")))
    print("Complete",len(files),flush=True)


def verify(dest):
    from wifinav_val_overlay import read_index
    from wifinav_val_replan import measure, sensitivity
    files=load(dest/"files.json")
    schedule=load(checked(dest/"schedule.json",files["schedule"]))
    assert schedule["config"]==STRESS and schedule["commit"]==commit()
    assert schedule["source"]==load(ROOT/"configs/benchmark/wifinav_val_completion.json")
    root,manifest,_=read_index()
    rows=load(checked(root/"comparison.json",manifest["comparison"]))["rows"]
    base={(r["stem"],r["row"]):r for r in rows}
    stats=defaultdict(int)
    results=[]
    for stem,field,mask,ids,tasks in inputs():
        assert schedule["targets"][stem]==ids.tolist()
        for k in range(0,len(ids),40):
            idx=ids[k:k+40]
            name=f"{stem}.{idx[0]}.npz"
            meta=files["files"][name]
            assert all(size>1 or n<STRESS["cap"] for _,size,n in meta["counts"])
            with np.load(checked(dest/name,meta["sha"])) as z:
                assert np.array_equal(idx,z["index"])
                ok=np.isfinite(z["clean"])
                stats["total"]+=len(idx)
                stats["recovered"]+=int(ok.sum())
                for t in (-84,-75,-67):
                    stats[str(t)]+=int((z["clean"]>=t).sum())
                field.db[idx[ok]]=z["clean"][ok]
                mask[idx[ok]]=False
        for name,row,path in tasks:
            xyz=np.array(path)
            new=measure(field,xyz)
            old=base[stem,row][name]
            test=sensitivity(field,xyz,mask)
            stats[name+"_changed"]+=int((new["longest"]>2)!=(old["longest"]>2))
            stats[name+"_pass"]+=int(new["longest"]<=2)
            stats[name+"_sensitive"]+=int(test["sensitive"])
            results.append([stem,row,name,new,test])
    assert len(results)==2000
    save(dest/"stress.json",dict(stats=stats,results=results,files=digest(dest/"files.json")))
    print(dict(stats))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("prepare","run","verify"))
    p.add_argument("dest",type=Path)
    p.add_argument("--workers",type=int,default=16)
    a=p.parse_args()
    assert __debug__
    if a.action=="run":
        run(a.dest.resolve(),a.workers)
    elif a.action=="prepare":
        prepare(a.dest.resolve())
    else:
        verify(a.dest.resolve())
