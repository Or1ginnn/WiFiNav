"""Checks for independent denominators and the AP47 material-improvement rule."""
from collections import Counter
import unittest
from wifinav_physical_summary import policy, validate


def metric(weak, peak):
    return dict(length=5., exposed=weak, peak=peak, cost=5.+weak, hops=0,
                mean_dbm=-71., masked=0.)


class TestReport(unittest.TestCase):
    def test_save_and_rescue_do_not_overlap(self):
        a = dict(state='change',base=metric(2.,2.),alt=metric(1.5,1.5),gap=.2,masked=False,strict=True)
        count,_ = validate(a)
        self.assertEqual((count['strict'],count['saved'],count['rescued']),(1,1,0))
        a.update(base=metric(2.2,2.2),alt=metric(2.,2.))
        count,_ = validate(a)
        self.assertEqual((count['strict'],count['saved'],count['rescued']),(1,0,1))
        a.update(gap=.199,strict=False)
        self.assertEqual(validate(a)[0]['strict'],0)

    def test_mask_is_a_flag_not_a_new_denominator(self):
        a = dict(state='change',base=metric(2.,2.),alt=metric(1.5,1.5),gap=.2,masked=True,strict=False)
        a['base']['masked'] = .001
        count,_ = validate(a)
        self.assertEqual((count['n'],count['strict'],count['raw_strict'],count['masked']),(1,0,1,1))
        a['strict'] = True
        with self.assertRaises(ValueError):
            validate(a)

    def test_layout_oracle_never_double_counts(self):
        cases = {'F:0':[1,0], 'F:1':[0,1], 'G:0':[0,1], 'G:1':[1,1]}
        by_task = {k:{j:Counter(strict=v) for j,v in enumerate(vs)} for k,vs in cases.items()}
        totals = {j:sum((r[j] for r in by_task.values()),Counter()) for j in (0,1)}
        outcome = policy(by_task,totals,[0,1])
        self.assertEqual((outcome['shared_n'],outcome['floor'],outcome['task']),(3,3,4))
