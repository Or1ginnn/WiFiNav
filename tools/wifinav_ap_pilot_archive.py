"""Archive only completed 20261219 pilot01 block copies, with independent restore."""
from pathlib import Path
from hashlib import sha256
import json,os,re,sys,zipfile

P = Path('runtime/diagnostics/wifinav_task_ap_20261219_pilot01').absolute()
PINS = {'screen':('56bef724055af728b1dcdd1b2edf2c4659a85ffc91ebbae104349881a480c786',357),
        'final':('aead01f4e3be9526ad03ffaa337b2aed9dafad917b1152b0bd79d9f5d650cb4f',645)}

def verify(raw,pin):
    assert sha256(raw).hexdigest()==pin
    return json.loads(raw)


def archive(stage,action):
    path = P/stage
    assert path.resolve()==path
    pin,count = PINS[stage]
    m = verify((path/'manifest.json').read_bytes(),pin)
    jobs = verify((path/'plan.json').read_bytes(),m['plan'])['jobs']
    entries = {}
    for j in jobs:
        key = j['key']
        assert re.fullmatch(r'[A-Za-z0-9]+\.L\d+\.\d+',key)
        r = verify((path/'solved'/(key+'.json')).read_bytes(),m['files'][key])
        assert r['job']==j and r['plan']==m['plan']
        if r['reused']:
            assert not r['blocks']
            continue
        assert sha256((path/'solved'/(key+'.npz')).read_bytes()).hexdigest()==r['signal']
        for i,h in r['blocks'].items():
            assert i.isdecimal()
            entries[key+'/'+i] = h
    assert len(entries)==count
    names = {k+'/'+s for k in entries for s in ['done.json','rx.npz']}
    dest = path/'blocks.zip'
    assert dest.resolve()==dest
    if action=='pack' and not dest.exists():
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_STORED) as out:
            for name in sorted(names):
                src = path/name
                assert src.resolve()==src and src.is_file() and src.stat().st_nlink==1
                out.write(src,name)
        with dest.open('rb') as fp:
            os.fsync(fp.fileno())
    with zipfile.ZipFile(dest) as z:
        assert sorted(z.namelist())==sorted(names) and z.testzip() is None
        for k,h in entries.items():
            a=verify(z.read(k+'/done.json'),h)
            assert sha256(z.read(k+'/rx.npz')).hexdigest()==a['sha']
        for name in names:
            src=path/name
            assert src.resolve()==src
            if src.exists():
                assert src.is_file() and src.stat().st_nlink==1 and src.read_bytes()==z.read(name)
            elif action=='restore':
                src.parent.mkdir(parents=True,exist_ok=True)
                with src.open('xb') as f:
                    f.write(z.read(name))
                assert src.read_bytes()==z.read(name)
        if action=='pack':
            for name in sorted(names):
                src=path/name
                if src.exists():
                    assert src.resolve()==src and src.stat().st_nlink==1 and src.read_bytes()==z.read(name)
                    src.unlink()
            for p in sorted({(path/name).parent for name in names}):
                if p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
    print(stage,action,count,len(names),sha256(dest.read_bytes()).hexdigest(),flush=True)


if __name__=='__main__':
    assert __debug__ and sys.argv[1] in ('pack','check','restore')
    for stage in PINS:
        archive(stage,sys.argv[1])
