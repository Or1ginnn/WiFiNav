import unittest
from wifinav_expand import shortlist, routes


class Screen(unittest.TestCase):
    def test_control_and_bands(self):
        a = [dict(band=b, distance=d, failed=f) for b,d,f in [
            (0,0,[]), (0,1,[]), (0,2,['clearance']), (1,2,[]), (0,3,[]), (1,4,[])]]
        self.assertEqual(shortlist(a), [a[0], a[4], a[3]])

    def test_both_stable_and_separate(self):
        good = dict(length=6, state='pass', gap=1, islands=[0])
        r = dict(base=dict(length=5, state='pass'), choices=[good, dict(good, length=5),
                 dict(good, gap=.99), dict(good, islands=[]), dict(good, state='border')])
        self.assertEqual(routes(r), [good])
        r['base']['state'] = 'over'
        self.assertEqual(routes(r), [])


class Comparison(unittest.TestCase):
    def test_uncertainty_cannot_create_or_hide_risk(self):
        from wifinav_swap_follow import contrast
        good = dict(low=0., high=1.95)
        weak = dict(low=2.06, high=3.)
        unsure = dict(low=0., high=3.)
        a = dict(near=good, other=[good])
        b = dict(near=weak, other=[good, good])
        c = dict(near=weak, other=[unsure])
        d = dict(near=weak, other=[weak])
        stats = contrast(dict(enumerate([a,a,b,a])),dict(enumerate([b,c,c,d])))
        self.assertEqual(stats, dict(n=4, new=[0], lost=[2], risk=[3], net=0, uncertain=2))

    def test_both_seeds_and_risk(self):
        from wifinav_swap_follow import nominate
        def result(x,y,n=0):
            return dict(comparison=[dict(net=i,risk=list(range(n)),uncertain=0) for i in (x,y)])
        records = [result(0,0),result(8,0),result(1,1,1)]
        self.assertEqual(nominate(records), 0)
        self.assertEqual(nominate(records+[result(1,1),result(2,2)]),4)

    def test_masked_cell_bounded_in_both_directions(self):
        import numpy as np
        from wifinav_swap_follow import measure
        p = np.zeros((32,3))
        p[:,0] = np.arange(len(p))/10
        i = np.arange(len(p))
        mask = i == 15
        r = measure(p,i,i,np.full(len(p),-85.),mask)
        self.assertLess(r['low'],2)
        self.assertGreater(r['high'],3)
