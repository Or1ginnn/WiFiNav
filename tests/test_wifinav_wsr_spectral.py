"""CPU regressions for calibration/hold-out separation and per-tone invariants."""
import unittest

import numpy as np

from wifinav_wsr_probe import N, TONES
from wifinav_wsr_spectral import equalize, evaluate, evaluate_split, fit_profile


class SpectralCheck(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(17)
        self.gain = np.linspace(-2., 2., len(TONES))

    def samples(self, *axes):
        shape = (*axes, len(TONES))
        return self.rng.normal(size=shape) + 1j*self.rng.normal(size=shape)

    def test_preserves_sum_power_and_relative_phase(self):
        h = self.samples(8, 2)
        g = equalize(h, self.gain)
        np.testing.assert_allclose(np.sum(abs(g)**2, axis=(1, 2)),
                                   np.sum(abs(h)**2, axis=(1, 2)), rtol=1e-12)
        np.testing.assert_allclose(g[:, 1]/g[:, 0], h[:, 1]/h[:, 0], rtol=1e-12)
        self.assertGreater(np.max(abs(abs(g)-abs(h))), .01)

    def test_fixed_envelope_recovery(self):
        h = self.samples(100)
        y = equalize(h, self.gain)
        est = fit_profile(y[:50], h[:50])
        out = evaluate(y[50:], h[50:], est)
        self.assertLess(out['corrected']['tone_mae_db'], 1e-10)
        self.assertGreater(out['base']['tone_mae_db'], .1)

    def test_transfer_fits_only_a_first_five(self):
        h = {k: self.samples(10*N) for k in 'AB'}
        y = {k: equalize(v, self.gain) for k, v in h.items()}
        def fit():
            return evaluate_split(y, h, ['A'], ['B'])
        orig = fit()
        y['A'][5*N:] = self.samples(5*N)
        y['B'] = self.samples(10*N)
        varied = fit()
        self.assertEqual(orig['gain_db'], varied['gain_db'])
        self.assertNotEqual(orig['overall'], varied['overall'])

    def test_invalid_bins(self):
        h = self.samples(60)
        y = h.copy()
        y[0, 7] = 0
        result = evaluate(y, h, fit_profile(y, h))
        self.assertEqual(result['valid_tones'], h.size-1)
        self.assertEqual(result['measured']['valid_triples'], result['base']['valid_triples'])
        y[:, 3] = 0
        with self.assertRaises(ValueError):
            fit_profile(y, h)
        with self.assertRaises(ValueError):
            equalize(np.zeros_like(h), self.gain)


if __name__ == '__main__':
    unittest.main()
