# AHTI · 研究资源与图像分析

本分支集中管理近似 IP、基准应用、数据集与独立图像分析。原始代码快照为 `c65cfbb`。本分支不包含硬件攻击配置搜索、RTL 生成、综合流程或依赖这些流程的 DCT 执行脚本。

| 目录 | 内容 |
| --- | --- |
| [ip_library](ip_library/README.md) | 9 个 EvoApproxLib 加法器、C++ 接口、误差和面积记录 |
| [benchmarks](benchmarks/README.md) | 9 个应用和 10 份基准配置 |
| [datasets](datasets/README.md) | 本地目录、压缩包导入及图像与标注配对检查 |
| [core](core/README.md) | 图像分析源码、依赖和测试。第二模块只预留目录 |
| [experiments](experiments/README.md) | 独立实验说明与数据记录约定 |

## 检查工程

在仓库根目录使用 Python 3.10 或更高版本。以下三项只使用标准库，无需数据集。

```bash
python3 ip_library/check.py
python3 benchmarks/check.py
python3 datasets/test_manage.py
```

图像模块的依赖单独存放。根目录的依赖清单只做汇总。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## 本机数据

已有 PASCAL-S 时，图像模块可以识别此前的 `~/datasets/PASCAL-S` 目录。要在项目树中统一管理，可按[数据集说明](datasets/README.md)创建本地链接。原始图片、标注、临时文件和运行结果不提交到 Git。
