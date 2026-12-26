"""Independent finite-graph checks for the hysteretic A* route solver."""
from collections import defaultdict
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from wifinav_physical_routes import Graph, LAYOUTS, library, strict, values
from wifinav_potential import simple
from wifinav_recovery import peak
from wifinav_trade import price, TIE


def simple_paths(edges, start, goal):
    adj = defaultdict(list)
    for i,j in edges:
        adj[i].append(j)
        adj[j].append(i)

    def visit(seq):
        if seq[-1] == goal:
            yield seq
            return
        for j in adj[seq[-1]]:
            if j not in seq:
                yield from visit(seq+[j])
    return list(visit([start]))


def trajectory(p, spans, path):
    xyz = [p[path[0]]]
    ids, steps = [], []
    for a,b in zip(path,path[1:]):
        parts = spans[min(a,b),max(a,b)]
        if a > b:
            parts = parts[::-1]
        length = math.dist(p[a],p[b])
        current = 0.
        for site,ds in parts:
            current += ds
            xyz.append(p[a]+(p[b]-p[a])*current/length)
            ids.append(site)
            steps.append(ds)
    return np.array(xyz)[:,::2],ids,steps


def oracle(trace, gain, power):
    """Evaluate chronological measurements, without invoking any solver code."""
    xz,ids,steps = trace
    on = [i for i,w in enumerate(power) if w]
    selected = None
    signals = []
    for site in ids:
        rss = {i:power[i]+gain[i,site] for i in on}
        strongest = max(on,key=rss.get)
        if selected is None or rss[strongest] >= rss[selected]+3:
            selected = strongest
        signals.append(rss[selected])
    return dict(peak=peak(xz,np.asarray(signals)<-75,np.asarray(steps)),
                cost=price(zip(signals,steps)))


class TestPhysicalSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        src = Path(__file__).resolve().parents[1]/'tools/wifinav_physical_search.cpp'
        dst = Path(cls.tmp.name)/'search.so'
        subprocess.run(['c++','-std=c++17','-O3','-fPIC','-ffp-contract=off',
                        '-shared',str(src),'-o',str(dst)],check=True)
        cls.lib = library(dst)

    def graph(self,p,spans,gain,start,goal):
        offsets = np.cumsum([0]+[len(z) for z in spans.values()])
        ids,d = zip(*(pair for z in spans.values() for pair in z))
        g = Graph(self.lib,p,np.asarray(list(spans)),(offsets,ids,d),gain,start,goal)
        self.addCleanup(g.close)
        return g

    def test_directed_exhaustive(self):
        """Compare all 63 layouts, in both directions, for six random fields."""
        rng = np.random.default_rng(526)
        p = np.array([[0,0,0],[1,0.06,-.5],[1,0,1],[2,0,-.65],[2,-.03,.93],[3,0,0.]])
        edges = ((0,1),(0,2),(1,2),(1,3),(1,4),(2,4),(3,4),(3,5),(4,5))
        spans = {}
        for i,(a,b) in enumerate(edges):
            length = math.dist(p[a],p[b])
            spans[a,b] = [(3*i,length*.45),(3*i+1,.02),(3*i+2,length*.55-.02)]
        checks = improved = infeasible = loops = 0
        for start,goal in ((0,5),(5,0)):
            traces = [trajectory(p,spans,line) for line in simple_paths(edges,start,goal)]
            baseline = min(traces,key=lambda t:sum(t[2]))
            for _ in range(6):
                gain = rng.integers(-103,-77,size=(3,len(edges)*3)).astype(float)
                g = self.graph(p,spans,gain,start,goal)
                for power in LAYOUTS:
                    a = oracle(baseline,gain,power)
                    cap = min(a['peak'],2.)
                    scores = [oracle(z,gain,power) for z in traces]
                    expected = min((s['cost'] for s in scores if s['peak']<=cap+1.e-9),
                                   default=math.inf)
                    n,path,stats = g.solve(power,a,20000)
                    checks += 1
                    if n == 0:
                        self.assertEqual(expected,math.inf)
                        infeasible += 1
                    elif n == -3:
                        self.assertAlmostEqual(a['cost'],expected,places=6)
                    else:
                        self.assertGreater(n,0)
                        self.assertEqual((path[0],path[-1]),(start,goal))
                        b = oracle(trajectory(p,spans,path),gain,power)
                        self.assertLessEqual(b['peak'],cap+1.e-9)
                        self.assertAlmostEqual(b['cost'],stats[0],places=9)
                        if len(path)!=len(set(path)):
                            # The native relaxation may visit a recovery area
                            # twice. task() must quarantine this as a loop,
                            # even when the optimum simple path exists.
                            self.assertFalse(simple(p[path,::2]))
                            self.assertLessEqual(b['cost'],expected+1.e-8)
                            loops += 1
                            continue
                        self.assertAlmostEqual(b['cost'],expected,places=8)
                        if a['peak']<=2.+1.e-9:
                            self.assertLess(b['cost'],a['cost']-TIE)
                        improved += 1
        self.assertEqual(checks,756)
        self.assertGreater(improved,10)
        self.assertGreater(infeasible,0)
        self.assertLess(loops,10)

    def test_tiny_strong_gap_needs_full_recovery(self):
        p = np.array([[0,0,0],[1.3,0,math.sqrt(2.8**2-1.3**2)],[2.6,0,0]])
        spans = {(0,2):[(0,1.2),(1,.02),(0,1.38)],(0,1):[(1,2.8)],(1,2):[(1,2.8)]}
        gain = np.full((3,2),[-85.,-70.])
        power = (9,0,0)
        a = oracle(trajectory(p,spans,[0,2]),gain,power)
        self.assertAlmostEqual(a['peak'],2.6)
        g = self.graph(p,spans,gain,0,2)
        n,path,stats = g.solve(power,a,1000)
        self.assertEqual(n,3)
        self.assertEqual(path.tolist(),[0,1,2])
        self.assertAlmostEqual(stats[0],5.6)
        self.assertEqual(stats[1],2)
        self.lib.block_edge(g.ptr,1)
        self.assertEqual(g.solve(power,a,1000)[0],0)

    def test_switch_tie_and_reverse(self):
        gain = np.array([[-80,-91,-92,-87],[-87,-89,-89,-86],[-1,-1,-1,-1.]])
        power = (15,15,0)
        readings,hops = values(gain,power)
        np.testing.assert_array_equal(readings,[-65,-76,-74,-71])
        self.assertEqual(hops,1)
        rev,hops = values(gain[:,::-1],power)
        np.testing.assert_array_equal(rev,[-71,-74,-74,-65])
        self.assertEqual(hops,1)
        p = np.array([[0.,0.,0.],[1.,0.,0.]])
        spans = {(0,1):[(i,.25) for i in range(4)]}
        for i,j in ((0,1),(1,0)):
            g = self.graph(p,spans,gain,i,j)
            n,path,stats = g.solve(power,dict(peak=3.,cost=math.inf),10)
            self.assertEqual(n,2)
            self.assertEqual(path.tolist(),[i,j])
            self.assertAlmostEqual(stats[0],oracle(trajectory(p,spans,[i,j]),gain,power)['cost'])

    def test_strict_boundaries(self):
        base = dict(peak=2.,exposed=2.)
        alt = dict(peak=1.,exposed=1.5)
        self.assertTrue(strict(base,alt,.20))
        self.assertFalse(strict(base,alt,.1999999))
        self.assertFalse(strict(base,dict(alt,exposed=1.500001),.20))
        self.assertTrue(strict(dict(base,peak=2.001),dict(alt,exposed=2.),.20))
        self.assertFalse(strict(dict(base,peak=2.001),dict(alt,peak=2.001),.20))


if __name__ == '__main__':
    unittest.main()
