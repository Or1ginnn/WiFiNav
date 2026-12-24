"""Evaluate a paired carrier-phase diagnostic without updating any official labels."""
from pathlib import Path
import json
import sys

import numpy as np

from wifinav_recovery import peak


def group_summary(samples):
    records = [r['compare'] for r in samples if r['compare'] is not None]
    assert len(records) == len(samples)
    old, new, aligned, reference, err, err_old = [
        np.asarray([r[k] for r in records])
        for k in ('legacy', 'with_fc', 'offset_only', 'from_cir', 'new_rel', 'old_rel')]
    frozen = np.asarray([r['frozen'] for r in samples])
    # Paired CPU estimates use one common collection of rays. The archived
    # GPU field is a separate check, not the left arm of this comparison.
    delta = np.abs(new-old)
    assert np.isfinite(delta).all()
    assert np.max(np.abs(aligned-old)) < .001
    assert np.max(np.abs(new-reference)) < .003
    assert np.max(err) < .001
    return dict(n=len(samples), median_dB=float(np.median(delta)), p95_dB=float(np.percentile(delta, 95)),
                maximum_dB=float(delta.max()), over3=int((delta > 3).sum()),
                strong_to_weak=int(((old >= -75) & (new < -75)).sum()),
                weak_to_strong=int(((old < -75) & (new >= -75)).sum()),
                cir_error_max=float(abs(new-reference).max()), cfr_rel_max=float(err.max()),
                cfr_old_rel_median=float(np.median(err_old)),
                backend_over_01=int((abs(frozen-old) > .1).sum()), backend_max=float(abs(frozen-old).max()))


def analyze(folder):
    data = [json.loads(z) for z in (folder/'probe.jsonl').read_text().splitlines()]
    detail = [json.loads(z) for z in (folder/'transect.jsonl').read_text().splitlines()]
    assert len(data) == 653 and len(detail) == 281
    stats = {}
    for group, n in (('uniform',480), ('threshold',160), ('audit13',13)):
        s = [r for r in data if r['group'] == group]
        assert len(s) == n and len({(v['name'],v['index']) for v in s}) == n
        stats[group] = group_summary(s)
    name = 'QaLdnwvtxbs.L1:16'
    case = next(c for c in json.loads((folder.parent/'gallery10/source.json').read_text())['cases']
                if c['name'] == name)
    path = json.loads((folder.parent/'sensitivity/power.json').read_text())['rows'][name]['alt']
    match = json.loads((folder.parent/'sensitivity/probe.json').read_text())
    assert match['field'] == case['pins']['field']
    xy = np.asarray(path['xy'])
    cells = np.rint(((xy[1:]+xy[:-1])*.5-case['origin'])/.02).astype(int)
    ds = np.diff(path['meters'])
    db = np.asarray(path['db'])
    assert abs(peak(xy,db < -75,ds)-case['paths']['alt']['peak']) < 1e-7
    tests = []
    for budget in (200000, 1000000, 2000000):
        probes = [r for r in detail if r['group']=='audit13' and r['rays']==budget]
        assert len(probes) == 13 and all(r['name']==name for r in probes)
        np.testing.assert_allclose([r['frozen'] for r in probes], match['frozen'], rtol=0, atol=1.e-8)
        row = dict(budget=budget)
        for arm in ('legacy', 'with_fc', 'from_cir', 'incoherent'):
            z = db.copy()
            values = [r['compare'][arm] for r in probes[7:]]
            for cell, value, p in zip(match['grid'][7:], values, probes[7:]):
                mask = (cells == cell).all(axis=1)
                assert mask.any() and np.max(abs(db[mask]-p['frozen'])) < 1e-8
                z[mask] = value
            row[arm] = dict(values=values, peak=peak(xy,z < -75,ds))
        tests.append(row)
    sections = {}
    for budget in (200000, 1000000):
        points = [r for r in detail if r['group']=='transect' and r['rays']==budget]
        assert [r['mm'] for r in points] == list(range(-60,61))
        sections[budget] = [r['compare'] for r in points]
    return dict(stats=stats, tests=tests, sections=sections)


if __name__ == '__main__':
    output = Path(sys.argv[1])
    result = analyze(output)
    (output/'review.json').write_text(json.dumps(result, allow_nan=False, indent=2))
    print(json.dumps(result['stats'], indent=2))
    for row in result['tests']:
        print(row['budget'], [row[k]['peak'] for k in ('legacy','with_fc','from_cir','incoherent')])
    if '--html' in sys.argv:
        source = Path(__file__).with_suffix('.html.in').read_text()
        (output/'index.html').write_text(source.replace('@@DATA@@',json.dumps(result, allow_nan=False)))
