import math
import unittest

import numpy as np
from wifinav_body_radio import channel, offsets, weights


class BodyRadioTests(unittest.TestCase):
    def test_antenna_order(self):
        np.testing.assert_allclose(offsets(math.pi/2,4),[[1,-1],[-1,-1],[1,1],[-1,1]],atol=1e-10)
        np.testing.assert_allclose(offsets(0,4),offsets(2*math.pi,4),atol=1e-10)

    def test_single_ray_phase_turn(self):
        parts = (np.array([[1.,0.]]), np.full((1,64),1.e-4),np.zeros((4,64)))
        db,read,a = channel(parts,0,1)
        db2,_,b = channel(parts,math.pi/2,1)
        self.assertAlmostEqual(db,-65)
        self.assertAlmostEqual(db2,db)
        self.assertAlmostEqual(read,db)
        np.testing.assert_allclose(a[:,0],np.array([-1,-1,1,1])*1.e-4j,atol=1e-12)
        np.testing.assert_allclose(b[:,0],np.array([1,-1,1,-1])*1.e-4j,atol=1e-12)

    def test_no_path_and_weak_are_distinct(self):
        noise = np.ones((4,64))
        self.assertEqual(channel((np.empty((0,2)),np.empty((0,64)),noise),0,1),(None,None,None))
        weak = channel((np.array([[0.,1.]]),np.full((1,64),1.e-6),noise),0,1)
        self.assertEqual(weak,(-105.,None,None))

    def test_loss_weights(self):
        a,b,c=(0,1),(2,1),(-1,0)
        self.assertEqual(weights([a,b,a,c,b]),[.5,.5,.5,1.,.5])
        self.assertAlmostEqual(sum(weights([a]*160+[b,c])),3.)

    def test_offline_weights_must_match(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from wifinav_native_inputs import training_targets
        with TemporaryDirectory() as tmp:
            f = Path(tmp)
            (f/"labels.json").write_text('[[21,0,"usable",-81,0],[21,1,"unknown",null,0]]')
            (f/"weights.json").write_text('[[21,0,1]]')
            self.assertEqual(training_targets(f),{(21,0):(-81,1)})
            (f/"weights.json").write_text('[[21,1,1]]')
            with self.assertRaises(ValueError):
                training_targets(f)

    def test_csi_does_not_peek_or_count_turns_as_movement(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from wifinav_native_inputs import csi_prefix
        with TemporaryDirectory() as tmp:
            f = Path(tmp)
            np.savez(f/"history.npz",pose=[[0,0,0],[0,0,1],[.3,0,1],[.6,0,1]],
                     rssi=[-70,-60,np.nan,-40],received=[1,1,0,1],csi=np.ones((4,4,64)))
            rows=list(csi_prefix(f,2))
            self.assertEqual([r[0] for r in rows],[0,2])
            self.assertEqual(rows[0][-1][0],-70)
            self.assertIsNone(rows[1][-1])
