# 配置搜索

本模块对已有基准的近似单元组做静态选择。仅使用 Python 3.10+ 标准库，不需要激活虚拟环境。运行时从[应用库](../../benchmarks/README.md)读取配置，从 [IP 元数据](../../ip_library/metadata/)读取单元面积和最坏情况误差（WCE）。

## 在项目根目录运行

```bash
python3 core/configuration_search/src/search.py
python3 core/configuration_search/src/search.py fir7 --max-wce 4
python3 -m unittest discover -s core/configuration_search/tests
```

第一条列出可选配置，名称取自 JSON 文件名。第二条打印变更明细和建议的 baseline，原始文件不会被覆盖。以 FIR7 为例，三个 5TE 组的 WCE 为 9。设上限为 4 后，满足约束且面积最小的单元为 5RP，WCE 为 4，独立单元面积从 43.092 增至 47.082 µm²。

## 代码与口径

- [unit_policy.py](src/unit_policy.py) 从 c65cfbb 的同名文件迁入 read_costs 和 with_units。单元集合由误差表提供，静态替换始终返回副本，保留精确组和原节点编号。
- 新增的 select 对每个近似组独立筛选。默认不放宽原 WCE，指定上限时取两者中的较小值。满足约束后优先选面积小的单元，再按 WCE、是否保持原单元和名称打破平局。无可行近似单元时报告错误。
- [search.py](src/search.py) 负责路径解析、命令行和 JSON 输出。[测试](tests/test_search.py)覆盖全部配置、约束收紧、无可行解、面积缺项及副本保护。

这是原模块的部分迁移。单元 WCE 不等于全图输出误差，独立单元面积也不能替代综合结果。这里没有进行整电路误差传播、原两阶段搜索、PSNR 验证或硬件生成。
