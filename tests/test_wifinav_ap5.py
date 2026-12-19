import unittest
import numpy as np
from scipy.spatial import cKDTree
from wifinav_ap5 import contrast, probes


class Screening(unittest.TestCase):
    def test_obstruction_alone_cannot_win(self):
        d = np.ones((10,5,3),int)
        d[:4,:,:] = 0
        d[:,3,1:] = 0
        good = np.ones((10,4),bool)
        x = contrast(d,good,.1)
        self.assertEqual(x[0],0.)
        self.assertGreater(x[1],0.)
        good[:,2] = False
        self.assertTrue((contrast(d,good,.1)==0).all())

    def test_only_shortest_and_local_samples(self):
        t = cKDTree([[x*.02,z*.02] for x in range(51) for z in range(26)])
        a,b,c = probes([[0.,0.],[1.,0.]],t)
        self.assertAlmostEqual(len(a)*c,1.)
        self.assertTrue(np.all(a[:,0,1]==0))
        self.assertTrue(np.all(b.sum(axis=1)==1))


class Placement(unittest.TestCase):
    def test_guards_and_tie(self):
        from wifinav_ap5_solve import select
        a = dict(n=16,changed=5,unknown=1,over=0,weak=3,extra=1,rescue=0,saved=2)
        self.assertEqual(select([a,dict(a,changed=7,unknown=2),dict(a,changed=8,over=1)]),0)
        self.assertEqual(select([a,dict(a,saved=5)]),0)
        self.assertEqual(select([a,dict(a,changed=7),dict(a,changed=7,saved=3)]),2)
        with self.assertRaises(ValueError):
            select([a,dict(a,n=15)])

    def test_missing_and_equal_do_not_count(self):
        from wifinav_ap5_solve import stats
        a = dict(cost=9.,length=5.,verdict='pass',exposed=1.,points=[0,1])
        change = dict(kind='local',base=a,alt=dict(a,cost=8.,points=[0,2,1]))
        r = stats([dict(kind='unknown',base=a,alt=None),dict(kind='same',base=a,alt=a),change])
        self.assertEqual(stats({'27':change}),stats([change]))
        self.assertEqual((r['n'],r['changed'],r['saved']),(3,1,0))
        with self.assertRaises(ValueError):
            stats([dict(change,alt=dict(a,points=[0,3,1]))])


class Report(unittest.TestCase):
    def test_bits_and_orientation(self):
        from wifinav_ap5_report import layers
        from base64 import b64decode
        x = dict(xyz=np.array([[.1,0.,0.],[0.,0.,.05],[0.,0.,0.]]),
                 clean=np.array([-75.01,-45.,-75.]),uncertain=np.array([False,True,False]))
        d = layers([x])[0]
        self.assertEqual(d['shape'],[2,3])
        self.assertEqual(d['step'],.05)
        self.assertEqual(b64decode(d['mask']),bytes([0b10110000]))
        self.assertEqual(b64decode(d['weak']),bytes([0b01000000]))
        self.assertEqual(b64decode(d['uncertain']),bytes([0b00100000]))
