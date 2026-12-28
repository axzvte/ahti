# 固定区域评价

复用[方法比较](../01_rc_comparison/README.md)完成的批次，从仓库根目录执行。保留源批次名和引用关系。

```bash
python3 core/roi_selection/src/visualize_fixed_regions.py --result experiments/01_fixed_roi/01_rc_comparison/results/check_3 --output experiments/01_fixed_roi/02_fixed_roi_evaluation/results/check_3 --preview-count 0
```

历史 `dual_rc_850` 使用 20、30、40、50、60、70、80、85、90% 九档阈值。每张图有 3 种方法 × 9 档共 27 行评价。频次表示统计样本中的选中比例，矩形使用零起点、右下界不含的坐标。

| 输出 | 同批次来源 |
| --- | --- |
| `fixed_comparison.csv` | `fixed_per_image.csv` 按方法和阈值汇总，保留各指标有效样本数 |
| `rectangles.csv` | 各方法频次统计、选中面积与外接矩形面积，二者分列 |
| `fixed_region_visualization/threshold_overview.png` | 历史可视化目录的 `manifest.json` 记录源协议与频次数组摘要，两项均已核对 |

历史批次在统计样本上评价。独立验证另见[样本核对](../../../docs/dataset.md)。
