"""Exercise both offline input paths on the same causal VLFM records, without training."""
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
from wifinav_native_inputs import native_frames
from pilot_robot_frontier_train import features, observed_link
from pilot_robot_frontier_transformer import Snapshot
from wifinav_collect import check, WARMUP


def run(folder):
    counts = Counter()
    for step, robot, view, history in native_frames(folder):
        check(len(history) == step+1 and history[-1][0] == step, "Wrong prefix")
        check(np.allclose(history[-1][1],robot), "Receiver and robot pose mismatch")
        counts["frames"] += 1
        if step < WARMUP:
            continue
        snapshot = Snapshot(view)
        for point in view["frontier_xy"]:
            query = np.asarray(point)
            plane, _, nearest, _ = features(query, robot, view, history, step)
            check(np.isfinite(plane).all(), "Nonfinite feature")
            # Use only the observed robot-to-frontier segment, with no AP or future packets.
            check(np.allclose(snapshot.paths([robot],query)[0],observed_link(robot,query,view)),
                  "Readers disagree on visibility")
            counts["post_warmup_queries"] += 1
            counts["no_packet"] += int(nearest is None)
    return counts


if __name__ == "__main__":
    tasks = sorted((Path(sys.argv[1])/"tasks").iterdir())
    total = Counter()
    for task in tasks:
        total.update(run(task))
    print(json.dumps(dict(tasks=len(tasks),**total)))
