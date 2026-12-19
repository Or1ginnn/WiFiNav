"""Render a standalone local review from the compact task-level AP results."""

import argparse
import json
from pathlib import Path


def render(input_path, output_path):
    with input_path.open(encoding='utf-8') as f:
        doc = json.load(f)
    floors, tasks = doc['floors'], doc['tasks']
    ids = set()
    for t in tasks:
        k = t['floor']
        key = t.get('id', f"{k}:{t['row']}")
        maps = floors[k]['maps']
        options, selected = t['options'], t.get('selected')
        if key in ids or not options or (selected is not None and not 0 <= selected < len(options)):
            raise ValueError(f'invalid or duplicate task: {key}')
        for option in options:
            slot = option.get('map')
            if slot is not None and not 0 <= slot < len(maps):
                raise ValueError(f'invalid signal map reference: {key}, {slot}')
        ids.add(key)
    data = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    template = Path(__file__).with_suffix('.html.in').read_text(encoding='utf-8')
    if template.count('@@DATA@@') != 1:
        raise ValueError('invalid report template')
    with output_path.open('x', encoding='utf-8') as f:
        f.write(template.replace('@@DATA@@', data))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['local'])
    p.add_argument('input', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    render(a.input, a.output)


if __name__ == '__main__':
    main()
