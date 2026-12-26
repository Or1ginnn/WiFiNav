import tempfile
import unittest
from pathlib import Path

import numpy as np

from wifinav_joint_hw import PINS, blocked, cross_file, fit, metrics, power, predict, run


class JointHardwareTest(unittest.TestCase):
    def test_mean_linear_power_both_chains_without_int16_overflow(self):
        iq = np.array([[[30000, 0]], [[0, -4000]]], np.int16)
        self.assertAlmostEqual(power(iq), 10*np.log10((30000**2+4000**2)/2))
        self.assertAlmostEqual(power(iq), power(iq[:, None, :, ::-1]))
        iq[0] = 0
        with self.assertRaises(ValueError):
            power(iq)
        with self.assertRaises(ValueError):
            power(iq[:1])

    def test_mode_calibration(self):
        train = np.array([[0, 42, -40, 1, 0], [1, 42, -61, 2, 0]])
        pred = predict(fit(train), np.array([1, 0]), np.array([41, 40]))
        np.testing.assert_allclose(pred['raw_offset'], [-62, -42])
        np.testing.assert_allclose(pred['constant'], [-61, -40])

    def test_blocked_no_holdout_or_guard_leakage(self):
        rows = np.repeat([[0., 44., -35., 1., 80.]], 100, axis=0)
        rows[60:70, 2] = -110
        rows[70:, 2] = -77
        rep = blocked(rows)
        self.assertEqual((rep['guard_rows'], rep['result']['test']['n']), (10, 30))
        self.assertEqual(rep['result']['raw_offset']['mae'], 42.)
        self.assertEqual(rep['result']['raw_offset']['fn'], 30)
        rows[60:, 2] = -40
        self.assertEqual(blocked(rows)['result']['params'], rep['result']['params'])

    def test_cross_file_and_strict_weak_boundary(self):
        a = np.array([[0, 44., -35, 1, 2]])
        b = np.repeat([[0, 44., -78, 1, 3]], 3, axis=0)
        rep = cross_file(a, b)['raw_offset']
        self.assertEqual((rep['mae'], rep['fp'], rep['fn']), (43, 1, 3))
        m = metrics(np.array([-75., -76.]), np.array([-76., -75.]))
        self.assertEqual((m['tp'], m['fp'], m['fn']), (0, 1, 1))

    def test_wrong_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / next(iter(PINS))
            first.parent.mkdir()
            first.write_bytes(b'unpinned')
            with self.assertRaisesRegex(ValueError, 'wrong fixture'):
                run(root)


if __name__ == '__main__':
    unittest.main()
