"""Sanity checks for the isolated physical receiver and audit reader."""
import struct
import unittest

import numpy as np

from wifinav_ax210 import C, profile, receiver, response, simulate_scan, tones
from wifinav_ax210_examples import records


def path(tau=11e-9, phi=0., gain=1.e-4):
    return dict(real=gain.real, imag=gain.imag, theta=np.pi/2, phi=phi, tau=tau)


class HardwarePilot(unittest.TestCase):
    def setUp(self):
        self.p = profile()

    def test_tones_and_observed_order(self):
        p = self.p
        f = tones(p)
        self.assertEqual(len(f), 242)
        np.testing.assert_array_equal(f[[0,120,121,-1]], [-122,-2,2,122])
        two = response(p,[path()],0,[122,-5])
        np.testing.assert_allclose(two,response(p,[path()],0)[:,:,[241,117]])
        for bad in ([0], [1], [-123], [4,4], [2.3], []):
            with self.assertRaises(ValueError):
                tones(p,bad)

    def test_single_path_physical_scale(self):
        r = receiver(self.p,[path()],0)
        self.assertEqual(r["csi"].shape,(2,1,242))
        np.testing.assert_allclose(r["per_chain_dbm"],[-65,-65],atol=1e-10)
        self.assertAlmostEqual(r["mean_dbm"],-65)
        self.assertIsNone(receiver(self.p,[],0))

    def test_no_double_rotation(self):
        # A one-metre direct path with a known phase on two physical tones.
        p = self.p
        h = response(p,[path(1/C, np.pi/2)],0,[-2,122],clock_s=73e-9)
        df = np.array([-2,122])*312500.
        expected = 1.e-4*np.exp(-2j*np.pi*((p["center_hz"]+df)/C + df*73e-9))
        for ant in h:
            np.testing.assert_allclose(ant[0],expected,rtol=1e-10)

    def test_rotation_and_relative_phase(self):
        p = self.p
        h = response(p,[path()],0)
        ref = np.exp(2j*np.pi*(p["center_hz"]+tones(p)*312500)*.027/C)
        np.testing.assert_allclose(h[1,0]/h[0,0],ref,rtol=1e-10)
        np.testing.assert_allclose(response(p,[path(phi=np.pi/2)],np.pi/2),h)
        np.testing.assert_allclose(response(p,[path()],np.pi),h[::-1])
        # A single linear baseline cannot distinguish these bearings.
        np.testing.assert_allclose(response(p,[path(phi=.37)],0),
                                   response(p,[path(phi=-.37)],0))

    def test_two_paths_and_clock(self):
        p = self.p
        rays = [path(),path(14e-9,.2,.00008j)]
        h = response(p,rays,0)
        np.testing.assert_allclose(h,sum(response(p,[r],0) for r in rays))
        np.testing.assert_allclose(abs(h),abs(response(p,rays,0,clock_s=1e-7)),rtol=1e-10)

    def test_invalid_and_old_scan(self):
        with self.assertRaises(ValueError):
            response(self.p,[path(-1.)],0)
        with self.assertRaises(ValueError):
            simulate_scan({"profile":dict(self.p,center_hz=5540000000)})
        with self.assertRaises(ValueError):
            response(self.p,[path(phi=np.nan)],0)

    def test_paired_capture(self):
        def part(label,v,body):
            buf = bytes([len(label)])+label+struct.pack("<H",v)+body
            return struct.pack("<I",len(buf))+buf
        basic = struct.pack("<HQHHHBHH6B5b",0x2100,12,2412,2412,20,1,20,400,
                            4,1,0,2,1,0,-128,-46,-47,-45,-128)
        csi = struct.pack("<HBbHQQIHBBBHBhI",0x2100,67,1,20,2412000000,20000000,
                          312500,56,1,2,0,1,0,0,448)+bytes([1])*448
        frame = struct.pack("<IHB",0x20150315,1,2)+part(b"RxSBasic",3,basic)+part(b"CSI",4,csi)
        data = struct.pack("<I",len(frame))+frame
        row, = records(data)
        self.assertEqual(row[:3],((2412,1,20,56),12,(-46,-47,-45)))
        self.assertEqual(row[3].shape,(2,1,56,2))
        with self.assertRaises(ValueError):
            list(records(data[:-1]))


if __name__ == "__main__":
    unittest.main()
