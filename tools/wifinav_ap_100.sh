#!/usr/bin/env bash
# Isolate project locks and release the borrowed cards before resuming prior work.
set -euo pipefail
cd ~/WiFiNav
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
S=$(realpath runtime/diagnostics/wifinav_ap_floor100_20261220_run01)
V=$(realpath runtime/diagnostics/wifinav_ap_floor48_20261220_run01)
D=$(realpath runtime/diagnostics/wifinav_task_ap_20261220_holdout01)
B=$D/code
A=$B/wifinav_ap_holdout.py
P=$S/run/wifinav_ap_100_run.py
export PYTHONPATH="$S/run:$S/code:$V/run02:$V/code:$B:tools:scripts:src:tests"
exec 4<>"$S/queue.lock"
flock -n 4
(cd "$S"; sha256sum -c inputs.sha256; sha256sum -c plan.sha256)
(cd "$D"; sha256sum -c "$B/files.sha256")
sha256sum -c "$D/protocol.sha256"
if [[ $1 == check ]]; then
    python3 -B "$S/run/wifinav_ap_100_handoff.py" check
    exit 0
fi
start_card() (
    set -e
    card=$1
    phase=$2
    if [[ $phase == line ]]; then
        if [[ $card == 1 ]]; then
            while [[ ! -s $S/anchors.exit ]]; do sleep 8; done
            if [[ $(cat "$S/anchors.exit") != 0 || ! -s $S/cached.json ]]; then
                gpu 1 "$S/code/wifinav_ap_100.py" "$S" render
                cpu "$S/code/wifinav_ap_100.py" "$S" solve
            fi
        elif [[ ! -s $S/boundary$card.json ]]; then
            python3 -B "$S/run/wifinav_ap_100_handoff.py" handoff "$card"
        fi
    fi
    while [[ $(df --output=iavail . | tail -1) -lt 600 ]]; do sleep 30; done
    gpu "$card" "$P" "$S" work "$phase"
)
batch_phase() {
    local phase=$1 card pid round
    local -a running
    for round in 1 2; do
        running=()
        for card in 0 1 2; do
            start_card "$card" "$phase" >>"$S/card$card.log" 2>&1 &
            running+=($!)
        done
        for pid in "${running[@]}"; do
            wait "$pid" || echo "worker $phase $pid returned $? $(date -Is)"
        done
        if cpu "$P" "$S" verify "$phase"; then return 0; fi
        sleep 10
    done
    return 1
}
run_all() (
    set -e
    for phase in line side dense; do
        echo "phase $phase $(date -Is)"
        batch_phase "$phase"
        test -s "$S/cached.json"
    done
    CUDA_VISIBLE_DEVICES='' "$R" -P -B -u "$P" "$S" rank
    cpu "$P" "$S" freeze
    if [[ ! -e $S/fine.sha256 ]]; then
        (cd "$S"; sha256sum screen.json fine/pool.json >fine.sha256)
    fi
    (cd "$S"; sha256sum -c fine.sha256)
    batch_phase fine
    cpu "$P" "$S" report
    test -s "$S/report.json"
)
if [[ $1 == start ]]; then
    test ! -e "$S/run.exit"
    set +e
    run_all >>"$S/run.log" 2>&1
    rc=$?
    set -e
    echo "$rc" >"$S/run.exit"
    echo "100-task job returned $rc $(date -Is)"
elif [[ $1 != resume ]]; then
    exit 2
fi
echo "rejoin original task queue $(date -Is)"
exec 7<>"$V/fine-handoff.lock"
flock 7
exec 8<>"$D/coordinator.lock"
flock 8
export PYTHONPATH="$B:tools:scripts:src:tests"
sha256sum -c "$D/protocol.sha256"
(cd "$D"; sha256sum -c "$B/files.sha256")
# Preserve the saved schedules. Previously failed floors are retried after queued work.
source <(sed -n '/^idle() {/,/^stage=screen$/p' "$B/wifinav_ap_holdout.sh")
if [[ -s $D/run.exit && ! -e $S/predecessor.exit ]]; then cp -n "$D/run.exit" "$S/predecessor.exit"; fi
queue=$(cpu "$A" "$D" queue screen)
old_queue=()
for unit in mv2HUxq3B53.L1 Dd4bFSTQ8gi.L1 $queue HY1NcmCgn3n.L1 svBbv1Pavdk.L1; do
    if [[ " ${old_queue[*]} " == *" $unit "* || -s $D/screen/$unit.solved.json ]]; then continue; fi
    if [[ $unit == HY1NcmCgn3n.L1 || $unit == svBbv1Pavdk.L1 ]]; then continue; fi
    old_queue+=("$unit")
done
old_queue+=(HY1NcmCgn3n.L1 svBbv1Pavdk.L1)
declare -a live=()
failed=0
for unit in "${old_queue[@]}"; do
    if [[ -s $D/screen/$unit.solved.json ]]; then continue; fi
    while true; do
        for card in 0 2 1; do
            pid=${live[$card]:-}
            if [[ -n $pid ]] && ! kill -0 "$pid" 2>/dev/null; then
                wait "$pid" || failed=1
                live[$card]=''
            fi
        done
        if [[ $(df --output=iavail . | tail -1) -ge 600 ]]; then
            for card in 0 2 1; do
                if [[ -z ${live[$card]:-} ]] && idle "$card"; then
                    echo "resume $unit $card $(date -Is)"
                    run_unit "$card" "$unit" >>"$D/screen/gpu$card.log" 2>&1 &
                    live[$card]=$!
                    break 2
                fi
            done
        fi
        sleep 12
    done
done
for pid in "${live[@]}"; do
    if [[ -n $pid ]]; then wait "$pid" || failed=1; fi
done
if (( failed )); then echo "some original floors failed; retain checkpoints"; exit 1; fi
source <(sed -n '/^cpu .* freeze$/,$p' "$B/wifinav_ap_holdout.sh")
echo 0 >"$D/run.exit"
