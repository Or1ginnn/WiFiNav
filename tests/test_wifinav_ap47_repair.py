from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import wifinav_ap47_repair as fix
import wifinav_ray_convergence as cv


class RepairTest(unittest.TestCase):
    def test_two_real_gains_and_limits(self):
        for real, imag in [(1.02247e-19,4.24544e-20),(-6.99944e-20,-8.44593e-20)]:
            self.assertFalse(fix.legacy_tiny(real,imag))
            self.assertTrue(fix.component_tiny(real,imag))
        small = np.nextafter(fix.LIMIT,0.)
        np.testing.assert_array_equal(fix.component_tiny(
            [0,np.nan,np.inf,1.,small,fix.LIMIT,1e-23,1e-19,1e-23],
            [0,1e-25,0,0,0,0,0,1e-19,np.nan]),
            [False,False,False,False,True,False,True,True,False])

    def test_original_and_extended_receipts(self):
        pts = np.arange(9).reshape(3,3)
        def compute(w,g,f,xyz):
            rows = cv.collect(w,g,f,xyz,(0,32,16),[])
            self.assertEqual(rows, [['control'],ray1,ray2])
            return {'hard':np.array([1,2])},{'primary_calls':5}
        ray1 = [((1,),(),0,1e-21j,0,0,False)]
        ray2 = [((1,),(),0,complex(1.02247e-19,4.24544e-20),0,0,False)]
        pool = SimpleNamespace(trial=SimpleNamespace(compute=compute),recover=fix.through.recover)
        old = cv.collect
        with patch.object(fix.through,'precise_check',nullcontext), patch.object(
                cv,'collect',side_effect=[[['control'],[],[]],[ray1,ray2]]),fix.repair(pool):
            receipt = []
            with pool.recover(receipt):
                _, stats = pool.trial.compute(None,None,None,pts)
            self.assertEqual(receipt[0]['xyz'],[3,4,5])
            self.assertEqual(len(receipt),1)
            self.assertEqual(stats['primary_calls'],5)
            self.assertEqual(stats[fix.TAG]['rows'][0]['offset'],2)
        self.assertIs(cv.collect,old)
        self.assertIs(fix.through.tiny,fix.component_tiny)
        self.assertIs(pool.trial.compute,compute)
        self.assertIs(pool.recover,fix.through.recover)

    def test_bad_gains_and_duplicate_records(self):
        p=np.array([[1.,2.,3.]])
        rec=dict(xyz=p[0].tolist(),real=1e-19,imag=1e-19,depth=12)
        for rows,hard in [([rec],[]),([rec,rec],[0]),([dict(rec,depth=33)],[0]),
                          ([dict(rec,real=0.,imag=0.)],[0]),([dict(rec,real=1.)],[0])]:
            with self.assertRaises(ValueError):
                fix.split_proof(rows,p,hard)

    def test_lock_indices_stay_stable(self):
        visited=[]
        @contextmanager
        def claim(lock,index):
            visited.append(index)
            yield True
        queue=SimpleNamespace(claim=claim)
        for exclude,expected in [(False,[1]),(True,[0,2])]:
            visited.clear()
            with fix.select_unit(queue,1,exclude):
                for i in range(3):
                    with queue.claim(None,i) as ok:
                        self.assertEqual(ok,i in expected)
            self.assertIs(queue.claim,claim)
            self.assertEqual(visited,expected)


if __name__ == '__main__':
    unittest.main()
