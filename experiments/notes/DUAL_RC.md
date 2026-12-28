# 两次RC：排除已选区域后重新计算

入口：`roi_selection/dual_rc_experiment.py`。核心：`roi_selection/dual_rc.py`。

原图只分割一次；首次RC沿用原工程的区域特征、空间距离和Otsu筛选。第二轮把首次选中的区域同时从候选与比较参考中排除，在剩余区域间重新计算RC。整个过程不修改原图像素，不做灰色填充或图像修复，不需要U²-Net、权重或额外模型。

这是基于原RC计算方式提出的实验性扩展。原始RC依据可参见 [Cheng等，Global Contrast Based Salient Region Detection](https://faculty.ist.psu.edu/suh972/Saliency_TPAMI15.pdf) 的区域对比部分；该论文不构成对本工程“两次RC”效果的证明。

## 1. VSCode / WSL：先跑20张

在 `ahti` 工程根目录运行：

```bash
git fetch origin
git switch codex/dual-u2net-roi
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate
python -m pip install -r roi_selection/requirements-rc.txt

python roi_selection/dual_rc_experiment.py \
  --data "$HOME/datasets/PASCAL-S" \
  --count 20 \
  --output roi_selection/results/dual_rc_20
```

默认完整评价使用PASCAL-S原图、人工物体标注和原始注视点：

| 内容 | 相对于数据集根目录的路径 |
|---|---|
| 原图 | `datasets/imgs/pascal/<id>.jpg` |
| 人工物体标注 | `datasets/masks/pascal/<id>.png` |
| 原始注视点 | `datasets/fixations/pascalFix.mat` |

只有原图和物体标注时增加 `--evaluation objects`；只有原图时增加 `--evaluation none`，相应评价指标留空。先查看 `examples/image_001.png` 等八格预览，包含首次响应、首次选择、被排除区域、第二轮响应、第二轮选择及并集。灰色区域仅用于说明被排除的范围，不是第二轮输入；两轮响应采用同一幅图内的公共显示尺度。

## 2. 核心计算与简单的拒绝补充条件

记固定的区域对比矩阵为 $K_{ij}$，其中包含原工程的特征距离与空间距离权重；$n_j$ 是区域像素数。首次计算为：

$$S_1(i)=\sum_j K_{ij}\frac{n_j}{\sum_k n_k}.$$

首次Otsu选择区域集合 $A$，剩余区域集合为 $B$。第二次计算为：

$$S_2(i)=\begin{cases}\displaystyle\sum_{j\in B}K_{ij}\frac{n_j}{\sum_{k\in B}n_k}, & i\in B,\\0, & i\in A.\end{cases}$$

第二轮的Otsu只使用剩余像素的响应，排除区域的零分不会参与阈值估计。两次Otsu都按原图像素数量加权，而非每个区域一票。分割、特征和对比矩阵只计算一次，第二轮复用矩阵中的剩余区域部分，并将面积权重重新归一化。

为避免剩余响应非常弱时仍强行补充，默认要求：

$$\max_{i\in B}S_2(i)\geq0.1\max_iS_1(i).$$

`--second-min-ratio 0.1`是可调的工程筛选参数，不是原RC论文规定的阈值，也不是重要性概率。设为0可关闭该强度门槛；首次为空、剩余不足两个区域或剩余响应为常量时仍不补充。参数变化需使用新输出目录。最终保留完整首次掩码，与第二轮选择取并集。

**两轮不重合由候选排除规则保证，不能用零重合率证明第二轮发现了有效重要区域。**需要结合新增区域面积、原始注视点覆盖率及原图预览判断。物体标注对灯光、道路等背景结构的覆盖可能有限，应分别解释物体指标与眼动指标。

## 3. 结果与频率阈值可视化

| 文件或目录 | 内容 |
|---|---|
| `examples/` | 前20张的八格检测预览 |
| `masks/single_rc/`、`masks/second_rc/`、`masks/dual_rc/` | 原尺寸首次、第二轮新增、两次并集掩码 |
| `method_comparison.csv`、`per_image.csv` | 三组掩码的面积、Precision、Recall、IoU、原始注视点覆盖率及新增区域指标 |
| `diagnostics.csv` | 逐图区域数、两轮原始最大响应、相对强度、Otsu阈值和第二轮选择/跳过原因 |
| `responses/first/`、`responses/second/` | 原尺寸、未做min-max归一化的浮点RC响应 `.npy` |
| `regions/<id>.npz` | 区域标签、像素数和两轮区域分数，便于复核 |
| `frequencies/` | 三组统一坐标的整数计数、频率数组和热图 |
| `dual_rc_threshold_overview.png` | 两次并集在各频率阈值下的高频像素及外接矩形 |
| `rectangles.csv`、`rectangles.json` | 各组、各阈值的高频像素面积与实际外接矩形面积/坐标 |
| `fixed_comparison.csv`、`fixed_per_image.csv` | 实际固定矩形的平均及逐图评价 |
| `summary.json` | 每组最高检出频率、第二轮状态计数，便于解释空区域 |
| `protocol.json`、`records/` | 参数、来源摘要、状态与断点缓存记录 |

默认频率阈值为20%、30%、40%、50%、60%、70%、80%、85%、90%，用于观察实际分布，仍保留85%候选。无点达到阈值时如实输出空区域，不承诺一定得到85%的固定矩形。

查看同一原图在各阈值下的覆盖以及本地HTML滑块：

```bash
python roi_selection/visualize_fixed_regions.py \
  --result roi_selection/results/dual_rc_20 \
  --data "$HOME/datasets/PASCAL-S"
```

脚本自动识别RC结果，默认沿用实验记录中的阈值，输出到结果目录下的 `fixed_region_visualization/`。打开 `index.html` 或 `threshold_overview.png`、`examples/image_001_thresholds.png`。使用 `--thresholds 30 50 70 85`可自选阈值，`--image-ids 1 10 20`可自选本次实验中的示例；再次生成需用 `--output`指定新目录。

坐标沿用原工程：原图掩码按像素中心拉伸到统一网格（默认320×320），频率按所有选定图片计数。固定矩形为高频像素的外接框，可包含低频空隙；评价按原图像素中心映射，不缩放物体标注和注视点。指标采用逐图算术平均，未定义值留空。人工物体标注默认灰度≥128，原始注视点按MATLAB的1-based `[row,column]`读取，重复点重复计数。

## 4. 跑850张与断点继续

20张检查完成后换新目录：

```bash
python roi_selection/dual_rc_experiment.py \
  --data "$HOME/datasets/PASCAL-S" \
  --count 850 \
  --output roi_selection/results/dual_rc_850
```

中断后在**完全相同的命令**上增加 `--resume`。程序核对输入、参数、代码与依赖版本；相同时复用逐图记录，缺失或损坏的掩码/响应会重新计算。改变参数时换新目录。结果不覆盖原U²-Net实验。

电路流程现已支持直接读取此统计目录。使用90%外接矩形时，设置 `ROI_RUN="$PWD/roi_selection/results/dual_rc_850"`、`ROI_THRESHOLD=90`，新建电路 `RUN_DIR`，重新生成两套基准配置、验证图片并综合面积。具体命令见 [根目录README第2.1节](../../README.md#21-使用两次rc的90结果重跑电路)。采用完整外接矩形进行触发判断和ROI评价，不将不规则高频掩码转换为位置存储表。

固定区域在这批图像上生成并评价，属于样本内描述性统计；高频仅表示模型在相同坐标的选择稳定性，人类关注一致性与跨图像泛化需要另外验证。

## 5. 验证

```bash
python -m unittest discover -s roi_selection/tests -p test_dual_rc.py -v
```

测试包含可手算的两轮区域分数、弱剩余响应的拒绝补充、均匀图像、真实分割与单次RC逐像素一致、原图保持、完整标注/眼动评价、缓存复用和损坏恢复，以及RC固定区域可视化。真实PASCAL-S图像上的效果仍需本地运行验证。
