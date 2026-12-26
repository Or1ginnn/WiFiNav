"""Prevent target leakage and double counting across floor alternatives."""
from collections import Counter
import unittest

from wifinav_physical_selection import held, upper


class TestLayoutSelection(unittest.TestCase):
    def test_target_never_breaks_a_tie(self):
        # Both choices solve one other task, with more wins on other floors for b.
        for target in ('a', 'b'):
            d = {k:Counter(strict=2 | int(k == target), rescued=int(k == target))
                 for k in ('a', 'b')}
            totals = {k:5 + int(k == target) + int(k == 'b') for k in d}
            self.assertEqual(held(d, totals, 'strict', list(d), 0), 'b')

    def test_best_pair_may_exclude_top_single(self):
        d = {'a':{'strict':0b011110}, 'b':{'strict':0b000111}, 'c':{'strict':0b111000}}
        self.assertEqual(upper(d, list(d), 1), (4, ['a']))
        self.assertEqual(upper(d, list(d), 2), (6, ['b', 'c']))
        self.assertEqual(upper(d, list(d), 3), (6, ['b', 'c']))
        self.assertEqual(upper({'a':{'strict':0}}, ['a'], 3), (0, []))

    def test_diagnosis_is_paired_within_layout(self):
        from wifinav_physical_selection import diagnose
        r = dict(state='change', strict='0', raw_strict='0', short_peak='1',
                 short_exposed='1', optimal_exposed='0.9', rescued='0')
        trials = {'000009':r, '090900':dict(r,optimal_exposed='0.1')}
        self.assertEqual(diagnose(trials)['status'],'deviation')
        trials['090900']['raw_strict'] = '1'
        self.assertEqual(diagnose(trials)['status'],'quality')
        trials['090900']['strict'] = '1'
        self.assertEqual(diagnose(trials),dict(status='strict',one=0,two=1,three=0,
                                              best_code='090900',rescued=0))
