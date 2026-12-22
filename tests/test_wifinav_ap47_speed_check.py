import unittest
import wifinav_ap47_speed_check as check


def sample():
    names = check.NAMES
    case = dict(order='ABC', hard=2, extra=1)
    events = [dict(plan=check.PLAN, driver=check.DRIVER, device=check.DEVICE),
              dict(case=0, **case)]
    events.extend(dict(warmup=name, name=name) for name in names.values())
    for k, seconds in zip(names, [12., 10., 8.]):
        events.append(dict(case=0, name=names[k], seconds=seconds, primary=3., repair=seconds-3.,
                           counts=dict(n=1024, hard=2, extra=1, uncertain=1),
                           archive=check.EQUAL, paths='same', rescues=0,
                           scratch={'small': 2} if k == 'C' else {},
                           stats=dict(primary_calls=64, repair_calls=5 if k == 'C' else 6)))
    for k, speed in zip('BC', [1.2, 1.5]):
        events.append(dict(pair=0, name=names[k], vs_base=check.EQUAL, paths_equal=True, speed=speed))
    return [case], events


class CheckTest(unittest.TestCase):
    def test_full_capacity_header(self):
        plan, events = sample()
        events[0].update(driver=check.UPDATED, small=False)
        with self.assertRaises(ValueError):
            check.verify(plan, events)
        events[7]['scratch'] = {}
        self.assertEqual(len(check.verify(plan, events)), 1)

    def test_group_boundary(self):
        from wifinav_ap47_calls import launches
        import numpy as np
        def width(spec, mode):
            return spec
        fans = ((0, 32, 16),)
        more = ((1000000, 12, 4),)
        retry = np.zeros(33, dtype=bool)
        retry[[30, 32]] = True
        self.assertEqual(launches(retry, False, width, fans, more), 5)
        self.assertEqual(launches(retry, True, width, fans, more), 4)
        self.assertEqual(launches(retry[:0], True, width, fans, more), 0)

    def test_triplet(self):
        result = check.aggregate(check.verify(*sample()))
        self.assertEqual(result['seconds']['AC'], 1.5)
        self.assertEqual(result['repair']['BC'], 1.4)
        self.assertEqual(result['repair_calls']['C'], 5)

    def test_reject_changes(self):
        for i, change in [(0, dict(device='x')), (5, dict(seconds=-1.)), (6, dict(paths='changed')),
                          (7, dict(archive=dict(check.EQUAL, max_db=1.))),
                          (8, dict(speed=4.)), (9, dict(paths_equal=False))]:
            plan, events = sample()
            events[i].update(change)
            with self.assertRaises(ValueError):
                check.verify(plan, events)

    def test_reject_missing(self):
        plan, events = sample()
        with self.assertRaises(ValueError):
            check.verify(plan, events[:-1])
        with self.assertRaises(ValueError):
            check.verify(plan, events + [events[-1]])
        more = plan + plan
        self.assertEqual(len(check.verify(more, events + [dict(stop='budget', next_case=1)])), 1)
        with self.assertRaises(ValueError):
            check.verify(more, events)
