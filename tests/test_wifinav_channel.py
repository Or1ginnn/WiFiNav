import unittest

import numpy as np

from wifinav_channel import FREQUENCIES, FREQUENCY, TX_DBM, passband_taps
from wifinav_ray_union import power


class ChannelTests(unittest.TestCase):
    def test_direct_reference(self):
        a = np.array([.4j, .1-.02j, -1.])
        d = np.array([5.4e-9, 3e-7, 2.3e-6], dtype=np.float32)
        # Independent evaluation at the absolute RF frequency of every tone.
        ref = a[:,None]*np.exp(-2j*np.pi*d.astype(float)[:,None]*(FREQUENCY+FREQUENCIES))
        np.testing.assert_allclose(passband_taps(a,d),ref,rtol=3e-11,atol=0)

    def test_packet_time_only_rotates_subcarriers(self):
        a, d, clock = [2j, 1-.4j], [15e-9, 38e-9], 84.3e-9
        taps = passband_taps(a,d)
        shifted = passband_taps(a,d,timing=clock)
        np.testing.assert_allclose(shifted,taps*np.exp(-2j*np.pi*clock*FREQUENCIES),atol=2e-14)
        np.testing.assert_allclose(abs(shifted.sum(0)),abs(taps.sum(0)),atol=2e-14)

    def test_half_wavelength_cancellation_in_recovery(self):
        def ray(d):
            return ((),(),d,1.e-4,0.,0.,False)
        d = 1e-8
        single = power([ray(d)])
        self.assertAlmostEqual(single, TX_DBM-80)
        self.assertAlmostEqual(power([ray(d),ray(d)])-single,10*np.log10(4))
        self.assertLess(power([ray(d),ray(d+.5/FREQUENCY)]),single-30)

    def test_missing_and_invalid_paths(self):
        self.assertEqual(passband_taps([],[]).shape,(0,64))
        for a,d in (([1],[-1]),([np.nan],[1]),([1],[np.inf]),([1,2],[1]),([[1]],[[1]])):
            with self.assertRaises(ValueError):
                passband_taps(a,d)
        with self.assertRaises(ValueError):
            passband_taps([1],[0],timing=np.nan)
