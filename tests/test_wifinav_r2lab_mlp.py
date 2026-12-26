import unittest

import numpy as np

from wifinav_crossed_transfer import MODELS, POWERS, RADIOS, REGION, XY, fold
from wifinav_r2lab_mlp import BASELINES, NETWORKS, gradients, mlp, predict_fold, split


class MlpTests(unittest.TestCase):
    def test_gradient_all_parameters(self):
        rng = np.random.default_rng(90)
        x, y = rng.normal(size=(7, 3)), rng.normal(size=7)
        params = [rng.normal(size=shape) for shape in ((3, 4), 4, 4, 1)]

        def loss():
            w, b, v, c = params
            output = np.maximum(0., x @ w + b) @ v + c
            return .5 * np.mean((output - y)**2)

        for p, grad in zip(params, gradients(x, y, params)):
            for idx in np.ndindex(p.shape):
                prev = p[idx]
                p[idx] = prev + 1.e-6
                hi = loss()
                p[idx] = prev - 1.e-6
                lo = loss()
                p[idx] = prev
                self.assertAlmostEqual(grad[idx], (hi-lo)/2.e-6, places=6)

    def test_fit_learns_and_is_repeatable(self):
        x = np.linspace(-2., 2., 100)[:, None]
        y = 2.5 * np.abs(x[:, 0]) - 70.
        options = dict(seed=11, hidden=16, epochs=60, rate=.01, batch=20)
        pred = mlp(x, y, x, **options)
        self.assertLess(np.mean(np.abs(pred-y)), .08)
        larger = np.vstack((x, [[500.]]))
        np.testing.assert_allclose(mlp(x, y, larger, **options)[:-1], pred, rtol=0., atol=1.e-12)


class R2LabProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(3)
        cls.x = rng.uniform(-1., 0., (len(RADIOS), len(XY), len(XY), 5))
        cls.x[..., 0] = 1.
        cls.y = rng.normal(-60., 5., (len(RADIOS), len(POWERS), len(XY), len(XY)))
        cls.y[:, :, np.arange(len(XY)), np.arange(len(XY))] = np.nan
        cls.y[0, 0, 3, 6] = np.nan
        cls.kw = dict(seeds=(1, 2), config=dict(hidden=5, batch=4096, epochs=2, rate=.01))

    def test_no_train_test_overlap_and_exact_coverage(self):
        visits = np.zeros_like(self.y, dtype=int)
        for region in range(3):
            for setting in range(3):
                other, _, train, test = split(self.y, region, setting)
                k, j, s, r = train
                self.assertFalse(((REGION[s] == region) | (REGION[r] == region)).any())
                self.assertFalse((j == setting).any())
                for p in other:
                    self.assertTrue(np.isfinite(self.y[k, p, s, r]).all())
                visits[test] += 1
        self.assertTrue((visits == ~np.eye(len(XY), dtype=bool)).all())

    def test_held_region_and_held_setting_are_never_read_for_training(self):
        test, pred, audit = predict_fold(self.x, self.y, 2, 1, **self.kw)
        changed = self.y.copy()
        changed[:, 1] = np.nan
        changed[:, :, REGION == 2, :] = -35.
        changed[:, :, :, REGION == 2] = -80.
        changed[0, 2, 3, 6] = -40.  # Unpaired training link.
        _, rerun, audit2 = predict_fold(self.x, changed, 2, 1, **self.kw)
        self.assertEqual(audit, audit2)
        for name in pred:
            np.testing.assert_array_equal(pred[name], rerun[name])
        for name in NETWORKS:
            np.testing.assert_allclose(pred[name], (pred[name+"_1"]+pred[name+"_2"])/2)
        k, _, tx, rx = test
        old, _, details = fold(self.x, self.y, 2, 1)
        self.assertEqual(audit["train_links_by_radio"], [g["train_links"] for g in details["radio"]])
        for name in BASELINES:
            np.testing.assert_allclose(pred[name], old[k, MODELS.index(name), tx, rx],
                                       rtol=0., atol=1.e-10)


if __name__ == "__main__":
    unittest.main()
