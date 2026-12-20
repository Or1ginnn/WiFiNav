#!/usr/bin/env bash
# Single coordinator, append-only block caches, restart with the same pinned pool.
set -euo pipefail
cd ~/WiFiNav
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
B=$(realpath "$(dirname "${BASH_SOURCE[0]}")")
D=$(dirname "$B")
A=$B/wifinav_ap_holdout.py
export PYTHONPATH="$B:tools:scripts:src:tests"
exec 8<>"$D/coordinator.lock"
flock -n 8
cd "$D"
sha256sum -c "$B/files.sha256"
cd ~/WiFiNav
if [[ ${1:-} == plan ]]; then
  cpu "$A" "$D" plan
  sha256sum "$D/screen/pool.json" >"$D/protocol.sha256"
  exit
fi
sha256sum -c "$D/protocol.sha256"
idle() {
  local used pids
  used=$(nvidia-smi -i "$1" --query-gpu=memory.used --format=csv,noheader,nounits)
  pids=$(nvidia-smi -i "$1" --query-compute-apps=pid --format=csv,noheader)
  [[ $used =~ ^[0-9]+$ && $used -lt 64 && -z $pids ]]
}
run_unit() (
  set -e
  card=$1
  unit=$2
  echo "$(date -Is) $stage $unit GPU $card"
  if [[ ! -s "$D/$stage/$unit.ready.json" ]]; then
    if [[ $card == 3 ]]; then
      (
        exec 9<>runtime/queue/wifinav_ap_gpu3.lock
        flock -n 9
        idle 3 || exit 82
        uuid=$(nvidia-smi -i 3 --query-gpu=uuid --format=csv,noheader)
        CUDA_VISIBLE_DEVICES="$uuid" "$R" -P -B -u "$A" "$D" render "$stage" "$unit"
      )
    else
      gpu "$card" "$A" "$D" render "$stage" "$unit"
    fi
  fi
  cpu "$A" "$D" solve "$stage" "$unit"
  echo "$(date -Is) solved $stage $unit"
)
dispatch() {
  local queue unit card pid rc=0
  local -a running=()
  queue=$(cpu "$A" "$D" queue "$stage")
  [[ -n $queue ]]
  for unit in $queue; do
    if [[ -s "$D/$stage/$unit.solved.json" ]]; then continue; fi
    while true; do
      for card in 0 1 2 3; do
        pid=${running[$card]:-}
        if [[ -n $pid ]] && ! kill -0 "$pid" 2>/dev/null; then
          wait "$pid" || rc=$?
          running[$card]=''
        fi
      done
      if (( rc != 0 )); then break 2; fi
      if [[ $(df --output=iavail . | tail -1) -lt 600 ]]; then
        echo "inode guard, pausing launches"
        sleep 60
        continue
      fi
      for card in 0 1 2 3; do
        if [[ -z ${running[$card]:-} ]] && idle "$card"; then
          echo "$(date -Is) dispatch $stage $unit $card"
          run_unit "$card" "$unit" >>"$D/$stage/gpu$card.log" 2>&1 &
          running[$card]=$!
          break 2
        fi
      done
      sleep 15
    done
  done
  for pid in "${running[@]}"; do
    if [[ -n $pid ]]; then wait "$pid" || rc=$?; fi
  done
  return "$rc"
}
stage=screen
dispatch
cpu "$A" "$D" freeze
if [[ ! -s "$D/final/selection.sha256" ]]; then
  sha256sum "$D/final/pool.json" | cut -d' ' -f1 >"$D/final/selection.sha256"
fi
stage=final
dispatch
cpu "$A" "$D" report
echo "complete $(date -Is)"
