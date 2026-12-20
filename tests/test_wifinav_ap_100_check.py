"""The two-site diagnostic must never choose an AP by its fine-scale outcome."""
import unittest

from wifinav_ap_100_check import best_coverage, second_site


class CoverageTest(unittest.TestCase):
    def test_keep_anchor_and_count_each_task_once(self):
        sites = {'0':[], '1':[0,1], '2':[0,2], '3':[3,4]}
        t = {k:{i:dict(strict=i in rows) for i in range(5)} for k,rows in sites.items()}
        self.assertEqual(best_coverage(t,'0'),4)
        self.assertEqual(best_coverage(t,'1'),5)
        self.assertEqual(best_coverage({'0':t['0']},'0'),0)


class TwoSiteTest(unittest.TestCase):
    def setUp(self):
        self.orig = dict(ap=11,strict=True,known=True)
        self.exp = dict(ap=7,strict=False,known=True)

    def replay(self, ap, fallback=False):
        raw = dict(self.exp,known=not fallback)
        return second_site(dict(two_screen=dict(ap=ap), original=self.orig, expanded=raw,
                                safe=self.orig if fallback else raw))

    def test_preserve_frozen_decision_even_if_hit_lost(self):
        self.assertEqual(self.replay(7),(self.exp,self.exp))
        self.assertEqual(self.replay(11),(self.orig,self.orig))

    def test_follow_feasibility_fallback(self):
        raw, safe = self.replay(7,True)
        self.assertFalse(raw['known'])
        self.assertEqual(safe,self.orig)

    def test_reject_unseen_assignment(self):
        with self.assertRaises(ValueError):
            self.replay(8)
