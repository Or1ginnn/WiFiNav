"""Build a scene-disjoint, project-specific 944+56 split; never edit upstream splits."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment


PAIRS = {"h1zeeAwLh9Z": "3CBBjsNkhqW", "XB4GS9ShBRE": "GGBvSFddQgs"}
INDEX = "9795b71f1692bb309d60b5772e23757e321de3cb4626c0582d21763d521d99ff"
PILOT = "fc61e47a0e685af955084c9bd418c4a13266366cffb152472b4b76261603561c"
VAL = "0300d32c73599f0815bb68f386dde94762c99cf75e1cdd1b16fc0ba323db7a5f"
CORE = "ac546fc59cee4c37fd573d233953c2aa199ac82370e29ca9732c58028097a6a3"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def encode(x):
    return json.dumps(x, sort_keys=True, allow_nan=False, separators=(',', ':')) + '\n'


def publish(path, data):
    """An existing version may be verified but never silently replaced."""
    if path.exists():
        check(path.read_text() == data, f'changed snapshot {path}')
        return
    tmp = path.with_suffix(path.suffix + '.partial')
    with tmp.open('x') as f:
        f.write(data)
    tmp.rename(path)


def match(old, pool):
    """Exact category quotas, minimum total absolute geodesic difference."""
    out = []
    for cat in sorted({x['category'] for x in old}):
        group = lambda rows: sorted((x for x in rows if x['category'] == cat),
                                    key=lambda x: x['row'])
        targets, choices = group(old), group(pool)
        check(len(targets) <= len(choices), f'insufficient {cat}')
        cost = [[abs(a['geodesic_m']-b['geodesic_m']) for b in choices] for a in targets]
        i, j = linear_sum_assignment(cost)
        for a, b in zip(i, j):
            out.append(dict(choices[b], replaces=targets[a]['task'],
                            original_m=targets[a]['geodesic_m']))
    check(len({x['task'] for x in out}) == len(old), 'duplicate or missing match')
    return out


def balanced_match(old, options, quota):
    """Allocate per-category counts across two buildings, preserving the total of each."""
    left, right = sorted(options)
    plans = {0: (0., [])}
    for cat in sorted({v['category'] for v in old}):
        targets = sorted([i for i in old if i['category'] == cat], key=lambda i: i['geodesic_m'])
        pools = [[i for i in options[src] if i['category'] == cat] for src in (left, right)]
        # Keep each missing building's category mix as close as capacity allows.
        want = sum(PAIRS[v['scene']] == left for v in targets)
        following = {}
        for k in range(max(0, len(targets)-len(pools[1])), min(len(targets), len(pools[0]))+1):
            a = sorted(targets, key=lambda i: PAIRS[i['scene']] != left)
            rows = match(a[:k], pools[0]) + match(a[k:], pools[1])
            cost = sum(abs(r['original_m']-r['geodesic_m']) for r in rows)
            for n, (prev, chosen) in plans.items():
                value = prev + 1000 * (want-k)**2 + cost
                if n+k <= quota and (n+k not in following or following[n+k][0] > value):
                    following[n+k] = (value, chosen + rows)
        plans = following
    check(quota in plans, 'infeasible two-building/category balance')
    return plans[quota][1]


def verify_parts(*groups):
    seen = set()
    for rows in groups:
        names = {x['scene'] for x in rows}
        check(not names.intersection(seen), 'scene leakage')
        check(len(rows) == len({(x['scene'], x['row']) for x in rows}), 'duplicate row')
        seen.update(names)


def build(t, b, s, x, out, data):
    pins = {}

    def read(p, expected=None, lines=False):
        pins[str(p)] = sha(p)
        check(not expected or pins[str(p)] == expected, f'wrong digest {p}')
        with p.open() as f:
            return [json.loads(line) for line in f] if lines else json.load(f)

    def episodes(split, scene, expected=None):
        p = data/split/'content'/f'{scene}.json.gz'
        pins[str(p)] = sha(p)
        check(not expected or pins[str(p)] == expected[str(p)], 'source episode file')
        with gzip.open(p) as f:
            return json.load(f)['episodes']

    def item(split, floor, row, ep):
        scene = floor.split('.')[0]
        check(ep['scene_id'].endswith('/'+scene+'.basis.glb') and
              f'/{split}/' in ep['scene_id'], 'source scene')
        d = float(ep['info']['geodesic_distance'])
        check(np.isfinite(d) and d > 0, 'distance')
        return dict(task=f'{floor}:{row}', scene=scene, floor=floor, row=row,
                    source_split=split, episode=str(ep['episode_id']),
                    category=ep['object_category'], geodesic_m=d)

    pack = t/'package03'
    index = read(pack/'index.json', INDEX)
    audit = read(t/'audit03/manifest.json', index['manifest'])
    files = {a['scene']: a['files'] for a in audit['scenes']}
    train, cal, held = (read(pack/f, index['files'][f], True) for f in
                        ('train.jsonl', 'calibration.jsonl', 'held.jsonl'))
    pilot = read(b/'run03/manifest.json', PILOT)['tasks'][:500]
    draw = read(t.parent/'wifinav_v2_train10000_route20_20261212/draw.json')['tasks']
    sample = read(pack/'sample.json')['tasks']
    prior = read(t/'inventory.json', audit['inventory_sha'])['prior']
    mix = read(t.parent/'wifinav_v2_train500_20261212/audit_mix01/manifest.json')
    reserved = set(PAIRS.values())
    check(not reserved.intersection(set(prior) | set(index['quarantine']) |
                                    {i['scene'] for i in mix['scenes']}), 'prior use')
    key = lambda a: (a['scene'], a['row'])
    blocked = {key(v) for v in pilot + sample + draw}
    original = defaultdict(list)
    for floor, f in read(s/'inventory.json', VAL)['floors'].items():
        original[floor.split('.')[0]].extend((floor, int(i)) for i in f['rows'])
    core_index = read(x/'assets/manifest.json', CORE)['tasks']
    core, isolated = [], []
    for scene, rows in sorted(original.items()):
        eps = episodes('val', scene)
        dst = isolated if scene in PAIRS else core
        dst.extend(item('val', f, i, eps[i]) for f, i in rows)
    check(len(core) == 944 and {v['task'] for v in core} ==
          {v['task'] for v in core_index}, 'core cohort')
    candidates = {}
    for scene in PAIRS.values():
        filename = scene+'.pool.json'
        pool = read(t/filename, files[scene][filename])
        eps = episodes('train', scene, pool['source_sha256'])
        options = []
        source = {i['row']: i for i in train if i['scene'] == scene}
        for a in pool['tasks']:
            row = a['source_row']
            if (scene, row) in blocked:
                continue
            ep = eps[row]
            v = item('train', scene+'.'+a['floor'], row, ep)
            check(v['category'] == a['category'] == source[row]['category'] and
                  v['episode'] == str(a['source_episode_id']) == str(source[row]['episode']) and
                  a['floor'] == source[row]['floor'] and
                  a['official_start_position'] == ep['start_position'] and
                  a['start_rotation'] == ep['start_rotation'], 'episode mismatch')
            options.append(dict(v, native=a['native']))
        candidates[scene] = options
    selected = balanced_match(isolated, candidates, 28)
    selected.sort(key=lambda v: v['task'])
    check(len(selected) == 56 and len({i['floor'] for i in selected}) == 5, 'supplement')
    check(not blocked.intersection(map(key, selected)), 'prior tasks')
    check({r['replaces'] for r in selected} == {i['task'] for i in isolated}, 'replacement')
    extra = [{k: v for k, v in i.items() if k != 'native'} for i in selected]
    val = sorted(core, key=lambda v: v['task']) + extra
    remain = [r for r in train if r['scene'] not in reserved]
    eligible = [r for r in remain if r['scene'] not in index['quarantine']]
    clean = [r for r in pilot if r['scene'] not in reserved]
    unused = [r for r in train if r['scene'] in reserved and key(r) not in set(map(key, extra))]
    verify_parts(train, cal, held, core+isolated)
    verify_parts(remain, cal, held, val)
    check(set(map(key, clean)) <= set(map(key, eligible)), 'unrecognized pilot')
    check(len(unused)+len(remain)+len(selected) == len(train), 'partition')
    check(Counter(i['category'] for i in val) == Counter(i['category'] for i in core+isolated),
          'category drift')
    counts = dict(core=len(core), supplement=len(extra), val=len(val), train=len(remain),
                  supervised=len(eligible), unused_reserved=len(unused), clean_pilot=len(clean),
                  calibration=len(cal), held=len(held), scenes=len({v['scene'] for v in val}),
                  floors=len({v['floor'] for v in val}), categories=Counter(i['category'] for i in val),
                  supplement_floors=Counter(i['floor'] for i in extra))
    check((counts['val'], counts['scenes'], counts['floors']) == (1000, 36, 75), 'size')
    meta = dict(schema='wifinav.supplement.v1', counts=counts, reserved=sorted(reserved),
                inputs=pins, distance_mae_m=float(np.mean(
                    [abs(a['geodesic_m']-a['original_m']) for a in extra])))
    out.mkdir(exist_ok=True, parents=True)
    exports = dict(val1000=val, train=remain, train_supervised=eligible,
                   pilot_clean=clean, unused_reserved=unused, isolated_val=isolated)
    for name, rows in exports.items():
        publish(out/(name+'.jsonl'), ''.join(map(encode, rows)))
    meta['outputs'] = {n+'.jsonl': sha(out/(n+'.jsonl')) for n in exports}
    publish(out/'selection.json', encode(dict(meta, tasks=selected)))
    publish(out/'split_index.json', encode(dict(meta, selection_sha=sha(out/'selection.json'))))
    print(counts, meta['distance_mae_m'], sha(out/'selection.json'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for k in ('train', 'pilot', 'inventory', 'core', 'out'):
        parser.add_argument(k, type=Path)
    parser.add_argument('--data', type=Path, default=Path('data/datasets/objectnav/hm3d/v2'))
    args = parser.parse_args()
    build(args.train, args.pilot, args.inventory, args.core, args.out, args.data)
