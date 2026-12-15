import unittest
import numpy as np
from wifinav_radio_confirm import confirm


class ConfirmationTest(unittest.TestCase):
    def test_only_replace_through_only_with_search(self):
        d = dict(votes=np.array([0,0,1,2]),clean=np.array([-199.,-145.,-90.,-79.]),
                 unstable=np.array([[False]*3]*3+[[False,True,False]]))
        r = confirm(d, np.array([[-70.,-71.],[np.nan,np.nan],[-65.,-75.]]))
        self.assertEqual(r["clean"].tolist(),[-70.,-145.,-90.,-79.])
        self.assertEqual(r["votes"].tolist(),[2,0,3,2])
        self.assertEqual(r["supported"][:,1].tolist(),[True,False,False,False])
        self.assertEqual(d["clean"][0],-199.)

    def test_zero_sites(self):
        d = dict(votes=np.array([],dtype=int),clean=np.array([]),
                 unstable=np.empty((0,3),bool))
        self.assertEqual(confirm(d,np.empty((0,2)))["supported"].shape,(0,3))
