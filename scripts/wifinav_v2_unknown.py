"""Audit uncertainty on fixed paths without replacing missing RSSI by a training target."""
from collections import Counter
from pathlib import Path
import argparse
import numpy as np
from wifinav_v2_train import ROOT, load, digest, save, commit

D = ROOT/'runtime/diagnostics'
PILOT = D/'wifinav_v2_train500_20261212'
VAL = D/'wifinav_v2_val1000_20261212'
PILOT_SHA = 'c76b2abf7ec9005221ab286164fce1ddcf53b315cce7f4acfe3a5f688f1933bf'
VAL_SHA = 'ddd23ee0ac45bf1215ca0a3209fb108fdbb88546281cf1017b1b24d17874a921'
RESCORE = '5622e32fd20b885fdd69912e09bbf2a8adaf55e153263c4101ebcf7a04d1ddff'


def masks(db, received, measured):
    valid = np.isfinite(db)
    assert not np.isinf(db).any()
    assert np.array_equal(received, db >= -84)
    assert np.array_equal(received, np.isfinite(measured))
    assert np.isnan(measured[~received]).all()
    return valid, valid & ~received, ~valid


def assess(path, expected):
    from scipy.ndimage import label
    assert digest(path/'manifest.json') == expected
    manifest = load(path/'manifest.json')
    data = load(path/'review.json')
    assert data['stats']==load(path/'audit.json') and data['stats']['manifest_sha']==expected
    counts, by_floor = Counter(), {}
    base = path.parent
    for scene in manifest['scenes']:
        s = scene['scene']
        for name,sha in scene['files'].items():
            assert digest(base/name)==sha
        root = base/manifest['radio_dir']
        for fid,info in load(root/f'{s}.radio.json')['floors'].items():
            with np.load(root/f'{s}.{fid}.npz') as f:
                db,rx = f['clean'],f['receipt']
                valid,low,unknown = masks(db,rx,f['measured'])
                assert not f['csi'][~rx].any()
            mask = np.zeros(info['shape'],bool)
            import base64
            active = np.unpackbits(np.frombuffer(base64.b64decode(info['mask']),np.uint8),
                                   count=mask.size).astype(bool).reshape(mask.shape)
            mask[active] = unknown
            components, _ = label(mask)
            sizes = np.bincount(components.ravel())[1:]
            row = dict(cells=len(db),valid=int(valid.sum()),received=int(rx.sum()),below=int(low.sum()),
                       missing=int(unknown.sum()),isolated=int((sizes==1).sum()),large=int(sizes[sizes>=100].sum()))
            assert row['missing']==info['no_path'] and row['valid']==row['received']+row['below']
            counts.update(row)
            by_floor[s+'/'+fid] = row
    rows = []
    for t in data['tasks']:
        p = t['radio']
        assert p['known_longest']<=p['longest']+1e-7
        uncertain = p['known_longest']<=2<p['longest']
        endpoints = [v is None for v in p['endpoints']]
        assert not uncertain or p['no_path']>0
        rows.append(dict(scene=t['scene'],floor=t['floor'],row=t['row'],uncertain=uncertain,
                    start=endpoints[0],stop=endpoints[1],lower=p['known_longest'],upper=p['longest']))
    changed = [r for r in rows if r['uncertain']]
    assert len(changed)==data['stats']['radio']['uncertain_gate']
    summary = dict(counts, tasks=len(rows), pass_conservative=sum(r['upper']<=2 for r in rows),
        pass_optimistic=sum(r['lower']<=2 for r in rows),affected=len(changed),
        floors_affected=len({(r['scene'],r['floor']) for r in changed}),
        uncertain_with_stop_missing=sum(r['stop'] for r in changed),
        uncertain_interior_only=sum(not (r['start'] or r['stop']) for r in changed),
        missing_stop=sum(r['stop'] for r in rows),missing_start=sum(r['start'] for r in rows))
    return dict(summary=summary,affected=changed,floors=by_floor,manifest=expected)


def review(out):
    train = assess(PILOT/'audit_fix6_04', PILOT_SHA)
    val = assess(VAL/'audit01',VAL_SHA)
    assert digest(VAL/'rescore.json')==RESCORE
    records=load(VAL/'rescore.json')
    assert records['manifest']==VAL_SHA and len(records['rows'])==957
    eligible=[r for r in records['rows'] if r['success']]
    affected = [r for r in eligible if r['known']<=2<r['new']]
    assert all(r['joint']==(r['success'] and r['new']<=2) for r in records['rows'])
    assert len(affected)==91 and all(r['missing']>0 for r in affected)
    summary=dict(total=957,success=len(eligible),affected=len(affected),
                 pass_conservative=sum(r['new']<=2 for r in eligible),
                 pass_optimistic=sum(r['known']<=2 for r in eligible))
    for k,v in [('train',train['summary']),('val',val['summary']),('traces',summary)]:
        print(k,v,flush=True)
    save(out,dict(train=train,val=val,traces=dict(summary=summary,affected=affected,source=RESCORE),commit=commit()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    if not __debug__:
        raise RuntimeError('Assertions required')
    review(p.parse_args().out)
