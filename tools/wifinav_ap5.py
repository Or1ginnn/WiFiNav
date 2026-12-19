"""Full 5 cm radio screening on fixed Val geometry. No designated detours."""
from pathlib import Path
import sys
import numpy as np
from scipy.spatial import cKDTree
import wifinav_swap25 as sim
from wifinav_grid2 import checked, load, write, digest, commit, ranges
from wifinav_position import BASE, ROOT, scene, sources
from wifinav_position_bound import SITES
from wifinav_swap_compare import old

STEP = .05
PREVIOUS = '11c0a416e6bf1ea398ffcd7cc5cdebaf443c64d1323857b706e99cf4240f7743'
CHANGED = {'local','separated','channel'}


def baseline(out, prior):
    """Recreate the receiver lattice from the navmesh, independent of any AP."""
    m = load(checked(prior/'manifest.json',PREVIOUS))
    f = load(checked(prior/'protocol.json',m['protocol']))['floors']
    grid = sources()[0]
    assert len(f)==11 and sum(map(len,f.values()))==134
    out.mkdir()
    meta = {}
    for k,ids in f.items():
        info = grid[k]
        g,finder,mesh = scene(info)
        origin = finder.get_bounds()[0]
        assert old(k)['mesh']==mesh and set(old(k)['rows'])==set(ids)
        view = finder.get_topdown_view(STEP,info['y'],g['config']['floor_tolerance_m'])
        r,c = np.nonzero(view)
        rx = np.column_stack((float(origin[0])+STEP*c,np.full(len(r),info['y']),float(origin[2])+STEP*r))
        assert len(rx) and np.isfinite(rx).all()
        np.save(out/(k+'.npy'),rx)
        meta[k] = dict(rx=digest(out/(k+'.npy')),n=len(r),mesh=mesh)
    write(out/'grid.json',dict(commit=commit(),step=STEP,floors=meta))
    print(digest(out/'grid.json'),sum(x['n'] for x in meta.values()))


def probes(line, tree):
    """Two pairs of lateral tests, never joined into routes."""
    p = np.asarray(line)
    s = np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
    n = max(1,int(np.ceil(s[-1]/.12)))
    d = s[-1]*(np.arange(n)+.5)/n
    def at(q):
        return np.column_stack([np.interp(q,s,v) for v in p.T])
    mid = at(d)
    v = (at(d+.055)-at(d-.055))[:,::-1]*[1,-1]
    normal = v/np.maximum(1e-8,np.linalg.norm(v,axis=1,keepdims=True))
    pts = mid[:,None,:]+normal[:,None,:]*np.array([-.65,-.3,.3,.65])[:,None]
    delta,idx = tree.query(pts)
    return np.concatenate([mid[:,None,:],tree.data[idx]],axis=1),delta<.025,s[-1]/n


def contrast(depth, valid, step):
    """Score short, avoidable shadow transitions. A uniformly blocked corridor scores zero."""
    mid = depth[:,0,:]
    side = np.where(valid[:,:,None],depth[:,1:,:],4).min(axis=1)
    gain = np.zeros(depth.shape[-1])
    for level in (1,2,3):
        blocked = mid>=level
        avoidable = (blocked & (side<level)).sum(axis=0)*step
        gain += np.minimum(1.,avoidable/.45)*(1.-blocked.mean(axis=0))
    return gain/3


def nominate(out,prior,pin):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(5)
    from wifinav_branch_sites import traces
    from run_objectnav_ap_radio import physical_mesh
    from wifinav_val_complete import BASE as val
    grid = sources()[0]
    m = load(checked(prior/'manifest.json',PREVIOUS))
    meta = load(checked(out/'grid.json',pin))
    assert meta['commit']==commit() and meta['step']==STEP
    sites = load(checked(sim.PRE/'sites01/sites.json',SITES))['floors']
    jobs, ranking = [],{}
    for k,v in sorted(meta['floors'].items(),key=lambda x:x[1]['n']):
        info = grid[k]
        s,fid = k.split('.')
        ref = sites[k]
        pool = load(checked(val/(s+'.pool.json'),ref['pool']))['floors'][fid]['candidates']
        xyz = np.array([a['xyz'] for a in pool])
        passed = np.ones(len(pool),bool)
        for a in ref['rejected']:
            assert a['xyz']==pool[a['rank']-1]['xyz']
            passed[a['rank']-1] = False
        orig = ref['points'][0]
        assert passed.sum()==ref['passing'] and not orig['failed'] and orig['xyz']==info['ap']
        # One independent challenger from the earlier pilot, using aggregate counts only.
        shortlist = []
        for j in (1,2,3):
            name = f'{k}.{j}.json'
            x = load(checked(prior/name,m['files'][name]))
            values = [r['kind'] for r in x['rows'].values()]
            shortlist.append((sum(a in CHANGED for a in values),-values.count('over'),
                              -values.count('unknown'),-x['site']['rank']))
        second = -max(shortlist)[3]-1
        assert passed[second]
        distance = np.linalg.norm((xyz-orig['xyz'])[:,::2],axis=1)
        far = np.linalg.norm((xyz-xyz[second])[:,::2],axis=1)
        ids = np.flatnonzero(passed & (distance>=1.3) & (far>=1.3))
        g = load(checked(ROOT/info['geometry'],info['sha']))
        world = physical_mesh(checked(ROOT/'data/scene_datasets'/g['source_ref'],ref['asset']))[0]
        ground = np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
        tree = cKDTree(ground[:,::2])
        samples = [probes(r['base']['points'],tree) for r in old(k)['rows'].values()]
        xz = np.concatenate([a for a,b,c in samples]).reshape(-1,2)
        rx = np.column_stack([xz[:,0],np.full(len(xz),info['y']),xz[:,1]])
        hits = traces(world,xyz[ids],rx).reshape(-1,5,len(ids))
        score = np.zeros(len(ids))
        start = 0
        for a,b,c in samples:
            score += contrast(hits[start:start+len(a)],b,c)
            start += len(a)
        assert start==len(hits) and np.max(score)>0
        ranking[k] = dict(scores={str(i+1):float(w) for i,w in zip(ids,score)},previous=shortlist)
        choices = [orig['rank']-1,second,int(ids[score.argmax()])]
        for j,i in enumerate(choices):
            assert passed[i] and (j==0 or distance[i]>=1.29999)
            site = dict(rank=i+1,xyz=pool[i]['xyz'],failed=[],distance=float(distance[i]))
            jobs.append(dict(key=f'{k}.{j}',floor=k,slot=j,prior=orig,site=site,geometry=info['sha'],**v))
        print(k,len(ids),[i+1 for i in choices],flush=True)
    assert len(jobs)==33
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(sim.__file__)),driver=digest(Path(__file__)),
          original=sim.ORIGINAL,previous=PREVIOUS,sites=SITES,grid=pin,spec=sim.SPEC,step=STEP,
          aim=.5,rule='strict cost gain or rescue, no increase of over or unknown by floor',
          ranking=ranking,jobs=jobs))
    print(digest(out/'plan.json'),sum(len(list(ranges(t['n']))) for t in jobs))


def inputs(out,job,grid):
    k = job['floor']
    info = grid[k]
    g,fid,_ = sim.inputs(dict(job,key=k,grid=info['grid'],n=info['n']),grid)
    rx = np.load(checked(out/(k+'.npy'),job['rx']))
    assert len(rx)==job['n'] and job['key']==f"{k}.{job['slot']}"
    return g,fid,rx


def render(out,pin):
    spec = load(checked(out/'plan.json',pin))
    assert spec['driver']==digest(Path(__file__)) and spec['step']==STEP
    sim.run(out,pin,resolve=lambda job,grid:inputs(out,job,grid))


if __name__=='__main__':
    mode,folder,*rest = sys.argv[1:]
    if mode=='render':
        render(Path(folder),*rest)
    else:
        {'grid':baseline,'nominate':nominate}[mode](Path(folder),Path(rest[0]),*rest[1:])
