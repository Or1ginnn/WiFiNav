"""Seeded distinct AP proposals and strict per-floor assignment."""
from hashlib import sha256
import json
import math

import numpy as np
from scipy.optimize import linear_sum_assignment


def location(xyz):
    """Use the XYZ coordinate rounded to millimetres as the physical site key."""
    if len(xyz) != 3 or not all(math.isfinite(v) for v in xyz):
        raise ValueError(f'invalid AP coordinate: {xyz!r}')
    return tuple(round(v * 1000) for v in xyz)


def reserve_random(floor, rows, ids, xyz, seed):
    """Pair the tasks with seeded random distinct mount points on this floor."""
    points = {}
    for j in sorted(range(len(ids)), key=lambda j: int(ids[j])):
        points.setdefault(location(xyz[j]), j)
    rows = [str(i) for i in rows]
    if len(rows) != len(set(rows)) or len(points) < len(rows):
        raise ValueError(f'{floor}: {len(rows)} tasks and {len(points)} distinct legal AP sites')

    def token(kind, key):
        return sha256(json.dumps([seed, floor, kind, key], separators=(',', ':')).encode()).digest()

    return {i: points[key] for i, key in zip(sorted(rows, key=lambda i: token('task', i)),
                                            sorted(points, key=lambda k: token('site', k)))}


def assign_unique(floor, options, *, known, meaningful, rank):
    """Preserve known compliance, then maximize material gains, then rank preferences.

    Disallow the old AP and duplicate coordinates even when no assignment is
    possible. A missing matching requires more candidates on the same tasks.
    """
    rows = sorted(options, key=int)
    choices = {}
    for i in rows:
        original, *candidates = options[i]
        old_position = location(original['site']['xyz'])
        ordered = sorted(candidates, key=lambda x: (rank(x, original), -int(x['site']['rank'])), reverse=True)
        by_site = {}
        for candidate in ordered:
            key = location(candidate['site']['xyz'])
            if key != old_position and (not known(original) or known(candidate)):
                by_site.setdefault(key, candidate)
        choices[i] = by_site
    keys = sorted({key for row in choices.values() for key in row})
    columns = {key: j for j, key in enumerate(keys)}
    n = len(rows)
    if len(keys) < n:
        raise ValueError(f'{floor}: {n} tasks have only {len(keys)} eligible distinct AP sites; expand candidates')
    # One extra material case outranks every possible change in ordinal preference.
    material_weight = 1 + n * max((len(v) for v in choices.values()), default=0)
    cost = np.full((n, len(keys)), np.inf)
    for j, i in enumerate(rows):
        for ordinal, (key, candidate) in enumerate(choices[i].items()):
            cost[j, columns[key]] = ordinal + material_weight * (not meaningful(candidate))
    try:
        left, right = linear_sum_assignment(cost)
    except ValueError as exc:
        sparse = [i for i in rows if len(choices[i]) < 2]
        raise ValueError(f'{floor}: no complete distinct AP matching that preserves known compliance; '
                         f'{n} tasks, {len(keys)} eligible sites, tasks with fewer than two choices: {sparse}') from exc
    if len(left) != n:
        raise ValueError(f'{floor}: incomplete AP assignment ({len(left)}/{n})')
    return {rows[i]: choices[rows[i]][keys[j]] for i, j in zip(left, right)}
