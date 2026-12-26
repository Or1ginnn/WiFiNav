from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from wifinav_physical_graph import load_floor, ordered


class GraphInputTest(unittest.TestCase):
    def test_orders_without_moving_rows(self):
        before = np.array([[5, 2], [1, 0], [2, 3]])
        after = ordered(before,6)
        np.testing.assert_array_equal(after,[[2, 5], [0, 1], [2, 3]])
        self.assertEqual(after.dtype,np.int32)
        self.assertTrue(after.flags.c_contiguous)
        self.assertEqual(before[0,0],5)

    def test_invalid_edge(self):
        for e in ([[0,0]], [[-1,0]], [[0,3]], [[0.,1.]], [[1,2,0]]):
            with self.assertRaises(ValueError):
                ordered(np.asarray(e),3)

    def test_private_overlay(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = np.eye(3)
            e = ordered(np.array([[1,0],[1,2]]),3)
            with (root/'room.L1.npz').open('wb') as f:
                np.savez(f,p=p,edges=e,p_4=np.ones((2,3)),edges_4=[[1,3],[2,4]],base_4=[3,1,2,4],
                         p_17=np.zeros((3,3)),edges_17=[[3,4],[4,5]],base_17=[3,4,5],
                         grid_sha='unused')
            points, edges, tasks = load_floor(root,'room.L1')
            np.testing.assert_array_equal(points,p)
            np.testing.assert_array_equal(edges,e)
            self.assertEqual(set(tasks),{'4','17'})
            self.assertEqual(tasks['4'][0].shape,(2,3))
            self.assertEqual(tasks['17'][0].shape,(3,3))
            for added, links, ref in tasks.values():
                self.assertEqual(ref[0],len(points))
                self.assertEqual(ref[-1],len(points)+len(added)-1)
                all_edges = {tuple(edge) for edge in np.vstack([edges,links])}
                for a,b in zip(ref,ref[1:]):
                    self.assertIn(tuple(sorted((a,b))),all_edges)


if __name__ == '__main__':
    unittest.main()
