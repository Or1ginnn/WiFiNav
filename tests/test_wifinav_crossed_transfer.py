import unittest

import numpy as np
import shapely

from wifinav_corner_loss import corner_features
from wifinav_crossed_transfer import MODELS, POWERS, RADIOS, REGION, XY, fold, setup
from wifinav_simbed_transfer import transfer, without_reference


class CrossedTransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Distances and geometry vary by link but an exact test fixture has
        # one common 1.7 distance exponent and a unit power response.
        x = setup(1)
        cls.x = np.repeat(x[None], len(RADIOS), axis=0)
        cls.y = -43. + cls.x[:, None, :, :, 1] * 1.7 + POWERS[None, :, None, None]
        cls.y[:, :, np.arange(len(XY)), np.arange(len(XY))] = np.nan

    def test_multi_obstacle_and_reverse_path(self):
        source = np.array([0., 0.])
        target = np.array([5., 0.])
        blocks = shapely.MultiPolygon([shapely.box(1., -1., 2., 1.), shapely.box(3., -1., 4., 1.)])
        out = corner_features(source, target[None], blocks)
        np.testing.assert_allclose(out, corner_features(target, source[None], blocks))
        self.assertAlmostEqual(out[0, 1], np.log1p(2*np.sqrt(2.)-2.))

    def test_all_training_power_and_position_combinations(self):
        for region in range(3):
            for power in range(3):
                pred, site, log = fold(self.x, self.y, region, power)
                valid = (REGION == region)[:, None] & ~np.eye(len(XY), dtype=bool)
                for k, details in enumerate(log["radio"]):
                    self.assertFalse(set(sum(details["pilots"], [])) & set(log["held_nodes"]))
                    y = self.y[k, power]
                    for name in ("turn_nominal", "turn_pilot", "turn_slope"):
                        np.testing.assert_allclose(pred[k, MODELS.index(name)][valid], y[valid])
                    for estimate in site[k]:
                        use = valid & np.isfinite(estimate)
                        self.assertEqual(use.sum(), (len(XY)-7) * len(log["held_nodes"]))
                        np.testing.assert_allclose(estimate[use], y[use])

    def test_no_reverse_or_other_power_at_test_link(self):
        old, site, log = fold(self.x, self.y, 0, 2)
        rx = np.flatnonzero((REGION == 1) & np.isfinite(site[0, 1, 0]))[0]
        changed = self.y.copy()
        changed[0, :, 0, rx] += 15.
        changed[0, :, rx, 0] -= 10.
        pred, site2, log2 = fold(self.x, changed, 0, 2)
        self.assertEqual(log, log2)
        np.testing.assert_array_equal(old, pred)
        np.testing.assert_array_equal(site[0, :, 0, rx], site2[0, :, 0, rx])

    def test_test_setting_only_affects_explicit_pilot_methods(self):
        old, _, _ = fold(self.x, self.y, 1, 1)
        changed = self.y.copy()
        changed[:, 1] += 3.
        pred, _, _ = fold(self.x, changed, 1, 1)
        for i, name in enumerate(MODELS):
            np.testing.assert_allclose(pred[:, i], old[:, i]+(3. if name.endswith("_pilot") else 0.))

    def test_relative_power_fit_excludes_entire_link_and_setting(self):
        data = [dict(session="a", tx="site", rx=node, eligible=True, power=p, snr=max(p, 5)+15.)
                for p in range(14) for node in ("A", "B")]
        before = transfer(data)
        for r in data:
            if (r["rx"] == "A" and r["power"] != 12) or r["power"] == 0:
                r["snr"] += 40.
        after = transfer(data)
        self.assertEqual(before[0]["floor"], 5)
        self.assertEqual(before[0]["clipped"], after[0]["clipped"])
        self.assertNotEqual(before[0]["actual"], after[0]["actual"])

    def test_session_fit_excludes_second_receiver_and_unknown_reference(self):
        rows = [dict(session=session, tx=session, rx=node, distance_m=1., eligible=True,
                     power=p, snr=max(p, 5)+15.)
                for session, node in (("one", "A"), ("one", "B"), ("two", "C"))
                for p in range(14)]
        for r in rows:
            if r["rx"] == "B" or (r["rx"] == "A" and r["power"] == 12):
                r["snr"] -= 10.
        first = transfer(rows, leave_session=True)[0]
        self.assertEqual(first["floor"], 5)
        self.assertEqual(first["actual"], 3.)
        self.assertEqual(without_reference(rows, [first])["clipped"], 0.)


if __name__ == "__main__":
    unittest.main()
