import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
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

    def test_numeric_labels_do_not_leak(self):
        from package_wifinav_v2_train import offline_labels, QUARANTINE
        raw=np.array([np.nan,-85.,-84.,-75.])
        inputs=(raw,raw>=-84,np.array([np.nan,np.nan,-85.,-74.]))
        for part in ('train','calibration','held'):
            valid,fit,low,unknown=offline_labels(part,'s',*inputs)
            self.assertEqual(valid.tolist(),[False,True,True,True])
            self.assertEqual(fit.sum(),3 if part=='train' else 0)
            self.assertFalse(offline_labels(part,next(iter(QUARANTINE)),*inputs)[0].any())

    def test_sampling_only_uses_training_identity(self):
        from package_wifinav_v2_train import choose
        rows=[dict(partition=p,scene=p+str(i),row=j) for p in ('train','held','calibration')
              for i in range(2) for j in range(6)]
        result=choose(rows)
        self.assertEqual(result,choose(reversed(rows)))
        self.assertEqual([t['scene'] for t in result],['train0','train1'])

    def test_shortcut_fails_native_distance_before_search(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from wifinav_v2_routes import legal
        from audit_objectnav_benchmark import physical_check
        a=np.array([1.0203093106930072,.03955055945194685,9.34450046832745])
        b=np.array([1.963129997253418,.03955364227294922,7.466424942016602])
        finder=SimpleNamespace(try_step_no_sliding=lambda p,q:q,snap_point=lambda p:p)
        def route(query):
            query.geodesic_distance=2.2077202796936035
            return True
        finder.find_path=route
        with patch.dict(sys.modules,habitat_sim=SimpleNamespace(ShortestPath=SimpleNamespace)):
            self.assertFalse(legal(finder,a,b,.04,.28))
            self.assertFalse(legal(finder,b,a,.04,.28))
            with self.assertRaises(ValueError):
                physical_check(finder,[a.tolist(),b.tolist()],.04,.28)
            finder.find_path=lambda query: setattr(query,'geodesic_distance',2.10145) or True
            self.assertTrue(legal(finder,a,b,.04,.28))
