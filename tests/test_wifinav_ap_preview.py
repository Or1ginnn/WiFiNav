from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from wifinav_ap_preview import choose, zones


class PreviewTest(unittest.TestCase):
    def test_prefer_unrepresented_area_and_skip_invalid_and_adjacent(self):
        p = np.array([[0,0],[10,0],[5,0],[20,0],[.5,0]])
        args = p, 0, np.array([0,1,1,0,1]), np.zeros(5), np.array([1,1,2,3,4])
        self.assertEqual(choose(*args), [0,2,1])
        self.assertEqual(choose(*args), [0,2,1])

    def test_narrow_passage_and_unsorted_grid(self):
        p = np.argwhere(np.ones((130,60))).astype(float)
        p = p[(p[:,0]<60)|(p[:,0]>70)|(p[:,1]==25)][::-1]*.02
        z, d = zones(p, np.array([[.1,.1],[2,.1],[1.3,2]]))
        self.assertTrue(z[0] and z[1] and z[0]!=z[1])
        self.assertGreater(d[2],.03)

    def test_balanced(self):
        p = np.column_stack([np.arange(40)*2, np.zeros(40)])
        picked = choose(p, 0, np.ones(40), np.arange(40)%3, np.ones(40))
        self.assertEqual(len(set(picked)),16)
        self.assertEqual([i%3 for i in picked[1:]],[0,1,2]*5)
