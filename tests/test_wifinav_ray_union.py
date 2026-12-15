import unittest
import numpy as np
from wifinav_ray_union import distinct, stats


class RayTests(unittest.TestCase):
    def test_order_dupes_and_direct(self):
        def ray(x, delay=1, spec=True):
            return ((1 if spec else 2,), ((x,0,0),), delay, 1j, 0., 0., spec)
        data = [ray(0),ray(0.005,2),ray(.03),ray(0,1,False),ray(1,2,False)]
        self.assertEqual(distinct(data), distinct(data[::-1]+data))
        self.assertEqual(len(distinct(data)),3)
        self.assertNotIn(ray(.005,2),distinct(data))

    def test_missing_does_not_count_as_agreement(self):
        a = np.full((3,13),np.nan)
        a[0,[2,5]] = [-75,-76]
        self.assertEqual(stats(a)["single"]["pairs"],1)
        self.assertEqual(stats(a)["single"]["flips"],1)
        self.assertEqual(stats(a)["anchored"]["pairs"],0)

    def test_pooled_conflict_and_no_echo(self):
        from wifinav_ray_convergence import summarize
        result = summarize(np.array([[-74,-75,-76],[-90,-90,-90],[-80,-81,-82]]),
                           np.array([[1,1,2],[0,0,0],[1,2,3]]))
        self.assertEqual(result['flips'],1)
        self.assertEqual(result['through_only'],1)
        self.assertEqual(result['supported'],1)
