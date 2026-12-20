"""Run with the project Habitat environment and PYTHONPATH=tools:scripts:src:tests."""
import unittest

import numpy as np
from wifinav_ap_extend import strong
from wifinav_ap_pool import proxy, select, strip
from wifinav_task_ap_retry import metrics


class TestPool(unittest.TestCase):
    def test_target(self):
        a=dict(verdict='pass',exposed=.75,uncertain=0)
        b=dict(verdict='pass',exposed=.25,uncertain=0)
        def score(gap=.20):
            return strong(metrics(dict(base=a,alt=b,max_gap=gap)))
        self.assertTrue(score())
        self.assertFalse(score(.19999))
        a['uncertain']=1
        self.assertFalse(score())
        a.update(uncertain=0,exposed=.749)
        self.assertFalse(score())
        a['verdict']='fail'
        self.assertTrue(score())
        b['verdict']='unknown'
        self.assertFalse(score())

    def test_strip_hole(self):
        xyz=np.array([[x*.05,.6,z*.05] for x in range(21) for z in range(-12,13)
                      if (x,z)!=(10,4)])
        ids,ds=strip([[0.,0.],[1.,0.]],xyz)
        self.assertAlmostEqual(ds,.05)
        self.assertEqual(ids[10,16],-1)
        self.assertTrue((ids[:,12]>=0).all())
        grid=np.ones_like(ids,dtype=float)
        self.assertEqual(proxy(grid,ds),0.)
        grid[5:16,9:16]=3.
        self.assertGreater(proxy(grid,ds),.1)
        grid[0,12]=np.inf
        self.assertIsNone(proxy(grid,ds))

    def test_order(self):
        scores={str(i):dict(lower=6-i,contrast=None) for i in range(5)}
        scores['4']['contrast']=100
        self.assertEqual(select(scores)['hybrid'],['0','1'])
        scores['3']['contrast']=.05
        self.assertEqual(select(scores)['hybrid'],['0','3'])
        scores['0']['contrast']=.10
        self.assertEqual(select(scores)['hybrid'],['0','1'])


if __name__=='__main__':
    unittest.main()
