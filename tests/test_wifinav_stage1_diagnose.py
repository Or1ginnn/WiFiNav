import unittest

import numpy as np

from wifinav_joint import synth
from wifinav_stage1_diagnose import C, RADIO, difference, inspect, summary


def example(rotated=False):
    # AP-major straight lengths 2, 1, 4, 5 m. First link has an extra strong
    # off-axis path. Last link contains just one weak through-wall tap.
    rx = np.array([[0., 0., 0.], [1., 0., 0.]])
    x = dict(rx=rx, tx=np.array([[2., 0., 0.], [-4., 0., 0.]]),
             powers=np.array([9, 21]), trend=np.array([[-71., -59.], [-71., -59.]]),
             edge_start=rx-[.01, 0., 0.], edge_end=rx+[.01, 0., 0.],
             route=np.array([0, 0]), s=np.array([.01, 1.01]))
    rays = [(2, 1e-4, 0.), (3, .002, -.7), (1, 1e-4, 0.), (4, 1e-4, np.pi), (5, 1e-6, np.pi)]
    taps = [[a, 0., d/C, np.pi/2, phi+rotated*np.pi/2] for d, a, phi in rays]
    z = dict(taps=np.array(taps), offsets=np.array([0, 2, 3, 4, 5]),
             through=np.array([False, False, False, True]), rotate=rotated,
             carrier=RADIO['center_hz'], seed=86, rays=200000, source='test', quality='test')
    return x, z, synth(x, z, RADIO)


class PilotDiagnosisTests(unittest.TestCase):
    def test_geometry_energy_and_rigid_rotation(self):
        first = inspect(*example(), False)
        other = inspect(*example(True), True)
        self.assertEqual(int(first['wrong_order_short'].sum()), 1)
        self.assertTrue(first['straight'].all())
        report = summary(first, other)
        d = report['correction_db']
        self.assertEqual((d['up_gt20'], d['down_gt20'], d['opposite']), (1, 1, 0))
        self.assertEqual(d['strongest_indirect_alone_gt20'], 1)
        self.assertEqual(d['straight_alone_gt20'], 0)
        self.assertEqual(d['up_repaired'], 1)
        self.assertAlmostEqual(d['max'], 40.)
        self.assertLess(report['phase']['frozen_turn_max_deg'], 1e-9)
        self.assertLess(report['phase']['retraced']['p95_deg'], 1e-5)
        self.assertEqual(report['phase']['strongest_changed']['n'], 0)

    def test_catches_swapped_links_with_same_energy(self):
        x, z, p = example()
        z['taps'][[2, 3]] = z['taps'][[3, 2]]
        with self.assertRaisesRegex(ValueError, 'shorter'):
            inspect(x, z, p, False)

    def test_catches_phase_change_without_power_change(self):
        x, z, p = example()
        p['csi'][:, :, 1] *= -1
        with self.assertRaisesRegex(ValueError, 'complex replay'):
            inspect(x, z, p, False)

    def test_wrapped_phase(self):
        a, b = np.exp(1j*np.deg2rad([179., -179.]))
        self.assertAlmostEqual(difference(a, b), 2.)
