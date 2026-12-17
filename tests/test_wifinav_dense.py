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

    def test_no_manufactured_detour(self):
        from wifinav_dense_check import decide
        for value in (0.,2.):
            original=dict(low=value,high=value)
            state,answer,_=decide(original,lambda _:self.fail("should not run"))
            self.assertIs(answer,original)
            self.assertEqual(state,"same")
        self.assertEqual(decide(dict(low=1.,high=2.5),None)[0],"uncertain")

    def test_bounds(self):
        from wifinav_dense_check import decide
        base=dict(low=3.,high=3.,length=4.)
        self.assertEqual(decide(base,lambda _:None)[0],"infeasible")
        best=dict(length=5.,high=2.1)
        for length,expected in [(5.,"change"),(6.,"uncertain")]:
            safe=dict(length=length,high=2.)
            state,answer,_=decide(base,lambda pess:safe if pess else best)
            self.assertEqual(state,expected)
            self.assertIs(answer,safe if length==5. else None)

    def test_real_search(self):
        from wifinav_dense_check import Routes
        p=np.array([[i*.02,0.,j*.02] for j in range(6) for i in range(110)])
        ij,d=edges(p,p)
        db=np.where(p[:,2]>.07,-60.,-80.)
        routes=Routes(dict(p=p,xyz=p,ij=ij),db,np.zeros(len(p),bool),lambda i,j:True)
        x=routes.solve(0,109,False)
        self.assertLessEqual(x['high'],2.)
        self.assertGreater(x['length'],2.18)
        self.assertEqual([x['line'][0],x['line'][-1]],[0,109])

    def test_lower_bound_limits_only_work(self):
        from wifinav_dense_bound import bounded_search
        from wifinav_dense_check import Routes
        p=np.array([[i*.02,0.,j*.02] for j in range(6) for i in range(110)])
        z=dict(p=p,xyz=p,ij=edges(p,p)[0])
        eng=Routes(z,np.where(p[:,2]>.07,-60.,-80.),np.zeros(len(p),bool),lambda i,j:True)
        full=eng.solve(0,109,False)
        self.assertIsNone(bounded_search(z,eng,0,109,2.19))
        b=bounded_search(z,eng,0,109,full['length']+1e-6)
        self.assertAlmostEqual(b['length'],full['length'])
