"""Regression tests for the WSR receive format and the held-out comparison."""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import wifinav_wsr_probe as wsr


def packet():
    buf = bytearray(230)
    buf[8:20] = bytes([3, 1, 40, 0, 30, 129, 45, 24, 192, 0, 1, 1])
    struct.pack_into('<II', buf, 20, 1234, 500000)
    buf[28:34] = bytes.fromhex(wsr.MACS[2])
    bits = 0
    for j in range(30):
        block = bytes([128+j, 127-j, 72, 16, 31, 64])
        bits |= int.from_bytes(block, 'little') << (51*j+3)
    buf[38:] = bits.to_bytes(192, 'little')
    return b'\x00\xe7\xbb' + buf


class WsrProbeTest(unittest.TestCase):
    def test_signed_iq_and_agc(self):
        t, tx, r, h, tail, primary = wsr.decode(packet()*2 + packet()[:90])
        np.testing.assert_equal(t, [1234.5, 1234.5])
        np.testing.assert_equal(tx, [2, 2])
        np.testing.assert_allclose(r, 10*np.log10(11000)-89)
        np.testing.assert_equal(h[1], np.arange(30)-128+1j*(127-np.arange(30)))
        self.assertEqual((tail, primary), (90, 2))

    def test_reject_mismatches(self):
        for i in (0, 11, 18, 19, 22, 31):
            pkt = bytearray(packet())
            pkt[i] ^= 1
            with self.assertRaises(ValueError):
                wsr.decode(pkt)

    def test_gaps_and_reversal(self):
        pose = np.array([[3., 4, 1, 1], [1., 0, 1, 1], [1.01, 1., 1, 1]])
        ok, xyz, inside, reversed_rows = wsr.align(pose, np.array([0., 1.005, 2., 4.]))
        self.assertEqual((inside, reversed_rows), (2, 1))
        np.testing.assert_equal(ok, [False, True, False, False])
        np.testing.assert_allclose(xyz[1], [.5, 1., 1.])

    def test_linear_phase_and_gain(self):
        h = (2. + np.cos(np.arange(30)))*np.exp(.4j*np.arange(30)**2)
        h = np.tile(h, (wsr.N, 1))
        other = 8*h*np.exp(.5j+1.3j*wsr.TONES)
        m = wsr.metrics(wsr.power(h), h, other, -20*np.log10(8.))
        for k in ['mae_db', 'phase_mae_deg', 'tone_mae_db']:
            self.assertLess(m[k], 1e-10)
        self.assertGreater(m['phase_n'], 0)

    def test_zero_bins_are_excluded(self):
        h = np.ones((wsr.N, 30), complex)
        meas = h.copy()
        meas[0, 0] = 0
        m = wsr.metrics(wsr.power(h), meas, h, 0.)
        self.assertEqual(m['tones_n'], wsr.N*30-1)
        self.assertEqual(m['phase_n'], wsr.curvature(h).size-1)

    def test_scene_hash(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/'scenes').mkdir()
            (root/'method').mkdir()
            cfg = dict(offset_hz=wsr.F.tolist(), fc_hz=wsr.FC)
            (root/'scenes/A2.json').write_text(json.dumps(cfg))
            np.savez(root/'method/A2.npz', scene_sha256='wrong')
            with self.assertRaisesRegex(ValueError, 'wrong scene'):
                wsr.verified(root, 'A2', 'method')


if __name__ == '__main__':
    unittest.main()
