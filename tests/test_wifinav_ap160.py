import unittest
import numpy as np

from wifinav_ap160 import sample, choose
from wifinav_ap160_routes import classify, metrics, pick, compare


def row(i,kind="ok",robust=False,d=0):
    return dict(row=i,kind=kind,robust=robust,geobest=3 if robust else 1,radioworst=1,
                geo=dict(length=3.,severe=2),radio=dict(length=3.+d,severe=1))


class LayoutTest(unittest.TestCase):
    def test_strata_and_spacing(self):
        self.assertEqual(sample(list(reversed(range(23)))),[1,3,5,8,10,12,14,17,19,21])
        xy=np.array([[0,0],[0,1],[0,4],[0,7],[0,2]])
        self.assertEqual(choose(xy,1,3),[1,3,2])
        with self.assertRaises(ValueError):
            choose(np.zeros((20,2)),1)

    def test_equal_limit_and_uncertainty(self):
        self.assertEqual(classify(2.,2.,1.,2.),("ok",False))
        self.assertEqual(classify(2.1,2.,2.,2.),("rescue",False))
        self.assertEqual(classify(2.1,2.,2.1,2.),("rescue",True))
        self.assertEqual(classify(2.1,2.,2.1,2.3),("rescue",False))
        self.assertEqual(classify(2.,2.3,2.,2.3),("lost",False))
        self.assertEqual(classify(2.1,2.1,2.1,2.1),("both",False))

    def test_do_not_reward_making_entire_floor_weak(self):
        a=metrics([row(i) for i in range(10)])
        b=dict(a,robust=5,both=3)
        c=dict(a,robust=1,both=2)
        self.assertEqual(pick([a,b,c]),2)
        self.assertEqual(pick([dict(a,both=3),b,c]),1)
        self.assertEqual(pick([c,dict(c,extra=3),c]),0)

    def test_leave_out_never_uses_the_held_result(self):
        plain=[row(i) for i in range(10)]
        special=[row(0,"rescue",True,1)]+plain[1:]
        choices=compare([plain,special]+[plain]*14)
        self.assertEqual(choices["selected"],1)
        self.assertEqual(choices["loo"],[0]+[1]*9)
        with self.assertRaises(ValueError):
            compare([plain,list(reversed(special))]+[plain]*14)

    def test_post_run_validation_rejects_corrupt_controls_and_nonfinite_values(self):
        from wifinav_ap160_recover import validate
        original=np.array([-67.,np.nan,np.nan,np.nan])
        db=np.array([-67.,-73.,-150.,-145.])
        z=dict(clean=db,method=np.array([1,2,3,4]))
        self.assertEqual(validate(z,original,True),[0,1,1,1,1])
        db[0]=-68.
        with self.assertRaises(AssertionError):
            validate(z,original,True)
        db[1]=np.nan
        with self.assertRaises(AssertionError):
            validate(z,original,False)
