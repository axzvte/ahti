# 两次 U²-Net 检测与三组对照实验

运行入口：`roi_selection/dual_u2net_experiment.py`。三组使用同一模型、同一批图像、相同坐标规则和二值化阈值。

| CSV 中的方法名 | 区域定义 |
|---|---|
| `single_u2net` | 原图经过一次 U²-Net，显著性图按字节阈值128二值化 |
| `u2net_rc` | 首次 U²-Net 掩码与原图 RC 掩码取并集，RC仍采用原工程的Otsu阈值 |
| `dual_u2net` | 根据首次掩码抑制原图主体，再运行同一个U²-Net，取两次掩码并集 |

## 1. VSCode / WSL 准备

在本地 `ahti` 工程根目录运行：

```bash
git pull --ff-only origin main
source .venv/bin/activate
python -m pip install -r roi_selection/requirements-experiment.txt

export DATA_DIR="$HOME/datasets/PASCAL-S"
export U2NET_WEIGHTS="$HOME/projects/u2net_roi/U-2-Net/saved_models/u2net/u2net.pth"
```

权重路径使用原项目README中的位置；若文件在其他位置，修改 `U2NET_WEIGHTS`。模型结构已包含在工程中。

默认完整评价需要以下数据：

| 内容 | 相对于 `DATA_DIR` 的路径 |
|---|---|
| 原图 | `datasets/imgs/pascal/1.jpg` 至 `850.jpg` |
| 人工物体标注 | `datasets/masks/pascal/<id>.png` |
| 原始眼动数据 | `datasets/fixations/pascalFix.mat` |

只具备物体标注时可显式使用 `--evaluation objects`；只有原图时可使用 `--evaluation none`。缺失评价项目在CSV中留空，不会被记为0或用热力图代替真实注视点。

## 2. 先跑20张

```bash
python roi_selection/dual_u2net_experiment.py \
  --data "$DATA_DIR" --weights "$U2NET_WEIGHTS" \
  --count 20 --output roi_selection/results/dual_u2net_20
```

默认自动选择CPU或CUDA。需要指定GPU时增加 `--device cuda`。

先查看 `roi_selection/results/dual_u2net_20/examples/` 中的八格预览：原图、首次检测、抑制图、第二次检测、第二次新增区域、两次并集、U²-Net＋RC、人工标注。重点检查主体覆盖边缘是否被误检，以及新增区域在原图中是否合理。

## 3. 再跑850张

```bash
python roi_selection/dual_u2net_experiment.py \
  --data "$DATA_DIR" --weights "$U2NET_WEIGHTS" \
  --count 850 --output roi_selection/results/dual_u2net_850
```

20张先导与850张实验使用不同输出目录。默认两次实验均使用原图1—850的像素加权RGB均值作为填充值，使抑制设置一致。均值计算不使用人工标注或眼动数据。`--mean-count`只在小型数据调试时缩小该范围，正式比较应保持850。

### 中断后继续

重新执行**同一条命令**并增加 `--resume`：

```bash
python roi_selection/dual_u2net_experiment.py \
  --data "$DATA_DIR" --weights "$U2NET_WEIGHTS" \
  --count 850 --output roi_selection/results/dual_u2net_850 --resume
```

程序核对图像、标注、权重、模型源码、实验脚本和参数摘要；完全匹配时复用已完成的逐图结果。缺失或改变的生成文件会被重新生成。改变图像范围、设备选项或其他参数时使用新的输出目录。历史 `pred_masks/` 与原始数据只作为输入，输出写入指定实验目录。

## 4. 主要结果

| 文件或目录 | 查看内容 |
|---|---|
| `method_comparison.csv` | 三组逐图掩码指标的平均值：面积、Precision、Recall、IoU、真实注视点覆盖率 |
| `per_image.csv` | 上述指标的逐图结果，以及新增区域面积和新增区域Precision |
| `fixed_comparison.csv` | 各方法在80%—90%频率阈值下，最终固定矩形的平均指标；重点对比85%行 |
| `fixed_per_image.csv` | 固定矩形的逐图评价，`rectangle_exists`说明该阈值是否产生候选矩形 |
| `rectangles.csv` / `rectangles.json` | 高频点数、外接矩形、面积、连通域数、填充比例 |
| `examples/` | 前20张的八格预览，包含首次、抑制、第二次和新增区域 |
| `fixed_examples/<method>/` | 85%频率矩形在原图上的叠加效果 |
| `masks/<method>/` | 三组原尺寸二值掩码；另外保存RC、第二次、新增区域掩码 |
| `saliency/first/`、`saliency/second/`、`suppressed/` | 两轮灰度显著性图与实际送入第二次检测的图像 |
| `frequencies/`、`thresholds/` | 320×320频率图及各阈值的高频掩码、矩形掩码和预览 |
| `dataset_mean.json`、`protocol.json`、`records/` | 填充值、实验参数、来源摘要、状态和逐图原始输出范围 |

## 5. 计算口径

- **抑制操作：** 按原图尺寸的首次二值掩码，将对应像素替换为数据集每通道均值（四舍五入为8位值）；其他位置保持原像素，模型权重不变。第二次只将首次未选中的像素计入新增区域。首次为空或覆盖整图时，第二次无有效新增检测条件，直接跳过。
- **显著性阈值：** 两轮默认均为0.5，即灰度图 `>=round(0.5×255)=128`。预处理、逐轮min-max归一化和原尺寸恢复复用原工程逻辑，单次基线也在本次运行中重新生成。
- **归一化限制：** 归一化分数不等同于经过校准的概率。第二次整体输出较弱时，归一化也可能放大噪声；`records/<id>.json`记录两轮原始最小/最大/平均值，新增区域Precision与预览用于观察该问题。
- **固定区域：** 先逐图取并集，再按原工程的像素中心拉伸采样到320×320，统计所有选定图像中的出现频率，阈值80%—90%。850张的85%对应至少723张。外接矩形允许包含低频空隙，固定评价使用整个矩形；空候选按空掩码评价。
- **物体标注：** 默认人工标注灰度 `>=128`。PASCAL-S标注含多个等级，此口径只包含较高等级部分；可用 `--gt-threshold`做单独敏感性实验，比较时三组采用相同设置。
- **原始眼动：** MATLAB v7.3 `fixCell` 的前两行按1-based `[row,column]`读取，转换为Python索引。第三行辅助数据不参与计算；重复注视记录重复计数；无注视点时指标留空。
- **评价坐标与平均：** 逐图掩码在原图尺寸上与标注、注视点比较。固定矩形通过原图像素中心映射回原坐标后评价，不缩放人工标注或注视点。先逐图计算再取算术平均，各指标另列有效图片数。所有比率为0—1，显示百分比时乘100。
- **新增区域：** `added_area_fraction`为相对首次掩码新增的像素占整图比例，`added_precision`为新增像素落入人工标注的比例。区域扩大本身不能证明检测改善，应同时看Precision、Recall、IoU与面积。

这些固定区域在同一批图像上生成并评价，属于样本内的描述性对比。硬件流程当前仍校验既有RC联合统计格式，此实验目录不能直接作为 `ROI_RUN` 使用；先比较结果，再决定是否将新矩形用于硬件实验。

## 6. 开发验证

```bash
python -m unittest discover -s roi_selection/tests -v
```

测试涵盖主体抑制、两次并集、真实RC计算、坐标变换、85%阈值取整、矩形空隙、MATLAB眼动读取、断点恢复和三组报告。端到端测试采用合成图像和确定性推理替身；它验证流程与指标，不代表已经运行用户的预训练权重和850张真实图像。
