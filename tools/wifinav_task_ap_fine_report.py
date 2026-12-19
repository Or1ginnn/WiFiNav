"""Combine completed WiFiNav 2 cm reviews with the pinned 5 cm selection."""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from wifinav_task_ap_report import render


def expect(condition, message):
    if not condition:
        raise ValueError(message)


def checked(path, expected):
    data = path.read_bytes()
    expect(hashlib.sha256(data).hexdigest() == expected, f'hash mismatch: {path}')
    return json.loads(data)


def review(directory, pin):
    receipt = checked(directory / 'manifest.json', pin)
    view = checked(directory / 'view.json', receipt['view'])
    summary = checked(directory / 'summary.json', receipt['summary'])
    expect(view['summary'] == summary, f'summary mismatch: {directory}')
    return view


def task_key(task):
    return task['floor'], int(task['row'])


def known(base, alt):
    return base == 'pass' or alt == 'pass'


def material(metrics):
    return bool(metrics['hit'] and metrics.get('material'))


def assemble(screen, old_path, old_pin, batches, trace_path, trace_pin):
    source = review(*screen)
    s = source['summary']
    expect(s['stage'] == 'screen' and s['step'] == .05, 'expected a 5 cm screen')
    original = {task_key(t): t for t in source['tasks']}
    expect(len(original) == len(source['tasks']) == s['n'], 'duplicate screen task')
    selected = {k: t['options'][t['selected']] for k, t in original.items() if t['selected'] is not None}
    eligible = {k for k, o in selected.items() if o['metrics']['hit']}
    expect(len(eligible) == s['selected_hits'], 'screen hit count mismatch')
    old = checked(old_path, old_pin)
    by_id = {r['id']: r for r in old['rows']}
    expect(old['step'] == .02 and len(by_id) == len(old['rows']) == len(original)
           and all(by_id[t['id']]['number'] == t['number'] for t in original.values()),
           'original 2 cm cohort mismatch')
    trace = checked(trace_path, trace_pin)
    prior_screen = s['baseline']

    matched = {}
    floors = defaultdict(lambda: {'maps': []})
    source_refs = []
    for directory, pin in batches:
        fine = review(directory, pin)
        fs = fine['summary']
        expect(fs['stage'] == 'final' and fs['step'] == .02 and fs['cohort'] == s['n']
               and fs['n'] == len(fine['tasks']) == len(fs['cases']), f'incomplete review: {directory}')
        cases = {task_key(c): c for c in fs['cases']}
        expect(len(cases) == fs['n'] and fs['source'] in (screen[1], prior_screen),
               f'duplicate cases or unexpected parent selection: {directory}')
        source_refs.append(dict(commit=fs['commit'], solve=fs['manifest'], review=pin, screen=fs['source']))
        for t in fine['tasks']:
            k = task_key(t)
            expect(k in eligible and k not in matched, f'unexpected or duplicate review task: {k}')
            o, c = original[k], cases[k]
            expect(o['id'] == t['id'] == c['id'] and o['category'] == t['category']
                   and len(t['options']) == 2 and t['selected'] == 1, f'case mismatch: {k}')
            screen_pair = (o['options'][0], o['options'][o['selected']])
            old_row = by_id[t['id']]
            options, results = [], []
            maps = floors[t['floor']]['maps']
            for option, initial, name in zip(t['options'], screen_pair, ('original', 'selected')):
                expect(option['site']['xyz'] == initial['site']['xyz'] and not option['site']['failed']
                       and option['base']['points'] == initial['base']['points'] == screen_pair[0]['base']['points']
                       and option['site']['rank'] == initial['site']['rank'] == c['old_ap' if name == 'original' else 'ap']
                       and c[name + '_5cm'] == initial['metrics'], f'changed AP or geometry: {k} / {name}')
                m = c[name + '_2cm']
                base = option['base']['verdict']
                alt = option['alt']['verdict'] if option['alt'] else None
                expect(m['confirmed'] == (alt == 'pass'), f'route verdict mismatch: {k} / {name}')
                if name == 'original':
                    expect(m == old_row['metrics'] and (base, alt) == (old_row['base'], old_row['alt']),
                           f'original 2 cm replay mismatch: {k}')
                layer = fine['floors'][t['floor']]['maps'][option['map']]
                expect(layer['step'] == .02, f'wrong signal map spacing: {k}')
                results.append(dict(metrics=m, base=base, alt=alt, kind=option['kind'], reason=option['reason'],
                                    base_high=option['base']['high'], alt_high=option['alt']['high'] if option['alt'] else None,
                                    extra_m=option['alt']['length']-option['base']['length'] if option['alt'] else None,
                                    known=known(base, alt)))
                options.append(dict(option, arm=name, map=len(maps)))
                maps.append(layer)
            matched[k] = dict(t, number=o['number'], options=options,
                              transfer=dict(screen=c['selected_5cm'], old=results[0], new=results[1]))
            if t['id'] == trace['task']:
                expect(trace['manifest'] == fs['manifest'] and trace['ap'] == c['ap']
                       and results[1]['reason'] == 'radio' and trace['uncertain_receivers'] == 1,
                       'uncertain reception diagnostic mismatch')
                matched[k]['transfer']['radio'] = dict(receivers=trace['uncertain_receivers'],
                    optimistic=trace['calls'][0]['route']['cost'], conservative=trace['calls'][1]['route']['cost'])
    expect(set(matched) == eligible, '2 cm results do not cover exactly all screen hits')
    expect(sum('radio' in t['transfer'] for t in matched.values()) == 1, 'missing radio explanation')
    tasks = sorted(matched.values(), key=lambda t: t['number'])
    additions, losses, lost_known = [], [], []
    for t in tasks:
        a, b = (t['transfer'][name] for name in ('old', 'new'))
        if material(a['metrics']) != material(b['metrics']):
            (additions if material(b['metrics']) else losses).append(t['number'])
        if a['known'] and not b['known']:
            lost_known.append(t['number'])
    rows = [t['transfer']['new'] for t in tasks]
    summary = dict(stage='final', step=.02, n=len(tasks), floors=len(floors), cohort=s['n'],
        target=s['target'], screen_hits=len(eligible), screen_pin=screen[1],
        screen_material=sum(material(o['metrics']) for o in selected.values()),
        screen_known=s['counts']['selected']['known'],
        selected_hits=sum(r['metrics']['hit'] for r in rows), selected_material=sum(material(r['metrics']) for r in rows),
        selected_known=sum(r['known'] for r in rows), selected_unknown=sum(r['kind'] == 'unknown' for r in rows),
        old_hit=sum(r['metrics']['hit'] for r in old['rows']), old_material=sum(material(r['metrics']) for r in old['rows']),
        old_known=sum(known(r['base'], r['alt']) for r in old['rows']), added_material=additions, lost_material=losses,
        lost_known=lost_known, omitted=sorted(t['number'] for k, t in original.items() if k not in eligible),
        old_pin=old_pin, trace_pin=trace_pin, sources=source_refs,
        checked_subset_net_material=len(additions) - len(losses), release=False)
    expect(len(eligible) < s['target'], 'this report is for the screen that did not pass its target')
    return dict(summary=summary, tasks=tasks, floors=dict(floors))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('--screen', nargs=2, required=True, metavar=('REVIEW', 'SHA'))
    p.add_argument('--fine', nargs=2, action='append', required=True, metavar=('REVIEW', 'SHA'))
    p.add_argument('--old', nargs=2, required=True, metavar=('COHORT_JSON', 'SHA'))
    p.add_argument('--trace', nargs=2, required=True, metavar=('TRACE_JSON', 'SHA'))
    a = p.parse_args()
    pair = lambda x: (Path(x[0]), x[1])
    doc = assemble(pair(a.screen), *pair(a.old), list(map(pair, a.fine)), *pair(a.trace))
    a.output.mkdir(parents=True, exist_ok=True)
    for name, item in [('view', doc), ('summary', doc['summary'])]:
        with (a.output / (name + '.json')).open('x', encoding='utf-8') as f:
            json.dump(item, f, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            f.write('\n')
    receipt = {name: hashlib.sha256((a.output / (name + '.json')).read_bytes()).hexdigest() for name in ('view','summary')}
    with (a.output / 'manifest.json').open('x', encoding='utf-8') as f:
        json.dump(receipt, f, separators=(',', ':'))
        f.write('\n')
    render(a.output / 'view.json', a.output / 'index.html')
    print(json.dumps(doc['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
