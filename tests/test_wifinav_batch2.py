from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_batch2 as batch
from wifinav_batch2_run import validate_marks


class Replay(unittest.TestCase):
    def test_change_group_only(self):
        from wifinav_ray_convergence import GROUPS, EXTRA
        from wifinav_ray_refine import EXTRA as refill
        specs = [s for group in GROUPS+refill for s in group]
        specs.extend((k*1000,20,2) for group in EXTRA for k in group)
        self.assertEqual(len(specs),34)
        for mode in ('pair','compact'):
            for s in specs:
                new = batch.tuned(s,mode)
                self.assertEqual(new[:2],s[:2])
                self.assertTrue(s[2]<=new[2]<=min(16,2*s[2]))
                self.assertLessEqual(np.prod(new),batch.MODES[mode])
            self.assertEqual(batch.tuned((0,32,16),mode),(0,32,16))

    def test_fail_closed_on_numeric_change(self):
        a = dict(clean=np.array([-75.,-67.]),primary=np.array([np.nan,-70.]),retry=np.array([True]))
        b = {k:v.copy() for k,v in a.items()}
        self.assertFalse(any(batch.compare(a,b)['changed'].values()))
        b['clean'] = np.nextafter(a['clean'],-np.inf)
        b['retry'][0] = False
        r = batch.compare(a,b)
        self.assertEqual(r['flips'],{'-75':1,'-67':1})
        self.assertEqual(r['changed'],dict(clean=2,primary=0,retry=1))

    def test_no_mixed_unmarked_outputs(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d/'blocks').mkdir()
            old = d/'blocks/a.json'
            new = d/'blocks/b.json'
            batch.write(old,{'n':1024})
            prior = {old.name:batch.digest(old)}
            batch.write(new,{'switch_sha':'x'})
            validate_marks(d,prior,'x')
            with self.assertRaises(ValueError):
                validate_marks(d,prior,'y')
            batch.write(old,{'n':4096})
            with self.assertRaises(ValueError):
                validate_marks(d,prior,'x')

    def test_hook_restored(self):
        import wifinav_ray_convergence as convergence
        collect = convergence.collect
        with self.assertRaises(ValueError):
            with batch.grouping('pair'):
                self.assertIsNot(convergence.collect,collect)
                raise ValueError()
        self.assertIs(collect,convergence.collect)
