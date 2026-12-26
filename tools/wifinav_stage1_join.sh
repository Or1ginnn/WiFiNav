#!/usr/bin/env bash
# Attach GPU 1 to the existing 0/2 queue. The controller remains the sole final verifier.
set -euo pipefail
cd ~/WiFiNav
X=${1:?stage-one run directory required}
exec 6<>"$X/auxiliary.lock"
flock -n 6
run=$(cat "$X/start")
[[ $run =~ ^[0-9]+$ ]]
if flock -n "$X/queue.lock" true; then
    echo "no active stage-one controller" >&2
    exit 1
fi
test ! -e "$X/logs/worker-end-$run"
test ! -e "$X/PAUSE"
grep -q 'auxiliary.lock' "$X/tools/wifinav_stage1_verify.py"
(cd "$X" && sha256sum -c source.sha256)
Q=runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F
J=runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP
F=runtime/diagnostics/wifinav_physical_fields_20261226.uCMdKbzz
S=runtime/diagnostics/wifinav_ap47_val1000_20261221_run01
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
D=runtime/diagnostics/wifinav_fc_scene08_20261224_run01
export PYTHONPATH="$X/tools:$X/scripts:$J/tools:$J/scripts:$D/code/scripts:$D/code/tools:$Q/deploy/tools:$Q/deploy/scripts:$F:$Q:$S/code:tools:scripts:src:tests"
export PYTHONHASHSEED=0 CUDA_VISIBLE_DEVICES="" PYTHONDONTWRITEBYTECODE=1
export MKL_NUM_THREADS=1 MAGNUM_LOG=quiet HABITAT_SIM_LOG=quiet
# A different scene ordering reduces contention. Per-task locks cover the full cohort.
echo "attached $(date -Is) run $run"
gpu 1 "$X/tools/wifinav_stage1_batch.py" "$X" "$Q" --parts 3 --part 1 >>"$X/logs/batch1-$run.log" 2>&1
echo "detached $(date -Is) run $run"
