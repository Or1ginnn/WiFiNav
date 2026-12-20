"""Check and pool the fixed 3 x 2 GPU replay receipts, excluding both warmups."""
import argparse
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path

INPUTS = [
    ('y9hTuugGdiq.L3', 1024, 0, 'f808618a85bd0adca18bcc8c3c1c24232868f56c68a70274dc3532d7c2c87912'),
    ('bCPU9suPUw9.L3', 1024, 23, '4097118f8cd5b8f9f7e2d42a1b3a3f4529491630acde0103f56f2d9c3bdd7848'),
    ('MHPLjHsuG27.L1', 6144, 107, '149878f7200315d34dbb3f70316e3ca34ec337cf8528421b2d7841946a9f027b'),
]
SOURCE = '96bdaabc616b735e20d8140484020d1796d3c559'
DRIVER = '38cd87735ea2973c9ba2aa7c5dfd1cc1527bc0b2986709921520350eb8d570e1'
EQUAL = dict(diff={}, max_db=0., flips={'-75': 0, '-67': 0})


def require(ok, what):
    if not ok:
        raise ValueError(what)


def pool(pairs):
    a = sum(p['base'] for p in pairs)
    b = sum(p['compact'] for p in pairs)
    return dict(base_s=a, compact_s=b, speed=a/b, saved_fraction=1-b/a)


def check(raw):
    lines = raw.decode().splitlines()
    if lines and lines[0].startswith('gpu '):
        lines = lines[1:]
    records = iter(map(json.loads, lines))

    def take(**fields):
        record = next(records, None)
        require(isinstance(record, dict) and all(record.get(k) == v for k, v in fields.items()),
                f'missing or inconsistent record {fields}')
        return record

    opts = dict(backend='gpu', cases=[0, 1, 2], points=1024, rounds=2, offset=0)
    header = take(version=SOURCE, driver=DRIVER, options=opts)
    require(header['device'].startswith('GPU-') and ',' not in header['device'], 'GPU')
    rows = []
    for i, (floor, start, hard, pin) in enumerate(INPUTS):
        take(case=i, floor=floor, start=start, source=pin, n=1024, difficult=hard)
        for name in ('base', 'compact'):
            take(warmup=i, name=name)
        common = None
        for rep in range(2):
            row = dict(floor=floor, rep=rep)
            order = ('base', 'compact') if (i+rep) % 2 == 0 else ('compact', 'base')
            for name in order:
                r = take(case=i, rep=rep, name=name, archive=EQUAL)
                counts = r['counts']
                require(counts['n'] == 1024 and counts['hard'] == hard, 'points')
                stats = counts, r['stats']
                require(common is None or stats == common, 'changed workload')
                common = stats
                t = r['seconds']
                require(isfinite(t) and t > 0, 'time')
                row[name] = t
            speed = take(case=i, rep=rep, comparison=EQUAL)['speed']
            require(isclose(speed, row['base']/row['compact'], rel_tol=1e-10), 'ratio')
            rows.append(row)
    take(done=True)
    require(not list(records), 'extra results')
    return dict(log=sha256(raw).hexdigest(), distinct_points=1024*len(INPUTS),
                per_floor={k: pool([r for r in rows if r['floor'] == k]) for k, *_ in INPUTS},
                per_round=[pool([r for r in rows if r['rep'] == n]) for n in range(2)],
                combined=pool(rows))


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('log', type=Path)
    print(json.dumps(check(cli.parse_args().log.read_bytes()), indent=2))
