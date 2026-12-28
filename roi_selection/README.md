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

安装、运行命令和指标说明见 [DUAL_U2NET.md](../experiments/notes/DUAL_U2NET.md)。

完成实验后，用 `visualize_fixed_regions.py --result <实验结果目录>` 读取 `dual_u2net_count.npy`，并排展示不同频率阈值下的高频像素、外接矩形和同一原图上的覆盖效果。默认80%—90%、前6张示例；支持自选阈值和图片，输出PNG与可切换阈值的本地HTML。只需NumPy与Pillow，不加载模型。详见 [固定区域可视化](../experiments/notes/DUAL_U2NET.md#6-不同频率阈值的固定区域可视化)。

## 两次RC实验

`dual_rc_experiment.py`使用原图的一次分割，在第一轮选出主要区域后，将其从第二轮候选与参考集合中排除，再计算剩余区域间的RC；原图像素保持不变。第二轮使用剩余区域的面积权重和Otsu阈值，并提供相对强度门槛以允许不补充。入口、参数与原理见 [DUAL_RC.md](../experiments/notes/DUAL_RC.md)。

运行只需 `requirements-rc.txt`，不依赖PyTorch或OpenCV。`visualize_fixed_regions.py`也能自动识别该结果并沿用其频率阈值，生成固定区域PNG与HTML。两次不重合由排除规则保证，效果应结合新增区域、面积和真实注视点验证。

## 单次 RC 的 80%–100% 频率统计

在工程根目录激活 Python 环境后，任选下面一条路径。默认使用编号 1 至 850 的图像，每次新建 `roi_selection/results/single_rc_850_时间戳/`，也可指定尚不存在的 `--output` 目录。

**已有双次 RC 结果**时，可直接读取其中第一轮的计数。只需 NumPy 和 Pillow。脚本校验实验状态、图像编号、网格尺寸及计数范围，仅读取 `protocol.json` 和 `frequencies/single_rc_count.npy`。

```bash
python roi_selection/single_rc_experiment.py --from-dual roi_selection/results/dual_rc_850
```

**从原图重新计算**时，使用工程已有的 `compute_rc` 和 Otsu 筛选，每张原图只检测一次。二值掩膜按像素中心拉伸采样到 320×320，常量响应产生空掩膜，仍计入分母。只需原图，无需标注、眼动文件和预训练模型。

```bash
python -m pip install -r roi_selection/requirements.txt
python roi_selection/single_rc_experiment.py --data "$HOME/datasets/PASCAL-S"
```

两种入口均可用 `--count N` 选择前 N 张。读取已有计数时，原实验必须恰好覆盖这 N 张。按整数检出次数判断每个阈值，最低次数为向上取整的 N × 阈值百分比。850 张图的 80%、85%、90%、100% 分别要求至少 680、723、765、850 次检出。

- `index.html` 和 `threshold_overview.png` 展示 21 个阈值。蓝色为高频像素，红框为全部达标像素的最小轴对齐外接矩形。
- `rectangles.csv` 和 `rectangles.json` 保存计数、面积比例（0 到 1）和从 0 开始的半开坐标 [left, top, right, bottom)。没有像素达标时坐标为 null，面积为 0。
- `thresholds/` 保存各阈值的原始高频掩膜、矩形掩膜及预览图。精确像素范围以掩膜为准。
- `summary.json`、`single_rc_count.npy` 和 `frequency_heatmap.png` 分别保存来源与最高检出频率、整数计数和频率热图。若最高检出频率低于 80%，全部矩形均为空。
