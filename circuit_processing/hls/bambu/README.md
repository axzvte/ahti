# FIR7：可选的 Bambu C→RTL 验证

这个目录先验证一件事：用开源 PandA-Bambu 把 FIR7 的 C 运算核转换为 RTL，并保留原工程中的 5TE 近似加法器。现有 `run.sh`、图像处理程序、ROI 搜索和手工 RTL 生成入口均不依赖本目录。

## 验证范围

| 项目 | 当前实现 |
| --- | --- |
| 应用 | FIR7，系数 `[1,6,15,20,15,6,1]/64` |
| `exact` | 精确加法；由 Bambu 调度并生成 RTL |
| `5te` | 三个标记节点使用现有 EvoApproxLib `add12se_5TE`；其余运算由 Bambu 生成 |
| 输入 | 一次传入已组装好的 7 个 8 位像素，保持到 `done_port` |
| 输出 | 1 个经过相同舍入、截断的 8 位结果 |
| 校验 | 原始 C 核 → 有类型的 HLS C → Icarus RTL 仿真 |
| 暂未接入 | 图像窗口缓存、ROI 定位、位翻转、补偿、850 张图像评估 |

这是**逐事务接口**，并不假定所有应用都每周期接收一个像素。先完成复位，再提供七个输入并发起 `start_port`；输入保持到 `done_port` 有效。时钟为 `clk`，同步低有效复位为 `rst_n`。具体状态数、寄存器数、完成周期由 HLS 决定。

`fir7.c` 是原始 `kernels/fir7.c` 的小型有类型接口，避免把 `double` 图像输出接口直接综合成浮点硬件。运行器会编译原始核并逐项对照，防止这份适配代码与原工程偏离。5TE 模型仅用于软件参考，不交给 HLS 综合。Bambu 通过技术库 XML 绑定三个独立的外部 Verilog IP；IP 内容复用现有 `rtl_units.py`，不是用精确 `+` 冒充近似加法。

## 本地运行

在仓库根目录执行。Python ≥3.9、C 编译器、Icarus Verilog（`iverilog` 和 `vvp`）需要已在 PATH 中；本模块没有额外 Python 包依赖。

先做无需 Bambu 的 C 一致性检查：

```bash
python3 circuit_processing/hls/bambu/run.py check
```

如果没有安装 Bambu，可以选用下面的无管理员权限安装器。它下载官方 Linux x86_64 的 **2026.11** AppImage，核对固定 SHA-256，解包后生成环境启动包装器。下载约 509 MiB；安装位置在用户目录，不放进工程，不修改 `.bashrc`。上游环境脚本不支持安装路径中的空白字符；安装器会提前拒绝这种路径，可用第一个参数另选安装位置。

```bash
bash circuit_processing/hls/bambu/install_bambu.sh
```

安装完成后，从原始 C 检查开始，依次生成精确版、5TE 版 RTL 并进行仿真：

```bash
python3 circuit_processing/hls/bambu/run.py run \
  --bambu "$HOME/.local/share/ahti/bambu/2026.11/bambu"
```

如果 Bambu 已正确配置在 PATH 中，可省略 `--bambu`；也支持 `BAMBU_BIN`。对于自行解包的 AppImage，应使用会加载其 `usr/settings.sh` 的包装器，直接执行 `AppRun` 可能缺少编译器环境。**使用其他 Bambu 版本需要重新验证；本流程已验证的版本为 2026.11。**

默认测试 4,096 个固定种子随机窗口，加上 391 个定向窗口（全部常值灰度、单点脉冲、0/255 组合），每个版本共 4,487 个。RTL 仿真还包含空闲间隔和事务之间的再次复位。可用 `--vectors 20000 --seed 42` 扩大测试；这是有限测试，不宣称形式等价证明。

## 输出位置

默认输出到 `circuit_processing/results/bambu_fir7/run_日期时间/`。也可用 `--output /path/to/new-run` 指定**尚不存在**的目录；拒绝混用旧输出。

```text
run_日期时间/
  manifest.json           # 源码/RTL 哈希、工具版本、命令、验证状态
  bambu_version.log
  native/                 # 原工程 C 对照、临时编译产物
  exact/
    hls.log               # Bambu 日志
    hls/                  # Bambu 原始输出
    rtl/                  # 完整、可独立编译的 RTL 源文件
    sim/                  # 测试向量、仿真日志
  5te/
    ip/                   # 自动生成的近似 IP 适配器和技术库 XML
    hls.log
    hls/
    rtl/
    sim/
```

结果目录已被工程原有 `.gitignore` 排除。源码仅保留在本目录；下载器不下载任何内容到仓库。运行失败会保留日志，但不会标记 `verified`。重复试验请选择新输出目录。

## 可选：用已有 DC 环境测面积

先完成上面的 HLS 与仿真，然后将打印出的结果目录填到 `HLS_RUN`。运行器会检查两个版本的完整 RTL 列表与哈希，再复用项目原有 DC Tcl 综合入口，避免外部 IP 漏编译。

```bash
export HLS_RUN="$PWD/circuit_processing/results/bambu_fir7/run_实际日期时间"
python3 circuit_processing/hls/bambu/run.py dc --output "$HLS_RUN"
```

默认使用 `$HOME/Synopsys/dc2016/bin/dc_shell` 和 `$HOME/techlib/nangate45/stdcells.db`；可通过 `DC_BIN`、`DC_LIB` 或 `--dc-bin`、`--dc-lib` 覆盖，许可证环境沿用当前终端。时钟周期默认 10 ns，也可在 HLS 阶段用 `--clock-period` 指定。

旧版 Synopsys 可能通过 `dc_shell` 软链接的文件名判断启动模式；运行器会保留该路径，并使用 Bash 执行。DC 失败时会直接显示日志末尾，同时保留完整 `dc.log`。修正启动环境后，无需重新生成已验证 RTL；先将失败的 `dc` 目录重命名保存，再执行相同综合命令：

```bash
mv -- "$HLS_RUN/dc" "$HLS_RUN/dc_failed_$(date +%Y%m%d_%H%M%S)"
python3 circuit_processing/hls/bambu/run.py dc --output "$HLS_RUN"
```

综合结果在 `$HLS_RUN/dc/`：包含每版 `area.rpt`、`timing.rpt`、`constraints.rpt`、映射后网表与 `area_summary.csv`。需要同时检查时序报告；Bambu 内部的面积/延时估计不能代替工艺库映射结果。外部 5TE IP 的 2 ns 延时只是 HLS 调度估计，应以后续 DC 时序为准。

**这里比较的是精确运算核与 5TE 运算核（含各自 HLS 接口/控制）的面积，不能当作木马额外面积。** 两版可能有不同调度和寄存器结构，也不能直接与原手工 RTL 的面积作同结构比较。要评估后续攻击开销，应在同一份已验证 HLS 基础核上分别加入和移除相关逻辑。

## 文件职责与上游文档

- `fir7.c`：有类型的 HLS 适配核，两个版本共用一份运算表达式。
- `models.c`：5TE 的 C 仿真参考，沿用原始带符号语义。
- `run.py`：检查、HLS、完整 RTL 导出、RTL 仿真、可选 DC 综合。
- `install_bambu.sh`：可选工具安装，不属于日常实验依赖安装流程。

官方资料：[PandA-Bambu](https://github.com/ferrandi/PandA-bambu)、[外部 IP 接入](https://panda.deib.polimi.it/?page_id=555)、[官方发行文件](https://release.bambuhls.eu/)。
