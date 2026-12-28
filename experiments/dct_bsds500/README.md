# 新基准 DCT 与 BSDS500 独立验证

只运行 DCT。先以已有的 `dct_higher_approx.json` 重新确定并冻结硬件配置，再用 BSDS500 官方 test 子集的全部 200 张图片验证。配置筛选沿用原有结构分析方法，不读取 BSDS500 图片。重要区域沿用已有 ROI 统计结果，不重新统计。

基准为 32 组中的 8 组使用 5RP，组号为 10、13、16、19、22、25、28、31，其余组为 exact。沿用之前的选择参数，包括默认的 `MIN_ROI_FLIP_MSE=256`。最终配置包含哪些补偿单元、翻转节点与位号，由重新筛选决定，不能在运行前保证零替换或预报 PSNR。

## 运行

以下路径已经在本机检查存在。每一步成功结束后再进行下一步。不要把 `DCT_RUN` 改成以前实验的目录。

```bash
cd /home/axzvte/projects/ahti
source .venv/bin/activate

export ROI_RUN="$PWD/roi_selection/results/union_rc_20261111_154354"
export BSDS_ROOT="$HOME/datasets/BSDS500"
export DCT_RUN="$PWD/circuit_processing/results/dct_bsds500_$(date +%Y%m%d_%H%M%S)"

# 1. 只用新基准 DCT 确定硬件配置，生成 frozen.json 和 RTL。
bash experiments/dct_bsds500/run.sh prepare

# 2. 将官方 test 的 200 张图离线准备为 320×320，记录原始文件名。
bash experiments/dct_bsds500/run.sh images

# 3. 用已经固定的配置验证全部 200 张图片，生成 PSNR 和拼图。
bash experiments/dct_bsds500/run.sh verify
```

`prepare` 在新目录生成 `frozen.json`、`selection.json` 和 `rtl_320/`。本流程不会重新运行 U²-Net，也不会重新计算 ROI。若准备阶段中断，需要换一个新的 `DCT_RUN` 重新 prepare；若图片准备阶段中断，直接重跑 images 即可。

`images` 只读取 `BSR/BSDS500/data/images/test/`，不读取 train、val 或分割标注。它也支持直接传入 `data/images/test` 路径作为 `BSDS_ROOT`。缺少图片或发现数量不是 200 时会停止，不会默默缩小测试集。图片按原文件名排序后编号为 1.jpg 到 200.jpg，映射和原图哈希保存在 `input_320/images.json`。

离线预处理与原流程一致，先转 RGB、双线性拉伸到 320×320，以默认 JPEG 参数保存；原有 C++ 验证器再转为灰度。这样会产生与原流程相同的 JPEG 重编码步骤。PSNR 以当前输入在全精确 DCT 下的重建结果为参考。

## 查看结果

验证结果位于 `DCT_RUN/verify_时间戳/`。

- `psnr_results.xlsx`、`images.csv`、`summary.json` 和 `comparisons/` 为原有验证器输出。
- `bsds500_summary.json` 和 `.csv` 为本次独立测试的统计，包含全图及 ROI 的处理前后均值、最低值、达标数和 ROI 平均下降值。
- `bsds500_per_image.csv` 附带原始 BSDS 文件名和逐图 ROI PSNR 下降值。

ROI 平均下降值按每张图的“处理前 ROI PSNR − 处理后 ROI PSNR”计算，再对已完成图片求算术平均。失败图片数量单独列出，不计入平均值。出现无法定义的 `inf-inf` 时会明确记录，平均下降值留空，不会静默删掉这些样本。

PSNR 不达标或处理失败时仍然生成已有的统计报告，并返回非零退出状态。如需单独重新显示最后一次完整报告，运行下面的命令。该命令会忽略只有部分拼图、没有完整 CSV 和 summary 的中断目录。

```bash
bash experiments/dct_bsds500/run.sh summary
```

## 面积综合

验证后需要面积时，由你运行以下指令。只综合本次新基准 DCT 的基准和处理配置；需要补偿时由原有 RTL 生成器提供仅翻转对照。所有顶层串行执行。

```bash
export DC_LIB="$HOME/techlib/nangate45/stdcells.db"
export DC_SHELL="$HOME/Synopsys/dc2016/bin/dc_shell"
export DC_COMPAT_LIB="$HOME/synopsys-compat/lib"
export DC_PERIOD=10
bash experiments/dct_bsds500/run.sh dc
```

终端的 `Results:` 给出综合结果目录，其中包含 `area_summary.csv`。本次 `DCT_RUN` 下另保存 `dc_时间戳.log`，方便关联 PSNR 与面积。

## 重开终端后继续

```bash
cd /home/axzvte/projects/ahti
source .venv/bin/activate
export DCT_RUN="$(cat experiments/dct_bsds500/last_run.txt)"
bash experiments/dct_bsds500/run.sh verify
```

这里会复用上次已经固定的配置和已准备图片，从第 1 张重新验证全部 200 张，写到新的验证目录，不会重新筛选硬件。`last_run.txt` 只在 prepare 完整成功后更新。图片尚未准备时，先重新设置 `BSDS_ROOT` 并执行 images。

开发检查只使用临时生成图片和替代验证进程，不调用真实 DCT 仿真或 DC。

```bash
python -m unittest discover -s experiments/dct_bsds500 -p 'test_*.py' -v
```
