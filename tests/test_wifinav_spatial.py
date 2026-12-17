from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from wifinav_spatial import peak,score


class SpatialTest(unittest.TestCase):
    def test_pacing(self):
        points = [[-1,0],[0,0]]+[[.005,0],[0,0]]*6+[[1,0]]
        self.assertAlmostEqual(peak(points,[1]+[0]*12+[1],[1]+[.005]*12+[1]),2.06)

    def test_exact_and_backwards(self):
        for x,expected in ((.05,1.),(.0499,2.0499)):
            p = [[-1,0],[0,0],[x,0],[x+1,0]]
            for pts in (p,p[::-1]):
                self.assertAlmostEqual(peak(pts,[1,0,1],[1,x,1]),expected)

    def test_bend_and_trailing_gap(self):
        p = [[-1,0],[0,0],[.03,0],[.03,.03],[.03,1.03],[.03,1.04]]
        self.assertAlmostEqual(peak(p,[1,0,0,1,0],[1,.03,.03,1,.01]),2.06)

    def test_bounds(self):
        p = np.array([[0,0],[1.1,0],[1.16,0],[2.26,0]])
        self.assertEqual(score((p,np.arange(3),np.diff(p[:,0])),np.array([-76,-75,-80]),
                               np.array([False,True,False]))['verdict'],'unknown')

    def test_nan(self):
        with self.assertRaises(ValueError):
            peak([[0,0],[1,0]],[True],[np.nan])
