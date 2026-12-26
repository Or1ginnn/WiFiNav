import unittest

import numpy as np

from wifinav_csi_budget import C, add_straight, paired, summarize


def example():
    x = dict(tx=np.array([[1., 0., 0.], [3., 0., 0.]]),
             rx=np.array([[0., 0., 0.], [.5, 0., 0.]]))
    t = np.zeros((4, 5))
    t[:, 0], t[:, 2], t[:, 3] = 1., np.array([1., .5, 3., 2.5])/C, np.pi/2
    direct = dict(taps=t, offsets=np.arange(5), quality='q', faces=[2, 3, 4], source='a',
                  rotate=False, carrier=5.21e9, through=np.ones(4, bool))
    old = t.copy()
    old[:, 2] += np.array([0., .0005, .002, 1.])/C
    return x, dict(direct, taps=old), direct


class DirectSegments(unittest.TestCase):
    def test_only_append_missing_and_keep_ap_order(self):
        x, base, direct = example()
        combined, added = add_straight(x, base, direct)
        np.testing.assert_array_equal(added, [False, False, True, True])
        np.testing.assert_array_equal(combined['offsets'], [0, 1, 2, 4, 6])
        np.testing.assert_array_equal(combined['taps'][[0, 1, 2, 4]], base['taps'])
        np.testing.assert_array_equal(combined['taps'][[3, 5]], direct['taps'][2:])
        again, added = add_straight(x, combined, direct)
        self.assertFalse(added.any())
        np.testing.assert_array_equal(again['taps'], combined['taps'])

    def test_mismatched_geometry_and_direction_rejected(self):
        x, base, direct = example()
        with self.assertRaises(ValueError):
            add_straight(x, base, dict(direct, quality='other'))
        direct['taps'][1, 4] = np.pi
        with self.assertRaises(ValueError):
            add_straight(x, base, direct)

    def test_missing_or_zero_direct_rejected(self):
        x, base, direct = example()
        with self.assertRaises(ValueError):
            add_straight(x, base, dict(direct, offsets=np.arange(4)))
        direct['taps'][0, 0] = 0.
        with self.assertRaises(ValueError):
            add_straight(x, base, direct)


def packet(angles):
    h = np.ones((2, 2, 2, 1, 242), complex)
    h[:, :, 1, 0] = np.exp(1j*np.deg2rad(angles))[:, :, None]
    p = dict(raw_csi=h, csi=h*.1, aligned_dbm=np.ones((2, 2)))
    info = dict(length=np.ones(4), vector=np.zeros((4, 3)), through=np.zeros(4, bool),
                correction=np.array([20., -21., -20., 25.]))
    return p, info


class TwoSeeds(unittest.TestCase):
    def test_ap_major_circular_and_strict_thresholds(self):
        a = packet([[179, 0], [0, 0]])
        b = packet([[-179, 30], [120, 45]])
        b[1]['length'][1] += .01
        b[1]['vector'][2, 1] = .02
        b[1]['through'][1] = True
        rows = paired(a, b)
        np.testing.assert_allclose(rows['deg'], [2, 120, 30, 45])
        np.testing.assert_array_equal(rows['changed'], [False, True, True, False])
        report = summarize(rows)
        self.assertEqual(report['large_86'], 2)
        self.assertEqual(report['gt90_and_large'], 1)
        self.assertEqual(report['no_retry']['gt90'], 0)
        rows['deg'][1] = 90.
        self.assertEqual(summarize(rows)['all']['gt90'], 0)

    def test_zero_signal_and_changed_phase_rejected(self):
        a = packet([[0, 0], [0, 0]])
        b = packet([[0, 0], [0, 0]])
        self.assertEqual(summarize(paired(a, b))['different'], dict(n=0, gt90=0))
        for gain in [0, 1j]:
            b[0]['csi'][:, :, 1] = gain
            with self.assertRaises(ValueError):
                paired(a, b)
