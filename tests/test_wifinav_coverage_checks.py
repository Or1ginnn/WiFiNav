import unittest

import numpy as np

from wifinav_coverage_checks import confusion, longest, profiles


class CoverageChecksTest(unittest.TestCase):
    def test_threshold_and_centres(self):
        self.assertEqual(longest([-75.] * 10), 0)
        self.assertEqual(longest([-80.] * 7), 6)
        self.assertEqual(longest([-80.] * 8), 7)
        self.assertEqual(longest([-80.] * 4 + [-75.] + [-80.] * 5), 4)

    def test_grid_gaps(self):
        # Horizontal line far from the interior room dividers.
        a = np.array([[x, 30] for x in range(20) if x != 10])
        self.assertEqual([len(row) for row in profiles(a)], [10, 9])

    def test_walls_on_and_between_centres(self):
        # The wall at x=8.4 m contains index 28. Neither side can use that centre.
        g = np.array([[x, 30] for x in range(19, 37)])
        self.assertEqual([len(row) for row in profiles(g)], [9, 8])
        # The y=3.4 m wall crosses the vertical profile between indices 11 and 12.
        h = np.array([[2, y] for y in range(7, 20)])
        self.assertEqual([len(row) for row in profiles(h)], [8])

    def test_confusion(self):
        a = np.array([True, True, False, False])
        b = np.array([True, False, True, False])
        self.assertEqual(confusion(a, b),
                         dict(n=4, positive=2, hit=1, false_alarm=1, missed=1))


if __name__ == "__main__":
    unittest.main()
