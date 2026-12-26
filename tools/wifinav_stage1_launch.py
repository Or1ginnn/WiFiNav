"""Co-rotate the finite launch lattice for paired rigid transforms of a scene.

This control resimulates the rotated mesh. Do not use the paired difference
to estimate uncertainty from independent path searches.
"""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import sys


def turn_components(x, y, z, quarter_turns):
    for _ in range(quarter_turns % 4):
        x, y = -y, x
    return x, y, z


@contextmanager
def launch_frame(quarter_turns):
    """Single-worker override on the version pinned by isolate_receivers()."""
    import mitsuba as mi
    from sionna.rt.path_solvers import sb_deterministic as sb
    from wifinav_v2_rebuild import SOLVER_SHA
    if sha256(Path(sb.__file__).read_bytes()).hexdigest() != SOLVER_SHA:
        raise RuntimeError("Unverified Sionna deterministic path generator")
    original = sb.spawn_ray_from_sources
    calls = []
    def spawn(*args, **kwargs):
        ray = original(*args, **kwargs)
        d = ray.d
        ray.d = mi.Vector3f(*turn_components(d.x, d.y, d.z, quarter_turns))
        calls.append(1)
        return ray
    if quarter_turns % 4:
        sb.spawn_ray_from_sources = spawn
    try:
        yield calls
    finally:
        sb.spawn_ray_from_sources = original


def main():
    import os
    import mitsuba as mi
    mi.set_variant(os.environ['WIFINAV_RAY_VARIANT'])
    from wifinav_joint_trace import main as trace
    if '--rotate' not in sys.argv or '--repair' in sys.argv:
        raise ValueError('use only on the rotated primary trace')
    with launch_frame(1) as calls:
        trace()
    print('co-rotated generator calls', len(calls))


if __name__ == '__main__':
    main()
