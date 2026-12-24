"""Checks for the separate slow coverage model and measured holdouts."""
import unittest

import numpy as np

from wifinav_screen_probes import disk, links
from wifinav_coverage import change, maps, slab
from wifinav_campus_holdout import condition, edges, fit_shadow, weak_scores


class TestCoverage(unittest.TestCase):
    def test_radial_distribution(self):
        sample = disk(192)
        radius_squared = np.sum(sample**2, axis=1)
        self.assertTrue(np.all((radius_squared>0)&(radius_squared<1)))
        np.testing.assert_allclose((1-np.exp(-2*radius_squared))/(1-np.exp(-2)),
                                   (np.arange(192)+.5)/192)
        np.testing.assert_allclose(sample.mean(0), 0., atol=.005)

    def test_link_endpoints_and_radius(self):
        tx = np.array([.5,2.,1.6])
        rx = tx + np.array([[4.,0.,0.],[0.,0.,-1.]])
        ds = rx-tx
        samples = np.eye(2)
        path = list(links(tx,rx,.06,samples))
        np.testing.assert_allclose(path[0],np.broadcast_to(tx,rx.shape))
        np.testing.assert_allclose(path[-1],rx)
        for t,xyz in zip([0.,.2,.5,.8,1.],path):
            v = xyz-tx-t*ds
            np.testing.assert_allclose((ds*v).sum(1),0,atol=1.e-14)
            np.testing.assert_allclose((v*v).sum(1),.06*np.array([4.,1.])*t*(1-t),atol=1.e-14)

    def test_rotation(self):
        tx,rx = np.array([0.,2.,1.6]),np.array([[4.,3.,.6],[1.,1.,.6]])
        rot = np.array([[0.,1.,0.],[-1.,0.,0.],[0.,0.,1.]])
        path = list(links(tx,rx,.06,disk(2)))
        turned = list(links(tx@rot,rx@rot,.06,disk(2)))
        np.testing.assert_allclose(np.array(path)@rot,turned,atol=1.e-12)

    def test_screen_aggregation(self):
        c = np.zeros((3,3,3),np.uint8)
        c[:,1,0] = 1
        c[1,2,0] = 1
        probe = dict(counts=c,carrier_hz=5210000000,tx=np.zeros(3),rx=np.eye(3))
        direct,trend,mw = maps(probe)
        free = 15-20*np.log10(4*np.pi*5210000000/299792458)
        loss = slab()[0]
        np.testing.assert_allclose(direct,[free,free-loss,free])
        np.testing.assert_allclose(trend,[free,free-loss,free-loss/2])
        np.testing.assert_allclose(mw,[free,free-loss,free+10*np.log10((1+10**(-loss/10))/2)])
        self.assertGreater(mw[2],trend[2])
        with self.assertRaises(ValueError):
            maps(dict(probe,carrier_hz=5540000000))
        with self.assertRaises(ValueError):
            maps(dict(probe,counts=c[:1]))

    def test_threshold_and_empty_union(self):
        a = np.array([-75.,-76.,-77.])
        b = np.array([-74.,-75.,-77.])
        self.assertEqual(change(a,b)["overlap"],.5)
        self.assertEqual(change(a,b)["changed"],1)
        self.assertIsNone(change(a+5,b+5)["overlap"])

    def test_cardinal_pairs(self):
        p = np.array([[0.,0.],[.3,0.],[.3,.3],[.9,.3]])
        self.assertEqual(edges(p).T.tolist(),[[0,1],[1,2]])

    def test_held_out_transmitter_does_not_affect_covariance(self):
        x = np.ones((3,1))
        y = np.array([-65.,-67.,-69.])
        blocks = [(x,y),(x,y-2),(x,y+1)]
        graph = [np.array([[0,1],[1,2]])]*3
        a = fit_shadow(blocks,[0],graph,0)
        blocks[0] = (x*9,y-20)
        b = fit_shadow(blocks,[0],graph,0)
        for u,v in zip(a,b):
            np.testing.assert_equal(u,v)

    def test_condition_only_on_anchors(self):
        mean = np.array([-70.,-70.])
        cov = np.array([[4.,2.],[2.,4.]])
        mu,var = condition(mean,cov,np.array([True,False]),np.array([-80.]))
        np.testing.assert_allclose(mu,[-75.])
        np.testing.assert_allclose(var,[3.])
        scores = weak_scores([np.column_stack(([-76.],mu,var))])
        self.assertAlmostEqual(scores['brier'],.25)
        self.assertEqual(scores['median']['fn'],1)
        self.assertEqual(scores['p10']['tp'],1)


if __name__=="__main__":
    unittest.main()
