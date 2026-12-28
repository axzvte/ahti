# 核心模块

各模块的迁移状态见[验收记录](../docs/migration_status.md)。

| 模块 | 当前仓库内容 |
| --- | --- |
| [roi_selection](roi_selection/README.md) | 显著性分析源码、依赖清单和测试 |
| [configuration_search](configuration_search/README.md) | 近似单元静态选择、面积表校验、命令行和测试 |

图像分析依赖见 [requirements.txt](roi_selection/requirements.txt)。共享的原始数据和应用源码分别由 [datasets](../datasets/README.md) 和 [benchmarks](../benchmarks/README.md) 管理。
