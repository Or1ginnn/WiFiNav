import unittest
from types import SimpleNamespace

import numpy as np

from wifinav_radio_fast import columns, slots
from wifinav_radio_speed import compare, ordered, sample


class OfflinePowerTest(unittest.TestCase):
    def test_reconstruct_original_receiver_slots(self):
        self.assertEqual(slots([1,2,3], 7), [0,1,2])
        self.assertEqual(slots([1,2,3], 6), [0,1,0])
        self.assertEqual(slots([3,3,2,1,1], 5), [0,0,0,0,1])
        with self.assertRaises(ValueError):
            slots([5], 5)

    def test_atomic_scatter_reversal(self):
        rx = np.array([1,0,1])
        scatter = np.array([1,0,0])
        x = columns(rx, scatter, (2,2))
        self.assertEqual([row.tolist() for row in x], [[0],[1,0]])
        for bad in ([1,0,1], [2,0,0], [0,1,1]):
            with self.assertRaises(ValueError):
                columns(rx, np.array(bad), (2,2))
        t = np.array([[[4,0]],[[6,5]]])
        dense = SimpleNamespace(_rx_ind=rx, _path_ind=scatter, valid=t>0,
            a=[t[:,None,:,None,:]]*2, theta_r=t, phi_r=t, tau=t,
            interactions=t[None], vertices=t[None,...,None])
        out = ordered(dense)
        for v in (out.tau, out.a[0], out.interactions, out.vertices):
            self.assertEqual(v.ravel().tolist(), [4,0,5,6])

    def test_sampling_paired_and_unique(self):
        chosen = sample(1961, 8615)
        self.assertEqual(len(set(chosen)), 320)
        np.testing.assert_array_equal(chosen, sample(1961, 8615))
        self.assertTrue((np.diff(chosen.reshape(-1,16))==1).all())

    def test_detect_flips_and_unresolved(self):
        a = np.array([[np.nan,0],[-75.,1],[-67.001,2],[-85.,3]])
        b = np.array([[-90.,1],[-75.001,1],[-67.,2],[-84.,3]])
        result = compare(a,b)
        self.assertEqual(result["missing_change"],1)
        self.assertEqual(result["path_change"],1)
        self.assertEqual(result["flips"],[1,1,1])
        self.assertEqual(result["above_001"],1)
