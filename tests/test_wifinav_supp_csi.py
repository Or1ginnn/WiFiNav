"""CPU-only supplement checks, including independent complex reconstruction."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import wifinav_supp_csi as csi
from wifinav_stage1_batch import read, save_npz, write_json
from wifinav_scene_quality import sha, load


PROFILE = dict(schema='wifinav.stage1.v1', center_hz=5210000000, probes=192,
               grid_m=.02, tx_height_m=1.6, rx_height_m=.6)


def fixture(root, old):
    """One synthetic floor, two APs, four samples, two kinds of exclusions."""
    for p in (old/'assets', root/'assets/inputs', root/'assets/fields', root/'quality'):
        p.mkdir(parents=True)
    write_json(old/'assets/manifest.json', dict(**PROFILE, floors={'val.L1': {}},
               tasks=[dict(task=f'val.L1:{i}') for i in range(944)]))
    floor = 'new.L1'
    ids = [str(i) for i in range(56)]
    q = root/'quality'
    sites = ['1', '2']
    powers = [9, 15]
    tx = np.array([[0., 1.6, 0.], [1., 1.6, 0.]])
    grid = np.zeros((4, 3))
    grid[:, 0] = np.arange(4)*.02 + .01
    grid_file = root/'grid.npy'
    np.save(grid_file, grid)
    files = {'data/scene_datasets/hm3d_v0.2/train/000-new/new.' + suffix: 'test'
             for suffix in ('basis.glb', 'semantic.glb', 'semantic.txt')}
    record = dict(sites={'1': [0, 0, 0], '2': [1, 0, 0]}, grid=str(grid_file),
                  sha=sha(grid_file), files=files)
    write_json(q/'input.json', {floor: record})
    pin = sha(q/'input.json')
    write_json(q/'new.json', dict(scene='new', input_sha=pin, exclude=[], patch=0, files=files))
    decision = dict(kept=ids, excluded={}, usable_sites=sites)
    write_json(q/'quality.json', dict(input_sha=pin, blocked_scenes={}, repairs={},
                                      decisions={floor: decision}))
    valid = np.array([1, 0, 1, 1], bool)
    save_npz(q/'valid_cells.npz', {floor: valid})
    write_json(q/'valid_cells.json', dict(quality_sha=sha(q/'quality.json'),
                                          mask_sha=sha(q/'valid_cells.npz')))
    mask_sha = sha(q/'valid_cells.json')
    supplement = [dict(task=f'new.L1:{tid}', source_split='train') for tid in ids]
    write_json(root/'selection.json', dict(tasks=supplement))
    val = [dict(task=f'val.L1:{i}', source_split='val') for i in range(944)] + supplement
    (root/'val1000.jsonl').write_text(''.join(json.dumps(t) + '\n' for t in val))
    write_json(root/'split_index.json', dict(selection_sha=sha(root/'selection.json'),
               outputs={'val1000.jsonl': sha(root/'val1000.jsonl')}))
    write_json(root/'assign.json', {t['task']: dict(sites=sites, powers=powers, slots=[0, 1],
               tx=tx.tolist(), floor=floor) for t in supplement})
    write_json(root/'rssi-plan.json', dict(reference_sha=sha(old/'assets/manifest.json'),
               selection_sha=sha(root/'selection.json'), mask_sha=mask_sha,
               quality_sha=sha(q/'quality.json'), assign_sha=sha(root/'assign.json')))
    common = dict(sites=sites, tx=tx.tolist(), center_hz=PROFILE['center_hz'])
    field = 'fields/new.L1.npz'
    xyz = grid + [0., .6, 0.]
    gains = np.array([[-75., -80., -68., -69.], [-72., -67., -74., -75.]])
    save_npz(root/'assets'/field, dict(**common, floor=floor, probes=192, xyz=xyz,
                                      valid=valid, gains=gains, mask_sha=mask_sha,
                                      source_sha=sha(root/'rssi-plan.json')))
    info = dict(file=field, sites=sites, tx=tx.tolist(), sha256=sha(root/'assets'/field))
    exact = np.array([1, 1, 0, 1], bool)
    inputs = dict(**common, field_sha=info['sha256'], rx=xyz, powers=powers, slots=[0, 1],
                  edge_start=xyz-[.01, 0., 0.], edge_end=xyz+[.01, 0., 0.],
                  valid=valid, grid=np.arange(4), grid_delta=np.zeros(4), trend=gains.T+powers,
                  step=np.full(4, .02), s=xyz[:, 0], route=np.zeros(4))
    tasks = []
    for tid in ids:
        task = floor + ':' + tid
        filename = 'inputs/new.L1_' + tid + '.npz'
        save_npz(root/'assets'/filename, dict(**inputs, task=task))
        tasks.append(dict(task=task, floor=floor, sites=sites, powers=powers, slots=[0, 1],
                          tx=tx.tolist(), file=filename, sha256=sha(root/'assets'/filename),
                          samples=4, links=8, valid_samples=3, length_m=.08))
    m = dict(**PROFILE, tasks=tasks, floors={floor: info}, source=dict(mask_sha=mask_sha),
             total=dict(tasks=56, samples=224, links=448))
    write_json(root/'assets/manifest.json', m)
    save_npz(root/'support.npz', {t['task']: exact for t in tasks})
    counts, _ = csi.summarize(valid, exact, inputs['step'], 2)
    report = dict(manifest_sha=sha(root/'assets/manifest.json'), support_sha=sha(root/'support.npz'),
                  grid_mask_sha=mask_sha, tasks=56, counts={k: 56*v for k, v in counts.items()})
    write_json(root/'support.json', report)


def channel(root, b, t, unresolved=False):
    """Bypass the GPU only. Exercise the original synthesis, audit and NPZ I/O."""
    x = b.load_x(root, t)
    counts = np.tile(x['valid'].astype(int), 2)
    if unresolved:
        counts[-1] = 0
    z = dict(source=t['sha256'], quality=b.QUALITY, support_sha=b.SUPPORT, seed=b.SEED,
             rays=b.RAYS, carrier=PROFILE['center_hz'], rotate=False, through=np.zeros(8, bool),
             offsets=np.r_[0, counts.cumsum()], taps=np.array([[.0001, .0001, 1.e-8, 1., .9]]*sum(counts)))
    d = b.packet(x, z)
    check = dict(task=t['task'], source=t['sha256'], counts=b.audit(d, t))
    for name, values in [('packets', d), ('taps', z)]:
        path = root/name/Path(t['file']).name
        save_npz(path, values)
        check[name] = sha(path)
    write_json(root/'checks'/path.with_suffix('.json').name, check)


class Supplement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.base = Path(tmp.name)/'new', Path(tmp.name)/'old'
        fixture(self.root, self.base)
        self.enterContext(patch.object(csi.original, 'ASSETS', sha(self.base/'assets/manifest.json')))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_complete_requires_all_eligible_links_and_valid_replay(self):
        root = self.root
        m, pins = csi.inspect(root, self.base)
        self.assertEqual(pins['counts']['both_valid_links'], 224)
        self.assertEqual(pins['counts']['either_missing_links'], 224)
        csi.freeze(root, pins)
        b = csi.for_supplement(csi.original, pins)
        self.assertNotEqual(csi.original.ASSETS, b.ASSETS)
        self.assertNotEqual(csi.verifier.SUPPORT, b.SUPPORT)
        for sub in ('packets', 'taps', 'checks'):
            (root/sub).mkdir()
        for t in m['tasks'][:-1]:
            channel(root, b, t)
        self.assertEqual(csi.verify(root, m, pins, 'status')['pending'], 1)
        with self.assertRaises(SystemExit):
            csi.verify(root, m, pins, 'final')
        last = m['tasks'][-1]
        channel(root, b, last, unresolved=True)
        with self.assertRaises(SystemExit):
            csi.verify(root, m, pins, 'final')
        report = load(root/'final.json')['summary']
        self.assertEqual((report['verified'], report['counts']['unresolved']), (56, 1))
        channel(root, b, last)
        report = csi.verify(root, m, pins, 'final')
        self.assertTrue(report['complete'])
        self.assertLess(report['max_errors']['csi_max_rel_l2'], 1e-6)
        # An equally powerful phase flip defeats a power-only check.
        name = Path(last['file']).name
        path = root/'packets'/name
        d = read(path)
        for key in ('csi', 'raw_csi'):
            d[key][0, 0] *= -1
        save_npz(path, d)
        receipt = root/'checks'/Path(name).with_suffix('.json')
        write_json(receipt, dict(load(receipt), packets=sha(path)))
        with self.assertRaises(SystemExit):
            csi.verify(root, m, pins, 'final')
        summary = load(root/'final.json')['summary']
        self.assertEqual(summary['verified'], 55)
        self.assertIn('complex reconstruction', summary['errors'][0]['error'])

    def test_duplicate_or_overlapping_tasks_and_changed_input_rejected(self):
        m, pins = csi.inspect(self.root, self.base)
        old = load(self.base/'assets/manifest.json')
        with self.assertRaisesRegex(ValueError, 'overlap'):
            csi.cohort(dict(old, floors={'new.L2': {}}), m)
        m['tasks'][0]['task'] = m['tasks'][1]['task']
        with self.assertRaisesRegex(ValueError, 'distinct'):
            csi.cohort(old, m)
        csi.freeze(self.root, pins)
        with self.assertRaisesRegex(ValueError, 'frozen inputs'):
            csi.freeze(self.root, dict(pins, support_sha='changed'))
        report = load(self.root/'support.json')
        report['counts']['both_valid_links'] += 1
        write_json(self.root/'support.json', report)
        with self.assertRaisesRegex(ValueError, 'denominators'):
            csi.inspect(self.root, self.base)

    def test_ap_assignment_and_split_are_frozen_before_tracing(self):
        m, pins = csi.inspect(self.root, self.base)
        old = load(self.base/'assets/manifest.json')
        m['tasks'][0]['powers'].reverse()
        with self.assertRaisesRegex(ValueError, 'AP assignments'):
            csi.check_lineage(self.root, old, m, pins)
        with (self.root/'val1000.jsonl').open('a') as stream:
            stream.write('{}\n')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            csi.inspect(self.root, self.base)


class Scheduling(unittest.TestCase):
    def test_wait_and_take_only_the_first_available_card(self):
        # Fake the server commands and worker. No GPU, project locks or SSH.
        controller = Path(csi.__file__).with_name('wifinav_supp_run.sh')
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)/'WiFiNav/runtime'
            x = tree/'diagnostics/wifinav_stage1_20261226.0JMYED8s'
            y = tree/'diagnostics/isolated'
            code = tree/'diagnostics/wifinav_task_ap_20261220_expand02/code'
            for p in (code, x, tree/'queue', y/'assets', y/'quality'):
                p.mkdir(parents=True)
            for p in (x/'queue.lock', x/'auxiliary.lock', y/'assets/manifest.json',
                      y/'support.json', y/'quality/quality.json'):
                p.write_text('test')
            (code/'wifinav_ap_extend.sh').write_text('''R="$HOME/test_runner"
sha256sum() { return 0; }
sleep() { echo waiting; }
flock() {
    if [[ "$2" = 6 && ! -e "$HOME/waited" ]]; then touch "$HOME/waited"; return 1; fi
    if [[ "$2" = 9 && "$card" = 1 && "$CARD" = 2 ]]; then return 1; fi
    return 0
}
nvidia-smi() {
    if [[ "$2" = 3 ]]; then exit 99; fi
    case "$3" in
        --query-gpu=memory.used)
            if [[ "$2" = 0 && "$CARD" = 2 ]]; then echo 64; else echo 0; fi ;;
        --query-compute-apps=pid)
            if [[ "$2" = 1 && "$CARD" = 0 ]]; then echo 5555; fi ;;
        --query-gpu=uuid) echo "GPU-$2" ;;
        *) exit 98 ;;
    esac
}
''')
            runner = Path(tmp)/'test_runner'
            runner.write_text('#!/usr/bin/env bash\necho "$7:$CUDA_VISIBLE_DEVICES" >> "$HOME/log"\n')
            runner.chmod(0o755)
            for n in range(3):
                (Path(tmp)/'waited').unlink(missing_ok=True)
                log = Path(tmp)/'log'
                log.unlink(missing_ok=True)
                result = subprocess.run(['bash', controller, y, 'run'], check=True, timeout=5,
                                        env=dict(os.environ, HOME=tmp, CARD=str(n)),
                                        capture_output=True, text=True)
                self.assertIn('waiting', result.stdout)
                self.assertEqual(log.read_text().splitlines(), ['status:', f'worker:GPU-{n}', 'final:'])
