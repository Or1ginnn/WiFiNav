#!/usr/bin/env bash
# Run from the project root. Arguments: batch, number of train episodes, GPU indices.
set -euo pipefail
exec 9>runtime/diagnostics/vlfm_val.lock
flock -n 9
dir=$(realpath "$1")
limit="$2"
shift 2
test "$#" -gt 0
source runtime/diagnostics/vlfm_setup_20261128/environment.sh
export CUDA_VISIBLE_DEVICES="" PYTHONPATH=scripts:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MAGNUM_LOG=quiet HABITAT_SIM_LOG=quiet
sha256sum -c --quiet "$WIFINAV_VLFM_RECEIPT"
runner=/opt/anaconda3/envs/habitat0.3.0/bin/python
"$runner" scripts/wifinav_collect.py freeze "$dir" "$limit"
tag="train$limit.$$"
i=0
children=()
for card in "$@"; do
    bash scripts/wifinav_collect_gpu.sh "$dir" "$card" "$tag" "$limit" "$i" "$#" > "$dir/$tag.gpu$card.log" 2>&1 &
    children+=("$!")
    i=$((i+1))
done
result=0
for pid in "${children[@]}"; do wait "$pid" || result=1; done
"$runner" scripts/wifinav_collect.py status "$dir" "$limit" || result=1
# Never present fixed-orientation staging files as body-frame training data.
if (( result == 0 )); then
    bash scripts/wifinav_finalize_radio.sh "$dir" "$limit" "$dir/$tag.radio" || result=1
fi
echo "exit=$result"
exit "$result"
