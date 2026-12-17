from pathlib import Path
import sys
import unittest

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from wifinav_detour import alternatives, graph, obstacles, pairs, evaluate, summarize, trace
from scipy.sparse.csgraph import dijkstra


class DetourTest(unittest.TestCase):
    def example(self,block=None):
        m=np.ones((151,251),bool)
        if block:
            m[block]=False
        p,g,_=graph(m,np.zeros(2),0,lambda x:x,lambda a,b:True)
        index=cKDTree(p[:,[0,2]])
        s,t=index.query([[.1,1.5],[4.9,1.5]])[1]
        dist,pred=dijkstra(g,indices=s,return_predecessors=True)
        base=trace(pred,s,t)
        return g,list(alternatives(p,g,index,base,obstacles(m,np.zeros(2))))

    def test_open_area_does_not_count_as_two_corridors(self):
        _,a=self.example()
        self.assertTrue(a)
        self.assertTrue(all(not x[2] for x in a))

    def test_obstacle_and_determinism(self):
        g,a=self.example(np.s_[40:111,105:146])
        self.assertTrue(any(h for _,_,h in a))
        r=list(pairs(g,'example'))
        self.assertEqual(r,list(pairs(g,'example')))
        self.assertEqual(len(r),len({tuple(sorted((p[0],p[-1]))) for _,_,p in r}))
        self.assertEqual(len(r),128)

    def test_single_passage_and_no_corner_cut(self):
        _,a=self.example(np.s_[15:,105:146])
        # Tied paths can fan out in the open area but share the only door.
        self.assertFalse(any(h for _,_,h in a))
        m=np.zeros((11,16),bool)
        np.fill_diagonal(m[:6,:6],True)
        m[5,5:]=True
        _,g,_=graph(m,np.zeros(2),0,lambda x:x,lambda a,b:True)
        self.assertEqual(g[0].nnz,0)
        self.assertGreater(g.nnz,0)

    def test_bounds(self):
        self.assertEqual(evaluate([(-82.,1.5,False),(-60.,.06,True),(-95.,1.,False)])['state'],'border')
        self.assertEqual(evaluate([(-82.,2.06,False)])['state'],'over')
        self.assertEqual(evaluate([(-75.,3.,False)])['state'],'pass')

    def test_floor_decisions(self):
        def case(j,a,b):
            return dict(panel=j,base=dict(state=a),choices=[dict(islands=[0],state=b)]*2)
        rows=[case(i%2,'pass','pass') for i in range(4)]
        self.assertEqual(summarize(rows)['group'],'probe')
        self.assertEqual(summarize(rows[:3])['group'],'limited')
        self.assertEqual(summarize(rows+[case(0,'over','pass')])['group'],'keep')
        self.assertEqual(summarize([case(i%2,'over','over') for i in range(4)])['group'],'bottleneck')

    def test_confirmation_gate(self):
        from wifinav_detour_report import decision
        for a in ['probe','bottleneck','limited','keep','contrast']:
            self.assertEqual(decision(a,a),a)
            if a!='probe':
                self.assertEqual(decision(a,'probe'),'mixed')
                self.assertEqual(decision('probe',a),'mixed')
