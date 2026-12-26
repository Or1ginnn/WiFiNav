"""Small deterministic checks for coarse multi-AP proposal ranking."""
import itertools
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
from scipy.spatial import cKDTree

from wifinav_wide_screen import layouts,library,navigation_tree,pack,score,via_routes


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        binary = Path(cls.temp.name)/'screen.so'
        cpp = Path(__file__).resolve().parents[1]/'tools'/'wifinav_wide_screen.cpp'
        subprocess.run(['g++','-O3','-std=c++17','-ffp-contract=off','-fPIC','-shared',
                        str(cpp),'-o',str(binary)],check=True)
        cls.lib = library(binary)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_single_and_pairs(self):
        codes = layouts(48)
        self.assertEqual(len(codes),10296)
        self.assertEqual(len(set(map(tuple,codes))),len(codes))
        a,b = codes[codes[:,2]<0],codes[codes[:,2]>=0]
        self.assertEqual(len(a),144)
        self.assertTrue((a[:,3]==0).all())
        self.assertTrue((b[:,2]>b[:,0]).all())
        self.assertEqual(set(map(tuple,b[:9,1::2])),set(itertools.product([9,15,21],repeat=2)))
        self.assertEqual(len(layouts(24)),24*3+276*9)

    def trial(self,routes,dist,gaps,mask):
        # Each route has two private cells with equal lengths.
        gains = np.asarray(routes).T.astype(float)-9
        n = len(gaps)
        codes = np.array([[0,9,-1,0],[1,9,-1,0],[0,9,1,9]],np.int32)
        return score(self.lib,codes,gains,
                     (np.arange(2*n),np.arange(0,2*n+1,2,dtype=np.int32),
                      np.repeat(np.asarray(dist,dtype=float)/2,2),np.asarray(gaps,float),
                      np.asarray(mask,np.uint8)))

    def test_switch_threshold_and_reset(self):
        base = [[-64,-68],[-78,-75.1]]
        alt = [[-76,-74],[-78,-75]]
        out = self.trial(base+alt,[2.,2.1],[0,.2],[0,0])
        # Starting a new route must reset to strongest, and a 3 dB
        # stronger AP on that route triggers a switch at equality.
        self.assertLess(out[0],1)
        self.assertGreaterEqual(out[1],1)
        self.assertGreaterEqual(out[2],1)
        initial = [[-64,-68],[-78,-75]]
        self.assertLess(self.trial(initial+alt,[2.,2.1],[0,.2],[0,0])[2],1)

    def test_mask_gap_and_competitor(self):
        bad = [[-85,-85]]*2
        good = [[-70,-70]]*2
        def trial(gap=.2,mask=0):
            return self.trial(bad+good,[3.,3.5],[0,gap],[0,mask])
        self.assertTrue((trial()>=1).all())
        self.assertTrue((trial(.1999)<1).all())
        self.assertTrue((trial(mask=1)<1).all())
        out = self.trial(bad+good+good,[3.,3.5,3.2],[0,.5,.1],[0,0,0])
        self.assertTrue(((out<1)&(out>=.65)).all())

    def test_interpolation_and_geometry(self):
        a = np.array([[0.,0.,0.],[2.,0.,0.]])
        b = np.array([[0.,0.,0.],[1.,0.,.3],[2.,0.,0.]])
        xy = np.array([[0.,0.],[1.,.3],[2.,0.]])
        tree = cKDTree(xy)
        ids,offsets,d,gap,mask = pack([a,b],tree,tree,np.ones(3,dtype=bool))
        self.assertAlmostEqual(d[:offsets[1]].sum(),2.)
        self.assertEqual(offsets[-1],len(ids))
        self.assertAlmostEqual(gap[1],.3,delta=.01)
        self.assertFalse(mask.any())

    def test_graph_proposal_never_retraces(self):
        p = np.array([[0.,0.,0.],[2.,0.,0.],[1.,0.,.35],[1.,0.,-.35]])
        # The last vertex is a dead end.
        e = np.array([[0,1],[0,2],[1,2],[0,3]],np.int32)
        actual = list(via_routes(p,e,e[:0],np.array([0,1]),navigation_tree(p)))
        self.assertEqual(actual,[[0,2,1]])

    def test_bad_vertices_keep_original_indices(self):
        p = np.array([[0.,0.,0.],[np.nan]*3,[2.,0.,0.],[1.,0.,.35],[1.,0.,-.35]])
        e = np.array([[0,2],[0,3],[2,3],[0,4]],np.int32)
        actual = list(via_routes(p,e,e[:0],np.array([0,2]),navigation_tree(p)))
        self.assertEqual(actual,[[0,3,2]])
