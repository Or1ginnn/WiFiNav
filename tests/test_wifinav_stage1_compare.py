import hashlib
from pathlib import Path
import tempfile
import unittest

import numpy as np

from wifinav_ax210 import profile
from wifinav_joint import synth
from wifinav_stage1_compare import RUNS, differences, replay, summarize


class ComparisonTests(unittest.TestCase):
    def test_wrapped_phase_and_zero_correlation(self):
        def packet(angle):
            h = np.ones((2, 1, 2, 1, 2), complex)
            h[0, 0, 1] = np.exp(1j * np.deg2rad(angle))
            h[1, 0, 1, 0] = [1, -1]
            return dict(csi=h, valid=np.ones((2, 1), bool), through=np.zeros((2, 1), bool),
                        raw_dbm=np.zeros((2, 1)), aligned_dbm=np.zeros((2, 1)))

        packets = {name: packet(179 if name == 'fixed' else -179) for name in RUNS}
        result = summarize([differences(packets)])
        phase = result['vs_fixed']['turnfixed']['common']['phase_deg']
        self.assertEqual((phase['n'], phase['undefined']), (1, 1))
        self.assertAlmostEqual(phase['mae'], 2.)

    def test_distinct_masks_and_strict_tail_counts(self):
        rows = {name: dict(valid=np.ones(4, bool), through=np.zeros(4, bool),
                           phase_deg=np.array([-91., 90., -10., 0.]),
                           raw_db=np.array([3., 3.1, -4., 0.]),
                           aligned_db=np.array([-4., 0., 0., 0.])) for name in RUNS}
        rows['seedfixed']['valid'][3] = False
        rows['seedfixed']['through'][3] = True  # Unsuccessful repair
        rows['turnfixed']['through'][1] = True
        result = summarize([rows])
        self.assertEqual((result['links'], result['common_valid'], result['common_primary']), (4, 3, 2))
        self.assertEqual(result['counts']['seedfixed']['repaired_valid'], 0)
        self.assertEqual(result['counts']['turnfixed']['through_changed'], 1)
        pair = result['vs_fixed']['rotfixed']
        self.assertEqual(pair['paired']['links'], 4)
        self.assertEqual(pair['common']['phase_deg']['gt90'], 1)
        self.assertEqual(pair['common']['raw_db']['gt3'], 2)
        self.assertEqual(pair['common_primary']['raw_db']['gt3'], 1)
        self.assertEqual(pair['common_primary']['aligned_db']['mae'], 2.)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = 'scene.L1.npz'
        self.radio = profile()
        self.x = dict(task='scene.L1:1', tx=np.array([[0., 1., 0.]]), sites=['2'], powers=[9],
                      rx=np.array([[0., 0., 0.], [.1, 0., 0.]]), grid=[1, 2],
                      route=np.array([0, 1]), s=np.array([.01, .01]), step=[.02, .02],
                      edge_start=np.zeros((2, 3)), edge_end=np.array([[.02, 0, 0]]*2),
                      trend=np.array([[-60.], [-62.]]))
        source = self.save('inputs', self.x)
        self.item = dict(task=self.x['task'], tx=self.x['tx'], sites=['2'], powers=[9],
                         links=2, sha256=hashlib.sha256(source.read_bytes()).hexdigest())
        for name, (rotate, seed, saved) in RUNS.items():
            z = dict(source=self.item['sha256'], quality='qa', faces=[1, 2, 3],
                     rays=200000, seed=seed, rotate=rotate, batch=16, carrier=self.radio['center_hz'],
                     offsets=np.array([0, 1, 2]), through=np.zeros(2, bool), batches=np.array([]),
                     taps=np.array([[1., 0., 1e-8, 1., rotate*np.pi/2]]*2), elapsed=len(name))
            if name == 'turnfixed':
                self.turn = z
            self.save(name, z)
            if saved:
                self.save(saved, synth(self.x, z, self.radio))

    def save(self, folder, data):
        path = self.root/folder/self.file
        path.parent.mkdir(exist_ok=True)
        np.savez(path, **data)
        return path

    def run_replay(self):
        return replay(self.root, self.root, self.item, self.radio)

    def test_all_four_syntheses(self):
        packets, hashes = self.run_replay()
        self.assertEqual(len(set(hashes.values())), 4)
        pair = summarize([differences(packets)])['vs_fixed']['turnfixed']['common']
        self.assertAlmostEqual(pair['phase_deg']['maximum'], 0., places=5)

    def test_reject_wrong_run(self):
        for k, v in dict(source='other', quality='edited', faces=[2, 2, 3], rays=100000, seed=187,
                         batch=1, carrier=5_200_000_000, rotate=False, batches=[1]).items():
            with self.subTest(key=k), self.assertRaises(ValueError):
                self.save('turnfixed', {**self.turn, k: v})
                self.run_replay()

    def test_saved_positions_and_old_rotation_must_match(self):
        path = self.root/'packets90'/self.file
        with np.load(path) as archive:
            packet = dict(archive)
        for k in ('rx', 'csi'):
            self.save('packets90', {**packet, k: packet[k] + .01})
            with self.assertRaisesRegex(ValueError, k):
                self.run_replay()

    def test_reject_duplicate_rotated_archive(self):
        (self.root/'turnfixed'/self.file).write_bytes((self.root/'rotfixed'/self.file).read_bytes())
        with self.assertRaisesRegex(ValueError, 'reused'):
            self.run_replay()
