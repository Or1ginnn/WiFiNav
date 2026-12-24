"""Isolated AX210 target waveform. Never enters the frozen AP47 solver."""
import json
from pathlib import Path

import numpy as np

from wifinav_channel import C


CONFIG = Path(__file__).resolve().parents[1]/"configs/wireless/go2_ax210_vht80_pilot.json"


def profile():
    return json.loads(CONFIG.read_text())


def tones(p, indices=None):
    """Physical occupied bins or an explicit measured subset in the given order."""
    if p != profile():
        raise ValueError("Unexpected pilot profile")
    allowed = np.concatenate([np.arange(lo, hi+1) for lo, hi in p["active_ranges_inclusive"]])
    if indices is None:
        return allowed
    ix = np.asarray(indices)
    if (ix.ndim != 1 or not len(ix) or ix.dtype.kind not in "iu" or
            len(np.unique(ix)) != len(ix) or not np.isin(ix, allowed).all()):
        raise ValueError("Invalid occupied subcarrier selection")
    return ix


def response(p, rays, yaw_rad, indices=None, clock_s=0.):
    """Clean relative CFR from passband Paths.a, ordered [rx, sts, tone].

    yaw is the angle of the left-to-right baseline in GLB's horizontal plane.
    Both gain and delay must be for this profile's actual carrier. Polarity of
    the baseline and inter-chain offsets must be calibrated on the robot.
    """
    bins = tones(p, indices)
    if not rays:
        return None
    gains = np.array([complex(r["real"], r["imag"]) for r in rays])
    tau = np.array([r["tau"] for r in rays], dtype=float)
    theta = np.array([r["theta"] for r in rays])
    phi = np.array([r["phi"] for r in rays])
    if not np.isfinite(np.r_[gains, tau, theta, phi, yaw_rad, clock_s]).all() or (tau < 0).any():
        raise ValueError("Nonphysical input")
    f = bins * (p["bandwidth_hz"]/p["fft_size"])
    projected = np.sin(theta)*np.cos(phi-yaw_rad)
    arrival = p["baseline_m"] * np.array([-.5, .5])[:, None] * projected[None, :] / C
    delay = tau[None, :] - arrival
    # Include carrier exactly once. A packet-wide timing offset affects only
    # the subcarrier phase ramp. Apply steering at each physical frequency.
    base = gains[None, :] * np.exp(-2j*np.pi*p["center_hz"]*delay)
    phase = np.exp(-2j*np.pi*(delay[:, :, None]+clock_s)*f[None, None, :])
    return np.einsum("rp,rpk->rk", base, phase)[:, None, :]


def receiver(p, rays, yaw_rad):
    """Power proxies for the same ideal channel, before device/packet effects."""
    h = response(p, rays, yaw_rad)
    if h is None:
        return None
    linear = np.mean(abs(h)**2, axis=(1,2))
    if not (np.all(np.isfinite(linear)) and np.all(linear > 0)):
        raise ValueError("Invalid receiver power")
    return dict(csi=h, per_chain_dbm=p["tx_dbm"]+10*np.log10(linear),
                mean_dbm=p["tx_dbm"]+10*np.log10(linear.mean()))


def simulate_scan(data):
    p = profile()
    if (data["profile"] != p or data["site"] != "bCPU9suPUw9.L1.42"
            or data["budget"] != 200000 or data["turns"] not in (0, 1)):
        raise ValueError("Source or RF configuration mismatch")
    coords = [(290, z) for z in range(90,150)] + [(x,200) for x in range(290,308)]
    if [tuple(s["ij"]) for s in data["samples"]] != coords:
        raise ValueError("Scan alignment mismatch")
    yaw = np.pi/2*data["turns"]
    n = len(coords)
    csi = np.full((n, 2, 1, len(tones(p))), np.nan+1j*np.nan, complex)
    power = np.full(n, np.nan)
    chain = np.full((n, 2), np.nan)
    for i, sample in enumerate(data["samples"]):
        reading = receiver(p, sample["rays"], yaw)
        if reading is not None:
            csi[i] = reading["csi"]
            power[i] = reading["mean_dbm"]
            chain[i] = reading["per_chain_dbm"]
    return dict(ij=np.array(coords), valid=np.isfinite(power), mean_dbm=power,
                per_chain_dbm=chain, csi=csi, bins=tones(p), baseline_yaw_rad=yaw,
                profile=json.dumps(p, sort_keys=True), source_field=data["source_field"])
