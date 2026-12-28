# 核心模块

此分支只有图像分析模块包含实现。两部分的迁移状态见[分支范围](../README.md#版本范围)。

| 模块 | 当前仓库内容 |
| --- | --- |
| [roi_selection](roi_selection/README.md) | 显著性分析源码、依赖清单和测试 |
| [configuration_search](configuration_search/README.md) | 预留模块说明，无执行入口 |

图像分析依赖见 [requirements.txt](roi_selection/requirements.txt)。共享的原始数据和应用源码分别由 [datasets](../datasets/README.md) 和 [benchmarks](../benchmarks/README.md) 管理。
