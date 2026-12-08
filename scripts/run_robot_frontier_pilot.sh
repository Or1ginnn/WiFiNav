#!/usr/bin/env bash
set -euo pipefail
source runtime/diagnostics/vlfm_setup_20261128/environment.sh
export CUDA_VISIBLE_DEVICES="" PYTHONPATH=scripts OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 MAGNUM_LOG=quiet HABITAT_SIM_LOG=quiet
export __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json
export DRJIT_LIBLLVM_PATH=/opt/anaconda3/pkgs/libllvm19-19.1.2-ha7bfdaf_0/lib/libLLVM-19.so
py=/opt/anaconda3/envs/habitat0.3.0/bin/python
radio=runtime/envs/sionna_rt_2_2_0_py311/bin/python
shim="$PWD/runtime/diagnostics/objectnav_rssi_unknown_scale_20261205/mesa_egl_software.so"
out=${1:?supply a new project runtime directory}
script=scripts/pilot_robot_frontier_data.py
"$py" "$script" "${2:-freeze}" "$out"
mapfile -t scenes < <(python3 -c 'import json,sys; print(*sorted({r["scene"] for r in json.load(open(sys.argv[1]))["cases"].values() if not r.get("reused")}),sep="\n")' "$out/manifest.json")
scene_job() {
  LD_PRELOAD="$shim" "$py" -u "$script" capture "$out" "$1" &&
  LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 "$radio" -u "$script" radio "$out" "$1"
}
pids=()
failed=0
for scene in "${scenes[@]}"; do
  scene_job "$scene" >"$out/$scene.log" 2>&1 &
  pids+=("$!")
  if (( ${#pids[@]} >= ${WIFINAV_CAPTURE_JOBS:-4} )); then
    for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
    (( failed == 0 )) || exit 1
    pids=()
  fi
done
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
(( failed == 0 ))
