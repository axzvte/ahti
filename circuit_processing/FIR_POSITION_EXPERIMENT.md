# FIR7：二进制与反馈移位的位置更新对照

该实验复用 `fir_roi_experiment.py`，通过新增的 `--suite position` 选择位置更新对照。默认的四组范围比较实验继续使用 `--suite range`，旧命令保持可用。原应用的默认 RTL 及图像流程保持不变。

## 三种实现

| `method` | 位置更新与区域判断 | 声明状态位 |
| --- | --- | ---: |
| `original` | 原二进制横纵计数、范围判断 | 19 |
| `binary_events` | 二进制横纵计数、边界事件标志 | 21 |
| `lfsr_events` | 两个9位反馈移位计数、边界事件标志 | 21 |

19位包括两个9位位置状态及1位活动状态。事件方案增加横、纵两个区域标志。声明状态位数用于说明实现结构，映射后的寄存器数量和面积由 DC 决定。

三个版本使用同一份冻结配置、FIR7 系数、近似单元、翻转位置及数值规则。额外综合 `fir7_exact`、`fir7_baseline` 作为参考。窗口仍由外部供给，与原面积边界相同；所有新增状态、标志、反馈和检测逻辑均计入完整顶层面积。

反馈移位采用 `next={state[0]^state[4],state[8:1]}`，从非零种子1启动。Python生成时检查完整周期为511个不重复的非零状态，按前320个状态表示位置0–319。在行末重置横向状态并推进纵向状态，最后一行结束时停止。硬件只包含固定的状态检测常量，不包含将状态还原成数值坐标的译码器或状态存储表。

标志描述**当前**样本是否在区间内。接受边界前一个样本时，更新标志供下一个样本使用：例如接受第128列后开启，接受第187列后关闭，使有效范围仍为129–187列。暂停时位置与标志都保持，帧启动和异步复位重新初始化。

生成事件边界前，先将ROI与原FIR窗口有效范围求交。FIR7的有效横向范围为 `[3,317)`。90% ROI `[129,140,188,199]` 完全在其中，因此本次仍选中3481个像素；贴边ROI也沿用原来的窗口边界规则。这是合并原条件，并未改变触发集合。

## 运行

在已配置好 DC 与许可证的终端执行：

```bash
(
set -e
cd ~/projects/ahti
git pull --ff-only origin codex/dual-u2net-roi
source .venv/bin/activate

python3 circuit_processing/hardware/scripts/fir_roi_experiment.py all \
  --suite position \
  --roi-run "$PWD/roi_selection/results/dual_rc_850" --threshold 90 \
  --output "$PWD/circuit_processing/results/fir_position/run_$(date +%Y%m%d_%H%M%S)"
)
```

也可用 `--frozen /路径/frozen.json` 替代ROI统计参数，以完全复用某次已认证、包含FIR7的配置。原配置校验继续执行。无需重新跑850张图片或调用Bambu。

程序先运行真实RTL仿真：三组顶层同时接收相同窗口数据，按独立的数学坐标模型检查完整一帧的102400个位置、区域使能和输出；LFSR状态也逐拍与独立坐标对应的编码核对。测试包含边界暂停、区域内帧重启、区域内复位、帧末停止及新帧启动。验证所用 `verification/lfsr_codes.hex` 仅属于仿真参考，不会交给 DC。通过后才启动综合。

## 结果和判断方式

程序打印本次 `dc/run_日期时间/area_summary.csv` 的位置，同时用 `latest_dc.json` 记录最近一次成功结果。输出目录结构及 DC 环境变量与[四组范围判断实验](FIR_ROI_EXPERIMENT.md)相同。

| 字段 | 含义 |
| --- | --- |
| `total_area` | 该实现完整顶层的映射面积 |
| `added_area` | 完整顶层面积 − 同一次综合的基准近似面积 |
| `saved_added_percent` | 相对原判断节省的面积 ÷ 原额外面积 × 100%；正值表示节省 |
| `combinational_area` / `sequential_area` | 该实现的组合、非组合单元面积 |
| `baseline_combinational_area` / `baseline_sequential_area` | 基准近似电路的对应面积 |
| `added_combinational_area` / `added_sequential_area` | 对应面积减去基准值，便于判断额外开销来源 |
| `declared_state_bits` | 原方案19位，事件方案21位；不是映射后的单元计数 |

DC报告缺少组合/非组合字段时，对应字段和差值留空。所有差值都是完整顶层在相同时序约束下优化映射后的净差值。比较 `binary_events` 与 `original` 可观察改为事件判断的净影响；比较 `lfsr_events` 与 `binary_events` 可观察更换状态编码和更新逻辑、同时改变状态检测常量后的净影响。不能将差值全部归因于删除“加一”逻辑。

不能预先保证LFSR方案更小：新增的两个标志、固定状态检测及回绕控制可能抵消反馈移位的收益。需要同时检查 `timing.rpt`、`constraints.rpt`，再判断面积变化。复位后正常握手协议下的位置和ROI语义保持一致。

如果 DC 启动失败，修复本机环境后对已有目录重试即可，脚本会重新验证并建立新的 DC 子目录：

```bash
python3 circuit_processing/hardware/scripts/fir_roi_experiment.py dc \
  --output /刚才打印的实验目录
```

将 `all` 换成 `generate` 可以只生成；`check --output ...` 仅验证。后续动作从生成目录的清单识别实验类型，无需重复指定 `--suite position`。
