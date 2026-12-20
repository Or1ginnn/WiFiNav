import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from wifinav_ap_shared3 import choose, save


def outcome(hit=False, confirmed=True, known=True):
    return dict(known=known, strict=hit, confirmed=confirmed)


class SharedFloor(unittest.TestCase):
    def test_cover_complementary_tasks(self):
        table = {site: {str(r): outcome(r in hits) for r in range(5)}
                 for site, hits in [('7', [0]), ('2', [0, 1, 2]), ('5', [1, 2, 3]), ('10', [4])]}
        alloc = choose(table, '7')
        self.assertEqual([b['score'][1] for b in alloc], [1, 4, 5])
        self.assertEqual(alloc[-1]['sites'], ['7', '5', '10'])
        self.assertEqual(list(alloc[-1]['picks'].values()), ['7','5','5','5','10'])

    def test_numeric_ties_and_stop(self):
        table = {'3': {'1':outcome(True)}, '10': {'1':outcome(True)}, '5': {'1':outcome()}}
        a = choose(table,'5')
        self.assertEqual(a,choose(dict(reversed(list(table.items()))),'5'))
        self.assertEqual([x['sites'] for x in a], [['5'], ['5','3'], ['5','3']])

    def test_same_hit_uses_original(self):
        table = {'7':{'a':outcome(True),'b':outcome()}, '2':{'a':outcome(True),'b':outcome(True)}}
        self.assertEqual(choose(table,'7')[2]['picks'],{'a':'7','b':'2'})

    def test_preserve_feasibility(self):
        missing = outcome(False,False,False)
        table = {'1':{'a':missing,'b':outcome()},
                 '2':{'a':outcome(),'b':missing},
                 '3':{'a':missing,'b':outcome(True)}}
        a=choose(table,'1')
        self.assertEqual(a[1]['score'],[2,0,2])
        self.assertEqual(a[2]['score'],[2,1,2])

    def test_unpaired(self):
        with self.assertRaises(ValueError):
            choose({'1':{'a':outcome()}, '3':{}},'1')

    def test_immutable_receipt(self):
        with TemporaryDirectory() as d:
            p = Path(d)/'allocation.json'
            self.assertEqual(save(p,{'a':2}),save(p,{'a':2}))
            with self.assertRaises(ValueError):
                save(p,{'a':3})


if __name__ == '__main__':
    unittest.main()
