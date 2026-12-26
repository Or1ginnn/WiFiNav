"""Regression cases for per-scene eligibility and AP power / site replay."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from wifinav_mesh_discrepancy import compare
from wifinav_quality_mask import valid_cells
from wifinav_scene_quality import path_samples, span, save, sha
from wifinav_scene_sweep import evaluate, locations
from wifinav_screen_probes import approved_overlay


class GeometryTest(unittest.TestCase):
    def test_samples_at_bends(self):
        points, dist = path_samples([[0., 0.], [.05, 0.], [.05, -.03]], 2.4)
        self.assertAlmostEqual(dist[-1], .08)
        self.assertLessEqual(np.diff(dist).max(), .02)
        np.testing.assert_allclose(points[[0, 3, -1]], [[0,0,2.4],[.05,0,2.4],[.05,.03,2.4]])
        # No invented chord between two disjoint missing runs.
        self.assertAlmostEqual(span([True, True, False, True, True, True], dist), .03)
        self.assertEqual(span(np.zeros(len(dist), bool),dist),0.)

    def test_triangle_comparison(self):
        faces = np.arange(18,dtype=np.float32).reshape(2,3,3)
        self.assertFalse(np.any(compare(faces,faces[::-1,::-1])))
        a,b = compare(faces,np.stack([faces[0],faces[0]]))
        self.assertTrue(a.all() and b.all())

    def test_overlay_integrity_and_block(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            keys = ['semantic.glb','semantic.txt','basis.glb']
            raw = [hashlib.sha256(i.encode()).hexdigest() for i in keys]
            sources = {'data/scene_datasets/x.'+k:v for k,v in zip(keys,raw)}
            g = dict(source_ref='x.basis.glb',source_sha256=sources)
            save(d/'x.json',dict(files=sources,scene='x',exclude=[],input_sha='id',patch=1))
            np.savez(d/'x.npz',wall=np.ones((1,3,3)),mesh_sha=raw[0],annotation_sha=raw[1],basis_sha=raw[2])
            m = dict(blocked_scenes={},input_sha='id',decisions={'x.L1':{}},repairs={'x':sha(d/'x.npz')})
            save(d/'quality.json',m)
            self.assertEqual(approved_overlay(d,g)[0].shape,(1,3,3))
            with self.assertRaises(ValueError):
                approved_overlay(d,dict(g,source_sha256={k:'bad' for k in sources}))
            with (d/'x.npz').open('ab') as f:
                f.write(b'tampered')
            with self.assertRaises(ValueError):
                approved_overlay(d,g)
            m['blocked_scenes']={'x':['mismatch']}
            (d/'quality.json').write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError,'unavailable'):
                approved_overlay(d,g)
            with self.assertRaises(FileExistsError):
                save(d/'x.json',{})

    def test_rejects_wrong_grid_or_revision(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            save(d/'quality.json',{'version':1})
            grid = d/'grid.npy'
            np.save(grid,np.eye(3))
            use = np.array([False,True,True])
            mask = d/'valid_cells.npz'
            np.savez(mask, sample=use)
            item = dict(grid_sha=sha(grid),n=3,usable=2)
            save(d/'valid_cells.json',dict(quality_sha=sha(d/'quality.json'),mask_sha=sha(mask),
                                           floors={'sample':item}))
            np.testing.assert_array_equal(valid_cells(d,'sample',grid),use)
            np.save(grid,np.eye(3)[::-1])
            with self.assertRaises(ValueError):
                valid_cells(d,'sample',grid)

    def test_selection(self):
        sites = {str(i):[i,0,i] for i in range(6)}
        record = dict(anchor='0',sites=sites)
        self.assertEqual(locations(record,list(sites)[:-1]),['0','4','2'])
        with self.assertRaises(ValueError):
            locations(record,['1','2','3'])

    def test_power_and_handoff(self):
        g = np.array([[-80,-100,-100],[-100,-79,-79],[-100,-100,-100.]])
        p = np.column_stack([np.arange(4)*1.1,np.zeros(4)])
        scores = {key:(w, d, h) for key,w,d,h in evaluate(g,np.ones(3)*1.1,p)}
        self.assertEqual(len(scores),63)
        self.assertEqual(scores['090000'],(2.2,2.2,0))
        self.assertEqual(scores['090900'],(0.,0.,1))
        self.assertAlmostEqual(scores['000021'][0],3.3)
        # A 2 dB stronger AP does not cause a handoff.
        g[1,1:]=-98.
        self.assertEqual(dict((k,h) for k,w,d,h in evaluate(g,np.ones(3)*1.1,p))['090900'],0)


if __name__ == '__main__':
    unittest.main()
