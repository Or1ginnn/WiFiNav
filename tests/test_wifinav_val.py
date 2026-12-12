import sys
from collections import Counter
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import numpy as np
from wifinav_v2_routes import native_chain
from wifinav_v2_val import assign
from wifinav_v2_train import inputs
from review_wifinav_v2_val import archived_profile


class Validation(unittest.TestCase):
    def test_allocation_is_by_floor(self):
        counts = {str(i):[10,13,17][i%3] for i in range(75)}
        result = assign(counts)
        self.assertEqual(result,assign(dict(reversed(list(counts.items())))))
        self.assertEqual(Counter(result.values()),{"center":22,"middle":30,"edge":23})
        self.assertEqual([sum(counts[k] for k in counts if result[k]==group)
                          for group in ("center","middle","edge")],[300,400,300])
        with self.assertRaises(ValueError):
            assign(dict(counts,extra=1))

    def test_densification_does_not_override_habitat(self):
        native=np.array([[0.,0.,0.],[1.,0.,0.],[1.6,0.,0.]])
        def check(pts):
            if any(0<x[0]<1 for x in pts):
                raise ValueError("invalid subdivision")
        pts,kept=native_chain(native,check)
        self.assertEqual(kept,[0])
        np.testing.assert_allclose(np.array(pts)[:2],native[:2])
        with self.assertRaises(ValueError):
            native_chain(native,lambda points: check([[.1,0,0]]))

    def test_source_split(self):
        for split in ("val","train"):
            _,path,_=inputs(f"hm3d_v0.2/{split}/00800-abc/abc.basis.glb")
            self.assertEqual(path.parts[-3:],(split,"content","abc.json.gz"))
        with self.assertRaises(ValueError):
            inputs("hm3d_v0.2/test/x/x.basis.glb")

    def test_legacy_chart_does_not_rescore_rounded_labels(self):
        p=dict(samples_dbm=[-76,-74,-70],length_m=1.0,weak_length_m=1,
               outage_length_m=.5,longest_outage_m=.5,missing_points=0)
        result=archived_profile(p,[[0,0,0],[1,0,0]],[2])
        self.assertEqual(result["samples"],[-75.,-72.])
        self.assertEqual(result["longest"],.5)
