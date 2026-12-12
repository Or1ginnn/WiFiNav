#!/usr/bin/env bash
set -euo pipefail
run_dir=$(realpath "$1")
gpu="$2"
source runtime/diagnostics/vlfm_setup_20261128/environment.sh
mode="$3"
uuid="$(nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader)"
active=$(nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader)
if grep -Fxq "$uuid" <<< "$active"; then
    echo "GPU $gpu is occupied."
    exit 1
fi
test "$(nvidia-smi -i "$uuid" --query-gpu=memory.used --format=csv,noheader,nounits)" -le 512
export CUDA_VISIBLE_DEVICES="$uuid"
export BLIP2ITM_PORT=$((12500 + 4 * gpu)) SAM_PORT=$((12501 + 4 * gpu)) YOLOV7_PORT=$((12502 + 4 * gpu))
export PYTHONUNBUFFERED=1
for port in "$BLIP2ITM_PORT" "$SAM_PORT" "$YOLOV7_PORT"; do
    test -z "$(ss -ltnH "sport = :$port")"
done
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill -TERM "$pid" 2>/dev/null || true; done
    for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
trap 'exit 143' TERM
cd "$up"
svc="$run_dir/$mode.gpu$gpu"
PYTHONPATH="$WIFINAV_VLFM_PYTHONPATH" "$WIFINAV_VLFM_PYTHON" -u -m vlfm.vlm.blip2itm --port "$BLIP2ITM_PORT" >"$svc.blip2.log" 2>&1 &
pids+=("$!")
PYTHONPATH="$WIFINAV_VLFM_PYTHONPATH" "$WIFINAV_VLFM_PYTHON" -u -m vlfm.vlm.sam --port "$SAM_PORT" >"$svc.sam.log" 2>&1 &
pids+=("$!")
PYTHONPATH="$WIFINAV_VLFM_PYTHONPATH" "$WIFINAV_VLFM_PYTHON" -u - "$weights/yolov7-e6e.pt" "$YOLOV7_PORT" >"$svc.yolo.log" 2>&1 <<'PY' &
import os
import sys
from vlfm.vlm.yolov7 import YOLOv7
from vlfm.vlm.server_wrapper import ServerMixin, host_model, str_to_image
class YOLOv7Server(ServerMixin, YOLOv7):
    def process_payload(self, payload):
        return self.predict(str_to_image(payload["image"])).to_json()
host_model(YOLOv7Server(os.path.relpath(sys.argv[1])), name="yolov7", port=int(sys.argv[2]))
PY
pids+=("$!")
printf '%s\n' "${pids[@]}" >"$svc.pids"
for port in "$BLIP2ITM_PORT" "$SAM_PORT" "$YOLOV7_PORT"; do
    for attempt in $(seq 1 90); do
        for pid in "${pids[@]}"; do kill -0 "$pid"; done
        if test -n "$(ss -ltnH "sport = :$port")"; then break; fi
        sleep 2
    done
    test -n "$(ss -ltnH "sport = :$port")"
done
cd "$root"
export PYTHONPATH=scripts:src
/opt/anaconda3/envs/habitat0.3.0/bin/python scripts/wifinav_collect.py worker "$run_dir" "$4" "$5" "$6"
