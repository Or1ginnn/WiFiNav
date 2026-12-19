"""Freeze an independent, geometry-stratified diagnostic for task-specific APs."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess


SEED = 'wifinav-task-ap-geometry-diagnostic-01'
# Each size group has exactly two tasks without a legal alternative.
QUOTAS = {'small': (5, 2), 'medium': (5, 2), 'large': (4, 2)}
PINS = {
    'full_protocol': '406ac39d148d47cae36fa0f52218f140268b9b7b07f2ec08f78351c38246047e',
    'nominations': 'a7a5f5398a067834b5efd12158559787233c8d7a08a70c304699521ee589ec9a',
    'geometry': 'db88e84a91c97375bfd9f990b9a0a4adc8a6468128cc135589259c8cb365ddf4',
    'first_pilot': 'dc9bfc576a7504a13fb7def6eb5621ff89e8d12ab74c67bb9a298d7b9c098b4e',
}
ROOT = Path(__file__).resolve().parents[1]
DRIVER = Path(__file__).with_name('wifinav_task_ap.py')


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def checked_json(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f'Changed input: {path}')
    return json.loads(raw)


def token(*fields):
    return sha256(json.dumps([SEED, *fields], separators=(',', ':')).encode()).digest()


def match(size, floors, legal_count):
    """Use an augmenting matching so all quotas can use distinct floors if feasible."""
    slots = [(has_legal, i) for has_legal, count in zip((True, False), QUOTAS[size])
             for i in range(count)]
    eligible = {slot: sorted((k for k in floors if legal_count[k][slot[0]]),
                             key=lambda k: token('floor', size, *slot, k)) for slot in slots}
    assigned = {}

    def place(slot, seen):
        for k in eligible[slot]:
            if k in seen:
                continue
            seen.add(k)
            if k not in assigned or place(assigned[k], seen):
                assigned[k] = slot
                return True
        return False

    for slot in sorted(slots, key=lambda s: (len(eligible[s]), token('slot', size, *s))):
        if not place(slot, set()):
            raise ValueError(f'{size}: distinct-floor quota infeasible; preserve frozen sample rule')
    return assigned


def stratify(full, pilot):
    p = checked_json(full/'protocol.json', PINS['full_protocol'])
    n = checked_json(full/'nominate/nominations.json', PINS['nominations'])
    geo = full/'sparse_old02'
    m = checked_json(geo/'manifest.json', PINS['geometry'])
    first = checked_json(pilot/'protocol.json', PINS['first_pilot'])
    floors = n['floors']
    if (n['protocol'] != PINS['full_protocol'] or m['nominations'] != PINS['nominations']
            or n['commit'] != p['commit'] or n['proposals'] != p['proposals'] or n['proposals'] != 3
            or n['original'] != p['base'] or first['base'] != p['base']
            or n['assignment'] != p['assignment'] or p['assignment'] != 'strict_unique_mm'
            or len(floors) != 75 or set(floors) != set(m['files']) or set(floors) != set(p['floors'])
            or sum(map(len, p['floors'].values())) != 1000 or sum(map(len, first['floors'].values())) != 20):
        raise ValueError('Expected the frozen 1,000-task inventory and the original 20-task pilot')

    sizes, eligible = {}, {}
    for k, floor in floors.items():
        g = checked_json(geo/(k+'.json'), m['files'][k])
        rows = floor['rows']
        excluded = set(first['floors'].get(k, ()))
        if set(rows) != set(p['floors'][k]) or set(rows) != set(g['rows']) or not excluded <= set(rows):
            raise ValueError(f'{k}: mismatched or incomplete task rows')
        receiver_count, remainder = divmod(g['dense_receivers'], len(g['site_receivers']))
        if not receiver_count or remainder or g['graph'] != floor['graph']:
            raise ValueError(f'{k}: invalid geometry metadata')
        sizes[k] = receiver_count
        eligible[k] = {True: [], False: []}
        for row, proposal in rows.items():
            count = g['rows'][row]['geometry_legal']
            if type(count) is not int or not 0 <= count <= len(proposal['alternatives']):
                raise ValueError(f'{k}/{row}: invalid geometry count')
            if row not in excluded:
                eligible[k][count > 0].append(row)

    ordered = sorted(floors, key=lambda k: (sizes[k], k))
    picked, strata = {}, {}
    for i, size in enumerate(QUOTAS):
        group = ordered[25*i:25*(i+1)]
        floors_for_rows = match(size, group, {k: {c: len(v) for c, v in eligible[k].items()} for k in group})
        for k, (has_legal, _) in sorted(floors_for_rows.items()):
            row = min(eligible[k][has_legal], key=lambda r: token('row', size, k, r))
            picked[k] = dict(row=row, stratum=size, receiver_points_2cm=sizes[k], legal_alternative=has_legal)
        strata[size] = dict(floors={k:sizes[k] for k in group},
                            eligible_with_probe=sum(len(eligible[k][True]) for k in group),
                            eligible_without_probe=sum(len(eligible[k][False]) for k in group),
                            quota_with_probe=QUOTAS[size][0], quota_without_probe=QUOTAS[size][1])

    actual = Counter(selected['legal_alternative'] for selected in picked.values())
    if len(picked) != 20 or actual != {True: 14, False: 6}:
        raise ValueError('Independent diagnostic quota mismatch')
    metadata = dict(scope='geometry-enriched diagnostic, not a population estimate or release gate',
                    selection_rule='sort floors by 2 cm receiver count and floor id; split ranks into three groups of 25; '
                                   'choose one row per distinct floor with seeded matching and only geometry_legal as a row label',
                    seed=SEED, source_manifests=PINS, excluded_first_pilot=first['floors'],
                    strata=strata, selected=picked)
    return p, n, metadata


def write(path, value):
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, allow_nan=False, separators=(',', ':'))


def build(full, pilot, output, *, dry_run=False):
    p, n, metadata = stratify(full, pilot)
    if dry_run:
        print(json.dumps(metadata, indent=2))
        return
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    metadata.update(commit=commit, generator=digest(Path(__file__)))
    picked = metadata['selected']
    floors = {k: [v['row']] for k, v in picked.items()}
    output.mkdir(parents=True)
    write(output/'sample.json', metadata)
    p.update(commit=commit, code=digest(DRIVER), seed=SEED, floors=floors,
             bounded_pool=None, sample=digest(output/'sample.json'),
             scope=metadata['scope'], release_gate_eligible=False)
    protocol = output/'protocol.json'
    write(protocol, p)
    output.joinpath('nominate').mkdir()
    dest = output/'nominate/nominations.json'
    new_floors = {k: dict(n['floors'][k], rows={r: n['floors'][k]['rows'][r] for r in rows})
                  for k, rows in floors.items()}
    write(dest, dict(n, commit=commit, protocol=digest(protocol), floors=new_floors,
                     source_commit=n['commit'], source_nominations=PINS['nominations']))
    print('diagnostic', len(floors), 'protocol', digest(protocol), 'nominations', digest(dest), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('full', type=Path, help='frozen full02 batch')
    parser.add_argument('pilot', type=Path, help='first pilot01 batch to exclude')
    parser.add_argument('output', type=Path, help='new diagnostic batch directory')
    parser.add_argument('--dry-run', action='store_true', help='only show the frozen selection; do not write')
    args = parser.parse_args()
    build(args.full, args.pilot, args.output, dry_run=args.dry_run)
