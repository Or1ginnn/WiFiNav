"""Read-only status on the server, or reconcile the downloaded frozen task list locally."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

PIN = 'a10c3cf631ee26857478856015ee5111c25a1db7d368e7c417b5fc315f780c0f'
BASELINE = 'c4c4c3523b89cc2c7d1ebffd79dffeed4912a379ef772f1685b76e7ac7ea852e'


def read(path, pin=None):
    data = path.read_bytes()
    if pin and sha256(data).hexdigest() != pin:
        raise ValueError('changed input: '+str(path))
    return json.loads(data)


def geometry(p):
    unique, used = set(), set()
    for n, t in p['tasks'].items():
        assert n == t['floor']+':'+t['row'] and t['floor'].split('.')[0] not in p['excluded']
        assert len(t['order']) == 48 and len(t['random']) == 2
        ks = t['order'] + t['random']
        xyz = set()
        for k in ks:
            job = p['jobs'][k]
            s = job['site']
            assert job['floor'] == t['floor'] and t['row'] in job['rows']
            assert not s['failed'] and s['distance'] >= 1.3
            xyz.add(tuple(round(x*1000) for x in s['xyz']))
        assert len(xyz) == 50
        unique.update(t['order'])
        used.update(ks)
    pairs = Counter((t['floor'], t['group']) for t in p['tasks'].values())
    floors = {t['floor'] for t in p['tasks'].values()}
    assert len(p['tasks']) == 20 and len(floors) == 10
    assert all(pairs[k, g] == 1 for k in floors for g in ('short', 'long'))
    assert set(p['jobs']) == used and len(unique) == 753 and len(used) == 782
    return unique


def progress(root, p):
    line = geometry(p)
    out = {}
    for stage in ('screen', 'final'):
        d = root/stage
        path = d/'blocks.sqlite'
        if not path.exists():
            continue
        pin = PIN if stage == 'screen' else (d/'selection.sha256').read_text().strip()
        spec = read(d/'pool.json', pin)
        stats, counts = Counter(), Counter()
        con = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=20)
        try:
            # Skip signal blobs. Reads never create a writer or issue a checkpoint.
            rows = con.execute('SELECT name, pool, receipt FROM blocks').fetchall()
        finally:
            con.close()
        for name, version, raw in rows:
            receipt = json.loads(raw)
            assert version == pin and receipt['counts']['n'] == receipt['points']
            label = receipt['stage']
            stats[label] += receipt['points']
            counts[name] += receipt['points']
        assert all(v <= spec['jobs'][k]['n'] for k, v in counts.items())
        rec = dict(blocks=len(rows), points=stats, fields_complete=sum(v == spec['jobs'][k]['n']
            for k, v in counts.items()), solved=len(list(d.glob('*.solved.json'))))
        if stage == 'screen':
            rec.update(line_positions_done=len(line.intersection(counts)), line_positions=len(line),
                       ranked_floors=len(list(d.glob('*.rank.json'))), floors=10)
        else:
            rec.update(fields=len(spec['jobs']), total_points=sum(j['n'] for j in spec['jobs'].values()))
        out[stage] = rec
    if (root/'run.exit').exists():
        out['exit'] = (root/'run.exit').read_text().strip()
    if (root/'result.json').exists():
        result = read(root/'result.json')
        assert result['selection'] == (root/'final/selection.sha256').read_text().strip()
        out['table'] = result['table']
    print(json.dumps(out, ensure_ascii=False))


def export(root, p):
    geometry(p)
    baseline = read(root/'baseline.json', BASELINE)
    assert baseline['protocol'] == PIN and baseline['source'] == p['source']
    assert set(p['tasks']) == set(baseline['rows'])
    replay = read(root/'replay.json', '18351a2fe0490277bd40eed52dec98f618d7f89bbf66e03c22b7607e2862f60e')
    assert replay['excluded'] == p['excluded']
    with (root.parent/'wifinav_ap_plan_20261220/old_groups.csv').open(encoding='utf-8-sig') as f:
        old = {t['floor']+':'+t['row']: t for t in csv.DictReader(f)}
    arms = ('random', 'line', 'hybrid')
    result = read(root/'result.json') if (root/'result.json').exists() else None
    if result:
        lock = read(root/'final/pool.json', result['selection'])
        assert lock['screen'] == PIN and set(result['rows']) == set(p['tasks'])
    rows = []
    for j, (n, t) in enumerate(p['tasks'].items(), 1):
        base = baseline['rows'][n]
        assert (old[n]['group'] == '目标已确认') == base['strict']
        assert base['ap'] == p['jobs'][t['order'][0]]['prior']['rank']
        row = [j, t['floor'], t['row'], old[n]['category'], '短' if t['group']=='short' else '长',
               round(t['length'], 3), base['ap'], int(base['strict']), int(base['known']),
               base['kind'], len(t['order']), *(p['jobs'][k]['site']['rank'] for k in t['random'])]
        if result:
            assert result['rows'][n]['original'] == base
            for arm in arms:
                x = result['rows'][n][arm]
                site = p['jobs'][lock['selected'][n][arm]['key']]['site']
                assert x['ap'] == site['rank'] and x['xyz'] == site['xyz']
                row.extend([x['ap'], int(x['strict']), x['kind']])
        rows.append(row)
    assert sum(r[7] for r in rows) == 9 and sum(r[8] for r in rows) == 18
    dest = root/('paired.csv' if result else 'cohort.csv')
    with dest.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        cols = ['序号','楼层','源行','类别','层内分组','几何路长(m)','原 AP','原严格命中','原有达标证据',
                '原路线类别','搜索候选数','随机候选一','随机候选二']
        if result:
            cols.extend(a+b for a in ('随机','沿线','侧向') for b in (' AP','命中','路线类别'))
        writer.writerow(cols)
        writer.writerows(rows)
    print(dest, len(rows), 'tasks, 9 original hits, 18 with evidence')


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('root', type=Path)
    cli.add_argument('--export', action='store_true')
    args = cli.parse_args()
    if not __debug__:
        raise RuntimeError('enable checks')
    (export if args.export else progress)(args.root, read(args.root/'screen/pool.json', PIN))
