from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_through as t
import wifinav_ray_convergence as cv


class ThroughTest(unittest.TestCase):
    def test_small_complex_retained_without_promoting_zero_or_invalid(self):
        r = np.array([0, 3.29823e-21, 0, 1.e-8, np.nan, np.inf, 1.e-19],np.float32)
        i = np.array([0, 2.52689e-20, -1.e-21, 0, 0, 0, 1.e-19],np.float32)
        np.testing.assert_array_equal(t.tiny(r,i),[False,True,True,False,False,False,True])

    def test_sum_can_be_normal_even_when_each_square_flushes(self):
        for a in (complex(1.0224731730388812e-19,4.245439224208205e-20),
                  complex(-6.99943884600577e-20,-8.445934106821225e-20)):
            minimum = float(np.finfo(np.float32).tiny)
            self.assertGreater(abs(a)**2, minimum)
            self.assertLess(max(a.real**2, a.imag**2), minimum)
            self.assertTrue(t.tiny(a.real, a.imag))
            xyz = np.zeros((1,3))
            ray = [((1,),(),0,a,0,0,False)]
            with patch.object(t,'precise_check',nullcontext), patch.object(
                    cv,'collect',side_effect=[[[]],[ray]]):
                events = []
                with t.recover(events):
                    self.assertEqual(cv.collect(None,None,None,xyz,(0,32,16),[]),[ray])
                self.assertEqual(complex(events[0]['real'],events[0]['imag']),a)
        self.assertFalse(t.tiny(np.sqrt(minimum),1.e-21))
        self.assertFalse(t.tiny(1.e-21,np.nan))

    def test_only_missing_direct(self):
        pts = np.arange(9).reshape(3,3)
        rec = [((1,2),(),0,1e-21j,0,0,False)]
        old = cv.collect
        events = []
        with patch.object(t,'precise_check',nullcontext), patch.object(cv,'collect',
                side_effect=[[['first'],[],['third']],[rec],[[],[],[]]]) as collect:
            with t.recover(events):
                rows = cv.collect(None,None,None,pts,(0,32,16),[])
                self.assertEqual(rows,[['first'],rec,['third']])
                np.testing.assert_array_equal(collect.call_args.args[3],pts[[1]])
                self.assertEqual(cv.collect(None,None,None,pts,(1000,12,8),[]),[[],[],[]])
                self.assertEqual(collect.call_count,3)
        self.assertIs(cv.collect,old)
        self.assertEqual(events,[dict(xyz=[3,4,5],real=0,imag=1e-21,depth=2)])

    def test_invalid_retries_stop_without_leaking_hook(self):
        old = cv.collect
        for retry in ([],[[]],[[((1,),(),0,0j,0,0,False)]],
                      [[((1,),(),0,1e-22j,0,0,True)]],[[((1,),(),0,1j,0,0,False)]]):
            with patch.object(t,'precise_check',nullcontext), patch.object(cv,'collect',
                    side_effect=[[[]],retry]):
                with self.assertRaises(ValueError), t.recover([]):
                    cv.collect(None,None,None,np.zeros((1,3)),(0,32,16),[])
            self.assertIs(cv.collect,old)
