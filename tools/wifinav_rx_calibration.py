"""Phase-only two-port calibration. Reference must be independent of localization."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class Layout:
    # Include card, cables, boot/tuning session, firmware, PHY and port order.
    setup: str
    center_hz: int
    bandwidth_hz: int
    bins: tuple
    spacing_hz: int = 312500

    def __post_init__(self):
        if (not self.setup or min(self.center_hz, self.bandwidth_hz, self.spacing_hz) <= 0
                or not isinstance(self.bins, tuple) or not self.bins
                or len(set(self.bins)) != len(self.bins)
                or max(abs(np.array(self.bins)))*self.spacing_hz > self.bandwidth_hz/2):
            raise ValueError('invalid hardware layout')


def relative(h, layout):
    h = np.asarray(h, complex)
    if (h.ndim != 3 or h.shape[1:] != (2, len(layout.bins)) or len(h) == 0
            or not np.isfinite(h).all()):
        raise ValueError('expected finite paired CSI for one transmit stream')
    z = h[:, 1]*h[:, 0].conj()
    return np.divide(z, abs(z), out=np.zeros_like(z), where=abs(z) > 0)


def quantiles(x):
    x = np.asarray(x)
    if not x.size or not np.isfinite(x).all():
        raise ValueError('no finite observations')
    return dict(n=x.size, median=float(np.median(x)), p95=float(np.percentile(x, 95)),
                mean=float(np.mean(x)), maximum=float(np.max(x)))


def residual(z):
    return quantiles(abs(np.rad2deg(np.angle(z[z != 0]))))


@dataclass(frozen=True)
class Profile:
    layout: Layout
    response: np.ndarray
    r: np.ndarray
    r2: np.ndarray
    counts: np.ndarray

    def stable(self):
        # Conservative engineering gate, not a fitted AX210 specification.
        return bool(np.all((self.counts >= 32) & (self.r >= .9)))

    def apply(self, h, layout, *, simulate=False):
        if self.layout != layout or not self.stable():
            raise ValueError('different session/layout or unreliable reference')
        return rotate(h, self.response if simulate else self.response.conj())


def rotate(h, phasor):
    out = np.array(h, complex, copy=True)
    if (out.ndim != 3 or out.shape[1:] != (2, len(phasor)) or not np.isfinite(out).all()
            or not np.allclose(abs(phasor), 1., atol=1e-7, rtol=0)):
        raise ValueError('invalid phase-only response')
    out[:, 1] *= phasor
    return out


def fit_reference(h, layout, *, known_phase_rad):
    """Estimate RX1 relative to RX0, after de-embedding a known reference fixture.

    Zero means assuming equal paths, so any residual cable mismatch then belongs
    to the fitted profile. Never fit on ordinary unknown over-air channels.
    """
    known = np.asarray(known_phase_rad, float)
    if known.shape != (len(layout.bins),) or not np.isfinite(known).all():
        raise ValueError('require a known differential phase per tone')
    z = relative(h, layout)*np.exp(-1j*known)
    n = (z != 0).sum(axis=0)
    if np.any(n == 0):
        raise ValueError('no usable reference on some tones')
    m = z.sum(axis=0)/n
    return Profile(layout, np.exp(1j*np.angle(m)), abs(m), abs((z*z).sum(axis=0)/n), n)


def simulate_reference_noise(h, layout, profile, reference, rng, *, polarity=None):
    """Sample whole residual spectra from one stable hardware state.

    Phase-only iid packet bootstrap. Does not model the occurrence of state
    changes. The caller must supply a matched, equal-input calibration block
    and can pass an explicit measured or synthetic +/-1 state sequence.
    """
    noise = relative(profile.apply(reference, layout), layout)
    if np.any(noise == 0) or np.any(noise.mean(axis=1).real < 0):
        raise ValueError('need a single state with complete paired tones')
    result = profile.apply(h, layout, simulate=True)
    result[:, 1] *= noise[rng.integers(len(noise), size=len(result))]
    if polarity is not None:
        state = np.asarray(polarity)
        if state.shape != (len(result),) or not np.isin(state, [-1, 1]).all():
            raise ValueError('need one polarity per packet')
        result[:, 1] *= state[:, None]
    return result
