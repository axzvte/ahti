# DCT higher-approximation baseline

The baseline uses 5RP in groups 10, 13, 16, 19, 22, 25, 28, 31. These are the
terminal adders of the eight frequency accumulations in the shared 1D core.
All other groups use exact adders. There are 8/32 approximate groups and
128/512 approximate forward additions per 8x8 block.

This baseline is defined by the circuit structure before image verification.
5RP has audited worst-case error 4, compared with 1 for the previous 5QC units.
The actual ROI PSNR drop must be measured. A larger approximation level alone
does not guarantee a particular image PSNR or a smaller before/after difference.

The baseline interval certificate may fall below 30 dB. The dedicated
--report-baseline-quality flag records this fact while still requiring valid
operand ranges and a final processed frame certificate of at least 30 dB.
The default workflow keeps its previous baseline-quality gate.

The candidate selector and compensation rule are shared with the existing
workflow. The default output perturbation floor is 256, matching the accepted
DCT experiment. All image inputs must already be 320x320.

Example from the project root, after activating .venv:

    export ROI_RUN="$PWD/roi_selection/results/union_rc_20261111_154354"
    export DCT_IMAGES="$PWD/circuit_processing/results/run_20261111_155442/input_320"
    export DCT_RUN="$PWD/circuit_processing/results/dct_higher_approx_$(date +%Y%m%d_%H%M%S)"
    export IMAGE_START=1 IMAGE_COUNT=850
    bash experiments/dct_higher_approx/run.sh prepare
    bash experiments/dct_higher_approx/run.sh verify
    bash experiments/dct_higher_approx/run.sh dc

The verification directory contains psnr_results.xlsx, images.csv, summary.json,
comparison images, and roi_drop_summary.json/csv. The latter explicitly reports
the average paired ROI PSNR decrease and both baseline and final global passes.
DC prints its own result directory with area_summary.csv.
