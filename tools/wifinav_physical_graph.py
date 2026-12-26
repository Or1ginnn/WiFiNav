"""Restore AP47's native 2 cm graph and independent task overlays.

The shared edges and task overlays have passed bidirectional no-sliding.
Like the published geometric solve, candidate paths must also pass the lazy
Habitat legal() test before use. Never join two different task overlays.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import time

import numpy as np


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_floor(cache, key):
    """Return shared points and edges, then str(row) -> (added xyz, added edges, shortest ids).

    All edge pairs are in increasing order and undirected. The indexes in
    added edges and shortest ids address vstack([shared, added]); start and
    goal are the first and last new nodes. Shared node ordering is exactly
    that of the floor's receiver grid, but heights and XZ are snapped to the
    NavMesh. Use the unsnapped receiver grid to intersect signal cells.
    """
    with np.load(Path(cache)/(key+'.npz'), allow_pickle=False) as f:
        tasks = {k[5:]: (f['p_'+k[5:]], f['edges_'+k[5:]], f[k])
                 for k in f.files if k.startswith('base_')}
        return f['p'], f['edges'], tasks


def ordered(e, n):
    if (e.ndim != 2 or e.shape[1] != 2 or not np.issubdtype(e.dtype, np.integer)
            or n >= 2**31 or np.any(e < 0) or np.any(e >= n) or np.any(e[:,0] == e[:,1])):
        raise ValueError('illegal edge id')
    return np.ascontiguousarray(np.sort(e.astype(np.int32), axis=1))


def overlay(finder, y, tol, p, e, native, frozen, paths):
    from wifinav_link import attach, matrix, solve, traversable
    from wifinav_v2_routes import legal
    from wifinav_trade import TIE

    pt, joined, ids = attach(p, e, native)
    extra = traversable(finder, pt, joined[len(e):])
    edges = np.vstack((e, extra))
    dist = np.linalg.norm(pt[edges[:,0]]-pt[edges[:,1]], axis=1)
    answer = solve(pt, matrix(edges,dist,len(pt)), ids[0], ids[-1],
                   lambda a,b: legal(finder,pt[a],pt[b],y,tol), None)
    if answer is None:
        raise ValueError('disconnected geometric route')
    line, length = answer
    if (pt[line,::2].tolist() != frozen['points'] or frozen['points'] != paths
            or abs(length-frozen['length']) >= TIE or line[0] != len(p)
            or line[-1] != len(pt)-1 or not np.array_equal(pt[[line[0],line[-1]]],native[[0,-1]])):
        raise ValueError('frozen reference changed')
    return pt[len(p):].copy(), ordered(extra,len(pt)), np.asarray(line,dtype=np.int32)


def generate(cache, key, info, record, rows, quality_sha):
    from audit_objectnav_benchmark import physical_check
    from objectnav_floor_protocol import SingleFloor
    from wifinav_position import scene
    from wifinav_swap_compare import old, PRE
    from wifinav_grid2 import checked

    start = time.monotonic()
    path = cache/(key+'.npz')
    prior = old(key)
    if info['grid'] != record['sha'] or info['n'] != record['n']:
        raise ValueError('grid changed')
    checked(Path(record['grid']), info['grid'])
    if path.exists():
        with np.load(path, allow_pickle=False) as z:
            if (str(z['quality_sha']) != quality_sha or str(z['graph_sha']) != prior['graph']
                    or str(z['code_sha']) != digest(__file__)
                    or {k[5:] for k in z if k.startswith('base_')} != set(rows)):
                raise ValueError('unexpected graph cache')
            return key, len(z['p']), len(z['edges']), len(rows), digest(path)
    g, finder, mesh = scene(info)
    if mesh != prior['mesh'] or mesh not in record['files'].values():
        raise ValueError('navigation mesh changed')
    fid = key.split('.')[1]
    y, tol = g['floors'][fid]['y'], g['config']['floor_tolerance_m']
    rule = SingleFloor(finder,y,tol,.2,500)
    with np.load(checked(PRE/'base01'/(key+'.npz'), prior['graph']), allow_pickle=False) as z:
        p,e = z['p'],z['edges']
    if p.shape != (record['n'],3) or not np.isfinite(p[e]).all():
        raise ValueError('invalid graph points')
    output = dict(p=p,edges=ordered(e,len(p)),grid_sha=info['grid'],mesh_sha=mesh,
                  graph_sha=prior['graph'],quality_sha=quality_sha,code_sha=digest(__file__))
    tasks = {str(t['source_row']):t for t in g['tasks'] if t['floor']==fid}
    if not set(rows) <= set(tasks):
        raise ValueError('unknown task')
    for row in rows:
        t = tasks[row]
        native = np.asarray(t['native'])
        physical_check(finder,native.tolist(),y,tol)
        if not rule.is_stop(native[-1],np.asarray(t['verified_viewpoints_xyz'])):
            raise ValueError('invalid endpoint')
        point, edges, base = overlay(finder,y,tol,p,e,native,prior['rows'][row]['base'],
                                     record['paths'][row])
        output['p_'+row] = point
        output['edges_'+row] = edges
        output['base_'+row] = base
    tmp = cache/(key+'.'+str(os.getpid())+'.tmp')
    with tmp.open('xb') as f:
        np.savez(f, **output)
    tmp.rename(path)
    print(key,len(p),len(e),len(rows),round(time.monotonic()-start,2),flush=True)
    return key,len(p),len(e),len(rows),digest(path)


def run(quality, cache, workers):
    from wifinav_position import sources
    quality_sha = digest(quality/'quality.json')
    verdict = json.loads((quality/'quality.json').read_bytes())
    if digest(quality/'input.json') != verdict['input_sha']:
        raise ValueError('unverified input')
    records = json.loads((quality/'input.json').read_bytes())
    accepted = {key: v['kept'] for key,v in verdict['decisions'].items() if v['kept']}
    if len(accepted) != 70 or sum(map(len,accepted.values())) != 944:
        raise ValueError('expected the frozen 944-task subset')
    info = sources()[0]
    files = {}
    cache.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(workers) as executor:
        jobs = {executor.submit(generate,cache,k,info[k],records[k],accepted[k],quality_sha):k
                for k in sorted(accepted,key=lambda x: records[x]['n'])}
        for job in as_completed(jobs):
            key, n, m, rows, pin = job.result()
            files[key] = dict(n=n,edges=m,tasks=rows,sha=pin)
    summary = dict(files=files,quality_sha=quality_sha,code_sha=digest(__file__),
                   tasks=sum(v['tasks'] for v in files.values()),
                   n=sum(v['n'] for v in files.values()),edges=sum(v['edges'] for v in files.values()))
    payload = json.dumps(summary,sort_keys=True)+'\n'
    path = cache/'manifest.json'
    if path.exists():
        if path.read_text() != payload:
            raise ValueError('manifest changed')
    else:
        with path.open('x') as f:
            f.write(payload)
    print('verified', len(files),summary['tasks'],summary['n'],summary['edges'],digest(path))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('quality',type=Path)
    parser.add_argument('cache',type=Path)
    parser.add_argument('--workers',type=int,default=6)
    args = parser.parse_args()
    run(args.quality,args.cache,args.workers)
