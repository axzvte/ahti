# 04 硬件开销

[报表索引](../report_index.csv) 中筛选 `area_summary.csv` 可得 19 份面积记录。批次链接保留各自的运行目录。表内行数不代表独立实验次数。

| 批次 | 记录范围 | 文件数 |
| --- | --- | ---: |
| [area_compare](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/area_compare) | 精确、基准与处理后面积 | 1 |
| [bambu_add8u](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/bambu_add8u) | 外部加法器 | 1 |
| [bambu_fir7](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/bambu_fir7) | FIR7 两次运行 | 2 |
| [dc_area](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/dc_area) | 分运行目录的面积汇总 | 9 |
| [fir_position](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/fir_position) | FIR 位置控制 | 1 |
| [fir_roi](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/fir_roi) | FIR 区域逻辑 | 1 |
| [five_apps_200_20261210_193652](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/five_apps_200_20261210_193652) | 五应用，关联图像质量批次 | 1 |
| [five_apps_strong_200_20261210_213949](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/five_apps_strong_200_20261210_213949) | 五应用另一组基准，关联图像质量批次 | 1 |
| [isolated_area_20261211_105739](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/isolated_area_20261211_105739) | 独立模块面积，保留 report_recovery 层级 | 1 |
| [position_apps](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive/2026-12-25/position_apps) | 多应用位置控制 | 1 |

引用时记录应用、设计版本、面积列、参考基准和综合约束。以 `area_compare` 为例，`total_overhead` 为处理后面积减基准面积，`total_overhead_percent` 的分母是基准面积。对精确版本的差值另列。其他批次按各表原字段及[专题说明](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/notes)解读。

归档不含完整中间文件，无法从汇总表确认的库版本、执行提交和时序约束仍待核对。这里没有运行综合，也未用 IP 元数据替代电路面积。
