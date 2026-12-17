"""Propose new Train sites using all mountable candidates and paired map branches."""
from pathlib import Path
import shutil
import sys

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from wifinav_dense_radio import SOURCE,PIN,inputs,load,checked,digest,write,commit,ROOT
import wifinav_retest_radio as radio
from wifinav_site import part,probe_ids


def incidence(groups,z):
    """One test per origin/destination. One vote even with multiple alternatives."""
    base,alt,keys=[],[],[]
    for n,g in enumerate(groups):
        for e in g[1:]:
            if not e['islands']:
                continue
            base.append(g[0])
            alt.append(e)
            keys.append(n)
    if not keys:
        return None
    def matrix(lines):
        ds,ix=zip(*(part(z,e)[1:] for e in lines))
        return csr_matrix((np.concatenate(ds),np.concatenate(ix),np.cumsum([0]+list(map(len,ds)))),
                          shape=(len(lines),len(z['rx'])))
    return matrix(base),matrix(alt),np.unique(keys,return_inverse=True)[1]


def rank(table,depth):
    """Geometry proxy only. Reward asymmetric obstruction, not maximal obstruction."""
    a,b,key=table
    la,lb=(np.asarray(v.sum(axis=1)) for v in (a,b))
    extra=np.maximum(0,lb-la)
    votes=[]
    for k in (1,2,3):
        blocked=(depth>=k).astype(float)
        x,y=a@blocked,b@blocked
        # Compare absolute blocked length. Saturate individual pair contributions.
        gain=np.minimum(2.,np.maximum(0.,x-y-extra))
        gain*=np.maximum(0.,1-y/lb)
        pair=np.zeros((key.max()+1,depth.shape[1]))
        np.maximum.at(pair,key,gain)
        votes.append(pair)
    scores=np.mean(votes,axis=0)
    return np.column_stack((scores.sum(axis=0),(scores>=.5).sum(axis=0)))


def traces(scene,xyz,rx):
    """Count up to three separated surface hits between actual antenna heights."""
    import mitsuba as mi
    from run_objectnav_ap_radio import habitat_to_glb
    tx=habitat_to_glb(xyz,1.6)
    end=habitat_to_glb(rx,.6)
    n=len(end)
    output=np.empty((n,len(tx)),np.uint8)
    step=max(1,100000//n)
    for i in range(0,len(tx),step):
        a=np.repeat(tx[i:i+step],n,axis=0)
        delta=np.tile(end,(len(a)//n,1))-a
        length=np.linalg.norm(delta,axis=1)
        direction=delta/length[:,None]
        d=mi.Vector3f(*direction.T)
        start=np.full(len(a),.01)
        count=np.zeros(len(a),np.uint8)
        active=start<length-.01
        for _ in range(3):
            ray=mi.Ray3f(mi.Point3f(*(a+start[:,None]*direction).T),d)
            ray.maxt=mi.Float(np.maximum(length-start-.01,0))
            hit=scene.ray_intersect(ray,active=mi.Bool(active))
            active &= np.asarray(hit.is_valid())
            count+=active
            start[active]+=np.asarray(hit.t)[active]+.15
            active &= start<length-.01
        output[:,i:i+step]=count.reshape(-1,n).T
    return output


def propose(root,structure=False):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(6)
    from wifinav_ap_preview import check_mesh
    from run_objectnav_ap_radio import physical_mesh
    root.mkdir()
    if structure:
        from audit_objectnav_ap_reproduction import StructuralRays
        prior=SOURCE.parent/'wifinav_siting_20261217/new02/fresh'
        pin='ecadc843144e58386983156337948fb397fbcc39e7bd3051d1be8961c9eb3ce6'
        first=load(checked(prior/'plan.json',pin))
        last=load(checked(prior/'screen.json',first['screen']))
    out=root/'fresh'
    out.mkdir()
    old=load(checked(SOURCE/'fresh/plan.json',PIN))
    checked(SOURCE/'geo/manifest.json',old['geo'])
    screens=load(checked(SOURCE/'fresh/screen.json',old['screen']))
    audit={}
    jobs=[]
    for key in screens:
        info,g,fid,previous=inputs(key)
        _,z=radio.read(SOURCE/'geo',key)
        groups=info['probes']
        table=incidence(groups,z)
        if table is None:
            audit[key]=dict(skip='no paired map channel')
            continue
        pool=load(checked(ROOT/info['pool'],info['pool_sha']))['floors'][fid]['candidates']
        xyz=np.array([e['xyz'] for e in pool])
        mesh=physical_mesh(ROOT/'data/scene_datasets'/g['source_ref'])[0]
        floor,vertical,space,roof=check_mesh(mesh,xyz)
        distance=cKDTree(z['ground']).query(xyz[:,::2])[0]
        valid=floor & vertical & space & roof & (distance<=.03) & (abs(xyz[:,1]-g['floors'][fid]['y'])<=.28)
        ids=np.flatnonzero(valid)
        used=probe_ids(groups,z)
        hits=np.zeros((len(z['rx']),len(ids)),np.uint8)
        hits[used]=traces(StructuralRays(g).scene if structure else mesh,xyz[ids],z['rx'][used])
        scores=rank(table,hits)
        measured={j['site']['index'] for j in previous}
        assert measured<=set(ids)
        candidates=sorted((dict(index=int(i),xyz=pool[i]['xyz'],proxy=float(s),pairs=int(n))
                           for i,(s,n) in zip(ids,scores)),key=lambda v:(-v['proxy'],-v['pairs'],v['index']))
        # Forward the best unmeasured candidate. Previously simulated sites remain controls.
        tested=set(measured)
        if structure:
            assert set(ids)=={r['index'] for r in last[key]['ranked']}
            tested.add(last[key]['proposed']['index'])
        pick=next(r for r in candidates if r['index'] not in tested)
        site=dict(index=pick['index'],xyz=pick['xyz'])
        jobs.append(dict(key=key,j=1000+site['index'],site=site))
        audit[key]=dict(pool=len(pool),old=[j['index'] for j in screens[key]['sites']],
                        measured=sorted(measured),ranked=candidates,proposed=site)
        write(root/(key+'.json'),audit[key])
        print(key,len(pool),len(ids),len(screens[key]['sites']),pick,flush=True)
    assert len(jobs)==6
    shutil.copytree(SOURCE/'geo',root/'geo')
    write(out/'screen.json',audit)
    write(out/'plan.json',dict(commit=commit(),structure=structure,prior=pin if structure else None,code=digest(Path(radio.__file__)),scope='fresh',
         geo=old['geo'],source=PIN,selector=digest(Path(__file__)),screen=digest(out/'screen.json'),
         jobs=jobs[::-1],seed=86,primary=[200000,12],specs=radio.SPECS))
    print(digest(out/'plan.json'))


if __name__=='__main__':
    if sys.argv[2:] not in ([],['structure']):
        raise SystemExit('provide output folder and optional structure')
    propose(Path(sys.argv[1]),bool(sys.argv[2:]))
