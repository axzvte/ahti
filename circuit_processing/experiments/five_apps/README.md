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
