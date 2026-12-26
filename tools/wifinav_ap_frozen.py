"""Versioned, no-map AP locator. One complete leg for one transmitter."""
import hashlib
import json
from pathlib import Path

import numpy as np
import wifinav_ap_phase_pilot as pilot
import wifinav_motion_rssi as motion
import wifinav_stage1_diagnose as radio

LOCK = 'wifinav_ap_joint_v1.json'


def verify(reference=None):
    # Accept the repository tree and the isolated flat server replay directory.
    here = Path(__file__).resolve().parent
    path = here.parent/'configs/wireless'/LOCK
    if not path.is_file():
        path = here/LOCK
    lock = json.loads(path.read_text())
    files = [Path(m.__file__) for m in (motion, pilot, radio)]
    files.append(Path(radio.__file__).resolve().parents[1]/lock['radio'])
    for f in files:
        key = 'tools/'+f.name if f.suffix == '.py' else lock['radio']
        if hashlib.sha256(f.read_bytes()).hexdigest() != lock['sha256'][key]:
            raise ValueError('changed locator input: '+key)
    if (lock['method'] != 'joint' or lock['bounds'] is not None
            or lock['phase'] != 'shared_early_tap'
            or json.loads(files[-1].read_text()) != radio.RADIO):
        raise ValueError('changed locator settings')
    if reference is not None:
        raw = Path(reference).read_bytes()
        if (hashlib.sha256(raw).hexdigest() != lock['reference']['sha256'] or
                json.loads(raw)['summary']['frozen']['joint'] != lock['reference']['joint']):
            raise ValueError('changed simulation replay')
    return lock


def estimate(xy, yaw, arc, dbm, h, *, center_hz, bandwidth_hz, bins, baseline_m):
    verify()
    cfg = radio.RADIO
    if (center_hz != cfg['center_hz'] or bandwidth_hz != cfg['bandwidth_hz']
            or baseline_m != cfg['baseline_m'] or not np.array_equal(bins, radio.BINS)):
        raise ValueError('wrong receiver profile or subcarrier order')
    xy, yaw, arc, dbm = [np.asarray(v, float) for v in (xy, yaw, arc, dbm)]
    h = np.asarray(h, complex)
    n = len(h)
    if (n < 2 or xy.shape != (n, 2) or h.shape != (n, 2, len(bins))
            or any(v.shape != (n,) for v in (yaw, arc, dbm))
            or not np.isfinite(arc).all() or arc[-1] <= arc[0]):
        raise ValueError('expected one synchronized motion segment')
    ph = pilot.phases(h)[:, 1]
    return motion.solve(xy, yaw, ph, arc, dbm)[motion.NAMES.index('joint')]


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path)
    print(json.dumps(verify(parser.parse_args().reference)['reference']))
