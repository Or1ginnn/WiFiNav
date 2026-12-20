"""Prefill only already nominated 5 cm maps while the last floor is ranking."""
from pathlib import Path
import sys

import numpy as np

from wifinav_ap_100_queue import claim
from wifinav_ap_100_run import check_root, protocol, signals, start, proof, SELECTION, fill


def run(root,card):
    p = protocol(root)
    floors = list(SELECTION)
    assert floors[-1]=='bxsVRursffK.L2'
    jobs = [j for k in floors[:-1] for j in proof(root,k)['new']]
    assert len(jobs)==16 and card in (0,2)
    start()
    cache = signals(root,p)
    with (root/'dense.lock').open('a+b') as lock:
        # These indices are an exact prefix of the main dense job queue.
        # Leave the final three pending side candidates as headroom for release.
        indices = [8,10,0,2,4,6,12,14] if card==0 else [9,11,1,3,5,7,13,15]
        for i in indices:
            if (root/'screen'/(floors[-1]+'.rank.json')).exists():
                break
            if cache.conn.execute("select 1 from blocks where name=? and json_extract(receipt,'$.stage')='side'",
                                  (floors[-1]+'.90',)).fetchone():
                break
            with claim(lock,i) as acquired:
                if not acquired:
                    continue
                key = jobs[i]
                print('prefill',i,key,flush=True)
                fill(cache,{key:np.arange(p['jobs'][key]['n'])},'dense')
    cache.conn.close()


if __name__=='__main__':
    root = Path(sys.argv[1]).resolve()
    check_root(root)
    run(root,int(sys.argv[2]))
