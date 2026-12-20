"""Extend the locked 22-task development sample to seven whole floors, 100 tasks."""
import os
from pathlib import Path
import sys
from time import sleep

import numpy as np

from wifinav_ap_floor48 import h, shared, spread, RULE, solve, load, checked, digest

HERE = Path(__file__)
ORIG = shared.ROOT/'wifinav_ap_floor48_20261220_run01'
REPORT = '0f6583392e9588f4d9d47ed47afb7e09ca783393ab3fa9ee4d7fb189f476e8a0'
LOCK = 'ca50d398ca9ce2b8e38e611404faf8fea0f021bcdc8daa9de6b4c4d73454dc3d'
SELECTION = {
    'q3zU7Yy5E5s.L1': (20,49,7149,43490),
    'qyAac8rV8Zk.L3': (11,62,7282,44460),
    'TEEsavR23oF.L2': (14,70,7476,45820),
    'a8BtkwhxdRV.L1': (14,71,8893,54254),
    'bxsVRursffK.L2': (19,99,9904,60072),
}
SIGNALS = '5be6eb37b973dbe7dccbc28a14634be79691f2cd9d1d4dee44438e1197e5df8c'


def prior22():
    result = load(checked(ORIG/'report.json',REPORT))
    freeze = load(checked(ORIG/'fine/pool.json',LOCK))
    assert result['pool']==LOCK and freeze['rule']==RULE
    screen = load(checked(ORIG/'screen.json',freeze['screen']))
    assert freeze['choices']==screen['choices'] and len(result['rows'])==22
    assert len(set(k.split('.')[0] for k in [*SELECTION,*freeze['choices']]))==7
    return result,screen


def plan(root):
    prior22()
    grid = h.sources()[0]
    audit = load(checked(h.PRE/'sites01/sites.json',h.SITES))['floors']
    nominations = load(checked(h.FULL/'nominate/nominations.json',h.FULL_PICK))
    assert nominations['sites']==h.SITES and digest(h.pool.CODE)==SIGNALS
    out = root/'screen'
    out.mkdir()
    jobs, batch = {}, {}
    for k, capsule in SELECTION.items():
        assert k.split('.')[0] in h.EXCLUDED
        info,f,prior = grid[k],nominations['floors'][k],h.old(k)
        i = min(f['rows'], key=int)
        opts = [dict(site=s,arm=h.trial.arm_of(s)) for s in f['rows'][i]['sites']]
        legal = {}
        h.pool.sites(dict(floor=k,row=i,id=k+':'+i,options=opts),audit[k],f,set(),legal=legal)
        orig = opts[0]['site']
        assert not orig['failed'] and orig['xyz']==info['ap']
        anchor = str(orig['rank'])
        # There is no previous floor allocation here. Start with the audited
        # position furthest from the anchor, then use the previous maximin rule.
        first = max(legal.values(),key=lambda a:(a['distance'],-a['rank']))
        sites = spread(legal.values(),{str(first['rank'])})
        assert len({h.location(o['xyz']) for o in sites+[orig]})==49
        assert all(not s['failed'] and s['distance']>=1.3 for s in sites)
        g,finder,mesh = h.scene(info)
        fid = k.split('.')[1]
        assert mesh==prior['mesh'] and prior['graph']==f['graph']
        y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
        origin = finder.get_bounds()[0]
        r,c = np.nonzero(finder.get_topdown_view(.05,info['y'],tol))
        xyz = np.column_stack((float(origin[0])+.05*c,np.full(len(r),info['y']),float(origin[2])+.05*r))
        assert (len(f['rows']),len(legal),len(xyz),info['n'])==capsule
        path = out/(k+'.npy')
        np.save(path,xyz)
        rx = digest(path)
        tree = h.cKDTree(xyz[:,::2])
        native = {str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
        with np.load(checked(h.PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
            nodes,edges = z['p'],z['edges']
        assert set(native)==set(f['rows'])==set(prior['rows'])
        lines = {}
        for i in sorted(native,key=int):
            base = h.exact_reference(finder,y,tol,nodes,edges,native[i],prior['rows'][i]['base'])
            _,ix,d = h.pieces(base,tree)
            lines[i] = dict(xy=base[:,::2].tolist(),ids=ix.tolist(),meters=d.tolist())
        order = []
        for s in sites+[orig]:
            key = k+'.'+str(s['rank'])
            jobs[key] = dict(key=key,floor=k,site=s,prior=orig,n=len(xyz),geometry=info['sha'],
                             mesh=mesh,rx=rx,rows=sorted(lines,key=int))
            if s is not orig:
                order.append(key)
        batch[k] = dict(anchor=anchor,order=order,lines=lines,n2=info['n'],rx2=info['grid'],
                        capacity=len(legal),graph=prior['graph'],base=prior['field'])
        count = len({j for l in lines.values() for j in l['ids']})
        print('floor',k,capsule,'line points',48*count,flush=True)
    assert len(jobs)==245 and sum(len(b['lines']) for b in batch.values())==78
    p = dict(base=h.commit(),driver=digest(HERE),rule=RULE,signals=SIGNALS,source=h.ORIGINAL,
             proposals=h.FULL_PICK,prior=REPORT,cache={},model_revision=None,spec=h.trial.radio.SPEC,
             jobs=jobs,floors=batch,cohort='22+78',target=50)
    pin = shared.save(out/'pool.json',p)
    with (root/'plan.sha256').open('x') as fp:
        fp.write(pin+'  screen/pool.json\n')
    print('sealed cohort',pin,flush=True)
    baseline = {}
    for k,b in batch.items():
        site = jobs[k+'.'+b['anchor']]['site']
        baseline[k] = {i:shared.compact(dict(row,site=site)) for i,row in h.old(k)['rows'].items()}
        print('2cm original',k,len(baseline[k]),sum(x['strict'] for x in baseline[k].values()))
    print('original',shared.save(root/'original.json',dict(pool=pin,rows=baseline)),flush=True)


def read(root):
    pin,suffix = (root/'plan.sha256').read_text().split()
    assert suffix=='screen/pool.json'
    p = load(checked(root/suffix,pin))
    assert p['base']==h.commit()==shared.VERSION and p['spec']==h.trial.radio.SPEC
    assert p['driver']==digest(HERE) and p['signals']==digest(h.pool.CODE)==SIGNALS
    assert p['prior']==REPORT and p['rule']==RULE and set(p['floors'])==set(SELECTION)
    return p,pin


def signals(root,p,stage='screen'):
    rxdir = h.BASE/'grids' if stage=='fine' else root/'screen'
    cache = h.pool.Signals(root/stage,p,rxdir=rxdir)
    cache.grid = h.sources()[0]
    return cache


def start():
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    assert os.environ['CUDA_VISIBLE_DEVICES'].startswith('GPU-') and ',' not in os.environ['CUDA_VISIBLE_DEVICES']
    initialize()


def render_originals(root):
    p,pin = read(root)
    start()
    cache = signals(root,p)
    for k in SELECTION:
        key = k+'.'+p['floors'][k]['anchor']
        while os.statvfs(root).f_favail<160:
            print('waiting for inode headroom',flush=True)
            sleep(60)
        cache.fill({key:np.arange(p['jobs'][key]['n'])},'anchor')
        assert np.isfinite(cache.field(key)[0]).all()
    cache.conn.close()
    print('anchors ready',pin,flush=True)


def solve_originals(root):
    p,pin = read(root)
    cache = signals(root,p)
    fields,rows,choices = {},{},{}
    for k,b in p['floors'].items():
        s = b['anchor']
        key = k+'.'+s
        row,fields[key] = solve(cache,key)
        rows[k] = {s:row}
        choices[k] = shared.choose(rows[k],s)
        print('5cm anchor',k,choices[k][-1]['score'],flush=True)
    cache.conn.close()
    print('anchors',shared.save(root/'cached.json',dict(pool=pin,rows=rows,fields=fields,choices=choices)))


def check_root(root):
    if not __debug__ or root.parent!=shared.ROOT or root.name!='wifinav_ap_floor100_20261220_run01':
        raise ValueError('isolated diagnostic directory and assertions required')


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    check_root(root)
    {'plan':plan,'render':render_originals,'solve':solve_originals}[sys.argv[2]](root)
