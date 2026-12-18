"""Val geometry only. Compare direct obstructions to both branches at physical heights.
No alternate transmitters in the benchmark and no use of Val episodes or models."""
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp
import sys
import numpy as np
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree
from wifinav_branch_sites import rank,traces
from wifinav_position import checked,digest,load,write,commit,archive,ROOT,BASE,sources,SCREEN,PROBE
from wifinav_position_bound import SITES
from wifinav_position_compare import geometry
from wifinav_detour import alternatives,pairs
from wifinav_spatial import pieces

SHADOW='2b13884ab737fa8db49a18cb9ecf29242f40cabfd0719be6960087a13271a4e6'


def propose(sites,rounds):
    # Only a suggestion to simulate. Require strict improvement over the original on both seeds.
    better=[j for j in range(1,len(sites)) if all(r['scores'][j][0]>r['scores'][0][0]+1e-6 and
            r['scores'][j][1]>=r['scores'][0][1] for r in rounds)]
    def key(j):
        return (min(r['scores'][j][0]-r['scores'][0][0] for r in rounds),
                sum(r['scores'][j][1] for r in rounds),-sites[j]['rank'])
    return max(better,key=key) if better else 0


def graph_file(job):
    root,out,k,points,info=job
    p,m,_,centers=geometry(root/'shadow01',k,'val')
    h=archive(out/(k+'.npz'),p=p,data=m.data,indices=m.indices,indptr=m.indptr,centers=centers)
    return k,h


def work(job):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from run_objectnav_ap_radio import physical_mesh
    root,out,k,points,info=job
    g=load(checked(ROOT/info['geometry'],info['sha']))
    asset=ROOT/'data/scene_datasets'/g['source_ref']
    scene=physical_mesh(asset)[0]
    floor=load(checked(SCREEN,PROBE))
    xyz=np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
    tree=cKDTree(xyz[:,::2])
    geom=out.parent/'sight_graph01'
    meta=load(geom/'manifest.json')
    assert meta['code']==digest(Path(__file__)) and meta['geometry']==SHADOW
    with np.load(checked(geom/(k+'.npz'),meta['files'][k])) as z:
        p,centers=z['p'],z['centers']
        mat=csr_matrix((z['data'],z['indices'],z['indptr']),shape=(len(p),len(p)))
    index=cKDTree(p[:,::2])
    results=[]
    for run,cfg in enumerate(floor['config']):
        short,detour,keys=[],[],[]
        for n,(_,_,path) in enumerate(pairs(mat,k,cfg['seed'])):
            for line,_,islands in alternatives(p,mat,index,path,centers):
                if islands:
                    short.append(path)
                    detour.append(line)
                    keys.append(n)
        assert n+1==floor['floors'][k]['runs'][run]['n']
        def matrix(lines):
            cells=[pieces(p[line],tree) for line in lines]
            return csr_matrix((np.concatenate([v[2] for v in cells]),np.concatenate([v[1] for v in cells]),
                        np.cumsum([0]+[len(v[1]) for v in cells])),shape=(len(cells),len(xyz)))
        if keys:
            a,b=matrix(short),matrix(detour)
            used=np.union1d(a.indices,b.indices)
            depth=traces(scene,np.array([v['xyz'] for v in points]),xyz[used])
            scores=rank((a[:,used],b[:,used],np.unique(keys,return_inverse=True)[1]),depth)
        else:
            used=[]
            scores=np.zeros((len(points),2))
        results.append(dict(seed=cfg['seed'],pairs=n+1,eligible=len(set(keys)),cells=len(used),
                            scores=scores.tolist()))
    choice=propose(points,results)
    dest=out/(k+'.json')
    write(dest,dict(key=k,rounds=results,points=points,priority=choice))
    print(k,len(points),choice,flush=True)
    return k,digest(dest)


def run(root,out):
    records=load(checked(root/'sites01/sites.json',SITES))['floors']
    config=load(checked(root/'shadow01/fresh/plan.json',SHADOW))
    checked(root/'shadow01/geo/manifest.json',config['geo'])
    grid,_=sources()
    args=[(root,out,k,r['points'],grid[k]) for k,r in records.items() if r['status']=='compare']
    assert len(args)==32 and sum(len(a[3]) for a in args)==len(config['jobs'])
    build=out.name=='sight_graph01'
    inputs=None if build else digest(out.parent/'sight_graph01/manifest.json')
    out.mkdir()
    with ProcessPoolExecutor(10,mp_context=mp.get_context('spawn')) as pool:
        files=dict(pool.map(graph_file if build else work,args))
    write(out/'manifest.json',dict(commit=commit(),code=digest(Path(__file__)),sites=SITES,inputs=inputs,
         geometry=SHADOW,probes=PROBE,files=files))
    print(digest(out/'manifest.json'))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
