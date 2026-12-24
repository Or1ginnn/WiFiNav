"""Frozen 47% development rule. A validation floor is counted once in the final cohort."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import os
import sys

import numpy as np

from wifinav_ap_100 import (h, shared, spread, solve, load, checked, digest, signals, start, SIGNALS)
from wifinav_ap_floor48 import RULE as SCREEN
from wifinav_ap_floor48_run import rank, fill
from wifinav_ap_100_queue import execute
from wifinav_ap47_policy import PILOT, RULE, allocate, paired, stats, allow_full

ROOT = shared.ROOT/'wifinav_ap47_val1000_20261221_run01'
CODE = Path(__file__).resolve().parent
POLICY = digest(CODE/'wifinav_ap47_policy.py')
SEAL = digest(CODE/'files.sha256')


def save(file, data):
    """Publish only complete new files. Interrupted writes never replace a frozen result."""
    raw = json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()+b'\n'
    if file.exists():
        assert file.read_bytes()==raw, file
    else:
        tmp = file.with_suffix('.tmp')
        with tmp.open('wb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,file)
    return sha256(raw).hexdigest()


def inventory():
    grid = h.sources()[0]
    nominations = load(checked(h.FULL/'nominate/nominations.json',h.FULL_PICK))
    assert set(grid)==set(nominations['floors']) and len(grid)==75
    assert nominations['sites']==h.SITES and digest(h.pool.CODE)==SIGNALS and h.commit()==shared.VERSION
    assert all(SCREEN[k]==RULE[k] for k in ('alternatives','side_top','new_maps','total_limit','grid','gap','weak_saved'))
    fresh = sorted((k for k in grid if k.split('.')[0] not in h.EXCLUDED),key=lambda k:(grid[k]['n'],k))
    assert tuple(dict.fromkeys(k.split('.')[0] for k in fresh))[:2]==tuple(k.split('.')[0] for k in PILOT)
    assert tuple(k for k in fresh if k in PILOT)==PILOT
    floors = {}
    for k,f in nominations['floors'].items():
        ids = sorted(f['rows'],key=int)
        assert f['candidate_count']>=4 and len(ids)==len(grid[k]['rows'])
        floors[k] = dict(rows=ids,n=grid[k]['n'],rx=grid[k]['grid'],candidates=min(48,f['candidate_count']))
    assert sum(len(a['rows']) for a in floors.values())==1000
    rest = sorted(set(floors)-set(PILOT),key=lambda k:(grid[k]['n'],k))
    # Mix small and large floors so a failed floor cannot block the rest of the set.
    waves = [list(PILOT)] + [rest[i::10] for i in range(10)]
    manifest = dict(rule=RULE,policy=POLICY,code=SEAL,base=shared.VERSION,source=h.ORIGINAL,
                    proposals=h.FULL_PICK,signals=SIGNALS,floors=floors,waves=waves,model_revision=None)
    pin = save(ROOT/'inventory.json',manifest)
    print('inventory',pin,len(floors),sum(f['candidates'] for f in floors.values()),
          sum(f['n'] for f in floors.values()),'wave sizes',[len(x) for x in waves],flush=True)


def directory(i):
    assert 0<=i<=10
    return ROOT/f'wave{i:02}'


def manifest():
    m = load(ROOT/'inventory.json')
    assert m['policy']==POLICY and m['code']==SEAL and m['rule']==RULE and m['base']==h.commit()
    return m


def plan(root,keys):
    grid = h.sources()[0]
    audit = load(checked(h.PRE/'sites01/sites.json',h.SITES))['floors']
    nominations = load(checked(h.FULL/'nominate/nominations.json',h.FULL_PICK))
    assert nominations['sites']==h.SITES and digest(h.pool.CODE)==SIGNALS
    out = root/'screen'
    out.mkdir(parents=True,exist_ok=True)
    jobs, batch = {}, {}
    for k in keys:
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
        sites = spread(legal.values(),{str(first['rank'])},min(48,len(legal)))
        assert len({h.location(o['xyz']) for o in sites+[orig]})==1+min(48,len(legal))
        assert all(not s['failed'] and s['distance']>=1.3 for s in sites)
        g,finder,mesh = h.scene(info)
        fid = k.split('.')[1]
        assert mesh==prior['mesh'] and prior['graph']==f['graph']
        y,tol = g['floors'][fid]['y'],g['config']['floor_tolerance_m']
        origin = finder.get_bounds()[0]
        r,c = np.nonzero(finder.get_topdown_view(.05,info['y'],tol))
        xyz = np.column_stack((float(origin[0])+.05*c,np.full(len(r),info['y']),float(origin[2])+.05*r))
        assert len(legal)>=4 and len(f['rows'])==len(info['rows'])
        path = out/(k+'.npy')
        if path.exists():
            assert np.array_equal(np.load(path),xyz)
        else:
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
        print('floor',k,len(native),len(order),len(xyz),info['n'],'line points',len(order)*count,flush=True)
    p = dict(inventory=digest(ROOT/'inventory.json'),rule=RULE,cache={},spec=h.trial.radio.SPEC,
             jobs=jobs,floors=batch,model_revision=None)
    pin = save(out/'pool.json',p)
    save(root/'plan.json',dict(pool=pin,keys=keys))
    print('sealed',root.name,pin,flush=True)


def read(root):
    index = load(root/'plan.json')
    p = load(checked(root/'screen/pool.json',index['pool']))
    assert p['inventory']==digest(ROOT/'inventory.json') and p['rule']==RULE and p['spec']==h.trial.radio.SPEC
    assert set(p['floors'])==set(index['keys'])
    return p


def fields(root,p,stage='screen'):
    s = signals(root,p,stage)
    def reject(*args):
        raise ValueError('missing samples in frozen stage')
    s.fill = reject
    return s


def queue(root,p,stage):
    """All workers use the same schedule. A map can span workers at original 1024-point boundaries."""
    f = frozen(root,p) if stage=='fine' else p
    requests = {}
    if stage=='start':
        for k,b in p['floors'].items():
            key=k+'.'+b['anchor']
            requests[key]=np.arange(p['jobs'][key]['n'])
        for k,b in p['floors'].items():
            idx = np.unique([j for line in b['lines'].values() for j in line['ids']])
            for key in b['order']:
                requests[key]=idx
    elif stage=='side':
        requests = load(root/'side.json')['requests']
    elif stage=='dense':
        requests = load(root/'rank.json')['dense']
    elif stage=='fine':
        requests = {key:np.arange(j['n']) for key,j in f['jobs'].items()}
    else:
        raise ValueError(stage)
    # Fix missing-point slices before stage entry to avoid changing them on retries.
    slots = {key+'@'+str(a):(key,ids[a:a+4096]) for key,ids in requests.items() for a in range(0,len(ids),4096)}
    return f,slots


def worker(root,p,stage,verify):
    # This historical run includes old powers from several unversioned pools.
    # Reading/validating its artifacts is safe, appending new-model fields is not.
    if not verify:
        import wifinav_radio_fast as radio
        if getattr(radio, 'CHANNEL_MODEL', None) is not None:
            raise RuntimeError('The frozen AP47 pool is offset-only. Use an isolated run for new channels.')
    data,slots = queue(root,p,stage)
    prefix = 'fine' if stage=='fine' else 'screen'
    hsh = sha256((digest(root/prefix/'pool.json')+stage+SEAL).encode())
    for unit,(_,ids) in slots.items():
        hsh.update(unit.encode()+b'\0'+np.asarray(ids,dtype='<i8').tobytes())
    pin = hsh.hexdigest()
    if verify or not slots:
        return execute(root,stage,pin,list(slots),None,verify=True)
    start()
    c = signals(root,data,prefix)
    def compute(unit):
        key,ids = slots[unit]
        c.fields.clear()
        fill(c,{key:ids},stage)
    try:
        execute(root,stage,pin,list(slots),compute)
    finally:
        c.conn.close()


def solve_one(args):
    root,stage,key = args
    p = read(root)
    plan = frozen(root,p) if stage=='fine' else p
    c = fields(root,plan,stage)
    try:
        job = plan['jobs'][key]
        k = job['floor']
        names = [k+':'+i for i in p['floors'][k]['lines']]
        result = h.solve_field(c,key,names)
        opts = {n.split(':')[1]:r for n,r in result['options'].items()}
        assert set(opts)==set(p['floors'][k]['lines'])
        rows = {i:shared.compact(r) for i,r in opts.items()}
        print('solved',stage,key,len(rows),sum(r['strict'] for r in rows.values()),flush=True)
        return key,rows,result['field'],opts if stage=='fine' else {}
    finally:
        c.conn.close()


def solve_keys(root,keys,stage='screen'):
    with ProcessPoolExecutor(max_workers=6) as workers:
        return list(workers.map(solve_one,[(root,stage,key) for key in keys]))


def anchor(root,p):
    keys = [k+'.'+b['anchor'] for k,b in p['floors'].items()]
    rows,choices,pins={},{},{}
    for key,r,pin,_ in solve_keys(root,keys):
        k,s = key.rsplit('.',1)
        rows[k]={s:r}
        choices[k]=shared.choose(rows[k],s)
        pins[key]=pin
    save(root/'anchors.json',dict(rows=rows,choices=choices,fields=pins,pool=digest(root/'screen/pool.json')))


def side(root,p):
    # Match the original rank() top-four prefilter. rank() later recomputes
    # the full proposal independently and rejects any missing requested reading.
    anchors = load(root/'anchors.json')
    assert anchors['pool']==digest(root/'screen/pool.json')
    c = fields(root,p)
    requests = {}
    for k,b in p['floors'].items():
        c.fields.clear()
        xyz = np.load(checked(root/'screen'/(k+'.npy'),p['jobs'][b['order'][0]]['rx']))
        for i,line in b['lines'].items():
            if anchors['rows'][k][b['anchor']][i]['strict']:
                continue
            ix,d = np.asarray(line['ids']),np.asarray(line['meters'])
            def score(key):
                db,u = c.field(key)
                assert np.isfinite(db[ix]).all()
                mask = u[ix] | (np.abs(db[ix]+75.)<=SCREEN['near_db'])
                return -float(d @ ((db[ix]<-75.) & ~mask)),int(key.rsplit('.',1)[1])
            ids,_ = h.pool.strip(line['xy'],xyz)
            for j in sorted(b['order'],key=score)[:RULE['side_top']]:
                requests.setdefault(j,set()).update(ids[ids>=0].tolist())
    c.conn.close()
    for j,ids in requests.items():
        b = p['floors'][p['jobs'][j]['floor']]
        requests[j] = sorted(ids-{idx for l in b['lines'].values() for idx in l['ids']})
    save(root/'side.json',dict(anchor=digest(root/'anchors.json'),requests=requests))
    print('side points',sum(map(len,requests.values())),flush=True)


def nominations(root,p):
    anchors = load(root/'anchors.json')
    sparse = load(root/'side.json')
    assert sparse['anchor']==digest(root/'anchors.json')
    c = fields(root,p)
    proofs,dense={},{}
    for k,b in p['floors'].items():
        c.fields.clear()
        r = rank(c,anchors,k,b)
        r.pop('cache')
        r.pop('pool')
        assert len(set(r['new']))==4 and set(r['new'])<=set(b['order'])
        proofs[k]=r
        lines = {idx for l in b['lines'].values() for idx in l['ids']}
        for key in r['new']:
            done = lines | set(sparse['requests'].get(key,[]))
            dense[key] = sorted(set(range(p['jobs'][key]['n']))-done)
    c.conn.close()
    return dict(proofs=proofs,dense=dense,side=digest(root/'side.json'))


def freeze(root,p):
    proposal = load(root/'rank.json')
    # NumPy builds can differ by the last bit. Replay proposals in the CPU solver too.
    check = nominations(root,p)
    assert all(check['proofs'][k]['new']==r['new'] for k,r in proposal['proofs'].items())
    assert check['dense']==proposal['dense'] and check['side']==proposal['side']
    anchors = load(root/'anchors.json')
    assert anchors['pool']==digest(root/'screen/pool.json')
    rows,pins,choices = {},{},{}
    keys = [k+'.'+b['anchor'] for k,b in p['floors'].items()]+list(proposal['dense'])
    for key,r,pin,_ in solve_keys(root,keys):
        k,s=key.rsplit('.',1)
        rows.setdefault(k,{})[s]=r
        pins[key]=pin
    for k,b in p['floors'].items():
        j=k+'.'+b['anchor']
        assert pins[j]==anchors['fields'][j] and rows[k][b['anchor']]==anchors['rows'][k][b['anchor']]
        assert len(rows[k])==5
        choices[k]=allocate(rows[k],b['anchor'])
        print('5cm',k,choices[k]['sites'],choices[k]['score'],flush=True)
    screen = dict(pool=digest(root/'screen/pool.json'),fields=pins,rows=rows,choices=choices,rank=digest(root/'rank.json'))
    pin = save(root/'screen.json',screen)
    (root/'fine').mkdir(exist_ok=True)
    jobs = fine_jobs(p,screen)
    fpin = save(root/'fine/pool.json',dict(screen=pin,choices=choices,jobs=jobs,cache={},rule=RULE,spec=p['spec']))
    save(root/'freeze.json',dict(screen=pin,fine=fpin))
    print('freeze',fpin,len(jobs),sum(j['n'] for j in jobs.values()),flush=True)


def fine_jobs(p,screen):
    jobs = {}
    for k,b in p['floors'].items():
        chosen = allocate(screen['rows'][k],b['anchor'])
        assert chosen==screen['choices'][k]
        for site in chosen['sites'][1:]:
            key=k+'.'+site
            jobs[key]=dict(p['jobs'][key],rx=b['rx2'],n=b['n2'])
    return jobs


def frozen(root,p):
    seal = load(root/'freeze.json')
    f = load(checked(root/'fine/pool.json',seal['fine']))
    t = load(checked(root/'screen.json',seal['screen']))
    assert f['screen']==seal['screen'] and t['pool']==digest(root/'screen/pool.json')
    assert t['rank']==digest(root/'rank.json') and t['choices']==f['choices']
    assert f['rule']==RULE and not f['cache'] and f['spec']==p['spec'] and f['jobs']==fine_jobs(p,t)
    return f


def report(root,p):
    f = frozen(root,p)
    tables,refs,pins = {},{},{}
    for key,r,pin,raw in solve_keys(root,list(f['jobs']),'fine'):
        k,s = key.rsplit('.',1)
        tables.setdefault(k,{})[s]=r
        refs[key]=raw
        pins[key]=pin
    rows,chosen,by_floor = {},{},{}
    for k,b in p['floors'].items():
        prev = h.old(k)
        assert prev['field']==b['base'] and prev['graph']==b['graph']
        a = b['anchor']
        key = k+'.'+a
        site = p['jobs'][key]['site']
        refs[key] = {i:dict(row,site=site) for i,row in prev['rows'].items()}
        tables.setdefault(k,{})[a] = {i:shared.compact(r) for i,r in refs[key].items()}
        table = tables[k]
        allocation = f['choices'][k]
        assert set(table)==set(allocation['sites'])
        floor_rows={}
        for i,line in b['lines'].items():
            s,t = allocation['picks'][i],allocation['first'][i]
            n=k+':'+i
            pair = paired(table[a][i],table[t][i],table[s][i])
            rows[n]=floor_rows[n]=pair
            final = a if pair['fallback'] else s
            obj = refs[k+'.'+final][i]
            assert shared.compact(obj)==pair['safe'] and obj['base']['points']==line['xy']
            chosen[n]=obj
        by_floor[k]=stats(floor_rows)
    summary=stats(rows)
    assert not summary['safe']['lost_known']
    proof = save(root/'references.json',chosen)
    result = dict(policy=POLICY,screen=f['screen'],fine=digest(root/'fine/pool.json'),fields=pins,
                  references=proof,rows=rows,summary=summary,floors=by_floor)
    pin = save(root/'report.json',result)
    save(root/'end.json',dict(report=pin))
    print('report',pin,len(rows),[summary[t]['count'] for t in ('original','first','raw','safe')],flush=True)


def verified(root):
    p = read(root)
    f = frozen(root,p)
    r = load(checked(root/'report.json',load(root/'end.json')['report']))
    assert r['fine']==digest(root/'fine/pool.json') and r['screen']==f['screen'] and r['policy']==POLICY
    assert set(r['fields'])==set(f['jobs']) and stats(r['rows'])==r['summary']
    refs = load(checked(root/'references.json',r['references']))
    assert set(refs)==set(r['rows'])=={k+':'+i for k,b in p['floors'].items() for i in b['lines']}
    for n,t in r['rows'].items():
        k,i=n.split(':')
        b=p['floors'][k]
        a=f['choices'][k]
        assert str(t['raw']['ap'])==a['picks'][i] and str(t['first_raw']['ap'])==a['first'][i]
        assert paired(t['original'],t['first_raw'],t['raw'])==t and str(t['safe']['ap']) in a['sites']
        assert shared.compact(refs[n])==t['safe'] and refs[n]['base']['points']==b['lines'][i]['xy']
    return r


def gate():
    root = directory(0)
    r = verified(root)
    assert set(r['floors'])==set(PILOT)
    result = dict(report=digest(root/'report.json'),allowed=allow_full(r['rows']),summary=r['summary'],policy=POLICY)
    save(ROOT/'gate.json',result)
    print('validation',result,flush=True)
    if not result['allowed']:
        raise SystemExit(42)


def finish(m):
    gate()
    rows,proofs,locations = {},{},{}
    for i,keys in enumerate(m['waves']):
        root = directory(i)
        r = verified(root)
        assert set(r['floors'])==set(keys) and not (rows.keys() & r['rows'].keys())
        rows.update(r['rows'])
        proofs[root.name]=digest(root/'report.json')
        locations.update({k:c['sites'] for k,c in load(root/'screen.json')['choices'].items()})
    assert len(rows)==1000 and len(locations)==75
    assert set(rows)=={k+':'+n for k,b in m['floors'].items() for n in b['rows']}
    summary=stats(rows)
    assert not summary['safe']['lost_known']
    print('final',save(ROOT/'report.json',dict(reports=proofs,locations=locations,inventory=digest(ROOT/'inventory.json'),
          rows=rows,summary=summary,policy=POLICY)),summary['safe']['count'],flush=True)


def main():
    assert ROOT.resolve()==ROOT and CODE==ROOT/'code'
    cmd = sys.argv[1]
    if cmd=='inventory':
        return inventory()
    m = manifest()
    if cmd=='gate':
        return gate()
    if cmd=='finish':
        return finish(m)
    i = int(sys.argv[2])
    root = directory(i)
    if i>0:
        g = load(ROOT/'gate.json')
        assert g['policy']==POLICY and g['allowed'] and g['report']==digest(directory(0)/'report.json')
        assert allow_full(load(directory(0)/'report.json')['rows'])
    if cmd=='plan':
        return plan(root,m['waves'][i])
    p=read(root)
    assert set(p['floors'])==set(m['waves'][i])
    if cmd in ('work','verify'):
        return worker(root,p,sys.argv[3],cmd=='verify')
    if cmd=='rank':
        return save(root/'rank.json',nominations(root,p))
    if cmd=='replay':
        assert nominations(root,p)==load(root/'rank.json')
        return
    if cmd=='audit':
        verified(root)
        return
    return {'anchor':anchor,'side':side,'freeze':freeze,'report':report}[cmd](root,p)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    main()
