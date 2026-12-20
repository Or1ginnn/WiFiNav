"""Run under the pinned Habitat environment."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wifinav_ap_holdout import ARMS, choose, draw, label, save_once, summarize


def option(rank, gap=.20, saved=.5):
    return dict(site=dict(rank=rank, xyz=[rank, 1, 0]), max_gap=gap, kind='local',
                base=dict(verdict='pass', length=5., exposed=1., uncertain=0),
                alt=dict(verdict='pass', length=5.3, exposed=1.-saved, uncertain=0))


class Holdout(unittest.TestCase):
    def test_draw(self):
        x = {str(i): i for i in range(11)}
        pair = draw('k', x)
        self.assertEqual(pair, draw('k', dict(reversed(list(x.items())))))
        self.assertLess(int(pair[0]), 5)
        self.assertGreaterEqual(int(pair[1]), 5)

    def test_same_physical_site(self):
        duplicate = option(3)
        duplicate['site']['xyz'][0] = 1.00009
        r = choose({'a': [option(1), option(2)], 'b': [duplicate, option(4, .19)]})
        self.assertEqual([x['site']['rank'] for x in r.values()], [2, 3])

    def test_unknown(self):
        x = option(2)
        x.update(kind='unknown', alt=None)
        x['base']['verdict'] = 'unknown'
        y = label(option(1))
        z = label(x)
        table = summarize({'k:1': dict(original=y, **{arm: z for arm in ARMS})})
        self.assertEqual(table['line']['lost_known'], ['k:1'])
        self.assertEqual(table['hybrid']['net'], -1)
        self.assertEqual(table['random']['confirmed'], 0)

    def test_no_reselection(self):
        with TemporaryDirectory() as d:
            f = Path(d)/'pool.json'
            save_once(f, {'site': 1})
            save_once(f, {'site': 1})
            with self.assertRaises(ValueError):
                save_once(f, {'site': 2})


if __name__ == '__main__':
    unittest.main()
