"""Frozen train assignment and gain contract, without requiring Mitsuba or HM3D."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import wifinav_supp_rssi as radio


class TestSupplement(unittest.TestCase):
    def setUp(self):
        hist = {(9,): 128, (15,): 5, (21,): 11, (9, 9): 182, (9, 15): 190,
                (9, 21): 134, (15, 15): 110, (15, 21): 164, (21, 21): 20}
        self.ref = [dict(powers=k[::-1]) for k, n in hist.items() for _ in range(n)]
        self.target = radio.quotas(self.ref)
        self.tasks = [dict(task=f'{key}:{i}', floor=key) for key, n in zip(
            ('a.L1', 'a.L2', 'b.L1', 'b.L2', 'b.L3'), (16, 12, 5, 9, 14)) for i in range(n)]

    def test_power_rounding(self):
        self.assertEqual(list(self.target.values()), [7, 1, 1, 11, 11, 8, 6, 10, 1])
        self.assertEqual(Counter(p for k, n in self.target.items() for _ in range(n) for p in k),
                         {9: 48, 15: 34, 21: 21})
        with self.assertRaises(ValueError):
            radio.quotas(self.ref[:-1])

    def test_independent_of_outcomes_and_input_order(self):
        result = radio.groups(self.tasks, self.target)
        changed = [dict(t, native=[i], category='other', weak_m=i, reward=-i)
                   for i, t in enumerate(reversed(self.tasks))]
        self.assertEqual(result, radio.groups(changed, self.target))
        self.assertEqual({x for groups in result.values() for rows, _ in groups for x in rows},
                         {t['task'] for t in self.tasks})
        self.assertEqual(Counter(k for groups in result.values() for rows, k in groups for _ in rows),
                         self.target)
        self.assertEqual({k: len(groups[-1][0]) for k, groups in result.items()},
                         {'a.L1': 3, 'a.L2': 2, 'b.L1': 1, 'b.L2': 1, 'b.L3': 2})
        for key, groups in result.items():
            self.assertEqual(sorted(len(k) for _, k in groups), [1, 2, 2])
            by_task, sites = radio.layouts(key, groups, list('abcdef'))
            self.assertEqual(sites, list('abcde'))
            self.assertEqual(len({x['assigned'] for x in by_task.values()}), 3)
            for x in by_task.values():
                self.assertEqual([sites[i] for i in x['slots']], x['sites'])
                self.assertEqual(x['assigned'], '+'.join(
                    f'{s}@{p}' for s, p in zip(x['sites'], x['powers'])))
            with self.assertRaises(ValueError):
                radio.layouts(key, groups, list('abcd'))

    def test_duplicate_and_wrong_floor(self):
        for bad in (self.tasks[1], dict(self.tasks[0], floor='b.L2')):
            with self.assertRaises(ValueError):
                radio.groups([bad, *self.tasks[1:]], self.target)

    def test_candidate_cap_and_coordinates(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'geo').mkdir()
            grid = root/'floor.npy'
            np.save(grid, np.array([[0, 0, 0], [.02, 0, 0]]))
            sites = {str(i): [i, 0, 0] for i in range(80)}
            record = dict(grid=str(grid), sha=radio.sha(grid), anchor='1', sites=sites, n=2)
            valid = np.array([False, True])
            data = dict(xyz=np.load(grid)+[0, .6, 0], valid=valid, sites=list(sites),
                        tx=np.array(list(sites.values()))+[0, 1.6, 0], anchor='1')
            with patch.object(radio, 'valid_cells', return_value=valid):
                np.savez(root/'geo/floor.npz', **data)
                chosen, _, n = radio.geometry(root, 'floor', record, list(sites))
                self.assertEqual((chosen[:2], len(chosen), n), (['1', '79'], 48, 1))
                for bad in (dict(valid=~valid), dict(tx=data['tx']+[0, 1.6, 0]),
                            dict(anchor='79'), dict(xyz=data['xyz']+[0, .6, 0])):
                    np.savez(root/'geo/floor.npz', **dict(data, **bad))
                    with self.assertRaises(ValueError):
                        radio.geometry(root, 'floor', record, list(sites))

    def test_per_site_gains_and_independent_probe_replay(self):
        # No obstructions. Every gain must be its 3D free-space value.
        tx = np.array([[0., 0., 1.6], [1., 0., 1.6]])
        rx = np.array([[0., 0., .6], [.02, 0., .6], [.04, 0., .6]])

        def clear(scene, labels, transmitter, receivers, wave, offsets):
            self.assertEqual(len(receivers), len(offsets))
            return np.zeros((len(receivers), 3), dtype=np.uint8)

        with patch.object(radio, 'context', return_value=(None, None, tx, rx)), \
                patch.object(radio.sweep, 'counts', side_effect=clear), \
                patch('wifinav_screen_probes.counts', side_effect=clear):
            rows = np.array([radio.block((None, 'a.L1', '', i, 0, len(rx)))[3] for i in range(2)])
            expected = 20*np.log10((299792458./radio.HZ) /
                                   (4*np.pi*np.linalg.norm(tx[:, None]-rx, axis=-1)))
            np.testing.assert_allclose(rows, expected, atol=1.e-10)
            count, error = radio.replay(None, 'a.L1', '', rows)
            self.assertEqual(count, 6)
            self.assertLess(error, 1.e-10)
            with self.assertRaises(AssertionError):
                radio.replay(None, 'a.L1', '', rows[::-1])


if __name__ == '__main__':
    unittest.main()
