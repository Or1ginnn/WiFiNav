from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_wide as wide


class WideTest(unittest.TestCase):
    def test_preserve_physics(self):
        from wifinav_ray_convergence import EXTRA,GROUPS
        from wifinav_ray_refine import EXTRA as retry
        specs = list(sum(GROUPS+retry,()))+[(i*1000,20,2) for i in sum(EXTRA,())]
        self.assertEqual(len(specs),34)
        for mode,cap in wide.LIMITS.items():
            for spec in specs:
                r,d,n = wide.tune(spec,mode)
                self.assertEqual(spec[:2],(r,d))
                self.assertTrue(wide.tune(spec,'pair')[2]<=n<=16)
                self.assertLessEqual(r*d*n,cap)
            self.assertEqual(wide.tune((0,32,16),mode),(0,32,16))

    def test_gate_excludes_extra_and_checks_every_device(self):
        data = [dict(extra_slice=k//3,before=100,after=90) for k in range(6)]
        data[-1]['after'] = 1000
        self.assertTrue(wide.decision(data)['passed'])
        data[0]['after'] = 101
        self.assertFalse(wide.decision(data)['passed'])
        for r in data[:3]:
            r['after']=99
        self.assertFalse(wide.decision(data)['passed'])

    def test_slice_maps_sparse_rows_and_keeps_ambiguity(self):
        z = dict(clean=np.array([-65.,-74.,-65.,-76.]),hard=np.array([0,1,3]),
                 primary=np.array([[np.nan,0],[np.nan,0],[-65.,1],[np.nan,0]]),
                 uncertain=np.array([False,True,False,False]),
                 powers=np.array([[-65,-65,-65],[-76,-74,-74],[-76,-76,-76.]]),
                 echoes=np.ones((3,3),int),retry=np.array([False,True,False]))
        out=wide.subset(z,1,2)
        self.assertEqual(out['hard'].tolist(),[0])
        self.assertEqual(out['powers'].tolist(),[[-76,-74,-74]])
        self.assertTrue(out['uncertain'][0] and out['retry'][0])

    def test_no_group_leak_between_trials(self):
        original=wide.base.tuned
        with wide.group('wide'):
            self.assertEqual(wide.base.tuned((4000000,20,1),'wide'),(4000000,20,4))
        self.assertIs(wide.base.tuned,original)
