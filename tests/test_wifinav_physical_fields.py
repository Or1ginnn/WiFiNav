"""No licensed data, ray tracer, or GPU is needed for these assembly tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import wifinav_physical_fields as fields


class PhysicalFieldTests(unittest.TestCase):
    def test_exact_grid_partition(self):
        for n in (1, fields.BATCH, fields.BATCH+3, 352216):
            intervals = fields.chunks(n)
            self.assertEqual((intervals[0][0], intervals[-1][1]), (0,n))
            self.assertTrue(all(0<h-l<=fields.BATCH for l,h in intervals))
            self.assertTrue(all(b == c for (_,b),(c,_) in zip(intervals,intervals[1:])))

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name)
        for part in ('fields','parts'):
            (self.dest/part).mkdir()
        self.q = self.dest/'survey'
        self.key = 'example.L1'
        self.n = fields.BATCH+3
        self.target = self.dest/'fields'/(self.key+'.npz')
        self.valid = np.arange(self.n)%11!=0
        self.survey = dict(quality_sha='q',sites={self.key:['6','42','46']})
        self.info = {self.key:dict(grid='sim.npy',n=self.n,sha='grid')}
        self.rx = np.arange(self.n*3,dtype=float).reshape(-1,3)
        self.tx = np.eye(3)
        self.idx = [4,37,self.n-1]
        self.ref = self.rx[self.idx].T.copy()
        self.env = self.tx,self.rx,None,None,self.rx[self.idx],self.ref
        for obj in (patch.object(fields,'source',return_value=(self.survey,{},self.info)),
                    patch.object(fields,'valid_cells',return_value=self.valid),
                    patch.object(fields,'context',return_value=self.env),
                    patch.object(fields,'gains',side_effect=lambda s,t,tx,rx: rx@tx)):
            obj.start()
            self.addCleanup(obj.stop)
        self.jobs = fields.jobs(self.q,self.dest,self.key)

    def test_out_of_order_resume_and_masks(self):
        for job in reversed(self.jobs):
            fields.one(job)
        self.assertFalse(self.target.exists())
        with patch.object(fields,'gains',side_effect=RuntimeError('recalculated a finished chunk')):
            for job in self.jobs:
                fields.one(job)
        result = fields.assemble(self.q,self.dest,self.key)
        self.assertEqual(result['valid'],int(self.valid.sum()))
        self.assertEqual(result['reference_error'],0.)
        with np.load(self.target,allow_pickle=False) as z:
            np.testing.assert_array_equal(z['gains'],self.rx.T)
            np.testing.assert_array_equal(z['valid'],self.valid)
            self.assertEqual(z['sites'].tolist(),['6','42','46'])
            self.assertEqual(z['probes'],192)
        self.survey['sites'][self.key].reverse()
        with self.assertRaises(ValueError):
            fields.validate(self.q,self.target,self.key)

    def test_missing_or_foreign_chunk_never_publishes(self):
        for job in self.jobs[:-1]:
            fields.one(job)
        with self.assertRaises(FileNotFoundError):
            fields.assemble(self.q,self.dest,self.key)
        _,file = fields.one(self.jobs[-1])
        with np.load(file,allow_pickle=False) as z:
            data = {k:z[k] for k in z.files}
        data['sweep_sha'] = 'other'
        np.savez(file,**data)
        with self.assertRaises(ValueError):
            fields.assemble(self.q,self.dest,self.key)
        self.assertFalse(self.target.exists())

    def test_bad_history_or_nonfinite_field_aborts_chunk(self):
        self.ref[0,0] += .1
        with self.assertRaisesRegex(ValueError,'previous sample mismatch'):
            fields.one(self.jobs[0])
        self.rx[-1,0] = np.nan
        with self.assertRaises(ValueError):
            fields.one(self.jobs[1])
        self.assertEqual(list((self.dest/'parts').iterdir()),[])


if __name__ == '__main__':
    unittest.main()
