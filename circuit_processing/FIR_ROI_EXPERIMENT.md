# FIR7：四种 ROI 范围判断的等价性与面积对照

本实验使用原 C/IR 派生 RTL 和 DC 流程，单独比较 ROI 判断。四个版本共用同一份冻结配置、FIR7 算术核心、近似单元、翻转位置、9 位横纵计数器和握手协议。原有应用运行入口及默认 RTL 保持不变。

比较计数更新和边界标志的新实验见 [FIR7位置更新对照](FIR_POSITION_EXPERIMENT.md)，使用 `--suite position`。本文中的旧命令默认仍运行四组范围判断。

| CSV 中的 `method` | RTL 版本 | 改动 |
| --- | --- | --- |
| `original` | `fir7_processed` | 原来的四次 9 位坐标比较 |
| `narrow` | `fir7_roi_narrow` | 证明低位判断等价后，缩减比较输入位宽 |
| `offset` | `fir7_roi_offset` | 9 位无符号偏移量与区间长度比较 |
| `combined` | `fir7_roi_combined` | 先缩减比较输入，再做相应位宽的无符号偏移比较 |

另外综合 `fir7_exact` 和 `fir7_baseline`，作为精确、基准近似面积参考。该实验不调用 Bambu，不改变 FIR 系数或原 12 位近似单元，也不重新处理 850 张图片。

## 等价性和实验边界

90% 矩形为半开区间 `[129,140,188,199]`，即横坐标 129–187，纵坐标 140–198。它有 3481 个像素。生成器实际读取统计文件中的坐标，并不硬编码这组范围。

对这组坐标，横纵比较可以使用低 8 位，因为在合法计数范围 0–319 内，256–319 的低 8 位为 0–63，不会落入这个 ROI。生成时逐一枚举每个轴的全部 320 个合法坐标证明等价；如果换了矩形后低位判断会误命中，就保留所需的更高位。

`combined` 的横向条件是 `dx < 59`，其中 `dx` 为 **8 位无符号**的 `x[7:0] - 129`，下溢按模 256 回绕。纵向同理减 140。`offset` 保留 9 位减法，回绕模数为 512。不能因为区间宽度 59 只需 6 位就把偏移量也截成 6 位，这会造成区间外像素误命中。

四种实现的 ROI 均相同。计数器仍是 `x=9 位、y=9 位、active=1 位`，总计 19 位声明状态。四个 ROI 边界原本就是综合时常量，**没有四组边界寄存器可供删除**。这次主要测组合判断的面积变化，不预先承诺一定节省面积；DC 可能已经把原条件优化到相同结果，也可能因增加减法而使面积变大。

## 一次完成生成、验证和综合

在能正常运行 DC 的终端中执行，沿用已有许可证环境：

```bash
cd ~/projects/ahti
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate

export FIR_ROI_RUN="$PWD/circuit_processing/results/fir_roi/run_$(date +%Y%m%d_%H%M%S)"

python3 circuit_processing/hardware/scripts/fir_roi_experiment.py all \
  --roi-run "$PWD/roi_selection/results/dual_rc_850" \
  --threshold 90 --output "$FIR_ROI_RUN"
```

脚本只冻结 FIR7，默认使用 `original` 基准族。需要与此前一次面积实验完全复用配置时，用 `--frozen /路径/frozen.json` 替代 `--roi-run ... --threshold 90`。冻结文件必须兼容当前源码并包含 FIR7。两种输入方式只能选一种。

验证需要 `iverilog` 和 `vvp`。脚本先用真实生成的 RTL 检查全部 102400 个坐标的范围判断，再让四个 FIR 顶层同时接收相同窗口数据，检查完整一帧的输出和使能一致，并用独立坐标模型核对暂停、帧内重启、复位、帧末停止及新帧启动。验证通过后才调用 DC。

默认使用原流程的 DC 安装、Nangate45 工艺库及 10 ns 约束，支持已有的 `DC_SHELL`、`DC_LIB`、`DC_PERIOD`、`DC_COMPAT_LIB`。四种实现必须在同一次运行中对比，也应检查相应的 `timing.rpt` 和 `constraints.rpt`。等价验证针对正常复位后、按既有握手协议产生的合法坐标，不保证非法状态或未知值下的行为一致。

## 查看结果

```bash
python3 - "$FIR_ROI_RUN" <<'PY'
import json, sys
from pathlib import Path
run = Path(sys.argv[1])
summary = Path(json.loads((run/'latest_dc.json').read_text())['area_summary'])
print(summary)
print(summary.read_text())
PY
```

| 汇总列 | 含义 |
| --- | --- |
| `exact_area` / `baseline_area` | 同一次 DC 综合的精确、基准近似面积 |
| `total_area` | 采用该 ROI 判断的 FIR 完整顶层面积 |
| `added_area` | 完整顶层面积 − 基准近似面积 |
| `added_percent` | 上述额外面积 ÷ 基准近似面积 × 100% |
| `saved_added_area` | 原判断的完整顶层面积 − 当前实现的完整顶层面积 |
| `saved_added_percent` | 上述节省 ÷ 原判断的额外面积 × 100%；原开销非正时留空 |
| `total_reduction_percent` | 上述节省 ÷ 原判断的完整顶层面积 × 100% |
| `combinational_area` / `sequential_area` | DC 报告的组合、非组合面积；报告缺少对应字段时留空 |

正的 `saved_added_area` 表示省面积，负值表示增加。重点观察 `added_area` 和 `saved_added_percent`，不能把完整 FIR 面积的降低比例当成额外电路的降低比例。面积是同约束下完整顶层映射后的净差值，不是单独 ROI 模块的面积。工艺库面积单位及 `Total cell area` 口径与原实验相同；此处没有布局布线后的芯片面积数据。

```text
FIR_ROI_RUN/
  frozen.json
  rtl_320/manifest.json           # 四种方法、位宽、源文件和哈希
  rtl_320/rtl/fir7/*.sv
  verification/verification.log
  verification/verification.json
  dc/run_日期时间/area_summary.csv
  dc/run_日期时间/dc_metadata.json
  dc/run_日期时间/fir7_版本/area.rpt
  dc/run_日期时间/fir7_版本/timing.rpt
  dc/run_日期时间/fir7_版本/constraints.rpt
  dc/run_日期时间/fir7_版本/mapped.v
  latest_dc.json                  # 最近一次成功 DC 运行的位置
```

如果 DC 启动或许可证失败，日志会保留。修好本机环境后，无须重新生成 RTL，直接运行：

```bash
python3 circuit_processing/hardware/scripts/fir_roi_experiment.py dc \
  --output "$FIR_ROI_RUN"
```

它会重新验证功能，创建新的 DC 结果子目录，成功后更新 `latest_dc.json`。生成目录必须是新目录。也可将 `all` 换成 `generate` 只生成，再使用 `check --output ...` 仅做功能验证。
