"""2 cm paired on-line audit. Look for close feasible witnesses for strict changes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import numpy as np
from scipy.spatial import cKDTree
from wifinav_hand_review import HAND
from wifinav_branch_dense import SRC,inputs,compute,validate,archive,grouping
from wifinav_dense_examples import read,NAV
from wifinav_grid2 import checked,write,digest,load,commit,ranges
from wifinav_retest_radio import read as sparse
from wifinav_site import part
from wifinav_spatial import pieces
from wifinav_trade import price,Network,evaluate,nav,offset,build,Engine
from wifinav_trade_tasks import attach
from wifinav_recovery import score
from wifinav_dense_check import block

REVIEW='ddecf9d2b2ec3a3037a6a062a3ec2a112df4921baf5c672825bf8b389ea71757'


def cases(root):
    report=load(checked(root/'review01/review.json',REVIEW))
    assert report['radio']==HAND
    for f in report['floors']:
        for name,s in f['sites'].items():
            if not name.startswith('h'):
                continue
            chosen=[(t['id'],r['pick'],r['change']) for t,r in zip(f['tasks'],s['rows'])
                    if r['change'] or (r['material'] and name==f['selected']['first'])]
            if chosen:
                yield f['key'],dict(index=s['index'],xyz=s['xyz']),chosen


def cut(points,d,tree):
    # Preserve the original 3D length of each straight subsegment. The radio
    # cells are assigned in XZ. Each subdivision inherits the same slope.
    q=np.insert(points,1,0.,axis=1)
    p,ids,ds=pieces(q,tree)
    flat=np.linalg.norm(np.diff(points,axis=0),axis=1)
    assert (flat>0).all()
    j=np.searchsorted(np.cumsum(flat),np.cumsum(ds)-ds*.5)
    values=ds*(d/flat)[np.minimum(j,len(d)-1)]
    assert abs(values.sum()-d.sum())<1.e-6
    return p,ids,values


def local(z,native):
    points,edges,geo=attach(z['p'],z['ij'],native)
    dist=cKDTree(points[geo,::2]).query(np.nan_to_num(points[:,::2]))[0]
    edges=edges[(dist[edges]<=.48).all(axis=1)]
    return points,edges,geo


def graph(engine,p,e,tree):
    ids=np.arange(len(tree.data))
    for i in range(0,len(e),8192):
        yield from engine.batch(p,e[i:i+8192],tree,ids)


def prepare(out):
    out.mkdir()
    build(out/'segments.so',False)
    engine=Engine(out/'segments.so',False)
    jobs=[]
    for key,site,chosen in cases(out.parent):
        info,z=sparse(out.parent/'run01/geo',key)
        _,dense=read(SRC,key)
        tree=cKDTree(dense['xyz'][:,::2])
        native={t['source_row']:np.array(t['native']) for t in inputs(key)[1]['tasks']}
        lines={t['row']:t['lines'] for t in info['rows']}
        ids=set()
        for row,pick,strict in chosen:
            for i in (0,pick):
                p,d,_=part(z,lines[row][i])
                ids.update(cut(p,d,tree)[1].tolist())
            if strict:
                p,e,geo=local(dense,native[row])
                ids.update(int(k) for a,b,parts in graph(engine,p,e,tree) for k,d in parts)
        jobs.append(dict(key=key,site=site,rows=chosen,ids=sorted(ids)))
        print(key,site['index'],len(chosen),len(ids),flush=True)
    write(out/'plan.json',dict(commit=commit(),review=REVIEW,nav=NAV,jobs=jobs))
    print(digest(out/'plan.json'))


def run(out):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    cfg=load(out/'plan.json')
    pin=digest(out/'plan.json')
    assert cfg['commit']==commit() and cfg['review']==REVIEW and cfg['nav']==NAV
    for j,entry in enumerate(cfg['jobs']):
        key=entry['key']
        _,g,fid,_=inputs(key)
        _,z=read(SRC,key)
        g['floors'][fid]['candidates']=[entry['site']]
        xyz=z['xyz'][entry['ids']]
        with TemporaryDirectory(dir=out) as tmp,grouping('pair'):
            world,structure=make_scene(g,Path(tmp))
            for a,b in ranges(len(xyz)):
                sub=out/f'{j}_{a}'
                try:
                    sub.mkdir()
                except FileExistsError:
                    continue
                arrays,stats=compute(world,g,fid,xyz[a:b])
                write(sub/'done.json',dict(job=j,start=a,end=b,counts=validate(arrays,b-a),stats=stats,
                     sha=archive(sub/'rx.npz',**arrays),plan=pin,gpu=os.environ['CUDA_VISIBLE_DEVICES']))
                print(j,a,b,flush=True)
            del world,structure


def check(out):
    from wifinav_v2_routes import legal
    from audit_objectnav_benchmark import physical_check
    cfg=load(out/'plan.json')
    pin=digest(out/'plan.json')
    engine=Engine(out/'segments.so',False)
    rows=[]
    blocks=[]
    for j,entry in enumerate(cfg['jobs']):
        key=entry['key']
        raw,z=sparse(out.parent/'run01/geo',key)
        lines={t['row']:t['lines'] for t in raw['rows']}
        info,g,fid,_=inputs(key)
        finder,y,tol=nav(info,g,fid)
        _,dense=read(SRC,key)
        tree=cKDTree(dense['xyz'][:,::2])
        native={t['source_row']:np.array(t['native']) for t in g['tasks']}
        db=np.full(len(tree.data),np.nan)
        u=np.ones(len(db),bool)
        for a,b in ranges(len(entry['ids'])):
            ix=entry['ids'][a:b]
            db[ix],u[ix],h=block(out/f'{j}_{a}',pin,dict(job=j,start=a,end=b))
            blocks.append(h)
        for row,pick,strict in entry['rows']:
            pair=[]
            for i in (0,pick):
                p,d,_=part(z,lines[row][i])
                parts=cut(p,d,tree)
                v=score(parts,db,u)
                v.update(uncertain=bool(u[parts[1]].any()),cost=price(zip(db[parts[1]],parts[2])))
                pair.append(v)
            rec=dict(key=key,site=entry['site']['index'],row=row,pair=pair,strict=strict,pick=pick)
            rows.append(rec)
            if strict:
                p,e,geo=local(dense,native[row])
                links=((a,b,[(db[int(k)],d) for k,d in parts]) for a,b,parts in graph(engine,p,e,tree)
                       if not any(u[int(k)] for k,d in parts))
                net=Network(p,links,lambda a,b:legal(finder,p[a],p[b],y,tol))
                witness=net.solve(geo[0],geo[-1],2.)
                if witness:
                    path,cost=witness
                    alt=evaluate(p,path,tree,db,u)
                    physical_check(finder,p[path].tolist(),y,tol)
                    assert alt['high']<=2+1.e-9 and not alt['uncertain'] and abs(cost-alt['cost'])<1.e-7
                    span,gap=offset(native[row][:,::2],p[path][:,::2])
                    rec.update(local=dict(length=alt['length'],high=alt['high'],exposed=alt['exposed'],
                              gap=gap,span=span,points=np.rint(p[path][:,::2]*1000).astype(int).tolist()))
            print(row,[round(v['high'],3) for v in pair],rec.get('local',{}).get('length'),flush=True)
    write(out/'fine.json',dict(commit=commit(),plan=pin,review=REVIEW,blocks=blocks,rows=rows))
    print(digest(out/'fine.json'))


if __name__=='__main__':
    {'prepare':prepare,'run':run,'check':check}[sys.argv[1]](Path(sys.argv[2]))
