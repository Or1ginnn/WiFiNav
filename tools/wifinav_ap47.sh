#!/usr/bin/env bash
# From ~/WiFiNav, use only the three project GPUs. Never publish or overwrite the Val dataset.
set -euo pipefail
cd ~/WiFiNav
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
D=runtime/diagnostics/wifinav_task_ap_20261220_holdout01
V=runtime/diagnostics/wifinav_ap_floor48_20261220_run01
Q=runtime/diagnostics/wifinav_ap_floor100_20261220_run01
S=$(realpath runtime/diagnostics/wifinav_ap47_val1000_20261221_run01)
P=$S/code/wifinav_ap47.py
export PYTHONPATH="$S/code:$Q/run:$Q/code:$V/run02:$V/code:$D/code:tools:scripts:src:tests"
export PYTHONHASHSEED=0
exec 7<>"$S/coordinator.lock"
flock -n 7
(cd "$S/code"; sha256sum -c files.sha256)
(cd "$S"; echo '0300d32c73599f0815bb68f386dde94762c99cf75e1cdd1b16fc0ba323db7a5f  inventory.json' | sha256sum -c -)
(cd "$D"; sha256sum -c code/files.sha256 >/dev/null)
check_space() {
    while [[ $(df --output=iavail .|tail -1) -lt 600 || $(df --output=avail .|tail -1) -lt 10485760 ]]; do
        echo "storage pause $(date -Is)"
        sleep 90
    done
}
radio() { CUDA_VISIBLE_DEVICES='' "$R" -P -B -u "$P" "$@"; }
run_gpu() (
    local id=$1
    local kind=$2
    local pids used
    for attempt in {1..30}; do
        pids=$(nvidia-smi -i "$id" --query-compute-apps=pid --format=csv,noheader)
        used=$(nvidia-smi -i "$id" --query-gpu=memory.used --format=csv,noheader,nounits)
        if [[ -z $pids && $used -lt 64 ]]; then break; fi
        sleep 10
    done
    [[ -z $pids && $used -lt 64 ]] || exit 82
    gpu "$id" "$P" work "$wave" "$kind"
)
phase() {
    local kind=$1 round id pid busy rc
    local -a jobs
    echo "phase $wave $kind $(date -Is)"
    if cpu "$P" verify "$wave" "$kind" > /dev/null 2>&1; then
        echo "verified prior $wave $kind"
        return
    fi
    round=0
    while (( round < 3 )); do
        check_space
        jobs=()
        busy=0
        for id in 0 1 2; do
            run_gpu "$id" "$kind" >>"$S/card$id.log" 2>&1 &
            jobs+=($!)
        done
        for pid in "${jobs[@]}"; do
            rc=0
            wait "$pid" || rc=$?
            if (( rc==82 )); then
                busy=$((busy+1))
            elif (( rc!=0 )); then
                echo "worker $wave $kind $pid returned $rc $(date -Is)"
            fi
        done
        if (( busy==3 )); then sleep 45; continue; fi
        if cpu "$P" verify "$wave" "$kind"; then return 0; fi
        round=$((round+1))
        sleep 20
    done
    return 1
}
batch() (
    set -e
    wave=$1
    dir=$(printf '%s/wave%02d' "$S" "$wave")
    echo "wave $wave start $(date -Is)"
    check_space
    if [[ -s "$dir/end.json" ]]; then cpu "$P" audit "$wave"; exit 0; fi
    if [[ ! -s "$dir/plan.json" ]]; then cpu "$P" plan "$wave"; fi
    phase start
    if [[ ! -s "$dir/anchors.json" ]]; then cpu "$P" anchor "$wave"; fi
    if [[ ! -s "$dir/side.json" ]]; then radio side "$wave"; fi
    phase side
    if [[ ! -s "$dir/rank.json" ]]; then radio rank "$wave"; fi
    phase dense
    radio replay "$wave"
    if [[ ! -s "$dir/freeze.json" ]]; then cpu "$P" freeze "$wave"; fi
    phase fine
    cpu "$P" report "$wave"
    cpu "$P" audit "$wave"
    echo "wave $wave complete $(date -Is)"
)
batch 0
cpu "$P" gate
echo "gate passed, continuing to 1000 $(date -Is)"
failed=()
for w in {1..10}; do
    set +e
    batch "$w"
    rc=$?
    set -e
    if (( rc!=0 )); then
        echo "deferred wave $w status $rc $(date -Is)"
        failed+=("$w")
    fi
done
for w in "${failed[@]}"; do batch "$w"; done
cpu "$P" finish
echo "complete $(date -Is)"
