"""Seal paired power maps and run the original, unmodified route search on a fixed site."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import numpy as np
from scipy.spatial import cKDTree
from wifinav_fc_floor import source, FLOOR, KEY, BLOCK
from wifinav_channel import MODEL
from wifinav_recovery import score
from wifinav_spatial import pieces
from wifinav_trade_tasks import attach


def compare(x,y):
    d = abs(x-y)
    return dict(n=len(d),mae=float(d.mean()),median=float(np.median(d)),p95=float(np.percentile(d,95)),
                maximum=float(d.max()),over3=int((d>3).sum()),flips=int(((x<-75)!=(y<-75)).sum()))


def fields(out,meta):
    pins = {}
    for log in out.glob('w*.log'):
        for line in log.read_text().splitlines():
            j,n,digest,seconds = line.split()
            assert int(j) not in pins
            pins[int(j)] = (int(n),digest)
    assert meta['model']==MODEL
    assert meta['inputs']==sha256((out/'inputs.npz').read_bytes()).hexdigest()
    with np.load(out/'inputs.npz') as src:
        xyz, frozen = src['xyz'],src['frozen']
    old,new = np.full((2,len(xyz)),np.nan)
    npath = np.zeros(len(xyz),int)
    assert set(pins)==set(range(0,len(xyz),BLOCK))
    for j,(n,pin) in sorted(pins.items()):
        file = out/f'{j:06d}.npz'
        assert sha256(file.read_bytes()).hexdigest()==pin
        with np.load(file) as data:
            assert data['model']==MODEL and data['field']==meta['field'] and data['start']==j
            assert n==len(data['old'])==len(data['new'])==min(BLOCK,len(xyz)-j)
            assert data['offsets'][0]==0 and data['offsets'][-1]==len(data['paths'])
            sl = slice(j,j+n)
            old[sl],new[sl],npath[sl] = data['old'],data['new'],np.diff(data['offsets'])
    assert np.isfinite(old+new).all() and (npath>0).all()
    assert abs(old-new)[npath==1].max()<1.e-7
    with np.load(out/'packets_isolated.npz') as z:
        assert z['model']==MODEL and len(z['ids'])==16
        error = float(abs(z['clean']-new[z['ids']]).max())
        assert error < .002
    stats = dict(blocks=len(pins),archive=compare(frozen,old),phase=compare(old,new),
                 single=int(sum(npath==1)),paths=int(npath.sum()),packet_error=error)
    # Compare only cells with received power. Never impute a weak zone for a sampling miss.
    for file,sl in [('radio',slice(1,None)),('deep',slice(None))]:
        with np.load(out/(file+'.npz')) as z:
            assert z['field']==meta['field']
            w = z['watts'][sl].mean(0)
            valid = w>0
            db = 30+10*np.log10(w[valid])
            stats[file] = dict(compare(db,new[valid]),seconds=float(z['seconds'][sl].sum()),
                               missing=int(sum(~valid)),setup=float(z['setup']))
    np.savez_compressed(out/'fields.npz',xyz=xyz,old=old,new=new,frozen=frozen,npath=npath,
                        model=MODEL,field=meta['field'])
    return xyz,dict(archive=frozen,old=old,new=new),stats


def profiles(parts,signals):
    xy,ids,lengths = parts
    result = dict(points=xy.tolist(),lengths=lengths.tolist())
    for name, db in signals.items():
        result[name] = dict(score(parts,db,np.zeros(len(db),bool)),db=db[ids].tolist())
    return result


def evaluate(out,preview):
    import wifinav_ap47 as a
    root,plan,report,job,g,fid,xyz = source()
    meta = json.loads((out/'meta.json').read_text())
    assert meta['field']==report['fields'][KEY] and meta['key']==KEY and meta['site']==job['site']
    if preview:
        signals, stats = dict(archive=np.load(out/'inputs.npz')['frozen']),{}
    else:
        grid,signals,stats = fields(out,meta)
        assert np.array_equal(xyz,grid)
    refs = a.load(a.checked(root/'references.json',report['references']))
    _,finder,mesh = a.h.scene(a.h.sources()[0][FLOOR])
    with np.load(a.checked(a.h.PRE/'base01'/(FLOOR+'.npz'),plan['floors'][FLOOR]['graph'])) as z:
        p,e = z['p'],z['edges']
    y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    tree = cKDTree(xyz[:,::2])
    chosen = {n.split(':')[1] for n,r in report['rows'].items()
              if n.split(':')[0]==FLOOR and r['safe']['ap']==job['site']['rank']}
    src = [t for t in g['tasks'] if t['floor']==fid and str(t['source_row']) in chosen]
    assert len(src)==len(chosen)==4
    tasks = {}
    for arm, db in signals.items():
        start = time.monotonic()
        solve = a.h.evaluator(finder,y,tol,p,e,xyz,db,np.zeros(len(db),bool),
                              a.checked(a.h.PRE/'base01/segments.so',a.h.SEGMENTS),floor_xyz=xyz)
        for i,r in a.h.tasks(finder,y,tol,p,e,src,solve):
            k = FLOOR+':'+str(i)
            ref = refs[k]
            row = tasks.setdefault(str(i),dict(cat=r['cat']))
            assert r['base']['points']==ref['base']['points']
            tab = a.shared.compact(dict(r,site=job['site']))
            if arm=='archive':
                assert tab==report['rows'][k]['safe'] and r['alt']['points']==ref['alt']['points']
            task, = [t for t in src if t['source_row']==i]
            pt,_,_ = attach(p,e,np.array(task['native']))
            height = {}
            for x,h,z in pt:
                height.setdefault((x,z),set()).add(h)
            def profile(line):
                pts = []
                for x,z in line['points']:
                    h, = height[x,z]
                    pts.append([x,h,z])
                q = profiles(pieces(np.array(pts),tree),signals)
                for key in ('peak','exposed','length'):
                    assert abs(q[arm][key]-line[key])<1.e-6
                return q
            if arm=='archive':
                row['geo'] = profile(r['base'])
            row[arm] = dict(metrics=tab,alt=profile(r['alt']) if r['alt'] else None)
            print(i,arm,tab['strict'],tab['kind'],tab['gap'],tab['saved'],flush=True)
        print(arm,round(time.monotonic()-start,3),flush=True)
    result = dict(key=KEY,site=job['site'],model=MODEL,field=meta['field'],stats=stats,tasks=tasks)
    (out/('preview.json' if preview else 'result.json')).write_text(json.dumps(result,allow_nan=False))


if __name__=='__main__':
    assert __debug__
    evaluate(Path(sys.argv[1]),'--preview' in sys.argv)
