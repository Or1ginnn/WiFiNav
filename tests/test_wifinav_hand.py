import unittest
import wifinav_hand as hand


class HandTests(unittest.TestCase):
    def test_frozen_positions(self):
        self.assertEqual((len(hand.PICKS),len(hand.KEEP)), (6,4))
        self.assertFalse(set(hand.PICKS) & set(hand.KEEP))
        for k, rows in hand.PICKS.items():
            screen = dict(ranked=[dict(index=i,xyz=[i,0,1]) for i,_ in reversed(rows)])
            jobs = hand.nominate(k,screen,set())
            self.assertEqual([r['site']['xyz'][0] for r in jobs], [i for i,_ in rows])
            with self.assertRaises(ValueError):
                hand.nominate(k,screen,{rows[-1][0]})
            screen['ranked'].pop()
            with self.assertRaises(ValueError):
                hand.nominate(k,screen,set())
