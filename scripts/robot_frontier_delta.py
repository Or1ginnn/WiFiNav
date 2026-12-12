"""Causal packet anchors. All geometry is forward/left in the robot reset frame."""
import numpy as np

METHODS = ("A", "B", "C", "CSI", "D")


def weighted_median(values, weights):
    rank = np.argsort(values, kind="stable")
    index = np.searchsorted(np.cumsum(weights[rank]), .5 * weights.sum())
    return float(values[rank[index]])


def consensus(values, weight):
    center = weighted_median(values, weight)
    return [center, np.average(values, weights=weight),
            np.average(np.abs(values - center), weights=weight)]


def radial(positions, ap):
    return np.maximum(1., np.linalg.norm(positions - ap, axis=-1))


class History:
    """Update packet reliability as later measurements arrive, never from frontier truth."""
    def __init__(self):
        self.good = []
        self.missing = []
        self.previous_ap = None
        self.last = -1

    def observe(self, t, pos, db, bearing, estimate):
        if t <= self.last or estimate["step"] != t:
            raise ValueError("Nonchronological observations or AP estimate")
        self.last = t
        pos = np.array(pos, dtype=float)
        if db is None:
            self.missing.append(pos)
        else:
            # Predictions for a newly reached position use the AP before this packet.
            if t >= 20 and self.good:
                points = np.array([a["pos"] for a in self.good])
                predicted = np.array([a["db"] for a in self.good], dtype=float)
                if self.previous_ap is not None:
                    predicted -= 20 * np.log10(radial(pos, self.previous_ap) /
                                               radial(points, self.previous_ap))
                for a, error, gap in zip(self.good, db - predicted,
                                         np.linalg.norm(points - pos, axis=1)):
                    if .15 <= gap <= 3:
                        a["residuals"].append(float(error))
            self.good.append(dict(t=t, pos=pos, db=db, bearing=bearing, residuals=[]))
        self.previous_ap = None if estimate["xy_m"] is None else np.asarray(estimate["xy_m"])
        self.confirmed = estimate["status"] == "confirmed"

    def frame(self, snapshot):
        if not self.good:
            return None
        self.pts = np.array([a["pos"] for a in self.good])
        self.db = np.array([a["db"] for a in self.good])
        self.bearings = np.array([a["bearing"] for a in self.good], float)
        # Shrink unreliable corrections toward zero with three pseudo-observations.
        past = [a["residuals"][-8:] for a in self.good]
        self.bias = np.array([np.clip(sum(e)/(len(e)+3), -8., 8.) for e in past])
        self.loss = np.array([(sum(map(abs, e))+21)/(len(e)+3) for e in past])
        self.snapshot = snapshot
        if self.previous_ap is not None:
            self.links = snapshot.paths(self.pts, self.previous_ap)
        return self

    def encode(self, xy):
        q = np.array(xy)
        d = np.linalg.norm(self.pts - q, axis=1)
        near = d.argmin()
        miss = min((np.linalg.norm(p - q) for p in self.missing), default=20.)
        # Repeated rotations at one cell should not outvote distinct measurements.
        _, inv, count = np.unique(np.rint(self.pts/.2), axis=0, return_inverse=True, return_counts=True)
        weight = 1 / ((.5+d)**2 * count[inv.reshape(-1)])
        a = consensus(self.db, weight)
        base_a = a[0]
        a += [self.db[near], self.db[-1], self.db.mean(), self.db.std(), d.min(), d[-1],
              miss, len(self.missing)/(len(self.good)+len(self.missing)),
              self.last-self.good[-1]["t"], len(count)]
        ap = self.previous_ap
        if ap is not None:
            dist = radial(self.pts, ap)
            new = radial(q, ap)
            change = -20 * np.log10(new/dist)
            angle = np.arctan2(*(ap-self.pts).T[::-1])
            direction = np.arctan2(*(ap-q)[::-1])
            agreement = np.cos(direction-angle)
            b_weight = weight * np.exp(agreement-1)
            # Give less weight to the distance correction for provisional coordinates.
            projected = self.db + change * (1. if self.confirmed else .5)
            b = a + [1., float(self.confirmed), new, dist[near], change[near],
                     agreement[near], np.average(agreement, weights=weight)]
            link = self.snapshot.paths(q[None], ap)[0]
            diff = link-self.links
        else:
            projected, b_weight = self.db, weight
            b = a + [0.] * 7
            link = np.zeros(3)
            diff = np.zeros((len(d), 3))
        b += consensus(projected, b_weight)
        base_b = b[-3]
        between = self.snapshot.paths(self.pts, q)
        c_weight = b_weight * np.exp(-between[:, 0]-between[:, 2]-abs(diff[:, 0])-abs(diff[:, 2]))
        c = b + [*link, *diff[near], *between[near], *np.average(diff, axis=0, weights=c_weight)]
        c += consensus(projected, c_weight)
        base_c = c[-3]
        usable = np.isfinite(self.bearings)
        alignment = np.zeros(len(d))
        if ap is not None:
            alignment[usable] = np.cos(self.bearings[usable]-angle[usable])
        stability = np.zeros(len(d))
        valid = np.flatnonzero(usable)
        if len(valid) >= 2:
            stability[valid[1:]] = np.cos(np.diff(self.bearings[valid]))
        radio_weight = c_weight * np.exp(.5*alignment+.25*stability)
        radio = c + [usable.mean(), alignment[near], stability[near],
                     np.average(alignment, weights=c_weight), np.average(stability, weights=c_weight)]
        radio += consensus(projected, radio_weight)
        updated_weight = radio_weight / (3+self.loss)
        updated = radio + [self.loss[near], self.bias[near], np.average(self.loss, weights=radio_weight)]
        updated += consensus(projected+self.bias, updated_weight)
        return {"A": (base_a, a), "B": (base_b, b), "C": (base_c, c),
                "CSI": (radio[-3], radio), "D": (updated[-3], updated)}
