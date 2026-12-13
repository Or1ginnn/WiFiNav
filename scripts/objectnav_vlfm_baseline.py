"""Connect frozen upstream VLFM to the WiFiNav RGB-D development runner."""
from base64 import b64encode
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys

import numpy as np


VLFM_REVISION = "584ed56008754fde7997d904983607def8328322"
POLICY_ACTIONS = ("stop", "move_forward", "turn_left", "turn_right")
GOALS = ("chair", "bed", "plant", "toilet", "tv_monitor", "sofa")
DEFAULT_CAMERA = {"width": 640, "height": 480, "hfov": 90., "height_m": .88,
                  "depth_min_m": 0., "depth_max_m": 10.}


def normalize_depth(depth, minimum, maximum):
    distance = np.nan_to_num(depth, nan=maximum, posinf=maximum, neginf=minimum)
    return ((np.clip(distance, minimum, maximum) - minimum) / (maximum - minimum)).astype(np.float32)


NATIVE_STRIDE = 3


def native_sample(step, cache, mapper, *, force_map=False):
    """Copy the policy's current observation before the upstream cache is cleared."""
    pose = [*map(float, cache["robot_xy"]), float(cache["robot_heading"])]
    if not np.isfinite(pose).all() or len(pose) != 3:
        raise ValueError("Invalid VLFM pose")
    if step % NATIVE_STRIDE and not force_map:
        return step, pose, None
    points = np.asarray(cache["frontier_sensor"]).reshape(-1, 2)
    if not np.array_equal(points, np.asarray(mapper.frontiers).reshape(-1, 2)):
        raise ValueError("Frontiers differ from the policy map")
    # Crop only for serialization. Include raw frontier centers even outside explored cells.
    rows, cols = np.nonzero(mapper.explored_area | mapper._map)
    anchors = mapper._xy_to_px(np.vstack((pose[:2], points)))
    cols = np.r_[cols, anchors[:,0]]
    rows = np.r_[rows, anchors[:,1]]
    r, c = int(rows.min()), int(cols.min())
    h, w = mapper._map.shape
    if r < 0 or c < 0 or rows.max() >= h or cols.max() >= w:
        raise ValueError("Native coordinates outside VLFM map")
    box = np.s_[r:int(rows.max())+1,c:int(cols.max())+1]
    state = np.where(mapper._map[box], 2, mapper.explored_area[box]).astype(np.uint8)
    origin, right, down = mapper._px_to_xy(np.array([[c,r],[c+1,r],[c,r+1]]))
    view = dict(shape=list(state.shape), state_b64=b64encode(state.tobytes()).decode(),
                first_center_xy=origin.tolist(), column_step_xy=(right-origin).tolist(),
                row_step_xy=(down-origin).tolist(), step_m=1./mapper.pixels_per_meter,
                known_free=int((state == 1).sum()), known_obstacle=int((state == 2).sum()),
                frontier_xy=points.tolist(), heading=pose[2])
    return step, pose, view


class VLFM:
    """One isolated policy subprocess per episode."""

    requires_rgb = True

    def __init__(self, camera=None, *, rssi_frontiers=False, rssi_diagnostics=False,
                 frontier_rssi=None, frontier_risk=None, capture_native=False):
        if sum((rssi_frontiers, frontier_rssi is not None, frontier_risk is not None)) > 1:
            raise ValueError("Choose one RSSI source for frontier decisions")
        self.capture_native = capture_native
        self.camera = camera
        self.rssi_frontiers = rssi_frontiers
        self.rssi_diagnostics = rssi_diagnostics
        self.frontier_rssi = frontier_rssi
        self.frontier_risk = frontier_risk

    @staticmethod
    def metadata(camera=None):
        path = Path(os.environ["WIFINAV_VLFM_POINTNAV"])
        receipt = Path(os.environ["WIFINAV_VLFM_RECEIPT"])
        sensor = {"width": 640, "height": 480, "hfov": 90., "height_m": .88,
                  "normalized_depth_max_m": DEFAULT_CAMERA["depth_max_m"]}
        if camera is not None:
            sensor.update({key: camera[key] for key in ("width", "height", "hfov", "height_m")})
            sensor["normalized_depth_min_m"] = camera["depth_min_m"]
            sensor["normalized_depth_max_m"] = camera["depth_max_m"]
        return {
            "policy_revision": VLFM_REVISION,
            "pointnav_sha256": sha256(path.read_bytes()).hexdigest(),
            "model_receipt_sha256": sha256(receipt.read_bytes()).hexdigest(),
            "policy_interpreter": os.environ["WIFINAV_VLFM_PYTHON"],
            "sensor": sensor,
        }

    def reset(self):
        env = {**os.environ, "PYTHONPATH": os.environ["WIFINAV_VLFM_PYTHONPATH"]}
        command = [env["WIFINAV_VLFM_PYTHON"], __file__]
        if (self.capture_native or self.camera is not None or self.rssi_frontiers or self.rssi_diagnostics
                or self.frontier_rssi is not None or self.frontier_risk is not None):
            command.append(json.dumps(self.camera if self.camera is not None else DEFAULT_CAMERA))
        self.native_samples = []
        if self.capture_native:
            command.append("--capture-native")
        if self.rssi_frontiers:
            command.append("--rssi-frontiers")
        if self.rssi_diagnostics:
            command.append("--rssi-diagnostics")
        if self.frontier_rssi is not None:
            command.append("--frontier-oracle")
        if self.frontier_risk is not None:
            command.append("--frontier-risk")
        self.radio_events = []
        self.radio_decisions = []
        self.pointnav_targets = []
        self.steps = 0
        self.process = subprocess.Popen(
            command,
            cwd=env["WIFINAV_VLFM_WORKDIR"], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )

    def act(self, obs):
        if obs.rgb is None:
            raise ValueError("VLFM requires a rendered RGB observation")
        if obs.rssi_dbm is not None and not self.rssi_frontiers:
            raise ValueError("The VLFM baseline is frozen in the NoSignal track")
        payload = (GOALS.index(obs.category), np.ascontiguousarray(obs.rgb[:, :, :3]),
                   obs.depth_m, obs.x, obs.z, obs.yaw)
        if self.rssi_frontiers:
            payload += (obs.rssi_dbm,)
        try:
            # This pipe is exclusively between the evaluation process and
            # its own local worker. No network request can supply a frame.
            pickle.dump(payload, self.process.stdin, protocol=5)
            self.process.stdin.flush()
            response = pickle.load(self.process.stdout)
            lookup = self.frontier_rssi if self.frontier_risk is None else self.frontier_risk
            if lookup is not None and response[0] == "frontier_rssi":
                _, robot_xy, points = response
                readings = lookup(robot_xy, points)
                pickle.dump(readings, self.process.stdin, protocol=5)
                self.process.stdin.flush()
                response = pickle.load(self.process.stdout)
            action, self.target_observation = response
        except (BrokenPipeError, EOFError) as error:
            raise RuntimeError(f"VLFM worker closed early, status {self.process.poll()}") from error
        if action not in range(len(POLICY_ACTIONS)):
            raise ValueError(f"Unsupported upstream action {action}")
        if self.capture_native:
            sample = self.target_observation.pop("native_sample")
            if sample[0] != self.steps:
                raise ValueError("VLFM observation step mismatch")
            self.native_samples.append(sample)
        event = self.target_observation.pop("radio_event", None)
        if event is not None:
            self.radio_events.append({"step": self.steps, **event})
        decision = self.target_observation.pop("radio_decision", None)
        if decision is not None:
            self.radio_decisions.append({"step": self.steps, "current_dbm": obs.rssi_dbm, **decision})
        target = self.target_observation.pop("pointnav_target", None)
        if target is not None:
            self.pointnav_targets.append({"step": self.steps, **target})
        self.steps += 1
        return POLICY_ACTIONS[action]

    def close(self):
        process = getattr(self, "process", None)
        if process is None:
            return
        process.stdin.close()
        process.stdout.close()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def worker(camera, *, capture_native=False, rssi_frontiers=False, rssi_diagnostics=False, frontier_rssi=None, frontier_risk=None):
    import torch
    from habitat_baselines.common.tensor_dict import TensorDict
    from vlfm.policy.habitat_policies import HabitatITMPolicyV2, VLFMConfig

    policy_type = HabitatITMPolicyV2
    diagnostics = rssi_diagnostics or frontier_risk is not None
    if rssi_frontiers or diagnostics or frontier_rssi is not None:
        from objectnav_vlfm_rssi import (
            CANDIDATES, MAX_VISUAL_GAP, DeferredFrontierHistory, SignalFrontiers,
            promotion_evidence, promotion_index, safer_frontier,
        )

        class RSSIFrontierPolicy(HabitatITMPolicyV2):
            def _pointnav(self, goal, stop=False):
                if rssi_diagnostics and stop:
                    self.pointnav_target = {
                        "target_xy": list(map(float, goal)),
                        "robot_xy": list(map(float, self._observations_cache["robot_xy"])),
                        "stop_radius_m": float(self._pointnav_stop_radius),
                    }
                return super()._pointnav(goal, stop=stop)

            def _explore(self, observations):
                action = super()._explore(observations)
                if diagnostics and self.radio_decision is None:
                    self.radio_decision = {"candidates": [], "selected_xy": None, "promoted_index": None}
                return action

            def _sort_frontiers_by_value(self, observations, frontiers):
                points, values = super()._sort_frontiers_by_value(observations, frontiers)
                suggested = None
                robot_xy = list(map(float, self._observations_cache["robot_xy"]))
                candidates = [{"xy": list(map(float, point)), "visual_score": float(value)}
                              for point, value in zip(points[:CANDIDATES], values[:CANDIDATES])]
                if rssi_frontiers:
                    suggested = self.radio.promote(points, values)
                    if rssi_diagnostics:
                        candidates = self.radio.describe(points, values)
                elif frontier_rssi is not None:
                    readings = frontier_rssi(robot_xy, [c["xy"] for c in candidates])
                    if len(readings) != len(candidates):
                        raise ValueError("Expected one oracle reply per queried frontier")
                    for candidate, reading in zip(candidates, readings):
                        candidate["oracle_dbm"] = reading
                    index = promotion_index(values, readings.__getitem__)
                    if index is not None:
                        suggested = index, promotion_evidence(points, index, readings[0], readings[index])
                if diagnostics:
                    self.radio_decision = {
                        "robot_xy": robot_xy,
                        "candidates": candidates,
                        "promoted_index": suggested[0] if suggested is not None else None,
                    }
                if suggested is None:
                    return points, values
                index, self.radio_event = suggested
                order = [index, *range(index), *range(index + 1, len(points))]
                return points[order], [values[i] for i in order]

            def _get_best_frontier(self, observations, frontiers):
                if frontier_risk is None:
                    point, value = super()._get_best_frontier(observations, frontiers)
                else:
                    history = DeferredFrontierHistory(self._acyclic_enforcer)
                    self._acyclic_enforcer = history
                    try:
                        point, value = super()._get_best_frontier(observations, frontiers)
                    finally:
                        self._acyclic_enforcer = history.tracker
                    point, value = self._consider_route_risk(point, value, history)
                    history.commit(point)
                    self._last_frontier, self._last_value = point, value
                if diagnostics:
                    self.radio_decision["selected_xy"] = list(map(float, point))
                if self.radio_event is not None:
                    self.radio_event["selected_xy"] = list(map(float, point))
                return point, value

            def _consider_route_risk(self, point, value, history):
                robot_xy, values = history.context
                original = list(map(float, point))
                decision = self.radio_decision
                alternatives = [c for c in decision["candidates"]
                                if c["xy"] != original and value - c["visual_score"] <= MAX_VISUAL_GAP
                                and not history.check_cyclic(robot_xy, np.asarray(c["xy"]), values)]
                decision["upstream_selected_xy"] = original
                if not alternatives:
                    return point, value
                points = [original, *[c["xy"] for c in alternatives]]
                readings = frontier_risk(decision["robot_xy"], points)
                if len(readings) != len(points):
                    raise ValueError("Expected one route assessment per queried frontier")
                decision["route_options"] = [dict(xy=xy, assessment=risk) for xy, risk in zip(points, readings)]
                index = safer_frontier(readings)
                if index is None:
                    return point, value
                self.radio_event = {**promotion_evidence(points, index, readings[0]["endpoint_dbm"],
                                                         readings[index]["endpoint_dbm"]),
                                    "original_route": readings[0], "promoted_route": readings[index]}
                return np.asarray(points[index]), alternatives[index-1]["visual_score"]

        policy_type = RSSIFrontierPolicy

    if capture_native:
        class RecordingPolicy(policy_type):
            def _get_policy_info(self, detections):
                info = super()._get_policy_info(detections)
                self.sample = native_sample(self._num_steps, self._observations_cache, self._obstacle_map)
                return info

        policy_type = RecordingPolicy

    torch.manual_seed(0)
    config = VLFMConfig()
    config.pointnav_policy_path = os.environ["WIFINAV_VLFM_POINTNAV"]
    kwargs = {field: getattr(config, field) for field in config.kwaarg_names}
    minimum, maximum = camera["depth_min_m"], camera["depth_max_m"]
    policy = policy_type(camera_height=camera["height_m"], min_depth=minimum, max_depth=maximum,
                               camera_fov=camera["hfov"], image_width=camera["width"],
                               visualize=False, compute_frontiers=True, **kwargs)
    if rssi_frontiers:
        policy.radio = SignalFrontiers()
    hidden = None
    previous = torch.zeros((1, 1), dtype=torch.long, device="cuda")
    masks = torch.zeros((1, 1), dtype=torch.bool, device="cuda")
    while True:
        try:
            payload = pickle.load(sys.stdin.buffer)
        except EOFError:
            return
        goal, rgb, depth, x, z, yaw = payload[:6]
        if rssi_frontiers:
            # GPS is [-z, x]; HabitatMixin flips its second axis for the map.
            policy.radio.observe((-z, -x), payload[6])
        if rssi_frontiers or diagnostics or frontier_rssi is not None:
            policy.radio_event = None
            policy.radio_decision = None
            policy.pointnav_target = None
        distance = normalize_depth(depth, minimum, maximum)
        inputs = TensorDict({
            "objectgoal": torch.tensor([[goal]], dtype=torch.long),
            "rgb": torch.from_numpy(rgb[None]),
            "depth": torch.from_numpy(distance[None, :, :, None]).to("cuda"),
            "gps": torch.tensor([[-z, x]], dtype=torch.float32),
            "compass": torch.tensor([[yaw]], dtype=torch.float32),
            "heading": torch.tensor([[0.]], dtype=torch.float32),
        })
        with torch.inference_mode():
            result = policy.act(inputs, hidden, previous, masks, deterministic=True)
        previous, hidden = result.actions, result.rnn_hidden_states
        masks.fill_(True)
        target_mask = policy._object_masks
        valid = depth[(target_mask > 0) & np.isfinite(depth) & (depth > 0)] if target_mask is not None else ()
        observation = {"pixels": len(valid), "depth_p25_m": float(np.quantile(valid, .25)) if len(valid) else None}
        if (rssi_frontiers or frontier_rssi is not None or frontier_risk is not None) and policy.radio_event is not None:
            observation["radio_event"] = policy.radio_event
        if diagnostics and policy.radio_decision is not None:
            observation["radio_decision"] = policy.radio_decision
        if rssi_diagnostics and policy.pointnav_target is not None:
            observation["pointnav_target"] = policy.pointnav_target
        if capture_native:
            observation["native_sample"] = policy.sample
        yield int(previous.item()), observation


if __name__ == "__main__":
    camera = json.loads(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CAMERA
    protocol = sys.stdout.buffer

    def query_frontier_rssi(robot_xy, points):
        pickle.dump(("frontier_rssi", robot_xy, points), protocol, protocol=5)
        protocol.flush()
        return pickle.load(sys.stdin.buffer)

    with redirect_stdout(sys.stderr):
        for response in worker(camera, capture_native="--capture-native" in sys.argv[2:],
                               rssi_frontiers="--rssi-frontiers" in sys.argv[2:],
                               rssi_diagnostics="--rssi-diagnostics" in sys.argv[2:],
                               frontier_rssi=query_frontier_rssi if "--frontier-oracle" in sys.argv[2:] else None,
                               frontier_risk=query_frontier_rssi if "--frontier-risk" in sys.argv[2:] else None):
            pickle.dump(response, protocol, protocol=5)
            protocol.flush()
