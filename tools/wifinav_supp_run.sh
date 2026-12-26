#!/usr/bin/env bash
# Single supplemental worker. Only the controller can publish final.json.
set -euo pipefail
cd ~/WiFiNav
Y=${1:?supplement directory required}
mode=${2:-run}
X=runtime/diagnostics/wifinav_stage1_20261226.0JMYED8s
test -s "$Y/assets/manifest.json"
test -s "$Y/support.json"
test -s "$Y/quality/quality.json"
[[ ! "$X" -ef "$Y" ]]
source runtime/diagnostics/wifinav_task_ap_20261220_expand02/code/wifinav_ap_extend.sh
Q=runtime/diagnostics/wifinav_geometry_20261226.K5GhN84F
J=runtime/diagnostics/wifinav_joint_20261226.wG9rXYnP
F=runtime/diagnostics/wifinav_physical_fields_20261226.uCMdKbzz
S=runtime/diagnostics/wifinav_ap47_val1000_20261221_run01
D=runtime/diagnostics/wifinav_fc_scene08_20261224_run01
export PYTHONPATH="$X/tools:$X/scripts:$J/tools:$J/scripts:$D/code/scripts:$D/code/tools:$Q/deploy/tools:$Q/deploy/scripts:$F:$Q:$S/code:tools:scripts:src:tests"
export PYTHONHASHSEED=0 CUDA_VISIBLE_DEVICES="" PYTHONDONTWRITEBYTECODE=1
export MKL_NUM_THREADS=1 MAGNUM_LOG=quiet HABITAT_SIM_LOG=quiet
job=("$R" -B -P -u "$Y/tools/wifinav_supp_csi.py" "$Y" "$X")
supplement_timestamp() { date '+%Y-%m-%dT%H:%M:%S%z'; }
case "$mode" in
    status|replay) exec nice -n 10 "${job[@]}" "$mode" ;;
    freeze|final|run) ;;
    *) echo 'expected freeze, run, status, replay or final' >&2; exit 2 ;;
esac
exec 8<>"$Y/queue.lock"
flock -n 8
(cd "$X" && sha256sum --quiet -c source.sha256)
if [[ "$mode" != run ]]; then exec nice -n 10 "${job[@]}" "$mode"; fi
nice -n 10 "${job[@]}" status
mkdir -p "$Y/logs"
run=$(date +%s)
echo "$run" > "$Y/start"
echo "Waiting for original workers and a free GPU at $(supplement_timestamp)"
# Check both original locks read-only. Never acquire a GPU while waiting.
exec 6<"$X/queue.lock" 7<"$X/auxiliary.lock"
while [[ ! -e "$Y/PAUSE" ]]; do
    if flock -sn 6 && flock -sn 7; then break; fi
    flock -u 6
    sleep 15
done
exec 6<&- 7<&-
while [[ ! -e "$Y/PAUSE" ]]; do
    for card in 1 0 2; do
        lock="runtime/queue/wifinav_ap_gpu$card.lock"
        if [[ $card == 0 ]]; then lock=runtime/queue/four_gpu.lock; fi
        exec 9<>"$lock"
        if flock -n 9; then
            used=$(nvidia-smi -i "$card" --query-gpu=memory.used --format=csv,noheader,nounits)
            pids=$(nvidia-smi -i "$card" --query-compute-apps=pid --format=csv,noheader)
            uuid=$(nvidia-smi -i "$card" --query-gpu=uuid --format=csv,noheader)
            if [[ $used =~ ^[0-9]+$ && $used -lt 64 && -z $pids && $uuid == GPU-* ]]; then
                echo "Starting GPU $card ($uuid) at $(supplement_timestamp)"
                log="$Y/logs/batch$card-$run.log"
                result=0
                CUDA_VISIBLE_DEVICES="$uuid" "${job[@]}" worker >"$log" 2>&1 || result=$?
                exec 9>&-
                echo "GPU $card returned $result at $(supplement_timestamp)" | tee "$Y/logs/worker-end-$run"
                nice -n 10 "${job[@]}" final 2>&1 | tee "$Y/logs/verify-$run.log"
                supplement_timestamp > "$Y/logs/verified-$run"
                exit "$result"
            fi
        fi
        exec 9>&-
    done
    sleep 15
done
echo "Paused before GPU allocation" >&2
exit 1
