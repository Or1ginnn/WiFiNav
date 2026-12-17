import math
import unittest
import numpy as np

from wifinav_trade import Network,choose,classify,price


class TradeTest(unittest.TestCase):
    def test_cost(self):
        self.assertEqual(price([(-75,1.),(-80,1.),(-110,1.)]),6.5)

    def test_not_first_passing(self):
        base=dict(uncertain=0,exposed=1.,length=4.,high=1.,cost=5.5)
        alt=dict(uncertain=0,exposed=.1,length=4.2,high=.1,cost=4.5)
        self.assertEqual(choose(base,lambda c,w:alt),('change',alt))
        self.assertEqual(choose(base,lambda c,w:dict(alt,cost=5.5)),('same',base))
        self.assertEqual(choose(base,lambda c,w:dict(alt,uncertain=1)),('unknown',None))
        self.assertEqual(choose(dict(base,exposed=0),None)[0],'same')

    def test_cap_search(self):
        p=np.array([[0.,0.,0.],[2.1,0.,0.],[1.05,0.,2.5]])
        d=math.dist(p[0],p[2])
        g=Network(p,[(0,1,[(-76,2.1)]),(0,2,[(-55,d)]),(2,1,[(-55,d)])],lambda a,b:True)
        self.assertEqual(g.solve(0,1,2.)[0],[0,2,1])
        self.assertEqual(g.solve(0,1,2.11)[0],[0,1])

    def test_brute(self):
        import itertools
        from wifinav_recovery import peak
        p=np.array([[0.,0.,0.],[.9,0.,0.],[1.,0.,.6],[1.,0.,-.6],[2.,0.,0.]])
        rand=np.random.default_rng(24)
        for _ in range(20):
            db=rand.choice([-83,-76,-72],size=(5,5))
            db=np.triu(db)+np.triu(db,1).T
            edges=[(a,b,[(db[a,b],math.dist(p[a],p[b]))]) for a,b in itertools.combinations(range(5),2)]
            net=Network(p,edges,lambda a,b: {a,b}!={1,4})
            options=[]
            for i in range(4):
                for mid in itertools.permutations([1,2,3],i):
                    line=[0,*mid,4]
                    if line[-2]==1:
                        continue
                    d=np.linalg.norm(np.diff(p[line],axis=0),axis=1)
                    vals=db[line[:-1],line[1:]]
                    if peak(p[line][:,::2],vals<-75,d)<=1.2:
                        options.append(price(zip(vals,d)))
            r=net.solve(0,4,1.2)
            if options:
                self.assertAlmostEqual(r[1],min(options))
            else:
                self.assertIsNone(r)

    def test_no_credit_micro(self):
        p=np.array([[0.,0.,0.],[2.,0.,0.],[1.,0.,.03],[1.,0.,1.5]])
        a=dict(line=[0,1],length=2.,low=1.8,exposed=1.8)
        b=dict(line=[0,2,1],length=2.001,high=.1,exposed=.1)
        self.assertFalse(classify(p,[],a,b)['material'])
        result=classify(p,[[1.,.5]],a,dict(b,line=[0,3,1],length=3.61))
        self.assertTrue(result['material'])
        self.assertFalse(result['obvious'])


class GateTest(unittest.TestCase):
    def test_increment_alone_insufficient(self):
        from wifinav_trade_review import release
        def layout(n):
            return {k:dict(site=n,rows={i:dict(kind='channel' if i<n else 'same',
                        material=i<n,obvious=i==0 and n>0,base=dict(length=1.,exposed=1.),
                        alt=dict(length=1.3 if i<n else 1.,exposed=0. if i<n else 1.))
                        for i in range(20)}) for k in ('a','b')}
        panel={k:list(range(20)) for k in ('a','b')}
        def check(b):
            return release(panel,layout(0),b,set(panel),2,0)
        self.assertTrue(check(layout(1))['plan']['passed'])
        self.assertFalse(check(layout(1))['passed'])
        self.assertTrue(check(layout(10))['passed'])
        partial=layout(11)
        partial['a']['rows'].pop(1)
        with self.assertRaises(ValueError):
            check(partial)

    def test_siting_protects_baseline(self):
        from wifinav_trade_sites import select
        a=dict(change=1,groups=1,over=1,unknown=0,material=2,extra=.5)
        b=dict(a,change=2,material=3)
        for k,v in [('over',2),('unknown',1),('material',2),('change',1),('groups',0)]:
            self.assertEqual(select({0:a,3:dict(b,**{k:v})}),0)
        self.assertEqual(select({0:a,3:b,4:b}),3)

    def test_private_overlay(self):
        from wifinav_trade_tasks import attach
        p=np.array([[0.,0.,0.],[1.,0.,0.]])
        edges=np.array([[0,1]])
        for h in [.025,.04]:
            geo=p+[0.,0.,h]
            q,e,line=attach(p,edges,geo)
            self.assertTrue(np.array_equal(q[line][[0,-1]],geo))
            self.assertTrue(np.all(q[line][:,2]==h))
            self.assertEqual(len(q),13)
            self.assertIn([1,12],e.tolist())
            self.assertIn([2,12],e.tolist())
            self.assertEqual(len(p),2)
