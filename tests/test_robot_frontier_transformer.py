import base64
from pathlib import Path
import sys
import unittest

import numpy as np
import torch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from pilot_robot_frontier_train import observed_link
from pilot_robot_frontier_transformer import PacketPredictor, Snapshot, packet_prefix
from audit_robot_frontier_transformer_csi import matched_false_alarms


class PacketTest(unittest.TestCase):
    def setUp(self):
        self.view = dict(shape=[3,3],state_b64=base64.b64encode(bytes([1,2,0]*3)).decode(),
                         step_m=.2, first_center_xz=[0,0],column_step_xz=[.2,0],row_step_xz=[0,.2])
        self.snap = Snapshot(self.view)

    def test_path_uses_same_unknown_and_obstacle_encoding(self):
        starts = np.array([[0,0],[.2,-.1],[0,-.4]])
        end = np.array([0,-.4])
        np.testing.assert_allclose(self.snap.paths(starts,end),
                                   [observed_link(start,end,self.view) for start in starts],atol=1e-7)

    def test_only_prefix_observed_and_missing_packets_are_distinct(self):
        history = [(0,[0.,0.],None),(3,[0.,.2],-75.),(6,[0.,.4],-55.)]
        ap = np.array([0.,-.2])
        self.assertIsNone(packet_prefix(history,2,ap,self.snap))
        a = packet_prefix(history,3,ap,self.snap)
        b = packet_prefix(history[:2],3,ap,self.snap)
        for x,y in zip(a,b):
            np.testing.assert_equal(x,y)
        self.assertEqual(a[2],-75.)
        np.testing.assert_equal(a[1][:,1],[0,1])


    def test_csi_prefix_cannot_access_future_or_unavailable_packets(self):
        history = [(0,[0.,0.],-65.),(3,[.4,0.],None),(6,[.8,0.],-55.)]
        ap = np.array([2.,0.])
        full_csi = {0:0.,3:None,6:np.pi}
        _,context,_ = packet_prefix(history,3,ap,self.snap,full_csi)
        _,limited,_ = packet_prefix(history,3,ap,self.snap,{0:0.,3:None})
        np.testing.assert_equal(context, limited)
        np.testing.assert_equal(context[1,8:], np.zeros(7))
        _,later,_ = packet_prefix(history,6,ap,self.snap,full_csi)
        np.testing.assert_allclose(later[-1,-2:],[1.,-1.])

    def test_matched_false_alarms_excludes_ties_and_preserves_abstention(self):
        rows = [
            dict(truth=-84, rssi=-77, rssi_csi=-90),
            dict(truth=-82, rssi=None, rssi_csi=None),
            dict(truth=-56, rssi=-77, rssi_csi=-71),
            dict(truth=-50, rssi=-77, rssi_csi=-62),
        ]
        comparison = matched_false_alarms(rows, .5)
        self.assertEqual(comparison["budget"],1)
        self.assertEqual(comparison["weak_abstain"],1)
        self.assertEqual(comparison["results"]["rssi"]["false_weak"],0)
        self.assertEqual(comparison["results"]["rssi"]["false_safe"],1)
        self.assertEqual(comparison["results"]["rssi_csi"]["false_weak"],1)
        self.assertEqual(comparison["results"]["rssi_csi"]["false_safe"],0)

    def test_padding_and_reordering_do_not_change_prediction(self):
        torch.manual_seed(31)
        q, tok = torch.randn(2,8),torch.randn(2,7,13)
        present = torch.arange(7)[None] < torch.tensor([[2],[5]])
        for attention in [True,False]:
            net = PacketPredictor(8,13,attention).eval()
            with torch.no_grad():
                ref = net(q,tok,present,torch.ones(2))
                tok_pad = torch.where(present[:,:,None],tok,torch.full_like(tok,997.))
                out = net(q,tok_pad.flip(1),present.flip(1),torch.ones(2))
            torch.testing.assert_close(out,ref)


if __name__=="__main__":
    unittest.main()
