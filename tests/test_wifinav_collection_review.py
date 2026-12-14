import base64
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from wifinav_collection_review import b64, encode, map_delta, packet_plot, render


class ReviewTests(unittest.TestCase):
    @staticmethod
    def view(state, r, c):
        return dict(shape=state.shape, state_b64=b64(state), step_m=.05,
                    first_center_xy=[r*.05,-c*.05], column_step_xy=[0,-.05],
                    row_step_xy=[.05,0], known_free=int((state==1).sum()),
                    known_obstacle=int((state==2).sum()))

    def test_crop_and_unknown(self):
        first=np.array([[2,1,0],[0,1,2]],dtype=np.uint8)
        stamp,prior=map_delta(self.view(first,-2,4),None)
        self.assertEqual(stamp[:4],[-2,4,2,3])
        second=np.array([[2,0],[0,2],[1,1]],dtype=np.uint8)
        stamp,_=map_delta(self.view(second,-3,5),prior)
        # Same physical cells after changing crop size and offset.
        decoded=np.array([[0,0],[1,0],[1,2]],dtype=np.uint8)
        delta=np.frombuffer(base64.b64decode(stamp[4]),'<u4')
        decoded.ravel()[np.cumsum(delta//4)]=delta%4
        np.testing.assert_array_equal(decoded,second)
        bad=self.view(first,0,0)
        bad['row_step_xy']=[-.05,0]
        with self.assertRaises(ValueError):
            map_delta(bad,None)

    def test_csi_respects_packet_mask_and_power(self):
        csi=np.zeros((3,4,64),complex)
        csi[1]=1.e-4j
        rx=np.array([False,True,False])
        radio=np.array([np.nan,-65.,np.nan])
        self.assertEqual(base64.b64decode(packet_plot(csi,rx,radio)),bytes([55])*256)
        with self.assertRaises(ValueError):
            packet_plot(csi,rx,radio+1)
        csi[0]=1.e-4
        with self.assertRaises(ValueError):
            packet_plot(csi,rx,radio)

    def test_html_requires_complete_assets_and_new_path(self):
        index='index '+json.dumps(dict(tasks=[dict(id=0,scene="A",floor="L1")],tag='</script><tag>'))
        data='A.L1 '+encode({'floor':1})+'\n'
        with tempfile.TemporaryDirectory() as tmp:
            report=Path(tmp)/'index.html'
            with self.assertRaises(ValueError):
                render(io.StringIO(data+index),report)
            self.assertFalse(report.exists())
            valid=data+'0 '+encode({'task':0})+'\n'+index
            render(io.StringIO(valid),report)
            self.assertNotIn('__PAYLOAD__',report.read_text())
            self.assertNotIn('</script><tag>',report.read_text())
            with self.assertRaises(FileExistsError):
                render(io.StringIO(valid),report)
