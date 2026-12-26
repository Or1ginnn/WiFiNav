#!/usr/bin/env bash
# Server entry point for the frozen 2026-12-26 run. Only use idle project cards.
set -euo pipefail
cd ~/WiFiNav
X=${1:?stage-one run directory required}
test -s "$X/support.npz"
test -s "$X/assets/manifest.json"
Q=runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F
J=runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP
F=runtime/diagnostics/wifinav_physical_fields_20261226.uCMdKbzz
S=runtime/diagnostics/wifinav_ap47_val1000_20261221_run01
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
D=runtime/diagnostics/wifinav_fc_scene08_20261224_run01
export PYTHONPATH="$X/tools:$X/scripts:$J/tools:$J/scripts:$D/code/scripts:$D/code/tools:$Q/deploy/tools:$Q/deploy/scripts:$F:$Q:$S/code:tools:scripts:src:tests"
export PYTHONHASHSEED=0 CUDA_VISIBLE_DEVICES="" PYTHONDONTWRITEBYTECODE=1
export MKL_NUM_THREADS=1 MAGNUM_LOG=quiet HABITAT_SIM_LOG=quiet
mkdir -p "$X/logs"
exec 8<>"$X/queue.lock"
flock -n 8
test ! -e "$X/PAUSE"
run=$(date +%s)
echo "$run" > "$X/start"
pids=()
for card in 0 2; do
    gpu "$card" "$X/tools/wifinav_stage1_batch.py" "$X" "$Q" --parts 2 --part "$((card/2))" > "$X/logs/batch$card-$run.log" 2>&1 &
    pids+=("$!")
done
for pid in "${pids[@]}"; do
    wait "$pid" || echo "worker $pid exited with status $?"
done
date -Is > "$X/logs/worker-end-$run"
nice -n 10 "$R" -B -P -u "$X/tools/wifinav_stage1_verify.py" "$X" --final > "$X/logs/verify-$run.log" 2>&1
date -Is > "$X/logs/verified-$run"
