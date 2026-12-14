import unittest
from types import SimpleNamespace
import numpy as np
from wifinav_val_complete import priority, batches, control_block
from wifinav_val_replan import check_channel, sensitivity


class CompletionTests(unittest.TestCase):
    def test_control_uses_block_id_instead_of_absolute_offset(self):
        ids = np.array([36,398,399,400,820])
        np.testing.assert_array_equal(control_block(ids),[398,399,400])

    def test_priority_does_not_cherry_pick_power(self):
        self.assertEqual(priority(-103., -45., np.nan, np.nan, -71.), 1)
        self.assertEqual(priority(np.nan, -92., np.nan, np.nan, -50.), 2)
        self.assertEqual(priority(np.nan, np.nan, np.nan, np.nan, -165.), 5)
        self.assertEqual(priority(np.nan, np.nan, -111., -60., -88.), 3)
        self.assertEqual(priority(np.nan, np.nan, np.nan, -91., -55.), 4)
        with self.assertRaises(ValueError):
            priority(np.nan, np.nan, np.nan, np.nan, np.nan)

    def test_sparse_blocks_preserve_original_receiver_order(self):
        ids = np.r_[5, 119:185, 257, 367, 610]
        groups = list(batches(ids))
        np.testing.assert_array_equal(np.concatenate(groups), ids)
        for g in groups:
            self.assertTrue(0 < len(g) <= 16)
            self.assertEqual(g[0]//128, g[-1]//128)

    def test_fields_do_not_generate_weak_packets(self):
        csi=np.zeros((2,4,64),dtype=complex)
        csi[0]=1e-4
        a=dict(clean=np.array([-84.,-100.]), receipt=np.array([True,False]),
               measured=np.array([-65.,np.nan]),csi=csi)
        check_channel(a)
        a["clean"][1]=np.nan
        with self.assertRaises(AssertionError):
            check_channel(a)
        a["clean"][1]=-100.
        csi[1]=1.e-7
        with self.assertRaises(AssertionError):
            check_channel(a)

    def test_through_sensitivity_preserves_original_field(self):
        tree=SimpleNamespace(data=np.array([[0.,0.],[1.5,0.],[3.,0.]]),
                             query=lambda mid: (np.zeros(len(mid)),None),
                             query_ball_point=lambda mid,radius: [range(3) for _ in mid])
        field=SimpleNamespace(db=np.array([-90.,-90.,-80.]),tree=tree)
        p=np.array([[0.,0.,0.],[3.,0.,0.]])
        result=sensitivity(field,p,np.array([False,True,False]))
        self.assertTrue(result["sensitive"])
        self.assertAlmostEqual(result["direct_m"],1.5)
        self.assertAlmostEqual(result["worst"],3.)
        self.assertAlmostEqual(result["best"],.75)
        self.assertTrue(np.isfinite(field.db).all())


class RefinementTests(unittest.TestCase):
    def test_final_search_does_not_override_existing_paths_or_invent_packets(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from wifinav_val_refine import apply_refinement, digest
        data=dict(method=np.array([0,1,5,5,5]), clean=np.array([-92.,-86.,-100.,-112.,-110.]),
                  measured=np.full(5,np.nan),receipt=np.zeros(5,bool),csi=np.zeros((5,4,64),complex))
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/"S.L1.2.npz"
            h=np.zeros((3,4,64),complex)
            h[0]=1e-4
            np.savez(f,index=np.array([2,3,4]),clean=np.array([-65.,np.nan,-115.]),
                     csi=h,measured=np.array([-65.,np.nan,np.nan]))
            apply_refinement(f.parent,"S.L1",dict(files={f.name:dict(sha=digest(f),counts=[])}),data)
        np.testing.assert_array_equal(data["method"],[0,1,5,6,5])
        np.testing.assert_array_equal(data["clean"],[-92.,-86.,-65.,-112.,-115.])
        check_channel(data)

    def test_rebuild_reads_source_hash_before_registering_new_output(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        from wifinav_val_replan import merge_floor, digest
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            out=base/"updated"
            (base/"radio01").mkdir()
            (out/"radio01").mkdir(parents=True)
            name="radio01/S.L1.npz"
            np.savez(base/name,clean=np.array([-88.]),measured=np.array([np.nan]),
                     receipt=np.array([False]),csi=np.zeros((1,4,64)),xyz=np.zeros((1,3)))
            record=dict(prior={name:digest(base/name)},files={})
            with patch("wifinav_val_replan.BASE",base):
                merge_floor(base,out,"S.L1",np.array([],int),record,base,{})
            self.assertEqual(record["files"][name],digest(out/name))
            self.assertEqual(record["prior"][name],digest(base/name))
