# 样本清单

每份 CSV 的首行为 `dataset,image_id,split`。数据集名为 `PASCAL-S` 或 `BSDS500`。填写原图的数字编号，不带扩展名。子集可用 `statistics`、`validation`、`test` 等。清单默认仅保存在本机。

在仓库根目录按同一实验传入一个或多个清单。检查会把同一数据集的前导零编号视作同一个样本，遇到重复、重叠或空字段时报告行号并退出。不同数据集同号可以并存。此检查不读取图片，也不判断不同编号的图片内容。

```bash
python3 datasets/check_splits.py datasets/splits/bsds500.csv
python3 datasets/check_splits.py datasets/splits/union_rc_20261111_154354.csv datasets/splits/dct_bsds500_20261114_190945.csv
```

示例使用本次核对生成的本机清单文件名。其他机器上请替换为本机实际清单。历史验证范围见[数据核对记录](../../docs/dataset.md)。
