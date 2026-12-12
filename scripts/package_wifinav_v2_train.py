"""Index verified navigation episodes separately from offline numeric label masks."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from wifinav_v2_train import load, save, commit, digest
from wifinav_v2_expand import VERSION, QUOTAS
from wifinav_v2_expand_radio import INVENTORY, QUARANTINE
from wifinav_v2_unknown import masks, PILOT, PILOT_SHA, VAL, VAL_SHA

SAMPLE='wifinav-v2-review-110-01'


def choose(tasks):
    """One stable row per training scene, never rank by simulated signal or outcome."""
    choices={}
    for t in tasks:
        if t['partition']!='train':
            continue
        scene=t['scene']
        rank=sha256(f"{SAMPLE}/{scene}/{t['row']}".encode()).hexdigest()
        if scene not in choices or rank<choices[scene][0]:
            choices[scene]=(rank,t)
    return [choices[s][1] for s in sorted(choices)]


def offline_labels(partition,scene,db,received,measured):
    valid,low,unknown=masks(db,received,measured)
    if scene in QUARANTINE:
        valid=valid & False
    return valid, valid & (partition=='train'),low,unknown


def package(audit,out):
    base=audit.parent
    m=load(audit/'manifest.json')
    manifest=digest(audit/'manifest.json')
    assert m['version']==VERSION and m['inventory_sha']==INVENTORY==digest(base/'inventory.json')
    assert digest(VAL/'audit01/manifest.json')==VAL_SHA
    assert digest(PILOT/'audit_fix6_04/manifest.json')==PILOT_SHA
    assert m['signal_label_exclusions']==QUARANTINE
    inv=load(base/'inventory.json')
    v=load(audit/'review.json')
    assert v['stats']==load(audit/'audit.json') and manifest==v['stats']['manifest_sha']
    radio=base/m['radio_dir']
    train_scenes={r['scene'] for r in m['scenes']}
    assert not train_scenes.intersection(r['scene'] for r in load(VAL/'audit01/manifest.json')['scenes'])
    out.mkdir()
    (out/'masks').mkdir()
    stats={}
    masks_index={}
    summary={}
    for part,n in QUOTAS.items():
        tasks=[t for t in v['tasks'] if t['partition']==part]
        scenes={t['scene'] for t in tasks}
        assert scenes==set(inv['partitions'][part]) and len(tasks)==n
        bands=Counter(t['band'] for t in tasks)
        assert [bands[k] for k in ('center','middle','edge')]==[n*3//10,n*4//10,n*3//10]
        index=out/(part+'.jsonl')
        # Keep GT out of this task-key index. Rows reference official starts and categories.
        with index.open('x') as stream:
            for t in tasks:
                item={k:t[k] for k in ('scene','row','episode','category','floor','partition')}
                print(json.dumps(item,separators=(',',':')),file=stream)
        stats[part]=dict(tasks=n,scenes=len(scenes),bands=bands,categories=Counter(t['category'] for t in tasks),
            excluded_tasks=sum(t['scene'] in QUARANTINE for t in tasks),
            available_tasks=sum(t['scene'] not in QUARANTINE for t in tasks),
            over=sum(t['radio']['longest']>2 for t in tasks),
            uncertain=sum(t['radio']['longest']>2>=t['radio']['known_longest'] for t in tasks))
        summary[index.name]=digest(index)
    for rec in m['scenes']:
        s=rec['scene']
        part=rec['partition']
        for fid,info in load(radio/f'{s}.radio.json')['floors'].items():
            stem=f'{s}.{fid}.npz'
            assert digest(radio/stem)==info['sha256']==rec['files'][m['radio_dir']+'/'+stem]
            with np.load(radio/stem) as f:
                valid,fit,low,unknown=offline_labels(part,s,f['clean'],f['receipt'],f['measured'])
            assert int(unknown.sum())==info['no_path'] and int(low.sum())==info['below']
            target=out/'masks'/stem
            with target.open('xb') as stream:
                np.savez_compressed(stream,valid=valid,fit=fit,below_receiver=low,unknown=unknown)
            with np.load(target) as check:
                assert not (check['fit'] & (check['unknown']|~check['valid'])).any()
                assert (part=='train' and s not in QUARANTINE) or not check['fit'].any()
            masks_index[s+'/'+fid]=dict(file='masks/'+stem,sha=digest(target),channel_sha=info['sha256'],
                                         partition=part,exclusion=QUARANTINE.get(s))
            for k,value in dict(floors=1,cells=len(valid),received=info['received'],below=info['below'],
                                unknown=info['no_path'],valid=int(valid.sum()),fit=int(fit.sum())).items():
                stats[part][k]=stats[part].get(k,0)+value
    assert len(masks_index)==v['stats']['floors']
    assert sum(st['cells'] for st in stats.values())==v['stats']['channels']['cells']
    assert stats['calibration']['fit']==stats['held']['fit']==0
    sample=choose(v['tasks'])
    assert len(sample)==110
    payload=dict(stats=v['stats'],parts=stats,tasks=sample,quarantine=QUARANTINE,
                 floors={k:v['floors'][k] for k in [t['scene']+'/'+t['floor'] for t in sample]})
    save(out/'sample.json',payload)
    summary['sample.json']=digest(out/'sample.json')
    save(out/'index.json',dict(manifest=manifest,commit=commit(),files=summary,masks=masks_index,
         sample_seed=SAMPLE,stats=stats,quarantine=QUARANTINE,validation=VAL_SHA,pilot=PILOT_SHA))
    print(json.dumps(stats,ensure_ascii=False,indent=2))
    print('Index',digest(out/'index.json'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('audit',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    if not __debug__:
        raise RuntimeError('Assertions required')
    package(a.audit,a.output)
