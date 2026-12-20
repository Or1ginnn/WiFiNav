import unittest

from wifinav_ap_100_ties import decide


def row(gap=.22, saved=.55, strict=True, known=True, base='pass'):
    return dict(gap=gap, saved=saved, strict=strict, known=known, confirmed=known, base=base)


class TieTest(unittest.TestCase):
    def test_do_not_rescue_screen_misses(self):
        rows = {'5':row(strict=False), '1':row(.19,2.,False)}
        picks, options = decide(rows,'5')
        self.assertEqual(set(picks.values()),{'5'})
        self.assertEqual(options,['5'])

    def test_strict_first_and_stable_order(self):
        rows = {'4':row(), '9':row(), '1':row(.19,3.,False)}
        picks, options = decide(rows,'4')
        self.assertEqual(set(picks.values()),{'4'})
        self.assertEqual(options,['4','9'])

    def test_different_priorities(self):
        rows = {'3':row(.31,.60), '6':row(.25,1.21), '1':row(.37,.1,base='fail')}
        picks, _ = decide(rows,'3')
        self.assertEqual(picks,dict(current='3',saved='6',gap='1',margin='1'))

    def test_guard_against_different_original(self):
        with self.assertRaises(AssertionError):
            decide({'3':row(), '2':row()},'2')
