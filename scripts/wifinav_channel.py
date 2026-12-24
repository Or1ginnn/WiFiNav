"""Sionna RT 2.2 passband rays -> per-ray complex OFDM taps for WiFiNav."""
import numpy as np

MODEL = "sionna22-carrier-v1"
C = 299792458.
FREQUENCY = 5.54e9
WAVELENGTH = C / FREQUENCY
FREQUENCIES = (np.arange(64) - 31.5) * 1.25e6
TX_DBM = 15.


def passband_taps(gains, delays, *, timing=0.):
    """Return [path, tone] before array steering. Use Paths.a, never Paths.cir.

    Only the physical per-path delay contributes to carrier rotation. The
    packet clock shifts baseband tones together across all receive antennas.
    Keep delay arithmetic in float64, including the addition of clock error.
    """
    tau = np.asarray(delays, dtype=np.float64)
    a = np.asarray(gains, dtype=np.complex128)
    if tau.ndim != 1 or a.shape != tau.shape:
        raise ValueError("Expected matching one-dimensional path arrays")
    # Sionna uses negative delays to pad unused paths. Filter before synthesis.
    if (not np.isfinite(tau).all() or (tau < 0).any() or
            not np.isfinite(a).all() or not np.isfinite(timing)):
        raise ValueError("Invalid physical delay, path gain or packet clock")
    baseband = a * np.exp(-2j * np.pi * FREQUENCY * tau)
    return baseband[:, None] * np.exp(-2j * np.pi * (tau[:, None] + timing) * FREQUENCIES)
