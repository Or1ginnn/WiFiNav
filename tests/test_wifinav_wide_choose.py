"""Checks for candidate limits, deterministic proposal selection and post-hoc counting."""
import unittest
from itertools import combinations
import numpy as np

from wifinav_wide_fields import expand
from wifinav_wide_screen import layouts
from wifinav_wide_choose import choose
from wifinav_wide_summary import optimal, profile


class TestMenu(unittest.TestCase):
    def test_bounds_and_anchor(self):
        sites = {str(i):[i, 0, i%3] for i in range(55)}
        allowed = sorted(sites)
        record = dict(sites=sites, anchor='0')
        out = expand(record, allowed)
        self.assertEqual(len(set(out)),48)
        self.assertEqual(out[:2],['0','54'])
        self.assertEqual(len(expand(record,allowed[:18])),18)

    def test_score_holdout_is_independent(self):
        rng = np.random.default_rng(79)
        codes = layouts(20)
        score = rng.uniform(0,1.4,(len(codes),8)).astype(np.float32)
        base = choose(codes,score)
        self.assertEqual(len(set(base['menu'])),len(base['menu']))
        self.assertEqual(sum(codes[h,0]<3 and codes[h,2]<3 for h in base['menu']),36)
        for j in range(8):
            other = score.copy()
            other[:,j] = rng.uniform(0,1.4,len(score))
            alt = choose(codes,other)
            for name,policy in base['plans'].items():
                self.assertEqual(policy['held'][j],alt['plans'][name]['held'][j])
                self.assertIn(policy['held'][j],base['menu'])
                self.assertEqual(len(policy['greedy']),len(set(policy['greedy'])))
                self.assertLessEqual(len(policy['greedy']),3)

    def test_union_with_dominance_matches_brute_force(self):
        rng = np.random.default_rng(989)
        for _ in range(8):
            masks=rng.random((12,11))<.3
            for n,(score,chosen) in enumerate(optimal(masks,range(12)),1):
                brute=max(int(masks[list(x)].any(0).sum()) for x in combinations(range(12),n))
                self.assertEqual(score,brute)
                self.assertEqual(int(masks[chosen].any(0).sum()),brute)
                self.assertLessEqual(len(chosen),n)

    def test_fixed_assignment_uses_scores_only(self):
        a=np.array([[.5,1.1],[1.3,.15],[.25,.1]])
        policy=dict(greedy=[1,0],held=[0,1])
        h=np.array([[True,False],[False,True],[True,True]])
        count,assign,_=profile(a,None,[0,1,2],h,h,h,policy)
        self.assertEqual(assign,[1,0])
        self.assertEqual((count['held'],count['frozen3'],count['frozen3_union'],count['best3']),(2,0,2,2))

    def test_crossing_certificate_only_for_incompatible_edges(self):
        from wifinav_wide_retry import crossing
        p=np.array([[0,0,0],[1,0,1],[1,0,0],[0,0,1]],float)
        self.assertEqual(crossing([0,1,2,3],p),[(0,1),(2,3)])
        self.assertEqual(crossing([0,2,1,3],p),[])
