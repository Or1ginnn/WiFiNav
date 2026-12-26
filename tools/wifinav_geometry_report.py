"""Build an offline comparison from local aggregate evidence and held-out walks."""
import csv
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import sys


def extract(root):
    def read(name):
        return json.loads((root/name).read_text())
    sweep = read('survey/sweep.json')
    mask = read('survey/valid_cells.json')
    quality = read('survey/quality.json')
    if (sweep['quality_sha'] != sha256((root/'survey/quality.json').read_bytes()).hexdigest()
            or mask['quality_sha'] != sweep['quality_sha'] or len(sweep['layouts']) != 63
            or sweep['routes'] != quality['totals']['kept']):
        raise ValueError('inconsistent experiments')
    traces = defaultdict(list)
    with (root/'walk/profile.csv').open() as file:
        for row in csv.DictReader(file):
            k = row['route'],row['radio']
            x,y = float(row['x']),float(row['y'])
            values = [float(row[key] or 'nan') for key in ('measured','shared_six_local','residual_local')]
            traces[k].append([x,y,*[round(v,3) if math.isfinite(v) else None for v in values]])
    profiles = []
    for row in read('walk/routes.json'):
        k = row['route'],row['ap']
        trace = traces[k]
        points = []
        distance = 0.
        for i,p in enumerate(trace):
            if i:
                distance += math.dist(p[:2],trace[i-1][:2])
            points.append([round(distance,3),*p[2:]])
        profiles.append(dict(name=' · '.join(k), points=points,
                             lengths=[row[s]['longest_m'] for s in ('measured','shared_six_local','residual_local')],
                             weak=row['measured']['weak_segments_m']))
    first = next(i for i,p in enumerate(profiles) if p['name']=='Nexus4_Test1 · Localization1-5G')
    walk = read('walk/summary.json')['overall']
    campus = read('campus_ensemble/summary.json')['pooled']
    radio = read('mlp/summary.json')['overall']
    if len(profiles) != 25 or sum(p[1] is not None for r in profiles for p in r['points']) != walk['n']:
        raise ValueError('missing profiles')
    return dict(layouts=sweep['layouts'], profiles=profiles, first=first,
                campus=[campus[m] for m in ['physics','mlp_xy_probes']],
                radio=[radio[m] for m in ['turn_slope','direct']],
                walk=[{key:walk[key][m] for key in ['routes','pairs','points']}
                      for m in ('shared_six_local','residual_local')])


def render(root):
    data = extract(root)
    markup = Path(__file__).with_suffix('.html.in').read_text()
    (root/'index.html').write_text(markup.replace('__DATA__',json.dumps(data, allow_nan=False).replace('</','<\\/')))
    with (root/'layouts.csv').open('w',newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['A_dbm','B_dbm','C_dbm','trials','weak_over_2m','fraction','weak_length_m','handoffs'])
        for code,row in data['layouts'].items():
            writer.writerow([*[int(code[i:i+2]) or 'off' for i in (0,2,4)],row['n'],row['over2'],
                             row['over2']/row['n'],row['weak_m'],row['handoffs']])


if __name__ == '__main__':
    render(Path(sys.argv[1]))
