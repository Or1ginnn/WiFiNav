import unittest

import numpy as np

from wifinav_csi_path_audit import C, classify, diagnose, merge, rows


def ray(kind, distance, power=1., offset=0.):
    return (np.array([np.sqrt(power), 0., distance/C, 0., 0.]),
            np.array([0., 0., 1.]), bytes(kind), np.full((len(kind), 3), offset))


class DominantPaths(unittest.TestCase):
    def test_reversed_order_and_missing_are_separate(self):
        a, b = ray([8], 2.), ray([1, 1], 3.)
        strong_a, strong_b = ray([8], 2., 5.), ray([1, 1], 3., 5.)
        answer = diagnose([[strong_a, b], [a], [a], [a], [a]],
                          [[a, strong_b], [a, strong_b], [b], [a], [b]], [120, 120, 120, 120, 90])
        self.assertEqual([answer['absent_'+str(i)] for i in range(3)], [1, 1, 1])
        self.assertEqual(answer['same_strongest'], 1)
        self.assertEqual(answer['paths_multiple_reflections'], 2)
        self.assertEqual(answer['paths_diffraction_without_reflection'], 1)

    def test_mixed_interactions_and_refracted_segments(self):
        self.assertEqual(classify(bytes([4, 1, 4, 8])), 'diffraction_with_reflection')
        self.assertEqual(classify(bytes([4, 1, 4])), 'one_reflection')
        self.assertEqual(classify(bytes([4, 4])), 'straight')
        self.assertEqual(classify(b''), 'straight')

    def test_preserve_distinct_vertices_and_modes(self):
        line, a = ray([], 1.), ray([8], 2.)
        extra = [ray([4], 1.), ray([8], 2.0002), ray([8], 2., offset=.02), ray([1], 2.)]
        result = merge([line, a], extra)
        self.assertEqual(len(result), 4)
        self.assertIs(result[2], extra[2])
        self.assertIs(result[3], extra[3])
        self.assertEqual(len(merge(result, extra)), 4)

    def test_empty_primary_and_invalid_history(self):
        meta = dict(ptr=np.array([0, 1]), offsets=np.array([0, 0, 1]),
                    types=np.array([8], np.int8), vertices=np.zeros((1, 3)))
        t = np.array([ray([8], 2.)[0]])
        self.assertEqual(list(map(len, rows(meta, t))), [0, 1])
        with self.assertRaises(ValueError):
            rows(dict(meta, ptr=np.array([0, 2])), t)
        with self.assertRaises(ValueError):
            rows(dict(meta, types=np.array([2], np.int8)), t)
