"""Lossless storage of completed AP diagnostic blocks. Leaves reviews and solved fields in place."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile


def pin(raw):
    return hashlib.sha256(raw).hexdigest()


def metadata(d):
    assert d.parent.name=='wifinav_task_ap_20261220_expand02'
    assert d.parent.parent.name=='diagnostics' and re.fullmatch(r'recheck(05|08|11|12)|shared52|pick[12]_\d\d',d.name)
    assert d.resolve()==d.absolute() and (d/'verified.json').is_file()
    review=json.loads((d/'verified.json').read_bytes())
    manifest=(d/'review/manifest.json').read_bytes()
    assert pin(manifest)==review['review']
    summary=(d/'review/summary.json').read_bytes()
    assert pin(summary)==json.loads(manifest)['summary']
    f=d/'final'
    solved=(f/'manifest.json').read_bytes()
    assert pin(solved)==json.loads(summary)['manifest']
    m=json.loads(solved)
    assert m['stage']=='final' and pin((f/'plan.json').read_bytes())==m['plan']
    job,=[j for j in json.loads((f/'plan.json').read_bytes())['jobs'] if j['site']['rank']!=j['prior']['rank']]
    k=job['key']
    assert re.fullmatch(r'[A-Za-z0-9]+\.L\d+\.\d+',k)
    record=(f/'solved'/(k+'.json')).read_bytes()
    assert pin(record)==m['files'][k]
    r=json.loads(record)
    assert r['job']==job and r['plan']==m['plan']
    assert pin((f/'solved'/(k+'.npz')).read_bytes())==r['signal']
    blocks=r['blocks']
    assert all(i.isdecimal() for i in blocks) and len(blocks)==1+(job['n']+1023)//1024
    return f,k,blocks


def compact(d,action):
    f,k,blocks=metadata(d)
    file=f/'blocks.zip'
    names={f'{k}/{i}/{name}' for i in blocks for name in ('done.json','rx.npz')}
    if action=='pack' and not file.exists():
        with zipfile.ZipFile(file,'x',zipfile.ZIP_STORED) as out:
            for name in sorted(names):
                src=f/name
                assert src.resolve()==src.absolute() and src.is_file() and src.stat().st_nlink==1
                out.write(src,name)
    with zipfile.ZipFile(file,'r') as z:
        assert len(z.namelist())==len(names) and set(z.namelist())==names
        assert z.testzip() is None
        for start,h in blocks.items():
            receipt=z.read(f'{k}/{start}/done.json')
            assert pin(receipt)==h and pin(z.read(f'{k}/{start}/rx.npz'))==json.loads(receipt)['sha']
        for name in names:
            src=f/name
            assert src.resolve()==src.absolute() and not src.is_symlink()
            if src.exists():
                assert src.is_file() and src.read_bytes()==z.read(name)
        if action=='restore':
            for name in sorted(names):
                src=f/name
                if not src.exists():
                    src.parent.mkdir(exist_ok=True,parents=True)
                    with src.open('xb') as output:
                        output.write(z.read(name))
        elif action=='pack':
            # Only discard byte-identical loose copies from this run after a full read-back.
            for name in names:
                src=f/name
                if src.exists():
                    assert src.stat().st_nlink==1 and src.read_bytes()==z.read(name)
                    src.unlink()
            for sub in [*(f/k/start for start in blocks),f/k]:
                if sub.is_dir() and not any(sub.iterdir()):
                    sub.rmdir()
    print(action,d.name,len(blocks),pin(file.read_bytes()),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=['check','pack','restore'])
    cli.add_argument('cases',nargs='+',type=Path)
    a=cli.parse_args()
    if not __debug__:
        raise RuntimeError('checks must be enabled')
    for case in a.cases:
        compact(case,a.action)
