import unittest

import numpy as np

from wifinav_campus_mlp import metrics, mlp, predict


class CampusMLPTest(unittest.TestCase):
    def test_excludes_entire_held_ap(self):
        rng = np.random.default_rng(35)
        blocks = []
        for _ in range(10):
            x = rng.normal(size=(30, 7))
            blocks.append((x, -55. + x[:, 0] - 4. * x[:, 2], np.arange(len(x)) % 2 == 1))
        before = predict(blocks, 4, (17,))
        x, y, mask = blocks[4]
        np.testing.assert_allclose(before["physics"], y[mask], atol=1e-9)
        y[:] = np.nan
        after = predict(blocks, 4, (17,))
        for key, value in before.items():
            self.assertTrue(np.isfinite(value).all())
            np.testing.assert_array_equal(value, after[key])

    def test_learns_with_constant_feature(self):
        x = np.column_stack((np.linspace(-3, 3, 1200), np.ones(1200)))
        y = -60. - 9.*np.abs(x[:, 0])
        prediction = mlp(x[::2], y[::2], x[1::2], 17)
        self.assertLess(abs(prediction-y[1::2]).mean(), 2.)

    def test_thresholds(self):
        truth = np.array([-80., -75., -76., -70.])
        result = metrics(truth, np.array([-77., -76., -71., -78.]))
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 2, 1))
        self.assertEqual(result["within_5db"], .75)


if __name__ == "__main__":
    unittest.main()
