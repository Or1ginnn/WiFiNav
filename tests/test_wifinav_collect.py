import math
import unittest
from wifinav_collect import classify, nearest, schedule, train_spawn


class CollectTests(unittest.TestCase):
    def test_train_spawn_matches_v2_scorer(self):
        scene = dict(config=dict(scope="v2_train10000"), split="train", navmesh="frozen")
        self.assertEqual(train_spawn(scene)["config"]["start_snap_max_xz_m"], .05)
        self.assertNotIn("start_snap_max_xz_m", scene["config"])
        for bad in (dict(scene, split="val"), dict(scene, config=dict(scope="v2_train500")),
                    dict(scene, config=dict(scene["config"], start_snap_max_xz_m=.002))):
            with self.assertRaises(ValueError):
                train_spawn(bad)

    def test_schedule(self):
        rows = [dict(scene=s, row=i, partition="train") for s in "abc" for i in range(3)]
        ordered = schedule(rows, {"b"})
        self.assertEqual(ordered, schedule(reversed(rows), {"b"}))
        self.assertEqual(len(ordered), 6)
        self.assertEqual({v["scene"] for v in ordered[:2]}, {"a","c"})
        with self.assertRaises(ValueError):
            schedule(rows + rows, {})
        with self.assertRaises(ValueError):
            schedule([dict(rows[0],partition="held")], {})

    def test_labels(self):
        self.assertEqual(classify(19, True, True), "warmup")
        self.assertEqual(classify(20, True, True), "usable")
        self.assertEqual(classify(30, False, True), "off_mesh")
        self.assertEqual(classify(30, True, False), "unknown")

    def test_history(self):
        poses = [(0,0,1),(1,0,2),(1,0,3),(1,0,4)]
        readings = [math.nan,-80,math.nan,-40]
        self.assertIsNone(nearest(poses,readings,0,(1,0)))
        self.assertEqual(nearest(poses,readings,2,(1,0)),-80)
        self.assertEqual(nearest(poses,readings,3,(1,0)),-40)


class NativeMapTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from types import SimpleNamespace
        grid = np.zeros((10,10),dtype=bool)
        self.mapper = SimpleNamespace(_map=grid,explored_area=grid.copy(),pixels_per_meter=10.,
            _xy_to_px=lambda xy: np.rint(xy[:,::-1]*[ -10,10]+5).astype(int),
            _px_to_xy=lambda px: (px[:,::-1]-5)*[.1,-.1],
            frontiers=np.array([[.2,.3],[-.1,-.2]]))
        self.cache = dict(robot_xy=[.1,0.],robot_heading=.4,frontier_sensor=self.mapper.frontiers)
        self.mapper._map[5,4] = True
        self.mapper.explored_area[6,5] = True

    def test_native_pose_stays_on_blocked_steps(self):
        from objectnav_vlfm_baseline import native_sample
        a,b = [native_sample(i,self.cache,self.mapper) for i in (0,1)]
        self.assertEqual(a[1],b[1])
        self.assertEqual(a[1],[.1,0.,.4])
        self.assertIsNone(b[2])

    def test_native_crop_preserves_axes_and_frontier_order(self):
        import base64
        import numpy as np
        from objectnav_vlfm_baseline import native_sample
        _,_,v = native_sample(3,self.cache,self.mapper)
        self.assertEqual(v["frontier_xy"],self.mapper.frontiers.tolist())
        state = np.frombuffer(base64.b64decode(v["state_b64"]),np.uint8).reshape(v["shape"])
        self.assertEqual(state[1,2],2)
        self.assertEqual(state[2,3],1)
        self.assertEqual(state[0,0],0)
        np.testing.assert_allclose(v["first_center_xy"],[-.1,.3])
        np.testing.assert_allclose(v["row_step_xy"],[.1,0])
        np.testing.assert_allclose(v["column_step_xy"],[0,-.1])
        self.assertEqual(self.mapper._map.sum(),1)

    def test_empty_and_mixed_map(self):
        import numpy as np
        from objectnav_vlfm_baseline import native_sample
        self.cache["frontier_sensor"] = np.array([])
        with self.assertRaises(ValueError):
            native_sample(0,self.cache,self.mapper)
        self.mapper.frontiers = np.array([])
        self.assertEqual(native_sample(0,self.cache,self.mapper)[2]["frontier_xy"],[])

    def test_old_and_native_axes_are_equivalent(self):
        import numpy as np
        from wifinav_native_inputs import map_axes
        from objectnav_vlfm_baseline import native_sample
        view = native_sample(0,self.cache,self.mapper)[2]
        legacy = {k.replace("_xy","_xz"):(-np.array(view[k])[::-1]).tolist()
                  for k in ("first_center_xy","column_step_xy","row_step_xy")}
        a,b = map_axes(view)
        x,y = map_axes(legacy)
        np.testing.assert_allclose(a,x)
        np.testing.assert_allclose(b,y)
        np.testing.assert_allclose((np.array([.1,0])-a) @ b,[3,2])

    def test_frames_hide_future_and_preserve_gaps(self):
        import gzip
        import json
        import numpy as np
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from wifinav_native_inputs import native_frames
        from objectnav_vlfm_baseline import native_sample
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with gzip.open(folder/"robot.maps.gz","wt") as f:
                for i in (0,3):
                    step,pose,view = native_sample(i,self.cache,self.mapper)
                    f.write(json.dumps([step,pose[:2],view])+"\n")
            np.savez(folder/"history.npz",pose=[pose]*4,received=[False,True,True,True],
                     rssi=[np.nan,-90,-70,-40])
            first,last = list(native_frames(folder))
            self.assertEqual(len(first[-1]),1)
            self.assertIsNone(first[-1][0][2])
            self.assertEqual(last[-1][-1][2],-40)
