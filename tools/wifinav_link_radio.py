"""Full 2 cm A/B radio trial. APs fixed by map nominations before any task scoring."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import time
import numpy as np

from wifinav_hand import PICKS, KEEP, PIN, SOURCE
from wifinav_hand_review import HAND
from wifinav_dense_examples import read, NAV
from wifinav_dense_radio import inputs, FIRST, compute, archive, validate, ranges, grouping
from wifinav_dense_check import FULL, block, field
from wifinav_trade import SRC, SPEC
from wifinav_grid2 import load, checked, write, commit, digest

NOM = SRC.parent/'wifinav_hand_20261217/run01'


def jobs():
    orig = load(checked(SOURCE/'fresh/plan.json', PIN))
    hand = load(checked(NOM/'fresh/plan.json', HAND))
    assert hand['geo'] == orig['geo']
    for key in sorted(set(PICKS) | set(KEEP)):
        _, z = read(SRC, key)
        base, = [j for j in orig['jobs'] if j['key'] == key and j['j'] == 0]
        yield dict(job=base, n=len(z['xyz']), arm='A', reuse=key == FIRST)
        if key in PICKS:
            pick, = [j for j in hand['jobs'] if j['key'] == key and j['site']['index'] == PICKS[key][0][0]]
            assert pick['site'] != base['site']
            yield dict(job=pick, n=len(z['xyz']), arm='B', reuse=False)


def prepare(out):
    batch = sorted(jobs(), key=lambda x: (x['n'], x['arm']))
    assert len(batch) == 16
    out.mkdir()
    write(out/'plan.json', dict(commit=commit(), code=digest(Path(__file__)), nav=NAV,
          source=PIN, hand=HAND, full=FULL, spec=SPEC, jobs=batch))
    print(digest(out/'plan.json'), sum(x['n'] for x in batch if not x['reuse']))


def run(out):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    cfg = load(out/'plan.json')
    pin = digest(out/'plan.json')
    assert cfg['commit'] == commit() and cfg['code'] == digest(Path(__file__))
    assert cfg['jobs'] == sorted(jobs(), key=lambda x: (x['n'], x['arm']))
    initialize()
    for j, entry in enumerate(cfg['jobs']):
        if entry['reuse']:
            continue
        job = entry['job']
        key = job['key']
        _, g, fid, _ = inputs(key)
        _, z = read(SRC, key)
        xyz = z['xyz']
        g['floors'][fid]['candidates'] = [job['site']]
        with TemporaryDirectory(dir=out) as tmp, grouping('pair'):
            world, structure = make_scene(g, Path(tmp))
            for a, b in ranges(len(xyz)):
                folder = out/f'{j}_{a}'
                try:
                    folder.mkdir()
                except FileExistsError:
                    continue
                start = time.monotonic()
                arrays, stats = compute(world, g, fid, xyz[a:b])
                counts = validate(arrays, b-a)
                sha = archive(folder/'rx.npz', **arrays)
                elapsed = time.monotonic()-start
                write(folder/'done.json', dict(plan=pin, sha=sha, job=job, start=a, end=b,
                      counts=counts, stats=stats, gpu=os.environ['CUDA_VISIBLE_DEVICES'], seconds=elapsed))
                print(j, a, b, counts['uncertain'], round(elapsed, 2), flush=True)
            del world, structure


def collect(out, j, z):
    cfg = load(out/'plan.json')
    entry = cfg['jobs'][j]
    assert cfg['nav'] == NAV and cfg['hand'] == HAND and cfg['source'] == PIN
    assert entry['n'] == len(z['xyz'])
    if entry['reuse']:
        return field(SRC, entry['job'], z)
    pin = digest(out/'plan.json')
    rows = [block(out/f'{j}_{a}', pin, dict(job=entry['job'], start=a, end=b))
            for a, b in ranges(entry['n'])]
    db, u, hashes = zip(*rows)
    assert len(np.concatenate(db)) == entry['n']
    return np.concatenate(db), np.concatenate(u), hashes


if __name__ == '__main__':
    {'prepare': prepare, 'run': run}[sys.argv[1]](Path(sys.argv[2]))
