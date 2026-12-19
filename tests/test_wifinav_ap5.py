import unittest
import numpy as np
from scipy.spatial import cKDTree
from wifinav_ap5 import contrast, probes


class Screening(unittest.TestCase):
    def test_obstruction_alone_cannot_win(self):
        d = np.ones((10,5,3),int)
        d[:4,:,:] = 0
        d[:,3,1:] = 0
        good = np.ones((10,4),bool)
        x = contrast(d,good,.1)
        self.assertEqual(x[0],0.)
        self.assertGreater(x[1],0.)
        good[:,2] = False
        self.assertTrue((contrast(d,good,.1)==0).all())

    def test_only_shortest_and_local_samples(self):
        t = cKDTree([[x*.02,z*.02] for x in range(51) for z in range(26)])
        a,b,c = probes([[0.,0.],[1.,0.]],t)
        self.assertAlmostEqual(len(a)*c,1.)
        self.assertTrue(np.all(a[:,0,1]==0))
        self.assertTrue(np.all(b.sum(axis=1)==1))
