"""Publish one index of two immutable shards. Require both independent final replays for CSI."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

FREEZE = '94084d2d849715018afa7f445162821a31ac494c734ec1a6a01d74be5c41b165'
BASE_SUPPORT = '153455d461ebe13a00c6fbdf64983e82154590accbe9637151b17b7c6bbd6a06'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def pin(path, expected=None):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for buf in iter(lambda: stream.read(2**20), b''):
            h.update(buf)
    actual = h.hexdigest()
    require(not expected or actual == expected, f'changed file {path}')
    return actual


def read(path, expected=None):
    if expected:
        pin(path, expected)
    return json.loads(path.read_bytes())


def read_rows(path):
    with path.open() as f:
        return [json.loads(line) for line in f]


def audit_training(val, eligible, training):
    """Check a proposed supervised training list against the new scene holdout."""
    held = {t['scene'] for t in val}
    allowed = {(t['scene'], t['row']) for t in eligible}
    require(training and not held.intersection(t['scene'] for t in training),
            'empty training split or validation building in training')
    require(all((i['scene'], i['row']) in allowed for i in training),
            'ineligible training example')


def final_checks(root, tasks, manifest_sha, support_sha, usable, excluded):
    report = read(root/'final.json')
    a = report['summary']
    require(a['complete'] and not a['errors'] and not a['pending'] and not report['remaining']
            and a['verified'] == a['tasks'] == len(tasks) == len(report['rows'])
            and a['manifest_sha'] == manifest_sha and a['support_sha'] == support_sha,
            f'incomplete or inconsistent CSI replay at {root}')
    seen, counts = set(), Counter()
    for r in report['rows']:
        task = r['task']
        require(task in tasks and task not in seen and r['source'] == tasks[task]['sha256'],
                'unknown or duplicate verified task')
        seen.add(task)
        name = Path(tasks[task]['file']).stem
        require(read(root/'checks'/(name+'.json')) == r, 'checkpoint mismatch')
        for sub in ('packets', 'taps'):
            pin(root/sub/(name+'.npz'), r[sub])
        counts.update(r['counts'])
    require(counts == Counter(a['counts']) and not counts['unresolved']
            and counts['usable'] == usable and counts['geometry_excluded'] == excluded
            and counts['links'] == usable+excluded, 'CSI denominators')
    return counts


def export(base, root, final=False, audit_train=None):
    frozen = read(root/'csi_freeze.json', FREEZE)
    split = read(root/'split_index.json', frozen['split_sha'])
    for f, v in split['outputs'].items():
        pin(root/f, v)
    val = read_rows(root/'val1000.jsonl')
    eligible = read_rows(root/'train_supervised.jsonl')
    audit_training(val, eligible, eligible)
    audit_training(val, eligible, read_rows(root/'pilot_clean.jsonl'))
    if audit_train:
        audit_training(val, eligible, read_rows(audit_train))
    tasks, floors, sources, totals, counts = {}, {}, {}, Counter(), Counter()
    for source, path, mh, sh, n, ok, bad in (
        ('val', base, frozen['base_manifest_sha'], BASE_SUPPORT, 944, 509145, 470),
        ('train', root, frozen['manifest_sha'], frozen['support_sha'], 56, 25520, 9)
    ):
        assets = path/'assets'
        m = read(assets/'manifest.json', mh)
        pin(path/'support.npz', sh)
        rows = {t['task']: t for t in m['tasks']}
        ids = {t['task'] for t in val if t['source_split'] == source}
        require(len(rows) == len(m['tasks']) == len(ids) == n and ids == set(rows)
                and not tasks.keys() & rows.keys() and not floors.keys() & m['floors'].keys(),
                'split/manifest mismatch')
        for key, f in m['floors'].items():
            pin(assets/f['file'], f['sha256'])
            floors[key] = dict(f, source_split=source)
        for k, t in rows.items():
            pin(assets/t['file'], t['sha256'])
            tasks[k] = t
            require(t['floor'] in m['floors'], 'floor not found')
        a = m['total']
        require(a['tasks'] == n and a['links'] == ok+bad, 'unexpected cohort')
        totals.update({k: a[k] for k in ('tasks', 'scenes', 'floors', 'single', 'dual', 'cells',
                                        'valid_cells', 'sites', 'samples', 'links')})
        totals.update(eligible_links=ok, excluded_links=bad)
        sources[source] = dict(root=str(path), manifest_sha=mh, support_sha=sh)
        if final:
            counts.update(final_checks(path, rows, mh, sh, ok, bad))
            sources[source]['final_sha'] = pin(path/'final.json')
    require(len(val) == len(tasks) == 1000 and len(floors) == 75, 'total size')
    index = []
    for v in val:
        t = tasks[v['task']]
        require(t['floor'] == v['floor'] and v['task'] == f"{v['floor']}:{v['row']}"
                and v['scene'] == v['floor'].split('.')[0], 'episode key')
        i = dict(v, radio=t)
        if final:
            stem = Path(t['file']).stem
            i['check'] = 'checks/'+stem+'.json'
            i['packet'] = 'packets/'+stem+'.npz'
            i['taps'] = 'taps/'+stem+'.npz'
        index.append(i)
    data = dict(schema='wifinav.val1000.v1', csi_verified=final, sources=sources,
                split_sha=frozen['split_sha'], totals=totals, verified_counts=counts,
                floors=floors, tasks=index)
    dest = root/('combined_final.json' if final else 'combined.json')
    dump = json.dumps(data, allow_nan=False, sort_keys=True, separators=(',', ':'))+'\n'
    if dest.exists():
        require(dest.read_text() == dump, 'existing combined index disagrees')
    else:
        tmp = dest.with_suffix('.partial')
        with tmp.open('x') as f:
            f.write(dump)
        tmp.rename(dest)
    print(json.dumps(dict(index=str(dest), sha256=pin(dest), totals=totals,
                          csi_verified=final, verified_counts=counts)))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base', type=Path)
    p.add_argument('root', type=Path)
    p.add_argument('--final', action='store_true')
    p.add_argument('--audit-train', type=Path, help='Proposed supervised list in scene/row JSONL')
    export(**vars(p.parse_args()))
