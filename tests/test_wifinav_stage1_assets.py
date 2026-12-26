"""Check stage-one export without proprietary scene files or the navigation solver."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from scipy.spatial import cKDTree

import wifinav_stage1_assets as assets


class TestStage1Assets(unittest.TestCase):
    def test_assignments_must_match_frozen_menu(self):
        menu = [(0, 15, -1, 0), (0, 15, 1, 9)]
        self.assertEqual(assets.assignment('A@15', ['A', 'B'], menu), ([0], [15]))
        for label in ['A@3', 'B@9+A@15', 'A@15+A@9', 'A@15+C@9']:
            with self.subTest(label=label), self.assertRaises(ValueError):
                assets.assignment(label, ['A', 'B'], menu)

    def test_dual_replay_keeps_flagged_cell_but_excludes_unused_site(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ('choice', 'fine', 'fields', 'inputs'):
                (folder/name).mkdir()
            key = 'test.L1'
            grid = np.array([[0, 0, 0], [.02, 0, 0], [.04, 0, 0]], float)
            inp = dict(grid=folder/'rx.npy', sha='grid',
                       sites={'A': [0., 0., 0.], 'C': [0., 1., 0.]})
            np.save(inp['grid'], grid)
            choice = folder/'choice/test.L1.json'
            choice.write_text('{}')
            np.savez(folder/'fine/test.L1.npz', probes=192, choice_sha=assets.digest(choice))
            header = dict(sites=['A', 'B', 'C'], field_sha='field', graph_sha='graph', source='source')
            data = (grid, None, {'1': (np.array([[.045, 0., 0.]]), None, np.array([0, 3]))})
            gains = np.array([[-46, -50, -55], [np.nan]*3, [-60, -65, -70]])
            floor = (header, inp, cKDTree(grid[:, ::2]), data, gains, np.array([True, False, True]),
                     [(0, 15, 2, 9)])
            with patch.object(assets, 'checked_floor', return_value=floor):
                _, info, tasks = assets.export_floor(
                    (folder, folder, folder, folder, key, {'1': ('A@15+C@9', .045)}))
            self.assertEqual(info['sites'], ['A', 'C'])
            self.assertEqual(tasks[0]['samples'], 3)
            self.assertEqual(tasks[0]['valid_samples'], 2)
            with np.load(folder/tasks[0]['file']) as z, np.load(folder/info['file']) as f:
                np.testing.assert_array_equal(f['xyz'][:, 1], [.6, .6, .6])
                np.testing.assert_array_equal(z['tx'][:, 1], [1.6, 2.6])
                np.testing.assert_array_equal(z['trend'], [[-31, -51], [-35, -56], [-40, -61]])
                np.testing.assert_array_equal(z['trend'], f['gains'][z['slots']][:, z['grid']].T + z['powers'])
                np.testing.assert_allclose(z['step'], .015)
                np.testing.assert_array_equal(z['valid'], [True, False, True])
                np.testing.assert_array_equal(z['route'], [0, 0, 0])

    def test_bad_length(self):
        with self.assertRaisesRegex(ValueError, 'length mismatch'):
            assets.coordinates(np.array([[0., 0., 0.], [.1, 0., 0.]]), None, None, None, None, .2)

    def test_reject_stale_table(self):
        with TemporaryDirectory() as tmp:
            w = Path(tmp)
            (w/'report').mkdir()
            (w/'report/tasks.csv').write_text('task,assigned\n')
            with self.assertRaisesRegex(ValueError, 'assignment table'):
                assets.main(w, w, w, w/'assets', 1)
            self.assertFalse((w/'assets').exists())


if __name__ == '__main__':
    unittest.main()
