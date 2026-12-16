"""Read-only 2 cm Val evidence export. Only the local render step writes HTML."""
import argparse
import base64
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys


HALTED_SUMMARY = '2bcf656a579163143eb27eae2eecaa687b345203a92b73b76c8d6dc80ac54a8d'
HALTED_FILES = 'e9a53092f6a96c94d7bd108b611aca025f67a6585aa1508e0eeead3ac1b233cb'


def erase_loops(nodes,points):
    """Diagnostic only. Keep existing edges, erase cycles back to a visited node."""
    assert len(nodes)==len(points)
    keep, seen = [], {}
    for i,u in enumerate(nodes):
        if u in seen:
            assert points[keep[seen[u]]]==points[i]
            while len(keep)>seen[u]+1:
                del seen[nodes[keep.pop()]]
        else:
            seen[u]=len(keep)
            keep.append(i)
    return [points[i] for i in keep]


def encode(blob):
    return base64.b64encode(blob).decode('ascii')


def radio_codes(values):
    """Compact display codes. Zero is reserved for cells outside the sampled floor."""
    import numpy as np
    a = np.asarray(values)
    if not (np.isfinite(a).all() and (a > -499).all() and (a < 150).all()):
        raise ValueError('RSSI outside display encoding')
    q = np.rint(a*100)+50000
    for limit in (-75, -67):
        q = np.where((a < limit) & (q == limit*100+50000), q-1, q)
    return q.astype('<u2')


def raster(xyz, db, uncertain):
    import numpy as np
    xz = xyz[:, [0, 2]]
    origin = xz.min(axis=0)
    cells = np.rint((xz-origin)/.02).astype(int)
    if not np.allclose(cells*.02+origin, xz, rtol=0, atol=1e-9):
        raise ValueError('Wrong raster spacing')
    w, h = cells.max(axis=0)+1
    field = np.zeros((h, w), dtype='<u2')
    x, z = cells.T
    field[z, x] = radio_codes(db)
    if np.count_nonzero(field) != len(db):
        raise ValueError('Duplicate samples')
    return dict(origin=origin.tolist(), size=[int(w),int(h)],
                grid=encode(gzip.compress(field.tobytes(), compresslevel=4, mtime=0)),
                uncertain=(z*w+x)[uncertain].tolist(),
                coverage=float(np.mean(db >= -67)), count=len(db))


def peak_location(values):
    """Locate the earliest longest guarded run, excluding trailing recovery."""
    from wifinav_continuous import advance
    state = (0.,0)
    distance = best = end = 0.
    for db,length in values:
        distance += length
        state = advance(state,[(db < -75,length)],.05,math.inf)
        if db < -75 and state[0] > best:
            end,best = distance,state[0]
    return [max(0.,end-best),end]


def path_review(points, field, indices, uncertain, metrics, peak):
    """Reintegrate each path, retaining the true order of all crossed cells."""
    import numpy as np
    from wifinav_chords import cpu_cells
    from wifinav_continuous import guarded_peak
    from check_wifinav_cell_boundaries import metrics as score
    p = np.asarray(points)
    edges = [(i,i+1) for i in range(len(p)-1)]
    pieces = cpu_cells(p,edges,field.tree,indices)
    intervals = [(int(k),d) for e in edges for k,d in pieces[e] if d > 0]
    ids, lengths = zip(*intervals)
    db = field.db[list(ids)]
    mask = uncertain[list(ids)]
    values = list(zip(db.tolist(),lengths))
    keys = ('severe','weak','length','no_path','longest')
    if any(abs(metrics[k]-v)>1e-8 for k,v in zip(keys,score(values))):
        raise ValueError('Path score mismatch')
    if abs(guarded_peak(values,.05)-peak)>1e-8:
        raise ValueError('Guarded peak mismatch')
    span = peak_location(values)
    if abs(span[1]-span[0]-peak)>1e-8:
        raise ValueError('Wrong peak location')
    # The production sensitivity check measures raw consecutive length.
    # Independently bound the 5 cm recovery definition as well.
    low = high = peak
    if mask.any():
        low,high = [guarded_peak(zip(np.where(mask,repl,db),lengths),.05)
                    for repl in (-60.,-90.)]
        if not low-1e-8 <= peak <= high+1e-8:
            raise ValueError('Invalid bounds')
    samples = np.empty(len(ids), dtype=[('end','<f4'),('power','<u2')])
    samples['end'] = np.cumsum(lengths)
    samples['power'] = radio_codes(db)
    return dict(points=p[:,[0,2]].round(6).tolist(),
                distance=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))].round(7).tolist(),
                profile=encode(samples.tobytes()), span=span, length=metrics['length'], severe=metrics['severe'],
                weak=metrics['weak'], raw=metrics['longest'], peak=peak, low=low, high=high,
                uncertain=math.fsum(d for flag,d in zip(mask,lengths) if flag),
                stop=float(field.values(p[-1:])[0][0]))


def export(preview=False,diagnostic=False):
    import numpy as np
    from wifinav_val_parallel import OUT, DEST, METHOD, RADIO, ROOT, RUN, checked, load, digest
    from wifinav_val_complete import BASE, SETTINGS
    from wifinav_v2_routes import Field
    import wifinav_nav2 as nav
    order_sha = '26c3c661b77d5cb6a746d90178d57b807aa2671eb08ea2cb17b0e73fddc9e4e2'
    order = load(checked(BASE/'audit01/review.json',order_sha))
    source = load(checked(BASE/'audit01/manifest.json',SETTINGS['source']))
    signal = load(checked(OUT/'manifest.json',RADIO))
    grid = load(checked(OUT/'grid.json',signal['grid']))
    method = load(checked(DEST/'method.json',METHOD))
    checked(RUN/'pipeline.json',method['prior'])
    ctx = dict(protocol=method['prior'],radio=RADIO,grid=signal['grid'],method=METHOD)
    assert grid['step']==.02 and order['stats']['manifest_sha']==SETTINGS['source']
    metadata = dict(signal=RADIO,method=METHOD,order=order_sha,commit=method['commit'],
                    grid=signal['grid'],exporter=digest(Path(__file__)))
    summary = {}
    assert not (preview and diagnostic)
    if diagnostic:
        # Inspect the immutable run05 halt without creating a release manifest.
        summary = load(checked(DEST/'summary.json',HALTED_SUMMARY))
        files = {p.stem:load(p)['sha'] for p in DEST.glob('*.done')}
        assert set(files)==set(grid['floors'])==set(signal['files'])
        assert hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==HALTED_FILES
        assert summary['tasks']==1000 and summary['sensitive']==2
        metadata.update(haltedFiles=HALTED_FILES,haltedSummary=HALTED_SUMMARY)
    elif not preview:
        manifest = load(DEST/'manifest.json')
        files = manifest['files']
        metadata['routes'] = digest(DEST/'manifest.json')
        assert manifest['split']=='val' and manifest['tasks']==1000 and manifest['context']==ctx
        assert set(manifest['files'])==set(grid['floors'])==set(signal['files'])
        summary = load(checked(DEST/'summary.json',manifest['summary']))
        assert summary['tasks']==1000 and not summary['sensitive']
    floors, rows = {}, {}
    for k,rec in grid['floors'].items():
        if preview and (not (DEST/(k+'.done')).exists() or
                        k not in ('LT9Jq6dN3Ea.L3','y9hTuugGdiq.L2','yr17PDCnDDW.L1')):
            continue
        sha = load(DEST/(k+'.done'))['sha']
        if not preview:
            assert files[k]==sha
        doc = load(checked(DEST/(k+'.json'),sha))
        checked(DEST/(k+'.npz'),doc['graph'])
        assert doc['context']==ctx and doc['ap']==rec['ap']==signal['files'][k]['ap']
        assert [r['row'] for r in doc['rows']]==rec['rows']
        s,f = k.split('.')
        meta = next(r for r in source['scenes'] if r['scene']==s)
        tex = f'radio01/{k}.texture.json'
        texture = load(checked(BASE/tex,meta['files'][tex]))
        geom,coarse,prior = nav.source('val',k,rec)
        raw = {r['source_row']:r for r in geom['tasks'] if r['floor']==f}
        path = OUT/'fields'/(k+'.npz')
        field = Field(path,dict(sha256=signal['files'][k]['sha']))
        with np.load(path) as z:
            xyz, mask = z['xyz'],z['uncertain']
            powers = dict(zip(z['hard'],z['powers']))
        assert len(xyz)==rec['n'] and np.array_equal(xyz,np.load(checked(OUT/'grids'/(k+'.npy'),rec['grid'])))
        indices = np.arange(len(xyz))
        floors[k] = dict(ap=rec['ap'], y=rec['y'], texture=texture,
                         **raster(xyz,field.db,mask))
        for r,old in zip(doc['rows'],prior['tasks']):
            i = r['row']
            a = raw[i]
            assert old['row']==i and r['reference_m']==a['spl_reference_m']
            # Match the exact split points used by plan_one and its recovery
            # counter. A coarser polyline has the same endpoints but may round
            # recovery credit differently at interval boundaries.
            geometry = coarse['tasks'][str(i)]['local']
            assert np.array_equal(np.asarray(geometry)[[0,-1]],np.asarray(a['native'])[[0,-1]])
            assert abs(math.fsum(map(math.dist,geometry,geometry[1:]))-
                       math.fsum(map(math.dist,a['native'],a['native'][1:])))<1e-7
            paths = [geometry,old['route'],r['route']]
            assert all(np.array_equal(np.asarray(p)[[0,-1]],np.asarray(paths[0])[[0,-1]]) for p in paths)
            routes = [path_review(p,field,indices,mask,r[name],peak)
                      for p,name,peak in zip(paths,['geo','old','new'],r['peaks'])]
            if r['repeated']:
                from wifinav_chords import cpu_cells
                from wifinav_continuous import guarded_peak
                simple = np.asarray(erase_loops(r['path'],r['route']))
                edges = [(j,j+1) for j in range(len(simple)-1)]
                cells = cpu_cells(simple,edges,field.tree,indices)
                routes[2]['simplePeak'] = guarded_peak(
                    ((field.db[int(idx)],d) for e in edges for idx,d in cells[e] if d>0),.05)
            if routes[2]['low']<=2<routes[2]['high'] or r['new_bounds']['sensitive']:
                from wifinav_chords import cpu_cells
                p = np.asarray(r['route'])
                edges = [(j,j+1) for j in range(len(p)-1)]
                cells = cpu_cells(p,edges,field.tree,indices)
                ids = sorted({int(idx) for e in edges for idx,d in cells[e] if d>0 and mask[int(idx)]})
                assert ids
                routes[2]['evidence'] = [dict(idx=int(idx),xz=xyz[idx,[0,2]].tolist(),
                                              powers=powers[idx].tolist()) for idx in ids]
            rows[k,i] = dict(stem=k,row=i,category=r['category'],routes=routes,
                             rawSensitive=r['new_bounds']['sensitive'],
                             repeat=r['repeated'],spl=r['reference_m'],views=len(a['verified_viewpoints_xyz']),
                             episode=str(a['source_episode_id']),limit=r['hi'])
        print(k,len(rows),file=sys.stderr,flush=True)
    tasks = []
    for i,t in enumerate(order['tasks'],1):
        key = (t['scene']+'.'+t['floor'], t['row'])
        if preview and key not in rows:
            continue
        row = rows.pop(key)
        assert t['category']==row['category']
        tasks.append(dict(id=i,**row))
    assert not rows and tasks
    if not preview:
        assert len(tasks)==1000 and len(floors)==75 and len({t['stem'].split('.')[0] for t in tasks})==36
        assert sum(f['count'] for f in floors.values())==summary['signal']['n']==7405555
        assert sum(len(f['uncertain']) for f in floors.values())==summary['signal']['uncertain']
        assert [sum(t['routes'][i]['peak']>2 for t in tasks) for i in range(3)]==summary['guarded_over']
        assert sum(t['rawSensitive'] for t in tasks)==summary['sensitive']
    return dict(preview=preview,diagnostic=diagnostic,tasks=tasks,floors=floors,summary=summary,meta=metadata)


def render(raw,target):
    data = json.loads(raw)
    if data.get('diagnostic'):
        if (data['preview'] or len(data['tasks'])!=1000 or data['meta'].get('routes') or
                data['meta'].get('haltedFiles')!=HALTED_FILES or data['meta'].get('haltedSummary')!=HALTED_SUMMARY):
            raise ValueError('Invalid halted review')
    elif not data['preview'] and (len(data['tasks'])!=1000 or not data['meta'].get('routes')):
        raise ValueError('Incomplete audit')
    page = Path(__file__).with_suffix('.html').read_text(encoding='utf8')
    assert page.count('__DATA__')==1
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('x',encoding='utf8') as f:
        f.write(page.replace('__DATA__',raw.replace('<',r'\u003c')))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command',choices=['preview','export','diagnostic','render'])
    parser.add_argument('target',type=Path,nargs='?')
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Run with assertions')
    if args.command=='render':
        render(sys.stdin.buffer.read().decode('utf8'),args.target)
    else:
        json.dump(export(args.command=='preview',args.command=='diagnostic'),sys.stdout,allow_nan=False,separators=(',',':'))
