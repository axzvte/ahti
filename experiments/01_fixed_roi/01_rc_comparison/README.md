# 单次与两次 RC 比较

比较 single_rc、second_rc、dual_rc。按[环境说明](../../../docs/environment.md)安装依赖并接入 PASCAL-S 后，在仓库根目录执行小样本检查。输出目录须为新批次。

```bash
python3 core/roi_selection/src/dual_rc_experiment.py --start 1 --count 3 --evaluation full --preview-count 0 --output experiments/01_fixed_roi/01_rc_comparison/results/check_3
```

[公共入口](../../../core/roi_selection/src/dual_rc_experiment.py) 支持 `--data` 显式指定数据根目录。三张图仅用于检查流程。

| 批次内文件 | 用途 |
| --- | --- |
| `protocol.json`、`summary.json` | 样本、代码摘要、参数、运行状态与实际数量 |
| `per_image.csv` → `method_comparison.csv` | 分方法汇总面积占比、精确率、召回率、IoU 和眼动点覆盖率 |
| `diagnostics.csv` | 查看第二次选择被跳过的原因 |
| `dual_rc_threshold_overview.png` | 同批次各阈值的区域概览 |

历史 20 张和 850 张批次的逐图表均为每图 3 行。均值应同时引用各指标的 `*_valid_images`，存在空掩膜时有效数量可能小于总图数。
