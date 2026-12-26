"""Sample supplemental native paths using the original stage-one radio profile."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from wifinav_scene_quality import checked, load, sha
from wifinav_stage1_assets import CENTER_HZ, COORDS, coordinates, save
from wifinav_stage1_support import run_cohort
from wifinav_supp_select import check, encode, publish


def export(root, pin):
    assets = root/'assets'
    manifest = assets/'manifest.json'
    index = load(root/'split_index.json')
    sel = load(checked(root/'selection.json', pin))
    check(index['selection_sha'] == pin, 'changed split')
    for file, h in index['outputs'].items():
        checked(root/file, h)
    rssi = load(root/'rssi.json')
    plan = load(checked(root/'rssi-plan.json', rssi['plan_sha']))
    assign = load(checked(root/'assign.json', plan['assign_sha']))
    check(plan['selection_sha'] == pin and rssi['assign_sha'] == plan['assign_sha']
          and len(sel['tasks']) == len(assign) == 56
          and {t['task'] for t in sel['tasks']} == set(assign), 'wrong assignment cohort')
    q = root/'quality'
    mask = load(checked(q/'valid_cells.json', plan['mask_sha']))
    qa = load(checked(q/'quality.json', mask['quality_sha']))
    inputs = load(checked(q/'input.json', qa['input_sha']))
    check(sha(q/'quality.json') == plan['quality_sha'], 'different geometry')
    (assets/'inputs').mkdir(exist_ok=True)
    tasks = []
    for key, info in sorted(rssi['floors'].items()):
        data = checked(assets/info['file'], info['sha256'])
        with np.load(data, allow_pickle=False) as z:
            check(str(z['floor']) == key and int(z['center_hz']) == CENTER_HZ and
                  int(z['probes']) == 192 and str(z['mask_sha']) == plan['mask_sha']
                  and str(z['source_sha']) == rssi['plan_sha'], 'wrong field')
            gains, tx, valid, sites = z['gains'], z['tx'], z['valid'], z['sites'].tolist()
            tree = cKDTree(z['xyz'][:, ::2])
        for task in sel['tasks']:
            if task['floor'] != key:
                continue
            name, row = task['task'], str(task['row'])
            a = assign[name]
            slots, powers = a['slots'], a['powers']
            path = np.asarray(task['native'], dtype=float)
            check(name == key+':'+row and row in qa['decisions'][key]['kept']
                  and np.array_equal(path[:, ::2], inputs[key]['paths'][row]),
                  'path not approved')
            check(a['floor'] == key and a['sites'] == [sites[i] for i in slots]
                  and np.array_equal(tx[slots], a['tx']) and len(slots) in (1, 2)
                  and len(set(slots)) == len(slots) == len(powers), 'AP mismatch')
            length = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
            leg = coordinates(path, tree, valid, gains[slots], powers, length)
            file = f'inputs/{key}_{row}.npz'
            args = dict(task=name, tx=tx[slots], sites=a['sites'], powers=powers,
                        slots=slots, field_sha=info['sha256'], center_hz=CENTER_HZ, **leg)
            if (assets/file).exists():
                with np.load(assets/file, allow_pickle=False) as z:
                    check(set(z.files) == set(args) and all(np.array_equal(z[k], v)
                          for k, v in args.items()), 'changed task')
                digest = sha(assets/file)
            else:
                digest = save(assets/file, **args)
            n = len(leg['grid'])
            tasks.append(dict(a, task=name, file=file, sha256=digest, length_m=length,
                              samples=n, links=n*len(slots), valid_samples=int(leg['valid'].sum()),
                              max_grid_delta=float(leg['grid_delta'].max())))
    check(len(tasks) == 56 and len(rssi['floors']) == 5, 'missing floor or task')
    total = dict(rssi['total'], scenes=2, samples=sum(t['samples'] for t in tasks),
                 links=sum(t['links'] for t in tasks),
                 valid_samples=sum(t['valid_samples'] for t in tasks),
                 valid_links=sum(t['valid_samples']*len(t['sites']) for t in tasks),
                 all_valid_tasks=sum(t['valid_samples'] == t['samples'] for t in tasks),
                 max_grid_delta=max(t['max_grid_delta'] for t in tasks))
    check(dict(Counter(str(p) for t in tasks for p in t['powers'])) == total['powers'],
          'power counts')
    fields = ''.join(f"{k} {v['field_sha']}\n" for k,v in sorted(rssi['floors'].items()))
    source = dict(quality=str(q), selection_sha=pin, tasks_sha=plan['assign_sha'],
                  fields_sha=hashlib.sha256(fields.encode()).hexdigest(), mask_sha=plan['mask_sha'],
                  script_sha=sha(Path(__file__)), split_sha=sha(root/'split_index.json'),
                  rssi_sha=sha(root/'rssi.json'))
    result = dict(schema='wifinav.stage1.v1', coords=COORDS, center_hz=CENTER_HZ,
                  grid_m=.02, tx_height_m=1.6, rx_height_m=.6, probes=192,
                  usage='Native geometric path, 3D arc midpoints <= 2 cm for sampling only.',
                  replay='Nearest XZ grid. trend_dBm = gains[slots][:,grid].T + powers_dBm.',
                  source=source, total=total, floors=rssi['floors'], tasks=tasks)
    publish(manifest, encode(result))
    print(total, sha(manifest), flush=True)
    if (root/'support.json').exists():
        report = load(root/'support.json')
        check(report['manifest_sha'] == sha(manifest), 'stale support')
        checked(root/'support.npz', report['support_sha'])
    else:
        run_cohort(q, assets, root/'support.npz', plan['mask_sha'], 56)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('pin', help='SHA256 of frozen selection.json')
    export(**vars(parser.parse_args()))
