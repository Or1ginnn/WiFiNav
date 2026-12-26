"""Real reciprocal geometry control with ESPARGOS-0005 (DaRUS-4754).

Use the first 48 MiB and 32 uniform bursts across DaRUS datafiles 361211
and 361216 (https://espargos.net/datasets/data/espargos-0005/). For each fixed
array, use only row 0, columns 1 and 2. With known array axis, observing a
moving TX is the reverse of observing a fixed TX from a moving array.
This comparison uses neither AX210 hardware nor the benchmark geometry.
"""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen
from unittest.mock import patch

import numpy as np

FC = 2.462e9
BASELINE = .06
FILES = {'361211': 172100, '361216': 247190}
# Same room and same four arrays, nine unseen trajectories. The preliminary
# partial download of 361210 is excluded. Counts are exact file sizes / STRIDE.
HOLDOUT = {'361212': 232965, '361213': 124980, '361214': 103654, '361215': 340681,
           '361217': 85168, '361218': 238996, '361219': 233308, '361220': 27228,
           '361221': 29965}
PREFIX = 48 * 1024**2
STRIDE = 30282  # Particular TFRecord serialization of the tested files only
RIGHT = np.array([[-.1483, .9886], [-.9771, .2128],
                  [-.4193, -.9077], [.9992, -.0261]])
# Published array centers in meters, used only after estimation for scoring.
CENTER = np.array([[-6.4943, 2.2004], [-3.3731, -.7048],
                   [.2717, 1.5834], [-2.3776, 6.4792]])


def checksum(data):
    """Masked CRC32C over each row of a TFRecord byte array."""
    table = np.arange(256, dtype=np.uint32)
    for _ in range(8):
        table = (table >> 1) ^ ((table & 1) * np.uint32(0x82F63B78))
    crc = np.full(len(data), 0xFFFFFFFF, np.uint32)
    for b in data.T:
        crc = table[(crc ^ b) & 255] ^ (crc >> 8)
    crc = ~crc
    return ((crc >> 15) | (crc << 17)) + np.uint32(0xA282EAD8)


def records(buf):
    """Fail closed on a different TFRecord layout, omit partial last packet."""
    n = len(buf) // STRIDE
    if not n:
        raise ValueError('no full records')

    def view(offset, dtype, shape=()):
        dt = np.dtype(dtype)
        return np.ndarray((n, int(np.prod(shape))), dt, buf, offset,
                          (STRIDE, dt.itemsize)).reshape((n,) + shape)

    if not np.all(view(0, '<u8') == STRIDE-16):
        raise ValueError('unexpected record size')
    raw = view(0, 'u1', (STRIDE,))
    if (not np.all(checksum(raw[:, :8]) == view(8, '<u4'))
            or not np.all(checksum(raw[:, 12:-4]) == view(STRIDE-4, '<u4'))):
        raise ValueError('invalid TFRecord checksum')
    for off, key in [(22, b'csi'), (30017, b'time'), (30071, b'rssi'), (30235, b'pos')]:
        if not (view(off, 'S%d' % len(key)) == key).all():
            raise ValueError('unexpected TFRecord layout')
    time = view(30033, '<f8')
    pos = view(30254, '<f8', (3,))
    h = view(61, '<c8', (4, 2, 4, 117))
    rssi = view(30103, '<f4', (4, 2, 4))
    if (not all(np.isfinite(x).all() for x in (time, pos, h, rssi))
            or np.any(np.diff(time) < 0) or np.any((rssi < -120) | (rssi > 0))):
        raise ValueError('invalid samples')
    return time, pos, h[:, :, 0, 1:3], rssi[:, :, 0, 1:3]


def early(h):
    """40 MHz version of the shared early peak rule, search 100 ns."""
    if h.shape[1:] != (2, 117):
        raise ValueError('expect two antennas and 117 bins')
    size = 512
    impulse = np.zeros((len(h), 2, size), complex)
    impulse[:, :, np.arange(-58, 59) % size] = h*np.kaiser(117, 5.)
    impulse = np.fft.ifft(impulse, axis=-1)
    power = np.sum(abs(impulse)**2, axis=1)
    indices = (power.argmax(axis=1)[:, None]+np.arange(-16, 1)) % size
    pk = np.take_along_axis(power, indices, axis=1)
    hit = ((pk >= .1*power.max(axis=1)[:, None])
           & (pk >= np.take_along_axis(power, (indices-1) % size, axis=1))
           & (pk >= np.take_along_axis(power, (indices+1) % size, axis=1)))
    row = np.arange(len(h))
    ix = indices[row, hit.argmax(axis=1)]
    z = impulse[row, 1, ix]*impulse[row, 0, ix].conj()
    if not np.all(np.isfinite(z) & (abs(z) > 0)):
        raise ValueError('undefined phase')
    return z/abs(z)


def estimate(pos, h, rssi, axis, controls=False):
    import wifinav_motion_rssi as motion
    xy = pos[:, :2]
    # Invert the axis because the receiver is the unknown endpoint.
    yaw = np.full(len(xy), np.arctan2(-axis[1], -axis[0]))
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    db = 10*np.log10(np.mean(10.**(rssi/10.), axis=1))
    z = early(h)
    p = motion.solve(xy, yaw, z, arc, db)
    methods = ('phase', 'joint')
    if controls:
        methods += ('narrow', 'narrow_prior', 'narrow_rssi')
    return {name: p[motion.NAMES.index(name)].tolist() for name in methods}


def run(folder, holdout=False, controls=False):
    # Standalone process, adapt hardware constants only. Approximate near-level
    # lab arrays by a shared nominal 20 cm vertical separation for all packets.
    import wifinav_motion_rssi as motion
    import wifinav_ap_phase_pilot as pilot
    with patch.object(pilot, 'K', 2*np.pi*FC*BASELINE/pilot.C), \
            patch.object(pilot, 'DZ', .2), \
            patch.object(motion, 'FS1', 20*np.log10(4*np.pi*FC/pilot.C)):
        return evaluate(folder, holdout, controls)


def bursts(stem):
    """Start indices at the midpoints of 32 equal bins in record order."""
    count = (HOLDOUT if stem in HOLDOUT else FILES)[stem]
    return [(2*k+1)*count//64 for k in range(32)]


def download(folder, holdout=False):
    """Download only the two published prefixes and the 64 sampling windows."""
    folder.mkdir(parents=True, exist_ok=True)
    for stem, count in (HOLDOUT if holdout else FILES).items():
        files = [] if holdout else [(stem+'.tf', 0, PREFIX)]
        files += [(f'part{stem}_{k:02d}.tf', offset*STRIDE, 16*STRIDE)
                  for k, offset in enumerate(bursts(stem))]
        for filename, start, size in files:
            path = folder/filename
            if path.exists():
                if path.stat().st_size != size:
                    raise ValueError('incomplete file '+filename)
                continue
            end = start+size-1
            request = Request('https://darus.uni-stuttgart.de/api/access/datafile/'+stem,
                              headers={'Range': f'bytes={start}-{end}'})
            with urlopen(request, timeout=120) as response:
                if (response.status != 206 or response.headers['Content-Range']
                        != f'bytes {start}-{end}/{count*STRIDE}'):
                    raise ValueError('unexpected range for '+filename)
                payload = response.read(size+1)
                if len(payload) != size:
                    raise ValueError('short read for '+filename)
            with path.open('xb') as output:
                output.write(payload)


def inputs(folder, stem):
    sub = np.arange(0, PREFIX//STRIDE, 8)
    if stem in FILES:
        with (folder/(stem+'.tf')).open('rb') as source:
            buf = source.read(PREFIX)
        if len(buf) != PREFIX:
            raise ValueError('need 48 MiB prefix')
        yield 'prefix', buf, sub
    parts = [(folder/f'part{stem}_{k:02d}.tf').read_bytes() for k in range(32)]
    if any(len(x) != 16*STRIDE for x in parts):
        raise ValueError('need 16 records per burst')
    whole = b''.join(parts)
    yield 'distributed', whole, np.arange(len(whole)//STRIDE)
    yield 'matched', whole, np.linspace(0, len(whole)//STRIDE-1, len(sub)).round().astype(int)


def evaluate(folder, holdout, controls=False):
    rows = []
    files = HOLDOUT if holdout else FILES
    for stem, group, buf, ids in ((s, *part) for s in files for part in inputs(folder, s)):
        time, pos, h, db = records(buf)
        xy = pos[ids, :2]
        span = np.max(np.linalg.norm(xy[:, None]-xy[None, :], axis=2))
        for j, axis in enumerate(RIGHT):
            pred = estimate(pos[ids], h[ids, j], db[ids, j], axis, controls)
            errors = {k: float(np.linalg.norm(v-CENTER[j])) for k, v in pred.items()}
            rows.append(dict(file=stem, group=group, sha256=hashlib.sha256(buf).hexdigest(), array=j+1,
                             n=len(time), used=len(ids), time_s=float(time[ids[-1]]-time[ids[0]]),
                             span_m=float(span),
                             arc_m=float(np.linalg.norm(np.diff(pos[ids, :2], axis=0), axis=1).sum()),
                             estimate=pred, error_m=errors))
            print(stem, group, j+1, errors, flush=True)
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--download', action='store_true', help='fetch missing DaRUS byte ranges')
    parser.add_argument('--holdout', action='store_true', help='evaluate nine separate tracks')
    parser.add_argument('--controls', action='store_true', help='report same-angle ablations')
    args = parser.parse_args()
    if args.download:
        download(args.folder, args.holdout)
    rows = run(args.folder, args.holdout, args.controls)
    args.out.write_text(json.dumps(rows, indent=2, allow_nan=False)+'\n')
