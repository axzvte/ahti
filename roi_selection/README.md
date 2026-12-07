# 固定重要区域

当前流程为 U²-Net 与 RC 联合统计。

1. 用预训练 U²-Net 得到原尺寸显著图，按字节阈值 128 生成二值掩膜。
2. 用 Felzenszwalb 分割生成区域，根据 Lab 颜色直方图差异、区域大小、质心距离计算 RC 分数。
3. 每张图的 RC 响应用 Otsu 二值化，严格大于阈值为前景，常量响应生成空掩膜。
4. 逐图取 U²-Net 与 RC 的并集，按像素中心直接拉伸采样到 320×320。
5. 统计同一坐标被多少张图选中，取频率至少 85% 的点，求最小外接矩形。

850 张图的 85% 阈值对应至少 723 张。高频点的外接框可以包含较低频位置。

`union_frequency_rectangles.py` 输出协议、逐图统计、掩膜、频率图、高频掩膜、矩形与预览。`color_saliency.py` 只保留 RC。`mask_utils.py` 提供采样、Otsu 与导出函数。`infer_u2net.py` 和 `batch_infer_u2net.py` 负责预训练模型推理。

第三方模型结构和许可证在 `third_party/U-2-Net/`，权重通过 `--weights` 指定。运行命令见根目录 README。

## 两次 U²-Net 对照实验

新增 `dual_u2net_experiment.py`：首次掩码外扩3像素后，用OpenCV Telea邻域修复遮掩主体，再检测并融合。第二次仅接收修复区外的新增像素。自动对比单次U²-Net、U²-Net＋RC和两次U²-Net，同时生成逐图掩码与固定矩形的物体标注/真实眼动评价。支持20张先导、850张全量和 `--resume` 断点继续，原均值填充可用 `--suppression mean` 运行。

安装、运行命令和指标说明见 [DUAL_U2NET.md](DUAL_U2NET.md)。

完成实验后，用 `visualize_fixed_regions.py --result <实验结果目录>` 读取 `dual_u2net_count.npy`，并排展示不同频率阈值下的高频像素、外接矩形和同一原图上的覆盖效果。默认80%—90%、前6张示例；支持自选阈值和图片，输出PNG与可切换阈值的本地HTML。只需NumPy与Pillow，不加载模型。详见 [固定区域可视化](DUAL_U2NET.md#6-不同频率阈值的固定区域可视化)。
