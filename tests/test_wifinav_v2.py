import sys
from pathlib import Path
import unittest

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from wifinav_v2_train import split, sample
from wifinav_v2_routes import profile, solve
from audit_wifinav_v2 import risk_lengths


class Pilot(unittest.TestCase):
    def test_isolation(self):
        prior = {str(i): "calibration" if i<3 else "dev" for i in range(20)}
        scenes = list(map(str,range(145)))
        p = split(scenes,prior)
        self.assertEqual(p,split(reversed(scenes),prior))
        self.assertFalse(set(p["held"]) & prior.keys())
        self.assertTrue(set(p["pilot"])<=set(p["train"]))
        self.assertEqual(len(set(p["train"]+p["held"]+p["calibration"])),145)

    def test_sample(self):
        rows = [dict(object_category=k) for k in "aabbcc"]
        order = list(sample(rows,"test"))
        self.assertEqual(len(set(order)),6)
        self.assertEqual(len({rows[i]["object_category"] for i in order[:3]}),3)

    def test_thresholds_and_no_path(self):
        class Fixture:
            def values(self,xyz):
                return np.array([-67.,-75.,-76.,np.nan,-82.])[:len(xyz)], np.zeros(len(xyz))
        points = np.array([[0.,0.,0.],[5.,0.,0.]])
        data=profile(Fixture(),points,1.)
        self.assertEqual((data["weak"],data["severe"],data["no_path"]),(4.,3.,1.))
        self.assertEqual(data["longest"],3.)
        self.assertEqual(risk_lengths(points,data),1.)
        self.assertIsNone(data["samples"][3])

    def test_cost_order(self):
        edges = [(0,1),(1,2),(0,2)]
        path,cost = solve(3,edges,[(0,1,10),(0,1,10),(1,1,1)],0,2,check=False)
        self.assertEqual(path,[0,1,2])
        self.assertEqual(tuple(cost),(0,2,20))


if __name__ == "__main__":
    unittest.main()
