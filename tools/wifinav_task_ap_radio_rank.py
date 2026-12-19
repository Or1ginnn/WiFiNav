"""Use actual 5 cm radio readings to rank the next AP on the fixed pilot."""
import argparse
from collections import defaultdict
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np
from scipy.spatial import cKDTree

import wifinav_task_ap as trial
from wifinav_task_ap_local_check import LOCAL, RETRY, QUEUE, source
from wifinav_task_ap_retry import PILOT, PILOT_SOLVED, assign, status, metrics
from wifinav_task_ap_assignment import location
from wifinav_task_ap_sparse import exact_reference, probe_lines, evidence
from wifinav_spatial import pieces
from wifinav_trade import offset
from wifinav_grid2 import archive, checked, commit, digest, load, require, validate, write
from wifinav_position import BASE, scene, sources
from wifinav_swap_compare import PRE, old
from wifinav_through import recover, tiny

PARENT = PILOT.parent
STEM = 'wifinav_task_ap_20261219_'
RUNS = (
    (PILOT/'screen', PILOT_SOLVED),
    (RETRY/'round01/screen', '2467d3ec9570a5c332792591b8955305e556bf3b36338dc82a8fd4cc28282b2f'),
    (RETRY/'round02/screen', '11524afd3f0d69ffa76551689cd1703162cd0c96f3c567d4a06d3fecafbbd623'),
    (PARENT/(STEM+'local02')/'screen', '2b4fd9381ca9e15b5654a146cd33d117f2288df0ccdc859f5219b6f754ac89f8'),
)
LOCAL01 = PARENT/(STEM+'local01')
REPLAY = PARENT/(STEM+'radio_rank01')
REPLAY_PROTOCOL = '9259fc7d55ecc1ada43a93d8ca69ff1a6253db6dae81c9b62b069da9e3f571cc'
REPLAY_CAL = 'ffd403e585c200967113bf10428cefffed0c4ae36045667afe9115f3456b857c'
REPLAY_SPARSE = '23218f769a210df524e4ca327bf8017d40481b4d958d7dcd6577e1fccb18df9a'
PROBES = '2922946009f123f0793b37b4c7dea15cf4a9bc13405bc4d5597a6b1f4c00b7a1'
NEAR_DB = .01  # one percent of a dB; retain cells this close to the severe threshold
RULE = dict(max_abs_error_db=NEAR_DB, exact_shortest_cells=True, probe_measure='max_offset_m', max_dense_new_per_task=1,
            excluded='every shortest-route cell confirmed above the severe threshold',
            ranking='verified probe gain, shortest has weak evidence, near/far weak contrast, position order')
SCRIPT = Path(__file__)


def records():
    all_rows = defaultdict(dict)
    for path, pin in RUNS:
        m = load(checked(path/'manifest.json', pin))
        for pair, options in source(path,m['plan'],True).items():
            for xyz, option in options.items():
                if xyz in all_rows[pair]:
                    assert option['metrics']==all_rows[pair][xyz]['metrics']
                all_rows[pair][xyz] = option
    assert len(all_rows)==20
    return all_rows


def by_floor(rows):
    floors = defaultdict(dict)
    for (k,i),opts in rows.items():
        floors[k][i] = sorted(opts.values(),key=lambda x:x['arm']!='original')
        assert floors[k][i][0]['arm']=='original'
    return floors


def pack_routes(k, ids, info, gridfile, probes):
    prior = old(k)
    g, finder, mesh = scene(info)
    assert mesh==prior['mesh']==probes['mesh'] and prior['graph']==probes['graph']
    fid=k.split('.')[1]
    y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
    native={str(t['source_row']):np.asarray(t['native']) for t in g['tasks'] if t['floor']==fid}
    with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
        nodes,edges=z['p'],z['edges']
    tree=cKDTree(np.load(gridfile)[:,::2])
    routes={}
    for i in ids:
        base=exact_reference(finder,y,tol,nodes,edges,native[i],prior['rows'][i]['base'])
        alt=probe_lines(finder,y,tol,base,probes['rows'][i]['alternatives'],max_gap=True)
        routes[i]=[dict(parts=[v.tolist() for v in pieces(line,tree)],gap=gap)
                   for line,gap in [(base,0.),*alt]]
    return routes


def prepare(out):
    prior=records()
    queue=load(checked(RETRY/'retry.json',QUEUE))['queue']
    local=load(checked(LOCAL01/'nominate/nominations.json',LOCAL))['floors']
    probes=load(checked(LOCAL01/'probes.json',PROBES))['floors']
    p=load(checked(PILOT/'screen/plan.json',load(checked(PILOT/'screen/manifest.json',PILOT_SOLVED))['plan']))
    grid,_=sources()
    origins={j['floor']:j for j in p['jobs'] if j['site']['rank']==j['prior']['rank']}
    floors=by_floor(prior)
    keep={k:assign(v) for k,v in floors.items()}
    routes, targets, jobs, calibration, shadow={},{},{},{},{}
    for k,f in floors.items():
        orig=origins[k]
        path=checked(PILOT/'screen'/(k+'.npy'),orig['rx'])
        routes[k]=pack_routes(k,f,grid[k],path,probes[k])
        for i,opts in f.items():
            key=f'{k}:{i}'
            for option in opts:
                if option['arm']!='original':
                    ap=option['site']['rank']
                    shadow[f'{key}/{ap}']=dict(id=key,job=dict(orig,site=option['site']),
                        source=option['source'],signal=option['signal'],metrics=option['metrics'],base=option['base'])
            if keep[k][i] and keep[k][i]['metrics']['hit']:
                continue
            sites={}
            for s in queue[k][i]+local[k]['rows'][i]['sites']:
                xyz=location(s['xyz'])
                if xyz not in prior[k,i]:
                    assert not s['failed'] and s['rank']!=orig['prior']['rank']
                    sites.setdefault(xyz,s)
            targets[key]=list(sites.values())
            for s in sites.values():
                name=f"{k}.{s['rank']}"
                j=jobs.setdefault(name,dict(orig,key=name,site=s,rows=[]))
                assert j['site']['xyz']==s['xyz']
                j['rows'].append(i)
    # One task/AP pair per floor, preferring hits and unstable cases, frozen before replay.
    for key,r in shadow.items():
        k=r['job']['floor']
        order=(not r['metrics']['hit'],r['metrics']['confirmed'],key)
        if k not in calibration or order<calibration[k][0]:
            calibration[k]=(order,key)
    cal=[v[1] for _,v in sorted(calibration.items())]
    require(len(targets)==17 and all(targets.values()) and len(cal)==16,'pilot set or available candidates changed')
    out.mkdir(exist_ok=True)
    require(not (out/'protocol.json').exists(),'protocol already present')
    spec=dict(commit=commit(),script=digest(SCRIPT),radio_driver=digest(trial.CODE),
        radio_module=digest(Path(trial.radio.__file__)),radio_spec=p['spec'],model_revision=None,
        solver_inputs=p['original'],queue=QUEUE,local=LOCAL,probes=PROBES,rule=RULE,
        prior=[h for _,h in RUNS],routes=routes,targets=targets,jobs=jobs,shadow=shadow,calibration=cal)
    write(out/'protocol.json',spec)
    print('protocol',digest(out/'protocol.json'),'unresolved',len(targets),'pairs',sum(map(len,targets.values())),
          'fields',len(jobs),'calibration',len(cal),flush=True)


def needs(routes):
    return np.unique(np.concatenate([np.asarray(r['parts'][1],int) for r in routes]))


def reading(routes, ids, db, uncertain):
    marks=[]
    for r in routes:
        pts,ix,d=map(np.asarray,r['parts'])
        slots=np.searchsorted(ids,ix)
        assert np.array_equal(ids[slots],ix)
        vals=db[slots]
        # A value indistinguishable from the cutoff supplies no proof of strong coverage.
        mask=uncertain[slots] | (abs(vals+75.)<=NEAR_DB)
        parts=(pts,np.arange(len(ix)),d)
        marks.append(dict(evidence(parts,vals,mask),gap=r['gap']))
    return marks


def rank(scores):
    a,*alts=scores
    if a['weak_upper']<=1e-9 and a['uncertain_cells']==0:
        return None
    choices=[]
    for b in alts:
        if b['gap']<.20:
            continue
        savings=a['weak_lower']-b['weak_upper']
        rescue=a['verdict']=='fail' and b['verdict']=='pass'
        cheap=b['cost_high']<a['cost_low']-1e-7
        gain=(b['verdict']=='pass' and (rescue or (cheap and savings>1e-7)))
        choices.append((gain, rescue, savings, a['cost_low']-b['cost_high']))
    gain,rescue,savings,cost=max(choices,default=(False,False,0.,0.))
    # No witness is a lower priority only. Large unavoidably weak corridors
    # should not outrank a site with a confirmed useful detour.
    return gain,rescue,a['weak_lower']>0,savings,cost,a['weak_lower']


def frozen(out):
    p=load(out/'protocol.json')
    assert p['commit']==commit() and p['script']==digest(SCRIPT) and p['rule']==RULE
    assert p['radio_driver']==digest(trial.CODE) and p['radio_module']==digest(Path(trial.radio.__file__))
    return p


def calibrate_summary(p):
    rows=[]
    for key,r in p['shadow'].items():
        k,i=r['id'].split(':')
        paths=p['routes'][k][i]
        ids=needs(paths)
        with np.load(checked(Path(r['source']),r['signal'])) as z:
            ss=reading(paths,ids,z['clean'][ids],z['uncertain'][ids])
        a=ss[0]
        assert abs(a['exposed']-r['base']['exposed'])<1e-7
        rows.append(dict(key=key,dense=r['metrics']['hit'],excluded=rank(ss) is None,
                         witness=bool(rank(ss) and rank(ss)[0]),scores=ss))
    return rows


def sim(out, phase):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from audit_objectnav_ap_receiver import make_scene
    from wifinav_batch2 import grouping
    from wifinav_radio_fast import initialize

    p=frozen(out)
    dest=out/phase
    dest.mkdir(exist_ok=True)
    grid,_=sources()
    device=os.environ['CUDA_VISIBLE_DEVICES']
    assert device and ',' not in device
    pin=digest(out/'protocol.json')
    if phase=='screen_sparse':
        c=load(out/'calibration/manifest.json')
        assert c['protocol']==pin and c['passed']
        cases=[(name,j,None) for name,j in sorted(p['jobs'].items())]
    else:
        cases=[(r['job']['floor'],dict(r['job'],rows=[r['id'].split(':')[1]]),r)
               for r in (p['shadow'][key] for key in p['calibration'])]
    initialize()
    reports=[]
    for name,j,ref in cases:
        k=j['floor']
        ids=np.unique(np.concatenate([needs(p['routes'][k][i]) for i in j['rows']]))
        proofpath=dest/(name+'.json')
        if proofpath.is_file():
            rec=load(proofpath)
            assert rec['protocol']==pin and rec['job']==j and rec['ids']==ids.tolist()
            checked(dest/(name+'.npz'),rec['array'])
            reports.append(rec)
            continue
        g,fid,_=trial.radio.inputs(dict(j,key=k,grid=grid[k]['grid'],n=grid[k]['n']),grid)
        xyz=np.load(checked(PILOT/'screen'/(k+'.npy'),j['rx']))
        start=monotonic(); proof=[]
        with TemporaryDirectory(dir=dest) as tmp, grouping('pair'):
            world,shape=make_scene(g,Path(tmp))
            with recover(proof):
                data,stats=trial.compute(world,g,fid,xyz[ids])
            del world,shape
        counts=validate(data,len(ids))
        require(all(tiny(x['real'],x['imag']) for x in proof),'radio repair evidence invalid')
        rec=dict(name=name,job=j,protocol=pin,gpu=device,ids=ids.tolist(),seconds=monotonic()-start,
                 counts=counts,stats=stats,repair=proof,array=archive(dest/(name+'.npz'),**data))
        if ref is not None:
            with np.load(checked(Path(ref['source']),ref['signal'])) as z:
                assert np.array_equal(z['xyz'],xyz)
                delta=float(abs(z['clean'][ids]-data['clean']).max())
                flips={str(t):int(np.count_nonzero((z['clean'][ids]<t)!=(data['clean']<t))) for t in (-75.,-67.)}
                uncertainty=int(np.count_nonzero(z['uncertain'][ids]!=data['uncertain']))
            rec.update(max_db=delta,flips=flips,uncertainty_changes=uncertainty)
        write(proofpath,rec)
        reports.append(rec)
        print(phase,name,len(ids),round(rec['seconds'],2),rec.get('max_db'),flush=True)
    m=dict(protocol=pin,fields=len(reports),points=sum(len(r['ids']) for r in reports),
        seconds=sum(r['seconds'] for r in reports),files={r['name']:digest(dest/(r['name']+'.json')) for r in reports})
    if phase=='calibration':
        shadow=calibrate_summary(p)
        write(dest/'shadow.json',shadow)
        m.update(max_db=max(r['max_db'] for r in reports),flips={t:sum(r['flips'][t] for r in reports) for t in ('-75.0','-67.0')},
            uncertainty_changes=sum(r['uncertainty_changes'] for r in reports),shadow=digest(dest/'shadow.json'),
            shadow_cases=len(shadow),shadow_excluded=sum(r['excluded'] for r in shadow),
            shadow_hit=sum(r['dense'] for r in shadow),shadow_hit_excluded=sum(r['dense'] and r['excluded'] for r in shadow),
            shadow_hit_witness=sum(r['dense'] and r['witness'] for r in shadow))
        m['passed']=m['max_db']<=NEAR_DB and not any(m['flips'].values()) and not m['uncertainty_changes'] and not m['shadow_hit_excluded']
    write(dest/'manifest.json',m)
    print(phase,'manifest',digest(dest/'manifest.json'),{k:v for k,v in m.items() if k!='files'},flush=True)


def replay(out):
    """Correct the probe statistic and re-rank frozen cells without new rays."""
    p=load(checked(REPLAY/'protocol.json',REPLAY_PROTOCOL))
    c=load(checked(REPLAY/'calibration/manifest.json',REPLAY_CAL))
    m=load(checked(REPLAY/'screen_sparse/manifest.json',REPLAY_SPARSE))
    assert c['passed'] and c['protocol']==m['protocol']==REPLAY_PROTOCOL
    assert set(m['files'])==set(p['jobs']) and p['radio_driver']==digest(trial.CODE)
    changed=0
    for floor in p['routes'].values():
        for paths in floor.values():
            base=np.asarray(paths[0]['parts'][0])
            for alt in paths[1:]:
                _,gap=offset(base,np.asarray(alt['parts'][0]))
                changed+=abs(alt['gap']-gap)>1e-7
                alt['gap']=gap
    out.mkdir(exist_ok=True)
    require(not (out/'protocol.json').exists(),'replay destination already frozen')
    p.update(commit=commit(),script=digest(SCRIPT),rule=RULE,
             replay=dict(protocol=REPLAY_PROTOCOL,calibration=REPLAY_CAL,sparse=REPLAY_SPARSE,changed_gaps=changed))
    write(out/'protocol.json',p)
    dense(out)


def dense(out):
    p=frozen(out)
    pin=digest(out/'protocol.json')
    replay=p.get('replay')
    if replay:
        dest=REPLAY/'screen_sparse'
        c=load(checked(REPLAY/'calibration/manifest.json',replay['calibration']))
        m=load(checked(dest/'manifest.json',replay['sparse']))
        radio_pin=replay['protocol']
    else:
        dest=out/'screen_sparse'
        c=load(out/'calibration/manifest.json')
        m=load(dest/'manifest.json')
        radio_pin=pin
    assert c['protocol']==m['protocol']==radio_pin and c['passed'] and set(m['files'])==set(p['jobs'])
    options=defaultdict(list)
    for name,j in p['jobs'].items():
        rec=load(checked(dest/(name+'.json'),m['files'][name]))
        assert rec['protocol']==radio_pin and rec['job']==j
        with np.load(checked(dest/(name+'.npz'),rec['array'])) as z:
            for i in j['rows']:
                scores=reading(p['routes'][j['floor']][i],np.asarray(rec['ids']),z['clean'],z['uncertain'])
                options[f"{j['floor']}:{i}"].append(dict(name=name,scores=scores,rank=rank(scores)))
    assert set(options)==set(p['targets'])
    chosen, jobs={},{}
    for key, opts in sorted(options.items()):
        eligible=[v for v in opts if v['rank'] is not None]
        chosen[key]=max(eligible,key=lambda v:(v['rank'],-p['jobs'][v['name']]['site']['rank']))['name'] if eligible else None
        if chosen[key]:
            name=chosen[key]
            j=jobs.setdefault(name,dict(p['jobs'][name],rows=[]))
            j['rows'].append(key.split(':')[1])
    n=out/'nominate'
    n.mkdir()
    write(n/'nominations.json',dict(protocol=pin,calibration=replay['calibration'] if replay else digest(out/'calibration/manifest.json'),
        sparse=digest(dest/'manifest.json'),choices=chosen,options=dict(options)))
    screen=out/'screen'
    screen.mkdir()
    for j in jobs.values():
        k=j['floor']; dst=screen/(k+'.npy')
        if not dst.exists():
            shutil.copyfile(checked(PILOT/'screen'/(k+'.npy'),j['rx']),dst)
    plan=load(PILOT/'screen/plan.json')
    plan.update(commit=commit(),nominations=digest(n/'nominations.json'),jobs=sorted(jobs.values(),key=lambda j:(j['n'],j['key'])))
    write(screen/'plan.json',plan)
    print('dense',digest(screen/'plan.json'),'pairs',sum(map(bool,chosen.values())),
          'screened',sum(map(len,options.values())),'excluded',sum(v['rank'] is None for opts in options.values() for v in opts),
          'witness',sum(any(v['name']==chosen[k] and v['rank'][0] for v in vs) for k,vs in options.items() if chosen[k]),flush=True)


def repair_conflict(out, table):
    """Freeze the top unused site for an already adjudicated AP collision."""
    p=load(checked(table/'protocol.json','7d0e04a9917a711b6ad056b5c9f1dafa4a80e30ff148f140abdaeb6f00256f12'))
    n=load(checked(table/'nominate/nominations.json','576be87bb0db1eb2613e06bb3693bf07d8e71a2419cdac9df79ac535c3393d6f'))
    review=table/'preview_early01'
    m=load(checked(review/'manifest.json','4b8c09ab73badecfcf428f9106a08732fe7709645165ef2dbc1dfd929a096de2'))
    a=load(checked(review/'summary.json',m['summary']))
    k,i='mL8ThkuaVTM.L1','27'; key=f'{k}:{i}'
    assigned={t['id']:t['selected'] for t in a['tasks']}
    paired={r['id']:r for r in a['paired']}
    owner=paired[k+':3']; other=paired[key]
    assert owner['radio_ap']==other['radio_ap']==5 and owner['radio']['hit'] and other['radio']['hit']
    assert assigned[k+':3']['site']==5 and not assigned[key]['hit']
    taken={r['site'] for t,r in assigned.items() if t.startswith(k+':') and r and r['hit']}
    prior=records()
    options=[x for x in n['options'][key] if x['rank'] is not None and
             p['jobs'][x['name']]['site']['rank'] not in taken and
             location(p['jobs'][x['name']]['site']['xyz']) not in prior[k,i]]
    choice=max(options,key=lambda x:(x['rank'],-p['jobs'][x['name']]['site']['rank']))
    j=dict(p['jobs'][choice['name']],rows=[i]); assert j['site']['rank']==4
    d=out/'nominate';d.mkdir(parents=True)
    nom=d/'nominations.json'
    write(nom,dict(commit=commit(),source=n['protocol'],preview=m['summary'],choices={key:j['key']},
        primary_occupied=5,reason='distinct mounting coordinates',model_revision=None))
    screen=out/'screen'; screen.mkdir()
    shutil.copyfile(checked(PILOT/'screen'/(k+'.npy'),j['rx']),screen/(k+'.npy'))
    plan=load(table/'screen/plan.json')
    plan.update(commit=commit(),nominations=digest(nom),jobs=[j])
    write(screen/'plan.json',plan)
    print('distinct AP plan',digest(screen/'plan.json'),j['key'],key,flush=True)


def export(out, *, append_to=None, preview=None):
    if append_to is None:
        p=(frozen(out) if preview is None else
           load(checked(out/'protocol.json','7d0e04a9917a711b6ad056b5c9f1dafa4a80e30ff148f140abdaeb6f00256f12')))
        base=out
    else:
        base=append_to
        p=load(checked(base/'protocol.json','7d0e04a9917a711b6ad056b5c9f1dafa4a80e30ff148f140abdaeb6f00256f12'))
    base_plan=load(base/'screen/plan.json')
    nominees=load(checked(base/'nominate/nominations.json',base_plan['nominations']))
    rows=records(); paired={}
    if preview is not None:
        assert append_to is None and preview.parent==out
        pin='9c13ce20e46314f5065dfa8ead4b09e6d789d5716c38b83a79583e6dabb1f9c5'
        plan=load(checked(out/'screen/plan.json',pin))
        assert plan['commit']==p['commit'] and plan['driver']==digest(trial.CODE)
        jobs={j['key']:j for j in plan['jobs']}
        check={}
        for path in sorted((out/'screen/solved').glob('*.json')):
            key=path.stem
            r=load(path)
            assert key in jobs and r['plan']==pin and r['job']==jobs[key]
            assert set(r['rows'])==set(jobs[key]['rows'])
            check[key]=r
        assert check
    elif append_to is None:
        check=trial.records(out,'screen')
    else:
        mp=load(out/'screen/manifest.json')
        jobs=load(checked(out/'screen/plan.json',mp['plan']))['jobs']
        (j,)=jobs
        assert set(mp['files'])=={j['key']} and j['key']=='mL8ThkuaVTM.L1.4' and j['rows']==['27']
        r=load(checked(out/'screen/solved'/(j['key']+'.json'),mp['files'][j['key']]))
        assert r['plan']==mp['plan'] and r['job']==j
        check={j['key']:r}
        m=load(base/'screen/manifest.json')
        earlier={j['key']:j for j in load(checked(base/'screen/plan.json',m['plan']))['jobs']}
        assert set(earlier)==set(m['files']) and not set(earlier)&set(check)
        for key,sha in m['files'].items():
            rec=load(checked(base/'screen/solved'/(key+'.json'),sha))
            assert rec['job']==earlier[key] and rec['plan']==m['plan']
            check[key]=rec
    local=load(PARENT/(STEM+'local02')/'review/summary.json')
    for r in local['paired']:
        paired[r['id']]=r
    for name,rec in check.items():
        j=rec['job']; k=j['floor']
        for i,row in rec['rows'].items():
            xyz=location(j['site']['xyz']); assert xyz not in rows[k,i]
            m=metrics(row)
            label=paired[f'{k}:{i}']
            tag='alternate' if append_to is not None and name not in earlier else 'radio'
            label.update({tag+'_ap':j['site']['rank'],tag:m})
            rows[k,i][xyz]=dict(row,site=j['site'],arm='geometry',metrics=m,signal=rec['signal'],source=rec['source'])
    floors=by_floor(rows)
    selected={k:assign(f) for k,f in floors.items()}
    summary=status(floors,selected)
    summary.update(stage='screen',step=.05,commit=commit(),manifest=pin if preview is not None else digest(out/'screen/manifest.json'),
                   prior_manifests=p['prior'],floors=len(floors),paired=list(paired.values()),
                   radio_pairs=sum(map(bool,nominees['choices'].values())),
                   radio_hits=sum(r.get('radio',{}).get('hit',False) for r in paired.values()),
                   radio_hit_material=sum(r.get('radio',{}).get('hit',False) and r['radio']['material'] for r in paired.values()))
    if preview is not None:
        summary.update(partial=True,radio_completed=sum(len(r['rows']) for r in check.values()),
            audited={k:digest(out/'screen/solved'/(k+'.json')) for k in check})
    if append_to is not None:
        summary.update(alternate_manifest=digest(out/'screen/manifest.json'),manifest=digest(base/'screen/manifest.json'),
            alternate_hits=sum(r.get('alternate',{}).get('hit',False) for r in paired.values()))
    items,maps,arms=[],{},defaultdict(list)
    for k,f in floors.items():
        layer,slots=[],{}
        for i,opts in f.items():
            choice=selected[k][i]
            arms['original'].append(opts[0])
            arms['random'].extend(r for r in opts if r['arm']=='random')
            if choice:
                arms['selected'].append(choice)
            options=[]
            for r in opts:
                sig=r['signal']
                if sig not in slots:
                    slots[sig]=len(layer)
                    layer.append(trial.map_layer(r['source'],sig,.05))
                options.append(dict({a:b for a,b in r.items() if a not in ('source','native')},map=slots[sig]))
            items.append(dict(id=f'{k}:{i}',floor=k,row=i,category=opts[0]['cat'],options=options,
                selected=next((j for j,r in enumerate(opts) if r is choice),None),
                selection_reason='retry_hit' if choice and choice['metrics']['hit'] else 'retry_fallback' if choice else 'unresolved'))
        maps[k]=dict(maps=layer)
    summary['counts']={k:dict(trial.counts(v),gap20=sum(r['metrics']['hit'] for r in v)) for k,v in arms.items()}
    review=preview or out/('combined' if append_to is not None else 'review'); review.mkdir()
    write(review/'summary.json',summary)
    write(review/'view.json',dict(summary=summary,tasks=items,floors=maps))
    write(review/'manifest.json',dict(summary=digest(review/'summary.json'),view=digest(review/'view.json')))
    print('review',digest(review/'manifest.json'),{k:v for k,v in summary.items() if k not in ('tasks','paired')},flush=True)


def main():
    actions=dict(prepare=prepare,calibration=lambda d:sim(d,'calibration'),
                 screen_sparse=lambda d:sim(d,'screen_sparse'),dense=dense,replay=replay,export=export)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=[*actions,'repair_conflict','combined','preview'])
    parser.add_argument('root',type=Path)
    parser.add_argument('--from-batch',type=Path)
    parser.add_argument('--preview-name')
    a=parser.parse_args()
    out=a.root.resolve()
    require(PARENT==out.parent and __debug__,'run within project diagnostics with assertions enabled')
    if a.action=='repair_conflict':
        require(a.from_batch is not None,'use the frozen pilot comparison')
        repair_conflict(out,a.from_batch.resolve())
    elif a.action=='combined':
        require(a.from_batch is not None,'combined review also requires the corrected screen')
        export(out,append_to=a.from_batch.resolve())
    elif a.action=='preview':
        require(bool(a.preview_name) and Path(a.preview_name).name==a.preview_name,'use a fresh preview name')
        export(out,preview=out/a.preview_name)
    else:
        actions[a.action](out)


if __name__=='__main__':
    main()
