import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from compare_wifinav_v2_repair import transitions
from wifinav_v2_rebuild import solve


class Repair(TestCase):
    def test_solved_is_not_reception(self):
        old = np.array([np.nan]*4+[-65.,-90.])
        new = np.array([-100.,-84.,-75.,-67.,np.nan,-90.])
        counts = transitions(old,new)
        self.assertEqual([counts[k] for k in ("found","found_received","found_ok75","found_ok67","lost")],
                         [4,3,2,1,1])
        self.assertEqual(counts["cross75"],3)

    def test_retry_full_buffer_preserves_original_noise_offsets(self):
        calls = []
        def fake(world,structure,g,row,xyz,offsets,**opts):
            calls.append((row["case"],opts["skip_receivers"],len(xyz)))
            full = len(xyz)>8
            opts["candidate_counts"].append(opts["path_limit"] if full else 123)
            self.assertEqual(opts["max_interactions"],6)
            return None,[None]*len(xyz),[dict(clean_dbm=None if full else p[0]) for p in xyz]
        xyz = np.arange(48).reshape(-1,3)
        history = []
        with patch.dict(sys.modules,audit_objectnav_ap_receiver=SimpleNamespace(simulate=fake,WAVELENGTH=.05)):
            rows = solve(None,None,{"source_ref":"scene"},"L1",xyz,144,6,history)
        self.assertEqual([r[0] for r in rows],xyz[:,0].tolist())
        self.assertEqual(calls,[("train-v2/scene/L1/128",skip,n) for skip,n in ((16,16),(16,8),(24,8))])
        self.assertEqual(history,[[144,16,400000],[144,8,123],[152,8,123]])

    def test_never_publish_truncated_singleton(self):
        def full(*args,**opts):
            opts["candidate_counts"].append(opts["path_limit"])
            return None,[],[]
        with patch.dict(sys.modules,audit_objectnav_ap_receiver=SimpleNamespace(simulate=full,WAVELENGTH=.05)), self.assertRaises(RuntimeError):
            solve(None,None,{"source_ref":"x"},"L1",np.zeros((1,3)),0,3,[])
