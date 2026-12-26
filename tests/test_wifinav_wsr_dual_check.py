import unittest

import numpy as np

from wifinav_wsr_dual_check import header, position_columns
from wifinav_wsr_probe import MACS


class WSRDual(unittest.TestCase):
    def test_permutation_and_tail(self):
        group = np.zeros((2, 233), np.uint8)
        group[:, :3] = [0, 231, 187]
        q = group[:, 3:]
        q[:, 8:13] = [3, 1, 40, 15, 14]
        q[:, 15] = [24, 36]
        q[:, 16:20] = [192, 0, 1, 1]
        q[:, 28:34] = np.frombuffer(bytes.fromhex(MACS[2]), 'u1')
        _, _, perm, tail = header(group.tobytes()+b'abc')
        np.testing.assert_array_equal(perm, [[0, 2, 1], [0, 1, 2]])
        self.assertEqual(tail, 3)
        q[0, 15] = 0
        with self.assertRaises(ValueError):
            header(group.tobytes())

    def test_no_fabricated_heading(self):
        self.assertEqual(position_columns('1.,0.,-1.,2.,3.,\n'), 1)
        with self.assertRaises(ValueError):
            position_columns('1.,0.,-1.,2.,3.,0.2,\n')
