import unittest
import numpy as np

from wifinav_stage1_launch import turn_components
from wifinav_stage1_batch import QUALITY, order, packet, audit


class StageOne(unittest.TestCase):
    def case(self):
        t=dict(task='floor:0',sites=['9','14'],powers=[9,21],sha256='a',samples=4,valid_samples=3)
        x=dict(task=t['task'],sites=t['sites'],powers=np.array(t['powers']),
               route=np.zeros(4),s=np.arange(4)*.02+.01,trend=np.array([[-72.,-60.]]*4),
               edge_start=np.zeros((4,3)),edge_end=np.array([[.02,0,0]]*4),
               grid_valid=np.array([1,0,1,1],bool),support_valid=np.array([1,1,0,1],bool))
        x['valid']=x['grid_valid'] & x['support_valid']
        # Fourth receiver at AP 2 has no path despite valid geometry.
        z=dict(offsets=np.array([0,1,1,1,2,3,3,3,3]),taps=np.array([[.0001,0.,1e-8,1.,0.]]*3),
               through=np.array([0,0,0,1,0,0,0,1],bool),seed=86,rays=200000,source='a',
               quality=QUALITY,carrier=5210000000,rotate=False)
        return t,packet(x,z)

    def test_sampling_order(self):
        tasks=[dict(floor=str(i%3)+'.L1',links=i+1,id=i) for i in range(8)]
        a,b=[order(tasks,i,2) for i in (0,1)]
        self.assertEqual(a,b[::-1])
        self.assertCountEqual(a,tasks)

    def test_launch(self):
        self.assertEqual(turn_components(4,-3,2,1),(3,4,2))
        self.assertEqual(turn_components(4,-3,2,4),(4,-3,2))
        self.assertEqual(turn_components(3,4,2,-1),(4,-3,2))

    def test_missing_is_distinct_from_geometry_and_packet_loss(self):
        t,d=self.case()
        a=audit(d,t)
        self.assertEqual((a['usable'],a['geometry_excluded'],a['unresolved'],a['through']),(3,4,1,1))
        self.assertTrue(np.isnan(d['trend'][1:3]).all())
        self.assertTrue(np.isfinite(d['trend'][3,1]))
        self.assertFalse(set(d)&{'route','serving','rssi20','passes','success','weak','loss'})
        self.assertAlmostEqual(d['aligned_dbm'][0,1]-d['aligned_dbm'][0,0],12)

    def test_detect_phase_and_power_faults(self):
        for change in ('phase','power','geometry','order'):
            t,d=self.case()
            if change=='phase':
                d['csi'][0,1,1]*=-1
            if change=='power':
                d['aligned_dbm'][0,1]+=1
            if change=='geometry':
                d['support_valid'][2]=True
            if change=='order':
                d['sites']=d['sites'][::-1]
            with self.assertRaises(ValueError):
                audit(d,t)
