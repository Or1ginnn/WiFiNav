#!/usr/bin/env bash
# Launch from the server project root, with the frozen code in an isolated worktree.
set -euo pipefail
D=$(realpath "$1")
W=$(realpath "$2")
card=$3
first_round=1
if test "$#" -ge 4; then first_round=$4; fi
H=/opt/anaconda3/envs/habitat0.3.0/bin/python
R=runtime/envs/sionna_rt_2_2_0_py311/bin/python
export PYTHONPATH="tools:scripts:src:tests:$W/tools" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export GIT_DIR=$(git -C "$W" rev-parse --absolute-git-dir)
export WIFINAV_RAY_VARIANT=cuda_ad_mono_polarized
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6
cpu() {
  local script=$1
  shift
  CUDA_VISIBLE_DEVICES='' "$H" -u -B -c 'import runpy,sys; script=sys.argv.pop(1); sys.argv[0]=script; runpy.run_path(script,run_name="__main__")' "$script" "$@"
}
# The isolated retry module imports the project checkout solver via PYTHONPATH.
# Invoke that same solver file directly for rendering and solving; its SHA is in every round plan.
if ! test -f "$D/retry.json"; then
  cpu "$W/tools/wifinav_task_ap_retry.py" start "$D" --extra "$D/extra"
fi
for ((round=first_round; ; round++)); do
  B=$(printf '%s/round%02d' "$D" "$round")
  if ! test -f "$B/screen/plan.json"; then
    cpu "$W/tools/wifinav_task_ap_retry.py" plan "$D" --round "$round" || {
      rc=$?
      if test "$rc" -ne 4; then exit "$rc"; fi
      cpu "$W/tools/wifinav_task_ap_retry.py" export "$D" --output "$D/export"
      exit 0
    }
  fi
  if ! test -f "$B/screen/manifest.json"; then
    (
      exec 9<>"runtime/queue/wifinav_ap_gpu$card.lock"
      flock -n 9
      used=$(nvidia-smi -i "$card" --query-gpu=memory.used --format=csv,noheader,nounits)
      apps=$(nvidia-smi -i "$card" --query-compute-apps=pid --format=csv,noheader)
      if test "$used" -ge 64 || test -n "$apps"; then echo "GPU $card occupied"; exit 82; fi
      CUDA_VISIBLE_DEVICES="$card" "$R" -P -u -B tools/wifinav_task_ap.py render "$B" >>"$B/render.log" 2>&1
    )
    cpu tools/wifinav_task_ap.py solve "$B" --workers 4 >>"$B/solve.log" 2>&1
  fi
  if ! test -d "$B/review"; then
    cpu "$W/tools/wifinav_task_ap_retry.py" export "$D" --output "$B/review"
  fi
done
