import unittest

import numpy as np

from wifinav_joint import align, bounds, local_mean, received, serving_id, synth
from wifinav_ax210 import profile
from wifinav_joint_audit import phase_delta
from wifinav_joint_trace import turn


class JointTests(unittest.TestCase):
    def test_common_scale_preserves_complex_ratios(self):
        h=np.array([[[[1+2j,-2j]],[[2+1j,3]]]],complex)
        ch,correction=align(h,np.array([.5]),np.array([-61.]),np.array([9.]))
        self.assertTrue(np.allclose(ch/h,10**(correction[0]/20),rtol=1e-12,atol=0))
        np.testing.assert_allclose(received(ch,9)-received(h,9),correction)
        np.testing.assert_allclose(phase_delta(ch[:,None],h[:,None]),0,atol=1e-12)

    def test_energy_is_not_measured_packet_power(self):
        # Two unit rays can add coherently or cancel. A fading null stays a null.
        h=np.array([2,.1])[:,None,None,None].astype(complex)
        ch,_=align(h,np.array([2,2]),np.array([-70,-70]),9.)
        np.testing.assert_allclose(received(ch,9),-70+10*np.log10([2,.005]))
        with self.assertRaises(ValueError):
            align(h,0,-70,9.)

    def test_independent_power_shift(self):
        h=np.ones((2,1,242),complex)
        ch,d=align(h,1.,-65.,15.)
        ch2,d2=align(h,1.,-59.,21.)
        np.testing.assert_allclose(ch,ch2,atol=0)
        self.assertAlmostEqual(d,d2)
        self.assertAlmostEqual(received(ch2,21.)-received(ch,15.),6.)

    def test_route_reset_hysteresis_and_local_windows(self):
        trend=np.array([[-60,-61],[-61,-60],[-63,-60],[-59,-60]])
        r=np.array([0,0,0,1])
        ids=serving_id(trend,r)
        np.testing.assert_equal(ids,[0,0,1,0])
        result=local_mean(np.array([-60.,-50.,-80.,-70.]),np.array([.01,.03,.05,.01]),r,ids)
        np.testing.assert_allclose(result,[10*np.log10(5.5e-6)]*2+[-80.,-70.])

    def test_boundary_and_missing(self):
        points=np.column_stack([np.linspace(0,2.1,22),np.zeros((22,2))])
        x=dict(route=np.zeros(21),edge_start=points[:-1],edge_end=points[1:],step=np.full(21,.1))
        self.assertIs(bounds(x,np.r_[np.full(20,-76.),-75.],0)['passes'],True)
        self.assertIsNone(bounds(x,np.r_[np.full(20,-76.),np.nan],0)['passes'])

    def test_waveform_link_order_and_missing(self):
        x=dict(trend=np.array([[-68.,-74.],[-67.,-75.]]),powers=np.array([9.,21.]),
               edge_start=np.zeros((2,3)),edge_end=np.array([[.02,0,0],[0,0,.02]]),
               route=np.array([0,1]),s=np.array([.01,.01]))
        z=dict(offsets=np.array([0,1,2,3,3]),taps=np.array([[1.,0.,1e-8,1.,0.]]*3),
               through=np.array([0,0,1,0],bool),seed=86,rays=200000,source='a',quality='b',
               carrier=5210000000,rotate=False)
        out=synth(x,z,profile())
        self.assertEqual(out['csi'].shape,(2,2,2,1,242))
        self.assertTrue(np.isnan(out['csi'][1,1]).all())
        np.testing.assert_equal(out['through'],[[False,True],[False,False]])
        np.testing.assert_equal(out['valid'],[[True,True],[True,False]])
        np.testing.assert_allclose(out['aligned_dbm'][:,0],[-68.,-67.])

    def test_rigid_rotation(self):
        t=np.array([[1.,2.,3.],[-4.,2.,1.]])
        np.testing.assert_allclose(turn(turn(turn(turn(t)))),t)


class GuardTests(unittest.TestCase):
    def test_no_lookahead_to_positive_offsets(self):
        from wifinav_joint_guard import choose
        for right in ([False,False],[True,False],[False,True],[True,True]):
            a=[False,False,True]+list(right)
            b=[False,True,True]+list(reversed(right))
            self.assertTrue(choose(a,b,2))
            self.assertFalse(choose(a,b,4))
            self.assertFalse(choose(b,a,2))
            self.assertFalse(choose(a,[True,True,False]+list(right),2))

    def test_stable_original_has_priority(self):
        from wifinav_joint_guard import choose
        self.assertFalse(choose([True]*5,[True]*5,4))
        with self.assertRaises(ValueError):
            choose([False]*5,[True]*5,4)
