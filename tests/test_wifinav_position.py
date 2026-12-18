import unittest
from wifinav_position import decision


class APSelection(unittest.TestCase):
    def test_bad_original_has_priority(self):
        self.assertEqual(decision('keep',dict(failed=['space']),[1]),'repair')
        self.assertEqual(decision('limited',dict(failed=['ground']),[]),'blocked')

    def test_only_independent_triggers(self):
        for g in ['mixed','keep','limited']:
            self.assertEqual(decision(g,dict(failed=[]),[1]),g)
        self.assertEqual(decision('probe',dict(failed=[]),[1]),'compare')
        self.assertEqual(decision('bottleneck',dict(failed=[]),[]),'no_candidate')
        with self.assertRaises(ValueError):
            decision('model',dict(failed=[]),[1])


class Screen(unittest.TestCase):
    def test_only_certified_signal_counts(self):
        from wifinav_position_compare import score
        import numpy as np
        from scipy.sparse import csr_matrix
        p=np.array([[0.,0.,0.],[1.,0.,0.],[2.,0.,0.]])
        mat=csr_matrix([[0.,1.,0.],[1.,0.,1.],[0.,1.,0.]])
        for db,kind in [([-75.]*3,'same'),([-76.]*3,'same'),([-70.,np.nan,-60.],'unknown')]:
            a=np.array(db)
            result,_=score(p,mat,[(0,[0,1,2])],a,~np.isfinite(a),np.empty((0,2)))
            self.assertEqual(result['kinds'][kind],1)
            self.assertEqual(result['change'],0)

    def test_detour_without_evidence_of_an_island(self):
        import numpy as np
        from scipy.sparse import csr_matrix
        from wifinav_position_compare import score
        p=np.array([[0.,0.,0.],[1.5,0.,0.],[3.,0.,0.],[0.,0.,1.],[3.,0.,1.]])
        e=np.array([[0,1],[1,2],[0,3],[3,4],[4,2]])
        m=csr_matrix((np.linalg.norm(p[e[:,0]]-p[e[:,1]],axis=1),tuple(e.T)),shape=(5,5))
        for obstacles,c in [([],0),([[1.5,.5]],1)]:
            v,_=score(p,m+m.T,[(1,[0,1,2])],np.array([-80.,-90.,-80.,-63.,-64.]),
                      np.zeros(5,bool),np.array(obstacles))
            self.assertEqual(v['change'],c)
            self.assertEqual(v['material'],1)


class UpperBound(unittest.TestCase):
    def test_allow_or_exclude_detour(self):
        import numpy as np
        from wifinav_position_bound import span_bound
        p=np.array([[0.,0.,0.],[3.,0.,0.],[0.,0.,1.],[3.,0.,1.]])
        e=np.array([[0,1],[0,2],[2,3],[3,1]])
        cost=np.array([3.,1.,3.,1.])
        self.assertGreaterEqual(span_bound(p,e,cost,0,1,p[:2,::2],5),3.)
        self.assertEqual(span_bound(p,e,cost,0,1,p[:2,::2],4),0.)

    def test_sub_five_cm_good_run(self):
        from wifinav_position_compare import measure
        import numpy as np
        p=np.array([[0.,.3,0.],[.04,.3,0.],[.08,.3,0.]])
        self.assertAlmostEqual(measure(p,[0,1,2],np.array([-80.,-70.,-80.]))['high'],.08)


class BlindProposal(unittest.TestCase):
    def test_both_rounds_and_tie(self):
        from wifinav_position_sight import propose
        points=[dict(rank=i) for i in [3,4,2]]
        one=dict(scores=[[1,2],[3,3],[3,3]])
        two=dict(scores=[[1,2],[1,2],[2,1]])
        self.assertEqual(propose(points,[one,two]),0)
        self.assertEqual(propose(points,[one,one]),2)
