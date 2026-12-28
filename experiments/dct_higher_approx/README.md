# 高近似 DCT 基准

**迁移状态为仅有说明。** [原实验目录](https://github.com/axzvte/ahti/tree/c65cfbb1e81f2010490fb5056b5b24a7a9bf195e/experiments/dct_higher_approx) 保留 `run.sh` 和 `summarize.py`。前者需要原电路管线、冻结配置及硬件脚本，后者核对冻结摘要并计算成对 ROI PSNR 降幅。

[两份配置](../../benchmarks/dct/configs/) 共用 [dct.c](../../benchmarks/dct/src/dct.c)。仅凭应用名 `dct_shared` 不能确定使用了哪份基准配置。引用[独立验证](../dct_bsds500/README.md)时按选择记录与配置摘要追溯，不把同一批结果重复计入基准实验。
