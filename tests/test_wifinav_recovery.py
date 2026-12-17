import math
import unittest
import numpy as np
from wifinav_recovery import peak, search, solve
from wifinav_retest_assess import choose, gate
from wifinav_continuous import connect


def brute(p,w,d):
    # Independent definition using all pairs of points and all sub-arcs.
    pos=np.r_[0.,np.cumsum(d)]
    start=None
    best=0.
    for i in np.flatnonzero(w):
        if start is None:
            start=i
        else:
            a=p[prev+1:i+1]
            ok=any(math.dist(x,y)>=.05-1.e-10 for x in a for y in a)
            steps=np.diff(a,axis=0)
            for b in range(len(steps)):
                dirs=[]
                size=0.
                for step in steps[b:]:
                    r=np.linalg.norm(step)
                    if r<=1.e-10:
                        continue
                    if any(math.degrees(math.acos(float(np.clip(unit@(step/r),-1.,1.))))>90.01 for unit in dirs):
                        break
                    dirs.append(step/r)
                    size+=r
                    ok |= size>=.05-1.e-10
            if ok:
                start=i
        prev=i
        best=max(best,pos[i+1]-pos[start])
    return best


class RecoveryTest(unittest.TestCase):
    def test_corner_and_pacing(self):
        for a,reset in [(90,True),(90.002,True),(91,False),(180,False)]:
            r=math.radians(a)
            end=[.03+.03*math.cos(r),.03*math.sin(r)]
            p=[[-1.,0.],[0.,0.],[.03,0.],end,[end[0]+1,end[1]]]
            self.assertAlmostEqual(peak(p,[1,0,0,1],[1,.03,.03,1]),1 if reset else 2.06)
        p=[[-1.,0.],[0.,0.]]+[[.005,0.],[0.,0.]]*8+[[1.,0.]]
        self.assertAlmostEqual(peak(p,[1]+[0]*16+[1],[1]+[.005]*16+[1]),2.08)

    def test_no_loop_credit(self):
        p=np.array([[-1.1,0,0],[0,0,0],[0,0,.1],[1.1,0,0]])
        graph=[[] for _ in p]
        for i,j,db in [(0,1,-80),(1,2,-70),(1,3,-80)]:
            connect(graph,i,j,[(db,math.dist(p[i],p[j]))],.05)
        self.assertIsNone(search(graph,0,3,2.,p))
        (route,cost),lo,hi=solve(graph,0,3,2.2,p)
        self.assertEqual(route,[0,1,3])
        self.assertAlmostEqual(cost,2.2)
        self.assertTrue(lo<2.2<=hi+1.e-9)

    def test_random_replay(self):
        from wifinav_retest_verify import longest
        rng=np.random.default_rng(645)
        for _ in range(220):
            p=np.vstack([[0.,0.],np.cumsum(rng.normal(size=(20,2))*.015,axis=0)])
            d=np.linalg.norm(np.diff(p,axis=0),axis=1)
            w=rng.random(20)<.31
            expected=brute(p,w,d)
            self.assertAlmostEqual(longest(p,d,w),expected)
            self.assertAlmostEqual(peak(p,w,d),expected)
            self.assertAlmostEqual(peak(p[::-1],w[::-1],d[::-1]),expected)

    def test_all_simple_paths(self):
        rng=np.random.default_rng(86)
        for _ in range(90):
            p=rng.uniform(-.051,.051,(6,3))
            p[:,1]=0
            graph=[[] for _ in p]
            for i in range(6):
                for j in range(i+1,6):
                    if j>i+1 and rng.random()>.45:
                        continue
                    d=math.dist(p[i],p[j])
                    connect(graph,i,j,[(float(rng.choice([-81,-66])),d/2) for _ in range(2)],.05)
            def visit(u,seen,steps,weak,d):
                if u==5:
                    yield brute(np.array(steps)[:,::2],weak,d),sum(d)
                    return
                for v,_,runs,_ in graph[u]:
                    if v not in seen:
                        yield from visit(v,seen|{v},steps+[(p[u]+p[v])/2,p[v]],
                                        weak+[x for x,y in runs],d+[y for x,y in runs])
            outcomes=list(visit(0,{0},[p[0]],[],[]))
            for cap in (.05,.11,.2):
                expected=min((d for peak,d in outcomes if peak<=cap+1.e-9),default=None)
                got=search(graph,0,5,cap,p)
                if expected is None:
                    self.assertIsNone(got)
                else:
                    self.assertAlmostEqual(expected,got[1])
                    self.assertEqual(len(got[0]),len(set(got[0])))

    def test_missing_through_is_not_service(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        import types,sys
        from wifinav_retest_radio import direct_rows
        from wifinav_retest_assess import uncertain
        p=np.array([[np.nan]*3,[-80.]*3,[-69.]*3])
        n=np.array([[-1]*3,[0]*3,[2,1,3]])
        self.assertEqual(uncertain(p,n).tolist(),[True,True,False])
        from wifinav_recovery import score
        through=types.SimpleNamespace(precise_check=nullcontext,tiny=lambda a,b: abs(a)<1.e-19)
        ray=[((1,),None,None,1.e-22j,None,None,False)]
        points=np.arange(9).reshape(3,3)
        calls=[]
        def collect(w,g,f,q,spec,logs):
            self.assertEqual(spec,(0,32,16))
            calls.append(q.tolist())
            return [ray,[],[]] if len(q)==3 else [[],ray]
        evidence=[]
        with patch.dict(sys.modules,{'wifinav_through':through}):
            rows=direct_rows(collect,None,None,None,points,[],evidence)
        self.assertEqual(calls,[points.tolist(),points[1:].tolist()])
        self.assertEqual(rows,[ray,[],ray])
        self.assertTrue(evidence[0]['unresolved'])
        parts=np.array([[0.,0.],[1.,0.],[2.1,0.]]),np.arange(2),np.array([1.,1.1])
        for db in [-75.,-85.]:
            result=score(parts,np.array([-90.,db]),np.array([False,True]))
            self.assertEqual((result['low'],result['high'],result['verdict']),(1.,2.1,'unknown'))

    def test_paired_filter_and_gate(self):
        a=dict(change=1,over=1,unknown=27,extra=1.,groups=1,gain=2,n=100)
        b=dict(a,change=6,unknown=14)
        self.assertEqual(choose({0:a,12:b}),12)
        for other in (dict(b,over=2),dict(b,unknown=28),dict(b,groups=0)):
            self.assertEqual(choose({0:a,12:other}),0)
        self.assertFalse(gate(a,b,4,2,9,0)['passed'])
        a['unknown']=b['unknown']=0
        self.assertTrue(gate(a,b,4,2,9,0)['passed'])
        self.assertFalse(gate(a,b,4,2,4,0)['enough'])
        self.assertFalse(gate(a,b,4,2,9,1)['passed'])
        self.assertFalse(gate(a,b,5,2,9,0)['passed'])
