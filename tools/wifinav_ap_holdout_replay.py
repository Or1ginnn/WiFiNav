"""Reconcile the development receipts before selecting unused scenes. No server dependencies."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

REPORTS = Path(__file__).resolve().parents[1] / 'runtime/reports'
DEV = REPORTS / 'wifinav_ap_expand_20261220'
PRE = REPORTS / 'wifinav_ap_plan_20261220'
TARGET = REPORTS / 'wifinav_ap_holdout_20261220'


def replay():
    files = {}

    def read(src, expected=None):
        raw = src.read_bytes()
        h = hashlib.sha256(raw).hexdigest()
        if expected and h != expected:
            raise ValueError(str(src))
        files[str(src.relative_to(REPORTS))] = h
        if src.suffix == '.csv':
            return list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
        return json.loads(raw)

    result = read(DEV / 'result.json', 'cfb527da5f26e502b087a8499ae5f32e70119978ed1e9d61b08188034db8282b')
    pool = read(DEV / 'sparse/pool.json', result['pool'])
    rank = read(DEV / 'sparse/rank2.json')
    assert rank['pool'] == result['pool']
    index = {row['id']: n for n, row in pool['tasks'].items()}
    changed = sorted(int(n) for n, r in rank['picks'].items() if r['line'] != r['hybrid'])
    counts, rows = Counter(), []
    for path in sorted(DEV.glob('*/verified.json')):
        rec = read(path)
        folder = path.parent / 'review'
        manifest = read(folder / 'manifest.json', rec['review'])
        view = read(folder / 'view.json', manifest['view'])
        assert view['summary']['step'] == .02
        for task in view['tasks']:
            n = index[task['id']]
            a, b = task['options']
            assert a['base']['points'] == b['base']['points']
            key = task['floor'] + '.' + str(b['site']['rank'])
            side = rank['scores'][n].get(key, {}).get('contrast')
            confirmed = bool(b['alt'] and b['alt']['verdict'] == 'pass')
            gap = b.get('max_gap', 0.) if confirmed else None
            strict = confirmed and gap >= .2 and (b['base']['verdict'] == 'fail' or
                (not b['base']['uncertain'] and not b['alt']['uncertain'] and
                 b['base']['exposed'] - b['alt']['exposed'] >= .5))
            if not confirmed:
                group = 'unconfirmed'
            elif side is None:
                group = 'no_proxy'
            else:
                group = 'positive' if side > 1e-7 else 'zero'
            counts[group] += 1
            counts[group + '_gap'] += int(confirmed and gap >= .2)
            counts[group + '_strict'] += int(strict)
            rows.append(dict(task=int(n), field=key, proxy=side, gap=gap, strict=strict,
                             line=key in rank['picks'][n]['line'], group=group))
    assert len(rows) == len({(r['task'], r['field']) for r in rows}) == 25
    assert sorted(r['task'] for r in rows if r['strict']) == [4, 20]
    # Exclude entire scenes even if only a single row was used for tuning.
    excluded = {r['楼层'].split('.')[0] for r in read(DEV / 'assignment.csv')}
    for batch in ('pilot', 'ap5', 'swap'):
        excluded.update(r['floor'].split('.')[0] for r in read(PRE / (batch + '.csv')))
    remaining = Counter(r['floor'] for r in read(PRE / 'old_groups.csv')
                        if r['floor'].split('.')[0] not in excluded)
    assert len(excluded) == 28 and len(remaining) == 10 and sum(remaining.values()) == 223
    return dict(excluded=sorted(excluded), available=remaining, changed_second=changed,
                group_counts=counts, pairs=rows, files=files)


if __name__ == '__main__':
    out = replay()
    TARGET.mkdir(exist_ok=True)
    (TARGET/'replay.json').write_text(json.dumps(out, indent=2, allow_nan=False) + '\n')
    print(out['group_counts'], out['changed_second'], out['available'])
    print('exclusion SHA256', hashlib.sha256(json.dumps(out['excluded']).encode()).hexdigest())
