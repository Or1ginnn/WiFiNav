"""Supplement failed blocks and share unclaimed work, preserving all old receipts."""
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from wifinav_link_radio import (collect, digest, load, checked, write, commit, SRC, read,
    inputs, compute, validate, archive, ranges, grouping)
from wifinav_link import RADIO


def run(root, retry):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_through import recover, tiny
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    cfg = load(checked(root/'plan.json', RADIO))
    checked(Path(__file__).with_name('wifinav_link_radio.py'), cfg['code'])
    gpu = os.environ['CUDA_VISIBLE_DEVICES']
    extra = root.parent/f'patch-{time.time_ns()}'
    extra.mkdir()
    write(extra/'plan.json',dict(parent=RADIO, code=digest(Path(__file__)), commit=commit(),
          failed=retry, gpu=gpu, precision='through-only-fp64-validity'))
    pin = digest(extra/'plan.json')
    print(extra,pin,flush=True)
    initialize()
    for j, entry in enumerate(cfg['jobs']):
        if entry['reuse']:
            continue
        items = []
        for a,b in ranges(entry['n']):
            sub = root/f'{j}_{a}'
            if not sub.exists() or (sub.name in retry and not (sub/'done.json').exists()):
                items.append((a,b,sub))
        if not items:
            continue
        job = entry['job']
        _,g,fid,_ = inputs(job['key'])
        _,z = read(SRC,job['key'])
        g['floors'][fid]['candidates']=[job['site']]
        with TemporaryDirectory(dir=extra) as tmp, grouping('pair'):
            world, structure = make_scene(g,Path(tmp))
            for a,b,sub in items:
                if sub.name in retry:
                    if (sub/'done.json').exists():
                        continue
                    assert sub.is_dir() and not list(sub.iterdir())
                else:
                    try:
                        sub.mkdir()
                    except FileExistsError:
                        continue
                t=time.monotonic()
                dest=extra/sub.name
                dest.mkdir()
                evidence=[]
                try:
                    with recover(evidence):
                        arrays,stats=compute(world,g,fid,z['xyz'][a:b])
                except ValueError as exc:
                    write(dest/'failure.json',dict(error=str(exc),pin=pin))
                    print('FAIL',j,a,exc,flush=True)
                    continue
                counts=validate(arrays,b-a)
                assert all(tiny(v['real'],v['imag']) for v in evidence)
                sha=archive(sub/'rx.npz',**arrays)
                write(dest/'proof.json',dict(pin=pin,sha=sha,records=evidence))
                write(sub/'done.json',dict(plan=RADIO,job=job,start=a,end=b,sha=sha,
                      gpu=gpu,counts=counts,stats=stats,seconds=time.monotonic()-t,
                      supplement=extra.name, proof=digest(dest/'proof.json')))
                print(j,a,b,len(evidence),counts['uncertain'],flush=True)
            del world, structure


def verify(root):
    from wifinav_through import tiny
    cfg = load(checked(root/'plan.json', RADIO))
    stats = dict(original=0,supplement=0,recovered=0,plans={})
    for j, entry in enumerate(cfg['jobs']):
        if entry['reuse']:
            continue
        for a,b in ranges(entry['n']):
            sub = root/f'{j}_{a}'
            meta = load(sub/'done.json')
            assert meta['plan']==RADIO and meta['job']==entry['job']
            if 'supplement' not in meta:
                stats['original']+=1
                continue
            stats['supplement']+=1
            extra=root.parent/meta['supplement']
            proof=load(checked(extra/sub.name/'proof.json',meta['proof']))
            plan=load(checked(extra/'plan.json',proof['pin']))
            assert plan['parent']==RADIO and proof['sha']==digest(sub/'rx.npz')==meta['sha']
            assert plan['code']==digest(Path(__file__))
            assert all(tiny(r['real'],r['imag']) for r in proof['records'])
            stats['recovered']+=len(proof['records'])
            stats['plans'][extra.name]=proof['pin']
    print(stats)


if __name__=='__main__':
    if sys.argv[1]=='verify':
        verify(Path(sys.argv[2]))
    else:
        run(Path(sys.argv[2]),sys.argv[3:])
