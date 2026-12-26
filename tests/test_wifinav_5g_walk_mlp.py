import unittest

import numpy as np

from wifinav_5g_shared_ap_check import forecast, local_adjustment
from wifinav_5g_walk_mlp import LABELS, NETWORKS, SEEDS, calibrate, detours, predict, training_data


class WalkResidualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(43)
        cls.data = {}
        for dev in ("Nexus4", "Nexus5"):
            records = []
            for _ in range(3):
                x = np.column_stack((np.ones(12), rng.normal(size=(12, 4))))
                y = -60. + x[:, 1:] @ [1., 3., 5., 2.] + rng.normal(size=12)
                coords = rng.uniform(0., 5., size=(12, 2))
                records.append((np.array([2., 1.]), x, y, np.arange(0, 12, 2), coords))
            cls.data[dev] = records

    def test_training_excludes_both_devices_for_held_ap(self):
        model = training_data(self.data, 1)
        altered = {}
        for dev, records in self.data.items():
            altered[dev] = list(records)
            altered[dev][1] = (None, None, None, None, None)
        other = training_data(altered, 1)
        self.assertEqual(model[1].shape, (2*2*12, 4))
        for a, b in zip(model, other):
            np.testing.assert_array_equal(a, b)

    def test_zero_correction_reproduces_previous_local_model(self):
        record = self.data["Nexus5"][0]
        _, x, y, idx, points = record
        coef = training_data(self.data, 0)[0]
        expected = forecast(x, x[idx], y[idx], coef)
        adjustment = local_adjustment(points, points[idx], y[idx]-expected[idx])
        for constant in (0., 8.):
            level, local = calibrate(points, x, record, coef, np.full(len(points)+len(idx), constant))
            np.testing.assert_allclose(level, expected)
            np.testing.assert_allclose(local, expected+adjustment)

    def test_after_source_estimation_only_six_anchors_calibrate_predictions(self):
        record = self.data["Nexus4"][1]
        src, x, y, idx, points = record
        model = training_data(self.data, 1)
        query = np.array([[2., 2.], [2., 3.], [3., 3.]])
        result = predict(query, record, model)
        sparse = np.full_like(y, np.nan)
        sparse[idx] = y[idx]
        actual = predict(query, (src, x, sparse, idx, points), model)
        np.testing.assert_allclose(result, actual)
        by_method = dict(zip(LABELS[1:], result))
        for key in NETWORKS:
            mean = np.mean([by_method[f"{key}_{seed}"] for seed in SEEDS], axis=0)
            np.testing.assert_allclose(by_method[key], mean)
        with self.assertRaises(ValueError):
            predict(query, (src, x, y, idx[:-1], points), model)

    def test_detour_disagreement_keeps_real_positive(self):
        def route(length):
            return dict(longest_m=length, possible_longest_m=length, mean_dbm=-70.)

        row = dict(ap="a", start_sample=2, goal_sample=8, short_m=10., detour_m=14.,
                   shortest={name: route(3.) for name in LABELS},
                   alternative={name: route(2.01) for name in LABELS})
        row["alternative"]["measured"] = route(2.)
        result = detours([row])[0]["outcomes"]
        self.assertEqual(result["measured"]["choice"], "alternative")
        self.assertEqual(result["residual_local"]["choice"], "both_fail")
        row["alternative"]["measured"] = route(2.01)
        self.assertEqual(detours([row]), [])


if __name__ == "__main__":
    unittest.main()
