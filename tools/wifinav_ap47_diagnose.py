"""Verify the fixed-pair stress test, combine example 08 probes and report descriptive counts."""
import json
import re
from pathlib import Path
import sys

import numpy as np
import wifinav_recovery as rec


def summarize(folder):
    data = json.loads((folder/'power.json').read_text())
    q = json.loads((folder/'probe.json').read_text())
    ridges = json.loads((folder/'ridges.json').read_text())
    rows = data['rows']
    assert len(rows) == 453 and len(ridges) == 10 and data['total'] == 805
    stats = {}
    for key in next(iter(rows.values()))['alt']['scores']:
        v = np.array([[row[arm]['scores'][key] for arm in ('base', 'alt')] for row in rows.values()])
        weak, peak = v[:, :, 0], v[:, :, 1]
        saved = weak[:, 0]-weak[:, 1]
        passed = peak <= 2+rec.EPS
        gain = passed[:, 1] & (~passed[:, 0] | (saved >= .5-1.e-9))
        stats[key] = dict(base_pass=int(passed[:, 0].sum()), alt_pass=int(passed[:, 1].sum()),
                          retained=int(gain.sum()), median_saved=float(np.median(saved)))
    assert stats['raw']['retained'] == 453 and stats['raw']['base_pass'] == 278
    failures = np.array([[r['alt']['scores'][k][1] > 2+rec.EPS for k in ('xp','xm','zp','zm')]
                         for r in rows.values()])
    eligible = sum(r['alt']['interior'] for r in rows.values())/sum(r['alt']['length'] for r in rows.values())
    out = dict(stats=stats, any_shift=int(failures.any(axis=1).sum()), all_shifts=int(failures.all(axis=1).sum()),
               eligible=eligible, maps_20cm=sum(bool(r['within_4cm']['spans_20cm']) for r in ridges.values()))
    focus = 'QaLdnwvtxbs.L1:16'
    field = next(c for c in json.loads((folder.parent/'gallery10/source.json').read_text())['cases']
                 if c['name'] == focus)
    assert q['field'] == field['pins']['field'] and not any(q['unresolved'])
    route = rows[focus]['alt']
    xy, m, v = (np.asarray(route[k]) for k in ('xy','meters','db'))
    ix = np.rint(((xy[:-1]+xy[1:])*.5-field['origin'])/.02).astype(int)
    assert abs(rec.peak(xy,v < -75,np.diff(m))-route['scores']['raw'][1]) < 1e-7
    patches = {}
    for budget, run in q['runs'].items():
        # The 453-route sensitivity study holds the original, offset-only model fixed.
        values = np.array([r['legacy_db'] if 'model' in q else r['db'] for r in run])
        if budget == '200000':
            np.testing.assert_allclose(values, q['frozen'], atol=.001, rtol=0)
        assert run[3]['seq'] == [q['specular']]
        temp = v.copy()
        for k in range(7, 13):
            mask = (ix == q['grid'][k]).all(axis=1)
            assert mask.any() and np.allclose(v[mask], q['frozen'][k], atol=1e-8, rtol=0)
            temp[mask] = values[k]
        patches[budget] = dict(peak=float(rec.peak(xy, temp < -75, np.diff(m))),
                               changes=int(np.sum((temp < -75) != (v < -75))),
                               crossed_cells=int(np.sum(values[7:] < -75)))
    out.update(example08=route['scores'], patches=patches)
    return out


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    report = summarize(directory)
    if '--html' in sys.argv[2:]:
        gallery = (directory.parent/'gallery10/index.html').read_text()
        payload = re.search(r'<script id="payload" type="application/json">(.*?)</script>', gallery)
        case = json.loads(payload[1])['cases'][7]
        source = json.loads((directory/'probe.json').read_text())
        channel = json.loads((directory/'channel.json').read_text())
        assert case['pins']['field'] == channel['field'] == source['field']
        bundle = dict(c=case, q=source, s=report, error=channel['max_error_db'])
        html = Path(__file__).with_suffix('.html.in').read_text()
        data = json.dumps(bundle, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
        (directory/'index.html').write_text(html.replace('@@INPUT@@', data))
    print(json.dumps(report, indent=2, allow_nan=False))
