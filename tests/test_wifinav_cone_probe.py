"""CPU-only checks of planar cone screening, path geometry and complex gains."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

import wifinav_cone_probe as probe


def wall(x):
    return dict(xyz=[[x, 0, 0], [x, 5, 0], [x, 5, 3], [x, 0, 3]],
                eps_r=5.31, sigma=0.1, thickness=0.12)


def scene():
    return dict(fc_hz=5.21e9, offset_hz=[-312500, 0, 312500], tx=[1, 2, 1.5],
                rx=[[3, 2, 1.5]], walls=[], tx_dbm=15)


def free(d):
    fc = scene()["fc_hz"]
    f = fc + np.array(scene()["offset_hz"])
    return 299792458 / (4*np.pi*fc*d) * np.exp(-2j*np.pi*f*d/299792458)


class ConeProbeTest(unittest.TestCase):
    def test_direct_phase_and_no_tx_power_in_channel(self):
        for power in [0, 15, 21]:
            h, order, _ = probe.channel(dict(scene(), tx_dbm=power), .5)
            np.testing.assert_array_equal(order, [[1, 0, 0]])
            np.testing.assert_allclose(h[0], free(2.), atol=1e-14, rtol=0.)

    def test_single_slab_at_normal_incidence(self):
        s = scene()
        s["walls"] = [wall(0)]
        h, order, _ = probe.channel(s, .5)
        np.testing.assert_array_equal(order, [[1, 1, 0]])
        omega = 2*np.pi*s["fc_hz"]
        n = np.sqrt(5.31 - 1j*.1 / (omega * probe.EPS0))
        r = (1-n)/(1+n)
        z = np.exp(-2j*omega*n*.12/299792458)
        np.testing.assert_allclose(h[0], free(2.) + free(4.)*r*(1-z)/(1-r*r*z), atol=1e-14, rtol=0.)

    def test_opaque_wall_and_shared_seam(self):
        h, order, _ = probe.channel(dict(scene(), walls=[wall(2)]), .5)
        np.testing.assert_array_equal(order, [[0, 0, 0]])
        np.testing.assert_array_equal(h, np.zeros((1, 3)))
        left, right = wall(0), wall(0)
        left["xyz"][1][1] = left["xyz"][2][1] = 2
        right["xyz"][0][1] = right["xyz"][3][1] = 2
        h, order, _ = probe.channel(dict(scene(), walls=[left, right]), .5)
        np.testing.assert_array_equal(order, [[1, 1, 0]])
        np.testing.assert_allclose(h, probe.channel(dict(scene(), walls=[wall(0)]), .5)[0])

    def test_rotated_room_against_all_images(self):
        s = scene()
        rng = np.random.default_rng(14)
        size = np.array([10., 7., 3.])
        angle = .56
        rot = np.array([[np.cos(angle), -np.sin(angle), 0],
                        [np.sin(angle), np.cos(angle), 0], [0, 0, 1]])
        s["tx"] = np.array(s["tx"]) @ rot
        s["rx"] = (rng.uniform(.05, .95, (32, 3)) * size) @ rot
        for i, extent in enumerate(size):
            for t in (0., extent):
                a = np.zeros(3)
                a[i] = t
                u, v = np.delete(np.diag(size), i, axis=0)
                s["walls"].append(dict(wall(0), xyz=np.array([a, a+u, a+u+v, a+v]) @ rot))
        ref, count, _ = probe.channel(s, None)
        np.testing.assert_array_equal(count, np.tile([1, 6, 18], (32, 1)))
        for pitch in [.25, .75]:
            h, order, stats = probe.channel(s, pitch)
            self.assertLess(stats["screened_links"], stats["candidate_links"])
            np.testing.assert_array_equal(order, count)
            np.testing.assert_allclose(h, ref, atol=1e-14, rtol=0.)
        # Unfolded rectangular rooms have 4*n**2+2 images at order n > 0.
        ref, count, _ = probe.channel(s, None, max_order=3)
        np.testing.assert_array_equal(count, np.tile([1, 6, 18, 38], (32, 1)))
        h, order, _ = probe.channel(s, .5, max_order=3)
        np.testing.assert_array_equal(order, count)
        np.testing.assert_allclose(h, ref, atol=1e-14, rtol=0.)

    def test_contract(self):
        with TemporaryDirectory() as d:
            file = Path(d) / "scene.json"
            out = Path(d) / "scene.npz"
            file.write_text(json.dumps(scene()))
            with self.assertRaises(ValueError):
                probe.run(file, out, pitch=0.)
            probe.run(file, out, verify=True)
            with np.load(out, allow_pickle=False) as z:
                self.assertEqual(str(z["scene_sha256"]), hashlib.sha256(file.read_bytes()).hexdigest())
                self.assertEqual(z["h"].shape, (1, 3))
                self.assertEqual(z["count"].tolist(), [1])
                self.assertEqual(json.loads(str(z["metadata"]))["max_abs_h_error_vs_exhaustive"], 0.)

    def test_repeated_wall_after_two_bounces(self):
        # A-B-A and B-A-B are the two third-order specular paths.
        s = dict(scene(), walls=[wall(0), wall(5)])
        for depth in range(4):
            h, count, _ = probe.channel(s, .5, max_order=depth)
            np.testing.assert_array_equal(count, [[1] + [2]*depth])
            expected = probe.channel(s, None, max_order=depth)[0]
            np.testing.assert_allclose(h, expected, atol=1e-14, rtol=0.)
        np.testing.assert_array_equal(probe.channel(s, .5)[0],
                                      probe.channel(s, .5, max_order=2)[0])
        for invalid in (-1, 4):
            with self.assertRaises(ValueError):
                probe.channel(s, .5, max_order=invalid)


if __name__ == "__main__":
    unittest.main()
