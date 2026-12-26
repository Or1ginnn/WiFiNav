"""Compare channel stability at the 7,205 frozen pilot links, all APs included."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from wifinav_ax210 import profile
from wifinav_joint import synth
from wifinav_joint_audit import phase_delta, stats


REPORTS = Path('runtime/reports')
# Folder, scene rotation, seed, saved packet reference if available.
RUNS = {
    'fixed': (False, 86, 'packets'),
    'rotfixed': (True, 86, 'packets90'),
    'turnfixed': (True, 86, None),
    'seedfixed': (False, 187, None),
}
RAYS = 200_000
BATCH = 16


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def read(file):
    with np.load(file, allow_pickle=False) as archive:
        return dict(archive)


def check_trace(name, z, base, source, n, radio):
    rotate, seed, _ = RUNS[name]
    expected = dict(source=source, seed=seed, rotate=rotate, rays=RAYS, batch=BATCH,
                    carrier=radio['center_hz'], quality=base['quality'], faces=base['faces'])
    for k, v in expected.items():
        if not np.array_equal(z[k], v):
            raise ValueError(f'{name}: inconsistent {k}')
    # A repair attempt need not find a path. Do not equate through with valid.
    through, batches = z['through'], z['batches']
    if (through.dtype != np.bool_ or through.shape != (n,) or
            np.any((batches < 1) | (batches > BATCH)) or batches.sum() != through.sum()):
        raise ValueError(f'{name}: inconsistent repair mask or batch sizes')


def check_saved(file, packet):
    """Check the archived positions and original observations against a fresh synthesis."""
    with np.load(file, allow_pickle=False) as archive:
        for k in ('task', 'source', 'quality', 'trace_seed', 'rays', 'rotated', 'profile', 'bins',
                  'tx', 'rx', 'sites', 'powers', 'trend', 'grid', 's', 'step', 'route',
                  'edge_start', 'edge_end', 'paths', 'through', 'valid'):
            if not np.array_equal(archive[k], packet[k]):
                raise ValueError(f'{file}: inconsistent {k}')
        for k in ('baseline_yaw', 'raw_dbm', 'aligned_dbm', 'raw_csi', 'csi'):
            # Keep the complex tolerance relative, including for very weak channels.
            rtol, atol = (1e-6, 0.) if k.endswith('csi') else (0., 1e-8)
            if (archive[k].shape != packet[k].shape or
                    not np.allclose(archive[k], packet[k], rtol=rtol, atol=atol, equal_nan=True)):
                raise ValueError(f'{file}: replay mismatch for {k}')


def replay(joint, stage, item, radio):
    file = item['task'].split(':')[0] + '.npz'
    inp = joint/'inputs'/file
    if digest(inp) != item['sha256']:
        raise ValueError(f'{file}: bad pilot input hash')
    x = read(inp)
    if (x['task'] != item['task'] or x['trend'].size != item['links'] or
            any(not np.array_equal(x[k], item[k]) for k in ('tx', 'sites', 'powers'))):
        raise ValueError(f'{file}: pilot mismatch')
    packets, hashes = {}, {}
    for name, (_, _, saved) in RUNS.items():
        path = (joint if saved else stage)/name/file
        hashes[name] = digest(path)
        if name == 'turnfixed' and hashes[name] == hashes['rotfixed']:
            raise ValueError(f'{file}: reused the old rotated archive')
        z = read(path)
        if name == 'fixed':
            base = z
        check_trace(name, z, base, item['sha256'], item['links'], radio)
        packet = synth(x, z, radio)
        if saved:
            check_saved(joint/saved/file, packet)
        packets[name] = packet
    return packets, hashes


def differences(packets):
    """Flatten each [position, AP] array in the same order after synthesis."""
    ref = packets['fixed']
    rows = {}
    for name, p in packets.items():
        fields = dict(valid=p['valid'], through=p['through'])
        if name != 'fixed':
            fields.update(phase_deg=phase_delta(ref['csi'], p['csi']),
                          raw_db=ref['raw_dbm'] - p['raw_dbm'],
                          aligned_db=ref['aligned_dbm'] - p['aligned_dbm'])
        rows[name] = {k: a.ravel() for k, a in fields.items()}
    return rows


def distribution(row, mask):
    out = dict(links=int(mask.sum()))
    for k in ('phase_deg', 'raw_db', 'aligned_db'):
        values = row[k][mask]
        out[k] = stats(values)
        if k == 'phase_deg':
            # Zero inter-chain correlation has no direction. Keep its absence visible.
            out[k]['undefined'] = out['links'] - out[k]['n']
            for threshold in (30, 45, 90):
                out[k][f'gt{threshold}'] = int((np.abs(values) > threshold).sum())
        elif out[k]['n'] != out['links']:
            raise ValueError('nonfinite power on a valid link')
    return out


def summarize(floors):
    rows = {name: {k: np.concatenate([f[name][k] for f in floors]) for k in floors[0][name]}
            for name in RUNS}
    ref = rows['fixed']
    common = np.logical_and.reduce([r['valid'] for r in rows.values()])
    primary = common & ~np.logical_or.reduce([r['through'] for r in rows.values()])
    counts, pairs = {}, {}
    for name, row in rows.items():
        valid, through = row['valid'], row['through']
        counts[name] = dict(valid=int(valid.sum()), through=int(through.sum()),
                            primary_valid=int((valid & ~through).sum()),
                            repaired_valid=int((valid & through).sum()),
                            valid_changed=int((valid != ref['valid']).sum()),
                            through_changed=int((through != ref['through']).sum()))
        if name != 'fixed':
            pairs[name] = dict(paired=distribution(row, valid & ref['valid']),
                               common=distribution(row, common),
                               common_primary=distribution(row, primary))
    return dict(links=int(common.size), common_valid=int(common.sum()),
                common_primary=int(primary.sum()), counts=counts, vs_fixed=pairs)


def compare(joint, stage):
    manifest = joint/'inputs/manifest.json'
    pilot = json.loads(manifest.read_bytes())['pilot']
    if len({item['task'].split(':')[0] for item in pilot}) != 10 or len(pilot) != 10 or (
            sum(item['links'] for item in pilot) != 7205):
        raise ValueError('expected the ten-floor 7,205-link pilot')
    radio = profile()
    floors, sources = [], {}
    for item in pilot:
        packets, hashes = replay(joint, stage, item, radio)
        floors.append(differences(packets))
        sources[item['task']] = dict(input=item['sha256'], **hashes)
    return dict(**summarize(floors), manifest_sha256=digest(manifest), trace_sha256=sources,
                carrier_hz=radio['center_hz'], rays=RAYS, batch=BATCH,
                runs={k: dict(rotate=r, seed=s) for k, (r, s, _) in RUNS.items()},
                note='turnfixed uses the co-rotating launch directions per the launch log. '
                     'The trace format records scene rotation only. through marks repair attempts.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('joint', type=Path, nargs='?', default=REPORTS/'wifinav_joint_20261226')
    parser.add_argument('stage', type=Path, nargs='?', default=REPORTS/'wifinav_stage1_20261226')
    args = parser.parse_args()
    result = compare(args.joint, args.stage)
    output = args.stage/'compare.json'
    temp = output.with_suffix('.json.partial')
    temp.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
    temp.replace(output)
    print(output, result['links'], result['common_valid'], result['counts'])
