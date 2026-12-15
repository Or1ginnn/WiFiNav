import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_grid2_pipeline as p


class OrderTest(unittest.TestCase):
    def test_no_train_until_acceptance(self):
        events = []
        def solve(split):
            events.append('run '+split)
            return split+'-manifest'
        def approve(split,sha):
            self.assertEqual(sha,split+'-manifest')
            events.append('pass '+split)
        p.stages(solve,approve)
        self.assertEqual(events,['run val','pass val','run train','pass train'])
        events.clear()
        with self.assertRaises(ValueError):
            p.stages(solve,lambda *args: p.require(False,'bad route'))
        self.assertEqual(events,['run val'])

    def test_restart_checks_archive_and_boundaries(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'blocks').mkdir()
            rec = {'a':{'n':1}}
            first = np.array([[-75.,1.]])
            arrays = dict(primary=first,clean=first[:,0],hard=np.array([],int),
                          retry=np.zeros(0,bool),powers=np.empty((0,3)),echoes=np.empty((0,3),int),
                          uncertain=np.zeros(1,bool))
            path = Path(str(p.radio.block_path(out,'a',0))+'.npz')
            sha = p.radio.archive(path,**arrays)
            mark = dict(key='a',start=0,stop=1,grid='g',sha=sha,**p.radio.validate(arrays,1))
            p.write(path.with_suffix('.json'),mark)
            self.assertEqual(len(p.verify_blocks(out,rec,'g')),1)
            with self.assertRaises(ValueError):
                p.verify_blocks(out,rec,'other')
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                p.verify_blocks(out,rec,'g')

    def test_missing_and_dominated_records(self):
        attrs = dict(ap=[1.,2.,3.],partition='val',exclusion=None)
        floor = {'a.L1':dict(rows=[1],**attrs)}
        score = dict(length=3.,no_path=0.,longest=1.,severe=1.)
        bounds = dict(best=1.,worst=1.,sensitive=False)
        task = dict(row=1,peaks=[1.,1.,1.],new=score.copy(),old=score,geo=score,lo=None,
                    repeated=0,new_bounds=bounds,geo_bounds=bounds)
        docs = {'a.L1':dict(stem='a.L1',rows=[task],**attrs)}
        with self.assertRaises(ValueError):
            p.review('val',floor,{})
        with self.assertRaisesRegex(ValueError,'census'):
            p.review('val',floor,docs)
        task['new']['length'] = 3.2
        with self.assertRaisesRegex(ValueError,'dominated'):
            p.review('val',floor,docs)

    def test_sensitive_route_blocks_release(self):
        with TemporaryDirectory() as tmp, patch.object(p,'RUN',Path(tmp)):
            root = Path(tmp)/'val/navigation'
            root.mkdir(parents=True)
            for name in ['grid','manifest']:
                p.write(root.parent/(name+'.json'),{})
            ctx = dict(protocol='x',radio=p.digest(root.parent/'manifest.json'),
                       grid=p.digest(root.parent/'grid.json'))
            p.write(root/'summary.json',dict(tasks=1000,sensitive=1))
            p.write(root/'manifest.json',dict(context=ctx,summary=p.digest(root/'summary.json'),
                    files={str(i):'hash' for i in range(75)},tasks=1000,split='val'))
            with self.assertRaisesRegex(ValueError,'incomplete approval'):
                p.release('val','x',p.digest(root/'manifest.json'))
