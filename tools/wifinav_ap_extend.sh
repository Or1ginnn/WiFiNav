#!/usr/bin/env bash
# Run one isolated extension worker. Release the GPU before CPU verification.
set -euo pipefail
cd ~/WiFiNav
D=runtime/diagnostics/wifinav_task_ap_20261220_expand02
C=$D/code/wifinav_ap_extend.py
H=/opt/anaconda3/envs/habitat0.3.0/bin/python
R=runtime/envs/sionna_rt_2_2_0_py311/bin/python
export PYTHONPATH="tools:scripts:src:tests:$D/code" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export WIFINAV_RAY_VARIANT=cuda_ad_mono_polarized
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6
test "$(git rev-parse HEAD)" = 96bdaabc616b735e20d8140484020d1796d3c559
cpu() { CUDA_VISIBLE_DEVICES='' "$H" -B -u "$@"; }
gpu() (
    set -e
    card=$1
    shift
    case $card in
      0) lock=runtime/queue/four_gpu.lock ;;
      1|2) lock=runtime/queue/wifinav_ap_gpu$card.lock ;;
      *) exit 80 ;;
    esac
    exec 9<>"$lock"
    flock -n 9
    used=$(nvidia-smi -i "$card" --query-gpu=memory.used --format=csv,noheader,nounits)
    pids=$(nvidia-smi -i "$card" --query-compute-apps=pid --format=csv,noheader)
    uuid=$(nvidia-smi -i "$card" --query-gpu=uuid --format=csv,noheader)
    if test "$used" -ge 64 || test -n "$pids"; then echo "GPU $card unavailable"; exit 82; fi
    echo "gpu $card $(date -Is) $*"
    CUDA_VISIBLE_DEVICES="$uuid" "$R" -P -u -B "$@"
)
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then return; fi
cd ~/WiFiNav
case "$1" in
  plan)
    for n in 5 8 11 12; do cpu "$C" prepare "$D" "$n"; done ;;
  0|2)
    if [[ $1 == 0 ]]; then set -- 0 5 11; else set -- 2 12 8; fi
    card=$1
    shift
    for n do
      sub=$D/recheck$(printf '%02d' "$n")
      if test -s "$sub/verified.json"; then continue; fi
      if test "$(df --output=iavail . | tail -1)" -lt 600; then exit 83; fi
      gpu "$card" tools/wifinav_task_ap.py render "$sub" --stage final
      cpu "$C" verify "$D" "$n"
    done
    echo "complete $(date -Is)" ;;
  *) exit 2 ;;
esac
