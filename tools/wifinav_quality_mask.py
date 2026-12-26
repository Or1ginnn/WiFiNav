"""Persist missing support as an exclusion mask. Keep geometry and source RSSI immutable."""
from pathlib import Path

import numpy as np
from wifinav_scene_quality import checked, load, mesh, save, scene, sha, supported


def build(root):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    from run_objectnav_ap_radio import habitat_to_glb
    quality = load(root/'quality.json')
    records = load(checked(root/'input.json', quality['input_sha']))
    masks = {}
    report = dict(quality_sha=sha(root/'quality.json'), cells=0, quarantined=0, missing=0, usable=0,
                  floors={})
    for name in sorted({k.split('.')[0] for k in records}):
        q = load(root/(name+'.json'))
        if q['input_sha'] != quality['input_sha'] or bool(q['exclude']) != (name in quality['blocked_scenes']):
            raise ValueError(name)
        file = next(k for k in q['files'] if k.endswith('.basis.glb'))
        tri, _ = mesh(checked(Path(file),q['files'][file]))
        cross = np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
        size = np.linalg.norm(cross, axis=1)
        ground = scene(tri[(size>0) & (abs(cross[:,2]) >= .7*size)])
        for key,floor in q['floors'].items():
            r = records[key]
            grid = np.load(checked(Path(r['grid']), r['sha']))
            valid = supported(ground, habitat_to_glb(grid,0.))
            if int((~valid).sum()) != floor['unsupported']:
                raise ValueError(f'inconsistent support tests {key}')
            report['cells'] += len(valid)
            if q['exclude']:
                valid[:] = False
                report['quarantined'] += len(valid)
            else:
                report['missing'] += int((~valid).sum())
            report['usable'] += int(valid.sum())
            report['floors'][key] = dict(grid_sha=r['sha'], usable=int(valid.sum()), n=len(valid))
            masks[key] = valid
    if (set(masks) != set(records) or report['cells'] != quality['totals']['cells']
            or report['cells'] != report['usable']+report['quarantined']+report['missing']):
        raise ValueError('incomplete masks')
    with (root/'valid_cells.npz').open('xb') as fp:
        np.savez_compressed(fp, **masks)
    report['mask_sha'] = sha(root/'valid_cells.npz')
    save(root/'valid_cells.json',report)
    print({k:v for k,v in report.items() if k!='floors'})


def valid_cells(root, key, grid):
    """Mask only a byte-identical grid, with False meaning no supervision."""
    report = load(root/'valid_cells.json')
    checked(root/'quality.json', report['quality_sha'])
    item = report['floors'][key]
    checked(grid, item['grid_sha'])
    with np.load(checked(root/'valid_cells.npz',report['mask_sha']),allow_pickle=False) as f:
        valid = f[key]
    if valid.dtype != bool or valid.shape != (item['n'],) or valid.sum() != item['usable']:
        raise ValueError('wrong mask')
    return valid


def check_sweep(root):
    """Validate floor masks and count decisions that changed after the repair."""
    from wifinav_scene_sweep import evaluate
    from wifinav_scene_quality import path_samples
    data = load(root/'input.json')
    summary = load(root/'sweep.json')
    checked(root/'quality.json', summary['quality_sha'])
    checked(root/'input.json',load(root/'quality.json')['input_sha'])
    floors = routes = affected = changes = 0
    for k,r in data.items():
        valid = valid_cells(root,k,Path(r['grid']))
        if k not in summary['sites']:
            if valid.any():
                raise ValueError('missing walk records')
            continue
        with np.load(root/'sweep'/(k+'.npz'),allow_pickle=False) as f:
            if (f['sites'][0] != r['anchor'] or f['sites'].tolist() != summary['sites'][k]
                    or str(f['quality_sha']) != summary['quality_sha']):
                raise ValueError('inconsistent AP layout')
            floors += 1
            routes += len(f['ids'])
            delta = f['delta']
            if not np.any(delta):
                continue
            x = f['gains']
            n = 0
            for i in f['ids'].tolist():
                p,d = path_samples(r['paths'][i],0.)
                j = n+len(d)-1
                if np.any(delta[:,n:j]):
                    a = evaluate(x[:,n:j],np.diff(d),p[:,:2])
                    b = evaluate((x-delta)[:,n:j],np.diff(d),p[:,:2])
                    changes += sum((z[1]>2+1e-9) != (w[1]>2+1e-9) for z,w in zip(a,b))
                    affected += 1
                n = j
    if (floors,routes) != (summary['floors'],summary['routes']):
        raise ValueError('incomplete sweep')
    save(root/'repair_effect.json',dict(sweep_sha=sha(root/'sweep.json'),floors=floors,routes=routes,
                                        affected=affected,changed_verdicts=changes))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--verify-replay',action='store_true')
    args = parser.parse_args()
    (check_sweep if args.verify_replay else build)(args.root)
