import base64
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_val2_review as report


class Val2ReviewTest(unittest.TestCase):
    def test_loop_diagnostic_preserves_only_existing_edges(self):
        nodes = [0,1,2,3,2,1,4,5,4,6]
        points = [[x,0,0] for x in nodes]
        self.assertEqual(report.erase_loops(nodes,points),[points[i] for i in (0,1,6,9)])
        points[5][0] = 30
        with self.assertRaises(AssertionError):
            report.erase_loops(nodes,points)

    def test_diagnostic_is_distinct_from_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'index.html'
            raw=dict(preview=False,diagnostic=True,tasks=[{}]*1000,meta={'routes':'release'})
            with self.assertRaises(ValueError):
                report.render(json.dumps(raw),path)
            raw['meta']=dict(haltedFiles=report.HALTED_FILES,haltedSummary=report.HALTED_SUMMARY)
            raw['diagnostic']=False
            with self.assertRaises(ValueError):
                report.render(json.dumps(raw),path)
            raw['diagnostic']=True
            report.render(json.dumps(raw),path)
            self.assertTrue(path.exists())

    def test_longest_location_bridges_only_short_good_gaps(self):
        v=[(-60.,1.),(-80.,1.2),(-65.,.04),(-81.,.9),(-60.,.06),(-90.,1.7),(-65.,.03)]
        np.testing.assert_allclose(report.peak_location(v),[1.,3.14])
        self.assertEqual(report.peak_location([(-75.,3.)]),[0.,0.])

    def test_display_does_not_move_thresholds(self):
        raw=np.array([-394.681,-75.00001,-75.,-74.99999,-67.001,-67.,-45.])
        code=report.radio_codes(raw)
        self.assertTrue(all(code>0))
        for threshold in (-75,-67):
            np.testing.assert_array_equal(code<(threshold*100+50000),raw<threshold*1.)
        with self.assertRaises(ValueError):
            report.radio_codes([float('nan')])

    def test_sparse_world_to_grid(self):
        points=np.array([[-.5,2.,.9],[-.48,2.,.9],[-.48,2.,.92]])
        db=np.array([-68.,-82.,-40.])
        row=report.raster(points,db,np.array([True,False,True]))
        cells=np.frombuffer(gzip.decompress(base64.b64decode(row['grid'])),dtype='<u2')
        self.assertEqual(row['size'],[2,2])
        self.assertEqual(row['uncertain'],[0,3])
        self.assertEqual(list(cells),[43200,41800,0,46000])
        self.assertAlmostEqual(row['coverage'],1/3)
        with self.assertRaises(ValueError):
            report.raster(points[[0,0,1]],db,np.zeros(3,bool))

    def test_profile_has_exact_unrounded_gate_and_marked_bounds(self):
        try:
            from scipy.spatial import cKDTree
        except ImportError:
            self.skipTest('SciPy required for path checks')
        from types import SimpleNamespace
        p=np.array([[0.,0.,0.],[2.002,0.,0.]])
        db=np.array([-76.,-80.])
        # Single uncertain site at the end of a contiguous severe segment.
        field=SimpleNamespace(tree=cKDTree(p[:,[0,2]]),db=db,values=lambda pts: (db[-1:],0.))
        metrics=dict(length=2.002,severe=2.002,weak=2.002,longest=2.002,no_path=0)
        check=report.path_review(p,field,np.arange(2),np.array([False,True]),metrics,2.002)
        self.assertAlmostEqual(check['low'],1.001)
        self.assertAlmostEqual(check['high'],2.002)
        self.assertAlmostEqual(check['uncertain'],1.001)
        with self.assertRaises(ValueError):
            report.path_review(p,field,np.arange(2),np.array([False,True]),metrics,2.)

    def test_block_partial_and_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'index.html'
            raw={'preview':False,'tasks':[],'meta':{}}
            with self.assertRaises(ValueError):
                report.render(json.dumps(raw),path)
            raw.update(preview=True,example='</script>')
            report.render(json.dumps(raw),path)
            self.assertIn(r'\u003c/script>',path.read_text())
            with self.assertRaises(FileExistsError):
                report.render(json.dumps(raw),path)
