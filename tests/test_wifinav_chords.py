import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_chords as c
from wifinav_continuous import guarded_peak

class ChordTests(unittest.TestCase):
    def test_dust_cannot_restart_recovery(self):
        seq=[(-60,1.-2**-53),(-80,2**-53)]
        middle = c.intervals(seq,.014,False)
        self.assertEqual(middle,[(-60,.014)])
        self.assertEqual(guarded_peak([(-80,1.9),(-60,.036)]+middle+[(-80,.9)],.05),1.9)
        self.assertEqual(len(c.intervals([(-80,1.e-8),(-60,1-1.e-8)],.014,True)),2)

    def test_renumber(self):
        p=np.array([[1.,1.,0.],[0.,1.,1.],[2.,1.,1.]])
        _,a,b,r=c.canonical(p,[(0,1),(0,2)])
        _,x,y,s=c.canonical(p[::-1],[(1,2),(0,2)])
        np.testing.assert_array_equal(a,x)
        np.testing.assert_array_equal(b,y)
        np.testing.assert_array_equal(r,~s)

    def test_native_and_reference(self):
        try:
            from scipy.spatial import cKDTree
        except ImportError:
            self.skipTest('SciPy required for spatial integration')
        with TemporaryDirectory() as d:
            lib=Path(d)/'check.so'
            c.build(lib,False)
            engine=c.Engine(lib,False)
            grid=np.indices((18,18)).reshape(2,-1).T*.02
            tree=cKDTree(grid)
            db=np.arange(len(grid),dtype=float)
            rng=np.random.default_rng(451)
            p=rng.uniform(0,.34,(90,3))
            p[:5]=[[0,0,0],[.02,0,.02],[.04,0,0],[.01,0,.01],[.01,.1,.01]]
            e=[(i,i+1) for i in range(len(p)-1)]
            e += [(0,3),(1,3),(0,4)]
            ref=c.cpu_cells(p,e,tree,db)
            new={(u,v):z for u,v,z in engine.batch(p,e,tree,db)}
            rev=c.cpu_cells(p[::-1],[(len(p)-1-v,len(p)-1-u) for u,v in e],tree,db)
            for i,j in e:
                self.assertEqual(ref[i,j],rev[len(p)-1-j,len(p)-1-i][::-1])
                np.testing.assert_allclose(ref[i,j],new[i,j],rtol=0,atol=1e-12)
            self.assertTrue(engine.count['native'] and engine.count['overflow'])
