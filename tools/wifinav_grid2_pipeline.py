"""Resume run01 unchanged, with a mandatory route audit before any Train work."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import time
import traceback

import numpy as np

import wifinav_grid2 as radio
import wifinav_nav2 as nav
from wifinav_grid2 import (PARENT, ROOT, INDEX, checked, digest, load, require, write)
from wifinav_continuous_audit import summarize

RUN = PARENT/'run01'
PIN = 'afafa01bd64b72589460a19223ba2312777882fa4ebcd1f6fac9634bf57c0f7e'
VAL_GRID = '1287f33bd41d08529c8e2ecedeb1ab6b7667ed0791bef17730db34794db6a958'
WORKERS = 8


def state(split, stage, **info):
    write(RUN/'status.json',dict(split=split,stage=stage,pid=os.getpid(),
                                 time=time.time(),config=PIN,**info))
    print(time.ctime(),split,stage,info,flush=True)


def check_environment():
    config = load(checked(RUN/'config.json',PIN))
    checked(INDEX,config['index'])
    checked(Path(radio.__file__),config['script'])
    paths = ['scripts','src',str(INDEX.relative_to(ROOT))]
    require(not subprocess.check_output(['git','status','--porcelain','--',*paths,'tools']),
            'dirty production files')
    subprocess.run(['git','diff','--quiet',config['commit'],'HEAD','--',*paths],check=True)
    return config


def pinned(path, data):
    if not path.exists():
        write(path,data)
    require(load(path)==data,'changed '+str(path))
    return digest(path)


def verify_blocks(out, floors, pin):
    # Verify previous attempts before allowing the worker to skip a checkpoint.
    found = {}
    for path in sorted((out/'blocks').glob('*.json')):
        m = load(path)
        stem = m['key']
        a,b = m['start'],m['stop']
        require((a,b) in radio.ranges(floors[stem]['n']) and m['grid']==pin and
                str(path)==str(radio.block_path(out,stem,a))+'.json',str(path))
        with np.load(checked(path.with_suffix('.npz'),m['sha'])) as z:
            counts = radio.validate(dict(z),b-a)
        require(all(m[k]==v for k,v in counts.items()),str(path))
        found[path.name] = digest(path)
    return found


def radio_phase(split, cfg):
    out = RUN/split
    out.mkdir(exist_ok=True)
    require(not (out/'STOP').exists(),'paused')
    state(split,'grids')
    require(shutil.disk_usage(out).free>50*1024**3,'low storage')
    floors = radio.grid(out,cfg['sources'][split])
    pin = digest(out/'grid.json')
    if split=='val':
        require(pin==VAL_GRID,'wrong validation grid')
    manifest = out/'manifest.json'
    if not manifest.exists():
        found = verify_blocks(out,floors,pin)
        print('verified existing blocks',len(found),flush=True)
        expected = sum(1 for r in floors.values() for _ in radio.ranges(r['n']))
        if len(found)<expected:
            require(radio.inspect_cards([0,1,2])==cfg['devices'],'GPU assignment changed')
            attempt = out/time.strftime('attempt_%Y%m%d_%H%M%S')
            attempt.mkdir()
            state(split,'solving',attempt=attempt.name)
            radio.supervise(out,cfg['devices'],pin,attempt)
        require(not (out/'STOP').exists(),'paused')
        check_environment()
        state(split,'certifying')
        files = {k:radio.certify(out,k,r,pin) for k,r in floors.items()}
        checked(out/'grid.json',pin)
        write(manifest,dict(config=PIN,grid=pin,files=files))
    data = load(manifest)
    require(data['config']==PIN and data['grid']==pin and set(data['files'])==set(floors),'radio')
    for k,r in floors.items():
        entry = data['files'][k]
        checked(out/'fields'/(k+'.npz'),entry['sha'])
        require(entry['counts']['n']==r['n'] and entry['tasks']==len(r['rows'])
                and all(entry[x]==r[x] for x in ('ap','partition','exclusion')),k)
    return floors,data


def spatial_pins():
    import wifinav_spatial
    import wifinav_recovery
    import wifinav_reference_guard
    import wifinav_chords
    return {m.__name__:digest(Path(m.__file__)) for m in
            (wifinav_spatial,wifinav_reference_guard,wifinav_chords,wifinav_recovery,nav)}


def audit_saved_rows(field, path, raw, rows):
    """Independent spatial acceptance is mandatory even for previously saved solutions."""
    from wifinav_reference_guard import verify
    with np.load(path) as data:
        uncertain=data['uncertain']
    require(uncertain.dtype==bool and uncertain.shape==field.db.shape,'uncertainty mask')
    for t in rows:
        nav.verify_row(field,raw[t['row']],t)
        t['spatial']=verify(field,uncertain,t)
        for attr in ('path','route','extra','blocked','rejected'):
            del t[attr]


def review(split, floors, reports):
    require(set(reports)==set(floors),'incomplete floors')
    partitions = Counter()
    exclusions = {}
    records = []
    unique = set()
    for k,rec in floors.items():
        doc = reports[k]
        rows = doc['rows']
        require(doc['stem']==k and all(doc[t]==rec[t] for t in ('ap','partition','exclusion')),k)
        require([t['row'] for t in rows]==rec['rows'],k+' source mismatch')
        partitions[rec['partition']] += len(rows)
        if rec['exclusion']:
            exclusions[k] = len(rows)
        for item in rows:
            unique.add((k.split('.')[0],item['row']))
            a,b,c = item['peaks']
            require(np.isfinite([a,b,c,item['new']['length']]).all()
                    and item['new']['no_path']==0 and item['new']['length']>0,k)
            require((item['lo'] is None)==(c<=nav.LIMIT+nav.EPS),k+' fallback')
            for name,peak in [('geo',a),('old',b)]:
                if peak<=nav.LIMIT+nav.EPS:
                    require(c<=nav.LIMIT+nav.EPS and item['new']['length']<=item[name]['length']+1e-7,
                            k+' dominated path')
            records.append(item)
    scenes,layers,total = radio.EXPECTED[split]
    require((len({s for s,_ in unique}),len(floors),len(unique))==(scenes,layers,total)
            and len(records)==total,'task census')
    require(partitions==({'val':1000} if split=='val' else
                         {'train':7500,'calibration':1000,'held':1500}),'partition')
    require(exclusions==({} if split=='val' else {'xAHnY3QzFUN.L1':68}),'exclusions')
    require(all(t.get('spatial',{}).get('verdict') in ('pass','fail') for t in records),
            'missing spatial recovery audit')
    require(all(t.get('metric')==nav.METRIC for t in records),'obsolete route solver')
    report = summarize(records)
    report['metric']=nav.METRIC
    report['spatial_pins']=spatial_pins()
    report['spatial_over']=sum(t['spatial']['verdict']=='fail' for t in records)
    report.update(tasks=total,partitions=dict(partitions),excluded=exclusions,
                  guarded_over=[sum(t['peaks'][i]>nav.LIMIT+nav.EPS for t in records) for i in range(3)])
    return report


def run_routes(split, floors, data, protocol):
    out = RUN/split
    dest = out/'navigation'
    dest.mkdir(exist_ok=True)
    state(split,'routes')
    ctx = dict(protocol=protocol,radio=digest(out/'manifest.json'),grid=data['grid'])
    jobs = [(split,k,r,out,data['files'][k]['sha'],dest,ctx) for k,r in
            sorted(floors.items(),key=lambda pair:-pair[1]['n'])]
    with ProcessPoolExecutor(WORKERS) as pool:
        pending = [pool.submit(nav.job,j) for j in jobs]
        try:
            results = dict(f.result() for f in as_completed(pending))
        except BaseException:
            for future in pending:
                future.cancel()
            raise
    state(split,'auditing')
    # Re-read all files and score each saved route against the actual field again.
    from wifinav_v2_routes import Field
    reports = {}
    for k,r in floors.items():
        doc = load(checked(dest/(k+'.json'),results[k]))
        checked(dest/(k+'.npz'),doc['graph'])
        require(doc['context']==ctx,k)
        g = load(checked(ROOT/r['geometry'],r['sha']))
        raw = {t['source_row']:t for t in g['tasks'] if t['floor']==k.split('.')[1]}
        field = Field(out/'fields'/(k+'.npz'),dict(sha256=data['files'][k]['sha']))
        audit_saved_rows(field,out/'fields'/(k+'.npz'),raw,doc['rows'])
        reports[k] = doc
    report = review(split,floors,reports)
    report['signal'] = {x:sum(d['counts'][x] for d in data['files'].values())
                        for x in ('n','hard','extra','spread3','uncertain','through')}
    summary = pinned(dest/'summary.json',report)
    require(not report['sensitive'],'uncertainty changes a route pass/fail, review required')
    require(not (out/'STOP').exists(),'paused')
    checked(out/'manifest.json',ctx['radio'])
    checked(out/'grid.json',ctx['grid'])
    checked(RUN/'pipeline.json',protocol)
    check_environment()
    cert = dict(split=split,context=ctx,summary=summary,files=results,tasks=report['tasks'])
    return pinned(dest/'manifest.json',cert)


def release(split,protocol,sha):
    root = RUN/split/'navigation'
    doc = load(checked(root/'manifest.json',sha))
    ctx = doc['context']
    checked(root.parent/'manifest.json',ctx['radio'])
    checked(root.parent/'grid.json',ctx['grid'])
    report = load(checked(root/'summary.json',doc['summary']))
    require(doc['split']==split and ctx['protocol']==protocol and report['sensitive']==0 and
            report.get('spatial_pins')==spatial_pins() and
            report.get('spatial_over')==report['guarded_over'][2] and
            doc['tasks']==report['tasks']==radio.EXPECTED[split][2] and
            len(doc['files'])==radio.EXPECTED[split][1],'incomplete approval')
    state(split,'certified',navigation=sha)


def stages(solve, approve):
    results = {}
    for split in ('val','train'):
        sha = solve(split)
        approve(split,sha)
        results[split] = sha
    return results


def pipeline():
    require(__debug__ and Path.cwd()==ROOT,'run from project root with assertions')
    cfg = check_environment()
    require({k:radio.inventory(k) for k in radio.ORDER}==cfg['sources'],'source drift')
    path = RUN/'pipeline.json'
    ver = load(path)['commit'] if path.exists() else radio.commit()
    protocol = pinned(path,dict(commit=ver,config=PIN,nav=digest(Path(nav.__file__)),
        driver=digest(Path(__file__)),spatial=spatial_pins(),radio_m=radio.STEP,grid_m=radio.STEP,threshold=-75,
        recovery_m=nav.RECOVERY,limit_m=nav.LIMIT,precision_m=nav.PRECISION,
        visibility_passes=nav.PASSES,workers=WORKERS,model=None))
    def solve(split):
        check_environment()
        floors,data = radio_phase(split,cfg)
        return run_routes(split,floors,data,protocol)
    manifests = stages(solve,lambda split,sha:release(split,protocol,sha))
    state('both','complete',manifests=manifests)


if __name__=='__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    with (RUN/'run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            pipeline()
        except BaseException:
            log = RUN/f'failure_pipeline_{os.getpid()}.log'
            log.write_text(traceback.format_exc())
            prev = load(RUN/'status.json')
            state(prev['split'],'halted',failure=log.name,previous=prev['stage'])
            raise
