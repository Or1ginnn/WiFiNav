import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from wifinav_v2_layout import assign, pick, BANDS
from compare_wifinav_v2 import changes


class Layout(unittest.TestCase):
    def test_counts_and_repeatability(self):
        c={str(i):10 if i<16 else (11 if i<36 else 12) for i in range(46)}
        a=assign(c)
        self.assertEqual(a,assign(dict(reversed(list(c.items())))))
        self.assertEqual(Counter(a.values()),dict(zip(BANDS,[14,18,14])))
        self.assertEqual([sum(n for k,n in c.items() if a[k]==b) for b in BANDS],[150,200,150])

    def test_uneven_bands_and_exclusion(self):
        for n in (8,9,10):
            xyz=list(range(2,2*n+2,2))
            for i,b in enumerate(BANDS):
                actual=pick("house/floor",b,xyz)
                self.assertNotEqual(actual,xyz[0])
                self.assertIn(actual,xyz)
                size,extra=divmod(n,3)
                start=i*size+min(extra,i)
                self.assertIn(actual,xyz[start:start+size+(i<extra)])

    def test_separate_layout_flip_and_within_layout_benefit(self):
        def task(longest,known):
            return dict(geo=dict(longest=3.),severe_gain=True,
                        radio=dict(longest=longest,known_longest=known,severe=3.,length=5.,no_path=1.))
        a,b,c=task(2,1),task(2.1,2.),task(2.2,2.2)
        results=changes([(a,b),(c,a),(c,b)])
        self.assertEqual(results["new"]["uncertain"],2)
        self.assertEqual(results["new"]["rescued"],1)
        self.assertEqual(results["counts"]["pass_over"],1)
        self.assertEqual(results["counts"]["known_lost"],0)
        self.assertEqual(results["counts"]["known_rescued"],1)


if __name__=="__main__":
    unittest.main()
