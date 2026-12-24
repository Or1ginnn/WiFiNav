"""Inspect the pinned CSIKit examples only. No payloads or MACs are exported."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys

import numpy as np


def records(data):
    """PicoScenes frame v1, RxSBasic v3 and Intel MVM CSI v4."""
    pos = 0
    while pos < len(data):
        length, magic, version, count = struct.unpack_from("<IIHB", data, pos)
        end = pos + 4 + length
        if magic != 0x20150315 or version != 1 or end > len(data) or length < 7:
            raise ValueError("unexpected frame header")
        pos += 11
        parts = {}
        for _ in range(count):
            size, n = struct.unpack_from("<IB", data, pos)
            start = pos + 5 + n
            if pos + 4 + size > end or size < 3+n:
                raise ValueError("segment length mismatch")
            name = data[pos+5:start].rstrip(b"\0")
            if name in (b"RxSBasic", b"CSI"):
                if name in parts:
                    raise ValueError("ambiguous segment")
                parts[name] = (struct.unpack_from("<H", data, start)[0],
                               data[start+2:pos+4+size])
            pos += 4 + size
        pos = end  # skip the remaining MPDU
        bv, basic = parts[b"RxSBasic"]
        cv, csi = parts[b"CSI"]
        if (bv, cv) != (3, 4):
            raise ValueError("unsupported versions")
        dev, ts, fc, _, _, fmt, bw, _, _, sts, _, rx, _, _, _, rssi, r1, r2, _ = (
            struct.unpack("<HQHHHBHH6B5b", basic))
        head = struct.Struct("<HBbHQQIHBBBHBhI")
        unit, _, pf, cbw, hz, _, step, tones, ns, nr, _, ncsi, _, _, size = head.unpack_from(csi)
        if (dev, fmt, bw, fc*10**6, sts, rx) != (unit, pf, cbw, hz, ns, nr):
            raise ValueError("inconsistent metadata")
        if (dev, ns, nr, ncsi) != (0x2100, 1, 2, 1) or step != 312500:
            raise ValueError("unexpected hardware or waveform")
        if head.size+size != len(csi) or size != 4*nr*ns*tones or not tones:
            raise ValueError("bad CSI length")
        iq = np.frombuffer(csi, "<i2", offset=head.size).reshape(nr, ns, tones, 2)
        yield (fc, fmt, bw, tones), ts, (rssi, r1, r2), iq


def audit(path):
    data = path.read_bytes()
    counts = Counter()
    missing = Counter()
    both, stamps, signal = 0, [], []
    for key, ts, levels, iq in records(data):
        name = "/".join(map(str, key))
        counts[name] += 1
        if ts == 0:
            missing[name] += 1
        both += int(np.any(iq != 0, axis=(1, 2, 3)).all() and
                    all(-127 <= r <= 0 for r in levels))
        stamps.append(ts)
        signal.append(levels)
    if not signal:
        raise ValueError("no records")
    return dict(name=path.name, sha256=hashlib.sha256(data).hexdigest(),
                rows=len(signal), types=counts, zero_timestamp=missing, two_rx_and_rssi=both,
                unique_nonzero_timestamps=len(set(stamps)-{0}),
                rssi_min=np.min(signal,axis=0).tolist(), rssi_max=np.max(signal,axis=0).tolist())


def audit_feit(path):
    """Inspect declared shape and presence of two raw strength fields only."""
    data = path.read_bytes()
    p, n = 0, 0
    while p < len(data):
        size, = struct.unpack_from("<I", data, p)
        nr, nt = struct.unpack_from("<BB", data, p+46)
        k, = struct.unpack_from("<I", data, p+52)
        r = struct.unpack_from("<II", data, p+60)
        if (nr, nt, k) != (2, 1, 242) or size != 4*nr*nt*k or min(r) == 0:
            raise ValueError("unexpected FeitCSI example")
        p += 272 + size
        n += 1
    if not n or p != len(data):
        raise ValueError("truncated example")
    return dict(rows=n, sha256=hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    base = Path(sys.argv[1])
    files = [base/"intel"/f"rx_7_211206_{t}.csi" for t in ("160817", "160935")]
    print(json.dumps(dict(pico=[audit(p) for p in files],
                          feit=audit_feit(base/"feitcsi/VHT80_5500.csi")), indent=2))
