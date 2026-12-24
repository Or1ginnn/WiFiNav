"""Small synthetic controls for the isolated indoor field audit."""
import unittest

import numpy as np

from wifinav_field_transect import quarter_turn
from wifinav_rotation import coverage, compare
from wifinav_ray_union import power


class RotationTest(unittest.TestCase):
    def test_vertical_axis_and_square_array(self):
        xyz = np.array([[1.,-3.,4.],[-2.,5.,-.7]])
        np.testing.assert_array_equal(quarter_turn(xyz),[[3,1,4],[-5,-2,-.7]])
        rays = [([],[],3e-8,1.e-4j,.8,-.5),([1],[],3.04e-8,2.e-4,1.1,.3)]
        rotated = [(*r[:-1],r[-1]+np.pi/2) for r in rays]
        self.assertAlmostEqual(power(rays),power(rotated),places=10)

    def test_linear_mean_and_radius(self):
        ij = np.array([[0,0],[1,0],[1,1]])
        db = np.array([-80.,-70.,-80.])
        v = coverage(ij,db,1)
        np.testing.assert_allclose(v,10*np.log10([5.5,4.,5.5])-80)
        np.testing.assert_allclose(coverage(ij,np.column_stack((db,db-1)),1),
                                   np.column_stack((v,v-1)))

    def test_gap_and_diagonal_corner_do_not_leak(self):
        ij = np.array([[0,0],[1,1],[0,2]])
        db = np.array([-75.,-64.,-51.])
        np.testing.assert_allclose(coverage(ij,db,5),db)
        np.testing.assert_allclose(coverage(ij,db,0),db)

    def test_threshold_and_delta_are_strict(self):
        r = compare(np.array([-76.,-72.,-79.,-80.]),np.array([-75.,-75.,-76.,-72.]))
        self.assertEqual((r['weak0'],r['weak1'],r['both'],r['flips'],r['gt3']),(3,1,1,2,1))


if __name__=='__main__':
    unittest.main()
