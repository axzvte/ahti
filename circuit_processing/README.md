# 电路模块

| 目录 | 内容 |
| --- | --- |
| [app/](app/)、[include/](include/)、[src/](src/) | C++ 源文件与头文件 |
| [kernels/](kernels/) | 9 个应用的 C 内核及共用接口 |
| [configs/](configs/) | 应用配置、计算单元数据和源码校验记录 |
| [scripts/](scripts/)、[hardware/](hardware/) | 处理脚本与硬件相关文件 |
| [third_party/](third_party/) | 项目引用的第三方算术单元源码 |
| [tests/](tests/) | 模块测试 |

[应用配置目录](configs/circuits/) 中共有 10 份配置，其中 DCT 有两份。论文实验及相关说明统一存放在 [experiments/](../experiments/README.md)。

C++ 依赖见 [CMakeLists.txt](CMakeLists.txt)。Python 依赖见 [requirements.txt](requirements.txt)。
