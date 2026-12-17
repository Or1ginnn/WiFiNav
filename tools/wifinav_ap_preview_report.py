"""Assemble the interactive review locally. Do not embed signal values from layout A."""
import base64
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image
from scipy.spatial.distance import pdist
from wifinav_ap_preview import KEYS, PIN, PROBE, STEP, HEIGHT


def read(path, pin):
    blob = path.read_bytes()
    assert hashlib.sha256(blob).hexdigest() == pin
    return json.loads(blob)


def render(sites, out):
    r = Path('runtime/diagnostics')
    data = json.loads(sites.read_bytes())
    bg = read(r/'val2_20261217_qa/val.json', '69cda870776c6929c462a7eaa2883f88ff1a69d25e62ef846c4a0a4f050accd5')
    routes = read(r/'wifinav_detour_20261217/evidence02.json', PROBE)
    assert data['manifest'] == bg['meta']['signal'] == PIN and data['probe'] == PROBE
    assert data['height'] == HEIGHT and tuple(data['floors']) == KEYS
    rows, result = [], []
    for key, f in data['floors'].items():
        m = bg['floors'][key]
        points = f['points']
        assert points[0]['xyz'] == m['ap'] and all(not a['failed'] for a in points)
        xz = np.array([a['xyz'][::2] for a in points])
        assert 2 <= len(points) <= 16 and pdist(xz).min() >= 1.30-1e-5
        assert np.allclose(np.linalg.norm(xz-xz[0], axis=1), [p['distance'] for p in points])
        w, h = m['size']
        mask = np.frombuffer(gzip.decompress(base64.b64decode(m['grid'])), '<u2').reshape(h,w)>0
        assert mask.sum() == m['count']
        for x, z in np.rint((xz-m['origin'])/STEP).astype(int):
            assert 0 <= x < w and 0 <= z < h and mask[max(0,z-1):z+2,max(0,x-1):x+2].any()
        buf = io.BytesIO()
        Image.fromarray(np.where(mask[:,:,None], [236,245,241,255], [0,0,0,0]).astype('uint8')).save(buf,'PNG')
        pairs = []
        for run in routes['floors'][key]['runs']:
            example, = [e for e in run['examples'] if e['label']=='same']
            a, b = example['base'], example['other']
            assert a['path'][::len(a['path'])-1] == b['path'][::len(b['path'])-1]
            pairs.append(dict(pair=example['pair'], paths=[a['path'],b['path']], lengths=[a['length'],b['length']]))
        for i, p in enumerate(points):
            x, y, z = p['xyz']
            rows.append([key,'原 AP' if not i else f'新 {i:02}',p['rank'],x,y,z,round(y+HEIGHT,5),round(p['distance'],4)])
        result.append(dict(key=key,points=points,total=f['total'],passing=f['passing'],
                           pairs=pairs,texture=m['texture'],mask=base64.b64encode(buf.getvalue()).decode(),
                           origin=m['origin'],size=m['size']))
    template = Path(__file__).with_suffix('.html').read_text()
    html = template.replace('__DATA__',json.dumps(result, allow_nan=False).replace('<',r'\u003c'))
    out.mkdir(exist_ok=False, parents=True)
    (out/'index.html').write_text(html, encoding='utf-8')
    with (out/'sites.csv').open('w', encoding='utf-8-sig', newline='') as file:
        csv.writer(file).writerows([['楼层','图上编号','原池序号','X_m','地面Y_m','Z_m','发射Y_m','距原位_m'],*rows])


if __name__ == '__main__':
    render(*map(Path, sys.argv[1:]))
