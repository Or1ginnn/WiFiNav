import unittest
import numpy as np

from wifinav_radio_stress import THROUGH, report, review


class ReviewTest(unittest.TestCase):
    def test_no_vote_for_direct_estimates(self):
        method = np.array([THROUGH,THROUGH,THROUGH,2,3])
        db = np.array([-190.,-141.,-170.,-80.,-75.])
        a = np.array([[np.nan,np.nan],[-72.,np.nan],[np.nan,-66.],
                      [-70.,-99.],[-75.,-73.]])
        r = review(method,db,a)
        self.assertEqual(r["stage"].tolist(),[3,1,2,0,0])
        self.assertEqual(r["clean"].tolist(),[-190.,-72.,-66.,-80.,-75.])
        self.assertEqual(r["votes"].tolist(),[0,1,1,3,3])
        self.assertEqual(report(r)["flips"],[1,1,0])
        self.assertEqual(report(r)["supported"],[1,1,2])

    def test_no_unreviewed_primary(self):
        with self.assertRaises(ValueError):
            review(np.array([1]),np.array([-70.]),np.array([[-68.,-69.]]))
