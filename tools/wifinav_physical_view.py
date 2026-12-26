"""Create the offline AP layout report after validating the full paired cohort."""
import csv
from itertools import product
import json
from pathlib import Path
import sys

COLUMNS = ('code A B C active n strict rescued saved changed same over budget loop '
           'masked base_over raw_strict').split()


def load(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != COLUMNS:
            raise ValueError('unexpected layout columns')
        rows = []
        for record in reader:
            key = record['code']
            row = {k:int(record[k]) for k in COLUMNS[1:]}
            values = [row[k] for k in 'ABC']
            if (None in record or key != ''.join(f'{v:02d}' for v in values)
                    or row['active'] != sum(v>0 for v in values) or row['n'] != 944
                    or any(v<0 or v>944 for v in row.values())
                    or row['strict'] != row['rescued']+row['saved']
                    or sum(row[k] for k in ('changed','same','over','budget','loop')) != 944
                    or not row['strict'] <= row['raw_strict'] <= row['changed']
                    or row['rescued'] > row['base_over']):
                raise ValueError(f'inconsistent layout {key}')
            rows.append(dict(code=key,**row))
    required = {''.join(v) for v in product(('00','09','15','21'),repeat=3)}-{'000000'}
    if len(rows)!=63 or {r['code'] for r in rows}!=required:
        raise ValueError('expected a complete 63-layout sweep')
    return sorted(rows,key=lambda r:(-r['strict'],r['code']))


def render(folder):
    rows = load(folder/'layouts.csv')
    template = Path(__file__).with_suffix('.html.in').read_text(encoding='utf-8')
    select = json.loads((folder/'selection.json').read_text())
    if any(s['n']!=944 or not (s['best_1']<=s['best_2']<=s['best_3']<=s['any_task']<=944)
           for s in select.values()):
        raise ValueError('selection coverage')
    diag = json.loads((folder/'diagnosis.json').read_text())
    if (sum(diag.get(k,0) for k in ('no_weak','no_change','improvement','deviation','quality','strict'))!=944
            or diag['strict']!=select['all']['any_task']):
        raise ValueError('invalid task diagnostics')
    template = template.replace('__DIAG__',json.dumps(diag))
    template = template.replace('__CHOICES__',json.dumps(select))
    (folder/'index.html').write_text(template.replace('__LAYOUTS__',json.dumps(rows)),
                                     encoding='utf-8')


if __name__ == '__main__':
    render(Path(sys.argv[1]))
