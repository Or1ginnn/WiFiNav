"""The additional 56 may not leak back into our supervised set."""
import json
from pathlib import Path
import tempfile
import unittest

from wifinav_supp_select import PAIRS, balanced_match, match, publish, verify_parts
from wifinav_supp_merge import audit_training, final_checks, pin


def item(s, i, cat, length):
    return dict(scene=s, row=i, task=f'{s}.L1:{i}', category=cat, geodesic_m=length)


class SelectionTest(unittest.TestCase):
    def test_no_tvs_in_second_scene(self):
        (a, first), (b, second) = PAIRS.items()
        missing = [item(a, 1, 'tv', 3.), item(a, 2, 'bed', 4.),
                   item(b, 3, 'tv', 5.), item(b, 4, 'bed', 6.)]
        candidates = {first: [item(first, i, 'tv', i) for i in [9, 3, 5]],
                      second: [item(second, i, 'bed', i) for i in [2, 6, 4]]}
        picked = balanced_match(missing, candidates, 2)
        self.assertEqual({i['row'] for i in picked}, {3, 5, 6, 4})
        self.assertEqual({i['task'] for i in missing}, {i['replaces'] for i in picked})
        with self.assertRaises(ValueError):
            balanced_match(missing, candidates, 1)

    def test_cannot_replace_missing_category(self):
        with self.assertRaises(ValueError):
            match([item('a', 1, 'tv', 3.)], [item('b', 1, 'bed', 3.)])

    def test_concurrent_holdout(self):
        u, v, w = item('a', 1, 'tv', 3.), item('a', 2, 'bed', 4.), item('b', 2, 'bed', 5.)
        verify_parts([u, v], [w])
        for groups in [([u], [v]), ([u, u], [w])]:
            with self.assertRaises(ValueError):
                verify_parts(*groups)
        audit_training([u], [w], [w])
        for group in ([u], [v], [dict(w, row=99)], []):
            with self.assertRaises(ValueError):
                audit_training([u], [w], group)

    def test_snapshot_readonly(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'selection.json'
            publish(path, 'one')
            publish(path, 'one')
            with self.assertRaises(ValueError):
                publish(path, 'two')
            self.assertEqual(path.read_text(), 'one')

    def test_final_requires_both_replay_and_file_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            t = dict(task='b.L1:1', file='inputs/b.L1_1.npz', sha256='s')
            counts = dict(links=3, usable=2, geometry_excluded=1, unresolved=0)
            row = dict(task=t['task'], source='s', counts=counts)
            for name in ['taps', 'packets']:
                (root/name).mkdir()
                path = root/name/'b.L1_1.npz'
                path.write_bytes(b'fixture')
                row[name] = pin(path)
            (root/'checks').mkdir()
            (root/'checks/b.L1_1.json').write_text(json.dumps(row))
            a = dict(complete=True, errors=[], pending=0, tasks=1, verified=1,
                     manifest_sha='m', support_sha='g', counts=counts)
            final = root/'final.json'
            args = (root, {t['task']: t}, 'm', 'g', 2, 1)
            for data in [dict(a, complete=False), dict(a, verified=0), dict(a, support_sha='bad')]:
                final.write_text(json.dumps(dict(rows=[row], summary=data, remaining=[])))
                with self.assertRaises(ValueError):
                    final_checks(*args)
            final.write_text(json.dumps(dict(rows=[row], summary=a, remaining=[])))
            self.assertEqual(final_checks(*args), counts)
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                final_checks(*args)
