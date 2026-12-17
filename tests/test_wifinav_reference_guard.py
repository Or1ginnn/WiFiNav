from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from wifinav_reference_guard import accept, bend_peak, forward_run, verify
from wifinav_spatial import peak
from wifinav_spatial_compare import measure


class GuardTest(unittest.TestCase):
    def test_turns_vs_pacing(self):
        self.assertTrue(forward_run(np.array([[0,0],[.03,0],[.03,.02]])))
        self.assertFalse(forward_run(np.array([[0,0],[.01,0]]*10)))
        d=np.array([1.,.03,.03,1.])
        p=np.array([[-1,0],[0,0],[.03,0],[.03,.03],[.03,1.03]])
        self.assertEqual(bend_peak((p,np.arange(4),d),np.array([-76,-75,-75,-76])),1.)

    def test_release_blocks_loops_unknown_and_bad_fallback(self):
        ok=dict(path=[0,1,2],route=[[0],[1],[2]],lo=None,hi=2.)
        good=dict(peak=1.9,verdict='pass')
        self.assertEqual(accept(ok,good),good)
        self.assertEqual(accept(dict(ok,route=[[0],[0],[1]]),good),good)
        for r,m in [(dict(ok,path=[0,1,0]),good),(dict(ok,route=[[0],[1],[0]]),good),
                    (ok,dict(good,verdict='unknown')),(ok,dict(peak=2.3,verdict='fail')),
                    (dict(ok,lo=2.1,hi=2.1001),dict(peak=2.4,verdict='fail'))]:
            with self.assertRaises(ValueError):
                accept(r,m)

    def test_true_radio_crossings(self):
        from scipy.spatial import cKDTree
        from types import SimpleNamespace
        field=SimpleNamespace(tree=cKDTree([[-.02,0],[.02,0]]),db=np.array([-80.,-65.]))
        row=dict(path=[0,1],route=[[-1.,0,0],[1.2,0,0]],lo=None,hi=2.)
        self.assertAlmostEqual(verify(field,np.zeros(2,bool),row)['peak'],1.)
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            verify(field,np.array([False,True]),row)

    def test_grouped_reverse_and_interval_bounds(self):
        rng=np.random.default_rng(305)
        for _ in range(200):
            x=rng.normal(size=(40,2))*.02
            p=np.vstack([[0.,0.],x.cumsum(axis=0)])
            d=np.linalg.norm(x,axis=1)
            w=rng.random(40)<.45
            v=peak(p,w,d)
            db=np.where(w,-76,-75)
            self.assertAlmostEqual(measure((p,np.arange(40),d),db)[0],v)
            self.assertAlmostEqual(peak(p[::-1],w[::-1],d[::-1]),v)
            self.assertLessEqual(bend_peak((p,np.arange(40),d),db),v+1e-8)
            self.assertLessEqual(v,peak(p,w|(rng.random(40)<.2),d)+1e-8)

    def test_saved_route_audit_blocks_original_credit_before_publication(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from types import SimpleNamespace
        from scipy.spatial import cKDTree
        import wifinav_grid2_pipeline as prod
        with TemporaryDirectory() as tmp:
            file=Path(tmp)/'field.npz'
            np.savez(file,uncertain=np.zeros(3,bool))
            field=SimpleNamespace(tree=cKDTree([[-.04,0],[0,0],[.04,0]]),db=np.array([-85,-65,-85]))
            # A short zigzag adds length but never gets 5 cm away inside the good interval.
            row=dict(row=1,lo=None,hi=2.,path=list(range(5)),
                     route=[[-1.1,0,0],[0.,0,0],[.01,0,.01],[-.01,0,.01],[1.1,0,0]])
            with patch.object(prod.nav,'verify_row'):
                with self.assertRaisesRegex(ValueError,'spatial recovery'):
                    prod.audit_saved_rows(field,file,{1:{}},[row])

    def test_old_or_inconsistent_certificates_cannot_bypass_replay(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import wifinav_grid2_pipeline as cpu
        import wifinav_route_cuda as gpu
        for engine,folder in [(cpu,'navigation'),(gpu,gpu.FOLDER)]:
            with TemporaryDirectory() as tmp, patch.object(engine,'RUN',Path(tmp)), patch.object(engine,'state') as state:
                root=Path(tmp)/'val'/folder
                root.mkdir(parents=True)
                for name in ('grid','manifest'):
                    cpu.write(root.parent/(name+'.json'),{})
                ctx=dict(protocol='x',radio=cpu.digest(root.parent/'manifest.json'),grid=cpu.digest(root.parent/'grid.json'))
                for expected,extra in [(False,{}),(False,dict(spatial_pins=cpu.spatial_pins(),spatial_over=2)),
                                       (True,dict(spatial_pins=cpu.spatial_pins(),spatial_over=1))]:
                    cpu.write(root/'summary.json',dict(tasks=1000,sensitive=0,guarded_over=[2,2,1],**extra))
                    cpu.write(root/'manifest.json',dict(context=ctx,summary=cpu.digest(root/'summary.json'),
                              files={str(i):'hash' for i in range(75)},tasks=1000,split='val'))
                    sha=cpu.digest(root/'manifest.json')
                    if expected:
                        engine.release('val','x',sha)
                        state.assert_called_once()
                    else:
                        with self.assertRaisesRegex(ValueError,'incomplete approval'):
                            engine.release('val','x',sha)
                        state.assert_not_called()
