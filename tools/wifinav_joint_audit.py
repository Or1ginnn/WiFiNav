"""Recheck saved complex observations and route decisions. This is an internal audit."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_joint import bounds, received, serving_id


def stats(v):
    x = np.abs(np.asarray(v,dtype=float))
    x = x[np.isfinite(x)]
    if not x.size:
        return dict(n=0)
    return dict(n=len(x),mae=float(x.mean()),median=float(np.median(x)),p95=float(np.percentile(x,95)),
                maximum=float(x.max()),gt3=int((x>3).sum()),gt10=int((x>10).sum()),gt20=int((x>20).sum()))


def cross(h):
    h=h.astype(np.complex128)
    return np.sum(h[:,:,1,0]*np.conj(h[:,:,0,0]),axis=-1)


def phase_delta(a,b):
    x = cross(a)
    y = cross(b)
    return np.where((abs(x)>0)&(abs(y)>0),np.angle(x*np.conj(y),deg=True),np.nan)


def read(folder, f, meta, rotate):
    with np.load(folder/f) as z:
        x=dict(z)
    n,m=x['trend'].shape
    if (x['csi'].shape!=(n,m,2,1,242) or str(x['task'])!=meta['task']
            or str(x['source'])!=meta['sha256'] or bool(x['rotated'])!=rotate
            or not np.array_equal(x['valid'],x['paths']>0)
            or not np.array_equal(x['serving'],serving_id(x['trend'],x['route']))):
        raise ValueError('pilot integrity')
    for key,name in [('csi','aligned_dbm'),('raw_csi','raw_dbm')]:
        recomputed=received(x[key],x['powers'])
        if not np.allclose(recomputed,x[name],rtol=0,atol=1.e-5,equal_nan=True):
            raise ValueError('packet strength mismatch')
    energy=x['powers']+10*np.log10(x['tap_energy'])+x['correction_db']
    if not np.allclose(energy[x['valid']],x['trend'][x['valid']],atol=1e-8,rtol=0):
        raise ValueError('trend mismatch')
    return x


def metrics(rows, key):
    ref=[r['trend'] for r in rows]
    arr=[r[key] for r in rows]
    error=[a['lo']-r['lo'] for a,r in zip(arr,ref) if a['hi']==a['lo']]
    rescued=[i for i in range(0,len(arr),2) if not ref[i]['passes'] and ref[i+1]['passes']]
    def delta(a,i):
        return a[i+1]['mean']-a[i]['mean']
    return dict(peak=stats(error),agreed=sum(a['passes']==r['passes'] for a,r in zip(arr,ref)),
                unknown=sum(a['passes'] is None for a in arr),
                rescue_n=len(rescued),rescue_match=sum(
                    arr[i]['passes'] is False and arr[i+1]['passes'] is True for i in rescued),
                mean_route_difference=stats([delta(arr,i)-delta(ref,i) for i in range(0,len(arr),2)
                   if arr[i]['mean'] is not None and arr[i+1]['mean'] is not None]))


def audit(root):
    manifest=json.loads((root/'inputs/manifest.json').read_bytes())
    rows=[]
    totals={}
    def add(k,v):
        totals.setdefault(k,[]).extend(np.asarray(v).reshape(-1))
    keys=['raw','aligned','local20','rot_raw','rot_aligned','rot_local20','packet_selected']
    counts=dict(links=0,served=0,through=0,through_served=0,through90=0,valid=0,valid90=0,
                single_ray=0,poor_support=0,hops=0,packet_hops=0,packet_changed=0)
    for item in manifest['pilot']:
        f=item['task'].split(':')[0]+'.npz'
        if hashlib.sha256((root/'inputs'/f).read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('inputs')
        x,y=[read(root/k,f,item,rot) for k,rot in [('packets',False),('packets90',True)]]
        for k in ['trend','powers','sites','serving','s','route','grid','quality','tx','rx','step','bins']:
            if not np.array_equal(x[k],y[k]):
                raise ValueError(k)
        c=x['csi']
        base=x['trend']
        use=np.arange(len(base)),x['serving']
        counts['links']+=base.size
        counts['served']+=len(base)
        for k,z,j in [('valid',x,'valid'),('valid90',y,'valid'),('through',x,'through'),('through90',y,'through')]:
            counts[k]+=int(z[j].sum())
        counts['through_served']+=int(x['through'][use].sum())
        counts['hops']+=int(((np.diff(x['route'])==0)&(np.diff(x['serving'])!=0)).sum())
        counts['single_ray']+=int((x['paths']==1).sum())
        add('power_roundtrip',received(c,x['powers'])-x['aligned_dbm'])
        add('phase_change_by_scaling_degrees',phase_delta(c,x['raw_csi']))
        add('phase_rotation_degrees',phase_delta(c,y['csi']))
        add('correction',x['correction_db'])
        add('correction_serving',x['correction_db'][use])
        risk=(abs(x['correction_db'][use])>20)|x['through'][use]
        if not np.array_equal(risk,x['caution'][use]):
            raise ValueError('caution mask')
        counts['poor_support']+=int(risk.sum())
        for k in ['raw_dbm','aligned_dbm']:
            add(k,x[k]-base)
            add(k+'_multi',(x[k]-base)[x['paths']>=2])
            add(k+'_rotation',x[k]-y[k])
            add(k+'_rotation_multi',(x[k]-y[k])[(x['paths']>=2)&(y['paths']>=2)])
        series=dict(trend=base[use],raw=x['raw_dbm'][use],aligned=x['aligned_dbm'][use],
                    local20=x['rssi20'],rot_raw=y['raw_dbm'][use],
                    rot_aligned=y['aligned_dbm'][use],rot_local20=y['rssi20'])
        # Stress test a receiver driven by the current synthetic packet on each AP.
        # Requires a full scan, so it is a diagnostic, not an online claim.
        if not x['valid'].all():
            raise ValueError('independent handover check requires complete scans')
        ids=serving_id(x['aligned_dbm'],x['route'])
        counts['packet_hops']+=int(((np.diff(x['route'])==0)&(np.diff(ids)!=0)).sum())
        counts['packet_changed']+=int((ids!=x['serving']).sum())
        series['packet_selected']=x['aligned_dbm'][np.arange(len(ids)),ids]
        for k in keys:
            add('served_'+k,series[k]-base[use])
        for leg,ref in enumerate(['shortest','optimal']):
            tmp={k:bounds(x,d,leg) for k,d in series.items()}
            if tmp['trend']['passes']!=(item[ref]['peak']<=2+1e-9):
                raise ValueError('resampling changed label')
            check=bounds(x,np.where(risk,np.nan,series['aligned']),leg)
            rows.append(dict(task=item['task'],leg=ref,assigned=item['assigned'],original_peak=item[ref]['peak'],
                             uncertain20=check,**tmp))
    result=dict(counts=counts, distributions={k:stats(v) for k,v in totals.items()},
                labels={k:metrics(rows,k) for k in keys},
                unknown_if_large_change=sum(r['uncertain20']['passes'] is None for r in rows),
                route_count=len(rows),full=manifest['total'])
    seconds={}
    for name,first,last in [('original','trace','fixed'),('turn90','rot','rotfixed')]:
        def read_stamp(stem,gpu,suffix):
            return int((root/'logs'/f'{stem}{gpu}.{suffix}').read_text().strip())
        seconds[name]=max(read_stamp(last,i,'done') for i in (0,2))-min(read_stamp(first,i,'start') for i in (0,2))
    result['gpu_wall_seconds']=seconds
    with (root/'routes.csv').open('w',newline='') as handle:
        w=csv.writer(handle)
        w.writerow(['task','leg','assigned','original_peak','sampled_peak_m']+[k+'_peak_m' for k in keys]
                   +['sensitivity_low','sensitivity_high'])
        for r in rows:
            w.writerow([r[k] for k in ['task','leg','assigned','original_peak']]+
                       [r[k]['lo'] if r[k]['lo']==r[k]['hi'] else '' for k in ['trend']+keys]+
                       [r['uncertain20']['lo'],r['uncertain20']['hi']])
    (root/'audit.json').write_text(json.dumps(dict(**result,rows=rows),indent=2,allow_nan=False)+'\n')
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    audit(p.parse_args().root)
