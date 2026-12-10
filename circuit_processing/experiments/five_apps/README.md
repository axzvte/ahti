# 五应用、200张图片、固定90%矩形实验

本轮只选 DCT、FIR16、FFT8、2×2矩阵乘法、3×3卷积。沿用850张图片的两次RC统计结果：90%外接矩形 `[129,140,188,199)`，面积3.3994%。200张图片用于质量验证，不重新统计ROI。

## 运行

在仓库根目录执行，DC需要在当前终端中能正常取得许可证。程序默认使用 `$HOME/Synopsys/dc2016/bin/dc_shell` 和 `$HOME/techlib/nangate45/stdcells.db`，也可以通过 `DC_SHELL`、`DC_LIB`、`DC_PERIOD` 指定。默认时钟约束10 ns。

```bash
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate
python -m pip install -r circuit_processing/requirements.txt

# Ubuntu中尚未安装这些依赖时执行一次：
# sudo apt install build-essential cmake libopencv-dev iverilog

export EXP_RUN="$PWD/circuit_processing/results/five_apps_200_$(date +%Y%m%d_%H%M%S)"

python circuit_processing/experiments/five_apps/run.py all \
  --roi-run "$PWD/roi_selection/results/dual_rc_850" \
  --data "$HOME/datasets/PASCAL-S/datasets/imgs/pascal" \
  --start 1 --count 200 \
  --output "$EXP_RUN"
```

默认在本次结果目录中单独用CMake编译验证器，不覆盖旧工程的build目录。程序依次完成：独立基准预设→重新编码与认证→冻结配置→生成RTL→准备同一批图片→图像评价→三种定位RTL的等价验证→DC综合→统一报表。日志在 `$EXP_RUN/logs/`；图像阶段会在终端逐张显示进度，DC输出写入对应日志。

## 重新设立基准的含义

`baselines.json` 是本轮独立的基准预设。默认保留此前已审计的单元组合，重新读取当前C内核，生成本轮IR并认证、冻结；不声称默认组合是一套全新搜索得到的更优基准。这样能够把定位电路优化和运算结构变化分开评价。

| 应用 | 可替换加法组 | 默认近似组 | 其他组 |
|---|---:|---|---|
| DCT | 32 | 5QC：8、10、26、27 | 精确 |
| FIR16 | 15 | 5TE：0–7 | 精确 |
| FFT8 | 48 | 5QC：偶数组0–46 | 精确 |
| 2×2矩阵乘法 | 4 | 5TE：0–3 | — |
| 3×3卷积 | 8 | 5QC：0–5 | 精确 |

如需调整基准，复制并编辑预设，用 `--preset 新文件.json` 在**新结果目录**运行。未列出的加法组保持精确；非法组号、重复分配、不能通过全局30 dB误差上界认证的组合会被拒绝。整个数据批次使用每应用一套固定配置，不按图片调整。当前沿用经过审计的12位有符号近似加法单元；8位像素输入不意味着中间运算也只有8位。

## 较强近似基准与补偿对照

上一轮默认预设的五个应用都未发生单元替换。要用较强近似基准观察替换，使用新模式和**新结果目录**：

```bash
export EXP_RUN="$PWD/circuit_processing/results/five_apps_strong_200_$(date +%Y%m%d_%H%M%S)"
python circuit_processing/experiments/five_apps/run.py all \
  --compensation-study \
  --roi-run "$PWD/roi_selection/results/dual_rc_850" \
  --data "$HOME/datasets/PASCAL-S/datasets/imgs/pascal" \
  --start 1 --count 200 \
  --output "$EXP_RUN"
```

默认读取独立文件 `strong_baselines.json`，不会覆盖原来的 `baselines.json`。也可以用 `--preset` 指定另一套预设。ROI、图像编号、运算结构、量化规则和LFSR定位方式保持原有口径。

| 应用 | 相对上一轮的基准变化 | 当前选择器的补偿结果（组号） |
|---|---|---|
| DCT | 组8：5QC→5L8，WCE 1→2 | 组8：5L8→5QC |
| FIR16 | 组0–7：5TE→5PD，WCE 9→19 | 组0、1、2：5PD→5TE |
| FFT8 | 偶数组0–46：5QC→5L8，WCE 1→2 | 组0、4、8、10、14：5L8→5QC |
| 2×2矩阵乘法 | 组0、2、3：5TE→5Z0；组1：5TE→5PD，WCE分别9→86、9→19 | 组0、2：5Z0→5PD |
| 3×3卷积 | 组0–5：5QC→5TE，WCE 1→9 | 组0–4：5TE→5RP |

这里的“近似程度更大”指所换IP的已审计最坏误差WCE增大；不预先假定每张图片的实测误差都变大，也不保证面积一定变小。五套新基准在加入扰动前，仍各自通过全局30 dB的误差上界认证。

程序重新冻结原预设作为参考，把上一轮选中扰动的**结构估计强度**作为本轮下限，然后使用原有选择器重新选点和替换。节点、位号或DCT阶段可以与上一轮不同，会写入配置。本轮“仅扰动”与“替换后”两个对照始终使用**相同节点、位号和LFSR定位电路**，只改变算术单元。

只有所选扰动在新基准上的范围安全检查通过、误差上界超过预算，且真正替换后能恢复认证，才接受这套配置；不添加无作用的替换。若自定义预设不能满足这些条件，程序会明确报错。MSE预算为 `255²/1000 = 65.025`。

报告增加以下数据：

- `flip_only_global_psnr_*`、`flip_only_roi_psnr_*`：仅扰动、不替换的实测质量。
- `replacement_count`：实际静态替换的加法组数，配置表列出原单元、新单元和组号。
- `flip_only_global_fail`：仅扰动时实测全局PSNR低于30 dB的图片数。
- `measured_restored_global_pass`：仅扰动不通过、替换后通过的真实图片数。若为0就如实报告0，不把“误差界超预算”当成“实测失败”。
- `flip_only_area`：仅扰动的LFSR电路面积；`flip_overhead` 为其相对新基准的净差；`compensation_overhead` 为同LFSR定位下替换前后的净面积差；`added_area`仍为最终电路相对新基准的总净差。差值可能因完整电路重新映射而为负，不是模块独立面积。
- `images/运行编号/flip_only_comparisons/`：仅扰动的精确/基准/扰动对比图；原 `comparisons/` 保留最终配置对比图。
- `hardware/flip_verification/verification.json`：仅扰动版本的二进制/LFSR整帧真实输出等价验证。

本轮研究模式生成35个综合目标：每应用精确、基准、原定位仅扰动、原定位最终、二进制事件最终、LFSR最终，以及LFSR仅扰动。总表的正式“最终面积”仍只取LFSR最终版本。DC失败后的续跑命令仍是 `dc --output "$EXP_RUN"`，无需重复指定研究模式。

## 输出

| 文件/目录（相对EXP_RUN） | 内容 |
|---|---|
| `report.xlsx` | 五应用总表、近似单元使用、固定配置、每图指标及分应用页 |
| `summary.csv` | 处理前后全图PSNR均值/最低值，处理后ROI PSNR均值/最低值，面积和开销 |
| `per_image.csv` | 所有应用、所有图片的完整评价记录 |
| `unit_usage.csv` | 基准/处理后单元类型、组号、展开图运算次数、RTL近似IP实例数 |
| `rtl_ip_instances.csv` | 逐个近似IP实例名称及来源 |
| `fixed_config.csv`、`configurations.json` | 矩形、选中节点/组、翻转位、实际替换列表、误差上界、LFSR位宽/抽头/种子、采样规则 |
| `baseline_preset.json`、`baseline_profiles/`、`frozen.json` | 独立基准和全部最终冻结决策、源码指纹 |
| `images/本次编号/comparisons/` | 每应用每图片的精确/基准/处理后三幅对比PNG，含PSNR标注 |
| `hardware/verification/verification.json` | 真实RTL位置/输出等价验证，包括暂停、复位、重启和帧末 |
| `hardware/dc/本次编号/` | 每个目标的面积、时序、约束、网表、工艺库指纹及原始面积表 |
| `report.json` | 本轮状态、指标口径、精确结果目录和ROI来源 |

最终 `processed_area` 明确取 **`lfsr_events`**。DC另外保留原二进制定位和二进制事件定位作为对照，不会将旧版 `processed` 的面积混入最终处理后数据。额外面积=`处理后−基准`，开销百分比以基准面积为分母；负差值如实保留，它表示整个电路综合后的净变化，并不表示控制模块具有负面积。面积应结合各目标的 `timing.rpt` 和 `constraints.rpt` 阅读。

PSNR以**同应用精确输出**为参考，单位dB；总表给出逐图PSNR的算术平均和最低值，同时保留无限值数量、有限值平均和最差图片。每张图全局30 dB检查和ROI下降次数分别列出，不把ROI下降作为每张图必然通过的保证。

## 综合失败后续跑

如图片已跑完、DC因许可证或环境失败，先修复DC环境，然后在相同终端执行：

```bash
python circuit_processing/experiments/five_apps/run.py dc --output "$EXP_RUN"
```

它会复用相同的冻结配置、输入图片和已通过的RTL验证，生成新的DC结果子目录并刷新总报表。综合前的报表仍可查看图片指标，面积留空，状态是 `images_complete_area_pending`。如果只是重导出报表：

```bash
python circuit_processing/experiments/five_apps/run.py report --output "$EXP_RUN"
```

也可依次使用 `prepare`（需ROI/data参数）、`images`、`rtl-check`、`dc`；后三者只需 `--output`。`images` 可选 `--binary 已编译验证器`，此时会记录这是外部二进制而非本轮重新编译。为避免混用旧结果，源码、冻结配置、输入图片或已记录结果发生改变时会拒绝续跑，需使用新的结果目录。

## 评价范围

图像PSNR由当前C++通用IR执行器计算；RTL另外验证三种定位下的触发、协议及输出等价，不将此描述为200张图片的完整RTL协同仿真。窗口/块输入打包由外部提供，不计外部整帧存储器面积；新增位置状态、事件标志、有效信号/阶段控制、翻转和实际替换逻辑计入DC综合。

DCT的硬件包含复用的前向核心及其缓存/调度；FFT使用8点前向核心。二者图像评价所需的精确逆变换只在软件执行，各版本口径相同。DCT展开运算图中的多次使用不等于同样数量的物理加法器；因此报告同时给出组数、展开运算次数与综合前RTL近似IP实例数。精确组不被误报为“精确IP实例数”，DC映射后的门级数以实际网表为准。

当前翻转条件沿用原有固定区域、有效样本和计算阶段，不额外添加数据区间检测。FIR16和卷积按像素定位；矩阵乘法、DCT按完整块位于矩形内部的原规则触发，FFT按完整1×8条带触发，固定ROI评价仍使用同一个59×59像素矩形。各应用实际触发采样范围在固定配置表中列出。
