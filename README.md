# AHTI

本仓库按图像分析、电路模块和论文实验组织。所有新增实验放在 [experiments/](experiments/README.md)，共用代码只保留一份。

| 目录 | 内容 |
| --- | --- |
| [roi_selection/](roi_selection/README.md) | 两次 RC 显著性检测、固定区域统计、评价与可视化 |
| [circuit_processing/](circuit_processing/README.md) | 电路源文件、基准配置、公共库与测试 |
| [experiments/](experiments/README.md) | DCT 近似基准与 BSDS500 独立验证 |

## 环境

项目以 Ubuntu 24.04 / WSL 和 Python 3.10 以上版本为基础。Python 依赖由根目录的 `requirements.txt` 汇总，公共依赖见 `requirements-common.txt`。眼动数据读取另需 `h5py`，依赖清单见 [requirements-rc.txt](roi_selection/requirements-rc.txt)。

C++ 部分使用 C++17、CMake 3.16 以上版本及 OpenCV 开发库。图像数据集、工艺库和外部综合工具由本地环境提供。

## 文件管理

- 输入数据保留在仓库之外，实验记录注明数据来源、样本编号、代码版本和参数。
- 各次运行使用独立的 `results/` 子目录。构建目录、输出、缓存和本机配置由 Git 忽略。
- 同一实验的统计表、图片和说明按批次对应。对比结果时先核对样本清单和评价口径。
