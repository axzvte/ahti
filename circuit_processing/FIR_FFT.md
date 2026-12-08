# FIR与FFT

两个应用复用现有的C到IR编码、范围检查、30 dB全图误差证书、翻转/补偿选择、C++图像验证、Excel及DC综合流程。没有修改原有四个应用的算法、ROI阈值或计数器实现。

| 应用名 | 实现 | 图像处理单位 | 原始近似基准 |
|---|---|---|---|
| `fir7` | 水平方向7抽头低通FIR，系数 `[1,6,15,20,15,6,1]/64` | 每次输出1像素，输入7像素窗口 | 三组对称像素求和使用5TE，其余运算精确 |
| `fft8` | 8点基2DIT复数FFT，负指数，输入位反转、输出自然顺序，Q15旋转系数 | 每行按不重叠的1×8像素条带处理，再精确逆变换重建图像 | 48个加减组中，24个实部组使用5QC，虚部组精确 |

FFT输入先减128。正向变换保留实部与虚部，软件逆变换除以8并加回128。全精确参照也使用同一Q15正向算法和浮点逆变换；不是把未量化的理想FFT当作该电路的精确输出。测试另以NumPy FFT检查系数顺序、符号与Q15舍入误差。

FIR仅处理水平方向完整窗口，左右各三列保持输入。FFT仅在完整1×8条带位于ROI内时翻转，其他条带不翻转；若图宽不足8的整数倍，软件使用复制边界补齐，并裁去补齐输出。当前硬件接口固定320×320，不存在不完整条带。

90%矩形 `[129,140,188,199)`仍是PSNR评价范围。FIR可在其中3481个位置触发；FFT可触发354个完整条带，对应2832个输出像素。频率阈值并没有改变，也没有将矩形向外扩张。硬件实际翻转还取决于所选内部节点的输出影响。

## 只运行新增两个应用

在工程根目录更新当前分支后，执行以下命令。已有可用的通用C++验证器不需要重新编译；新内核通过描述文件编码为IR后由它执行。

```bash
source .venv/bin/activate
export ROI_RUN="$PWD/roi_selection/results/dual_rc_850"
export ROI_THRESHOLD=90
export CIRCUIT_APPS="fir7 fft8"
export IMAGE_DIR="$HOME/datasets/PASCAL-S/datasets/imgs/pascal"
export IMAGE_START=1
export IMAGE_COUNT=850
export RUN_DIR="$PWD/circuit_processing/results/fir_fft_rc90_$(date +%Y%m%d_%H%M%S)"

bash run.sh prepare && \
bash run.sh verify-original && \
bash run.sh verify-changed
```

沿用已能成功启动的DC环境，再运行：

```bash
bash run.sh dc-original && bash run.sh dc-changed
```

若旧版在FFT处出现 `Unable to resolve reference 'roi_rect_position'`，更新当前分支后，设置 `RUN_DIR` 为本次已准备好的实验目录，再运行上面两条DC命令即可。修复后的综合入口从每个目标的 `manifest.json` 读取完整依赖文件列表。此修复不改算术源码、冻结配置或生成的RTL，原有850张验证结果可以直接保留，无需重新 `prepare` 或验证。

若先试20张，只需在创建新目录前设置 `IMAGE_COUNT=20`；ROI依然来自850张的已有统计。`prepare`需要新的 `RUN_DIR`。加入新源码后，旧冻结文件的源指纹会失效，因此不要在旧结果目录中覆盖冻结文件；旧图片、Excel与面积报告仍可查看。

不设置子集时，新实验默认包含全部九个应用：

```bash
unset CIRCUIT_APPS
```

`CIRCUIT_APPS`仅影响新实验的配置生成；后续验证与综合读取该实验自己的冻结文件和RTL清单。可用名称是 `gaussian7_mixed_approx sobel7_mixed_approx dct_shared dwt97_shared fir7 fft8 fir16 conv3 matmul2`。

## 输出与面积范围

- 图片：`$RUN_DIR/{original,changed}/verify_*/comparisons/`；调整组另有`flip_only_comparisons/`。
- 数据：对应验证目录中的 `images.csv`、`summary.json`和`psnr_results.xlsx`。
- RTL：`$RUN_DIR/{original,changed}/rtl_320/rtl/{fir7,fft8}/`。
- 面积：终端打印的独立`dc_area/run.*/area_summary.csv`，按`fir7`、`fft8`分别统计。

FIR面积包括7抽头组合核心；窗口缓存由外部供给，与现有高斯/Sobel一致。FFT面积包括8点正向组合核心，输出512位复数系数总线；输入条带打包和软件逆变换不在面积范围，与DCT只综合正向变换的约定一致。基线与处理后采用相同边界。该FFT不是8×8二维FFT，也不是逐周期复用的FFT架构。

FIR的位置控制为两个9位坐标和1位活动标志；FFT以条带为单位推进，横向40个位置、纵向320行，为6+9+1=16位。只有接受输入时推进；暂停、帧结束和新帧启动均由内部控制处理，不依赖外部坐标。

## 检查

```bash
python -m unittest discover -s circuit_processing/tests -v
```

测试用C编译器运行精确内核，并与独立卷积、NumPy FFT及编码后的IR对照；检查两组配置的误差证书。安装Icarus Verilog后，还会检查新应用的RTL数据、ROI边界、输入暂停、帧结束与重启。这里的检查不替代PASCAL-S的850张实测或工艺库DC综合。
