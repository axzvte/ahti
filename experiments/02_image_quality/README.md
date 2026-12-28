# 02 图像质量

从批次进入对应运行目录。`images.csv` 是逐图记录，`summary.json` 提供配置与二进制摘要及各应用完成数，`psnr_results.xlsx` 为同批工作簿。[索引](../report_index.csv) 可按配置摘要反查具体文件。未能确定各批实际运行提交，链接固定到归档提交。

| 历史批次 | 应用与分组 | 每应用每组完成数 | ROI 统计来源 |
| --- | --- | ---: | --- |
| [run_20261111_155442](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/run_20261111_155442) | Gaussian、Sobel、DCT、DWT，原始与调整两组 | 850/850 | 早期联合 85% |
| [dct_bsds500_20261114_190945](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/dct_bsds500_20261114_190945) | [DCT 独立验证](../dct_bsds500/README.md) | 200/200 | 早期联合 85% |
| [dual_rc90_20261207_201232](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/dual_rc90_20261207_201232) | Gaussian、Sobel、DCT、DWT，原始与调整两组 | 850/850 | 两次 RC 90% |
| [fir_fft_rc90_20261208_104709](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/fir_fft_rc90_20261208_104709) | FIR7、FFT8，原始与调整两组 | 850/850 | 两次 RC 90% |
| [bench3_rc90_20261208_160828](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/bench3_rc90_20261208_160828) | FIR16、Conv3、Matmul2，原始与调整两组 | 850/850 | 两次 RC 90% |
| [five_apps_200_20261210_193652](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/five_apps_200_20261210_193652) | DCT、FIR16、FFT8、Matmul2、Conv3 | 200/200 | 两次 RC 90% |
| [five_apps_strong_200_20261210_213949](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/five_apps_strong_200_20261210_213949) | 同五应用，另一组基准配置 | 200/200 | 两次 RC 90% |

两次 RC 90% 使用 320 网格上的矩形 `[129,140,188,199)`。除 BSDS500 批次外，均为 PASCAL-S [样本内验证](../../docs/dataset.md)。同张图被多个应用或分组使用时，记录条数不能当作独立样本数。

逐图 PSNR 单位为 dB，全图、区域和背景分列。按[原验证器](https://github.com/axzvte/ahti/blob/c65cfbb1e81f2010490fb5056b5b24a7a9bf195e/circuit_processing/scripts/fixed_roi_pipeline.py)口径，global_pass 表示处理后全局 PSNR 至少 30 dB，roi_decreased 比较处理后与基准的区域误差，joint_pass 要求两者同时成立。与补偿结果比较的字段另列。历史复核只比对原始计数，未重新计算像素误差。
