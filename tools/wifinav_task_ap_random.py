"""Build a distinct seeded random AP control for the frozen 1,000-task Val inventory."""
import argparse
from pathlib import Path
import math

from wifinav_grid2 import checked, commit, digest, load, write
from wifinav_position import sources
from wifinav_position_bound import SITES
from wifinav_swap_compare import ORIGINAL, PRE
from wifinav_task_ap_assignment import location, reserve_random
from wifinav_val_complete import BASE

SEED = 'wifinav-task-ap-v1'
DISTANCE = 1.3


def build(protocol, out):
    p = load(protocol)
    source, _ = sources()
    expected = {k: sorted(map(str, x['rows'])) for k, x in source.items()}
    if p['base'] != ORIGINAL or p['floors'] != expected or sum(map(len, expected.values())) != 1000:
        raise ValueError('expected the frozen full Val source row inventory')
    audit = load(checked(PRE/'sites01/sites.json', SITES))['floors']
    floors = {}
    for floor, rows in expected.items():
        scene, fid = floor.split('.')
        rec = audit[floor]
        pool = load(checked(BASE/(scene+'.pool.json'), rec['pool']))['floors'][fid]['candidates']
        original = rec['points'][0]
        assert original['xyz'] == source[floor]['ap'] == pool[original['rank']-1]['xyz']
        excluded = set()
        for v in rec['rejected']:
            assert v['failed'] and v['xyz'] == pool[v['rank']-1]['xyz']
            excluded.add(v['rank'])
        assert len(pool) == rec['total'] and len(pool)-len(excluded) == rec['passing']
        ids, xyz = [], []
        ox, _, oz = original['xyz']
        for i, site in enumerate(pool):
            x, _, z = point = site['xyz']
            if i+1 not in excluded and math.hypot(x-ox, z-oz) >= DISTANCE:
                ids.append(i)
                xyz.append(point)
        picks = reserve_random(floor, rows, ids, xyz, SEED)
        assert len({location(xyz[j]) for j in picks.values()}) == len(rows)
        floors[floor] = dict(pool=rec['pool'], original=original['xyz'],
            eligible=len(set(map(location, xyz))), receiver_points_2cm=source[floor]['n'],
            tasks={i: dict(rank=ids[j]+1, xyz=xyz[j]) for i, j in sorted(picks.items(), key=lambda p: int(p[0]))})
    report = dict(commit=commit(), protocol=digest(protocol), original=ORIGINAL, mount_audit=SITES,
        code={k: digest(Path(__file__).with_name(k)) for k in
            ('wifinav_task_ap_random.py', 'wifinav_task_ap_assignment.py')},
        seed=SEED, min_original_distance_m=DISTANCE, coordinate_key='xyz rounded to mm',
        kind='random control only, RSSI and reference routes not simulated', floors=floors,
        tasks=1000, receiver_evaluations_2cm=sum(v['receiver_points_2cm']*len(v['tasks']) for v in floors.values()))
    out.mkdir(parents=True)
    write(out/'manifest.json', report)
    print('random control', len(floors), report['tasks'], report['receiver_evaluations_2cm'],
          digest(out/'manifest.json'), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('protocol', type=Path)
    p.add_argument('out', type=Path)
    a = p.parse_args()
    build(a.protocol, a.out)
