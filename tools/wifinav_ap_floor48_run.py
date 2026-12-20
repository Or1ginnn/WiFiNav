"""One isolated GPU job. Verify cached inputs, rank at 5 cm, freeze, then recheck at 2 cm."""
from collections import defaultdict
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from wifinav_ap_floor48 import (shared, h, load, digest, checked, previous, protocol,
                                solve, Overlay, RULE)
from wifinav_ap_floor48_score import nominate, compare

PLAN = '410b6b7e347e43d87f1d7cabac32aea17e0264a888ae681685213be703aec7ae'
CACHE = '984f1d456e1a9cee657b68ce51b3bd070c04fa723dc19cebef1866ab05404e0e'
HAB = '/opt/anaconda3/envs/habitat0.3.0/bin/python'


def inputs(root):
    checked(root/'screen/pool.json', PLAN)
    p = protocol(root)
    c = load(checked(root/'cached.json', CACHE))
    assert c['pool'] == PLAN
    return p, c


def fill(cache, requests, stage):
    for key, ix in sorted(requests.items()):
        while os.statvfs(cache.dest).f_favail < 600:
            from time import sleep
            print('inode guard, retrying in 60 seconds',flush=True)
            sleep(60)
        ix = np.unique(ix)
        db,_ = cache.field(key)
        if np.isnan(db[ix]).any():
            cache.fill({key:ix},stage)
        assert np.isfinite(db[ix]).all()


def rank(cache, c, k, floor):
    order, lines = floor['order'], floor['lines']
    requests = {key:[j for line in lines.values() for j in line['ids']] for key in order}
    fill(cache,requests,'line')
    print('lines complete',k,len(order),flush=True)
    missing = set(order)-set(c['fields'])
    xyz = np.load(checked(cache.rxdir/(k+'.npy'),cache.p['jobs'][order[0]]['rx']))
    scores, strips, side = {}, {}, defaultdict(list)
    for i, line in lines.items():
        ix, d = np.asarray(line['ids']), np.asarray(line['meters'])
        rows = scores[i] = {}
        for key in order:
            db,u = cache.field(key)
            mask = u[ix] | (np.abs(db[ix]+75) <= RULE['near_db'])
            weak = db[ix] < -75
            rows[key] = dict(lower=float(d @ (weak & ~mask)),upper=float(d @ (weak | mask)))
        site = c['choices'][k][-1]['picks'][i]
        if c['rows'][k][site][i]['strict']:
            continue
        ids, ds = h.pool.strip(line['xy'],xyz)
        top = sorted(missing,key=lambda j:(-rows[j]['lower'], int(j.rsplit('.',1)[1])))[:RULE['side_top']]
        strips[i] = ids,ds,top
        for j in top:
            side[j].extend(ids[ids>=0].tolist())
    fill(cache,side,'side')
    for i,(ids,ds,top) in strips.items():
        for j in top:
            db,u = cache.field(j)
            cost = 1.+(db < -75)+np.clip((-75.-db)/10.,0.,1.)
            ok = (ids>=0) & ~u[ids] & (np.abs(db[ids]+75.)>RULE['near_db'])
            scores[i][j]['contrast'] = h.pool.proxy(np.where(ok,cost[ids],np.inf),ds)
    new = nominate({i:scores[i] for i in strips} if strips else scores,missing,RULE['new_maps'])
    return dict(pool=PLAN,cache=CACHE,floor=k,uncovered=sorted(strips),scores=scores,new=new)


def verify_rank(root, p, c):
    # Use the writer's NumPy build for bit-exact DP replay, independently of Habitat.
    cache = Overlay(root,p)
    try:
        for k,b in p['floors'].items():
            assert load(root/'screen'/(k+'.rank.json')) == rank(cache,c,k,b)
    finally:
        cache.close()
    print('rank replay exact',np.__version__,flush=True)


def collect(root, p, c):
    radio = 'runtime/envs/sionna_rt_2_2_0_py311/bin/python'
    subprocess.run([radio,'-P','-B','-u',__file__,str(root),'verify-rank'],check=True,
                   env=dict(os.environ,CUDA_VISIBLE_DEVICES=''))
    rows, choices, pins = {}, {}, {}
    cache = Overlay(root,p)
    for k,b in p['floors'].items():
        proof = load(root/'screen'/(k+'.rank.json'))
        # Require identical candidate decisions under the Habitat build as well.
        replay = rank(cache,c,k,b)
        assert all(proof[a]==replay[a] for a in ('pool','cache','floor','uncovered','new'))
        rows[k] = dict(c['rows'][k])
        for key in proof['new']:
            s = key.rsplit('.',1)[1]
            assert s not in rows[k]
            rows[k][s], pins[key] = solve(cache,key)
        choices[k] = shared.choose(rows[k],b['anchor'])
        print('5cm',k,choices[k][-1],flush=True)
    cache.close()
    screen = shared.save(root/'screen.json',dict(pool=PLAN,cache=CACHE,rows=rows,fields=pins,choices=choices))
    jobs = {}
    for k,b in p['floors'].items():
        assert len(choices[k][-1]['sites']) <= RULE['total_limit']
        for s in choices[k][-1]['sites']:
            if s in b['previous']:
                continue
            key = k+'.'+s
            jobs[key] = dict(p['jobs'][key],n=b['n2'],rx=b['rx2'])
    (root/'fine').mkdir(exist_ok=True)
    pin = shared.save(root/'fine/pool.json',dict(screen=screen,choices=choices,jobs=jobs,cache={},
                                              spec=p['spec'],rule=RULE,base=p['base']))
    print('5cm frozen',pin,'new 2cm maps',list(jobs),flush=True)
    print('screen total',sum(x[-1]['score'][1] for x in choices.values()),'of 22',flush=True)


def locked(root,p):
    f = load(root/'fine/pool.json')
    screen = load(checked(root/'screen.json',f['screen']))
    assert screen['pool']==PLAN and screen['cache']==CACHE and f['choices']==screen['choices']
    assert f['rule']==RULE and f['base']==h.commit() and f['spec']==p['spec']
    expected = {}
    for k,b in p['floors'].items():
        choices = shared.choose(screen['rows'][k],b['anchor'])
        assert f['choices'][k] == choices
        for s in choices[-1]['sites']:
            if s not in b['previous']:
                key = k+'.'+s
                expected[key] = dict(p['jobs'][key],n=b['n2'],rx=b['rx2'])
    assert expected==f['jobs'] and not f['cache']
    return f


def report(root,p):
    f = locked(root,p)
    old = previous('fine')['rows']
    small = previous('allocation')['choices']
    cache = h.pool.Signals(root/'fine',f,rxdir=h.BASE/'grids')
    cache.grid = h.sources()[0]
    fields, paired, by_floor = {}, {}, {}
    for k,b in p['floors'].items():
        data = dict(old[k])
        for s in f['choices'][k][-1]['sites']:
            if s in data:
                continue
            key = k+'.'+s
            data[s], fields[key] = solve(cache,key)
        each = {}
        for i in b['lines']:
            a = b['anchor']
            z = small[k][-1]['picks'][i]
            s = f['choices'][k][-1]['picks'][i]
            each[k+':'+i] = dict(original=data[a][i],small=data[z][i],expanded=data[s][i])
        paired.update(each)
        by_floor[k] = compare(each)['summary']
    cache.conn.close()
    assert len(paired)==22
    final = compare(paired)
    assert final['summary']['small']['count'] == 10 and not final['summary']['safe']['lost_known']
    pin = shared.save(root/'report.json',dict(pool=cache.pin,screen=f['screen'],fields=fields,
                                             by_floor=by_floor,**final))
    print('2cm',pin,final['summary'],flush=True)


def run(root,p,c):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    assert os.environ['CUDA_VISIBLE_DEVICES'].startswith('GPU-') and ',' not in os.environ['CUDA_VISIBLE_DEVICES']
    initialize()
    cache = Overlay(root,p)
    for k,b in p['floors'].items():
        proof = rank(cache,c,k,b)
        shared.save(root/'screen'/(k+'.rank.json'),proof)
        print('nominated',k,proof['new'],flush=True)
        fill(cache,{j:np.arange(p['jobs'][j]['n']) for j in proof['new']},'screen')
    cache.close()
    def cpu(cmd):
        subprocess.run([HAB,'-B','-u',__file__,str(root),cmd],check=True,
                       env=dict(os.environ,CUDA_VISIBLE_DEVICES=''))
    cpu('freeze')
    f = locked(root,p)
    cache = h.pool.Signals(root/'fine',f,rxdir=h.BASE/'grids')
    cache.grid = h.sources()[0]
    fill(cache,{j:np.arange(job['n']) for j,job in f['jobs'].items()},'fine')
    cache.conn.close()
    cpu('report')


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve()
    assert root.parent==shared.ROOT and root.name.startswith('wifinav_ap_floor48_') and __debug__
    p,c = inputs(root)
    cmd = sys.argv[2]
    if cmd=='run':
        run(root,p,c)
    elif cmd=='verify-rank':
        verify_rank(root,p,c)
    elif cmd=='freeze':
        collect(root,p,c)
    elif cmd=='report':
        report(root,p)
    elif cmd=='check':
        print('verified', PLAN, CACHE, len(p['jobs']),sum(c['need'].values()),flush=True)
    else:
        raise ValueError(cmd)
