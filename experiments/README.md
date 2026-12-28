# 论文实验

## 实验目录

| 实验 | 资料 |
| --- | --- |
| DCT 与 BSDS500 | [实验说明](dct_bsds500/README.md) |
| DCT 近似基准 | [实验说明](dct_higher_approx/README.md) |
| 显著性检测与固定区域 | [单次 RC](../roi_selection/README.md) · [两次 RC](notes/DUAL_RC.md) · [U²-Net 对照](notes/DUAL_U2NET.md) |
| 早期电路实验 | [五应用](../circuit_processing/experiments/five_apps/README.md) · [独立面积评估](../circuit_processing/experiments/isolated_area/README.md) |
| 历史报表 | [15 批共 52 份文件](archive/README.md) |

两项 DCT 实验共用一份[配置文件](../circuit_processing/configs/circuits/dct_higher_approx.json)。早期实验保留原路径，避免影响脚本和测试。历史报表和[早期配置核对记录](archive/accepted_hardware.json)已分开存放，新的运行结果请另建批次。

## 专题说明

- [Bambu 补充说明](notes/ADD8U.md)
- 应用说明包括 [FIR 与 FFT](notes/FIR_FFT.md)、[FIR16、卷积与矩阵乘法](notes/BENCHMARK_APPS.md)。
- 面积对照包括 [总体比较](notes/AREA_COMPARISON.md)、[FIR7 区域判断](notes/FIR_ROI_EXPERIMENT.md)、[FIR7 位置更新](notes/FIR_POSITION_EXPERIMENT.md) 和 [其他应用的位置更新](notes/POSITION_APPS_EXPERIMENT.md)。

## 新实验的目录约定

每个实验在 `experiments/` 下使用单独的子目录。以下路径均相对于该子目录。

| 相对路径 | 内容 | 版本控制 |
| --- | --- | --- |
| `README.md` | 研究问题、对照组、指标定义、运行说明和对应图表 | 提交 |
| `config/` | 参数、随机种子、数据划分清单，使用相对路径 | 提交 |
| `scripts/` | 该实验独有的入口和汇总脚本 | 提交 |
| `results/<批次>/` | 本机输出、缓存和日志 | 默认忽略 |
| `report/` | 确认采用的表格、图片及来源记录 | 按需提交 |

同一实验的不同参数或重复运行按批次区分。复用的算法留在原模块，避免为每次实验复制源码。公开提交前确认文件中没有个人路径、密钥或未经许可分发的数据。
