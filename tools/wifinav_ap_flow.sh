#!/usr/bin/env bash
# Resume from the first incomplete verified stage. One coordinator, guarded GPUs.
set -euo pipefail
cd ~/WiFiNav
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
B=$(dirname "${BASH_SOURCE[0]}")
export PYTHONPATH="$B:$D/poolcode:$D/densecode:$PYTHONPATH"
F=$D/densecode/wifinav_ap_dense.py
A=$B/wifinav_ap_refine.py
exec 8<>"$D/coordinator.lock"
flock -n 8
if [[ ${1:-} == audit ]]; then cpu "$A" "$D" 0; exit; fi

# A slot may run on a different card after the prior computation releases its lock.
idle() {
  local used processes
  used=$(nvidia-smi -i "$1" --query-gpu=memory.used --format=csv,noheader,nounits)
  processes=$(nvidia-smi -i "$1" --query-compute-apps=pid --format=csv,noheader)
  [[ "$used" =~ ^[0-9]+$ && "$used" -lt 64 && -z "$processes" ]]
}
available() {
  local card
  cards=()
  for card in 0 1 2 3; do
    if idle "$card"; then cards+=("$card"); fi
  done
}
launch() (
  set -e
  local card=$1
  shift
  if [[ $card == 3 ]]; then
    exec 9<>runtime/queue/wifinav_ap_gpu3.lock
    flock -n 9
    idle 3 || exit 82
    uuid=$(nvidia-smi -i 3 --query-gpu=uuid --format=csv,noheader)
    echo "gpu 3 $(date -Is) $*"
    CUDA_VISIBLE_DEVICES="$uuid" "$R" -P -u -B "$@"
  else
    gpu "$card" "$@"
  fi
)
space() {
  if [[ $(df --output=iavail . | tail -1) -lt 600 ]]; then echo 'inode stop'; exit 83; fi
}
process() (
  set -e
  local card=$1 job=$2 sub
  space
  if [[ $phase == dense ]]; then
    launch "$card" "$F" render "$D" "$job"
    cpu "$F" solve "$D" "$job"
    touch "$D/dense/complete$job"
  else
    sub=$(printf '%s/pick%d_%02d' "$D" "$phase" "$job")
    if [[ ! -f $sub/verified.json ]]; then
      launch "$card" tools/wifinav_task_ap.py render "$sub" --stage final
      cpu "$A" "$D" "$phase" --verify "$job"
    fi
  fi
)
dispatch() {
  local slot job pid card result=0
  local -a pids=()
  for job in "$@"; do
    while true; do
      for slot in 0 1 2 3; do
        pid=${pids[$slot]:-}
        if [[ -n $pid ]] && ! kill -0 "$pid" 2>/dev/null; then
          wait "$pid" || result=$?
          pids[$slot]=''
        fi
      done
      if (( result != 0 )); then break 2; fi
      available
      for card in "${cards[@]}"; do
        if [[ -z ${pids[$card]:-} ]]; then
          echo "$(date -Is) launch $phase $job on GPU $card"
          process "$card" "$job" >>"$D/task_${phase}_$job.log" 2>&1 &
          pids[$card]=$!
          break 2
        fi
      done
      sleep 8
    done
  done
  for pid in "${pids[@]}"; do
    if [[ -n $pid ]]; then wait "$pid" || result=$?; fi
  done
  return "$result"
}

until grep -q '^finished ' "$D/sparse.log"; do
  tmux has-session -t ap20_sparse || exit 84
  sleep 10
done
test "$(sha256sum "$D/sparse/rank2.json" | cut -d' ' -f1)" = "$(awk '/^finished /{print $2}' "$D/sparse.log" | tail -1)"
if [[ ! -f $D/dense/plan.json ]]; then cpu "$F" build "$D"; fi
phase=dense
parts=()
for part in 0 1 2; do
  if [[ ! -f $D/dense/complete$part ]]; then
    cpu "$F" solve "$D" "$part"
    parts+=("$part")
  fi
done
dispatch "${parts[@]}"
for phase in 1 2; do
  spec=$D/wave$phase.json
  if [[ ! -s $spec ]]; then cpu "$A" "$D" "$phase"; fi
  queue=$(cpu -c 'import sys,json; print(*json.load(open(sys.argv[1]))["queue"])' "$spec")
  read -r -a order <<< "$queue"
  dispatch "${order[@]}"
done
if [[ ! -e $D/result.json ]]; then cpu "$A" "$D" 3; fi
echo "finished $(date -Is)"
