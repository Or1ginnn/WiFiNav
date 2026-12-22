"""Verify the frozen AP47 experiment and aggregate complete matched triplets only."""
import argparse
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import median

from wifinav_ap_speed_check import EQUAL, require

PLAN = 'b8e0bdcde679bed9c9d350e5b5e212fde8801a3b0e9b5aa199788aada9c345c7'
DRIVER = 'f4137a9486d390c2b706b58665477b29fc2dd75383ab3d8e1a386f2de3c5cac4'
UPDATED = '8460ba8faa84207a73975999cb15ae8422acc1ab20f154c65254ebf940c13c3e'
DEVICE = 'GPU-6aaf5943-c9a0-48b1-f8b9-30c1d27a288f'
NAMES = dict(A='base', B='compact', C='pooled')


def aggregate(records):
    require(records, 'no complete triplet')
    total = {}
    for field in ('seconds', 'primary', 'repair'):
        times = {k: sum(r[k][field] for r in records) for k in NAMES}
        total[field] = dict(**times, AB=times['A']/times['B'], AC=times['A']/times['C'],
                            BC=times['B']/times['C'])
    for key in ('n', 'hard', 'extra', 'uncertain'):
        total[key] = sum(r['A']['counts'][key] for r in records)
    total['repair_calls'] = {k: sum(r[k]['stats']['repair_calls'] for r in records) for k in NAMES}
    total['scratch'] = {k: sum(r['C']['scratch'].get(k, 0) for r in records)
                        for k in ('small', 'fallback')}
    for key in 'BC':
        speeds = [r['A']['seconds']/r[key]['seconds'] for r in records]
        total[key] = dict(median=median(speeds), faster=sum(s > 1 for s in speeds),
                          twice=sum(s >= 2 for s in speeds))
    return total


def verify(plan, events):
    events = iter(events)

    def take(**expected):
        row = next(events, None)
        require(row and all(row.get(k) == v for k, v in expected.items()),
                f'inconsistent or missing {expected}')
        return row

    meta = take(plan=PLAN, device=DEVICE)
    require(meta['driver'] == DRIVER or
            (meta['driver'] == UPDATED and isinstance(meta.get('small'), bool)), 'driver')
    small = meta['driver'] == DRIVER or meta['small']
    records = []
    for j, case in enumerate(plan):
        header = take()
        if header.get('stop') == 'budget':
            require(header.get('next_case') == j, 'unexpected stop position')
            break
        require(header['case'] == j and all(header[k] == v for k, v in case.items()), 'case')
        if not j:
            for name in NAMES.values():
                take(warmup=name, name=name)
        r = {}
        for key in case['order']:
            item = take(name=NAMES[key], case=j, archive=EQUAL)
            if key != 'C' or not small:
                require(not item['scratch'], 'unexpected speculative solves')
            elif case['hard']:
                require(0 <= item['scratch'].get('fallback', 0) <= item['scratch']['small']
                        and item['scratch']['small'] > 0, 'speculative solve counts')
            n = item['counts']
            require((n['n'], n['hard'], n['extra']) == (1024, case['hard'], case['extra']), 'counts')
            require(all(isfinite(item[k]) and item[k] > 0 for k in ('seconds', 'primary', 'repair'))
                    and isclose(item['seconds'], item['primary']+item['repair']), 'times')
            r[key] = item
        for key in 'BC':
            b = r[key]
            pair = take(pair=j, name=NAMES[key], vs_base=EQUAL, paths_equal=True)
            require(isclose(pair['speed'], r['A']['seconds']/b['seconds']), 'speed')
            for field in ('paths', 'rescues', 'counts'):
                require(r['A'][field] == b[field], field)
            require(r['A']['stats']['primary_calls'] == b['stats']['primary_calls'], 'primary')
        require(r['A']['stats'] == r['B']['stats'], 'changed compact workload')
        records.append(r)
    require(not list(events), 'unexpected records')
    return records


def check(root):
    plan = (root/'plan.json').read_bytes()
    require(sha256(plan).hexdigest() == PLAN, 'plan digest')
    raw = (root/'timing.log').read_bytes()
    lines = raw.decode().splitlines()
    if lines and lines[0].startswith('gpu '):
        lines.pop(0)
    cases = json.loads(plan)
    events = list(map(json.loads, lines))
    rows = verify(cases, events)
    return dict(log=sha256(raw).hexdigest(), planned=len(cases), complete=len(rows),
                driver=events[0]['driver'], small=events[0].get('small', True),
                combined=aggregate(rows), first_six=aggregate(rows[:6]) if len(rows) >= 6 else None,
                per_case=[dict(key=case['key'], order=case['order'], **aggregate([row]))
                          for case, row in zip(cases, rows)])


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('root', type=Path)
    print(json.dumps(check(cli.parse_args().root), allow_nan=False, indent=2))
