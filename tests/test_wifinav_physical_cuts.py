"""Cross-check graph integration against the independent Python chord hull."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from wifinav_chords import build, cpu_cells
import wifinav_physical_cuts as pc

try:
    from scipy.spatial import cKDTree
except ImportError:
    cKDTree = None


@unittest.skipIf(cKDTree is None,'requires SciPy')
class TestPhysicalCuts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        lib = Path(cls.directory.name)/'segments.so'
        build(lib,False)
        env = patch.dict(os.environ, WIFINAV_SEGMENTS_SO=str(lib))
        env.start()
        cls.addClassCleanup(env.stop)

    def cross_check(self, p, edges, sites):
        tree = cKDTree(sites)
        with patch.object(pc,'BLOCK',47):
            off, ids, d = pc.cuts(p,edges,tree)
        self.assertEqual((off.dtype,ids.dtype,d.dtype),(np.int64,np.int32,np.float64))
        self.assertEqual(off.shape,(len(edges)+1,))
        self.assertEqual((off[0],off[-1]),(0,len(ids)))
        self.assertTrue(np.all(np.diff(off)>0))
        self.assertTrue(np.all(d>0.))
        ref = cpu_cells(p,edges,tree,np.arange(len(sites)))
        for h,(a,b) in enumerate(edges):
            sl = slice(off[h],off[h+1])
            np.testing.assert_array_equal(ids[sl],[j for j,w in ref[a,b]])
            np.testing.assert_allclose(d[sl],[w for j,w in ref[a,b]],rtol=0,atol=1.e-12)

    def test_snapped_lattice_and_missing_nodes(self):
        rng = np.random.default_rng(892)
        sites = np.indices((18,22)).reshape(2,-1).T*.02 + [.793,-1.1292]
        p = np.column_stack([sites[:,0],rng.normal(0,.001,len(sites)),sites[:,1]])
        e = np.array([(i,i+k) for i in range(len(sites)-23) for k in (1,21,22,23)])
        p[4] = np.nan
        e = e[~(e==4).any(axis=1)]
        self.cross_check(p,e,sites)
        self.cross_check(p.astype('f').astype(float),e,sites[::-1][::2])

    def test_private_edges_and_long_overflow(self):
        rng = np.random.default_rng(73)
        sites = np.indices((91,16)).reshape(2,-1).T*.02
        p = rng.uniform(size=(130,3))*[1.8,.1,.30]
        p[:6] = [[1.8,0,.01],[0,0,.01],[.02,.02,.02],[.02,0,.02],
                 [.04,0,0],[0,0,.04]]
        e = np.array([(i,i+1) for i in range(len(p)-1)]+[(1,3),(1,4),(1,5)])
        self.cross_check(p,e,sites)

    def test_boundaries_and_reverse(self):
        sites = np.array([[0.,0.],[0.,.02],[.02,.02],[.02,0.]])
        p = np.array([[0.,0.,0.],[.02,0.,.02],[.01,0.,0.],[.01,0.,.02],
                      [.01,1.,.02],[.02,0.,.02000000000000001]])
        edges = np.array([[0,1],[2,3],[3,4],[0,5]])
        self.cross_check(p,edges,sites)
        self.cross_check(p[::-1], len(p)-1-edges[:,::-1],sites)

    def test_empty_and_invalid(self):
        p = np.zeros((3,3))
        tree = cKDTree([[.1,.2]])
        off,ids,d = pc.cuts(p,np.empty((0,2),int),tree)
        self.assertEqual((off.tolist(),len(ids),len(d)),([0],0,0))
        for e in ([[2,0]], [[1,3]], [[0,1]]):
            with self.assertRaises(ValueError):
                pc.cuts(p,e,tree)


if __name__ == '__main__':
    unittest.main()
