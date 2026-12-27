# 算法测试分组

在 algorithm 目录使用项目 Python 运行。

| 目的 | 命令 |
|---|---|
| 日常全套，列出跳过原因 | `python -m pytest tests -q -rs` |
| 核心与组件 | `python -m pytest tests -m core -q` |
| 当前链路回归 | `python -m pytest tests -m regression -q -rs` |
| 历史验收，缺历史输入时报错 | `python -m pytest tests -m history --require-history -q` |

tests/history_inputs.json 按模块和用例登记历史验收的前置路径，相对 algorithm 解析。默认仅在登记的路径不存在时跳过，终端汇总去重路径。若只提供部分数据，后续缺文件、损坏、指纹不一致或断言错误仍会报错。验收时使用严格命令并核对实际收集数量。新增历史验收需同步登记。历史资料保留在本地，不提交 outputs。

原有 test_two_level_real_regression.py 在收集阶段检查六次基准记录，单独决定是否跳过，不属于历史 86 项。核心和回归按 tests/conftest.py 中的模块分组，历史用例优先。冻结清单的源码原址缺失时，仅接受 legacy_stages_20261123 下相同相对路径且指纹一致的文件，允许 LF 与 CRLF 转换。
