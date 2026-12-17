import unittest
import numpy as np
from scipy.sparse import csr_matrix
from wifinav_dense_paths import edges,shortest


class DenseTest(unittest.TestCase):
    def test_graph(self):
        p=np.array([[0.,0.,0.],[.02,0.,0.],[0.,0.,.02],[.02,0.,.02]])
        ij,d=edges(p,p)
        self.assertEqual(len(d),6)
        m=csr_matrix((d,tuple(ij.T)),shape=(4,4))
        m=m+m.T
        self.assertEqual(shortest(m,0,3,lambda a,b:True),[0,3])
        route=shortest(m,0,3,lambda a,b:(a,b)!=(0,3))
        self.assertEqual(len(route),3)
        self.assertTrue(np.isinf(m[3,0]))
        self.assertEqual(len(edges(p[1:],p[1:])[1]),2)
