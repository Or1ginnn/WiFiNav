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
