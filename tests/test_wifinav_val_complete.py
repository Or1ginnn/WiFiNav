import unittest
import numpy as np
from wifinav_val_complete import priority, batches, control_block


class CompletionTests(unittest.TestCase):
    def test_control_uses_block_id_instead_of_absolute_offset(self):
        ids = np.array([36,398,399,400,820])
        np.testing.assert_array_equal(control_block(ids),[398,399,400])

    def test_priority_does_not_cherry_pick_power(self):
        self.assertEqual(priority(-103., -45., np.nan, np.nan, -71.), 1)
        self.assertEqual(priority(np.nan, -92., np.nan, np.nan, -50.), 2)
        self.assertEqual(priority(np.nan, np.nan, np.nan, np.nan, -165.), 5)
        with self.assertRaises(ValueError):
            priority(np.nan, np.nan, np.nan, np.nan, np.nan)

    def test_sparse_blocks_preserve_original_receiver_order(self):
        ids = np.r_[5, 119:185, 257, 367, 610]
        groups = list(batches(ids))
        np.testing.assert_array_equal(np.concatenate(groups), ids)
        for g in groups:
            self.assertTrue(0 < len(g) <= 16)
            self.assertEqual(g[0]//128, g[-1]//128)
