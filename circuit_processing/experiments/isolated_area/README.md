# 新增模块的独立面积与集成净变化

该实验沿用已有五应用的 `frozen.json`、LFSR 定位、90% 矩形 `[129,140,188,199)` 和算术配置。只重新生成、验证和综合 RTL，不重新选择基准，不重跑图片，不修改旧结果。入口独立于原来的五应用运行器。

## 已完成综合，但汇总提示空值

如果全部作业执行后出现 `could not convert string to float: ''`，先更新代码，再只恢复报告：

```bash
(
set -e
cd ~/projects/ahti
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate
python3 circuit_processing/experiments/isolated_area/run.py recover --latest
)
```

`--latest` 选择最近准备的 `results/isolated_area_*` 实验，并打印选中的路径。它只读取该实验最近一次 DC 作业的现有文件，不调用 DC、不重新仿真，也不修改已有网表和综合报告。若最新 DC 作业缺少必要文件，会列出具体路径并停止，不会自动混用更早的结果。

也可以明确指定：

```bash
python3 circuit_processing/experiments/isolated_area/run.py recover \
  --output circuit_processing/results/isolated_area_你的实验时间
```

可附加 `--dc-run 原DC子目录` 选择某次完整的综合。恢复前会检查原 RTL/配置指纹、匹配的完整仿真记录以及各作业输出。修复后的报告写入该实验的 `report_recovery/run_时间戳/`；原网表仍位于 `dc/run_时间戳/`，其路径及文件哈希保存在新报告的 metadata 中。报告仍输出 `area_summary.csv`、`added_blocks.csv` 和 `report.json`。

此前的单元清单直接查询实例的 `area` 属性；部分工具返回空值时，旧汇总器会报上述错误。现在新综合会从实例所对应的工艺库单元读取面积，旧结果中的空值则保留为“未知”，绝不填零或删除该单元。各模块的面积始终取自已有 `area.rpt` 的 `Total cell area`。单元路径与库引用仍逐一检查；已有数值面积也会比较。缺失面积时，`report.json` 的 `inventory_checks` 和 `added_blocks.csv` 会明确记录 `missing_instance_area` 及 `area_sum_check=unavailable`，不声称完成逐单元面积求和核对。格式错误、无效数值或保护单元发生变化仍会停止并给出具体文件/行号。

## 统计方法

每个应用同时综合以下五个整电路：

| 电路 | 位置与扰动 | 算术配置 | 综合方式 |
|---|---|---|---|
| baseline | 无 | 已冻结基准 | 原来的正常优化 |
| normal_flip | LFSR、ROI、位翻转 | 基准 | 原来的正常优化 |
| normal_final | 同上 | 冻结的最终替换配置 | 原来的正常优化 |
| locked_flip | 同上 | 基准 | 先映射新增模块，再保护其映射结果 |
| locked_final | 同上 | 冻结的最终替换配置 | 使用同一组已映射的新增模块 |

新增硬件拆成两个块：

- `added_control_<app>`：位置状态、LFSR 更新、帧结束、ROI 标志、接收使能和触发逻辑。DCT 还包含接收图块时保存 ROI 的一个寄存器，以及与原有 `busy/phase` 的相位判断；不复制原有调度器和数据缓存。
- `added_bit_flip`：选中结果位与使能信号之间的一个 XOR。其他位直接连接，不引入新的字宽寄存器。每个整电路实例化一个。

先展平新增块内部层次并正常 `compile`，输出已映射 DDC。集成时加载 DDC，对对应实例施加 `set_dont_touch`，再综合原有核心和外围连接。没有对未映射 RTL 禁止优化，也没有冻结整个算术核心。

每个保护实例的叶单元路径、库引用在集成前后逐一比较，并与独立映射的单元清单比较；可取得的数值面积也进行比较，任一不一致都会报错。面积口径由相同的工艺库指纹和模块 `report_area` 固定。该清单检查不等同于网表连接或形式等价证明。

## 执行

在此前能够成功运行 DC 的终端执行，保留有效的许可证环境。下面使用最近一组较强近似基准的 200 图实验；如实际目录不同，只修改 `FROZEN_RUN`。

```bash
(
set -e
cd ~/projects/ahti
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate

export FROZEN_RUN="$PWD/circuit_processing/results/five_apps_strong_200_20261210_213949"
export AREA_RUN="$PWD/circuit_processing/results/isolated_area_$(date +%Y%m%d_%H%M%S)"
export DC_SHELL="$HOME/Synopsys/dc2016/bin/dc_shell"
export DC_LIB="$HOME/techlib/nangate45/stdcells.db"
export DC_PERIOD=10
export DC_DRIVE=0
export DC_LOAD=0

python3 circuit_processing/experiments/isolated_area/run.py all \
  --frozen "$FROZEN_RUN/frozen.json" \
  --output "$AREA_RUN"
)
```

`all` 先做真实算术 RTL 的全帧等价仿真，覆盖五应用的 flip/final 两种配置，以及暂停、复位、重启、帧结束、DCT 捕获与输出有效时序，然后串行执行 31 个 DC 作业。需要 `iverilog` 和 `vvp`。不需要 Bambu，也不需要重新编译 C++。

如 DC 中途因许可证等问题退出，保留原 `AREA_RUN`，恢复环境后执行下面的命令。它会复用完整、匹配的 RTL 仿真结果，并在新的 DC 子目录重新综合；不会覆盖失败日志：

```bash
python3 circuit_processing/experiments/isolated_area/run.py dc --output "$AREA_RUN"
```

也可以先只运行 FIR16：新建输出目录，给 `all` 加 `--application fir16`。默认仍运行全部五个应用。

## 输出与解释

最终终端打印 `Results: .../dc/run_时间戳`。该目录包括：

| 文件 | 内容 |
|---|---|
| `area_summary.csv` | 五个应用的面积、百分比和变化来源 |
| `added_blocks.csv` | 五个控制模块及共享 XOR 实现的独立映射面积、叶单元数 |
| `report.json` | 同一组数据、统计口径、约束与工艺库指纹 |
| `dc_metadata.json` | 实际库路径/哈希、周期、输入驱动、输出负载、接口延迟 |
| `<作业>/area.rpt` | 层次面积报告 |
| `<作业>/cells.tsv` | 所有映射叶单元及其面积 |
| `<作业>/protected_before.tsv`、`protected_after.tsv` | 被保护实例的前后清单 |
| `<作业>/mapped.v`、`mapped.ddc` | 映射网表与 DC 设计文件 |
| `<作业>/timing.rpt`、`constraints.rpt`、`timing_status.txt` | 时序、违例和最差路径 slack |
| `<作业>/units.rpt` | 当前库的时间、电容等单位 |

重点看 `area_summary.csv` 中这些列：

| 列 | 含义 |
|---|---|
| `baseline_area` | 相同条件下重新综合的基准面积 |
| `added_control_area` | 定位、ROI、接收与触发块的独立映射面积 |
| `added_xor_area` | 一个选定位 XOR 的独立映射面积 |
| `added_blocks_area/percent` | 上述两者之和及其相对基准的比例；回答“新增模块本身占多大” |
| `normal_net_change/percent` | 普通整体优化时，最终整电路减基准 |
| `locked_net_change/percent` | 保护新增模块时，最终整电路减基准 |
| `flip_context_change` | 保护后的 flip 电路减基准，再扣除新增块面积；反映原有逻辑和连接在不同上下文中的变化 |
| `replacement_net_change` | 保护后的 final 减 flip；新增块相同，仅算术配置替换不同，但数值仍是整电路净变化 |
| `preservation_effect` | 保护后的 final 减普通 final；观察边界保护对结果的影响 |

这些量满足：

```text
locked_net_change = added_blocks_area + flip_context_change + replacement_net_change
```

新增模块的映射面积为正，但整电路净差仍可能为负，因为原有核心继续正常优化。这里不把净差强制改为正数，也不把单元替换造成的变化当作独立新增模块。独立映射的接口条件可能增加边界开销，其面积不是整体优化后的最低开销。

所有作业使用相同周期、接口延迟比例、输入驱动和输出负载。默认驱动与负载均为 0，接近原脚本的理想接口条件；可通过 `DC_DRIVE/DC_LOAD` 设置统一的实际假设，数值单位见 `units.rpt`。记录 slack 并不等于时序已经通过，比较前应核对 `timing.rpt/constraints.rpt`。面积是工艺库映射单元面积，不是布局布线后的芯片面积。

FIR/卷积的外部窗口缓存不计入；DCT/FFT 只统计原流程中的正变换硬件，软件逆变换不计入。DCT 原有块缓存和调度器在整电路面积中，但不计入“新增模块自身面积”。

运行后上传 `area_summary.csv`、`added_blocks.csv`、`report.json` 即可先分析。若边界保护带来的变化较大，再查看对应作业的网表、时序和单元清单。

## 验证范围

自动回归中的 Tcl recorder 仅验证命令顺序、源文件依赖、保护检查与报表统计，它产生的是明确标记的测试数字，不是实际 DC 面积。真实面积必须由本地 DC 与实际工艺库生成。RTL 仿真检查拆分前后的功能与时序协议一致，不等同于映射网表的形式等价证明。
