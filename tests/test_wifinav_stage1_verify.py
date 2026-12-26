import json
import fcntl
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from wifinav_stage1_batch import packet, QUALITY, SUPPORT
from wifinav_stage1_verify import reconstruct, inventory, verify


class StageOneVerifier(unittest.TestCase):
    def test_final_waits_for_auxiliary_before_reading_checkpoints(self):
        class EndInventory(Exception):
            pass
        with tempfile.TemporaryDirectory() as tmp, patch('wifinav_stage1_verify.manifest'):
            root=Path(tmp)
            for final in (False,True):
                order=[]
                def lock(stream, mode):
                    self.assertEqual(Path(stream.name),root/'auxiliary.lock')
                    self.assertEqual(mode,fcntl.LOCK_EX)
                    order.append('wait')
                def inventory_probe(*args):
                    order.append('inventory')
                    raise EndInventory
                with patch('wifinav_stage1_verify.fcntl.flock',side_effect=lock), \
                        patch('wifinav_stage1_verify.inventory',side_effect=inventory_probe):
                    with self.assertRaises(EndInventory):
                        verify(root,final=final)
                self.assertEqual(order,['wait','inventory'] if final else ['inventory'])

    def test_partial_checkpoint_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'checks').mkdir()
            t=dict(task='A:0',file='inputs/A_0.npz',sha256='in',links=1)
            m=dict(tasks=[t])
            (root/'checks/A_0.tmp').write_text('bad')
            self.assertEqual(inventory(root,m),([],['A:0']))
            c=dict(task='A:0',source='in',counts=dict(links=1,geometry_excluded=0,usable=1,unresolved=0))
            f=root/'checks/A_0.json'
            f.write_text(json.dumps(c))
            self.assertEqual(inventory(root,m)[0][0][2],c)
            c['counts']['usable']=0
            f.write_text(json.dumps(c))
            with self.assertRaises(ValueError):
                inventory(root,m)

    def test_independent_replay_keeps_order_with_missing(self):
        x=dict(task='A:1',sites=np.array(['4','5']),powers=np.array([9,15]),slots=np.array([0,1]),
               tx=np.array([[1.,0,0],[0,1.,0]]),rx=np.zeros((3,3)),grid=np.arange(3),grid_delta=np.zeros(3),
               step=np.full(3,.02),s=np.array([.01,.03,.05]),route=np.zeros(3),
               trend=np.array([[-72.,-60.]]*3),edge_start=np.zeros((3,3)),
               edge_end=np.array([[.02,0,0],[0,0,.02],[0,0,-.02]]),
               grid_valid=np.ones(3,bool),support_valid=np.array([1,0,1],bool),
               field_sha='field',center_hz=5210000000)
        x['valid']=x['grid_valid'] & x['support_valid']
        z=dict(offsets=np.array([0,1,1,2,3,3,4]),
               taps=np.array([[.0001,.0001,1e-8,1.,.9],[.0004,0,2e-8,2.,.2]]*2),
               through=np.zeros(6,bool),seed=86,rays=200000,source='a',
               quality=QUALITY,carrier=5210000000,rotate=False,support_sha=SUPPORT)
        d=packet(x,z)
        out=reconstruct(x,z,d)
        self.assertLess(out['csi_max_rel_l2'],1e-6)
        with self.assertRaises(ValueError):
            reconstruct(x,z,dict(d,csi=d['csi'][:,::-1]))
        z['taps'][0,2]=1e-11
        with self.assertRaisesRegex(ValueError,'endpoint'):
            reconstruct(x,z,d)
