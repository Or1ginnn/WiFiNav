import unittest
import numpy as np
from wifinav_v2_expand_radio import allocate
from wifinav_v2_expand import targets
from wifinav_v2_unknown import masks


class Expansion(unittest.TestCase):
    def test_frozen_and_order_independent(self):
        counts={str(i):i+1 for i in range(4)}
        locked={'0':'center'}
        a=allocate(counts,locked,10,'train')
        self.assertEqual(a,allocate(dict(reversed(list(counts.items()))),locked,10,'train'))
        self.assertEqual(a,{'0':'center','1':'center','2':'edge','3':'middle'})
        with self.assertRaises(ValueError):
            allocate(counts,{'3':'center'},10,'train')

    def test_label_vs_packet(self):
        raw=np.array([np.nan,-88.,-84.,-52.])
        valid,low,missing=masks(raw,raw>=-84,np.array([np.nan,np.nan,-84.1,-52.]))
        self.assertEqual((valid.sum(),low.sum(),missing.sum()),(3,1,1))
        with self.assertRaises(AssertionError):
            masks(raw,raw>=-84,raw)

    def test_split(self):
        parts=dict(train=range(110),calibration=range(110,125),held=range(125,145))
        out=targets(parts)
        self.assertEqual([sum(n for k,n in out.values() if k==p) for p in parts],[7500,1000,1500])
        with self.assertRaises(AssertionError):
            targets(dict(parts,held=range(20)))
