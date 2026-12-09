import base64
from pathlib import Path
import sys
import unittest

import numpy as np
import torch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from pilot_robot_frontier_train import observed_link
from pilot_robot_frontier_transformer import PacketPredictor, Snapshot, packet_prefix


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
