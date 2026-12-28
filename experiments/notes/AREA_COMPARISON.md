# 原RTL流程：精确、基准近似与植入后面积对照

本入口使用原来的C/IR派生RTL生成器、Synopsys Design Compiler及目标工艺库，默认覆盖当前九个应用。它不调用Bambu，也不需要重新处理850张图像或编译图像验证器。原来的`prepare`、`all`及Bambu实验入口保持可用。

## 比较的版本

| RTL版本 | 算术与附加逻辑 |
| --- | --- |
| `exact` | 将同一应用的全部近似加法组替换为精确加法；不植入附加逻辑 |
| `baseline` | 冻结配置中的原始近似电路；不植入附加逻辑 |
| `processed` | 在该基准上采用冻结的定位、翻转及补偿配置 |
| `flip_only` | 仅加入定位、翻转，去掉补偿；有补偿时额外输出，用于拆分开销 |

核心对照是`exact / baseline / processed`三列。没有补偿时，`flip_only`与`processed`相同，因此不重复综合；汇总表中两者面积相同、补偿开销为零。

精确版保留相同的运算拓扑、常数系数、数值位宽规则、舍入及饱和处理，只将近似加法改为精确加法。它不是无限精度数学参考。例如DCT保留原Q15数值规则，FIR保留输出舍入。精确版和基准版使用相同的数据接口及原有缓存/调度；植入版增加的控制端口和定位逻辑沿用原实现，计入面积差。

**这里沿用原应用配置及12位带符号近似单元，不将FIR7的8位Bambu实验配置混入这组对照。** 配置、选点和ROI均由新目录中的`frozen.json`记录。额外加入精确版不会改写该配置，也不会改变其他版本的RTL。

## 一次运行全部九个应用

在仓库根目录执行，复用已有Python环境与DC安装：

```bash
(
set -e
cd ~/projects/ahti
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate

export ROI_RUN="$PWD/roi_selection/results/dual_rc_850"
export ROI_THRESHOLD=90
export AREA_COMPARE_DIR="$PWD/circuit_processing/results/area_compare/run_$(date +%Y%m%d_%H%M%S)"
unset AREA_FROZEN CIRCUIT_APPS

bash run.sh area-compare
cat "$AREA_COMPARE_DIR/dc/area_summary.csv"
)
```

该命令读取已完成的两次RC统计，沿用90%红色外接矩形，从当前应用配置冻结一套`original`基准和最终配置，再生成精确参考及其他版本，使用同一工艺库和时序约束综合。不会读取或复制原始图像。

需要重测此前的某一组**当前源码版本**冻结配置时，显式指定：

```bash
export AREA_FROZEN="$PWD/circuit_processing/results/某次实验/changed/frozen.json"
export AREA_COMPARE_DIR="$PWD/circuit_processing/results/area_compare/recheck_$(date +%Y%m%d_%H%M%S)"
unset CIRCUIT_APPS
bash run.sh area-compare
```

此时ROI与原/新基准族来自该冻结文件，不受`ROI_THRESHOLD`影响。不兼容当前源码或认证规则的旧冻结文件会被拒绝；这种情况使用第一种命令重新冻结，不能跳过来源检查。

只测部分应用可设置`CIRCUIT_APPS="fir7 fft8"`或`CIRCUIT_APPS="fir16 conv3 matmul2"`。未设置时使用全部九个应用；指定`AREA_FROZEN`时只能选择该文件中已有的应用。新入口使用`AREA_COMPARE_DIR`，不使用历史`RUN_DIR`。

## 结果位置与各列含义

```text
AREA_COMPARE_DIR/
  frozen.json                 # 本次采用的冻结配置，保留全部原始信息
  rtl_320/manifest.json        # 完整RTL依赖、哈希及各版本定义
  rtl_320/rtl/应用/exact.sv
  rtl_320/rtl/应用/baseline.sv
  rtl_320/rtl/应用/processed.sv
  dc/area_summary.csv
  dc/dc_metadata.json          # 目标库路径、SHA-256、时钟周期及DC启动器
  dc/应用_版本/area.rpt
  dc/应用_版本/timing.rpt
  dc/应用_版本/constraints.rpt
  dc/应用_版本/mapped.v
```

汇总表保留旧列，并在存在精确版时加入以下字段：

| 字段 | 计算方式 |
| --- | --- |
| `exact_area` | 精确版的映射标准单元总面积 |
| `baseline_area` | 原始近似版面积 |
| `processed_area` | 植入后的最终面积 |
| `baseline_saving` | 精确面积 − 基准近似面积；正数表示近似化节省面积 |
| `baseline_saving_percent` | 上述节省 ÷ 精确面积 × 100% |
| `total_overhead` | 植入后面积 − 基准近似面积 |
| `total_overhead_percent` | 上述增加量 ÷ 基准近似面积 × 100% |
| `processed_minus_exact` | 植入后面积 − 精确面积；负数表示最终仍小于精确版 |
| `processed_minus_exact_percent` | 上述差值 ÷ 精确面积 × 100% |
| `flip_overhead` | 仅植入版 − 基准近似版 |
| `compensation_overhead` | 最终版 − 仅植入版 |

面积差是各完整版本优化、映射后的净差值，不是将附加逻辑单独综合后的面积。某些近似电路可能大于精确实现，表格会如实记录负的`baseline_saving`。所有面积以目标工艺库的面积单位为准，统计的是`Total cell area`，不是布局布线后的芯片面积。

默认DC库为`$HOME/techlib/nangate45/stdcells.db`，启动器为`$HOME/Synopsys/dc2016/bin/dc_shell`，时钟周期10ns。支持`DC_LIB`、`DC_SHELL`、`DC_PERIOD`和`DC_COMPAT_LIB`。本次实验需要沿用同一终端的许可证设置。判断面积收益时也需检查`timing.rpt`、`constraints.rpt`是否满足相同约束。

各应用的面积边界保持原样：高斯、Sobel、FIR和卷积由外部供给窗口；矩阵输入由外部打包；DCT包含复用前向核心及块缓存，不含软件逆变换；FFT包含前向复数核心，不含软件逆变换；DWT包含原有正逆变换、缓存和调度。因此，不同应用的总面积不能仅凭乘加节点数量直接推算。

目录必须是新目录，失败的日志会保留。若只是DC启动失败，修好环境后可对已生成的RTL单独重试，避免重新冻结：

```bash
export DC_AREA_BUNDLE="$AREA_COMPARE_DIR/rtl_320"
export DC_AREA_OUTPUT="$AREA_COMPARE_DIR/dc_retry_$(date +%Y%m%d_%H%M%S)"
bash circuit_processing/hardware/scripts/run_dc_core_area.sh all
```

直接操作已有冻结配置也可使用原生成器的新增选项：

```bash
python3 circuit_processing/hardware/scripts/generate_rtl.py \
  --frozen "$AREA_FROZEN" --include-exact --output /path/to/new-rtl
```

不加`--include-exact`时，生成器和面积CSV继续兼容原有对照流程。
