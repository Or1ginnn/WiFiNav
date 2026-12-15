import unittest
import numpy as np

from wifinav_radio_repair import repair, summarize, THROUGH, RETRIES


class RepairTest(unittest.TestCase):
    def test_partial_recovery_never_rewrites_existing_points(self):
        old = np.array([[-111.,1],[np.nan,0],[np.nan,0],[np.nan,0]])
        saved = old.copy()
        def trace(spec, ids):
            expected = [1,2,3] if spec == RETRIES[0] else [2,3] if spec == RETRIES[1] else [3]
            self.assertEqual(ids.tolist(), expected)
            return [(-84.,2) if i==1 else (-75.,1) if i==2 and spec==RETRIES[1]
                    else (-65.,1) if spec==RETRIES[-1] else (np.nan,0) for i in ids]
        new, method, hist = repair(old, trace)
        np.testing.assert_array_equal(old, saved)
        self.assertEqual(method.tolist(), [1,2,3,THROUGH])
        self.assertEqual(new[:,0].tolist(), [-111.,-84.,-75.,-65.])
        self.assertEqual(hist[-1]["found"], [3])
        report = summarize(old, new[:,0], method, np.arange(4))
        self.assertEqual(report["radio_ge"], {"-84":2,"-75":1,"-67":0})
        self.assertEqual(report["through_ge"]["-67"],1)

    def test_failed_search_stays_unknown(self):
        a, m, hist = repair([[np.nan,0]], lambda spec,ids: [(np.nan,0)])
        self.assertTrue(np.isnan(a[0,0]))
        self.assertEqual(m[0],0)
        self.assertEqual(len(hist),len(RETRIES))

    def test_no_retry_for_valid_but_weak(self):
        a, m, hist = repair([[-143.,2]], lambda *_: self.fail("Retrying valid path"))
        self.assertEqual((a[0,0],m[0],hist),(-143.,1,[]))

    def test_reject_corrupt_outputs(self):
        for item in [[],[(np.inf,1)],[(-92.,0)],[(-91.,1.5)],[(-93.,np.nan)]]:
            with self.assertRaises(ValueError):
                repair([[np.nan,0]],lambda *_: item)
        with self.assertRaises(ValueError):
            repair([[np.nan,0]], lambda spec,_: [(-100.,2) if spec==RETRIES[-1] else (np.nan,0)])
