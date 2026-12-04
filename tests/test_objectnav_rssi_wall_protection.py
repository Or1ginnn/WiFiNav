import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from objectnav_rssi_wall_protection import repaired_forecasts


class WallProtectionTests(unittest.TestCase):
    def test_unobserved_bridge_does_not_justify_large_mode_change(self):
        row = {"nearest_m": 1.0, "nearest_bridge_hits": 0, "nearest_bridge_unknown_m": 0.6, "nearest_dbm": -76.0}
        predictions = repaired_forecasts(row, -60.0, -76.0, True)
        self.assertEqual(predictions["support_only"], -60.0)
        self.assertEqual(predictions["bounded_vote"], -61.5)
        self.assertEqual(predictions["consistent_vote"], -60.0)
        self.assertEqual(predictions["clear_connector"], -60.0)

    def test_matching_evidence_passes_through_unchanged(self):
        predictions = repaired_forecasts({}, -60.0, -76.0, False)
        self.assertEqual(set(predictions.values()), {-76.0})

    def test_clear_local_sample_must_agree_with_both_modes(self):
        row = {"nearest_m": 2.0, "nearest_bridge_hits": 0, "nearest_bridge_unknown_m": 0.1, "nearest_dbm": -65.0}
        self.assertEqual(repaired_forecasts(row, -60.0, -66.0, True)["clear_connector"], -65.0)
        row["nearest_dbm"] = -67.0
        self.assertEqual(repaired_forecasts(row, -60.0, -66.0, True)["clear_connector"], -60.0)


if __name__ == "__main__":
    unittest.main()
