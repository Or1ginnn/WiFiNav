"""Check native gain reuse, disabled slots, handoff replay and quality flags."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from scipy.spatial import cKDTree

from wifinav_chords import build
from wifinav_physical_routes import library, values
from wifinav_wide_routes import check_menu, code, cuts, task
from wifinav_wide_verify import readings, reverse_check


class TestWideMenu(unittest.TestCase):
    def test_menu_rejects_missing_or_duplicate_site(self):
        gains = np.zeros((5,10))
        gains[3] = np.nan
        valid = [(0,15,-1,0), (2,9,4,21)]
        self.assertEqual(check_menu(np.array(valid),gains),valid)
        bad = [(0,15,-1,0),(5,9,-1,0),(1,0,-1,0),(3,9,-1,0),
               (2,9,3,15),(2,9,2,9),(2,9,1,15),(0,9,-1,21),(0,9,2,0)]
        for layout in bad:
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                check_menu(np.array(valid+[layout]),gains)

    def test_hysteresis_replay(self):
        rng = np.random.default_rng(66)
        gains = rng.integers(-98, -74, (48, 126)).astype(float)
        idx = rng.integers(0,126,500)
        for layout in [(0,15,47,9), (3,9,4,9), (44,9,45,21), (32,9,-1,0)]:
            a, p, b, q = layout
            result,hops = readings(gains,idx,layout)
            ref, n = values(gains[[a,b]][:,idx],(p,q))
            np.testing.assert_array_equal(result,ref)
            self.assertEqual(hops,n)


class TestWideSolve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        src = Path(__file__).resolve().parents[1]/'tools/wifinav_physical_search.cpp'
        dst = Path(cls.tmp.name)/'search.so'
        subprocess.run(['c++','-std=c++17','-O3','-fPIC','-ffp-contract=off',
                        '-shared',str(src),'-o',str(dst)],check=True)
        cls.lib = library(dst)
        segments = Path(cls.tmp.name)/'segments.so'
        build(segments, False)
        env = patch.dict(os.environ, WIFINAV_SEGMENTS_SO=str(segments))
        env.start()
        cls.addClassCleanup(env.stop)

    def run_floor(self, masked):
        x,z = np.indices((27,7)).reshape(2,-1)*.1
        p = np.column_stack((x,np.zeros(len(x)),z))
        tree = cKDTree(p[:,::2])
        n = len(p)
        mid = tree.query([1.3,.6])[1]
        # Only three edges, each specific to this task.
        shared = np.empty((0,2),int)
        u = np.array([[0,0,0],[2.6,0,0]])
        extra = np.array([[mid,n],[mid,n+1],[n,n+1]])
        added = (u,extra,np.array([n,n+1]))
        gains = np.full((48,n),np.nan)
        gains[0] = -100.
        gains[1] = np.where((x>=.7)&(x<=1.9)&(z<=.1),-100.,-71.)
        gains[2] = -71.
        gains[3] = np.where(x<=1.3,-71.,-100.)
        gains[47] = np.where(x>1.3,-71.,-100.)
        valid = np.ones(n,bool)
        valid[mid] = not masked
        menu = [(0,9,-1,0),(1,9,-1,0),(2,9,-1,0),(0,9,1,9),
                (3,9,47,9),(0,15,-1,0)]
        check = lambda a,b,pts: True
        base = (p,shared,cuts(p,shared,tree))
        row = task(base, added, tree, gains, valid, self.lib, check, 10000, menu)
        seen, err = reverse_check({'tasks':{'1':row}}, (p,shared,{'1':added}), tree,
                                  check, gains, valid, menu)
        self.assertLess(err,1.e-8)
        self.assertEqual((seen['over'],seen['same'],seen['change']),(2,2,2))
        self.assertEqual(seen['strict'],0 if masked else 2)
        self.assertEqual(row['layouts'][code(menu[-2])]['base']['hops'],1)
        self.assertEqual(len(row['paths']),1)
        row['layouts'][code(menu[0])]['base']['mean_dbm'] += .5
        with self.assertRaises(ValueError):
            reverse_check({'tasks':{'1':row}}, (p,shared,{'1':added}), tree,
                          check, gains, valid, menu)

    def test_mutable_native_buffer(self):
        self.run_floor(False)

    def test_rejected_grid_cell_does_not_change_denominator(self):
        self.run_floor(True)
