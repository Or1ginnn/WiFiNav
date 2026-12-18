import unittest
from wifinav_position import decision


class APSelection(unittest.TestCase):
    def test_bad_original_has_priority(self):
        self.assertEqual(decision('keep',dict(failed=['space']),[1]),'repair')
        self.assertEqual(decision('limited',dict(failed=['ground']),[]),'blocked')

    def test_only_independent_triggers(self):
        for g in ['mixed','keep','limited']:
            self.assertEqual(decision(g,dict(failed=[]),[1]),g)
        self.assertEqual(decision('probe',dict(failed=[]),[1]),'compare')
        self.assertEqual(decision('bottleneck',dict(failed=[]),[]),'no_candidate')
        with self.assertRaises(ValueError):
            decision('model',dict(failed=[]),[1])
