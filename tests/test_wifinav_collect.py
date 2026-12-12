import math
import unittest
from wifinav_collect import classify, nearest, schedule


class CollectTests(unittest.TestCase):
    def test_schedule(self):
        rows = [dict(scene=s, row=i, partition="train") for s in "abc" for i in range(3)]
        ordered = schedule(rows, {"b"})
        self.assertEqual(ordered, schedule(reversed(rows), {"b"}))
        self.assertEqual(len(ordered), 6)
        self.assertEqual({v["scene"] for v in ordered[:2]}, {"a","c"})
        with self.assertRaises(ValueError):
            schedule(rows + rows, {})
        with self.assertRaises(ValueError):
            schedule([dict(rows[0],partition="held")], {})

    def test_labels(self):
        self.assertEqual(classify(19, True, True), "warmup")
        self.assertEqual(classify(20, True, True), "usable")
        self.assertEqual(classify(30, False, True), "off_mesh")
        self.assertEqual(classify(30, True, False), "unknown")

    def test_history(self):
        poses = [(0,0,1),(1,0,2),(1,0,3),(1,0,4)]
        readings = [math.nan,-80,math.nan,-40]
        self.assertIsNone(nearest(poses,readings,0,(1,0)))
        self.assertEqual(nearest(poses,readings,2,(1,0)),-80)
        self.assertEqual(nearest(poses,readings,3,(1,0)),-40)
