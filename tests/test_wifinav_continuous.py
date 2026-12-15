import math
import random
import unittest
from wifinav_continuous import connect, search, segment, solve, PRECISION


class ContinuousTests(unittest.TestCase):
    def test_direction_and_boundary(self):
        g = [[],[],[]]
        connect(g,0,1,[(-80,1.6),(-75,.2),(-80,.5)])
        connect(g,1,2,[(-80,1.5)])
        self.assertTrue(search(g,0,2,2))
        self.assertTrue(search(g,2,0,2))
        self.assertIsNone(search(g,0,2,1.99))
        self.assertEqual(segment([(-80,1),(-67,0),(-82,1)])[-2:],(2,True))
        with self.assertRaises(ValueError):
            segment([(math.nan,.1)])

    def test_nondominance(self):
        g = [[],[],[],[]]
        connect(g,0,2,[(-80,1.6)])
        connect(g,0,1,[(-80,1.5)])
        connect(g,1,2,[(-60,.3),(-80,.3)])
        connect(g,2,3,[(-80,1.1)])
        self.assertEqual(solve(g,0,3,3)[0][0],[0,1,2,3])

    def test_no_solution(self):
        g = [[],[],[]]
        connect(g,0,2,[(-80,3)])
        connect(g,0,1,[(-80,2.2)])
        connect(g,1,2,[(-68,2)])
        (path,_),lo,hi = solve(g,0,2,3)
        self.assertEqual(path,[0,1,2])
        self.assertTrue(lo<2.2<=hi and hi-lo<=PRECISION)

    def test_internal_run(self):
        g = [[],[]]
        connect(g,0,1,[(-60,1),(-80,2.01),(-70,1)])
        self.assertIsNone(search(g,0,1,2))

    def test_exhaustive_walks(self):
        rng = random.Random(26)
        for _ in range(50):
            g = [[] for i in range(4)]
            links = [[] for i in g]
            for a,b in [(0,1),(1,2),(2,3),(0,2),(1,3)]:
                values = [rng.choice([-75,-80]) for _ in range(rng.randint(1,5))]
                connect(g,a,b,[(x,.5) for x in values])
                links[a].append((b,values))
                links[b].append((a,values[::-1]))
            # Independent expanded graph, lengths and tail in half-metre ticks.
            costs = {(0,0):0}
            for i in range(20):
                for (u,t),c in list(costs.items()):
                    for v,vals in links[u]:
                        n = t
                        for x in vals:
                            n = n+1 if x < -75 else 0
                            if n>4:
                                break
                        else:
                            costs[v,n] = min(costs.get((v,n),math.inf), c+len(vals))
            best = min((c for (v,n),c in costs.items() if v==3),default=math.inf)
            ans = search(g,0,3,2)
            self.assertEqual(best,math.inf if ans is None else 2*ans[1])
            self.assertEqual(bool(ans),bool(search(g,3,0,2,existence=True)))

    def test_dust_and_split_recovery(self):
        from wifinav_continuous import guarded_peak
        for gap,possible in [(1e-8,False),(.049,False),(.05,True)]:
            g = [[],[],[]]
            left = [(-80,1.4),(-75,gap/2)]
            right = [(-70,gap/2),(-80,1.4)]
            connect(g,0,1,left,.05)
            connect(g,1,2,right,.05)
            self.assertEqual(bool(search(g,0,2,2)),possible)
            self.assertEqual(bool(search(g,2,0,2)),possible)
            self.assertEqual(guarded_peak(left+right,.05)<=2,possible)
        self.assertEqual(guarded_peak([(-80,2),(-70,.02)],.05),2)

    def test_overlapping_graph_nodes_cannot_earn_recovery(self):
        g = [[],[],[],[]]
        connect(g,0,1,[(-80,1.5)],.05)
        connect(g,1,2,[(-65,5.96e-8)],.05)
        connect(g,2,3,[(-80,1.5)],.05)
        self.assertIsNone(search(g,0,3,2))

    def test_sustained_recovery_against_expanded_graph(self):
        # Independent transitions in centimetres. A short gap counts only
        # once a subsequent severe segment ends it. Include walks with cycles.
        rng = random.Random(140)
        for _ in range(60):
            graph = [[] for i in range(4)]
            links = [[] for i in graph]
            for u,v in [(0,1),(1,2),(2,3),(0,2),(1,3)]:
                runs = [(rng.choice([True,False]),rng.choice([1,4,6,80,135,150]))
                        for _ in range(rng.randint(1,3))]
                connect(graph,u,v,[(-80 if bad else -70,d/100) for bad,d in runs],.05)
                links[u].append((v,runs))
                links[v].append((u,runs[::-1]))
            costs = {(0,0,0):0}
            while True:
                before = costs.copy()
                for (u,tail,pending),c in before.items():
                    for v,runs in links[u]:
                        t,p = tail,pending
                        for bad,d in runs:
                            if bad:
                                t,p = t+p+d,0
                                if t>200:
                                    break
                            elif t:
                                p+=d
                                if p>=5:
                                    t,p = 0,0
                        else:
                            costs[v,t,p] = min(costs.get((v,t,p),math.inf),c+sum(d for _,d in runs))
                if costs==before:
                    break
            best = min((c for (v,t,p),c in costs.items() if v==3),default=math.inf)
            result = search(graph,0,3,2)
            self.assertEqual(best,math.inf if result is None else round(100*result[1]))
