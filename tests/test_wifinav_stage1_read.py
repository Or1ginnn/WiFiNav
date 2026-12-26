import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from wifinav_stage1_read import describe, read_sample


class StageOneReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'sample.npz'
        valid = np.array([[1, 1], [0, 0], [1, 0]], bool)
        h = np.full((3, 2, 2, 1, 242), np.nan + 1j*np.nan, np.complex64)
        h[valid] = 1.e-4
        h[0, 0, 1] *= 1j
        h[0, 1, 1] *= -1j
        h[2, 0, 1, 0, 121:] *= -1  # Zero inter-chain correlation
        self.data = dict(task='a.L1:0', tx=np.arange(6).reshape(2, 3), powers=[9, 21],
                         sites=['28', '65'], center_hz=5210000000, bins=np.r_[-122:-1, 2:123],
                         rx=np.arange(9).reshape(3, 3), s=[.01, .03, .05], baseline_yaw=np.zeros(3),
                         grid_valid=[True, False, True], support_valid=[True]*3,
                         geometry_valid=[True, False, True], valid=valid, csi=h,
                         trend=[[-70, -60], [np.nan, np.nan], [-70, -60]],
                         aligned_dbm=np.where(valid, [-71, -59], np.nan), paths=2*valid,
                         through=np.zeros_like(valid), caution=~valid, correction_db=np.zeros((3, 2)),
                         large_correction=np.zeros_like(valid), single_path=np.zeros_like(valid))
        np.savez(self.path, **self.data)

    def test_order_receiver_axis_and_phase_sign(self):
        s = read_sample(self.path)
        np.testing.assert_array_equal(s['csi'], self.data['csi'][0])
        np.testing.assert_allclose(s['phase_deg'], [90., -90.])
        d = describe(s)
        self.assertEqual([a['site'] for a in d['aps']], ['28', '65'])
        self.assertEqual(d['csi_shape'], [2, 2, 1, 242])
        self.assertEqual(d['aps'][1]['aligned_dbm'], -59)

    def test_geometry_gap_missing_link_and_undefined_phase(self):
        gap, partial = [describe(read_sample(self.path, i)) for i in (1, 2)]
        json.dumps([gap, partial], allow_nan=False)
        self.assertIsNone(gap['aps'][0]['trend_dbm'])
        self.assertIsNone(gap['aps'][0]['aligned_dbm'])
        self.assertIsNone(partial['aps'][0]['phase_rx1_minus_rx0_deg'])
        self.assertEqual(partial['aps'][0]['aligned_dbm'], -71)
        self.assertIsNone(partial['aps'][1]['aligned_dbm'])
        self.assertEqual(partial['aps'][1]['trend_dbm'], -60)

    def test_out_of_range_and_power_mismatch(self):
        for index in (-1, 3):
            with self.assertRaises(IndexError):
                read_sample(self.path, index)
        self.data['aligned_dbm'][0, 1] += 1.
        np.savez(self.path, **self.data)
        with self.assertRaisesRegex(ValueError, 'power'):
            read_sample(self.path)
