# FIR7：8位无符号外部IP对照

本实验先迁移FIR7的三个像素对加法节点；精确版与近似版都由Bambu调用外部IP。原有12位带符号库、`run.py`的精确/5TE对照、其他应用和根目录`run.sh`保持可用。**本入口不切换850张图像的主流程，也不修改原有面积成本表或搜索配置。**

## 单元与数据范围

模型来自EvoApproxLib官方`v1.2022`发行版的`adders/8_unsigned/pareto_pwr_mae`目录，固定到提交`5c6185e1e19dd7553e1c6c0946983312b56724e4`。C和Verilog原文件、MIT许可、逐文件SHA-256与来源保存在`third_party/evoapproxlib/add8u/`。运行前检查哈希。

| 单元 | 类型 | 单次加法最大绝对误差WCE |
| --- | --- | ---: |
| `add8u_1HG` | 精确参考 | 0 |
| `add8u_6PT` | 近似 | 1 |
| `add8u_6P8` | 近似 | 3 |
| `add8u_6SM` | 近似 | 7 |
| `add8u_6S4` | 近似 | 15 |
| `add8u_6R6` | 近似 | 16 |

每次运行实际穷举65,536组输入，重新计算WCE、MAE、MSE、错误概率和输出范围，不直接使用网页上经过四舍五入的误差。`unit_audit.csv`还记录测试窗口上的FIR7输出误差；它与单个加法器的误差不同。

这批单元是**8位无符号输入、9位输出**，保留进位。FIR7三个节点的输入直接来自七个像素中的配对值，范围均为0～255；乘系数、累加、舍入和饱和处理不换成8位单元。每版的三个节点使用同一个选定单元，不做混合选择。

软件参考对越界操作数报错，不将负数或大于255的数截断后送入单元。HLS适配核的七个入口本身为`unsigned char`，因此三个调用点的输入范围由接口保证；所有IP返回值先经穷举确认落在0～511，再通过恒等的`&511`向HLS表达范围。

为了控制接入方式这一变量，六版都使用相同的32位C函数声明及XML适配接口，底层单元仍然是8位输入、9位输出。**不能将32位适配端口直接解释为32位运算电路。** 精确参考`1HG`也走同样的三个外部调用，不与Bambu内建`+`混作同接口基准。旧的内建精确版仍可通过`run.py`单独生成。

FIR16、卷积、矩阵乘法等应用的中间操作数可能超过255；FFT还包含有符号数据。它们需要逐节点确定范围或明确量化规则后才能迁移，不能沿用本实验的像素输入假设。

## 运行

复用已经安装的Bambu 2026.11、C编译器和Icarus Verilog，无需重新安装Bambu。在仓库根目录先做C检查：

```bash
python3 circuit_processing/hls/bambu/run_add8u.py check
```

生成六版RTL、仿真并用现有DC环境测面积：

```bash
(
set -e
export ADD8U_RUN="$PWD/circuit_processing/results/bambu_add8u/run_$(date +%Y%m%d_%H%M%S)"
python3 circuit_processing/hls/bambu/run_add8u.py run \
  --bambu "$HOME/.local/share/ahti/bambu/2026.11/bambu" \
  --output "$ADD8U_RUN"
python3 circuit_processing/hls/bambu/run_add8u.py dc --output "$ADD8U_RUN"
cat "$ADD8U_RUN/hls_structure.csv"
cat "$ADD8U_RUN/dc/area_summary.csv"
)
```

支持`BAMBU_BIN`或省略`--bambu`从PATH查找。只比较部分单元时，可加`--units add8u_6PT add8u_6R6`；精确参考`1HG`会自动加入。输出目录必须尚不存在，防止混入旧RTL。

`run`逐版执行：

1. 原始C核与HLS适配核对照，默认4,487个相同窗口，使用固定随机种子。
2. 官方C与官方Verilog对全部65,536组操作数逐项核对。
3. Bambu调用三个外部IP生成RTL，检查绑定存在，导出完整依赖。
4. FIR7的C/RTL对照，包含空闲间隔和事务之间的复位；全部通过后标记`verified`。

单元级C/RTL检查覆盖完整8位输入域；整个FIR7的检查仍是有限窗口测试。原始Verilog包含其所用的行为级`PDKGEN*`辅助模块；每个版本独立综合，只加载该单元的文件，避免多个上游文件重复定义辅助模块。

## 输出与面积解释

默认结果目录是`circuit_processing/results/bambu_add8u/run_日期时间/`，已被git忽略。

| 文件 | 内容 |
| --- | --- |
| `manifest.json` | 单元、源码/RTL哈希、工具版本、命令及验证状态 |
| `unit_audit.csv` | 穷举单元误差、有限窗口的FIR7误差与上游公布面积 |
| `hls_structure.csv` | DC优化前的状态数、数据寄存器位数、周期 |
| `add8u_单元名/native/` | C参考、范围与误差审计 |
| `add8u_单元名/unit_sim/` | 穷举单元RTL仿真 |
| `add8u_单元名/ip/` | 官方IP副本、三个包装器和XML |
| `add8u_单元名/rtl/` | 完整HLS RTL与外部IP依赖 |
| `add8u_单元名/sim/` | FIR7 RTL仿真日志与向量 |
| `dc/area_summary.csv` | 同工艺库、同约束下各版相对外部精确版的面积差 |
| `dc/add8u_单元名/` | 面积、时序、约束报告及映射后网表 |

`unit_audit.csv`中的`published_pdk45_area_um2`只是上游公布值，**不是本机Nangate45综合面积，也不写入原工程的成本表**。本实验的面积结论应使用`dc/area_summary.csv`；其`delta = 当前版面积 - 外部精确1HG版面积`，`delta_percent`为相对该基准的百分比，负值表示减少。

DC入口复用项目原有Tcl，先验证所有RTL依赖的哈希。默认启动器为`$HOME/Synopsys/dc2016/bin/dc_shell`，库为`$HOME/techlib/nangate45/stdcells.db`；支持`DC_BIN`、`DC_LIB`或同名命令选项。保留启动器软链接名称，通过Bash执行，以兼容旧Synopsys安装。许可证环境沿用当前终端。

HLS默认周期10ns，外部IP统一使用2ns调度估计，分别可通过`--clock-period`、`--ip-delay`设置。2ns不是实测延时；必须同时阅读DC的`timing.rpt`和`constraints.rpt`，不能仅凭面积决定哪个方案更好。这里比较的是**FIR7运算核加HLS接口/控制**，不含ROI、位翻转、窗口缓存，不能当作攻击的额外面积。

如果DC启动失败，修好环境后将失败的`dc`目录重命名保留，再对原已验证结果执行`dc`，无需重跑HLS。只运行了`check`的目录不能用于DC综合。

接入主流程前还需使用目标工艺库校准单元成本，并在完整图像数据集上评估质量、重新选择配置。本实验不提前宣称8位近似版一定比精确版更小。
