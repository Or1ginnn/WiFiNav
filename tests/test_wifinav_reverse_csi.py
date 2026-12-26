"""Checks for the ESPARGOS reciprocal geometry adapter."""
import unittest
from unittest.mock import patch

import numpy as np

import wifinav_ap_phase_pilot as pilot
import wifinav_motion_rssi as motion
import wifinav_reverse_csi as reverse


class ReverseCSI(unittest.TestCase):
    def test_ranges(self):
        for name, total in reverse.FILES.items():
            off = reverse.bursts(name)
            self.assertEqual(len(off), 32)
            self.assertGreater(off[0]*reverse.STRIDE, reverse.PREFIX)
            self.assertTrue(np.all(np.diff(off) > 16))
            self.assertLessEqual(off[-1]+16, total)

    def test_disjoint_tracks(self):
        self.assertFalse(set(reverse.FILES) & set(reverse.HOLDOUT))
        self.assertEqual(len(reverse.HOLDOUT), 9)
        self.assertNotIn('361210', reverse.HOLDOUT)
        for name, total in reverse.HOLDOUT.items():
            off = reverse.bursts(name)
            self.assertEqual(len(off), 32)
            self.assertTrue(np.all(np.diff(off) > 16))
            self.assertLessEqual(off[-1]+16, total)

    def test_masked_crc32c(self):
        value = np.frombuffer(b'123456789', dtype=np.uint8)[None]
        expected = 0xE3069283  # standard CRC32C check vector
        masked = ((expected >> 15 | expected << 17) + 0xA282EAD8) & 0xFFFFFFFF
        self.assertEqual(reverse.checksum(value).item(), masked)

    def test_bad_record(self):
        with self.assertRaises(ValueError):
            reverse.records(b'')
        with self.assertRaises(ValueError):
            reverse.records((reverse.STRIDE-16).to_bytes(8, 'little')+bytes(reverse.STRIDE-8))

    def test_shared_peak(self):
        shift = np.array([-2.3, .5, 1.5])
        h = np.exp(.17j*np.arange(117))[None, None]*np.ones((3, 2, 1))
        h[:, 1] *= np.exp(1j*shift)[:, None]
        np.testing.assert_allclose(reverse.early(h), np.exp(1j*shift), atol=1e-10)

    def test_reciprocal_los(self):
        before = (pilot.K, pilot.DZ, motion.FS1)
        x = np.linspace(-2., 2., 48)
        pos = np.column_stack((x, np.sin(2*x), np.zeros(len(x))))
        axis = np.array([1., 0.])
        fixed = np.array([.3, -2., .2])
        elements = np.array([fixed-[.03, 0, 0], fixed+[.03, 0, 0]])
        d = np.linalg.norm(pos[:, None]-elements, axis=-1)
        f = reverse.FC + 312500.*np.arange(-58, 59)
        h = np.exp(-2j*np.pi*f*d[:, :, None]/pilot.C)

        def evaluate(_, holdout, controls):
            self.assertFalse(holdout)
            return reverse.estimate(pos, h, -50.-20*np.log10(d), axis, controls)

        with patch.object(reverse, 'evaluate', evaluate), patch.object(reverse, 'CENTER', None):
            est = reverse.run(None)
            extended = reverse.run(None, controls=True)
        self.assertEqual(est['joint'], extended['joint'])
        self.assertIn('narrow_prior', extended)
        np.testing.assert_allclose(est['joint'], fixed[:2], atol=.1)
        self.assertEqual(before, (pilot.K, pilot.DZ, motion.FS1))


if __name__ == '__main__':
    unittest.main()
