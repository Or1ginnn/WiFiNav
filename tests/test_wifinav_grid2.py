import unittest
import numpy as np
from wifinav_grid2 import ranges,validate


class FieldTest(unittest.TestCase):
    def test_blocks_have_no_gaps(self):
        for n in (1,256,257,1024,1025,12035):
            intervals = list(ranges(n))
            self.assertEqual([i for a,b in intervals for i in range(a,b)],list(range(n)))
            self.assertTrue(all(0<b-a<=1024 for a,b in intervals))

    def test_no_misses(self):
        a = dict(primary=np.array([[-75,1.]]),clean=np.array([-75.]),hard=np.array([],int),
                 retry=np.zeros(0,bool),uncertain=np.zeros(1,bool),powers=np.empty((0,3)),
                 echoes=np.empty((0,3),int))
        self.assertEqual(validate(a,1)['severe'],0)
        a['clean'][0] = -90
        with self.assertRaises(ValueError):
            validate(a,1)

    def test_repaired_misses_keep_conflict_and_provenance(self):
        a = dict(primary=np.array([[np.nan,0.],[-80,2.],[np.nan,0.]]),
                 clean=np.array([-74.,-80.,-100.]),hard=np.array([0,2]),
                 retry=np.array([True,True]),uncertain=np.array([True,False,True]),
                 powers=np.array([[-75.,-76.,-74.],[-100.,-100.,-100.]]),
                 echoes=np.array([[1,1,2],[0,0,0]]))
        self.assertEqual(validate(a,3)['uncertain'],2)
        self.assertEqual(validate(a,3)['through'],1)
        a['uncertain'][0]=False
        with self.assertRaises(ValueError):
            validate(a,3)
