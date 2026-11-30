import unittest
from unittest.mock import Mock

from scripts.objectnav_vlfm_rssi import DeferredFrontierHistory, SignalFrontiers, promotion_index, safer_frontier


class SignalFrontierTests(unittest.TestCase):
    def setUp(self):
        self.history = SignalFrontiers()
        self.points = [(0., 0.), (3., 0.), (6., 0.)]
        self.values = [.3, .25, .24]

    def test_unvisited_candidate_and_repeated_single_cell_do_not_trigger(self):
        for _ in range(5):
            self.history.observe((.01, .01), -83.)
        self.assertIsNone(self.history.estimate(self.points[0]))
        self.history.observe((.3, .1), -83.)
        self.assertIsNone(self.history.promote(self.points, self.values))

    def test_promotes_observed_covered_frontier_within_visual_margin(self):
        for point, signal in (((.01, 0.), -80.), ((.3, 0.), -78.),
                              ((3.01, 0.), -60.), ((3.3, 0.), -66.)):
            self.history.observe(point, signal)
        index, evidence = self.history.promote(self.points, self.values)
        self.assertEqual(index, 1)
        self.assertEqual(evidence["original_dbm"], -79.)
        self.assertEqual(evidence["promoted_dbm"], -63.)
        self.assertIsNone(self.history.promote(self.points, [.5, .25, .24]))

    def test_missing_signal_does_not_change_history(self):
        self.history.observe((.01, 0.), -73.)
        self.history.observe((.3, 0.), -69.)
        self.history.observe((.3, 0.), None)
        self.history.observe((.3, 0.), float("nan"))
        self.assertEqual(self.history.estimate(self.points[0]), -71.)

    def test_diagnostic_records_insufficient_support_without_changing_the_rule(self):
        self.history.observe((.01, 0.), -83.)
        self.history.observe((3.01, 0.), -62.)
        self.history.observe((3.3, 0.), -64.)
        first, second = self.history.describe(self.points[:2], self.values[:2])
        self.assertEqual((first["measured_cells"], first["estimated_dbm"]), (1, None))
        self.assertEqual((second["measured_cells"], second["estimated_dbm"]), (2, -63.))
        self.assertIsNone(self.history.promote(self.points, self.values))

    def test_direct_endpoint_readings_can_promote_an_unvisited_frontier(self):
        self.assertIsNone(self.history.promote(self.points, self.values))
        self.assertEqual(promotion_index(self.values, (-82., -65., -62.).__getitem__), 1)

    def test_endpoint_readings_follow_the_frozen_safety_and_visual_gate(self):
        values = (.40, .39, .20, .19)
        for readings in ((-75., -65., -60., -59.), (-82., None, -66., -60.), (None, -61., -60., -59.)):
            with self.subTest(readings=readings):
                self.assertIsNone(promotion_index(values, readings.__getitem__))
        self.assertEqual(promotion_index(values, (-82., -67., None, -60.).__getitem__), 1)

    def test_route_risk_uses_the_actual_old_target_even_with_a_strong_endpoint(self):
        old = {"severe_m": 1.92, "length_m": 2.68, "endpoint_dbm": -61.}
        risky = {"severe_m": 1.80, "length_m": 2., "endpoint_dbm": -55.}
        safer = {"severe_m": 0., "length_m": 3.34, "endpoint_dbm": -68.}
        self.assertEqual(safer_frontier([old, risky, safer]), 2)
        self.assertIsNone(safer_frontier([old, risky, None]))
        self.assertIsNone(safer_frontier([None, safer]))

    def test_final_selection_is_the_only_choice_recorded_in_history(self):
        tracker = Mock()
        tracker.check_cyclic.return_value = False
        record = DeferredFrontierHistory(tracker)
        pose, old, chosen, values = (0., 0.), (1., 0.), (0., 1.), (.4, .37)
        record.add_state_action(pose, old, values)
        tracker.add_state_action.assert_not_called()
        self.assertFalse(record.check_cyclic(pose, chosen, values))
        record.commit(chosen)
        tracker.add_state_action.assert_called_once_with(pose, chosen, values)
