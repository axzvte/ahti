# 基准应用

每个应用的 `src/` 保存原始 C 内核，`configs/` 保存相应 JSON。配置中的 `source` 相对于该 JSON 文件解析。公共头文件放在 [common/](common/)，编译器的头文件搜索路径需包含该目录。

| 应用 | 源码 | 基准配置 |
| --- | --- | --- |
| 高斯滤波 | [gaussian7.c](gaussian7/src/gaussian7.c) | [gaussian7_mixed_approx.json](gaussian7/configs/gaussian7_mixed_approx.json) |
| Sobel | [sobel7.c](sobel7/src/sobel7.c) | [sobel7_mixed_approx.json](sobel7/configs/sobel7_mixed_approx.json) |
| DCT | [dct.c](dct/src/dct.c) | [dct_higher_approx.json](dct/configs/dct_higher_approx.json)、[dct_shared.json](dct/configs/dct_shared.json) |
| DWT 9/7 | [dwt97.c](dwt97/src/dwt97.c) | [dwt97_shared.json](dwt97/configs/dwt97_shared.json) |
| FFT | [fft8.c](fft8/src/fft8.c) | [fft8.json](fft8/configs/fft8.json) |
| FIR7 | [fir7.c](fir7/src/fir7.c) | [fir7.json](fir7/configs/fir7.json) |
| FIR16 | [fir16.c](fir16/src/fir16.c) | [fir16.json](fir16/configs/fir16.json) |
| 3×3 卷积 | [conv3.c](conv3/src/conv3.c) | [conv3.json](conv3/configs/conv3.json) |
| 2×2 矩阵乘法 | [matmul2.c](matmul2/src/matmul2.c) | [matmul2.json](matmul2/configs/matmul2.json) |

在仓库根目录执行 `python3 benchmarks/check.py` 可检查源码位置、函数名称和配置覆盖情况。此项检查不编译 C 文件。

9 个内核已分别通过 [C11 目标文件编译](../docs/environment.md)。执行结果和硬件等价性尚未验证。
