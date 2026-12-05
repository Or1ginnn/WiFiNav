"""Safety and accuracy accounting for the isolated unknown-map RSSI guard."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_objectnav_rssi_unknown_map import guarded_prediction, step_predictions, summarize


class UnknownMapGuardTest(unittest.TestCase):
    def test_blocks_only_positive_adjustments_at_or_above_half_unknown(self):
        history = np.array([-78., -78., -78., -78.])
        corrected = np.array([-72., -72., -80., -78.])
        actual = guarded_prediction(history, corrected, np.array([.499, .5, .99, 1.]))
        np.testing.assert_array_equal(actual, [-72., -78., -80., -78.])

    def test_all_arms_share_the_no_packet_fallback(self):
        predictions, unknown = step_predictions(None, np.array([0., 0.]), 1.,
                                                np.empty((0, 2)), np.empty(0), np.array([[1., 1.]]))
        np.testing.assert_equal(predictions, np.full((3, 1), predictions[0, 0]))
        self.assertEqual(unknown, [None])

    def test_scoring_keeps_reference_less_rows_out_of_numeric_denominator(self):
        estimates = {"history": -74., "local_map": -76., "unknown_guard": -76.}
        rows = [{"truth_dbm": truth, "packets": count, "predictions": estimates}
                for truth, count in [(-76., 1), (-75., 1), (None, 1), (-76., 0)]]
        score = summarize(rows)
        self.assertEqual((score["candidates"], score["n"], score["weak"], score["strong"]), (4, 2, 1, 1))
        self.assertEqual(score["methods"]["history"]["weak_as_safe"], 1)
        self.assertEqual(score["methods"]["unknown_guard"]["safe_as_weak"], 1)
