"""Checks for independent reflected-component fitting on the WSR pilot."""
import unittest
from unittest.mock import patch

import numpy as np

import wifinav_wsr_delay_pilot as pilot


class DelayPilotTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(52)
        def response():
            shape = (10*pilot.N, len(pilot.F))
            return (rng.normal(size=shape)+1j*rng.normal(size=shape))*1e-5
        self.parts = [response()*s for s in (1., .3, .12)]
        self.raw = sum(self.parts)
        self.gain = np.linspace(-1., 1., len(pilot.F))

    def test_identity_and_positive_profile(self):
        h = pilot.build(self.parts, (1., 1.), np.zeros_like(self.gain))
        np.testing.assert_allclose(h, self.raw, atol=1e-15, rtol=0)
        h = pilot.build(self.parts, (1., 1.), self.gain)
        np.testing.assert_allclose(np.angle(h*self.raw.conj()), 0., atol=1e-12)
        np.testing.assert_allclose(pilot.power(h), pilot.power(self.raw), atol=1e-10, rtol=0)

    def test_phase_changes_only_from_mixing(self):
        h = pilot.build(self.parts, (1.25, 2.5), self.gain)
        np.testing.assert_allclose(pilot.power(h), pilot.power(self.raw), atol=1e-10, rtol=0)
        self.assertGreater(np.median(abs(np.angle(h*self.raw.conj()))), .01)
        mix = self.parts[0]+1.25*self.parts[1]+2.5*self.parts[2]
        np.testing.assert_allclose(np.angle(h*mix.conj()), 0., atol=1e-12)
        with self.assertRaises(ValueError):
            pilot.build(self.parts, (1., -1.), self.gain)

    def test_fit_excludes_heldout_packets(self):
        m = {'A': self.raw.copy()}
        fields = {'A': self.parts}
        def solve():
            return pilot.split(m, fields, ['A'], ['A'])
        with patch.object(pilot, 'GRID', [(1., 1.), (1., .5), (1.25, 2.5)]):
            first = solve()
            m['A'][5*pilot.N:, ::2] *= .1
            second = solve()
        for name in ('profile_db', 'gains', 'train', 'individual_db'):
            self.assertEqual(first[name], second[name])
        self.assertEqual(first['gains']['constrained'], (1., 1.))
        self.assertGreater(second['overall']['base']['tone_mae_db'], 1.)
        self.assertEqual(second['overall']['base']['packets'], 5*pilot.N)

    def test_layout_transfer_never_fits_target(self):
        m = {'A2': self.raw, 'B2': self.raw * np.linspace(1, 2, len(self.gain))}
        with patch.object(pilot, 'GRID', [(1., 1.)]):
            result = pilot.split(m, {k: self.parts for k in m}, ['A2'], ['B2'])
        np.testing.assert_allclose(result['individual_db']['B2'], 0., atol=1e-12)


if __name__ == '__main__':
    unittest.main()
