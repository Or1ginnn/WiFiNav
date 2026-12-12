"""Validate published 5 cm route overlays and compare on a common signal field."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from wifinav_v2_route5 import CONFIG, PINS, measure
from wifinav_v2_train import ROOT, commit, digest, load, save


def overlay(root):
    header = load(root/'manifest.json')
    assert digest(root/'protocol.json') == header['protocol']
    proto = load(root/'protocol.json')
    assert set(proto['tasks']) == set(header['files'])
    assert proto['config'] == CONFIG and proto['script_sha'] == digest(Path(__file__).with_name('wifinav_v2_route5.py'))
    base = ROOT/proto['source']
    loc, sha = PINS[proto['split']]
    path = base/loc/'manifest.json'
    assert digest(path) == proto['source_sha'] == sha
    return proto, header['files'], base, load(path)


def inspect(job):
    import habitat_sim
    import numpy as np
    from audit_objectnav_benchmark import physical_check
    from objectnav_floor_protocol import SingleFloor
    from solve_objectnav_rssi_graph import navigation_mesh_path
    from wifinav_v2_routes import Field, profile
    root, stem, sha, expected, source, radio, routes, rec = job
    assert digest(root/(stem+'.json')) == sha
    d = load(root/(stem+'.json'))
    s, fid = stem.split('.')
    assert (s, fid) == (d['scene'], d['floor'])
    assert digest(root/(stem+'.npz')) == d['graph_sha']
    assert [r['row'] for r in d['tasks']] == expected
    def read(folder, kind):
        name = f'{folder}/{s}.{kind}.json'
        assert digest(source/name) == rec['files'][name]
        return load(source/name)
    geom = read(radio, 'geometry')
    old = read(routes, 'routes')
    task_map = {a['source_row']:a for a in geom['tasks'] if a['floor']==fid}
    y = geom['floors'][fid]['y']
    tol = geom['config']['floor_tolerance_m']
    finder = habitat_sim.PathFinder()
    assert finder.load_nav_mesh(str(navigation_mesh_path(geom)))
    rule = SingleFloor(finder,y,tol,.2,500)
    name = f'{radio}/{stem}.npz'
    field = Field(source/name, dict(sha256=rec['files'][name]))
    rows = []
    with np.load(root/(stem+'.npz')) as graph:
        points = graph['points']
        assert len(points) == d['fine_nodes'] + len(old['floors'][fid]['points'])
        assert np.array_equal(points[:len(points)-d['fine_nodes']],old['floors'][fid]['points'])
    for entry in d['tasks']:
        row = entry['row']
        raw = task_map[row]
        orig = old['tasks'][str(row)]
        p = np.asarray(entry['route'])
        assert entry['reference_m'] == raw['spl_reference_m'] and entry['category']==raw['category']
        assert np.array_equal(p[[0,-1]],np.array(raw['native'])[[0,-1]])
        all_points = np.vstack((points, orig['local']))
        assert np.array_equal(all_points[entry['path']],p)
        physical_check(finder,p.tolist(),y,tol)
        assert rule.is_stop(p[-1], np.array(raw['verified_viewpoints_xyz']))
        assert measure(field,p) == entry['radio']
        assert entry['radio']['cost'] <= min(entry['geo']['cost'],entry['old']['cost'])
        assert entry['legacy_longest']==orig['solutions'][0]['radio']['longest']
        sample = [profile(field,p,step) for step in (.01875, .0046875)]
        rows.append(dict(scene=s,floor=fid,partition=d['partition'],row=row,
                        **{k:entry[k] for k in ['category','geo','old','radio','legacy_longest']},
                        sampled=[{k:r[k] for k in ['severe','longest','weak']} for r in sample]))
    return rows, d['fine_nodes']


def stats(rows):
    n = len(rows)
    out = dict(tasks=n,scenes=len({r['scene'] for r in rows}),
               floors=len({(r['scene'],r['floor']) for r in rows}))
    for k in ('geo', 'old', 'radio'):
        p = [r[k] for r in rows]
        out[k] = dict(mean={j:sum(a[j] for a in p)/n for j in ('severe','weak','length','no_path','longest')},
                      passed=sum(a['longest']<=2 for a in p),
                      uncertain=sum(a['longest']>2>=a['known_longest'] for a in p),
                      double=sum(r[k]['length']>=2*r['geo']['length'] for r in rows))
    def count(fn):
        return sum(fn(r['old'],r['radio']) for r in rows)
    out.update(legacy_passed=sum(r['legacy_longest']<=2 for r in rows),
               legacy_gain=sum(r['legacy_longest']>2>=r['radio']['longest'] for r in rows),
               legacy_loss=sum(r['legacy_longest']<=2<r['radio']['longest'] for r in rows),
               boundary_flip=sum((r['legacy_longest']>2)!=(r['old']['longest']>2) for r in rows),
               rescued=count(lambda a,b:a['longest']>2>=b['longest']),
               lost=count(lambda a,b:a['longest']<=2<b['longest']),
               severe_1cm=count(lambda a,b:a['severe']-b['severe']>=.01),
               severe_50cm=count(lambda a,b:a['severe']-b['severe']>=.5),
               shorter_1cm=count(lambda a,b:a['length']-b['length']>=.01),
               longer_1m=count(lambda a,b:b['length']-a['length']>=1),
               near_tie_detour=count(lambda a,b:b['length']-a['length']>=1 and
                                    max(a['severe']-b['severe'],a['weak']-b['weak'])<.01),
               sensitive=[sum((r['radio']['longest']>2)!=(r['sampled'][j]['longest']>2)
                              for r in rows) for j in (0,1)])
    return out


def audit(root, dest, workers, pilot):
    from audit_wifinav_route20 import draw
    proto, files, base, m = overlay(root)
    scenes = {rec['scene']:rec for rec in m['scenes']}
    jobs = [(root,k,sha,proto['tasks'][k],base,m['radio_dir'],m['routes_dir'],scenes[k.split('.')[0]])
            for k,sha in files.items()]
    dest.mkdir()
    with ProcessPoolExecutor(workers) as pool:
        data = list(pool.map(inspect, jobs))
    rows = [r for batch,n in data for r in batch]
    assert len(rows) == len({(r['scene'], r['row']) for r in rows})
    split = proto['split']
    assert len(rows) == (20 if proto['pilot'] else 10000 if split=='train' else 1000)
    summary = dict(commit=commit(),config=CONFIG,source_sha=proto['source_sha'],build=proto['commit'],
                   manifest=digest(root/'manifest.json'),root=str(root.relative_to(ROOT)),
                   nodes=sum(n for _,n in data),stats=stats(rows))
    summary['parts'] = {part:stats([r for r in rows if r['partition']==part])
                        for part in sorted({r['partition'] for r in rows})}
    if split=='train' and not proto['pilot']:
        assert {p:q['tasks'] for p,q in summary['parts'].items()}=={'train':7500,'calibration':1000,'held':1500}
        assert pilot
        other, hashes, _, _ = overlay(pilot)
        assert other['pilot'] and other['commit']==proto['commit']
        for t in draw(base):
            k = t['scene']+'.'+t['floor']
            assert digest(pilot/(k+'.json'))==hashes[k]
            pair = [next(r for r in load(d/(k+'.json'))['tasks'] if r['row']==t['row'])
                    for d in (pilot, root)]
            assert pair[0]==pair[1]
        summary['matches_pilot']=20
    save(dest/'tasks.json',rows)
    summary['tasks_sha']=digest(dest/'tasks.json')
    save(dest/'audit.json',summary)
    print(summary['stats'],digest(dest/'audit.json'),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root',type=Path)
    cli.add_argument('dest',type=Path)
    cli.add_argument('--workers',type=int,default=16)
    cli.add_argument('--pilot',type=Path)
    args=cli.parse_args()
    if not __debug__:
        raise RuntimeError('Enable assertions')
    audit(args.root.resolve(),args.dest,args.workers,args.pilot)
