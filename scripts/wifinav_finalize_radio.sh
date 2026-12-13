#!/usr/bin/env bash
# From repo root, on a complete native Train staging batch or a frozen replay.
set -euo pipefail
src=$(realpath "$1")
limit="$2"
dest=$(realpath -m "$3")
[[ "$src" == "$PWD/runtime/diagnostics/"* && "$dest" == "$PWD/runtime/diagnostics/"* ]]
[[ "$limit" =~ ^[1-9][0-9]*$ && ! -e "$dest" ]]
mkdir "$dest"
export CUDA_VISIBLE_DEVICES="" PYTHONPATH=scripts:src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export MAGNUM_LOG=quiet HABITAT_SIM_LOG=quiet
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
/opt/anaconda3/envs/habitat0.3.0/bin/python tests/audit_wifinav_native_radio.py "$src" "$limit" > "$dest/sampling.json"
LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 runtime/envs/sionna_rt_2_2_0_py311/bin/python -u \
    scripts/wifinav_body_radio.py "$src" "$dest/sampling.json" "$dest/body" --workers "${RADIO_WORKERS:-6}"
/opt/anaconda3/bin/python tests/audit_wifinav_body_radio.py "$dest/body" > "$dest/verification.tmp"
mv "$dest/verification.tmp" "$dest/verification.json"
echo "Verified body-frame observations: $dest/body"
