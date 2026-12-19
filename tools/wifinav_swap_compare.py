"""Verify every frozen block, then reroute on the exact original graph and stops."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys
import time
import numpy as np
from wifinav_swap25 import (PRE,ORIGINAL,BASE,checked,load,digest,write,archive,commit,
    sources,inputs,jobs,ranges,validate,SPEC)
from wifinav_position import scene,evaluator,tasks
from wifinav_through import tiny

PLAN='11628feb35c76dfc7513d339c677d854acd56f8e3498dfe4ea1b3dd4d116a451'
SEGMENTS='3509480268950b2284517982051e3f2dbc5f19e54a44f55c266e48327a7b4050'


def frozen(root):
    p=load(checked(root/'plan.json',PLAN))
    assert p['jobs']==sorted(jobs(),key=lambda v:(-v['n'],v['key'])) and p['spec']==SPEC
    return p['jobs']


def old(k):
    d=PRE/'base01'
    m=load(checked(d/'manifest.json',ORIGINAL))
    rec=load(checked(d/(k+'.json'),m['files'][k]))
    assert rec['key']==k and rec['plan']==m['plan']
    assert load(checked(d/'plan.json',rec['plan']))['spec']==SPEC
    return rec


def check_pair(a,b):
    if set(a)!=set(b):
        raise ValueError('task set changed')
    for i,x in a.items():
        y=b[i]
        if any(x[c]!=y[c] for c in ['native','cat','spl','number']) or x['base']['points']!=y['base']['points']:
            raise ValueError('geometric reference changed')
        for v in [x,y]:
            g,t=v['base'],v['alt']
            if bool(t)!=(v['kind'] not in ['unknown','over']):
                raise ValueError('missing reference')
            if t:
                if t['high']>min(g['high'],2.)+1e-9 or t['verdict']!='pass':
                    raise ValueError('cap violated')
                if t['length']<g['length']-1e-7 or (g['verdict']=='pass' and t['cost']>g['cost']+1e-7):
                    raise ValueError('dominated route')
                if any(t['points'][j]!=g['points'][j] for j in (0,-1)):
                    raise ValueError('endpoint changed')


def field(root,out,job,pin):
    k=job['key']
    grid,fields=sources()
    _,fid,xyz=inputs(job,grid)
    original=old(k)
    assert original['field']==fields[k]['sha']
    with np.load(checked(BASE/'fields'/(k+'.npz'),original['field'])) as z:
        assert np.array_equal(xyz,z['xyz'])
    db,u,receipts=[],[],{}
    recovered=0
    for a,b in ranges(job['n']):
        block=root/k/str(a)
        f=block/'done.json'
        meta=load(f)
        assert (meta['plan'],meta['key'],meta['start'],meta['end'])==(pin,k,a,b)
        with np.load(checked(block/'rx.npz',meta['sha'])) as z:
            data=dict(z)
        assert validate(data,b-a)==meta['counts']
        assert all(tiny(v['real'],v['imag']) for v in meta['records'])
        recovered+=len(meta['records'])
        db.append(data['clean'])
        u.append(data['uncertain'])
        receipts[str(a)]=digest(f)
    db,u=map(np.concatenate,(db,u))
    assert len(xyz)==len(db)==len(u) and np.isfinite(db).all()
    h=archive(out/(k+'.npz'),xyz=xyz,clean=db,uncertain=u)
    write(out/(k+'.field.json'),dict(key=k,plan=pin,job=job,sha=h,blocks=receipts,
          n=len(xyz),recovered=recovered,uncertain=int(u.sum())))
    print('field',k,len(xyz),int(u.sum()),flush=True)


def solve(args):
    out,job,shard,parts,pin=args
    k=job['key']
    meta=load(out/(k+'.field.json'))
    assert meta['plan']==pin and meta['job']==job
    with np.load(checked(out/(k+'.npz'),meta['sha'])) as z:
        xyz,db,u=z['xyz'],z['clean'],z['uncertain']
    original=old(k)
    g,finder,mesh=scene(sources()[0][k])
    assert mesh==original['mesh']
    with np.load(checked(PRE/'base01'/(k+'.npz'),original['graph'])) as z:
        p,e=z['p'],z['edges']
    fid=k.split('.')[1]
    y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    solver=evaluator(finder,y,tol,p,e,xyz,db,u,checked(PRE/'base01/segments.so',SEGMENTS))
    src=[t for t in g['tasks'] if t['floor']==fid]
    assert [t['source_row'] for t in src]==[int(i) for i in original['rows']]
    rows={}
    for i,r in tasks(finder,y,tol,p,e,src[shard::parts],solver):
        r['number']=1+shard+(r['number']-1)*parts
        rows[str(i)]=r
        print('task',k,i,r['kind'],r['reason'],flush=True)
    path=out/f'{k}.{shard}.json'
    write(path,dict(field=meta['sha'],rows=rows))
    return path.name,digest(path)


def merge(out,job,parts,pin):
    k=job['key']
    fieldpath=out/(k+'.field.json')
    meta=load(fieldpath)
    rows={}
    receipts={}
    for i in range(parts):
        path=out/f'{k}.{i}.json'
        a=load(path)
        assert a['field']==meta['sha'] and rows.keys().isdisjoint(a['rows'])
        rows.update(a['rows'])
        receipts[path.name]=digest(path)
    check_pair(old(k)['rows'],rows)
    path=out/(k+'.json')
    write(path,dict(plan=pin,field=digest(fieldpath),shards=receipts,rows=rows))
    print('verified',k,len(rows),flush=True)
    return digest(path)


def run(root,out,extension=None):
    if extension is None:
        pin,batch=PLAN,frozen(root)
    else:
        from wifinav_swap_follow import proposals, PILOT
        pin=extension
        plan=load(checked(root/'plan.json',pin))
        assert plan['pilot']==PILOT and plan['spec']==SPEC and plan['original']==ORIGINAL
        items=proposals(root.parent/'screen01',root.parent/'review01',plan['review'])
        batch=sorted(items,key=lambda x:(-x['n'],x['key']))
        assert batch and plan['jobs']==batch
        assert not {v['key'] for v in batch}.intersection(j['key'] for j in jobs())
    out.mkdir()
    write(out/'protocol.json',dict(plan=pin,original=ORIGINAL,spec=SPEC,segments=SEGMENTS,
          commit=commit(),code=digest(Path(__file__))))
    pending={v['key']:v for v in batch}
    active,files={},{}
    with ProcessPoolExecutor(12) as pool:
        while pending or active:
            for k,v in list(pending.items()):
                if not (root/k).exists():
                    continue
                blocks=[root/k/str(a) for a,b in ranges(v['n'])]
                if not all((b/'done.json').is_file() for b in blocks):
                    if any((b/'failure.json').is_file() for b in blocks):
                        print('blocked',k,flush=True)
                        del pending[k]
                    continue
                field(root,out,v,pin)
                parts=min(8,len(v['rows']))
                active[k]=(v,[pool.submit(solve,(out,v,i,parts,pin)) for i in range(parts)])
                del pending[k]
            for k,(v,fs) in list(active.items()):
                if all(f.done() for f in fs):
                    for f in fs:
                        f.result()
                    files[k]=merge(out,v,len(fs),pin)
                    del active[k]
            if pending or active:
                time.sleep(15)
    assert len(files)==len(batch)
    write(out/'manifest.json',dict(protocol=digest(out/'protocol.json'),files=files))
    print('complete',digest(out/'manifest.json'))


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]),*sys.argv[3:])
