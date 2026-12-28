# 近似 IP 库

| 位置 | 内容 |
| --- | --- |
| [evoapproxlib/add12se/](evoapproxlib/add12se/) | 9 份 12 位有符号近似加法器 C 源文件 |
| [include/approximate/](include/approximate/) 和 [src/approximate/](src/approximate/) | C++ 声明和实现 |
| [metadata/](metadata/) | 单元误差界、源码校验值及 Nangate45 面积记录 |
| [licenses/](licenses/) | [EvoApproxLib](https://github.com/ehw-fit/evoapproxlib) 的 MIT 许可文本 |

源码和 C++ 接口沿用原始文件。误差记录中的文件路径相对于 `ip_library/` 解析。运行 `python3 ip_library/check.py` 可检查目录和已有校验记录是否一致。面积与误差数值保留原有测量口径，没有重新测量。

9 个 C 单元和 C++17 适配器均已[分别编译](../docs/environment.md)。独立编译未覆盖应用链接与综合。
