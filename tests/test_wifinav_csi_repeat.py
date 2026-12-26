"""Repeatability, geometry, and bookkeeping invariants for the CSI pilot."""
import unittest

import numpy as np

from wifinav_csi_repeat import CONFIRM, SEEDS, add_echo, clusters, complete, expand, weighted
from wifinav_stage1_diagnose import C
from wifinav_repeat_summary import paired


def sample(kind=1, offset=0., dist=2., angle=0.):
    return (np.array([3., 4., dist/C, np.pi/2, angle]),
            np.array([np.cos(angle), np.sin(angle), 0.]),
            bytes([kind]), np.array([[offset, 0., 0.]]))


class Repeat(unittest.TestCase):
    def test_splits_disjoint(self):
        self.assertEqual(SEEDS.shape, (2, 4, 2))
        self.assertEqual(np.unique(SEEDS).size, SEEDS.size)
        self.assertEqual(np.unique(np.r_[SEEDS, CONFIRM]).size, 24)
        self.assertEqual(SEEDS[0, 0].tolist(), [86, 187])

    def test_uses_one_straight_and_counts_searches(self):
        ray = sample()
        straight = sample(4)[0]
        t, support = clusters([[ray, ray, sample(4)], [sample(offset=.005)], [], []], straight)
        np.testing.assert_array_equal(support, [1., .5])
        np.testing.assert_array_equal(t[0], straight)
        np.testing.assert_array_equal(t[1], ray[0])

    def test_keep_different_interactions_angles_delays_and_vertices(self):
        second = [sample(8), sample(offset=.011), sample(dist=2.002), sample(angle=.02)]
        t, f = clusters([[sample()], second], sample(4)[0])
        self.assertEqual(len(t), 6)
        np.testing.assert_array_equal(f[1:], .5)

    def test_isolated_links_and_unmodified_steering(self):
        direct = np.stack([sample(4)[0], sample(4, dist=2.1)[0]])
        rows = [[[sample()], []], [[], []], [[], []], [[], []]]
        out = expand(rows, {}, direct)
        np.testing.assert_array_equal(out['offsets'], [0, 2, 3])
        for method, factor in [('union', 1.), ('power', .5), ('field', .25)]:
            data = weighted(out, method)['taps']
            np.testing.assert_array_equal(data[[0, 2]], direct)
            np.testing.assert_array_equal(data[:, 2:], out['taps'][:, 2:])
            np.testing.assert_allclose(data[1, :2], np.array([3., 4.])*factor)
        np.testing.assert_array_equal(out['taps'][1, :2], [3., 4.])

    def test_consecutive_empty_links(self):
        t = np.stack([sample(4, dist=i+1)[0] for i in range(3)])
        m = dict(seed=187, offsets=np.array([0, 0, 0, 1]), primary=t[2:])
        z = complete(m, {}, t)
        np.testing.assert_array_equal(z['taps'], t)
        np.testing.assert_array_equal(z['offsets'], [0, 1, 2, 3])
        np.testing.assert_array_equal(z['through'], [True, True, False])

    def test_distinct_pair_support(self):
        t = np.stack([sample()[0]]*4)
        z = dict(support=np.arange(1., 5.)/4., seeds=SEEDS[0, :, 0], taps=t)
        f = np.array([0., 1/6, .5, 1.])
        np.testing.assert_allclose(weighted(z, 'pair_field')['taps'][:, 0], 3*f)
        np.testing.assert_allclose(weighted(z, 'pair_power')['taps'][:, 0], 3*np.sqrt(f))

    def test_echo_scope(self):
        a = np.stack([sample(dist=i+1)[0] for i in range(3)])
        z = dict(source='abc', taps=a, offsets=np.arange(4))
        echo = dict(source='abc', taps=a[::-1], valid=np.array([True, False, True]))
        q = add_echo(z, echo)
        np.testing.assert_array_equal(q['taps'], a[[0, 2, 1, 2, 0]])
        np.testing.assert_array_equal(q['offsets'], [0, 2, 3, 5])
        with self.assertRaises(ValueError):
            add_echo(z, dict(echo, source='abc2'))
        with self.assertRaises(ValueError):
            add_echo(z, dict(echo, taps=np.zeros_like(a)))

    def test_delay_window_resets_at_every_link(self):
        t = np.stack([sample()[0]]*5)
        t[:, 2] = np.array([10., 21., 23., 110., 121.])*1e-9
        z = dict(support=np.array([1., .25, .25, 1., .25]), seeds=CONFIRM[0, :, 0],
                 taps=t, offsets=np.array([0, 3, 5]))
        np.testing.assert_allclose(weighted(z, 'late_field')['taps'][:, 0], [3., 0., .75, 3., 0.])
        np.testing.assert_allclose(weighted(z, 'late_union')['taps'][:, 0], [3., 0., 3., 3., 0.])

    def test_task_resampling_is_paired(self):
        rows = [dict(task=str(i//3), ap=i%3, leg=0, errors=[3., 2.]) for i in range(30)]
        better = [dict(r, errors=[2., 1.]) for r in rows]
        stats = paired(rows, better)
        self.assertEqual(stats['paired_task_bootstrap_95_m'], [-1., -1.])
        self.assertEqual(stats['improved'], 60)
        with self.assertRaises(ValueError):
            paired(rows, better[::-1])


if __name__ == '__main__':
    unittest.main()
