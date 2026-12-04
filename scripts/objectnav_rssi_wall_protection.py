"""Causal alternatives to changing RSSI modes on weak historical matches."""

TOLERANCE_DB = 3.0
LOCAL_UNKNOWN_M = 0.25
LOCAL_REACH_M = 2.5

REPAIRS = ("support_only", "consistent_vote", "bounded_vote", "clear_connector")


def repaired_forecasts(row, legacy, previous, insufficient):
    """Retain legacy when a large unsupported shift has no local corroboration."""
    if not insufficient:
        return dict.fromkeys(REPAIRS, previous)

    change = previous - legacy
    margin = TOLERANCE_DB * 0.5
    limited = legacy + min(margin, max(-margin, change))
    consistent = previous if abs(change) <= TOLERANCE_DB else legacy
    nearby_clear = (float(row["nearest_m"]) <= LOCAL_REACH_M
                    and int(row["nearest_bridge_hits"]) == 0
                    and float(row["nearest_bridge_unknown_m"]) <= LOCAL_UNKNOWN_M)
    near = float(row["nearest_dbm"])
    locally_confirmed = (nearby_clear and abs(near - previous) <= TOLERANCE_DB
                         and abs(near - legacy) <= 2.0 * TOLERANCE_DB)
    return {
        "support_only": legacy,
        "consistent_vote": consistent,
        "bounded_vote": limited,
        "clear_connector": near if locally_confirmed else consistent,
    }
