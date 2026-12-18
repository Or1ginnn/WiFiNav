from copy import deepcopy
import unittest
from wifinav_swap_report import quality,counters
from wifinav_swap_compare import check_pair


def row(kind,near=True):
    a=dict(points=[[0,0],[3,0]],length=3.,high=1. if near else 3.,
           verdict='pass' if near else 'fail',exposed=1.,cost=4.)
    b=None if kind in ['unknown','over'] else dict(a,high=.1,exposed=.1,verdict='pass',cost=3.1)
    return dict(base=a,alt=b,kind=kind,reason='budget' if kind=='unknown' else '',
                material=False,obvious=False,number=1,cat='chair',native=a['points'],spl=3.)


class Compare(unittest.TestCase):
    def test_goal_is_not_a_gate(self):
        a=dict(n=1000,change=1,over=3,unknown=0,material=5)
        b=dict(a,change=51,material=55)
        self.assertTrue(quality(a,b,16,5)['other_checks'])
        self.assertFalse(quality(a,b,16,5)['goal_met'])
        self.assertFalse(quality(a,dict(b,unknown=1,material=501),16,5)['other_checks'])
        self.assertFalse(quality(a,b,15,5)['other_checks'])

    def test_geometric_and_endpoint_invariance(self):
        a={'1':row('local')}
        b=deepcopy(a)
        check_pair(a,b)
        for c,v in [('spl',1.),('cat','bed')]:
            b=deepcopy(a)
            b['1'][c]=v
            with self.assertRaises(ValueError):
                check_pair(a,b)
        for c,v in [('high',1.5),('cost',4.1),('length',2.),('points',[[0,0],[2,0]])]:
            b=deepcopy(a)
            b['1']['alt'][c]=v
            with self.assertRaises(ValueError):
                check_pair(a,b)

    def test_distinguish_certified_rescue_from_unknown_optimum(self):
        r=counters([row('unknown'),row('local',False),row('over',False),row('unknown',False)])
        self.assertEqual((r['near'],r['rescue'],r['feasible'],r['unknown'],r['over']),(1,1,2,2,1))
