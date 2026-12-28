# 论文实验与历史记录

| 研究问题 | 可查内容 | 状态 |
| --- | --- | --- |
| [01 固定 ROI](01_fixed_roi/README.md) | RC 方法比较、固定区域评价和图表来源 | 共用实现可运行，批次在本机 |
| [02 图像质量](02_image_quality/README.md) | 7 批 PSNR、统计集与测试集关系 | 历史报表 |
| 03 误差评估 | [单元误差元数据](../ip_library/metadata/unit_error_bounds.json) | 尚无单独实验批次，目录待建 |
| [04 硬件开销](04_hardware_overhead/README.md) | 10 批面积记录，共 19 份 CSV | 历史报表，未重跑综合 |
| [高近似 DCT](dct_higher_approx/README.md) / [BSDS500](dct_bsds500/README.md) | 配置关系、样本映射和原始脚本位置 | 两处都只有说明 |

质量和面积有 2 批共用，去重后共 15 批。[报表索引](report_index.csv) 逐文件记录路径、Git 对象、数据行数或完成数、配置摘要和固定链接。[原归档](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive) 还包含独立的 `accepted_hardware.json`，它是早期配置记录，未计入 52 份报表。

## 新批次记录

有实际内容时再建立 `configs/`、`scripts/`、`results/<批次>/`、`figures/` 和 `tables/`。参数引用公共配置与本地划分清单。原图和预处理输出不进 Git。

每批记录实际运行提交、输入数据与清单、参数、计划数、完成数、失败原因、指标定义和输出路径。每张图表记录批次、源文件、筛选条件和生成程序。历史文件的提交只代表保存版本，无法确认执行提交的批次应标为未知。
