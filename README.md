# AHTI · 研究工程

本分支从 [research-layout · f0fcfb7](https://github.com/axzvte/ahti/tree/f0fcfb789bb11cba1c89be98a09f9e0598996f60) 继续整理。可独立运行图像分析、核对数据和查阅历史实验。完整的电路入口、硬件流程和 DCT 脚本仍在 [paper-clean · c65cfbb](https://github.com/axzvte/ahti/tree/c65cfbb1e81f2010490fb5056b5b24a7a9bf195e)，请保留该基线。

| 要做的事 | 入口 |
| --- | --- |
| 查 94 个原文件的去向和 12 个新增项 | [逐文件对照表](docs/file_mapping.csv) · [迁移与验收](docs/migration_status.md) |
| 按单元误差限制选择配置 | [配置搜索代码、使用示例与范围](core/configuration_search/README.md) |
| 查论文实验、批次和图表来源 | [实验目录](experiments/README.md) · [52 份历史报表](experiments/report_index.csv) |
| 运行两次 RC、查看固定区域 | [图像模块](core/roi_selection/README.md) · [固定 ROI 实验](experiments/01_fixed_roi/README.md) |
| 接入本机数据并检查划分 | [数据导入](datasets/README.md) · [样本与重叠](docs/dataset.md) |
| 查看公共资源 | [9 个近似 IP](ip_library/README.md) · [9 个应用和 10 份配置](benchmarks/README.md) |
| 配置环境、编译和测试 | [运行环境](docs/environment.md) · [分支与目录](docs/project_structure.md) |

## 快速核对

在完整 Git 克隆的根目录执行以下命令。需要 Python 3.10+ 和 Git，无需安装图像依赖或下载数据。

```bash
python3 ip_library/check.py
python3 benchmarks/check.py
python3 -m unittest discover -s datasets
python3 tools/check_history.py
```

**引用实验前请核对样本。** 历史五应用实验用的 200 张 PASCAL-S 图像全部参与了 ROI 统计。DCT 的 BSDS500 测试另有独立的 200 张图像。具体口径见[图像质量批次](experiments/02_image_quality/README.md)。

原始图片、标注、软链接、样本清单与运行输出保留在本地。不同分支的忽略规则有差异，建议分别使用工作目录。
