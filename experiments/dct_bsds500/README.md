# DCT · BSDS500 独立验证

**迁移状态为仅有说明。** [原实验目录](https://github.com/axzvte/ahti/tree/c65cfbb1e81f2010490fb5056b5b24a7a9bf195e/experiments/dct_bsds500) 保留 `experiment.py`、`run.sh` 和 `test_experiment.py`。启动器依赖[高近似 DCT](../dct_higher_approx/README.md)的准备和综合阶段。

[历史批次 dct_bsds500_20261114_190945](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/dct_bsds500_20261114_190945) 的 `dct_shared` 计划 200 张，实际完成 200 张。选择记录指向 `dct_higher_approx`。本机 `input_320/images.json` 的原文件名覆盖官方 test 子集，原图和预处理图摘要均已核对。输入按双线性拉伸为 320 × 320 的 RGB JPEG。

统计来源为 PASCAL-S 早期联合区域，阈值 85%，矩形 `[120,135,193,201)`。测试图与统计图无相同原文件摘要。结果来自历史记录，本分支未重跑。
