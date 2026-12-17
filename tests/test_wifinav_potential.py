import unittest
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from wifinav_potential import bridges,signatures,simple,summarize


def search(p,edges,centers,ref):
    n=len(p)
    w=np.linalg.norm(p[edges[:,0]]-p[edges[:,1]],axis=1)
    m=csr_matrix((w,tuple(edges.T)),shape=(n,n))
    ds,parents=dijkstra(m+m.T,indices=[0,1],return_predecessors=True)
    options=bridges(p,edges,w,centers,ds,parents,ref)
    # Independent doubled graph for each island, including disconnected islands.
    best=np.inf
    for i,c in enumerate(centers):
        bits=signatures(p,edges,[c])
        a,b=edges.T
        ij=(np.r_[a,a+n],np.r_[b+n*bits,b+n*(1-bits)])
        twice=csr_matrix((np.tile(w,2),ij),shape=(n*2,n*2))
        best=min(best,dijkstra(twice+twice.T,indices=0)[1+n*(1-((ref>>i)&1))])
    return best, options[0][0] if options else np.inf


class PotentialTests(unittest.TestCase):
    def test_walk_can_be_too_optimistic(self):
        p=np.array([[0,0],[1,0],[0,1],[1,1],[-1,2],[1,2]],float)
        e=np.array([[0,1],[0,2],[2,3],[2,4],[3,5],[4,5]])
        a,b=search(p,e,[[.1,1.5]],0)
        self.assertAlmostEqual(a,b)
        self.assertTrue(np.isfinite(a))
        self.assertFalse(simple(p[[0,2,4,5,3,2,0,1]]))
        self.assertTrue(simple(p[[0,2,4,5,3,1]]))
        self.assertFalse(simple(np.array([[0.,0.],[2.,2.],[0.,2.],[2.,0.]])))

    def test_random_graphs(self):
        rng=np.random.default_rng(27)
        for _ in range(100):
            p=rng.uniform(-2,2,(17,2))
            edges=np.array(np.where(np.triu(rng.random((17,17))<.17,1))).T
            centers=rng.uniform(-2,2,(3,2))
            a,b=search(p,edges,centers,int(rng.integers(8)))
            self.assertAlmostEqual(a,b)

    def test_no_island(self):
        p=np.array([[0.,0.],[1.,0.]])
        self.assertEqual(search(p,np.array([[0,1]]),[],0),(np.inf,np.inf))

    def test_short_task(self):
        r=dict(length=2.,old='single',bound=3.,wide=None,channel=None,shield=None)
        s=summarize([r])
        self.assertEqual(s['strict_cap'],0)
        self.assertEqual(s['bins']['1.5'],dict(upper=1,found=0))

    def test_bidirectional_filter(self):
        from wifinav_potential import traversable
        class Finder:
            def try_step_no_sliding(self,a,b):
                return a if a[0]==2 else b
        p=np.array([[0.,0.,0.],[1.,0.,0.],[2.,0.,0.]])
        e=np.array([[0,1],[1,2]])
        np.testing.assert_array_equal(traversable(Finder(),p,e),e[:1])
