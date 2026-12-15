import unittest
import numpy as np
from audit_wifinav_grid_timing import project


class GridTiming(unittest.TestCase):
    def test_floor_area_and_pooled_misses(self):
        w = np.array([[100,25],[900,225]])
        cost = np.array([[.01,.01],[.02,.02]])
        rates = np.array([[0,0],[.5,.5]])
        first,miss,total,bounds = project(w,cost,rates,2.)
        np.testing.assert_allclose(first,[19,4.75])
        np.testing.assert_allclose(miss,[450,112.5])
        np.testing.assert_allclose(total,[919,229.75])
        np.testing.assert_allclose(bounds,[total,total])

    def test_no_omitted_primary_cost(self):
        w = np.ones((2,1))
        first,miss,total,bounds = project(w,w,np.zeros((2,2)),1.)
        self.assertEqual(total[0],2.)
        self.assertEqual(bounds[0,0],first[0])
        self.assertEqual(miss[0],0.)
