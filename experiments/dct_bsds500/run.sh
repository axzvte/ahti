#!/usr/bin/env bash
set -euo pipefail
experiment=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$experiment/../.." && pwd)
python="${PYTHON_BIN:-python3}"
helper="$experiment/experiment.py"
action="${1:-help}"
if [[ "$action" == help || "$action" == --help ]]; then
    echo 'Usage: bash experiments/dct_bsds500/run.sh [prepare|images|verify|summary|dc]'
    echo 'Set DCT_RUN for every stage; prepare also requires the existing ROI_RUN.'
    echo 'BSDS_ROOT defaults to $HOME/datasets/BSDS500. Only the complete 200-image test split is used.'
    exit 0
fi
: "${DCT_RUN:?Set DCT_RUN to this experiment output directory}"
export DCT_RUN
case "$action" in
    prepare)
        : "${ROI_RUN:?Set ROI_RUN to the existing completed ROI statistics directory}"
        export ROI_RUN
        bash "$root/experiments/dct_higher_approx/run.sh" prepare
        "$python" "$helper" seal --run "$DCT_RUN"
        (cd -- "$DCT_RUN" && pwd) > "$experiment/last_run.txt"
        echo "Prepared DCT_RUN=$(cat "$experiment/last_run.txt")"
        ;;
    images)
        "$python" "$helper" images --run "$DCT_RUN" --source "${BSDS_ROOT:-$HOME/datasets/BSDS500}"
        ;;
    verify|summary)
        "$python" "$helper" "$action" --run "$DCT_RUN"
        ;;
    dc)
        "$python" "$helper" check --run "$DCT_RUN"
        bash "$root/experiments/dct_higher_approx/run.sh" dc 2>&1 \
            | tee "$DCT_RUN/dc_$(date +%Y%m%d_%H%M%S).log"
        ;;
    *) echo "Unknown action: $action" >&2; exit 2 ;;
esac
