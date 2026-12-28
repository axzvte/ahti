# 本地数据集

原图和标注只保存在本机。以下命令均从仓库根目录执行，使用 Python 标准库。先选择一种导入方式，再检查文件。目标目录已存在时，导入工具会停止，不会覆盖已有文件。

## 已有数据

在 WSL 下可直接使用本地目录。导入默认建立目录软链接，不重复占用原图空间。

```bash
python3 datasets/manage.py import PASCAL-S "$HOME/datasets/PASCAL-S"
python3 datasets/manage.py import BSDS500 "$HOME/datasets/BSDS500"
```

如果系统不允许建立软链接，可在上述命令末尾添加 `--copy`。工具也能读取原始数据压缩包，压缩包路径替换上述目录参数即可。请使用原始的 `salObj.zip` 或 `BSR_bsds500.tgz`。

## 从数据源下载

参见 [PASCAL-S 项目页](https://cbs.ic.gatech.edu/salobj/) 和 [Berkeley 数据目录](https://www2.eecs.berkeley.edu/Research/Projects/CS/vision/grouping/BSR/)。请按数据提供方的使用条件使用。仅在本地没有副本时尝试下载，旧站点可能不可用。

```bash
python3 datasets/manage.py download PASCAL-S
python3 datasets/manage.py download BSDS500
```

## 核对

```bash
python3 datasets/manage.py check PASCAL-S
python3 datasets/manage.py check BSDS500
```

| 数据集 | 项目内的目录结构 | 核对内容 |
| --- | --- | --- |
| PASCAL-S | `images/`、`ground_truth/`、`fixations/` | 1 至 850 的 JPG 和 PNG 配对，另报眼动文件是否存在 |
| BSDS500 | `images/` 和 `ground_truth/` 各自保留 `train/`、`val/`、`test/` | 各子集的 JPG 与 MAT 编号匹配，分别为 200、100、200 对 |

检查仅核对文件名、非空状态和样本配对，不校验图片解码或标注内容。样本划分记录见 [splits/](splits/README.md)。

使用 [check_splits.py](check_splits.py) 检查同一实验的统计与测试清单。参见[真实数据检查与历史重叠记录](../docs/dataset.md)。
