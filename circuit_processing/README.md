# 电路分析与固定配置

当前九个应用是 7×7 高斯、7×7 Sobel、复用 8×8 DCT、复用 9/7 DWT、7抽头FIR、8点FFT、16抽头FIR、3×3卷积与2×2矩阵乘法。它们使用同一个 C 编码器、误差传播器和基准优先选择器。新增应用参数、面积边界和单独运行命令见 [FIR与FFT](../experiments/notes/FIR_FFT.md)。

原RTL生成与DC流程的[精确／基准近似／植入后面积对照](../experiments/notes/AREA_COMPARISON.md)使用`bash run.sh area-compare`，默认覆盖九个应用，无需重跑图像处理。

可选的开源 HLS 验证见 [Bambu FIR7 C→RTL](hls/bambu/README.md)：独立生成精确版/5TE版并对照 C 与 RTL，提供 DC 综合入口；不改变以下主流程。

仅优化额外定位逻辑的 [FIR7 ROI 判断对照实验](../experiments/notes/FIR_ROI_EXPERIMENT.md)比较原判断、缩减比较位宽、无符号偏移以及两者结合，保留相同计数器、ROI 和算术核心，先验证等价再使用原 DC 流程综合。

[FIR7 位置更新对照](../experiments/notes/FIR_POSITION_EXPERIMENT.md)使用同一入口的 `--suite position`，比较原二进制计数、二进制加边界标志、LFSR加边界标志，并拆分新增组合/时序面积。

[其余八个应用的位置更新对照](../experiments/notes/POSITION_APPS_EXPERIMENT.md)使用 `hardware/scripts/position_experiment.py`，保留各应用像素/条带/块接收方式和调度，按相同三组实现验证整帧输出并汇总面积；也支持统一运行全部九个应用。

仅针对FIR7的[8位无符号外部IP迁移与面积对照](../experiments/notes/ADD8U.md)包含1个精确、5个近似单元，保留其他应用及原12位库。

C 内核通过 AST 编码成有类型的标量 SSA 图。`id` 对应展开运算实例，`unit_node` 对应可复用的加法器组。图片用于后续验证。

候选覆盖不同传播增益，按带符号的名义输出响应估计块内均方扰动。先检查零替换候选，用完整块误差上界保证全图 PSNR 下界至少 30 dB。区间、线性尾部能量和相关翻转界取可用的较紧值。输出响应与有效影响像素数用于排序，实际区域 PSNR 由图片验证。

零替换未在预算内认证时，按误差降低和单元面积代价逐步尝试低误差近似单元或精确单元，只接受降低全图误差上界的替换。候选与分析次数均有上限，不枚举全部组合，也不声明全局最优。未认证和实测超标分别记录。

近似加法器的操作数限制为有符号 12 位，输出为有符号 13 位；其他精确运算使用声明的有符号32/64位并进行范围认证。第 0 至 11 位可用 XOR 翻转。完整块落入 ROI 时才开启翻转，补偿单元在全图生效。

| 文件 | 职责 |
|---|---|
| `configs/circuits/*.json` | 9 个应用的 10 份配置，其中 DCT 有两份 |
| `kernels/*.c` | 九个算术内核 |
| `scripts/c_kernel_encoder.py` | AST 展开与节点连接 |
| `scripts/circuit_sources.py` | 加载 C 接口或 IR |
| `scripts/circuit_ir.py` | 结构校验、范围、误差传播 |
| `scripts/circuit_energy.py` | 能量证书和带符号响应 |
| `scripts/unit_policy.py` | 基准优先、按需补偿 |
| `scripts/fixed_roi_pipeline.py` | 缩放、冻结、验证、Excel |
| `app/circuit_ir.hpp` | 通用 C++ 执行器 |
| `hardware/scripts/generate_rtl.py` | 固定尺寸 RTL |
| `hardware/scripts/run_dc_core_area.sh` | 串行 DC |
| `hardware/scripts/summarize_area.py` | 面积汇总 |

`configs/unit_error_bounds.json` 保存全输入审计界和源文件指纹。`arithmetic_sources.json` 保护当前算术源码。`nangate45_unit_costs.json` 用于配置选择的面积估计，最终面积由 DC 确定。

整理后从头生成 schema 5 冻结文件，其中包含输入图、ROI、选点、替换、证书、候选轨迹和源码指纹。修改源码后需重新冻结。C 编码接口和命令可用：

```bash
python circuit_processing/scripts/fixed_roi_pipeline.py --help
python circuit_processing/scripts/fixed_roi_pipeline.py encode-c --help
```

原/新两组由 `freeze --baseline original` 和 `freeze --baseline changed --reference 原配置` 生成。`--circuit` 可重复指定 C 描述或 IR。软件使用通用执行器，RTL 当前映射随附的九个内核。`run.sh`支持 `CIRCUIT_APPS="fir7 fft8"` 选择子集；未设置时选择全部九个。

ROI输入支持旧的U²-Net＋RC联合统计，以及 `dual_rc_experiment.py`生成的两次RC统计。后者从 `protocol.json`的参数读取图像数，并从 `frequencies/dual_rc_count.npy`核对指定阈值与外接矩形，避免误用单次RC、其他阈值或可视化目录。两套冻结配置记录相同的 `roi_source`来源信息。

本次90%两次RC区域使用红色外接矩形：设置 `ROI_RUN="$PWD/roi_selection/results/dual_rc_850"`、`ROI_THRESHOLD=90`，再按根目录README的第2.1节创建新 `RUN_DIR`。运行器会将90%同时传给原/新两套基准；未指定时仍默认85%。可以独立预检：

```bash
python circuit_processing/scripts/fixed_roi_pipeline.py roi-info \
  --roi-run roi_selection/results/dual_rc_850 --threshold 90
```

当前读取范围为 `[129,140,188,199)`时，硬件和ROI评价使用整个59×59矩形（3.3994%），不采用蓝色高频像素的不规则边界。坐标来自本地统计文件，不写死在代码中。原有电路结构和块触发规则继续使用，重新选择翻转与补偿配置。

接入验证可运行 `python -m unittest discover -s circuit_processing/tests -v`，检查90%计数/坐标、旧输入兼容、异常数据拒绝，以及运行脚本对两套基准的阈值传递。

高斯、Sobel与FIR由外部供给窗口。DCT 复用一个一维前向核心，含行缓存、系数寄存器和 16 周期调度，逆变换用于软件验证。DWT 固定点提升核心包含正逆变换、块缓存和 1,152 周期调度。FFT是组合的8点正向核心，输入由外部打包为1×8条带，输出复数系数；精确逆变换仅用于图像评价。各应用的新增坐标计数、ROI判断和翻转控制均计入综合。完整运行步骤见根目录 README。

FIR16、3×3卷积与2×2矩阵乘法见 [新基准应用](../experiments/notes/BENCHMARK_APPS.md)。矩阵乘法增加有符号整数动态乘法IR，需重新编译验证器；乘法保持精确，近似替换仍作用于加法组。矩阵输出按2×2块定位，整个块位于ROI时才翻转。新增应用的乘加节点数是综合前的算术图计数，常数优化和硬件复用之后的单元数与面积由DC给出。

五应用（DCT、FIR16、FFT8、矩阵乘法、卷积）的独立200图实验入口见 [五应用完整实验](experiments/five_apps/README.md)，统一输出近似单元使用、固定配置、PSNR、LFSR定位版本面积和效果图。

复用已冻结配置的[新增模块独立面积实验](experiments/isolated_area/README.md)，先映射新增定位/触发/XOR模块再保护其边界，同时保留普通整体优化结果，分别输出新增模块面积和整电路净变化；无需重跑图片。
