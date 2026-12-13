import math
import unittest

import numpy as np
from wifinav_body_radio import channel, offsets, weights


class BodyRadioTests(unittest.TestCase):
    def test_antenna_order(self):
        np.testing.assert_allclose(offsets(math.pi/2,4),[[1,-1],[-1,-1],[1,1],[-1,1]],atol=1e-10)
        np.testing.assert_allclose(offsets(0,4),offsets(2*math.pi,4),atol=1e-10)

    def test_single_ray_phase_turn(self):
        parts = (np.array([[1.,0.]]), np.full((1,64),1.e-4),np.zeros((4,64)))
        db,read,a = channel(parts,0,1)
        db2,_,b = channel(parts,math.pi/2,1)
        self.assertAlmostEqual(db,-65)
        self.assertAlmostEqual(db2,db)
        self.assertAlmostEqual(read,db)
        np.testing.assert_allclose(a[:,0],np.array([-1,-1,1,1])*1.e-4j,atol=1e-12)
        np.testing.assert_allclose(b[:,0],np.array([1,-1,1,-1])*1.e-4j,atol=1e-12)

    def test_no_path_and_weak_are_distinct(self):
        noise = np.ones((4,64))
        self.assertEqual(channel((np.empty((0,2)),np.empty((0,64)),noise),0,1),(None,None,None))
        weak = channel((np.array([[0.,1.]]),np.full((1,64),1.e-6),noise),0,1)
        self.assertEqual(weak,(-105.,None,None))

    def test_loss_weights(self):
        a,b,c=(0,1),(2,1),(-1,0)
        self.assertEqual(weights([a,b,a,c,b]),[.5,.5,.5,1.,.5])
        self.assertAlmostEqual(sum(weights([a]*160+[b,c])),3.)
