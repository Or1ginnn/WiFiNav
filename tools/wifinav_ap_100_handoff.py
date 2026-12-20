"""One-time, PID-bound checkpoint handoff for the 100-task run. Never discover new targets."""
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

D = Path('runtime/diagnostics/wifinav_task_ap_20261220_holdout01').resolve()
S = D.parent/'wifinav_ap_floor100_20261220_run01'
TARGETS = {0:(3900729,3900701,'mv2HUxq3B53.L1'),2:(3759473,3759446,'Dd4bFSTQ8gi.L1')}
PIN = 'a10c3cf631ee26857478856015ee5111c25a1db7d368e7c417b5fc315f780c0f'


def check(card):
    pid,parent,k = TARGETS[card]
    path = Path('/proc')/str(pid)
    assert path.stat().st_uid==os.getuid()
    args = (path/'cmdline').read_bytes().decode().rstrip('\x00').split('\x00')
    assert args==['runtime/envs/sionna_rt_2_2_0_py311/bin/python','-P','-u','-B',
                  str(D/'code/wifinav_ap_holdout.py'),str(D),'render','screen',k],args
    assert f'PPid:\t{parent}\n' in (path/'status').read_text()
    assert not (D/'screen'/(k+'.ready.json')).exists()
    assert hashlib.sha256((D/'screen/pool.json').read_bytes()).hexdigest()==PIN
    ids = subprocess.check_output(['nvidia-smi','-i',str(card),'--query-compute-apps=pid',
                                   '--format=csv,noheader'],text=True).split()
    assert ids==[str(pid)]
    assert not (S/f'boundary{card}.json').exists()
    return (path/'stat').read_text().split()[21]


def handoff(card):
    pid,_,k = TARGETS[card]
    stamp = check(card)
    c = sqlite3.connect('file:'+str(D/'screen/blocks.sqlite')+'?mode=ro',uri=True,timeout=90)
    start = c.execute('select max(rowid) from blocks').fetchone()[0]
    print('wait for',card,k,'after',start,flush=True)
    while True:
        if not Path('/proc',str(pid)).exists():
            print('original worker already exited',pid,flush=True)
            return
        v = c.execute('select rowid,name,receipt,sha,data,pool from blocks where rowid>? and name like ? order by rowid desc limit 1',(start,k+'.%')).fetchone()
        if v:
            i,key,m,sha,blob,pin = v
            meta = json.loads(m)
            assert pin==PIN and hashlib.sha256(blob).hexdigest()==sha and meta['stage']=='screen'
            assert meta['points']==meta['counts']['n'] and meta['points']>0
            assert check(card)==stamp
            with (S/f'boundary{card}.json').open('x') as fp:
                json.dump(dict(pid=pid,rowid=i,key=key,meta=meta,pin=pin,sha=sha),fp)
                fp.flush()
                os.fsync(fp.fileno())
            c.close()
            os.kill(pid,signal.SIGINT)
            print('checked saved',card,i,key,sha,flush=True)
            while Path('/proc',str(pid)).exists():
                time.sleep(1)
            return
        time.sleep(.4)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    if sys.argv[1]=='check':
        for card in TARGETS:
            print('checked',card,check(card))
    elif sys.argv[1]=='handoff':
        handoff(int(sys.argv[2]))
    else:
        raise ValueError('unsupported action')
