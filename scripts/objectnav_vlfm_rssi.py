"""Conservative VLFM frontier reordering using only visited RSSI samples."""
import math
from statistics import median


# Frozen before the paired pilot. Positions are in VLFM's episodic XY frame.
CELL_M = .25
SUPPORT_RADIUS_M = .75
MIN_CELLS = 2
SEVERE_DBM = -75.
COVERED_DBM = -67.
MAX_VISUAL_GAP = .10
CANDIDATES = 3
MIN_ROUTE_SAVING_M = .25


def safer_frontier(readings):
    """Compare the actually selected frontier (first) against visual alternatives."""
    original = readings[0]
    if original is None:
        return None
    eligible = [i for i, option in enumerate(readings[1:], 1) if option is not None
                and original["severe_m"] - option["severe_m"] >= MIN_ROUTE_SAVING_M]
    return min(eligible, key=lambda i: (readings[i]["severe_m"], readings[i]["length_m"], i), default=None)


class DeferredFrontierHistory:
    """Let VLFM choose normally, then record only the destination actually sent to PointNav."""

    def __init__(self, tracker):
        self.tracker = tracker
        self.check_cyclic = tracker.check_cyclic
        self.context = None

    def add_state_action(self, robot_xy, _frontier, values):
        self.context = (robot_xy, values)

    def commit(self, frontier):
        robot_xy, values = self.context
        self.tracker.add_state_action(robot_xy, frontier, values)


def promotion_index(values, estimate):
    """Apply the same promotion rule to either historical or queried RSSI."""
    if len(values) < 2:
        return None
    weak = estimate(0)
    if weak is None or weak >= SEVERE_DBM:
        return None
    for index in range(1, min(len(values), CANDIDATES)):
        if values[0] - values[index] > MAX_VISUAL_GAP:
            continue
        strong = estimate(index)
        if strong is not None and strong >= COVERED_DBM:
            return index
    return None


class SignalFrontiers:
    def __init__(self):
        self.cells = {}

    def observe(self, xy, rssi):
        if rssi is not None and math.isfinite(rssi):
            point = tuple(map(float, xy))
            cell = tuple(math.floor(axis / CELL_M) for axis in point)
            self.cells[cell] = (point, float(rssi))

    def support(self, xy):
        supported = [signal for point, signal in self.cells.values()
                     if math.dist(xy, point) <= SUPPORT_RADIUS_M]
        return len(supported), median(supported) if len(supported) >= MIN_CELLS else None

    def estimate(self, xy):
        return self.support(xy)[1]

    def describe(self, points, values):
        candidates = []
        for point, value in zip(points, values):
            count, rssi = self.support(point)
            candidates.append({"xy": list(map(float, point)), "visual_score": float(value),
                               "measured_cells": count, "estimated_dbm": rssi})
        return candidates

    def promote(self, points, values):
        """Return a promotion and its evidence, or keep the original ordering."""
        index = promotion_index(values, lambda i: self.estimate(points[i]))
        if index is None:
            return None
        return index, promotion_evidence(points, index, self.estimate(points[0]), self.estimate(points[index]))


def promotion_evidence(points, index, lead_dbm, promoted_dbm):
    return {"original_xy": list(map(float, points[0])), "promoted_xy": list(map(float, points[index])),
            "original_dbm": lead_dbm, "promoted_dbm": promoted_dbm}
