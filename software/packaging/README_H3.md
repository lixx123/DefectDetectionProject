# H3 local 工程软件包

软件目录应同时包含 `DefectInspectionSoftware.exe`、`_internal/` 和 `h3_engine/`。在主界面选择「打开 RAW」，然后点击「开始检测」。计算完成后，主检测页保留四条带图、疵病框、DN 调节和下方明细表。各条带的 DN 上下限独立可调。点击对应行的「框选 DN」后，在主图中拖框，可按该条带框内样本的 P0.5–P99.5 调整显示范围，「自动」恢复该条带的初始百分位范围。显示调整只作用于预览，检测结果、原始 RAW 和测量值保持原样。

运行日志、测量表、候选图及待复核产物位于应用本地数据目录的 `h3_runs/`，软件状态栏显示当前结果目录。当前「开始检测」使用 H3 local。结果和日志自动保存至上述目录。

## 构建与验证

1. 在既有引擎构建环境中用 PyInstaller 构建 `packaging/h3_engine.spec`。
2. 在 GUI 构建环境中用 PyInstaller 构建 `packaging/defect_inspection.spec`。
3. 将完整的 `h3_engine/` 产物目录放在 GUI EXE 旁。既有参考引擎注册目录 `engines/` 和配置 `configs/` 可从已校验的基础包复制，用于保留常规检测入口。
4. 用 048 左帧验证打包版。以 `--h3-acceptance <048左帧RAW> <新验收目录>` 启动 GUI，检查 `receipt.json`、界面截图及引擎输出。验收直接调用 GUI 的 H3 检测入口，检查四条带、92 个主候选、独立调节与自动恢复。
