"""Consolidate duplicate specular rays and check agreement across CSI observations."""

import math

import numpy as np

# Approximately one fifth of a wavelength at 5.54 GHz. Treat these near-
# coincident structural hits as one specular contribution in this proxy.
VERTEX_TOLERANCE_M = .01
DIRECTION_TOLERANCE = .12
MIN_AGREEMENT = .55
AMBIGUITY_DISTANCE_M = 2.
MIN_SUPPORT_DISTINCT_M = .60
MIN_SCORE_GAP = .06


def unique_rays(interactions, vertices, delays, reflected):
    """Keep one specular contribution per resolved sequence of reflection points."""
    keep = np.ones(len(delays), dtype=bool)
    representatives = {}
    for i in np.flatnonzero(reflected)[np.argsort(delays[reflected], kind="stable")]:
        sequence = tuple(interactions[:, i])
        points = vertices[interactions[:, i] != 0, i]
        alternatives = representatives.setdefault(sequence, [])
        if any(np.all(np.linalg.norm(points - other, axis=1) <= VERTEX_TOLERANCE_M)
               for other in alternatives):
            keep[i] = False
        else:
            alternatives.append(points)
    return keep


def fit_planar(positions, offsets, packets, bounds):
    """Return a coordinate only if several separated observations support it."""
    from audit_objectnav_ap_grid import search_grid
    from audit_objectnav_ap_receiver import WAVELENGTH, covariance

    observed = [(pos, antenna, covariance(packet[1])) for pos, antenna, packet in
                zip(positions, offsets, packets, strict=True) if packet is not None]
    observed = [(pos, antenna, corr) for pos, antenna, corr in observed if corr is not None]
    if len(observed) < 3:
        return None, {"status": "insufficient_angle_observations", "views": len(observed)}

    def residuals(candidates):
        per_view = []
        for pos, antenna, corr in observed:
            delta = candidates - pos
            planar = delta / np.sqrt(np.sum(delta**2, axis=1) + 1.)[:, None]
            wave = np.exp((2j * np.pi / WAVELENGTH) * (planar @ antenna.T))
            fit = np.sum(wave.conj() * (wave @ corr.T), axis=1).real / wave.shape[1]
            per_view.append(np.clip(1. - fit, 0., 1.))
        return np.column_stack(per_view)

    def robust_cost(candidates):
        relative = np.minimum(residuals(candidates) / DIRECTION_TOLERANCE, 1.)
        return (relative * (2. - relative)).mean(axis=1)

    proposal, loss, _ = search_grid(bounds, robust_cost)
    supported = residuals(proposal[None, :])[0] < DIRECTION_TOLERANCE
    supporters = np.asarray([pos for (pos, _, _), good in zip(observed, supported, strict=True) if good])
    span = float(np.linalg.norm(np.ptp(supporters, axis=0))) if len(supporters) else 0.

    def competing_cost(candidates):
        costs = robust_cost(candidates)
        costs[np.linalg.norm(candidates - proposal, axis=1) < AMBIGUITY_DISTANCE_M] = np.inf
        return costs

    _, alternative_loss, _ = search_grid(bounds, competing_cost)
    gap = float(alternative_loss - loss)
    adequate = (len(supporters) >= max(3, math.ceil(MIN_AGREEMENT * len(observed)))
                and span >= MIN_SUPPORT_DISTINCT_M and gap >= MIN_SCORE_GAP)
    return proposal.tolist() if adequate else None, {
        "status": "estimated" if adequate else "low_confidence",
        "views": len(observed), "support": len(supporters), "support_span_m": span,
        "score_gap": gap if math.isfinite(gap) else None,
        "proposal_xy": proposal.tolist(),
    }


def localize(positions, offsets, packets, bounds):
    """Historical Sionna XY fitter with a Habitat XZ diagnostic field."""
    point, evidence = fit_planar(positions, offsets, packets, bounds)
    proposal = evidence.pop("proposal_xy", None)
    if proposal is not None:
        evidence["proposal_xz"] = [proposal[0], -proposal[1]]
    return point, evidence


def select_ap_position(confirmed, evidence):
    """Use a retained position or the current best CSI candidate with its status."""
    if confirmed["point_xz"] is not None:
        return {"point_xz": confirmed["point_xz"], "status": "confirmed"}
    proposal = evidence.get("proposal_xz")
    if proposal is not None:
        return {"point_xz": proposal, "status": "provisional"}
    return {"point_xz": None, "status": "unavailable"}


class APTrack:
    """Preserve a confirmed position for one fixed transmitter in one episode."""

    AGREEMENT_M = .50
    # A retained coordinate needs a stronger margin or broader support than
    # a one-prefix fit. Normalize to twice the one-fit margin at six supports.
    MIN_CONFIRMATION_SCORE = 2 * MIN_SCORE_GAP * math.sqrt(6)

    def __init__(self):
        self._best = None
        self._previous_fit = None
        self._last_step = -1
        self._views = 0

    def update(self, step, point_xz, evidence):
        """Apply one cumulative-prefix fit and expose its accepted position's age."""
        views = evidence["views"]
        if step <= self._last_step or views < self._views:
            raise ValueError("AP tracking requires chronological cumulative observations")
        self._last_step = step
        if views > self._views:
            self._views = views
            candidate = None
            if evidence["status"] == "estimated" and point_xz is not None:
                candidate = {"point_xz": tuple(point_xz), "source_step": step, "source_views": views,
                             "source_support": evidence["support"], "source_score_gap": evidence["score_gap"],
                             "source_strength": evidence["score_gap"] * math.sqrt(evidence["support"])}
            previous = self._previous_fit
            if (candidate is not None and previous is not None
                    and candidate["source_strength"] >= self.MIN_CONFIRMATION_SCORE
                    and candidate["source_support"] > previous["source_support"]
                    and math.dist(candidate["point_xz"], previous["point_xz"]) <= self.AGREEMENT_M
                    and (self._best is None
                         or (candidate["source_strength"] > self._best["source_strength"]
                             and candidate["source_support"] >= self._best["source_support"]))):
                self._best = candidate
            self._previous_fit = candidate

        if self._best is None:
            return {"point_xz": None, "source_step": None, "status": "awaiting_confirmation"}
        return {**self._best, "status": "confirmed" if self._best["source_step"] == step else "retained",
                "age_steps": step - self._best["source_step"]}
