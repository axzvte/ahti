# 两次 U²-Net 检测与三组对照实验

运行入口：`roi_selection/dual_u2net_experiment.py`。三组使用同一模型、同一批图像、相同坐标规则和二值化阈值。

| CSV 中的方法名 | 区域定义 |
|---|---|
| `single_u2net` | 原图经过一次 U²-Net，显著性图按字节阈值128二值化 |
| `u2net_rc` | 首次 U²-Net 掩码与原图 RC 掩码取并集，RC仍采用原工程的Otsu阈值 |
| `dual_u2net` | 首次掩码外扩后用Telea修复主体，再运行同一个U²-Net；首次掩码与修复区外的第二次新增像素取并集 |

默认遮掩只做两步：**原尺寸掩码外扩3像素，调用 `cv2.inpaint(..., 3, cv2.INPAINT_TELEA)`**。不需要额外模型权重。`--mask-dilate`与`--inpaint-radius`均以原图像素为单位；这两个3像素值是先导实验起点，实际效果由图像验证。

## 1. VSCode / WSL 准备

在本地 `ahti` 工程根目录运行：

```bash
git fetch origin
git switch codex/dual-u2net-roi
git pull --ff-only origin codex/dual-u2net-roi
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
  --count 20 --output roi_selection/results/dual_u2net_telea_20
```

默认自动选择CPU或CUDA。需要指定GPU时增加 `--device cuda`。

先查看 `roi_selection/results/dual_u2net_telea_20/examples/` 中的八格预览：原图、首次检测、Telea修复图、第二次检测、第二次新增区域、两次并集、U²-Net＋RC、人工标注。重点检查主体轮廓是否仍然明显、修复边缘是否被误检，以及新增区域在原图中是否合理。

请使用这个新目录，避免与旧均值填充结果混合。新版本不支持用 `--resume` 续跑旧脚本的实验。需要调整时可增加 `--mask-dilate 1 --inpaint-radius 3`；若只想比较填充方式，可用 `--mask-dilate 0` 关闭外扩。

## 3. 再跑850张

```bash
python roi_selection/dual_u2net_experiment.py \
  --data "$DATA_DIR" --weights "$U2NET_WEIGHTS" \
  --count 850 --output roi_selection/results/dual_u2net_telea_850
```

20张先导与850张实验使用不同输出目录。Telea只读取本次选定的图片，不计算数据集均值，因此20张先导无需读取其余830张原图。需要运行原均值填充对照时，增加 `--suppression mean` 并换一个输出目录；只有该模式会使用原图1—850的像素加权RGB均值，`--mean-count`也只在该模式下生效。

### 中断后继续

重新执行**同一条命令**并增加 `--resume`：

```bash
python roi_selection/dual_u2net_experiment.py \
  --data "$DATA_DIR" --weights "$U2NET_WEIGHTS" \
  --count 850 --output roi_selection/results/dual_u2net_telea_850 --resume
```

程序核对图像、标注、权重、模型源码、实验脚本和参数摘要；完全匹配时复用已完成的逐图结果。缺失或改变的生成文件会被重新生成。改变遮掩方法、外扩半径、修复半径、图像范围、设备或其他有效参数时使用新的输出目录。历史 `pred_masks/` 与原始数据只作为输入，输出写入指定实验目录。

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
| `masks/suppression/` | 实际修复范围，Telea模式下包含外扩边缘；该范围内的第二次响应不计入新增区域 |
| `saliency/first/`、`saliency/second/`、`suppressed/` | 两轮灰度显著性图与实际送入第二次检测的图像 |
| `frequencies/`、`thresholds/` | 320×320频率图及各阈值的高频掩码、矩形掩码和预览 |
| `protocol.json`、`records/` | 遮掩参数、OpenCV版本、来源摘要、状态、逐图原始输出范围和第二次响应落回修复区的比例 |
| `dataset_mean.json` | 仅均值填充模式生成，保存填充值及其来源 |

## 5. 计算口径

- **Telea遮掩：** 用半径3像素的椭圆核外扩首次原尺寸掩码，再用半径3像素的Telea邻域修复填补。实际修复范围外逐像素保留原图。第二次仅将实际修复区外的位置计入新增区域，再与完整首次掩码取并集。首次掩码为空或外扩后覆盖整图时跳过第二次；整图遮掩时无可用背景，预览填为黑色。
- **均值对照：** `--suppression mean`仍按原首次掩码填入数据集通道均值，不执行外扩，复现原遮掩策略。两种模式的掩码、预览和结果均应使用独立目录保存。
- **显著性阈值：** 两轮默认均为0.5，即灰度图 `>=round(0.5×255)=128`。预处理、逐轮min-max归一化和原尺寸恢复复用原工程逻辑，单次基线也在本次运行中重新生成。
- **归一化限制：** 归一化分数不等同于经过校准的概率。第二次整体输出较弱时，归一化也可能放大噪声；`records/<id>.json`记录两轮原始最小/最大/平均值，新增区域Precision与预览用于观察该问题。
- **固定区域：** 先逐图取并集，再按原工程的像素中心拉伸采样到320×320，统计所有选定图像中的出现频率，阈值80%—90%。850张的85%对应至少723张。外接矩形允许包含低频空隙，固定评价使用整个矩形；空候选按空掩码评价。
- **物体标注：** 默认人工标注灰度 `>=128`。PASCAL-S标注含多个等级，此口径只包含较高等级部分；可用 `--gt-threshold`做单独敏感性实验，比较时三组采用相同设置。
- **原始眼动：** MATLAB v7.3 `fixCell` 的前两行按1-based `[row,column]`读取，转换为Python索引。第三行辅助数据不参与计算；重复注视记录重复计数；无注视点时指标留空。
- **评价坐标与平均：** 逐图掩码在原图尺寸上与标注、注视点比较。固定矩形通过原图像素中心映射回原坐标后评价，不缩放人工标注或注视点。先逐图计算再取算术平均，各指标另列有效图片数。所有比率为0—1，显示百分比时乘100。
- **新增区域：** `added_area_fraction`为相对首次掩码新增的像素占整图比例，`added_precision`为新增像素落入人工物体标注的比例。这些物体指标不直接判定背景灯光、街道等新增结构是否有价值，应结合真实注视点覆盖率、面积和可视化判断。`records/<id>.json`中的 `second.suppression_overlap_fraction`表示第二次掩码落入修复区的像素占第二次掩码的比例，在排除修复区之前计算，便于观察是否仍重复识别主体。

这些固定区域在同一批图像上生成并评价，属于样本内的描述性对比。硬件流程当前仍校验既有RC联合统计格式，此实验目录不能直接作为 `ROI_RUN` 使用；先比较结果，再决定是否将新矩形用于硬件实验。

## 6. 不同频率阈值的固定区域可视化

850张图像已跑完后，在工程根目录执行以下命令。可视化读取本次两次并集的 `frequencies/dual_u2net_count.npy` 与 `protocol.json`，不重新检测，也不需要权重、人工标注或眼动文件。只依赖已有的NumPy和Pillow，原实验文件保持不变。

```bash
git fetch origin
git switch codex/dual-u2net-roi
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate

python roi_selection/visualize_fixed_regions.py \
  --result roi_selection/results/dual_u2net_telea_850 \
  --data "$HOME/datasets/PASCAL-S"
```

若原850张结果保存在其他目录，修改 `--result`。省略 `--data` 时沿用原实验保存的数据集根目录；数据集移动后需显式指定新位置。默认生成80%、81%、……、90%共11个阈值的并排对比，并选本次实验的前6张原图展示覆盖情况。

默认输出目录为 `<实验结果目录>/fixed_region_visualization/`：

| 文件或目录 | 查看内容 |
|---|---|
| `index.html` | 用浏览器打开；拖动滑块切换阈值，选择示例图，同时查看高频区域、原图与固定矩形覆盖 |
| `threshold_overview.png` | 在VSCode直接打开；各阈值的高频像素（蓝色）、外接矩形（红框）并排对比 |
| `examples/image_001_thresholds.png` 等 | 同一原图及各阈值的最终固定矩形覆盖，红色填充整个固定矩形 |
| `frequency_heatmap.png` | 两次并集的跨图像检出频率热图，统一0—1色阶 |
| `rectangles.csv` / `rectangles.json` | 每个阈值的最低检出张数、高频像素面积、固定矩形面积与坐标 |
| `thresholds/` | 各阈值的高频掩码、矩形掩码和蓝色区域预览 |
| `examples/image_<id>/` | 原图以及各阈值的原尺寸矩形覆盖图 |
| `manifest.json` | 来源文件摘要、阈值、示例图片编号和坐标口径 |

每个对比面板标注频率阈值、最低检出张数、高频像素面积占比、固定矩形面积占比及坐标。**高频像素和外接矩形分别标注面积**，因为矩形可能包含低频空隙。面积与坐标均以原实验的统一网格为准；叠加原图时沿用原评价中的像素中心映射，原图保持宽高比。无像素达到阈值时显示 `EMPTY`，原图不添加矩形。

如需扩大阈值范围并指定示例图片，可直接重新筛选已保存计数，仍然无需重跑模型：

```bash
python roi_selection/visualize_fixed_regions.py \
  --result roi_selection/results/dual_u2net_telea_850 \
  --data "$HOME/datasets/PASCAL-S" \
  --thresholds 30 40 50 60 70 80 85 90 \
  --image-ids 1 50 100 \
  --output roi_selection/results/dual_u2net_telea_850/fixed_region_visualization_wide
```

`--preview-count 12`可显示前12张，`--image-ids`优先于该参数；`--preview-count 0`只生成区域对比图和HTML，不要求原图文件。每次使用新的输出目录，已有目录不会被覆盖。可视化仅接受状态为 `completed` 的本实验输出，使用保存的整数计数判断阈值，例如850张的85%为至少723张，而不是对浮点频率四舍五入。

## 7. 开发验证

```bash
python -m unittest discover -s roi_selection/tests -v
```

测试包含真实OpenCV Telea修复（已知平坦背景上的剪影消除、修复区外像素保持、修复边缘排除及整图遮掩），以及两次并集、真实RC计算、坐标变换、MATLAB眼动读取、断点恢复和三组报告。端到端测试采用合成图像和确定性U²-Net推理替身，真实图像上的检测效果仍需使用本地预训练权重运行确认。

可视化另用已知整数计数验证阈值边界、低频空隙、空区域、非正方形原图映射及原实验文件保持；可单独运行 `python -m unittest discover -s roi_selection/tests -p test_fixed_region_visualization.py -v`，不依赖模型或OpenCV。
