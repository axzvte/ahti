# 图像显著性分析

| 位置 | 内容 |
| --- | --- |
| [src/](src/) | 显著性检测、掩膜处理、图像标注评价与可视化 |
| [tests/](tests/) | 分析和图表检查 |
| [requirements.txt](requirements.txt) | 本模块的 Python 依赖 |

图像目录由 `src/data_paths.py` 解析。显式传入的目录优先，默认先查看项目内的 `datasets/PASCAL-S`，再查看用户主目录中的 `datasets/PASCAL-S`。支持原始数据布局和项目内的规范布局，无需移动原图。

`--evaluation` 的取值中，`none` 表示不读标注，`objects` 表示使用人工掩膜，`full` 还需要眼动标注。数据导入及格式见[目录说明](../../datasets/README.md)。

可视化测试使用临时生成的样例。它独立于真实样本评价。

```bash
python core/roi_selection/tests/test_fixed_region_visualization.py
```

完整模块测试见[运行环境](../../docs/environment.md)。[固定 ROI 实验](../../experiments/01_fixed_roi/README.md)记录了运行命令、样本范围及图表来源。
