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
        if len(points) < 2:
            return None
        weak = self.estimate(points[0])
        if weak is None or weak >= SEVERE_DBM:
            return None
        for index in range(1, min(len(points), CANDIDATES)):
            if values[0] - values[index] > MAX_VISUAL_GAP:
                continue
            strong = self.estimate(points[index])
            if strong is not None and strong >= COVERED_DBM:
                return index, {"original_xy": list(map(float, points[0])),
                               "promoted_xy": list(map(float, points[index])),
                               "original_dbm": weak, "promoted_dbm": strong}
        return None
