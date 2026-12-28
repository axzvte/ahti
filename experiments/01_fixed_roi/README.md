# 01 固定 ROI

[方法比较](01_rc_comparison/README.md) 先生成逐图结果和统计频次。[固定区域评价](02_fixed_roi_evaluation/README.md) 复用同批次的频次图与矩形。公共算法保存在 [core/roi_selection](../../core/roi_selection/README.md)。

已核对的历史批次为 `dual_rc_20` 和 `dual_rc_850`。分别使用 PASCAL-S 编号 1–20 和 1–850，二者为包含关系。协议均标记完成，网格 320，人工掩膜阈值 128，评价模式 full。输入摘要已核对。本机协议中 7 个脚本的摘要有 4 个与 c65cfbb 对应文件一致，实际执行提交待确认。请保留原始 `protocol.json`。

[其他早期方法](https://github.com/axzvte/ahti/tree/f715d96a352cd8cc6bd4d13e78b5506ec41b3f8a/roi_selection) 留在历史分支。早期联合区域和两次 RC 是不同统计来源。
