"""Ensure that AX210 extraction preserves chain order, phase and frame identity."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from wifinav_4tu_splitter import SC, checked_range, paired


class Splitter(unittest.TestCase):
    def setUp(self):
        self.meta = dict(receiver_name='ax210', meta_id='capture', channel=44, bandwidth=20,
                         antenna_idxs=[0, 1], stream_idxs=[0], subcarrier_idxs=SC,
                         collection_name='a_warmup', schedule_name='a', rep_nr=2, modified_idx=4)
        phase = np.zeros((2, 1, 56))
        phase[1] = np.pi/2
        self.row = dict(meta_id='capture', csi_abs=np.ones_like(phase), csi_phase=phase,
                        timestamp=SimpleNamespace(value=1234567890123456789), sequence_number=77,
                        rssi=-60, antenna_rssi=[-77, -52], agc=None)

    def test_same_frame(self):
        r = paired(self.row, self.meta, 21)
        self.assertEqual(r['csi'].shape, (2, 56))
        np.testing.assert_allclose(r['csi'][1]*np.conj(r['csi'][0]), 1j)
        self.assertEqual(r['timestamp_ns'], 1234567890123456789)
        self.assertEqual(r['sequence_number'], 77)
        self.assertTrue(r['warmup'])
        self.assertTrue(np.isnan(r['agc']))
        self.assertEqual(r['antenna_rssi'], [-77, -52])

    def test_reject_wrong_layout(self):
        for override in [dict(meta_id='other'), dict(antenna_idxs=[1, 0]), dict(stream_idxs=[0, 1]),
                         dict(subcarrier_idxs=SC[::-1]), dict(channel=36), dict(bandwidth=80)]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                paired(self.row, dict(self.meta, **override), 21)
        for bad in [np.ones((1, 2, 56)), np.full((2, 1, 56), np.nan)]:
            with self.assertRaises(ValueError):
                paired(dict(self.row, csi_phase=bad), self.meta, 21)

    def test_range_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'range'
            p.write_bytes(b'abc')
            digest = hashlib.sha256(b'abc').hexdigest()
            checked_range(p, 3, digest)
            for data in [b'ab', b'abd']:
                p.write_bytes(data)
                with self.assertRaises(ValueError):
                    checked_range(p, 3, digest)


if __name__ == '__main__':
    unittest.main()
