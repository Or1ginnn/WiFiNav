from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from wifinav_train_check import choose_site


class PlacementTest(unittest.TestCase):
    def test_no_trading_unresolved_pairs(self):
        a=dict(change=0,groups=0,gain=0,over=3,unknown=0,extra=None)
        b=dict(a,change=4,groups=3,gain=6,extra=1.)
        self.assertEqual(choose_site([a,b]),1)
        self.assertEqual(choose_site([a,dict(b,over=4),dict(b,over=1,unknown=1)]),0)
        self.assertEqual(choose_site([dict(b,change=1),b]),0)
        self.assertEqual(choose_site([a,b,dict(b,groups=4,change=3)]),2)
