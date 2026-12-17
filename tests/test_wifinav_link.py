import unittest
import numpy as np
from scipy.spatial import cKDTree
from wifinav_link import matrix, solve, weights, row, Lazy, PICKS
from wifinav_chords import cpu_cells
from wifinav_trade_sites import select


class Reference:
    @staticmethod
    def batch(p, e, tree, db):
        for (a,b),v in cpu_cells(p,e,tree,db).items():
            yield a,b,v


class LinkTest(unittest.TestCase):
    def setUp(self):
        self.engine = Reference()
        self.p = np.array([(0.,0.,0.),(3.,0.,0.),(0.,0.,1.),(3.,0.,1.)])
        self.e = np.array([[0,1],[0,2],[2,3],[1,3]])
        self.tree = cKDTree(self.p[:,::2])
        self.db = np.array([-76.,-76.,-55.,-55.])

    def solve(self,db,unknown):
        def net(worst):
            values = np.where(unknown,-85. if worst else -75.,db)
            w = weights(self.engine,self.p,self.e,self.tree,values)
            return values,matrix(self.e,w,4)
        return row(self.p,self.e,0,1,net,lambda a,b:True,np.array([[1.,.6]]),
                   self.tree,db,unknown,self.engine)

    def test_rescue(self):
        r = self.solve(self.db,np.zeros(4,bool))
        self.assertTrue(r['obvious'] and r['material'])
        self.assertEqual(r['base']['length'],3)
        self.assertEqual(r['alt']['length'],5)
        self.assertAlmostEqual(r['alt']['exposed'],1.)

    def test_no_credit(self):
        for signal,mask,expect in [(-74,False,'same'),(-81,False,'over'),(-60,True,'unknown')]:
            r = self.solve(np.full(4,float(signal)),np.full(4,mask))
            self.assertEqual(r['kind'],expect)
            self.assertFalse(r['material'])

    def test_constraint_and_reverse(self):
        # Straight costs 6.3. Make the mandatory detour more expensive than that.
        self.p[2:,2] = 1.5
        self.tree = cKDTree(self.p[:,::2])
        w = weights(self.engine,self.p,self.e,self.tree,self.db)
        m = matrix(self.e,w,4)
        lazy = Lazy(self.engine,self.p,self.tree,self.db,m)
        self.assertEqual(lazy[2][0][2],lazy[0][1][2][::-1])
        for s,t in [(0,1),(1,0)]:
            line,cost = solve(self.p,m,s,t,lambda a,b:True,(self.tree,self.db,2.,self.engine))
            self.assertEqual(len(line),4)
            self.assertGreater(cost,w[0])

    def test_physical_guard(self):
        m = matrix(self.e,np.array([3.,1.,3.,1.]),4)
        line,cost = solve(self.p,m,0,1,lambda a,b:max(a,b)>1,None)
        self.assertEqual((line,cost),([0,2,3,1],5.))

    def test_site_gate(self):
        a = dict(change=0,groups=0,over=0,unknown=0,material=0,extra=None)
        b = dict(a,change=1,groups=1,material=1,extra=1.)
        self.assertEqual(select({0:a,1:b}),1)
        self.assertEqual(select({0:a,1:dict(b,unknown=1)}),0)
        self.assertEqual(len(PICKS),6)
