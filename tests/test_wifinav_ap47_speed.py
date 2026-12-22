"""Exercise scheduling without Sionna or a live production directory."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np

import wifinav_ap47_speed as speed
import wifinav_grid2 as grid
import wifinav_radio_fast as radio
import wifinav_ray_convergence as cv
from wifinav_ray_refine import EXTRA


class TestSpeed(unittest.TestCase):
    def test_full_capacity_default_and_cleanup(self):
        import sys
        import wifinav_batch2 as batches

        class Generator:
            def __call__(self, **kw):
                sizes.append(kw['max_num_paths_per_src'])
                return SimpleNamespace(paths_counter=[65536])

        sb = SimpleNamespace(SBDeterministicCandidateGenerator=Generator,
                             SBCandidateGenerator=SimpleNamespace(MIN_SPEC_COUNT_SIZE=16_000_000))
        modules = {'sionna.rt.path_solvers': SimpleNamespace(sb_deterministic=sb)}
        previous, generate = batches.tuned, Generator.__call__
        with patch.dict(sys.modules, modules), patch.object(speed, 'variant'):
            sizes = []
            with speed.optimize('pooled', Counter()):
                self.assertIs(batches.tuned, speed.bounded)
                Generator()(samples_per_src=1000000, max_num_paths_per_src=1200000)
            self.assertEqual(sizes, [1200000])
            sizes = []
            with speed.optimize('pooled', Counter(), small=True):
                Generator()(samples_per_src=1000000, max_num_paths_per_src=1200000)
            self.assertEqual(sizes, [65536, 1200000])
        self.assertIs(batches.tuned, previous)
        self.assertIs(Generator.__call__, generate)

    def test_select(self):
        rows = [dict(floor=k, key=k, sha=str(i), hard=i) for k, i in zip('aabc', [31, 24, 0, 70])]
        selected = speed.select(rows[::-1], (25, 0, 70, 31))
        self.assertEqual(selected, speed.select(rows, (25, 0, 70, 31)))
        self.assertEqual([r['hard'] for r in selected], [24, 0, 70])

    def test_lanes(self):
        specs = [s for group in cv.GROUPS+EXTRA for s in group]
        specs.extend((i*1000, 20, 2) for half in cv.EXTRA for i in half)
        for spec in specs:
            r, d, n = speed.bounded(spec, 'pair')
            self.assertEqual((r, d), spec[:2])
            self.assertTrue(spec[2] <= n <= 16 and r*d*n <= 240_000_000)
        self.assertEqual(speed.bounded((0, 32, 16), 'pair'), (0, 32, 16))

    def test_full_scratch_replays(self):
        for size, rays, expected in [(1, 200000, [1200000]), (100, 1000000, [65536]),
                                     (65536, 1000000, [65536, 1200000]),
                                     (65537, 1000000, [65536, 1200000])]:
            log = []

            def solve(_, **kw):
                log.append(kw['max_num_paths_per_src'])
                return SimpleNamespace(paths_counter=[min(size, log[-1])])

            counts = Counter()
            result = speed.scratch(solve, counts)(None, samples_per_src=rays, max_num_paths_per_src=1200000)
            self.assertEqual(log, expected)
            self.assertEqual(counts['fallback'], len(expected)-1)
            self.assertEqual(result.paths_counter, [size])

    def test_pooled_matches_original(self):
        # Force retries on both sides of each 32-point boundary. Check every
        # receiver sees the exact same ordered sequence of fans and results.
        def collect(w, g, fid, points, spec, log):
            log.append(spec)
            rows = []
            for j in points[:, 0]:
                history.setdefault(int(j), []).append(spec)
                rows.append([(j, spec, 0, 0, 0, 0, bool(spec[0]))])
            return rows

        def evaluate(straight, a, b):
            i = straight[0][0]
            self.assertEqual(len(a), len(b))
            self.assertTrue(all(row[0][0] == i for row in a+b))
            unstable = i % 9 == 0 and len(a) == 9
            return [-70, -74 if unstable else -70, -70+i/1000], [1, 1, len(a)]

        for n in (0, 1, 31, 32, 33, 68):
            xyz = np.arange(75*3).reshape(75, 3)
            first = np.array([[np.nan, 0.]]*n+[[-64., 1.]]*(len(xyz)-n))
            with patch.object(radio, 'primary', return_value=first), \
                    patch.object(cv, 'collect', collect), patch.object(cv, 'evaluate', evaluate):
                history = {}
                old, a = grid.compute(None, None, None, xyz)
                expected, history = history, {}
                new, b = speed.pooled(None, None, None, xyz)
            self.assertEqual(history, expected)
            self.assertEqual(grid.validate(old, 75), grid.validate(new, 75))
            self.assertFalse(speed.compare(old, new)['diff'])
            if n > 32:
                self.assertLess(b['repair_calls'], a['repair_calls'])

    def test_comparison_detects_drift(self):
        a = {'clean': np.array([-75., -67.]), 'retry': np.array([False])}
        b = {'clean': a['clean']-.001, 'retry': np.array([True])}
        diff = speed.compare(a, b)
        self.assertEqual(diff['diff'], {'clean': 2, 'retry': 1})
        self.assertEqual(diff['flips'], {'-75': 1, '-67': 1})


if __name__ == '__main__':
    unittest.main()
