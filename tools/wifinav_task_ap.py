"""Build task-specific AP layouts on frozen Val episodes and original navigation graph."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import os

import numpy as np
from scipy.optimize import linear_sum_assignment

import wifinav_swap25 as radio
from wifinav_grid2 import archive, checked, commit, digest, load, compute, ranges, validate, write
from wifinav_position import BASE, evaluator, scene, sources, tasks
from wifinav_site_report import pack
from wifinav_swap_compare import ORIGINAL, PRE, SEGMENTS, check_pair, old
from wifinav_through import tiny

SEED = 'wifinav-per-episode-ap-01'
CHANGED = {'local', 'separated', 'channel'}
STAGES = {'screen': .05, 'final': .02}
GATE = dict(min_separated_gain=2, min_fraction_gain=.10, max_new_unsafe=0)
CODE = Path(__file__)


def arm_of(site):
    return {'original': 'original', 'seeded_random': 'random'}.get(site['mode'], 'geometry')


def protocol(root, size, proposals):
    if (size not in (4, 20, 1000)) or not 1 <= proposals <= 8:
        raise ValueError('supported batch sizes are 4, 20 and 1000; 1 to 8 geometry proposals')
    grid, _ = sources()
    assert len(grid) == 75 and sum(len(g['rows']) for g in grid.values()) == 1000
    def token(*fields):
        return sha256(json.dumps([SEED, *fields]).encode()).digest()
    if size == 1000:
        floors = {k: sorted(str(i) for i in g['rows']) for k, g in sorted(grid.items())}
        bounded_pool = None
    else:
        # Bounded engineering sample, drawn without outcome labels; smaller floors keep the
        # initial run cheap, so the result is not a population estimate.
        cap = 8 if size == 4 else 16
        eligible = sorted(grid, key=lambda k: (grid[k]['n'], k))[:cap]
        ordered = sorted(eligible, key=lambda k: token('floor', k))
        pools = {k: iter(sorted(grid[k]['rows'], key=lambda i: token('row', k, i))) for k in ordered}
        floors = defaultdict(list)
        for rank in range(max(len(grid[k]['rows']) for k in ordered)):
            for k in ordered:
                i = next(pools[k], None)
                if i is not None:
                    floors[k].append(str(i))
                if sum(map(len, floors.values())) == size:
                    break
            if sum(map(len, floors.values())) == size:
                break
        floors = dict(floors)
        bounded_pool = eligible
    assert sum(map(len, floors.values())) == size
    root.mkdir(parents=True)
    write(root/'protocol.json', dict(commit=commit(), code=digest(CODE), base=ORIGINAL, seed=SEED,
        proposals=proposals, floors=floors, bounded_pool=bounded_pool, inspection_gate=GATE,
        model_revision=None, nav_step=.02, screen_step=.05, final_step=.02,
        goal='clear physical route separation with actual communication gain',
        source='HM3D ObjectNav v2 public val; original scene/source row/stop/SPL'))
    print('protocol', size, len(floors), digest(root/'protocol.json'), flush=True)


def nominations(root):
    p = load(root/'protocol.json')
    nfile = root/'nominate/nominations.json'
    n = load(nfile)
    assert n['original'] == p['base'] == ORIGINAL
    assert n['commit'] == p['commit'] == commit() and p['code'] == digest(CODE)
    assert n['protocol'] == digest(root/'protocol.json') and n['proposals'] == p['proposals']
    assert {k: set(f['rows']) for k, f in n['floors'].items()} == {k: set(ids) for k, ids in p['floors'].items()}
    return n, digest(nfile)


def prepare(root, stage):
    n, sha = nominations(root)
    grid, _ = sources()
    step = STAGES[stage]
    out = root/stage
    out.mkdir()
    choice = load(root/'selection.json') if stage == 'final' else None
    if choice is not None:
        assert choice['screen'] == digest(root/'screen/manifest.json') and choice['nominations'] == sha
    jobs = []
    for k, f in n['floors'].items():
        info = grid[k]
        g, finder, mesh = scene(info)
        fid = k.split('.')[1]
        if stage == 'screen':
            origin = finder.get_bounds()[0]
            view = finder.get_topdown_view(step, info['y'], g['config']['floor_tolerance_m'])
            r, c = np.nonzero(view)
            rx = np.column_stack((float(origin[0])+step*c, np.full(len(r), info['y']), float(origin[2])+step*r))
            assert len(rx) and np.isfinite(rx).all()
            rxfile = out/(k+'.npy')
            np.save(rxfile,rx)
        else:
            rxfile = checked(BASE/'grids'/(k+'.npy'), info['grid'])
            rx = np.load(rxfile, mmap_mode='r')
        by_site = {}
        rxhash = digest(rxfile)
        for i, item in f['rows'].items():
            sites = item['sites']
            orig = sites[0]
            assert orig['xyz'] == info['ap'] and arm_of(orig) == 'original'
            assert len({x['rank'] for x in sites}) == len(sites)
            if choice is not None:
                chosen = choice['tasks'][k][i]['rank']
                sites = [orig, *(x for x in sites[1:] if x['rank'] == chosen)]
                assert len(sites) == 2, (k, i, chosen)
            for s in sites:
                key = f"{k}.{s['rank']}"
                j = by_site.setdefault(key, dict(key=key, floor=k, prior=orig, site=s, n=len(rx),
                    geometry=info['sha'], rx=rxhash,
                    mesh=mesh, rows=[]))
                assert s['xyz'] == j['site']['xyz'] and not s['failed']
                j['rows'].append(i)
        jobs.extend(by_site.values())
    data = dict(commit=commit(), code=digest(Path(radio.__file__)), driver=digest(CODE),
        nominations=sha, original=ORIGINAL, stage=stage, step=step, spec=radio.SPEC,
        selection=digest(root/'selection.json') if choice is not None else None,
        jobs=sorted(jobs,key=lambda j:(j['n'],j['key'])))
    write(out/'plan.json',data)
    todo = [j for j in jobs if not reuse_original(j,stage)]
    print(stage, 'plan', digest(out/'plan.json'), 'jobs',len(jobs), 'new',len(todo),
          'points',sum(j['n'] for j in todo), 'blocks', sum(len(list(ranges(j['n']))) for j in todo),flush=True)


def reuse_original(job,stage):
    return stage == 'final' and job['site']['rank'] == job['prior']['rank']


def open_plan(root,stage):
    p = root/stage/'plan.json'
    m = load(p)
    assert m['stage'] == stage and m['step'] == STAGES[stage] and m['driver'] == digest(CODE)
    assert m['commit'] == commit() and m['code'] == digest(Path(radio.__file__))
    assert m['nominations'] == digest(root/'nominate/nominations.json')
    if stage=='final':
        assert m['selection'] == digest(root/'selection.json')
    return m, digest(p)


def inputs(out, job, grid):
    k = job['floor']
    info = grid[k]
    g, fid, rx = radio.inputs(dict(job,key=k,grid=info['grid'],n=info['n']),grid)
    if out.name == 'screen':
        rx = np.load(checked(out/(k+'.npy'),job['rx']))
    else:
        assert job['rx'] == info['grid']
    assert len(rx) == job['n']
    return g,fid,rx


def render(root, stage):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_batch2 import grouping
    from wifinav_radio_fast import initialize
    from wifinav_through import recover

    p,pin = open_plan(root,stage)
    out = root/stage
    grid,_ = sources()
    gpu=os.environ['CUDA_VISIBLE_DEVICES']
    initialize()
    for j in p['jobs']:
        if reuse_original(j,stage):
            continue
        folder=out/j['key']
        folder.mkdir(exist_ok=True)
        todo=[(a,b) for a,b in ranges(j['n']) if not (folder/str(a)).exists()]
        if not todo:
            continue
        g,fid,rx=inputs(out,j,grid)
        with TemporaryDirectory(dir=out) as temp, grouping('pair'):
            world,structure=make_scene(g,Path(temp))
            for a,b in todo:
                dest=folder/str(a)
                try:
                    dest.mkdir()
                except FileExistsError:
                    continue
                start=monotonic()
                proof=[]
                try:
                    with recover(proof):
                        data,st=compute(world,g,fid,rx[a:b])
                    c=validate(data,b-a)
                    assert all(tiny(x['real'],x['imag']) for x in proof)
                    sha=archive(dest/'rx.npz',**data)
                    write(dest/'done.json',dict(plan=pin,key=j['key'],start=a,end=b,gpu=gpu,
                        seconds=monotonic()-start,sha=sha,counts=c,stats=st,records=proof))
                except Exception as exc:
                    write(dest/'failure.json',dict(plan=pin,key=j['key'],start=a,end=b,gpu=gpu,
                        error=repr(exc)))
                    raise
                print(stage,j['key'],a,b,c['uncertain'],round(monotonic()-start,2),flush=True)
            del world,structure
    print('render complete',stage,gpu,flush=True)


def collect(out, job, pin):
    name = job['key']
    db, uncert, receipts = [], [], {}
    for a,b in ranges(job['n']):
        block = out/name/str(a)
        m = load(block/'done.json')
        assert (m['plan'],m['key'],m['start'],m['end']) == (pin,name,a,b)
        with np.load(checked(block/'rx.npz',m['sha'])) as z:
            data = dict(z)
        assert validate(data,b-a) == m['counts']
        assert all(tiny(v['real'],v['imag']) for v in m['records'])
        db.append(data['clean']); uncert.append(data['uncertain'])
        receipts[str(a)] = digest(block/'done.json')
    return np.concatenate(db), np.concatenate(uncert), receipts


def solve_job(root, stage, pin, job):
    out = root/stage
    grid, fields = sources()
    k = job['floor']
    name = job['key']
    prior = old(k)
    if reuse_original(job,stage):
        assert prior['field'] == fields[k]['sha']
        source = checked(BASE/'fields'/(k+'.npz'),prior['field'])
        rows = {i:prior['rows'][i] for i in job['rows']}
        signal = digest(source)
        receipts = {}
    else:
        _,fid,rx = inputs(out,job,grid)
        db,u,receipts = collect(out,job,pin)
        info = grid[k]
        g,f,mesh = scene(info)
        assert mesh == job['mesh'] == prior['mesh']
        ground = rx if stage == 'final' else np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))
        with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
            p,e = z['p'],z['edges']
        y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
        solver = evaluator(f,y,tol,p,e,rx,db,u,checked(PRE/'base01/segments.so',SEGMENTS),floor_xyz=ground)
        src = [t for t in g['tasks'] if t['floor']==fid and str(t['source_row']) in job['rows']]
        assert len(src) == len(job['rows'])
        rows = {str(i):r for i,r in tasks(f,y,tol,p,e,src,solver)}
        for i,r in rows.items():
            r['number'] = prior['rows'][i]['number']
        signal = archive(out/'solved'/(name+'.npz'),xyz=rx,clean=db,uncertain=u)
        source = out/'solved'/(name+'.npz')
    check_pair({i:prior['rows'][i] for i in job['rows']},rows)
    path = out/'solved'/(name+'.json')
    write(path,dict(job=job,plan=pin,source=str(source.resolve()),signal=signal,graph=prior['graph'],
                    reused=reuse_original(job,stage),blocks=receipts,rows=rows))
    print('solved',stage,name,Counter(r['kind'] for r in rows.values()),flush=True)
    return name,digest(path)


def solve(root, stage, workers):
    plan,pin = open_plan(root,stage)
    out = root/stage
    dest = out/'solved'
    dest.mkdir(exist_ok=True)
    manifest = out/'manifest.json'
    if manifest.exists():
        raise FileExistsError(manifest)
    files = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        handles = []
        for j in plan['jobs']:
            name = j['key']
            ready = dest/(name+'.json')
            if ready.exists():
                r = load(ready)
                assert r['plan'] == pin and r['job'] == j
                checked(Path(r['source']),r['signal'])
                files[name] = digest(ready)
            else:
                handles.append(pool.submit(solve_job,root,stage,pin,j))
        for handle in as_completed(handles):
            name,sha = handle.result()
            files[name] = sha
    write(manifest,dict(stage=stage, plan=pin, files=dict(sorted(files.items())),commit=commit()))
    print('manifest',stage,len(files),digest(manifest),flush=True)


def records(root,stage):
    plan,pin = open_plan(root,stage)
    out = root/stage
    m = load(out/'manifest.json')
    assert m['stage']==stage and m['plan']==pin and m['commit']==commit()
    jobs = {j['key']:j for j in plan['jobs']}
    assert set(m['files']) == set(jobs)
    result = {}
    for name,sha in m['files'].items():
        rec = load(checked(out/'solved'/(name+'.json'),sha))
        assert rec['job']==jobs[name] and rec['plan']==pin
        assert set(rec['rows'])==set(jobs[name]['rows'])
        result[name]=rec
    return result


def known(row):
    return row['base']['verdict']=='pass' or row['alt'] is not None


def meaningful(row):
    # The project classifier requires a sustained separation AND a real radio gain.
    return row['kind'] in ('separated','channel') and row.get('material',False)


def rank(row,oldrow):
    known_not_lost = not known(oldrow) or known(row)
    a,b = row['base'],row['alt']
    extra = b['length']-a['length'] if b else 0.
    saved = a['exposed']-b['exposed'] if b else 0.
    peak = b['high'] if b else a['high']
    return (known_not_lost, b is not None, known(row), meaningful(row),
            row['kind']=='channel', bool(b and a['verdict']=='fail'),
            min(5.,max(0.,saved))-.25*extra, -peak)


def assign(options):
    """One site per task; maximize distinct installs among equally safe assignments."""
    ids = sorted(options,key=int)
    sites = sorted({a['site']['rank'] for v in options.values() for a in v[1:]})
    lookup = {s:j for j,s in enumerate(sites)}
    n = len(ids)
    w = np.full((n,len(sites)+n),1e10)
    pick = {}
    for q,i in enumerate(ids):
        a,*choices = options[i]
        order = sorted(choices,key=lambda r:rank(r,a),reverse=True)
        for j,r in enumerate(order):
            safety = 100*(n+1) if known(a) and not known(r) else 0
            w[q,lookup[r['site']['rank']]] = safety+j
        best=order[0]
        # A duplicate's private fallback models reusing that best site, without pretending
        # that two rows are a single layout. Count duplicates in the resulting records.
        w[q,len(sites)+q] = (100*(n+1) if known(a) and not known(best) else 0)+n+1
        pick[q,len(sites)+q] = best
        pick.update({(q,lookup[r['site']['rank']]):r for r in order})
    left,right=linear_sum_assignment(w)
    return {ids[q]:pick[q,j] for q,j in zip(left,right)}


def make_table(n, recs):
    table={}
    for k,f in n['floors'].items():
        table[k]={}
        for i,v in f['rows'].items():
            table[k][i]=[]
            for s in v['sites']:
                key=f"{k}.{s['rank']}"
                if key in recs and i in recs[key]['rows']:
                    table[k][i].append(dict(recs[key]['rows'][i],site=s,arm=arm_of(s)))
    return table


def select(root):
    n,nsha = nominations(root)
    table=make_table(n,records(root,'screen'))
    if (root/'selection.json').exists():
        raise FileExistsError(root/'selection.json')
    selected={}
    for k,options in table.items():
        picked=assign(options)
        used=Counter(r['site']['rank'] for r in picked.values())
        assert all(len(v)==n['proposals']+2 for v in options.values())
        selected[k]={i:dict(rank=r['site']['rank'],xyz=r['site']['xyz'],arm=r['arm'],
            kind=r['kind'],reason=('meaningful' if meaningful(r) else 'fallback' if known(r) else 'unresolved'),
            unique=used[r['site']['rank']]==1) for i,r in picked.items()}
    p=root/'selection.json'
    write(p,dict(commit=commit(),nominations=nsha,screen=digest(root/'screen/manifest.json'),tasks=selected))
    print('selection',digest(p),sum(map(len,selected.values())),flush=True)


def map_layer(source, pin, step):
    with np.load(checked(Path(source),pin)) as z:
        xy,db,u=z['xyz'][:,::2],z['clean'],z['uncertain']
    origin=xy.min(axis=0)
    ij=np.rint((xy-origin)/step).astype(int)[:,::-1]
    assert np.max(np.abs(xy-origin-ij[:,::-1]*step))<1e-5
    shape=tuple(map(int,ij.max(axis=0)+1))
    flat=np.ravel_multi_index(ij.T,shape)
    order=np.argsort(flat)
    mask=np.zeros(shape,bool)
    mask.ravel()[flat]=True
    assert int(mask.sum())==len(xy) and np.isfinite(db).all()
    db,u=db[order],u[order]
    # Keep exact thresholds for the overlay; extreme values below display range are clipped only here.
    return dict(origin=origin.tolist(),step=step,shape=shape,mask=pack(np.packbits(mask)),
        db=pack(np.rint(np.clip(db,-3000.,3000.)*10).astype('<i2')),weak=pack(np.packbits(db<-75)),
        uncertain=pack(np.packbits(u)), n=len(xy),unstable=int(u.sum()))


def counts(rows):
    return dict(n=len(rows), changed=sum(r['kind'] in CHANGED for r in rows),
        separated=sum(r['kind'] in ('separated','channel') for r in rows),
        material=sum(map(meaningful,rows)), channel=sum(r['kind']=='channel' for r in rows),
        known=sum(map(known,rows)), near=sum(r['base']['verdict']=='pass' for r in rows),
        rescued=sum(r['alt'] is not None and r['base']['verdict']=='fail' for r in rows),
        unknown=sum(r['kind']=='unknown' for r in rows), over=sum(r['kind']=='over' for r in rows))


def export(root,stage):
    n,nsha=nominations(root)
    recs=records(root,stage)
    table=make_table(n,recs)
    chosen=load(root/'selection.json')['tasks']
    project_rows=[]
    fs={}
    by_arm=defaultdict(list)
    lost=dupes=0
    for k,options in table.items():
        sites=sorted({r['site']['rank'] for v in options.values() for r in v})
        ix={s:j for j,s in enumerate(sites)}
        bins=[]
        for s in sites:
            rec=recs[f'{k}.{s}']
            bins.append(map_layer(rec['source'],rec['signal'],STAGES[stage]))
        fs[k]=dict(maps=bins)
        for i,v in options.items():
            decision=chosen[k][i]
            sel,= (j for j,r in enumerate(v) if r['site']['rank']==decision['rank'])
            x=v[sel]
            by_arm['selected'].append(x)
            by_arm['original'].append(v[0])
            lost+=known(v[0]) and not known(x)
            dupes+=not decision['unique']
            for r in v[1:]:
                if r['arm']=='random':
                    by_arm['random'].append(r)
                r.pop('native',None)
            v[0].pop('native',None)
            project_rows.append(dict(id=f'{k}:{i}',floor=k,row=i,category=x['cat'],
                geometry_status=n['floors'][k]['rows'][i]['geometry'],selection_reason=decision['reason'],
                selected=sel,options=[dict(r,map=ix[r['site']['rank']]) for r in v]))
    summary=dict(n=len(project_rows),counts={k:counts(v) for k,v in by_arm.items()},step=STAGES[stage],
        stage=stage, floors=len(fs), lost=lost, reused_task_layouts=dupes, commit=commit(),
        scope='engineering sample' if len(project_rows)<1000 else 'full validation benchmark redesign',
        manifest=digest(root/stage/'manifest.json'),nominations=nsha, selection=digest(root/'selection.json'))
    # Compact manifests can be audited without the local visualization assets.
    total=summary['n']
    orig,new=summary['counts']['original'],summary['counts']['selected']
    gain=new['material']-orig['material']
    summary['gate']=dict(confirmed_2cm=stage=='final',passed=stage=='final' and total>=20 and lost<=GATE['max_new_unsafe']
        and gain>=max(GATE['min_separated_gain'],GATE['min_fraction_gain']*total), material_gain=gain)
    p=root/stage/'export'
    p.mkdir()
    write(p/'view.json',dict(summary=summary,floors=fs,tasks=project_rows))
    write(p/'summary.json',summary)
    write(p/'manifest.json',dict(commit=commit(),view=digest(p/'view.json'),summary=digest(p/'summary.json')))
    print(json.dumps(summary),flush=True)


def main():
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('command',choices=['protocol','prepare','render','solve','select','export'])
    arg.add_argument('root',type=Path)
    arg.add_argument('--size',type=int,default=20)
    arg.add_argument('--proposals',type=int,default=1)
    arg.add_argument('--stage',choices=STAGES,default='screen')
    arg.add_argument('--workers',type=int,default=4)
    a=arg.parse_args()
    root=a.root.resolve()
    if a.command=='protocol':
        protocol(root,a.size,a.proposals)
    elif a.command=='solve':
        solve(root,a.stage,a.workers)
    elif a.command=='select':
        select(root)
    else:
        {'prepare':prepare,'render':render,'export':export}[a.command](root,a.stage)


if __name__=='__main__':
    main()
