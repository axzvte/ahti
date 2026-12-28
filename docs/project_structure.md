# 分支与文件位置

以下五个快照沿同一提交历史依次演进。数量来自各快照的 `git ls-tree -r`，不包括本机数据。所有历史链接固定到提交，分支继续开发后仍可定位。

| 分支 | 快照 | 跟踪文件数 | 到哪里找 |
| --- | --- | ---: | --- |
| main | [9817d34](https://github.com/axzvte/ahti/tree/9817d34ad8870e4cdb24f12423b5df24bd43e574) | 66 | 初始研究流程 |
| codex/dual-u2net-roi | [f715d96](https://github.com/axzvte/ahti/tree/f715d96a352cd8cc6bd4d13e78b5506ec41b3f8a) | 198 | 早期图像模型、硬件实验、原始报表 |
| codex/organize-experiments | [8ec4ca9](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663) | 209 | [报表归档](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/archive)、[专题说明](https://github.com/axzvte/ahti/tree/8ec4ca9110400a728c51cec6a317167ec348d663/experiments/notes)、DCT 实验 |
| codex/paper-clean | [c65cfbb](https://github.com/axzvte/ahti/tree/c65cfbb1e81f2010490fb5056b5b24a7a9bf195e) | 94 | 工程基线，包含电路、两组 DCT 和总入口 |
| codex/research-layout | [f0fcfb7](https://github.com/axzvte/ahti/tree/f0fcfb789bb11cba1c89be98a09f9e0598996f60) | 64 | 本次整理起点，拆分公共模块、引入数据管理 |

## 当前目录约定

- [ip_library](../ip_library/README.md) 保存第三方源文件、许可、C++ 接口及测量元数据。校验路径相对该模块。
- [benchmarks](../benchmarks/README.md) 按应用维护 `src/` 和 `configs/`。每份 JSON 的 `source` 相对 JSON 自身，所有内核共用一个头文件目录。
- [datasets](../datasets/README.md) 负责数据接入与划分。预处理输出随实验批次保存。
- [core](../core/README.md) 包含图像分析和近似单元的静态配置选择，各自提供源码与测试。
- [experiments](../experiments/README.md) 按研究问题组织批次入口。旧报表通过 Git 对象和固定链接引用，不在工作树另存副本。
- [tools/check_history.py](../tools/check_history.py) 复核跨版本清单和历史报表。实验专用程序归相应实验，跨实验共用实现才放入公共模块。
- [docs](migration_status.md) 保存迁移状态、对照表、环境与数据核对记录。`archive/`、独立的误差评估和其他规划目录待有独立内容再建。

查询旧文件时可在仓库根目录用 `git show c65cfbb:run.sh` 或 `git show c65cfbb:路径`。完整运行旧工程时应使用独立检出，避免旧脚本引用本分支的目录。
