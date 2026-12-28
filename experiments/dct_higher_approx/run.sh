#!/usr/bin/env bash
set -euo pipefail
experiment=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$experiment/../.." && pwd)
python="${PYTHON_BIN:-python3}"
: "${DCT_RUN:?Set DCT_RUN to the new experiment output directory}"
pipeline="$root/circuit_processing/scripts/fixed_roi_pipeline.py"

case "${1:-help}" in
    prepare)
        : "${ROI_RUN:?Set ROI_RUN to the existing completed ROI directory}"
        test ! -e "$DCT_RUN" || { echo "Choose a new DCT_RUN: $DCT_RUN" >&2; exit 1; }
        "$python" "$pipeline" freeze \
            --circuit "$root/circuit_processing/configs/circuits/dct_higher_approx.json" \
            --roi-run "$ROI_RUN" --report-baseline-quality \
            --minimum-roi-flip-mse "${MIN_ROI_FLIP_MSE:-256}" \
            --max-candidates "${MAX_CANDIDATES:-128}" \
            --max-evaluations "${MAX_EVALUATIONS:-512}" \
            --output "$DCT_RUN/frozen.json"
        "$python" "$root/circuit_processing/hardware/scripts/generate_rtl.py" \
            --frozen "$DCT_RUN/frozen.json" --output "$DCT_RUN/rtl_320"
        ;;
    verify)
        : "${DCT_IMAGES:?Set DCT_IMAGES to the prepared 320x320 image directory}"
        "$python" "$pipeline" verify --config "$DCT_RUN/frozen.json" \
            --images "$DCT_IMAGES" --start "${IMAGE_START:-1}" --count "${IMAGE_COUNT:-850}" \
            --output "$DCT_RUN/verify_$(date +%Y%m%d_%H%M%S)"
        "$python" "$experiment/summarize.py" "$DCT_RUN"
        ;;
    dc)
        DC_AREA_BUNDLE="$DCT_RUN/rtl_320" \
            bash "$root/circuit_processing/hardware/scripts/run_dc_core_area.sh" dct_shared
        ;;
    summary) "$python" "$experiment/summarize.py" "$DCT_RUN" ;;
    *)
        echo 'Usage: bash experiments/dct_higher_approx/run.sh [prepare|verify|dc|summary]'
        ;;
esac
