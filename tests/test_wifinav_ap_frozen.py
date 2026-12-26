import unittest
from unittest.mock import patch
import numpy as np
from wifinav_ap_frozen import estimate, motion, radio, verify


class FrozenTests(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(verify()['reference']['joint']['n'], 1847)

    def test_adapter(self):
        x = np.array([[0., 0.], [.1, .2], [.2, .2]])
        h = np.ones((3, 2, 242), complex)
        h[:, 1] *= 1j
        args = x, np.zeros(3), np.arange(3.), np.full(3, -52.), h
        opts = dict(center_hz=5210000000, bandwidth_hz=80000000,
                    bins=radio.BINS, baseline_m=.027)
        with patch.object(motion, 'solve', return_value=np.arange(18).reshape(9, 2)) as solve:
            np.testing.assert_equal(estimate(*args, **opts), [16, 17])
            self.assertEqual(len(solve.call_args.args), 5)
            np.testing.assert_allclose(solve.call_args.args[2], 1j)
        for change in [dict(bins=radio.BINS[::-1]), dict(center_hz=5220000000),
                       dict(baseline_m=.06)]:
            with self.assertRaises(ValueError):
                estimate(*args, **(opts | change))
