import unittest
import numpy as np
from wifinav_hand_review import selections,display,PICKS,KEEP


class ReviewTests(unittest.TestCase):
    def test_no_credit_for_unknown_increase(self):
        k=next(iter(PICKS))
        a=dict(change=0,material=0,groups=0,unknown=0,over=0,extra=None)
        reports={'original':a, **{'h'+str(i):a for i,_ in PICKS[k]}}
        pick='h'+str(PICKS[k][0][0])
        reports[pick]=dict(a,change=1,groups=1,material=1,unknown=1,extra=1)
        self.assertEqual(selections(k,reports)['retained'],'original')
        reports[pick]['unknown']=0
        self.assertEqual(selections(k,reports)['retained'],pick)
        self.assertEqual(set(selections(next(iter(KEEP)),{'original':a}).values()),{'original'})

    def test_actual_chosen_line(self):
        group=[dict(line=0,islands=[]),dict(line=1,islands=[1])]
        z=dict(pts=np.array([[0,0],[3,0],[0,0],[0,1],[3,1],[3,0]]),
               ids=np.arange(4),offset=np.array([0,1,4]),length=np.array([3.,1.,3.,1.]))
        db=np.array([-80.,-60.,-60.,-60.])
        mask=np.zeros(4,bool)
        row,shown=display(group,z,db,mask)
        self.assertTrue(row['obvious'])
        self.assertEqual(shown['pick'],1)
        mask[1]=True
        self.assertIsNone(display(group,z,db,mask)[1]['pick'])
        db[0]=-60.
        self.assertEqual(display(group,z,db,mask)[1]['pick'],0)

    def test_slope_survives_subdivision(self):
        from wifinav_hand_fine import cut
        from scipy.spatial import cKDTree
        pts=np.array([[0.,0.],[.1,0.],[.2,0.]])
        _,cells,ds=cut(pts,np.array([.2,.3]),cKDTree(pts))
        np.testing.assert_array_equal(cells,[0,1,1,2])
        np.testing.assert_allclose(ds,[.1,.1,.15,.15])
