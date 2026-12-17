import unittest
import numpy as np
from test_wifinav_site import fixture
from wifinav_branch_sites import incidence,rank


class BranchSites(unittest.TestCase):
    def test_direction(self):
        z,g=fixture()
        z['rx']=np.zeros((9,3))
        m=np.zeros((9,4))
        m[:3,0]=3
        m[:6,1]=3
        m[3:6,2]=3
        s=rank(incidence(g,z),m)
        self.assertGreater(s[0,0],0)
        self.assertEqual(s[1:].sum(),0)
        m[6:]=3
        g[0].append(g[0][1])
        np.testing.assert_equal(s,rank(incidence(g,z),m))

    def test_no_channel(self):
        z,g=fixture()
        g[0][1]['islands']=[]
        self.assertIsNone(incidence(g,z))
