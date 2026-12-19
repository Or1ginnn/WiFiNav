import unittest
from wifinav_route_sites import split,stats,select


class RouteSites(unittest.TestCase):
    def test_orthogonal_and_repeatable(self):
        rows = {i:dict(native=[[i,0],[i//2,1]]) for i in range(12)}
        a = split('floor',rows)
        self.assertEqual(a,split('floor',dict(reversed(list(rows.items())))))
        self.assertEqual(set(a.values()),{'design','holdout'})
        for i in range(0,12,2):
            self.assertEqual(a[i],a[i+1])
        with self.assertRaises(ValueError):
            split('floor',{0:rows[0]})

    def test_guard_and_ties(self):
        a = dict(n=6,over=0,unknown=0,benefit=1,rescued=0,weak=4,extra=1)
        b = dict(a,benefit=2)
        self.assertEqual(select([a,dict(b,over=1),dict(b,unknown=1),a]),0)
        self.assertEqual(select([a,b,b,dict(b,extra=.5)]),3)
        with self.assertRaises(ValueError):
            select([a,dict(b,n=5)])

    def test_local_and_rescue_count_once(self):
        x = dict(kind='local',base=dict(verdict='fail',exposed=2.3,length=5),
                 alt=dict(exposed=1.6,length=5.1),obvious=False)
        s = stats([x,dict(x,base=dict(x['base'],verdict='pass')),dict(x,alt=None,kind='unknown')])
        self.assertEqual((s['benefit'],s['saved'],s['rescued'],s['unknown']),(2,2,1,1))
