"""CPU tests for the supplement's frozen navigation and radio geometry."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import wifinav_supp_geo as geo


class SupplementGeometry(unittest.TestCase):
    def test_candidate_pool_uses_original_ranks_and_all_six_checks(self):
        points = np.array([[0., 0., 0.], [1.299, 0., 0.], [1.30, 0., 0.],
                           [1.3001, 0., 0.], [2., .281, 0.], [3., 0., 0.],
                           [4., 0., 0.], [5., 0., 0.], [6., 0., 0.], [7., 0., 0.]])
        flags = np.ones((4, len(points)), bool)
        flags[:, 6:] = ~np.eye(4, dtype=bool)
        gaps = np.full(len(points), .03)
        gaps[5] = .031
        sites, rejected = geo.screen(points, 1, *flags, gaps, 0.)
        self.assertEqual(sites, {'1': points[0].tolist(), '3': points[2].tolist()})
        self.assertEqual(rejected, {'2': ['near_anchor'], '4': ['duplicate'], '5': ['level'],
                                    '6': ['on_map'], '7': ['ground'], '8': ['vertical'],
                                    '9': ['space'], '10': ['overhead']})

    def test_bad_or_empty_pool(self):
        for point, original in [([0., 0., 0.], 0), ([0., 0., 0.], 1), ([np.nan, 0., 0.], 1)]:
            with self.assertRaises(ValueError):
                geo.screen([point], original, *np.zeros((4, 1), bool), np.zeros(1), 0.)

    def test_export_preserves_mask_and_adds_only_vertical_offsets(self):
        points = np.array([[4., -1., 2.], [4.02, -1., 2.]])
        mask = np.array([True, False])
        record = dict(n=2, anchor='10', sites={'2': [1., 0., 4.], '10': [2., .2, 1.],
                                              '20': [9., 8., 7.]})
        data = geo.arrays(record, dict(usable_sites=['10', '2']), points, mask)
        np.testing.assert_array_equal(data['sites'], ['2', '10'])
        np.testing.assert_array_equal(data['valid'], mask)
        np.testing.assert_allclose(data['xyz'], [[4., -.4, 2.], [4.02, -.4, 2.]])
        np.testing.assert_allclose(data['tx'], [[1., 1.6, 4.], [2., 1.8, 1.]])
        self.assertEqual(str(data['anchor']), '10')
        for ids, valid in [(['10', '10'], mask), (['2'], mask), (['10', '77'], mask),
                           (['10'], mask[:1]), (['10'], mask.astype(int)), (['10'], mask & False)]:
            with self.assertRaises(ValueError):
                geo.arrays(record, dict(usable_sites=ids), points, valid)

    def test_selection_rejects_mismatched_rows_and_floors(self):
        row = dict(scene='a', task='a.L1:8', row=8, floor='a.L1', native=[[0., 2., 0.], [0., 2., 1.]])
        paths = geo.routes([row], ['a.L1'])
        np.testing.assert_array_equal(paths['a.L1']['8'], row['native'])
        for bad in [[row, row], [dict(row, row=7)], [dict(row, scene='b')],
                    [dict(row, native=[[1., 2.], [3., 4.]])], []]:
            with self.assertRaises(ValueError):
                geo.routes(bad, ['a.L1'])

    def test_grid_refuses_reserved_and_signal_excluded_scenes_before_habitat(self):
        import wifinav_grid2

        for split, reason in [('held', None), ('calibration', None), ('train', 'bad geometry')]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                rec = dict(scene='a', partition=split, signal_label_exclusion=reason)
                source = root/'manifest.json'
                geo.save(source, dict(split='train', scenes=[rec], signal_label_exclusions={}))
                with patch.dict(wifinav_grid2.PINS, train=('.', geo.digest(source))):
                    with self.assertRaisesRegex(ValueError, 'not an eligible training scene'):
                        geo.grid(root, root/'out', ['a.L1'])


if __name__ == '__main__':
    unittest.main()
