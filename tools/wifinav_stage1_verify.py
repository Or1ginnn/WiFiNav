"""Audit each channel separately. No delivery, connection or navigation decision."""
import argparse
import fcntl
from collections import Counter
import json
from pathlib import Path
import time

import numpy as np

from wifinav_stage1_batch import (ASSETS, QUALITY, SUPPORT, SEED, RAYS, audit, digest,
                                   load_x, manifest, read, received, write_json)
from wifinav_stage1_diagnose import RADIO, C, replay


def reconstruct(x, z, d):
    """Use absolute frequencies, an independent array convention and the stored path sums."""
    n,m=x['trend'].shape
    for key in ('task','grid','grid_delta','s','tx','rx','edge_start','edge_end','sites','step',
                'slots','field_sha','center_hz','powers','grid_valid','support_valid'):
        if not np.array_equal(x[key],d[key]):
            raise ValueError('coordinate or AP mismatch: '+key)
    if (not np.array_equal(x['valid'],d['geometry_valid']) or
            not np.array_equal(d['trend'][x['valid']],x['trend'][x['valid']]) or
            not np.isnan(d['trend'][~x['valid']]).all() or
            z['source']!=d['source'] or z['quality']!=QUALITY or z['support_sha']!=SUPPORT or
            z['carrier']!=RADIO['center_hz'] or z['rotate'] or z['seed']!=SEED or z['rays']!=RAYS or
            json.loads(str(d['profile']))!=RADIO):
        raise ValueError('geometry, trace or waveform mismatch')
    ptr,taps=z['offsets'],z['taps']
    count=np.diff(ptr)
    if (ptr.shape!=(n*m+1,) or ptr[0] or ptr[-1]!=len(taps) or (count<0).any()
            or not np.array_equal(count,d['paths'].T.ravel())
            or not np.isfinite(taps).all() or not np.array_equal(z['through'],d['through'].T.ravel())):
        raise ValueError('invalid trace')
    ids=np.repeat(np.arange(n*m),count)
    lengths=np.linalg.norm(x['tx'][:,None]-x['rx'],axis=-1).ravel()
    excess=taps[:,2]*C-lengths[ids]
    if (excess < -.001).any():
        raise ValueError('ray shorter than endpoint distance by more than 1 mm')
    energy=np.bincount(ids,weights=(taps[:,:2]**2).sum(axis=1),minlength=n*m)
    valid=count>0
    np.testing.assert_allclose(energy[valid],d['tap_energy'].T.ravel()[valid],rtol=1e-10,atol=0)
    axis=-(x['edge_end']-x['edge_start'])[:,[2,0]]
    axis/=np.linalg.norm(axis,axis=1)[:,None]
    np.testing.assert_allclose(axis,np.column_stack([np.cos(d['baseline_yaw']),np.sin(d['baseline_yaw'])]),
                               atol=1e-12,rtol=0)
    h=replay(taps,ptr,np.tile(axis,(m,1)),0.)[valid]
    target=10**((x['trend']-x['powers']).T.ravel()[valid]/10)
    ref=h*np.sqrt(target/energy[valid])[:,None,None]
    errors={}
    for key,model in [('csi',ref),('raw_csi',h)]:
        stored=d[key].transpose(1,0,2,3,4).reshape(n*m,2,-1)[valid]
        delta=np.linalg.norm(stored-model,axis=(1,2))/np.linalg.norm(model,axis=(1,2))
        if not np.all(delta<1e-6):
            raise ValueError('complex reconstruction mismatch')
        errors[key+'_max_rel_l2']=float(np.max(delta,initial=0))
    delta=received(d['csi'],d['powers'])-d['aligned_dbm']
    errors['max_db_roundtrip']=float(np.max(abs(delta[d['valid']]),initial=0))
    return errors


def inventory(root, m):
    rows=[]
    pending=[]
    for t in m['tasks']:
        key=Path(t['file']).stem
        f=root/'checks'/(key+'.json')
        if not f.is_file():
            pending.append(t['task'])
            continue
        c=json.loads(f.read_bytes())
        a=c['counts']
        if (c['task']!=t['task'] or c['source']!=t['sha256'] or a['links']!=t['links']
                or a['geometry_excluded']+a['usable']+a['unresolved']!=t['links']):
            raise ValueError('checkpoint mismatch: '+key)
        rows.append((t,key,c))
    return rows,pending


def verify(root, final=False, replay_done=False):
    m=manifest(root)
    # The original controller writes worker-end before --final. Any auxiliary
    # process holds this lock until its last atomic checkpoint has been written.
    if final:
        with (root/'auxiliary.lock').open('a') as gate:
            fcntl.flock(gate,fcntl.LOCK_EX)
            rows,pending=inventory(root,m)
    else:
        rows,pending=inventory(root,m)
    counts=Counter()
    maxima=Counter()
    errors=[]
    verified=[]
    differences={'raw_dbm':[],'aligned_dbm':[]}
    groups=Counter()
    floors=set()
    start=time.monotonic()
    for t,k,c in rows:
        counts.update(c['counts'])
        floors.add(t['floor'])
        groups['+'.join(map(str,sorted(t['powers'])))]+=1
    if final or replay_done:
        fields={}
        # Rows are grouped by floor. Hold only the most recent field in RAM.
        for i,(t,k,c) in enumerate(rows):
            try:
                floor=t['floor']
                field=m['floors'][floor]
                if floor not in fields:
                    dest=root/'assets'/field['file']
                    if digest(dest)!=field['sha256']:
                        raise ValueError('field hash')
                    fields={floor:read(dest)}
                f=fields[floor]
                x=load_x(root,t)
                if (str(x['field_sha'])!=field['sha256']
                        or not np.array_equal(f['sites'][x['slots']],x['sites'])
                        or not np.array_equal(f['tx'][x['slots']],x['tx'])
                        or not np.array_equal(f['valid'][x['grid']],x['grid_valid'])
                        or not np.array_equal(f['gains'][x['slots']][:,x['grid']].T+x['powers'],x['trend'])):
                    raise ValueError('AP, mask or independent field replay')
                np.testing.assert_allclose(np.linalg.norm((x['rx']-f['xyz'][x['grid']])[:,::2],axis=1),
                                           x['grid_delta'],rtol=0,atol=1e-10)
                files=[root/sub/(k+'.npz') for sub in ('taps','packets')]
                if any(digest(path)!=c[path.parent.name] for path in files):
                    raise ValueError('trace or packet hash')
                z,d=map(read,files)
                if audit(d,t)!=c['counts']:
                    raise ValueError('link counts changed')
                e=reconstruct(x,z,d)
                for metric,value in e.items():
                    maxima[metric]=max(maxima[metric],value)
                for key in differences:
                    differences[key].append(np.abs(d[key]-d['trend'])[d['valid']])
                verified.append(c)
            except Exception as exc:
                errors.append(dict(task=t['task'],error=str(exc)[:400]))
                print('failed',t['task'],str(exc)[:300],flush=True)
            if (i+1)%50==0:
                print('checked',i+1,'of',len(rows),flush=True)
    done=(len(rows)==len(verified)==944 and not pending and not errors and counts['links']==509615
          and counts['geometry_excluded']==470 and counts['usable']==509145)
    result=dict(tasks=len(rows),pending=len(pending),all_tasks=len(m['tasks']),floors=len(floors),
                scenes=len({f.split('.')[0] for f in floors}),by_power=groups,counts=counts,errors=errors,
                verified=len(verified),complete=done,manifest_sha=ASSETS,support_sha=SUPPORT,
                max_errors=maxima,check_seconds=round(time.monotonic()-start,3))
    if verified:
        result['trend_mae_db']={k:float(np.mean(np.concatenate(v))) for k,v in differences.items()
                               if sum(map(len,v))}
    print(json.dumps(result,allow_nan=False),flush=True)
    if final or replay_done:
        dst=root/('final.json' if final else 'snapshot.json')
        write_json(dst,dict(summary=result,remaining=pending,rows=verified))
    if errors or (final and not done):
        raise SystemExit(1)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--final',action='store_true',help='require all 944 tasks and all eligible links')
    parser.add_argument('--replay-done',action='store_true',help='verify a snapshot, allow pending tasks')
    verify(**vars(parser.parse_args()))
