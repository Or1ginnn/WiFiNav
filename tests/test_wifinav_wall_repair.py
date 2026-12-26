"""Synthetic wall interiors, legitimate openings and non-manifold seams."""
import json
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from wifinav_wall_repair import audit


def ring(size=.02, missing=False):
    inner = np.array([[0, 0, 0], [1, 0, 0], [0, 0, 1]], np.float32) * size
    outer = 3 * inner - 2 * inner.mean(axis=0)
    faces = []
    for i in range(3):
        j = (i + 1) % 3
        faces.extend([[inner[j], inner[i], outer[i]], [inner[j], outer[i], outer[j]]])
    if not missing:
        faces.append(inner)
    rgb = np.full(len(faces), 0x113355, np.int32)
    if not missing:
        rgb[-1] = 0
    return np.array(faces), rgb, rgb != 0, rgb == 0


class WallRepairTests(unittest.TestCase):
    def assert_untouched(self, *args):
        patch, review, stats = audit(*args)
        self.assertEqual(patch.shape, (0, 3, 3))
        self.assertEqual(review.shape, (0, 3, 3))
        self.assertEqual(stats["patch_area_m2"], 0)

    def test_relabel_only_black_enclosed_patch(self):
        args = ring()
        original = [a.copy() for a in args]
        patch, review, stats = audit(*args)
        np.testing.assert_array_equal(patch, args[0][-1:])
        self.assertEqual(patch.dtype, np.float32)
        self.assertEqual(len(review), 0)
        self.assertEqual(stats["relabel_faces"], 1)
        self.assertEqual(stats["filled_triangles"], 0)
        self.assertAlmostEqual(stats["patch_area_m2"], .0002)
        json.dumps(stats, allow_nan=False)
        for a, b in zip(args, original):
            np.testing.assert_array_equal(a, b)

    def test_missing_triangle_only_inner_contour(self):
        patch, review, stats = audit(*ring(missing=True))
        self.assertEqual((len(patch), len(review)), (1, 0))
        self.assertEqual(stats["filled_triangles"], 1)
        self.assertEqual(stats["relabel_faces"], 0)
        self.assertAlmostEqual(stats["patch_area_m2"], .0002)
        self.assertLess(np.cross(patch[0, 1]-patch[0, 0], patch[0, 2]-patch[0, 0])[1], 0)

    def test_large_or_coloured_islands_are_review_only(self):
        for missing in (True, False):
            patch, review, stats = audit(*ring(.25, missing))
            self.assertEqual((len(patch), len(review)), (0, 1))
            self.assertAlmostEqual(stats["uncertain_area_m2"], .03125)
        args = ring()
        args[1][-1] = 789
        patch, review, _ = audit(*args)
        self.assertEqual((len(patch), len(review)), (0, 1))

    def test_door_window_or_two_instances_on_rim(self):
        for missing in (True, False):
            args = ring(missing=missing)
            args[1][0] = 56
            self.assert_untouched(*args)
            args[1][0] = args[1][1]
            args[2][0] = False
            self.assert_untouched(*args)
        args = ring()
        args[3][-1] = False  # labelled opening at the centre
        self.assert_untouched(*args)

    def test_floor_bent_surface_reversed_face_and_nonmanifold(self):
        for missing in (True, False):
            args = ring(missing=missing)
            self.assert_untouched(args[0][:, :, [0, 2, 1]], *args[1:])
            self.assert_untouched(*(np.concatenate((a, a[:1])) for a in args))
            args[0][0] = args[0][0, ::-1]
            self.assert_untouched(*args)
            args = ring(missing=missing)
            args[0][0, 2, 1] = .3
            self.assert_untouched(*args)

    def test_no_filling_slivers_or_open_contours(self):
        args = ring(missing=True)
        args[0][:, :, 2] *= .01
        self.assert_untouched(*args)
        for missing in (True, False):
            self.assert_untouched(*(a[1:] for a in ring(missing=missing)))

    def test_bad_inputs(self):
        tri, rgb, wall, unknown = ring()
        with self.assertRaises(ValueError):
            audit(tri, rgb[:-1], wall, unknown)
        with self.assertRaises(ValueError):
            audit(tri, rgb, wall, wall)
        tri[0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            audit(tri, rgb, wall, unknown)


if __name__ == "__main__":
    unittest.main()
