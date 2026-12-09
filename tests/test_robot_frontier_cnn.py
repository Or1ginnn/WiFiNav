"""Prefix, frame, abstention and denominator regressions for the robot-only pilot."""
import base64
import sys
from pathlib import Path
import unittest

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from pilot_robot_frontier_train import features, metrics, select_training_rows, local_ap_position, observed_link, csi_alignment


class FrontierCNNTest(unittest.TestCase):
    def setUp(self):
        state = np.array([[0,1],[2,0]],dtype=np.uint8)
        self.view = dict(shape=[2,2],state_b64=base64.b64encode(state).decode(),
                         first_center_xz=[0,0],column_step_xz=[0,-.2],row_step_xz=[-.2,0])

    def test_same_frame_and_prefix(self):
        h = [[0,[0,.2],None],[3,[.2,0],-80],[6,[0,0],-55]]
        x,a,b,_ = features([0,0],[0,.2],self.view,h,3)
        old = features([0,0],[0,.2],self.view,h[:2],3)
        np.testing.assert_array_equal(x,old[0])
        np.testing.assert_array_equal(a,old[1])
        self.assertEqual(b,-80)
        self.assertEqual(x[0,32,33],1)
        self.assertEqual(x[1,33,32],1)
        self.assertGreater(x[4,33,32],0)
        self.assertGreater(x[3,32,33],0)
        _,a,b,status = features([0,0],[0,0],self.view,h,0)
        self.assertEqual((a,b,status),(None,None,"insufficient"))

    def test_training_draw_preserves_old_rows_and_ignores_signal_values(self):
        rows = [dict(case="old" if i < 2 else "new", step=i, ordinal=0, truth=-60-i)
                for i in range(8)]
        rows[2]["truth"] = None
        specs = {"old": {"reused": True}, "new": {}}
        eligible_indexes = list(range(7))
        chosen = select_training_rows(rows, eligible_indexes, specs, 4)
        self.assertEqual(len(chosen), 4)
        self.assertTrue({0, 1}.issubset(chosen))
        self.assertFalse({2, 7}.intersection(chosen))
        for row in rows:
            if row["truth"] is not None:
                row["truth"] = -110
        self.assertEqual(chosen, select_training_rows(rows, eligible_indexes, specs, 4))
        with self.assertRaises(ValueError):
            select_training_rows(rows, eligible_indexes, specs, 7)

    def test_oracle_ap_reset_axes(self):
        start = np.array([10.,2.,20.])
        np.testing.assert_allclose(local_ap_position(start,[0,0,0,1],[7.,3.,16.]), [4,3])
        half = np.sqrt(.5)
        np.testing.assert_allclose(local_ap_position(start,[0,half,0,half],[6.,3.,23.]), [4,3])

    def test_observed_link_unknown_outside_and_obstacle_runs(self):
        view = dict(self.view, step_m=.2)
        link = observed_link(np.array([0.,.2]),np.array([.8,.2]),view)
        self.assertAlmostEqual(link[0],np.log(2),places=5)
        self.assertEqual(link[1],0.)
        self.assertGreater(link[2],0.)
        packets = [[0,[0.,0.],0.,True],[3,[1.,0.],np.pi,True]]
        self.assertEqual(csi_alignment(packets,[1.,0.],[2.,0.],0),[1.,1.])
        self.assertAlmostEqual(csi_alignment(packets,[1.,0.],[2.,0.],3)[0],-1.)

    def test_denominators(self):
        rows = [dict(truth=t,cnn=p,reason="ok" if t is not None else "off_mesh",status="rough")
                for t,p in [(-80,-75),(-80,None),(-75,-78),(None,-50)]]
        result = metrics(rows,"cnn")
        self.assertEqual([result[k] for k in ("scoreable","emitted","hit3","hit5","weak",
                                               "false_safe","false_weak","weak_abstain")],[3,2,1,2,2,1,1,1])

class DistancePriorTest(unittest.TestCase):
    def test_train_curve_and_reference_use_same_distance_units(self):
        import torch
        from pilot_robot_distance_prior import DistancePredictor, fit_curve
        distances = np.array([.4,1.,2.,5.,10.])
        labels = -44. - 23. * np.log10(np.maximum(1.,distances))
        intercept,slope = fit_curve(distances,labels)
        aux = torch.zeros(len(labels),7)
        aux[:,6] = torch.tensor(distances/6.4)
        model = DistancePredictor(intercept,slope)
        np.testing.assert_allclose(model.reference_rssi(aux).numpy(),labels,atol=1e-5)
