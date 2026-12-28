# 固定区域分析

本模块采用两次 RC 检测。第一轮、第二轮和并集的结果分别记录，第一轮结果可以作为单次 RC 对照。

| 文件 | 用途 |
| --- | --- |
| [color_saliency.py](color_saliency.py)、[dual_rc.py](dual_rc.py) | 图像显著性分析 |
| [dual_rc_experiment.py](dual_rc_experiment.py) | 图像集统计与评价 |
| [mask_utils.py](mask_utils.py)、[union_frequency_rectangles.py](union_frequency_rectangles.py) | 掩膜处理和两次检测并集的矩形统计 |
| [roi_evaluation.py](roi_evaluation.py) | 人工标注及眼动数据评价 |
| [visualize_fixed_regions.py](visualize_fixed_regions.py) | 已有统计结果的图表与预览 |
| [tests/](tests/) | 图像分析与可视化测试 |

基础依赖见 [requirements.txt](requirements.txt)，含眼动评价的完整依赖见 [requirements-rc.txt](requirements-rc.txt)。原图、显著性标注和眼动数据按同一图像编号对应。统计记录与可视化输出分开保存，避免把预览图当作标注数据。
