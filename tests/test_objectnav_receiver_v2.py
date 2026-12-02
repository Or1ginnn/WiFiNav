import unittest
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_objectnav_ap_receiver import FREQUENCIES, WAVELENGTH
from objectnav_receiver_v2 import APTrack, localize, select_ap_position, unique_rays


class ReceiverTests(unittest.TestCase):
    def test_consolidates_coincident_reflections_and_keeps_separate_paths(self):
        types = np.array([[0, 1, 1, 1, 3], [0, 0, 0, 0, 0]])
        vertices = np.zeros((2, 5, 3))
        vertices[0, :, 0] = [0., 1., 1.005, 1.02, 1.]
        keep = unique_rays(types, vertices, np.array([1., 3., 2., 4., 5.]),
                           np.array([False, True, True, True, False]))
        self.assertEqual(keep.tolist(), [True, False, True, True, True])

    def test_localizes_agreeing_packets_and_withholds_stationary_ones(self):
        positions = np.array([[0., 0.], [0., 2.], [0., 4.], [3., 4.], [5., 1.]])
        points = np.tile(np.array([[-1., -1.], [-1., 1.], [1., -1.], [1., 1.]]) * WAVELENGTH / 4.,
                         (len(positions), 1, 1))
        target = np.array([2., 2.])
        carrier = np.exp(-2j * np.pi * 80e-9 * FREQUENCIES)
        packets = []
        for pos, antenna in zip(positions, points):
            delta = target - pos
            planar = delta / np.sqrt(np.dot(delta, delta) + 1.)
            array = np.exp(2j * np.pi / WAVELENGTH * (antenna @ planar))
            packets.append((-50., array[:, None] * carrier))
        bounds = (np.array([-5., -5.]), np.array([8., 8.]))
        estimate, receipt = localize(positions, points, packets, bounds)
        self.assertEqual(receipt["status"], "estimated")
        self.assertLess(np.linalg.norm(np.asarray(estimate) - target), .15)
        position = np.repeat(positions[:1], len(positions), axis=0)
        estimate, receipt = localize(position, points, [packets[0]] * len(packets), bounds)
        self.assertIsNone(estimate)
        self.assertEqual(receipt["status"], "low_confidence")


    def test_requires_new_support_then_preserves_high_confidence(self):
        track = APTrack()
        point_a = (1., 2.)
        weak = {"status": "low_confidence", "views": 7}
        first = {"status": "estimated", "views": 8, "support": 5, "score_gap": .20}
        second = {**first, "views": 9, "support": 6, "score_gap": .25}
        self.assertIsNone(track.update(20, None, weak)["point_xz"])
        self.assertIsNone(track.update(21, point_a, first)["point_xz"])
        self.assertIsNone(track.update(22, point_a, first)["point_xz"])
        result = track.update(24, point_a, second)
        self.assertEqual((result["status"], result["source_step"]), ("confirmed", 24))
        result = track.update(28, None, {**weak, "views": 10})
        self.assertEqual((result["status"], result["point_xz"], result["age_steps"]), ("retained", point_a, 4))

    def test_replaces_only_with_a_stronger_confirmed_position(self):
        track = APTrack()
        point_a, point_b = (1., 2.), (7., 8.)
        def estimate(views, support, gap):
            return {"status": "estimated", "views": views, "support": support, "score_gap": gap}

        track.update(7, point_a, estimate(5, 4, .23))
        track.update(9, point_a, estimate(6, 5, .27))
        self.assertEqual(track.update(10, point_b, estimate(7, 5, .28))["point_xz"], point_a)
        self.assertEqual(track.update(11, point_b, estimate(8, 6, .20))["point_xz"], point_a)
        result = track.update(12, point_b, estimate(9, 7, .30))
        self.assertEqual((result["point_xz"], result["source_step"]), (point_b, 12))
        with self.assertRaises(ValueError):
            track.update(12, point_a, estimate(10, 8, .40))

    def test_one_isolated_fit_cannot_become_a_cached_position(self):
        track = APTrack()
        measurement = {"status": "estimated", "views": 5, "support": 4, "score_gap": .30}
        track.update(11, (1., 1.), measurement)
        self.assertIsNone(track.update(13, None, {"status": "low_confidence", "views": 6})["point_xz"])
        self.assertIsNone(track.update(15, (1., 1.), {**measurement, "views": 7, "support": 5})["point_xz"])


    def test_provisional_position_is_available_without_polluting_confirmation(self):
        track = APTrack()
        weak = {"status": "low_confidence", "views": 4, "proposal_xz": [5., 6.]}
        state = track.update(5, None, weak)
        self.assertEqual(select_ap_position(state, weak), {"point_xz": [5., 6.], "status": "provisional"})
        self.assertIsNone(state["point_xz"])

        no_candidate = {"status": "insufficient_angle_observations", "views": 2}
        self.assertEqual(select_ap_position({"point_xz": None}, no_candidate),
                         {"point_xz": None, "status": "unavailable"})

        good = {"status": "estimated", "views": 5, "support": 4, "score_gap": .24, "proposal_xz": [1., 2.]}
        track.update(6, (1., 2.), good)
        track.update(7, (1., 2.), {**good, "views": 6, "support": 5})
        state = track.update(8, None, {**weak, "views": 7})
        self.assertEqual(select_ap_position(state, weak), {"point_xz": (1., 2.), "status": "confirmed"})

    def test_borderline_agreement_is_too_weak_to_cache(self):
        track = APTrack()
        borderline = {"status": "estimated", "views": 8, "support": 7, "score_gap": .065}
        track.update(20, (1., 2.), borderline)
        result = track.update(21, (1., 2.), {**borderline, "views": 9, "support": 8})
        self.assertIsNone(result["point_xz"])
