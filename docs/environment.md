# 运行环境与核对命令

从项目根目录运行。Python 3.10+，历史核对还需完整 Git 历史。浅克隆或源码压缩包缺少旧对象时可直接查阅[文件映射](file_mapping.csv)和[报表清单](../experiments/report_index.csv)。

## 标准库检查

```bash
python3 ip_library/check.py
python3 benchmarks/check.py
python3 -m unittest discover -s datasets
python3 tools/check_history.py
```

历史检查默认只读。显式使用 `python3 tools/check_history.py --write-index` 会重新生成历史报表清单。它按批次内路径比对 Git 对象，并将逐图表中的应用、完成数、通过数与汇总文件对照。

## 图像分析

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s core/roi_selection/tests
```

根清单引用[模块依赖](../core/roi_selection/requirements.txt)。本次验证使用 WSL Ubuntu 24.04，Python 3.12.3、NumPy 2.5.4、Pillow 13.0.0、SciPy 1.18.1、scikit-image 0.25.2 和 h5py 3.16.0。实际版本记录用于复核，不改变依赖范围。

## 独立编译

本次使用 GCC / G++ 13.3。下列 Bash 命令将目标文件放入临时目录，仅验证翻译单元能否编译。

```bash
set -e
out=$(mktemp -d)
for src in benchmarks/*/src/*.c ip_library/evoapproxlib/add12se/*.c; do
    gcc -std=c11 -Ibenchmarks/common -c "$src" -o "$out/$(basename "$src").o"
done
g++ -std=c++17 -Iip_library/include -c ip_library/src/approximate/evoapprox_adapter.cpp -o "$out/adapter.o"
```

旧电路工程还依赖 CMake、OpenCV 开发库与 pycparser==2.23。综合需要本地工艺库和工具环境。这些依赖随[原工程](https://github.com/axzvte/ahti/tree/c65cfbb1e81f2010490fb5056b5b24a7a9bf195e)管理。
