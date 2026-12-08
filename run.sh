#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")" && pwd)
python="${PYTHON_BIN:-python3}"
pipeline="$root/circuit_processing/scripts/fixed_roi_pipeline.py"
start="${IMAGE_START:-1}"
count="${IMAGE_COUNT:-850}"
threshold="${ROI_THRESHOLD:-85}"
run="${RUN_DIR:-$root/circuit_processing/results/run_$(date +%Y%m%d_%H%M%S)}"

prepare() {
    : "${ROI_RUN:?Set ROI_RUN to the completed ROI statistics directory}"
    [[ "$threshold" =~ ^([1-9]|[1-9][0-9]|100)$ ]] || { echo 'ROI_THRESHOLD must be an integer in 1..100' >&2; exit 1; }
    local -a circuit_args=() app_names=()
    if [[ -n "${CIRCUIT_APPS:-}" ]]; then
        read -r -a app_names <<< "$CIRCUIT_APPS"
        for app in "${app_names[@]}"; do
            case "$app" in
                gaussian7_mixed_approx|sobel7_mixed_approx|dct_shared|dwt97_shared|fir7|fft8|fir16|conv3|matmul2) ;;
                *) echo "Unsupported CIRCUIT_APPS entry: $app" >&2; exit 1 ;;
            esac
            circuit_args+=(--circuit "$root/circuit_processing/configs/circuits/$app.json")
        done
        ((${#app_names[@]})) || { echo 'CIRCUIT_APPS requires at least one name' >&2; exit 1; }
    fi
    local source="${IMAGE_DIR:-$HOME/datasets/PASCAL-S/datasets/imgs/pascal}"
    test ! -e "$run" || { echo "Use a new RUN_DIR for prepare: $run" >&2; exit 1; }
    "$python" "$pipeline" roi-info --roi-run "$ROI_RUN" --threshold "$threshold"
    mkdir -p "$run"
    "$python" "$pipeline" images --source "$source" --start "$start" --count "$count" --output "$run/input_320"
    "$python" "$pipeline" freeze --roi-run "$ROI_RUN" --threshold "$threshold" --baseline original "${circuit_args[@]}" --output "$run/original/frozen.json"
    "$python" "$pipeline" freeze --roi-run "$ROI_RUN" --threshold "$threshold" --baseline changed \
        --reference "$run/original/frozen.json" "${circuit_args[@]}" --output "$run/changed/frozen.json"
    for family in original changed; do
        "$python" "$root/circuit_processing/hardware/scripts/generate_rtl.py" \
            --frozen "$run/$family/frozen.json" --output "$run/$family/rtl_320"
    done
    echo "Prepared RUN_DIR=$run"
}

verify() {
    local family="$1"
    local output="$run/$family/verify_$(date +%Y%m%d_%H%M%S)"
    "$python" "$pipeline" verify --config "$run/$family/frozen.json" \
        --images "$run/input_320" --start "$start" --count "$count" --output "$output"
}

synthesize() {
    local family="$1"
    DC_AREA_BUNDLE="$run/$family/rtl_320" \
        bash "$root/circuit_processing/hardware/scripts/run_dc_core_area.sh" all
}

case "${1:-help}" in
    setup)
        "$python" -m pip install -r "$root/roi_selection/requirements.txt" -r "$root/circuit_processing/requirements.txt"
        cmake -S "$root/circuit_processing" -B "$root/circuit_processing/build" -DCMAKE_BUILD_TYPE=Release
        cmake --build "$root/circuit_processing/build" -j "${BUILD_JOBS:-4}"
        ;;
    prepare) prepare ;;
    verify-original) : "${RUN_DIR:?Set RUN_DIR to the prepared run}"; verify original ;;
    verify-changed) : "${RUN_DIR:?Set RUN_DIR to the prepared run}"; verify changed ;;
    dc-original) : "${RUN_DIR:?Set RUN_DIR to the prepared run}"; synthesize original ;;
    dc-changed) : "${RUN_DIR:?Set RUN_DIR to the prepared run}"; synthesize changed ;;
    all)
        prepare
        verify original
        verify changed
        synthesize original
        synthesize changed
        ;;
    *)
        echo 'Usage: bash run.sh [setup|prepare|verify-original|verify-changed|dc-original|dc-changed|all]'
        echo 'prepare/all require ROI_RUN; later stages require RUN_DIR.'
        echo 'IMAGE_START=1 IMAGE_COUNT=850; verification uses a new output folder each time.'
        echo 'ROI_THRESHOLD=85 by default; use ROI_THRESHOLD=90 for the two-pass RC 90% rectangle.'
        echo 'CIRCUIT_APPS="fir16 conv3 matmul2" selects the new benchmarks; unset selects all nine.'
        ;;
esac
