# X-AnySuite 代码结构说明（理解与维护）

> 最近核对日期：2026-12-29（Asia/Shanghai；**fork.112 文档一致性与 MVC/SRP 复核；同日 T29/收件箱/CSV 决策补录与导出声明勘误；fork.113 T29 Batch 1 DB 写穿与测试增量；fork.114 T30 外部 CSV 预测评估；fork.115 T31 收件箱/导入去向/转移台账；fork.116 T29 Batch 2 核心 JSON 工作模式退出；fork.117 T29 Batch 3a 数据管理层 JSON 路径退出；fork.118 T29 Batch 3b 共享工作区/批处理/批量裁剪/核心 Tools/checked 清理；fork.119 T29 Batch 4 导出 DB 化/checked skip 移除/LabelFile 收尾；fork.120 T32 图级 triage 状态/审计/30 天提醒（schema v5）；fork.121 T33 训练运行/图片级血缘（platform.db v4）；fork.122 T10 非 YOLO 上传全部 DB 导入；fork.123 T21 训练导出格式选择器 + T29 收尾；fork.124 T20 训练配置页分区统一；fork.125 T27 孔洞导入与并集补齐；fork.126 T23 训练多会话隔离；fork.127 T32 审核 UI 优化（审核列/颜色/左下角单选/退回标注）；fork.128 T32 审核 UI 修正（直接状态选择/路径稳健性）；fork.129 T5 项目文件 .xalp 与双击打开；fork.130 T26 Delete/Ctrl+D 焦点规则；fork.131 T28 图片分析 MVP；fork.132 T25 导出壳化/控制器与 T6 归属核对；fork.133 T1 数据库文档定稿合并 + T4 训练/评估导出核对关闭（无代码/schema 变更）；fork.134 T12 方案 B 多窗口数据集 MVP；fork.135 T16 真实环境验证（CPU，部分完成）+ RF-DETR CPU 默认；fork.136 排期状态清理（纯文档）；fork.137 T12 第二阶段 2A（单写者+只读副窗口+接管编辑+刷新）**；当前代码基线为 fork.137（2026-12-29，fork.137 + fork.136 + fork.135 + fork.134 + fork.133 + fork.132 + fork.131 + fork.130 + fork.129 + fork.128 + fork.127 + T23 + T27 + T20 + T21 + T29 收尾 + T10 + T33 + T32 + Batch 4 + 3b + 3a + 2 + T31 + T30 + Batch 1；上一静态基线 `66d9773`/fork.112），完整结构统计与锚点已于 2026-12-29 按 fork.137（`69f77eb`）全文重核；随后同日完成 **T35 评估准备下沉 Qt-free**（不升 fork 版本，仍 `4.3.2+fork.137`），T35 增量统计与 §5.33/§10/§16 已同步，见正文与文末复核记录）
> **fork.112 当前结构（2026-12-25 提交；2026-12-27 复核；fork.113 T29 Batch 1、fork.114 T30 外部 CSV、fork.115 T31 收件箱、fork.116 Batch 2、fork.117 Batch 3a 数据层 JSON 路径退出增量）**：后端严格 Qt-free——`anylabeling/core/` 承接日志/几何/图像/形状数据/i18n/schema；`services/` 当前 **346** 个 `.py` 文件（fork.112 时为 329 个，T35 增 `evaluation/preparation.py` 后 +1）**0 个 import PyQt6/PySide6、0 个 import `views.*`**（由 `tests/test_architecture/test_backend_is_qt_free.py` 与 `tests/test_formats/test_registry.py` 守护）。自动标注与评估共用 `services/inference/` 的 `InferenceSession` 与 93 项模型注册表；`ModelManager`/`GenericWorker`/`EvaluationWorker`/训练 Qt Redirector/RFDETR 管理器移入 `views/`，评估新增 `EvaluationController`，worker 生命周期与逐图/完成结果落库归控制器；`EvaluationPanel` 仍负责运行前编排（读库组任务、`create_run`）、信号与摘要。文件导入改为 `services/dataset/import_job.py` 后台线程 + 事件队列、`views/labeling/import_job_runner.py` QTimer 轮询。格式层新增静态进程内适配器协议/注册表（`services/formats/{contract,errors,registry,adapters/yolo}.py`），YOLO 上传/导出/数据集导入/训练物化共用行编解码原语；其余格式与 DB/JSON Source/Sink 仍待迁移。`Canvas` 7059 → 4409 行，抽出 `canvas_geometry/cuboid/mask/evaluation/relations/brush/magic_wand/renderer` 八个模块（阶段 1–4：纯函数、评估/关系叠加、笔刷/魔术棒工具、渲染管线；历史/输入分发/视口仍留 Canvas）。fork.112 时后端 SCC 由 137 文件降至 12 文件（最大分量 120 → 3、5 个环）；当前按同一 AST 口径（T38 后）为 **6 个 SCC / 15 个文件（最大 3）**（T38 已切断 `triage→repository`，`triage` 退出所有环；残余 `dataset` 3 文件包聚合环见 §10.1/§5.34）。详见新增 §17；2026-12-27 一致性复核已把 §4、§5.11、§5.12、§6.1、§8、§10、§13、§17 的当前事实与数字对齐 HEAD，§16 增补本次静态核对记录。
> 上一轮一致性复核（2026-12-24）按 `git ls-files` 重新核对文件/类统计、模块行数、行号锚点与分层/依赖数字；当时代码未改动，版本仍为 fork.111；该轮只校正报告与当时代码不一致处。
> 顶部各 `fork.N` 说明是历史变更记录，按版本时间保留；§16 的验证记录也是当时快照。当前结构、行号与统计以正文 §1–§16 当前表述为准；历史条目与正文冲突时以正文和当前代码为准。
> fork.111（2026-12-23，**评估叠加层显隐**）：`Canvas.show_evaluation_predictions` + `_paint_evaluation_shapes()` 控制只读预测层绘制；`View → Show Evaluation Predictions`、评估页 24px 眼睛图标按钮与 `Ctrl+Shift+E` 经 `CanvasNavigation.set_evaluation_overlay_visible()` 同步；`SettingsRuntimeApplier` 映射新快捷键键；配置键 `show_evaluation_predictions` 默认 `true`。隐藏不清空 `evaluation_shapes`，不改指标/`推理` 列/运行记录/标注。
> fork.110（2026-12-22，**模型库持久化 / 评估标题收敛**）：删除评估页内部 `Model Evaluation` 标题行，`Copy` 移入动作行；修复 `LabelingWidget._config` 启动旧快照在关闭时覆盖 `.xanylabelingrc` 的 `custom_models`，`AutoLabelingWidget._sync_host_custom_models()` 在初始化及 `model_configs_changed` 时同步模型库清单；评估页未打开数据集时仍列自定义模型但禁用运行。模型库仍为应用级，不迁移到 `xanylabeling.db`。
> fork.109（2026-12-22，**指标摘要呈现修正**）：评估页删除独立 `Input size`/`Source size` 两行，将两尺寸并入平均单张耗时值，格式 `30.0 ms (模型输入, 原图)`；tooltip 说明括号顺序。`metrics` JSON schema 2 的 `input_width/input_height/image_sizes` 与整表 TSV 复制保持不变。
> fork.108（2026-12-22，**评估指标摘要与复现记录**）：`EvaluationPanel` 指标区改带横/竖分隔线的网格；`TP/FP/FN/TN` 同排并带口径 tooltip；主显 `mean_ms` 单张耗时并保留总耗时/加载；新增 `Copy` 整表 TSV 复制按钮，单个值 `QLabel` 可选并支持 Ctrl+C。`EvaluationWorker` 记录每图 `image_width/height` 并捕获模型输入尺寸；`compute_metrics()` 的 metrics JSON 升 schema 2，新增 `input_width`、`input_height`、`image_sizes`；旧记录缺字段显示 `—`，不改数据库 schema。
> fork.107（2026-12-22，**评估模型过滤 / 转置 ONNX 输出**）：`EvaluationPanel._refresh_models()` 只保留 `is_custom_model=True` 且 `type in TYPE_TASKS` 的模型，自动标注“在评估中查看”也只对自定义兼容模型显示；评估页标签改为 `Custom model`。`YOLO._normalize_output_layout()` 在 NMS 前按类别数与 mask 原型通道数，把通道在后的检测/分割原始输出 `[batch, anchors, channels]` 转为标准 `[batch, channels, anchors]`，兼容动态 `height/width` 的 `.transd.onnx`；标准输出与 YOLO26 等端到端输出保持不变。
> fork.106（2026-12-22，**评估页布局收敛**）：`EvaluationPanel` 顶层改为 `QScrollArea`（内容 `scroll_content`，垂直按需滚动，水平仅在内容宽于视口时兜底），评估页最小高度不再被指标区撑开，右侧上下分割条可继续压缩；置信度标签/spinbox/Run/Cancel 一行，Compare…/Use for Auto 一行；模型导入按钮改 `circle-plus` 图标-only、16px、与模型 combobox 等高的方形按钮。新增布局断言，无算法/数据/模型库行为变化。
> fork.105（2026-12-22，**模型库共享/显式互跳**）：`SearchableModelDropdownPopup` 的模型项新增兼容性标记 `evaluate_supported` 与 `evaluateRequested`/`modelEvaluateRequested` 信号，自动标注模型列表对 `TYPE_TASKS` 兼容模型提供“在评估中查看”图标（fork.107 起仅自定义兼容模型），点击后由 `EvaluationPanel.focus_model()` 切到评估页并选中该模型；评估面板新增“用于自动标注”按钮，经 `AutoLabelingWidget.select_model_by_name()` 同步下拉选中态、加载同一模型（不复制配置、不自动运行、不自动切换替换开关），并用 `DatasetRepository.list_categories()` 检查模型类别与数据集类别是否有交集，无交集时要求确认。`EvaluationPanel` 订阅 `ModelManager.model_configs_changed` 实时刷新模型列表（评估运行中延迟到结束后刷新）；`AutoLabelingWidget` 也订阅该信号并以 `_refreshing_model_library` 防止自身刷新递归。另修正 `on_custom_model_remove_requested()` 在模型库信号重建下拉后仍持有旧 `models_data` 的问题。自定义模型和内置模型共用同一模型库，评估只显示四类任务兼容子集（fork.107 起仅列自定义兼容模型）。
> fork.104（2026-12-21，**ONNX 直载 / 自动标注来源与安全默认 / 模型评估**）：新增 `services/auto_labeling/onnx_import.py`（ONNX 元数据与输入输出探测、四类任务/模型族推断、占位类别、YAML 生成）与 `widgets/onnx_import_dialog.py`（确认对话框），`AutoLabelingWidget` 的“加载自定义模型”入口支持直接选 `.onnx`，YAML 保留；新增 `services/evaluation/metrics.py`（P/R/F1、mAP、TP/FP/FN、图像级 TN、耗时与四类任务匹配）、`runner.py`（后台 QThread 推理）、`store.py`（评估结果读写）与 `widgets/evaluation_panel.py`/`evaluation_window.py`（右侧“评估”页签 + 非模态对比窗口）；数据集数据库 schema 升 v4，新增 `evaluation_run`/`evaluation_image`/`evaluation_prediction` 三表（11 表 / 121 列 / 3 视图，跨重启保存）；自动标注默认保留并追加，替换需显式选择并二次确认，结果写 `source=auto`/`source_model`，模型来源形状虚线显示，评估叠加层写 `source=evaluation` 且只读；文件表“推理”列由选中模型的最新完成评估填充；新增 `tests/test_evaluation/`。
> fork.103（2026-12-21，**文件夹导入后触发批量标签**）：`FileSession._import_images_into_dataset()` 新增 `offer_batch_tags`，仅“导入文件夹到当前数据集”传 `True`；导入成功且未取消时按 `report.imported_rel_paths` 精确定位本批新增图片，调用 `FileListController.set_tags_paths(paths, heading=...)` 打开 `BatchTagsDialog`；标题改为“为刚导入的图片设置标签（N 张）：”；目标按路径传入，不受当前搜索过滤影响；`import_images_dialog` 保持不弹框；取消标签框不回滚导入。新增 `test_folder_import_offers_batch_tags_for_only_new_images`。
> fork.102（2026-12-21，**数据集中心 UNC 远程条目防卡死 + 日志参数修正**）：`DatasetCenterWindow` 新增 `REMOTE_TIMEOUT=2.0`、`_timed_out_uuids`、`_read_overview()` 与 `_load_remote_overview()`：远程概览改后台线程 + 超时、超时条目不自动选中/不读概览、选中/打开/合并前提示刷新；修复 `_fill_table()` 默认选中排序第一的不可达 UNC 条目后主线程同步打开 SQLite 导致 AppHangB1（fork.89 只保护了注册表校验）。`ColoredFormatter` 改用 `record.getMessage()`，修复延迟日志参数打印成字面 `%s`（如 `Image import backup: %s`）。新增 `test_dataset_center.py` 2 例与 `tests/test_labeling/test_logger.py`。
> fork.101（2026-12-21，**空数据集创建 / 无图片目录建库 / 右键分组 / 合并归属**）：新增 Qt-free `services/dataset/creation.py`（`create_empty_dataset()`，显式入口 `require_empty=True`，打开目录 `require_empty=False`）；文件菜单、文件列表右键、数据集 chip、搜索框“+”与数据集中心工具栏新增“新建空数据集”（无省略号）；`FileSession.import_image_folder()` 对无图片目录直接创建并打开空数据集（不可读/不可写/库损坏报错，不退回 JSON 模式），`new_empty_dataset_dialog()` 创建后打开；右键菜单按“新建/导入/打开 → 复制/缩略图 → 划分/设置标签 → 移动到文件夹/移动到回收站/打开回收站”分组，相关文案去掉末尾省略号；合并复制源图片时保留源 `editor`/`modified_at`（合并到既有重复目标仍保留目标归属）。新增 `tests/test_dataset_db/test_creation.py`、文件表空目录/新建空数据集 UI 用例、chip/center 用例。
> fork.100（2026-12-21，**当前数据集图片导入 + 导入/打开入口拆分**）：新增 Qt-free `services/dataset/image_import.py`（`plan_image_import()`/`import_image_plan()`：源数据集只取活动图片、外部图片复制到 `imported/<slug>-<session>/` 并保留结构、根内源只登记、SHA-256 重复分组由既有对话框选择、`import_session('image-files')` 与 `.backup/` 备份）；`FileSession` 新增 `import_images_dialog()`/`import_folder_to_dataset_dialog()`/`_refresh_after_image_import()`；文件列表右键与搜索框“+”统一为“导入图片到当前数据集… / 导入文件夹到当前数据集… / 打开文件夹（切换数据集）…”，未打开数据集时前两项禁用。新增 `tests/test_dataset_db/test_image_import.py` 与文件表集成用例。
> fork.99（2026-12-21，**配置加载/保存容错 + 应用显示名 X-AnySuite**）：`get_config()` 对空/仅注释/`null`/非映射/读取失败的用户 YAML 记录 warning 并回退默认配置；`update_dict()` 忽略非映射输入；`save_config()` 改为同目录临时文件 + `fsync` + `os.replace()` 原子替换，失败保留旧文件；`__appname__` 改为 `X-AnySuite`，启动横幅与关于对话框引用该常量，原有手册/网站/GitHub 超链接与内部标识（`.xanylabelingrc`、CLI、应用数据目录、更新协议）不变；新增 `tests/test_config/test_config_loading.py` 与 `tests/test_app_info.py`。
> fork.98（2026-12-15，**标注撤销覆盖扩展 / 笔刷离开提交 / 撤销按钮与焦点**）：`Canvas.store_shapes(label=...)` 同步保存 `relations_backups` 与 `undo_labels`，`ShapeCommands.undo_shape_edit()` 恢复关系、更新 `host.other_data["relations"]` 并在状态栏显示“已撤销：<操作名>”；对象编辑对话框、批量编辑、属性面板、关系创建/删除均补快照；切换工具、切换图片、关闭窗口先提交笔刷，只有 `Esc` 放弃；`BrushToolbar` 增加撤销/重做按钮，滑块设为无焦点、数字框编辑结束归还画布焦点；`undo_last_point` 在笔刷模式禁用。图片删除仍走回收站，类别删除不撤销。新增 `tests/test_labeling/test_annotation_undo.py` 与工具栏按钮测试。
> fork.97（2026-12-15，**编辑笔刷孔内新建 / 多类型切换 / 顶部大小条**）：`Canvas.BRUSH_SHAPE_TYPES` 支持 polygon/rectangle/circle/rotation（circle 椭圆栅格化，修改后才转 polygon）；目标切换与孔内新建前用 `_flush_brush_target()` 提交旧目标（复用 `_finalize_brush_target()`，可拆分/写盘）；点击孔洞经 `brush_new_object_requested` 到 `AnnotationEditor.on_brush_new_object()` 弹窗新建对象，父对象保留孔；`_start_brush_punch()` 要求点击点在材料掩膜内，修复颜色泄漏；新增 `views/labeling/widgets/brush_toolbar.py`（顶部内联大小条，图像像素，`canvas.brush.radius` 持久化）与 `Canvas.brush_radius_changed`/`set_brush_radius()`；自动标注面板在笔刷激活时隐藏。
> fork.96（2026-12-15，**编辑笔刷独立入口**）：点击编辑笔刷不再要求先进入“编辑对象”并选中对象；`toggle_brush_mode` 直接切到编辑模式，`Canvas.set_brush_mode(True, allow_pending=True)` 支持无目标待命，首次在未锁定 polygon 内单击/拖动时由 `_brush_target_at()` 选中该对象并立即编辑（`_begin_brush_target()` 建掩膜/撤销基线）；新增 `brush_status` 提示与“有未完成草稿时不进入”的保护；`shape_selection_changed` 保持笔刷按钮可用；拆分后重进笔刷可点选任一块。图片/标注分层不变：`pixmap` 只读，`shapes` 为矢量标注层。
> fork.95（2026-12-13，**编辑笔刷挖孔 + 真实 outer+holes 几何 + 零宽开缝导出**）：`Shape` 新增 `holes`（`KEYS/to_dict/load_from_dict`，空孔不写 JSON）；`make_path()/paint()` 与画布独立掩膜层用奇偶填充绘制内环，命中/移动/旋转/复制/粘贴同步；刷子改用 `RETR_CCOMP` 写回 points+holes，新增单击挖孔（颜色连通区 ∩ 掩膜、红色预览、无面积保护）、擦断拆分（`shapes_split` 信号、共享新 `group_id`）与入口提示；导出侧新增 Qt-free `services/formats/geometry.py`（`ring_area`/`holes_to_slit` 零宽桥），YOLO/COCO/VOC 导出、训练物化、`.tlabel` 共用；掩膜导出挖孔；`duplicates` 指纹/对象锁 key/形状相同判断纳入 holes。
> fork.94（2026-12-13，**标准编辑键归焦点控件 / 训练 Project 可浏览**）：① `FileSession._focus_canvas_after_load()` 取代 `load_file` 里无条件的 `canvas.setFocus()`——文件列表/对象列表/表格/文本框有焦点时不再被画布抢走，点文件行后 `Ctrl+A` 能真正全选（此前每次点击都触发 `load_file` 又把焦点交给画布，而 `Ctrl+A` 是 `shortcuts.auto_label` 的窗口级快捷键）。② `auto_label` 默认改 `Ctrl+Alt+A`，`config.normalize_user_config()` 对旧默认值 `Ctrl+A` 做一次性迁移（自定义键保留）；③ `build_actions()` 末尾把 `copy`/`paste`/`undo`/`undo_last_point` 改为 `WidgetWithChildrenShortcut` 并 `host.canvas.addAction()`，四键只在画布有焦点时是标注动作，其他控件保留平台语义；`FileTableWidget` 的 `ShortcutOverride` 认领保留。④ Ultralytics 配置页 `Project` 行补 **浏览**（`browse_project_dir()` → `choose_directory()`），浏览后置 `_auto_project=False`，不再被任务类型切换覆盖。
> fork.93（2026-12-12，**窗口按钮 hover / 数据集中心懒加载 / 最近数据集 / 回收站光标**）：① `WindowButton.paintEvent()` 补 `super().paintEvent(event)`，让 chrome QSS 的 `:hover`/`:pressed` 背景真正绘制（此前只画矢量字形，三大金刚键无悬停反馈；关闭键悬停为 `close_hover`）。② `DatasetCenterWindow._fill_table()` 不再逐条 `overview()/category_split_counts()`，列表只读 `platform.db`；计数由 `_count_fill_timer`（`_start_counter_fill()`/`_fill_next_counters()`，每个事件循环一位）渐进填充，选中行由 `_on_selection_changed()` 立即填充并写 `_overview_cache`（30 个 2000 图数据集实测打开 1264 ms → 174 ms，`refresh()` 1133 ms → 146 ms）。③ `FileSession._register_dataset()` 重新打开已知数据集时调 `RegistryStore.touch()` 刷新 `last_opened_at`；`DatasetChip` 菜单改为“Recent datasets”，按 `recent_entries()` 最近打开优先、从未打开按名称垫底，最多 `MAX_RECENT_DATASETS`=12 条，超出追加“%d more in Dataset Center…”。④ “类别”页第 3 列表头 `Delete Objects` → `Delete Categories`（中文“删除类别”，行为仍是删除范围内该类别对象，表头 tooltip 复用复选框说明）。⑤ `FileSession.move_images_to_trash()`/`_trash_current_image()` 重建列表后按旧行号落在邻居行（上方被删的行数会抵扣），不再跳回第一行。
> fork.92（2026-12-08，**回收站入口/数据集注册/类别缓存隔离**，设计书 v1.74）：文件列表右键在数据库模式把选中图片 **Move to Recycle Bin**（`FileSession.move_images_to_trash()`：文件移到 `.trash/<image_id>/` + `delete_image()` 软删，可恢复；JSON 模式仍是 Remove from List）；回收站图片不进入导出/统计/训练。`FileSession._register_dataset()` 在打开/创建 `xanylabeling.db` 后立即用 `RegistryStore.add_from_folder()` 写入 `platform.db` 的 `dataset_registry`（真实 host 由 `MainWindow` 注入 provider；测试 host 无 provider，不污染机器级库）。`LabelManagerPanel._dataset_key()` 把“类别”页缓存绑定到 `dataset_repository`/`dataset_root`，切换数据集即使文件列表未变也重建；关闭数据集时 `FileSession._close_dataset()` 触发 panel.invalidate + `refresh_label_dialog_categories()`，JSON 模式恢复配置 labels 并清除序号/ID（`apply_categories(..., track_order=False)`）。
> fork.91（2026-12-07，**候选弹窗 + Tab 循环 + 类别 ID 绘制**，设计书 v1.73）：对象编辑的 startswith 补全从 `InlineCompletion` 改为 `PopupCompletion`（不再把“黑”立即改写成“黑线”）；`LabelQLineEdit.event()` 在 `QLineEdit` 的 Tab 焦点遍历之前拦截 `Tab`/`Shift+Tab`，按前缀循环**可标注**类别并同步主列表高亮，提示 `当前/总数 名称`；无候选或唯一精确匹配时恢复默认焦点行为，数字序号优先。`LABEL_ID_ROLE` 记录“类别”页 1 基行号，`LabelStatusDelegate` 在名称左侧绘制；仅数据库模式（`_category_order` 非空）显示，JSON 模式不显示，且不写入 `item.text()`。
> fork.90（2026-12-07，**外部 `.tlabel` 导入导出**，设计书 v1.72）：新增 Qt-free 的 `services/formats/tlabel.py`（实测 10578 个文件的格式事实：中心式 `ybox`、归一化 `points`、`rbox` 不可信、`imageHash`=图片 MD5、`annotatedAt` 无时区；解析容错 `{"p":[x,y]}` 变体，写出按 UTF-8/CRLF/`indent=2`/无末尾换行）。“上传”菜单新增 `tlabel HBB/OBB/SEG` 三项（`utils/tlabel_upload.py` + `TLabelUploadDialog`）：按**已登记图片**找同目录同名 `.tlabel`，`hbb` 读 `bboxes`、`obb`/`seg` 读 `segments` 且类别取配对 `bboxes[i]`，对象级 `gradeId`/`mutilLabel` 提升为图片标签（`等级-N`/`缺陷-x`/`位置-x`/`形状-x`/`程度-x`/`颜色-x`），`annotatedBy/annotatedAt` 写 `editor/modified_at`，源路径写 `source_label_path`；“导出”菜单新增对应三项（`utils/export.py::export_tlabel_annotation`，复用 `ExportDestinationDialog`，镜像目录写 `<stem>.tlabel`）。`annotation_import.build_annotation()` 改为透传 payload 的 `tags`/`extra`/`editor`/`modified_at`（YOLO 上传 payload 无这些键，行为不变），`store_annotation()` 增加 `source_label_path/format` 参数，`DatasetRepository` 增加 `set_source_label()`。
> fork.89（2026-12-07，**打包翻译路径 + 数据集中心防护 + 构建临时目录**）：`app.py` 冻结运行时用 `sys._MEIPASS/anylabeling` 定位 `.qm`，修复 onedir/onefile 中 `__file__` 位于 bundle 根导致翻译回退 `resources.py` 的问题；`DatasetCenterWindow` 对 UNC 注册表项做 2 秒线程超时、对 `registry.list()/check_dataset()/mark_missing()` 逐项捕获异常，填充表格时跳过远程概览，避免死共享导致打开窗口挂起；`build_executable.sh` 将构建期 `TEMP/TMP` 指到 `build/tmp`（Git Bash 用 `cygpath -w`），避免 onefile 更新助手报 `Could not create temporary directory!`。
> fork.88（2026-12-07，**导出目的地壳化 + MVC 约定**，设计书 v1.71）：新增 Qt-free 的 `services/export/destination.py`（默认名 `dataset_YYYYMMDD`、Windows 名称校验、目录状态、源目录包含关系）与 `views/labeling/widgets/export_destination_dialog.py`（父目录 + 数据集名称 + 最终路径预览 + 内联校验；`choose_export_destination()` 负责空目录直接使用、非空“合并/重命名/取消”，**不再提供删除**）。YOLO/VOC/COCO/DOTA/MOT 的目的地对话框全部改为该壳；`create_export_directory()` 在格式校验通过后才建目录。MASK/PPOCR/VLM 仍各自持有旧对话框，导出控制器仍在 `views/labeling/utils/export.py`，记入 `docs/开始.md` T25。
> fork.87（2026-12-07，**DB 模式 YOLO 导出修复 + 类别顺序统一**，设计书 v1.70）：`utils/export.py` 新增 `_dataset_annotation_data()`，`hbb/obb/seg/pose` 在数据库模式用 `DatasetRepository.load_annotation()` 构造 `{imageWidth,imageHeight,shapes}` 传给 `LabelConverter.custom_to_yolo(..., data=)`，不再读不存在的 JSON sidecar；seg 分支接受 `rectangle`/`polygon`/`quadrilateral` 并把矩形转四点多边形；DB 模式跳过 JSON `checked` 过滤。`label_categories.apply_categories(..., sort=False)` 成为 DB 同步的固定用法，对象编辑列表严格使用 `category.sort_index`（“Sort Labels”不再重排数据库类别），`LabelDialog._dataset_order` 同时阻止 `add_label_history()` 排序。只读打开 schema v2 库时 `list_categories()`/`category_counts()`/`non_enabled_category_counts()` 回退 `enabled`，避免缺 `status` 列报错。
> fork.86（2026-12-07，**批量删除连对象 + 类别序号定位**，设计书 v1.69）：`DatasetRepository.delete_categories(delete_objects=True)` 在同一事务里先软删该类别的全部对象（活动与回收站图片上的对象都算），再软删类别，返回 `deleted_objects`；“类别”页批量删除改为确认框列类别/活动对象/回收站对象数量，取消不改动（fork.85 的“有对象拒绝删除”撤销）。`LabelDialog` 新增 1 基序号定位：`set_category_order()` 记录“类别”页顺序，`LabelQLineEdit` 在纯数字输入时暂停内联补全并高亮候选，`N → 名称（回车采用）/不可分配/没有该序号的类别` 提示，`Enter`/`Tab` 只填名不提交。
> fork.85（2026-12-05，**类别生命周期状态 + schema v3**，设计书 v1.68）：`category` 增加 `status`（`enabled/reserved/disabled`）与 `updated_by`，删除从未有 UI 的 `in_class_list`（schema v2→v3，88 列）；`DatasetRepository` 新增 `category_usage()`/`set_category_status()`/`delete_categories()`/`non_enabled_category_counts()`，并把类别计数改为只统计活跃图片；`LabelManagerPanel` 增加状态列、多选与右键批量启用/预留/停用/删除（有对象拒绝删除），`LabelDialog` 用 `LabelStatusDelegate` 绘制状态列并禁用非启用项/过滤补全/校验手打；导出预检与训练数据页对“非启用类别仍有对象”给出非阻断提示；合并保留源类别状态；`.ts/.qm` 四语言同步。
> fork.80（2026-12-02）：标题栏/菜单栏字体与标题图标随界面缩放同步，修复“工具栏字体图标大、标题与菜单字体小”的不一致；`FramelessWindow.apply_ui_scale()` 新增，标题栏 QSS 不再固定 12px。
> fork.81（2026-12-02）：无边框 chrome 整体缩放（标题栏高度/窗口按钮/图标/菜单内边距随 scale），修复 fork.80 “字体变大但标题栏固定 30 px”导致的菜单栏空白；新增 `FONT_*` 排版令牌与 `qss_font()`，设置对话框改为令牌 + `apply_ui_scale()` 契约，并加“硬编码字号只减不增”棘轮测试。
> fork.82（2026-12-02）：训练界面 15 处硬编码字号迁移到 `qss_font(FONT_*)`（`DatasetPanel` 5、`ultralytics_widgets/style.py` 5、`custom_widgets.py` 4、`custom_dialogs.py` 1），棘轮基线 151 → 136，并新增“训练目录 0 处字面量”专项用例；训练窗口文字随界面缩放，`DatasetPanel` 被 RF-DETR 复用时同样生效。
> fork.84（2026-12-04，**T17 Phase 1，设计书 v1.57**）：训练窗口收敛为“公共壳 + 每框架配置页/控制器”。新增 `views/training/training_window.py`（三 tab、环境检测、日志、启停/导出状态机、关闭即停、设置持久化、导出注册）与 `views/training/framework.py`（`TrainingFrameworkController` 协议）；`services/training/runtime/settings.py` 提供 Qt-free JSON 设置读写；RF-DETR 重写为 `RFDETRConfigPage + RFDETRController + RFDETRDialog` 工厂，获得设置持久化与环境探测，菜单入口不变；Ultralytics 窗口本阶段不动。新增 `tests/test_auto_training/test_training_window.py` 8 例。
> fork.84（2026-12-04，**T18 2b-1**）：Ultralytics 窗口结构对齐——tab bar 可点击（`_on_tab_changed` 懒加载），删除向导式 `init_data_actions/init_config_buttons/init_training_actions`，新增底部 `_build_action_bar`（导入/保存配置、停止/开始/导出/关闭）；训练图预览移到数据页；保留隐藏的 next/previous 兼容属性供状态机使用（2b-2 类级拆分时删除）。
> fork.84（2026-12-05，**训练监控修正**）：RF-DETR worker 用 `ProgressTap` 解析 `Epoch N/M`，指标点改用真实 epoch（此前误用 TensorBoard 全局 step）；聚合器同 epoch 合并 + `latest_value()`（KPI 的 loss/lr 各取最新值）；补 lr/loss 别名；RF-DETR 由 TB `(step, wall_time)` 差分出 `speed`；面板加进度条并用日志 Epoch 兜底；“开始训练”只在训练 tab 可用。
> fork.84（2026-12-04，**训练壳一致性修复**）：壳改用显式 `TRANSLATION_CONTEXT = "TrainingWindow"` + `_tr()`（子类 `UltralyticsTrainingWindow` 不再落入未翻译的类名上下文）；环境块（Env/浏览/检测/状态）从训练页移到**配置页顶部**并归壳所有，Ultralytics 页面删除 Env 行、`config_widgets["env"]` 绑定壳控件；设置恢复提前到壳构建前。新增 `test_training_windows.py` 锁定两窗同壳、环境只在配置页、YOLO 中文标签。
> fork.84（2026-12-04，**T19**）：训练监控落地——`services/training/runtime/metrics.py`（指标契约/归一化/聚合/降采样）、`views/common/charts.py` 新增 `LineChart`、`views/training/metrics_panel.py`（KPI + loss/mAP 图 + 日志过滤 + 错误置顶）。壳训练页改为该面板，`training_metrics` 信号接入；Ultralytics worker 尾随 `results.csv`、RF-DETR worker 尾随 TensorBoard 事件发指标。
> fork.84（2026-12-04，**T18 2b-2**）：Ultralytics 拆成 `ultralytics_page.py`（配置页 1375 行）+ `ultralytics_controller.py`（控制器/信号适配/环境共享 881 行），`ultralytics_dialog.py` 为 32 行工厂；删除隐藏向导属性；壳 `closeEvent` 补释放数据集句柄。两框架现在共用同一窗口实现，仅配置页/控制器不同。
> fork.84（2026-12-04，**T18 2a**）：训练壳增加底部动作条（导入/导出配置、开始/停止/导出/关闭）、壳级配置预设（JSON 含 framework/python/settings，框架 schema 应用）与可选样本预览 `views/training/sample_preview.py`（数据页缩略图条，控制器用 `supports_preview/preview_images` 提供图片）；RF-DETR 已启用。Ultralytics 窗口本批未动，2b（配置页迁壳）单独做。
> fork.84（2026-12-04）：启动链把 OpenAI SDK 改为按需导入（`provider.py`、`chatbot_dialog.py`，`about_dialog.py` 的 markdown 也延迟），同机 `MainWindow` 导入 2.397 s → 1.017 s；设置窗口新增 `_checkbox_style()`，工具栏页与布尔设置项统一为主色选中态 + 白勾，修复浅/深色主题对比度；Windows CPU/GPU spec 的 `datas` 增加 `resources/translations/*.qm`，修复打包版数据集中心等新增文案回退英文。详见 `CHANGELOG-fork.md` §1–§3。
> 对应版本：4.3.2+fork.144（fork.144 修复标签组行在放大字体下显示被裁切（见 §5.43）；fork.143 右侧“属性与标签”页 + 单选图片属性/标签组与 schema v7（见 §5.42）；fork.142 修复“当前图片”逐图推理互相覆盖显示（见 §5.41）；fork.141 为评估模型列表迁库表 `evaluation_model`（schema v6，§5.40，取代 §5.39 的 `.xalp` 初版方案）；fork.140 初版评估模型列表曾按数据集 `.xalp` 持久化；fork.139 修复 fork.112 画布拆分漏导入导致绘制 NameError 崩溃（见 §5.36）；fork.138 为 T34 `LabelingWidget` 改继承 `QWidget`（继承/公开方法面契约变化升版）；fork.137 为 T12 第二阶段 2A：同数据集只读副窗口/接管编辑/刷新；fork.136 为排期状态清理，纯文档；fork.135 为 T16 真实环境验证 + RF-DETR CPU 默认；fork.134 为 T12 方案 B 多窗口数据集 MVP；fork.133 为 T1 数据库文档定稿合并 + T4 训练/评估导出核对关闭；fork.132 为 T25 导出壳化/控制器与 T6 归属核对；fork.131 为 T28 图片分析 MVP；fork.130 为 T26 Delete/Ctrl+D 焦点规则；fork.129 为 T5 项目文件 .xalp 与双击打开；fork.128 为 T32 审核 UI 修正：直接状态选择/路径稳健性；fork.127 为审核列/颜色/左下角单选/退回标注；fork.126 为 T23 训练多会话隔离；fork.125 为 T27 孔洞导入与并集补齐；fork.124 为 T20 训练配置页分区统一；fork.123 为 T21 训练导出格式选择器 + T29 收尾；fork.122 为 T10 非 YOLO 上传全部 DB 导入；fork.121 为 T33 训练运行/图片级血缘 + platform.db v4；fork.120 为 T32 图级 triage 状态/审计/30 天提醒 + schema v5；fork.119 为 T29 Batch 4 导出全面 DB 化/checked skip/LabelFile 收尾；fork.118 为 T29 Batch 3b 共享工作区/批处理/批量裁剪/核心 Tools/checked 清理；fork.117 为 T29 Batch 3a 数据管理层 JSON 路径退出；fork.116 为 T29 Batch 2 核心 JSON 工作模式退出；fork.115 为 T31 收件箱/导入去向/转移台账；fork.114 为 T30 外部 CSV 预测评估；fork.113 为 T29 Batch 1 DB 写穿止血；fork.112 为单一职责/MVC 重构，见 §17；fork.111 为评估叠加层显隐；fork.110 为模型库持久化与评估标题收敛；fork.109 为指标摘要呈现修正；fork.108 为评估指标摘要与复现记录；fork.107 为评估模型过滤/转置 ONNX 输出；fork.106 为评估页布局收敛；fork.105 为模型库共享/显式互跳；fork.104 为 ONNX 直载、自动标注来源与安全默认、模型评估；fork.103 为文件夹导入后触发批量标签；fork.102 为数据集中心远程 UNC 防卡死与日志参数修正；fork.101 为空数据集创建、无图片目录建库、右键菜单分组与合并源归属；fork.100 为当前数据集图片导入与导入/打开入口拆分；fork.99 为配置加载/保存容错与应用显示名 X-AnySuite；fork.94 为“Ctrl+A/C/V/Z 归焦点控件”（自动标注改 Ctrl+Alt+A、复制/粘贴/撤销收敛到画布、加载图片不再抢焦点）与训练配置页 Project 浏览按钮；fork.93 为窗口按钮 hover、数据集中心计数懒加载、chip 最近数据集、回收站光标、“类别”页列名改“删除类别”；fork.92 为回收站入口/数据集自动注册/类别缓存隔离；fork.91 为对象编辑候选弹窗/Tab/ID；fork.90 为外部 `.tlabel` 导入/导出；fork.19 的 T8 拆分未升版；fork.20 为 SAM 编码器 CPU 串行化与编码输出复制；fork.21 为无边框模块多屏最小化/最大化还原修复；fork.22 为文件表多选批量动作与图片标签并入“图像属性”页；fork.23 为标签管理器并入“类别”页；fork.24 为 T3/P1 数据集存储层接入文件表与单图读写；fork.25 为 T3/P2 搜索、统计与类别页接入 DB；fork.26 为 T3/P3a 导入项目与回收站；fork.27 修复普通目录未自动建库/二次打开仍扫 JSON；fork.28 修复 DB 连接未在退出时关闭与旧 sidecar 清理；fork.29 优化文件表缩略图与 DB 搜索快路径；fork.30 移除 `checked::` 搜索并补充设计书性能约束；fork.31 精简标题栏、文件表去掉标签列、“类别”页实时刷新与类别排序；fork.32 文件表批量设置标签、修复启动后“类别”页不刷新、统计合计行/列可过滤；fork.33 去掉对象列审核状态圆点、对象编辑对话框命名与单类别单击填入；fork.34 配置 `column_widths` 告警修复、“标志”区改为标签库并支持点击即写盘；fork.35 标签库登录提示、`tags::` 搜索与右键/Ctrl+单击查找使用该标签的图片；fork.36 标签库改为文件夹/数据集词表、双击添加、长标签宽度修复，翻译改为源码优先加载 `.qm`、资源生成改为发布时执行；fork.37 批量标签对话框更名为“批量设置图片标签”，支持添加/替换指定标签/删除全部三种模式，并从标签库选择标签；fork.38 导出 YOLO/COCO/DOTA/MOT 在 DB 模式直接使用“类别”页顺序、不再要求 classes.txt，“类别”页范围控件改为紧凑尺寸；fork.39 打开文件夹强制建库/不再回退 JSON，缺失文件只提供移除/跳过，标签库搜索移入标题栏，批量标签对话框复用标签库；fork.40 类别页表头批量导入（含空类别、改名/删除）、标签库标题计数/搜索高度修复、批量对话框标签库可随窗口拉伸、SAM ONNX 关闭 BFC arena；fork.41 类别批量导入改到右侧标签栏右上角（不再遮挡表头），文件表新增“移动到文件夹…”并同步 DB/JSON；fork.42 全部文件/文件夹选择改为原生对话框，“移动到文件夹”允许移出数据集，搜索新增 `editor::`/`author::`；fork.43 训练菜单新增“训练结果分析/SAM/RF-DETR/Efficient”四个规划占位入口；fork.44 YOLO 检测/分割/旋转框导出按 train/val/test/none 分目录并生成 data.yaml；fork.45 新增 CPU/GPU Conda 打包环境文件与构建文档；fork.46 新增环境创建脚本；fork.47 修正 conda 以 YAML 目录为 pip cwd 的说明；fork.48 在 environment 文件里显式列出 onnx/onnxruntime(-gpu)；fork.49 上传 YOLO 四格式改写数据库、取消 classes.txt 强制并自动推断 `labels/<split>`、上传选项对话框基类化、翻译抽取补全与守卫测试；fork.50 修复 zh_CN 译文占位符顺序导致的 YOLO 上传崩溃，并新增占位符顺序/类型守卫与崩溃回归用例；fork.51 修复重建 `.ts` 时动态翻译写法（`_tr`/常量/`_translate`/`QT_TRANSLATE_NOOP`）被丢弃导致右侧栏整块英文的问题，新增动态写法抽取与运行时回归；fork.52 移除 `TagLibraryWidget`/`BatchTagsDialog` 的翻译函数注入（注入 `host.tr` 导致登记上下文与运行时不一致、图像属性页标签库永久英文），改为控件自身 `self.tr` 并新增回归；fork.53–fork.62 的逐项说明见本表“最近核对日期”行；fork.63 重做训练窗口“数据/配置”页：训练输入改为磁盘数据集（新增 `services/auto_training/ultralytics/dataset_view.py` 与 `training_view.py`），移除“加载图像”与工作区快照分支，类别映射/合并用训练期派生视图实现并写 `class_map.yaml`，`dataset_ratio` 仅在数据集缺少 train/val 时生效，任务类型与模型参数迁到“配置”页，窗口内裸字符串全部包 `self.tr` 并补 100 条中文译文；fork.64 修复该窗口“状态”行被压缩成一行碎片的问题（状态改为整宽标签 + 摘要单行，路径留在输入框），并为类别映射补显式入口（`合并所选…/排除所选/恢复默认映射` 工具条、表格多选、两列最小宽度），补 11 条中文译文；fork.65 修复该表“训练类别”行内编辑框被压成 5 px 的缺陷（`FullCellEditorDelegate` + `EditableTable`，行高 30→38），无新增文案；fork.66 新增“打开 YOLO 数据集…”（就地导入 data.yaml：建库、按目录写 split、标签转对象、类别按 names 排序），补 7 条中文译文；fork.67 修复对象编辑对话框类别列表与数据集不一致（新增 label_categories.py，打开数据集与类别页重建时按 DB 覆盖同步）；fork.68 “数据”页改为 4 个 tab 并新增划分×类别/标签交叉矩阵（对象数/图片数/占比 + `Val = 0`/`训练占比 ≥90%` 提示），补 8 条中文译文）
> 训练数据层重构（P1a，2026-12-01，**不升 fork 版本**）：`services/auto_training/ultralytics/` 只保留训练执行层（`config/worker/trainer/exporter/environment/general/validators/utils/_io`）；数据集契约、读取器、交叉表、类别映射与训练视图物化移到 `services/training/dataset/`（`contract/breakdown/readers/{yolo,database}/view/source`），并由 `source.open_dataset_source()` 作为唯一入口。同批：`style.py` 归位到 `views/training/widgets/ultralytics_widgets/`；`services/dataset/yolo_dataset.py` 不再反向 import 训练层（快照签名加入 `xanylabeling.db` 的 mtime）；新增 `tests/test_auto_training/test_dataset_source.py` 4 例。P1b/P2 见下文同名说明。
> 格式层下沉（P1b，2026-12-01，**不升 fork 版本**）：新增 `anylabeling/services/formats/`（`__init__.py`、`yaml_io.py`、`yolo.py`），把 `data.yaml` 的 `names` 排序、split 目录解析、`images`→`labels` 映射、`data.yaml` 定位与图片枚举收成一份 Qt-free 实现；上传（`views/labeling/utils/yolo_import.py`）、数据库导入（`services/dataset/yolo_dataset.py`）、训练统计（`services/training/dataset/readers/yolo.py`）三处改为调用它，`services/training/dataset/io.py` 删除（YAML 助手移到 `formats/yaml_io.py`）。交互策略仍留在各自层：上传的“classes.txt 优先”、导入的“Pose 拒绝”。新增 `tests/test_utils/test_formats_yolo.py` 6 例。
> 训练窗口“数据”页抽成控件（P2，2026-12-01，**不升 fork 版本**）：`views/training/dataset_panel.py` 的 `DatasetPanel` 承接数据源选择、数据集下拉、概览、三张交叉表与类别映射（约 1.3k 行），`UltralyticsDialog` 只保留三 tab 装配、配置页与训练页。面板通过 `path_resolver` 注入框架特有的路径归一化（Ultralytics 传 `resolve_prepared_dataset`）、通过 `log_message` 信号回传操作日志，自身不 import 任何 `services/auto_training/*`，因此 RF-DETR 可直接组合。翻译上下文由 `UltralyticsDialog` 变为 `DatasetPanel`，生成器按源文本从上一份 `.ts` 恢复中文译文（zh 0 未翻译，幂等）。新增 `tests/test_auto_training/test_dataset_panel.py` 3 例。
> 数据页兼容层已移除（2026-12-02，**不升 fork 版本**）：`test_dialog.py` 的 102 处数据页引用改为显式 `dialog.dataset_panel.*`，随后删除对话框的 `_DATA_PAGE_ALIASES`、25 个委托方法与 4 个代理属性；对话框只在 9 处直接调用面板（`restore_data_source`/`reload_dataset`/`current_data_source`/`get_current_class_mapping`/`_dataset_path_for_inspection`/`dataset_snapshot`/`source_repository`）并保留 `dataset_root` 属性供面板向上取值。关闭窗口时改为 `panel.clear_cache()` + `panel.close_source()`（原 `getattr(self, "_close_source_database")` 在别名删除后会静默跳过，属顺手修掉的资源问题）。
> RF-DETR 导出注册（T16 第三步，2026-12-02，**fork.83**）：新增 `services/auto_training/rfdetr/export_auto_labeling.py`——`trained_class_names()` 从数据页映射取启用类别（合并收敛、排除剔除），`create_rfdetr_auto_labeling_config()` 写 `rfdetr_seg`/`rfdetr` 配置（`classes` **0 基**、`model_path` 相对配置文件、不写 `input_width/height`）；`RFDETRDialog._on_exported()` 导出后写配置并调用 `load_custom_model_config()` 立即注册；版本升到 `4.3.2+fork.83` 并推送。
> RF-DETR 训练窗口与菜单入口（T16 第二步，2026-12-02，**不升 fork 版本**）：新增 `views/training/rfdetr_dialog.py`（三 tab：复用 `DatasetPanel`、RF-DETR 配置页、训练/日志/导出），`RFDETRTrainingManager` 增加 `start_export()` 与 `export_completed`；菜单“RF-DETR”由占位改为真实入口，`SpecialWorkspaces` 支持 `rfdetr` 模式；新增 36 条 `RFDETRDialog` 文案并补 zh_CN 译文（qm 3020 条全完成）。字号全部走 `qss_font(FONT_*)`。
> RF-DETR 执行层（T16 第一步，2026-12-02，**不升 fork 版本**）：新增 `services/auto_training/rfdetr/` 的 `config.py`（档位表与参数校验）、`worker.py`（独立脚本：probe/train/export，无相对导入、无 PyQt）、`environment.py`（运行时绑定：`rfdetr-worker`）、`trainer.py`（`RFDETRTrainingManager`，Qt 信号 + 进程驱动）；`app.py` 增加隐藏 CLI `rfdetr-worker`。GUI 进程不 import `rfdetr`/`torch`，缺依赖时 probe 返回 `torch_missing`/`rfdetr_missing`。
> 通用训练运行时抽取第二批（D2，2026-12-02，**不升 fork 版本**）：runtime 增加 `build_app_worker_command()`（frozen/开发/外部解释器三种启动方式一份实现）、`emit_worker_event(prefix, ...)`、`handle_worker_output(prefix, ...)`；`trainer.py` 的启动命令与事件收发改为转发，线协议不变（worker 未改），并删除无调用点的 `kill_training_process_tree()` 与随之无用的导入。`TrainingManager`（Qt 信号/线程）仍留在框架层，runtime 不引入 Qt。
> 通用训练运行时抽取第一批（D2，2026-12-02，**不升 fork 版本**）：新增 `services/training/runtime/environment.py`（Qt-free、无翻译），承接 `Env`/解释器解析、版本化 payload、worker 命令（frozen 走框架 CLI 命令名）、环境变量、探针、进程树终止与 stdout 事件解析；`services/auto_training/ultralytics/environment.py` 收缩为约 110 行绑定层（worker 脚本路径 + `training-worker` CLI 名），原公开名全部转发，调用方无需改 import；`WorkerScriptMissing` 取代错误字符串匹配。`test_environment.py` 的 9 处 monkeypatch 目标改到 runtime 模块。第二批（`trainer.py` 的进程驱动与事件处理）未做。
> 共享模型工件层（T15，2026-12-02，**不升 fork 版本**）：新增 `services/models/artifacts.py`（Qt-free），承接断点续传（`.part` + `.part.meta`、`Range`/`If-Range`）、`.validated` 缓存标记、`.corrupt` 隔离与 `Content-Range` 解析；`services/auto_labeling/model.py` 删除本地重复实现（699→482 行）改为调用它并保留原公开名；`trainer.resolve_training_model_path()` 的 URL/裸 `.pt` 名/本地路径都补了 A1 校验（字节数 + `size:mtime`，不做 `torch.load`），URL 下载改在准备训练参数时续传。同批删掉 `types.py` 的重复 `DownloadCancelledError`。
> 旧工作区链路清理 + 导出/训练代码分离（2026-12-02，**不升 fork 版本**）：删除 fork.63 后失去调用方的 `create_yolo_dataset()`/`is_prepared_dataset()`/`format_classes_display()`/`parse_string_to_digit_list()`/`_link_or_copy_image()`、`validate_classes()`/`validate_data_file()`/`validate_task_requirements()`、`get_label_infos()`/`get_task_valid_images()`/`get_statistics_table_data()` 及 `TASK_SHAPE_MAPPINGS`/`TASK_LABEL_MAPPINGS`/`MIN_LABELED_IMAGES_THRESHOLD`/`get_data_path()`；`general.py` 447→122 行、`validators.py` 149→81、`utils.py` 200→39，目录合计约 3041→2475 行。`create_auto_labeling_config()` 及其助手移到 `export_auto_labeling.py`，`exporter.py` 692→514 行只留导出编排。`worker.py` 因被 `python worker.py payload` 直接执行（脚本模式不可用相对导入）而**保持自包含**，导出/训练的分界在父进程侧模块。
> 分析方式：以当前代码为准进行静态阅读、搜索与 AST 统计；fork.21 在真实 Windows 双屏（主屏 100% + 副屏 200%）上用原生消息探测与真实 `MainWindow` 复核窗口行为；fork.22/fork.23 用真实 `MainWindow` 离屏夹具做定向 pytest 与基线导出树对比；fork.24 用 P0 导入器生成 DB 后做离屏 `MainWindow` 打开/保存冒烟，并切回 JSON 目录验证兼容；fork.25 在同一离屏夹具上验证 DB 搜索、统计、类别读取/改名；fork.26 验证导入建库、回收站移动/恢复；fork.27 验证普通目录自动建库与二次打开走库；fork.28 验证 `rel_path`/`file_name`、旧 sidecar 清理、关闭后 WAL/SHM 消失；fork.29 用 7553 图 DB 做文件表/统计/搜索性能冒烟；fork.30 验证 `checked::` 移除与文件名 SQL 过滤；fork.31 用真实 `MainWindow` 离屏夹具验证标题栏按钮/全屏单按钮、五列文件表、“类别”页实时刷新与上移/下移写库，并用 HEAD 导出树做失败集合对比；fork.32 用 Qt-free 单测验证批量标签（JSON/DB 两路、归属盖章、未变化跳过）与统计合计单元格语义，并用真实 `MainWindow` 验证右键批量写库、启动后切页刷新、合计清空/设置搜索；fork.33 用离屏 `LabelDialog` 验证窗口标题与单类别单击填入，并用真实 `MainWindow` 验证对象列不再绘制状态图标；fork.34 用 Qt-free `TagCatalog` 单测 + `DatasetRepository.tag_counts()` 单测验证标签库数据源，并用真实 `MainWindow` 验证“点击标签立即保存并盖章”、只列未添加标签、搜索/折叠；fork.35 验证 `tags::` 在 JSON 求值器与 DB `image_summaries(tags=...)` 快路径一致、标签库未登录仍可点击并调用 `_ensure_operator()`、右键/Ctrl+单击把 `tags::` 写入搜索框；fork.36 用离屏 `TagLibraryWidget` 验证双击添加、单击不写、长标签 item 宽度 ≥96px，并用真实 `MainWindow` 验证文件夹/数据集词表在搜索过滤后仍包含未显示文件的标签；fork.37 用 Qt-free `merge_image_tags`/`apply_image_tags` 验证“替换指定标签”只改含旧标签的图片、其他标签保留、不含旧标签的图片不变，以及删除全部模式；并用真实 `MainWindow` 的批量标签流程验证 DB 写入；fork.38 用 `_dataset_category_names()` 单测验证 DB 类别顺序（含未使用类别）直接被导出读取，并用 `TestLabelManagerPanel` 验证范围行控件高度/宽度；fork.39 用真实 `MainWindow` 验证无库目录首次打开自动建库、缺失图片可从 DB 列表移除，并用离屏 `TagLibraryWidget`/`BatchTagsDialog` 验证搜索栏位于标题栏、批量对话框复用标签库；fork.40 用 `parse_category_names()`/`DatasetRepository.rename_category()/delete_category()` 单测与 `LabelManagerPanel` 导入用例验证批量导入和空类别显示，用离屏 `BatchTagsDialog` 验证标签库随窗口高度拉伸；fork.41 用真实 `MainWindow` 验证 Classes 页标签栏右上角导入按钮的显示/隐藏，并用 DB 目录移动用例验证图片+JSON+`rel_path` 同步；fork.42 用真实 `MainWindow` 验证移出数据集后行/DB 活跃行消失，用 `filter_image_files`/`image_summaries` 验证 `editor::张三`/`author::李四`、并检查原生对话框不再带 `DontUseNativeDialog`；T3/P0 用 Qt-free 存储层单测验证 schema/导入/往返；其余结论沿用 T8 阶段“基线工作树 vs 重构后”的 pytest 对比与离屏冒烟；各测试包的具体结果见 §16。
> 运行时行为、动态注册、条件导入和实际导入顺序结论可能不完整。上游 4.3.2 的分析内容保留作对照，fork.1/fork.2/fork.4/fork.19(T8)/fork.20(SAM 编码锁)/fork.21(无边框多屏)/fork.22(文件表多选与图像属性页)/fork.23(标签管理器并入类别页)/fork.24(T3/P1 数据集接入)/fork.25(T3/P2 搜索/统计/类别页)/fork.26(T3/P3a 导入/回收站)/fork.27(目录自动建库修复)/fork.28(DB 关闭/sidecar 清理)/fork.29(性能快路径)/fork.30(checked 搜索移除)/fork.31(标题栏/文件表列/类别页)/fork.32(批量标签/统计合计/类别页切页)/fork.33(对象列/对象编辑)/fork.34(标签库/配置告警)/fork.35(tags 搜索/登录提示)/fork.36(标签库词表/双击/资源流程)/fork.37(批量标签三模式)/fork.38(导出类别顺序/紧凑范围行)/fork.39(强制建库/缺失文件/标签库搜索/批量复用)/fork.40(类别导入/标题栏/对话框拉伸/SAM arena)/fork.41(标签栏导入/移动文件)/fork.42(原生对话框/移出数据集/编辑人筛选) 已改变的结构以本文当前版本说明为准。
> 行号锚点：T8 把 `label_widget.py` 从 9507 行降到 1805 行（fork.31 后），后续功能累积到 fork.111 的 2177 行（`LabelingWidget` 2094 行），fork.112 在 `closeEvent` 增补 `evaluation_panel.shutdown()` 后为 **2184 行**（类 2101 行、329 个方法，其中 269 个去掉 docstring 后为单语句方法）；`LabelingWidget.__init__` 从 2816 行降到 257 行。fork.112 之后的 fork.113–137 又使主链路继续增长：截至 2026-12-29 fork.137 复核，`label_widget.py` 为 2271 行（类 2164 行、334 方法、268 单语句、`__init__` 258 行），T37 后为 **2275 行**；fork.143 接入标签组刷新钩子后为 **2337 行**（类 **2230** 行、**334** 方法、**267** 个单语句方法，`__init__` 为 `115–378` 共 **264** 行）；`Canvas.finalise()` 仍为 `canvas.py:3596-3644`，但正文部分旧 `#L` 锚点已随增量漂移（本次已批量校正并重新校验 0 越界），定位仍优先使用类名和方法名（实现多数在 §5.11 模块）。
> 规模口径：本报告的行数一律按 `str.splitlines()` 统计（与 `Get-Content | Measure-Object -Line` 的口径不同，后者会少算），早期章节里的 8949/8768 等数字属于旧口径，已在 §1.1 与 §8 更新。

## 1. 范围与基线

| 项目 | 结论 |
|---|---|
| 项目根目录 | `E:\dev-GitHub\X-AnyLabeling-main` |
| Git 基线 | **当前核对基线：fork.143（“属性与标签”页 + 单选图片属性/标签组 schema v7，2026-12-30 升版；前一静态核对基线 fork.137 / `69f77eb`，2026-12-29，fork.137 + fork.136 + fork.135 + fork.134 + fork.133 + fork.132 + fork.131 + fork.130 + fork.129 + fork.128 + fork.127 + T23 + T27 + T20 + T21 + T29 收尾 + T10 + T33 + T32 + T29 Batch 4 + 3b + 3a + 2 + T31 + T30 + Batch 1；上一静态基线 `main` / `66d9773` fork.112，2026-12-25；Batch 1/T30/T31/Batch 2/3a/3b/4、T32、T33、T10、T21/T29 收尾、T20、T27、T23、fork.127/fork.128 审核 UI、fork.129 T5 项目文件、fork.130 T26 快捷键、fork.131 T28 图片分析、fork.132 T25 导出壳化/T6 归属核对、fork.133 T1 数据库文档定稿合并/T4 训练评估导出核对、fork.134 T12 方案 B 多窗口数据集、fork.135 T16 真实环境验证/CPU 默认、fork.136 排期状态清理、fork.137 T12 2A 增量见 §13.2/§16/文末）**；分析起点为 `main` / `c7c5518`（fork.3 治理提交）；后续 fork.4–fork.48 的结构变化见 §5/§16，T8 重构（fork.19 内、不升版）见 §5.11，fork.20 的 SAM 编码锁见 §5.3，fork.21 的无边框多屏修复见 §5.7，fork.22 的文件表多选与“图像属性”页见 §4/§5.11，fork.23 的标签管理器并入“类别”页见 §4/§5.11，fork.24–fork.48 的 T3 数据集接入与界面调整见 §5.12/§5.2A，实际提交哈希以 Git 记录为准 |
| 版本 | 4.3.2+fork.144，见 [app_info.py](../../anylabeling/app_info.py) |
| 语言 | Python，`requires-python >=3.11`，见 [pyproject.toml](../../pyproject.toml) |
| 主要框架 | PyQt6；ONNX/ONNX Runtime 为可选推理依赖 |
| 构建后端 | setuptools；PyInstaller 用于桌面可执行文件 |
| 主入口 | `xanylabeling = anylabeling.app:main`；亦支持 `python -m anylabeling.app` |
| 包构建 | `python -m build --no-isolation`，见 [build_and_publish_pypi.sh](../../scripts/build_and_publish_pypi.sh) |
| 最近核对日期 | **2026-12-29（fork.137 全文一致性与 MVC/SRP 复核；当前代码基线 fork.137 / HEAD `69f77eb`）**；此前 2026-12-27（fork.112 一致性复核与 T29 决策补录，后续随 fork.113–117 增量核对，当时静态基线 `66d9773`）；此前 2026-12-25（**fork.112 单一职责/MVC 重构**，见 §17；此前 2026-12-24 一致性复核，当时 fork.111 评估叠加层显隐；此前 fork.110 模型库持久化与评估标题收敛；此前 fork.109 指标摘要呈现修正；fork.108 评估指标摘要与复现记录；fork.107 评估模型过滤/转置 ONNX 输出；fork.106 评估页布局收敛；fork.105 模型库共享/显式互跳；fork.104 ONNX 直载 / 自动标注来源与安全默认 / 模型评估 + schema v4；此前 fork.103 文件夹导入后触发批量标签；fork.102 数据集中心远程 UNC 防卡死 + 日志参数修正；fork.101 空数据集创建/无图片目录建库/右键分组/合并归属；fork.100 当前数据集图片导入；此前 2026-11-24：T8 两阶段拆分 + fork.20 SAM 编码锁 + fork.21 无边框多屏修复 + fork.22 文件表多选与图像属性页 + fork.23 标签管理器并入类别页 + fork.24 T3/P1 数据集接入 + fork.25 T3/P2 搜索/统计/类别页 + fork.26 T3/P3a 导入/回收站 + fork.27 目录自动建库修复 + fork.28 DB 关闭/sidecar 清理 + fork.29 文件表/搜索性能 + fork.30 checked 搜索移除/设计书约束 + fork.31 标题栏/五列文件表/类别页实时刷新与排序 + fork.32 批量标签/统计合计/类别页切页 + fork.33 对象列/对象编辑 + fork.34 标签库/配置告警 + fork.35 tags 搜索/登录提示 + fork.36 标签库词表/双击/资源流程 + fork.37 批量标签三模式 + fork.38 导出类别顺序/紧凑范围行 + fork.39 强制建库/缺失文件/标签库搜索/批量复用 + fork.40 类别导入/标题栏/对话框拉伸/SAM arena + fork.41 标签栏导入/移动文件 + fork.42 原生对话框/移出数据集/编辑人筛选 + fork.43 训练菜单占位 + fork.44 YOLO 划分导出/data.yaml + fork.45 Conda 打包环境 + fork.46 环境创建脚本 + fork.47 YAML 目录 cwd 修正 + fork.48 显式 ORT 依赖 + fork.49 上传 YOLO 写库/对话框基类/翻译守卫 + fork.50 译文占位符崩溃修复 + fork.51 动态翻译抽取修复 + fork.52 翻译函数注入移除；同日新增设计书 §4.7 数据集管理与合并契约（v1.28，含 R1–R13 决策记录、删除与外部缺失处理、U10 注册表评估） + fork.53 数据集中心与合并 P0+P1（platform.db 更名、注册表+审计、概览/注释/删除二次登录、合并向导） + fork.54 修复打开目录后中心为空/只读打开误报/标签区留白 + fork.55 工具栏入口/概览表格/合并目标显示路径 + fork.56 标题栏数据集 chip + fork.57 chip 居中 + fork.58 概览三 tab/占比列/标签库完整词表 + fork.59 打开文件预览崩溃修复 + fork.60 文件对话框统一原生/移除预览子类 + fork.61 全部对话框调用迁移到 helper + fork.62 SHA-256 精确去重/schema v2 + fork.63 训练窗口数据/配置页重构（数据集浏览+类别映射+划分策略+全面国际化） + fork.64–fork.79 见各版本 `CHANGELOG-fork.md` + fork.80 标题栏/菜单栏字体与标题图标随界面缩放同步 + fork.81–fork.84 见各版本 `CHANGELOG-fork.md` + fork.85 类别生命周期状态（启用/预留/未启用，schema v3） + fork.86 批量删除连对象/类别序号定位 + fork.87 DB 模式 YOLO 导出改读库/类别顺序统一 + fork.88 导出目的地壳化与 MVC 约定 + fork.89 打包翻译路径/数据集中心防护 + fork.90 外部 `.tlabel` 导入导出 + fork.91 类别候选弹窗/Tab 循环/ID 绘制 + fork.92 回收站批量入口/数据集自动注册/类别缓存隔离 + fork.93 窗口按钮 hover/数据集中心懒加载/最近数据集/回收站光标 + fork.94 标准编辑键归焦点控件/训练 Project 可浏览 + fork.95 编辑笔刷挖孔/outer+holes/零宽开缝导出 + fork.96 编辑笔刷独立入口 + fork.97 编辑笔刷孔内新建/多类型/顶部大小条 + fork.98 标注撤销扩展/离开提交/笔刷撤销按钮与焦点 + fork.99 配置加载/保存容错与应用显示名 X-AnySuite） |

### 1.1 规模与统计口径

当前纳入统计的 `anylabeling` 非生成 Python 文件 **625** 个、`tests` 下 **271** 个（2026-12-30 fork.143 实测：新增 `services/dataset/tag_groups.py`、`views/labeling/tag_groups_controller.py`、`widgets/tag_groups_panel.py`、`widgets/tag_group_manager_dialog.py` 共 4 个应用文件与 `test_tag_groups.py`、`test_tag_groups_panel.py` 共 2 个测试文件；此前 621/269 为 2026-12-30 fork.140 后实测（T37 后曾为 620/268），T37 新增 host_protocols.py、测试文件数不变；T36 后曾为 619/268；此前 fork.139 缺陷修复时 618/266；T38 时为 264；T35 后为 618/263，fork.137 全文复核为 617/262；fork.137 新增 `views/labeling/operator/read_only.py`（1 类 `ReadOnlyGate`），无新增测试文件；fork.134 新增 `views/window_manager.py`（1 类 `WindowManager`）与 `tests/test_labeling/test_multi_window.py`（8 项，fork.137 扩至 10 项）；fork.133 无新增/删除文件；fork.129 新增 2 个应用文件 + 2 个测试文件；fork.130 无新增应用文件；fork.131 新增 4 个应用文件 + 1 个测试文件；fork.132 新增 `services/export/controller.py`、`services/export/source.py` 与 `tests/test_utils/test_export_controller.py`、`test_export_shell_migration.py`）。`git ls-files` 跟踪的 `anylabeling` `.py` 共 **622** 个（含 T35 `preparation.py`、T36 `maintenance.py`、T37 `host_protocols.py` 与 fork.140 `model_library.py`），其中 [resources.py](../../anylabeling/resources/resources.py) 为生成文件，排除后为 **621** 个；工作树另有 10 个未跟踪且被忽略的 `.py`（`services/auto_labeling/visualgd/model/ops/build` 8 个、同目录 `setup.py`、`views/labeling/widgets/auto_labeling/auto_labeling_ui.py`），均不计入。fork.113 无新增应用文件（新增 1 个测试文件 `tests/test_auto_labeling/test_batch_db_auto_labeling.py`）；fork.114 新增 4 个应用文件（`services/evaluation/external_predictions.py`、`services/evaluation/snapshot.py`、`views/labeling/external_prediction_controller.py`、`views/labeling/widgets/external_prediction_import_dialog.py`）与 2 个测试文件；fork.115 新增 5 个应用文件（`services/dataset/inbox.py`、`inbox_transfer.py`、`views/labeling/widgets/import_destination_dialog.py`、`inbox_transfer_dialog.py`、`inbox_ledger_dialog.py`）与 3 个测试文件；fork.116 无新增应用文件，新增 `tests/test_labeling/test_json_mode_exit.py`、`tests/test_labeling/db_ui_helpers.py` 并迁移 9 个旧 JSON 测试文件；fork.117 删除 `views/labeling/utils/tag_library.py`（`TagCatalog` 无生产调用）与 `tests/test_utils/test_tag_library.py`，新增 `test_batch3a_boundaries.py`/`test_batch3a_labels.py`；fork.118 新增 `utils/dataset_tools.py`、`vqa/vqa_store.py`、`chatbot/chat_store.py`（3 类）与 5 个测试文件；fork.119 无新增应用文件，新增 3 个测试文件；fork.120 新增 `services/dataset/triage.py`、`views/labeling/widgets/triage_reminder_dialog.py` 与 4 个测试文件（`test_triage.py`/`test_triage_reminder.py` 在 `tests/test_dataset_db`，`test_triage_actions.py`/`test_triage_reminder_dialog.py` 在 `tests/test_labeling`；后两者原名 `*_ui.py` 被 `.gitignore` 忽略而改名）；fork.121 新增 `services/training/lineage.py`、`views/labeling/widgets/training_lineage_dialog.py` 与 3 个测试文件；fork.122 新增 `services/dataset/format_import.py` 与 3 个测试文件；fork.123 无新增/删除应用文件，新增 `test_export_selector.py`/`test_legacy_save_shortcuts.py` 并迁移/扩展 `test_json_mode_exit.py`/`test_file_dialogs.py`/`test_settings`/`test_auto_training` 等；fork.124 无新增/删除应用文件，新增 `test_auto_training/test_config_sections.py`；fork.125 无新增/删除应用文件，新增 `test_labeling/test_union_holes.py`；fork.126 新增 `services/training/runtime/session.py` 与 `test_auto_training/test_training_sessions.py`，无删除应用文件；fork.127 无新增/删除文件，仅修改审核 UI 及其测试；fork.128 无新增/删除应用/测试文件；fork.129 新增 `project_file.py`（1 类 `ProjectFileError`）、`xalp_association.py`（1 类 `FileAssociationError`）与 2 个测试文件、1 个脚本（脚本不计入 anylabeling 文件数）；fork.130 无新增应用文件，新增 1 个测试文件；fork.131 新增 `image_analysis/` 4 个应用文件（2 类错误 + 1 个 `ImageInput` dataclass）与 1 个测试文件；fork.132 新增 `controller.py`（`TlabelExportResult` dataclass）、`source.py` 与 2 个测试文件；fork.134 新增 `views/window_manager.py`（1 类 `WindowManager`）与 `tests/test_labeling/test_multi_window.py`（8 项）。fork.112 相对 fork.111（557 非生成）净增 33 个文件：新增 35 个、删除 2 个（`services/auto_labeling/model_manager.py`、`worker.py` 迁至 `views/labeling/`，不是净新增）。新增：`core/` 8 个（原 `views/common/device_manager.py` 迁入计入 `core`）、`services/inference/` 3 个、`services/formats/{contract,errors,registry}.py` 与 `adapters/__init__.py`、`adapters/yolo.py` 5 个、`views/labeling/{evaluation_controller,evaluation_worker,import_job_runner,image_bridge,model_manager,worker}.py` 6 个（后两者由 services 迁入）、`services/dataset/import_job.py` 1 个、`views/training/{redirectors,rfdetr_manager}.py` 2 个、`services/formats/label_converter.py` 1 个、`services/auto_labeling/remote_context.py` 1 个，加上新增 Canvas 模块 8 个（`geometry/cuboid/mask/evaluation/relations/brush/magic_wand/renderer`）；测试净增 12 个（`tests/test_formats/` 4、`tests/test_architecture/` 2、`test_canvas/test_canvas_helpers.py` 1、`test_dataset_db/test_import_job.py` 1、`test_labeling/test_import_job_runner.py` 1、`test_auto_labeling/test_model_manager_boundary.py` 1、`test_auto_labeling/test_remote_context_cleanup.py` 1、`test_evaluation/test_evaluation_controller.py` 1）。精确文件清单以 `git diff --name-status 49c082c..HEAD` 为准。fork.49 当时的 490/158 与 fork.31–fork.34 的增量说明属旧数，不再逐版追述。AST 与依赖统计仍排除：

- [resources.py](../../anylabeling/resources/resources.py)：生成代码，只分析加载关系；
- `anylabeling/services/auto_labeling/visualgd/model/ops/build` 下 8 个生成 Python 文件，以及同目录 `setup.py`、`views/labeling/widgets/auto_labeling/auto_labeling_ui.py`（均未跟踪且被忽略，不计入）；
- `__pycache__` 缓存。

因此当前非生成应用统计集合为 **625 个 Python 文件**（`tests/` 下 **271** 个 `.py`）；当前 AST 统计有 **972 个类定义、889 个唯一类名**（fork.143 新增 `TagGroupError`/`TagGroup`/`TagGroupsController`/`TagGroupRow`/`TagGroupsPanel`/`TagGroupManagerDialog` 6 类；此前 2026-12-30 fork.140 后实测（新增函数式 `model_library.py`，类数不变；T37 新增 6 个 Protocol 类），T37 新增 6 个 Protocol 类；T36 时曾为 959/876；T38 时为 955/872；T38 新增 `_ReminderReadContext` 1 类；fork.122 新增 `FormatImportResult`/`_TargetImage`/`_ImageIndex` 3 类；fork.121 新增 `LineageError`/`TrainingLineageDialog` 2 类，fork.120 新增 `TriageError`/`TriageTransitionError`/`TriageReminderDialog` 3 类；核心类筛选沿用 fork.3 的类别集合，源码/测试引用次数按 HEAD 重算，见 §8.1；新增类以 `EvaluationController`/`EvaluationEngine`/`InferenceSession`/`ImportJob`/`ImportJobRunner`/`EvaluationOverlay` 等为准）。T3 新增（当前规模）`anylabeling/services/dataset/`（当前 **24** 个 `.py`，T3 初建时 16 个；fork.143 增 `tag_groups.py`）与 `widgets/trash_dialog.py`，以及 `tests/test_dataset_db/`（当前 **20** 个 `test_*.py`，另 `conftest.py` 与 `__init__.py` 共 **22** 个 `.py`；存储层、编解码、导入器、schema 同步、往返与适配器用例）；P1/P2/P3a 修改 `file_session.py`/`annotation_editor.py`/`file_list/controller.py`/`label_widget.py`/`right_sidebar.py`/`file_search.py`/`label_manager.py`/`actions/`/`repository.py`；2026-12-29 已按 fork.137 HEAD 重算源码/测试引用次数（§8.1），文件数分母以当前枚举为准。相比 fork.3，新增应用文件来自操作员身份服务包、登录/注册对话框与会话控件、fork.7 的无边框窗口包（`anylabeling/widgets/frameless/` 8 个 `.py` 文件（含 `__init__.py`）+ `anylabeling/widgets/__init__.py`），以及 T8 从 `label_widget.py` 拆出的实现模块家族（当前 `views/labeling/` 顶层 **31** 个非 init 实现模块（T37 新增 `host_protocols.py`）+ 顶层 `__init__.py`，另有 `actions/` 3 个、`file_list/` 4 个、`operator/` 2 个非 init 模块及 3 个包子包 `__init__.py`；`operator/` 的 `read_only.py` 为 fork.137 新增、`utils/tag_library.py` 已于 fork.117 删除）（第一阶段：`labeling/actions/` 3、`labeling/file_list/` 4、`labeling/operator/` 2、`auto_labeling_handoff.py`、`constants.py`、`widgets/workspace.py`、`widgets/splitters.py`、`utils/label_text.py`；第二阶段：`annotation_editor`、`file_session`、`object_editor`、`canvas_navigation`、`status`、`appearance`、`label_filters`、`shape_commands`、`draw_modes`、`special_workspaces`、`label_loop`、`relations`、`right_sidebar`、`actions/toolbar`、`widgets/attributes_panel`）；新增测试文件为身份库、归属字段、门禁逻辑、无边框窗口测试与 T3 数据集存储/适配测试；fork.112 另新增 `core/`、`services/inference/`、格式协议/YOLO 适配器、Canvas 拆分模块与对应测试（见 §17）。

### 1.2 纳入范围

- 入口、配置、主窗口、标注、画布、标签持久化和格式转换；
- 自动标注、模型下载/加载/推理、自动训练及导出；
- 点云、PPOCR、VQA、聊天、图像分类、视频分类；
- 设置、更新、公共组件、资源加载、构建和发布脚本；
- 测试源码用于静态判断测试引用和维护风险，不据此声称测试通过。

### 1.3 排除或限制深度

- `assets`、`docs`、`examples` 不作为代码结构事实来源，只在需要时定点查阅；
- 第三方依赖源码不分析，只记录本项目对其接口的使用；
- 模型算法、OpenGL/相机投影、PPOCR 富文本编辑器只覆盖公共接口，不逐行展开；
- 测试数据、模型权重、构建产物和生成代码不展开；
- 结构结论不依赖运行时验证；2026-12-29 复核以静态核对为主（AST/文件/链接/调用链），并重跑 `tests/test_architecture`：默认环境下子进程测试因 OpenBLAS 多线程内存分配失败 1 次（5 passed/1 failed），设进程级 `OPENBLAS_NUM_THREADS=1` 后 **6 passed**（3.24s，内存受限页面文件机器现象，非代码回归）；fork.113–117 的定向回归见 §16；其余 pytest、应用交互、真实推理/训练/导出或打包未重跑；fork.112 的定向回归见 §16，性能、模型精度、UI 实机表现和全量测试通过率不在本次结论内。

## 2. 分析计划与执行

| 批次 | 内容 | 执行结果 |
|---|---|---|
| 第 1 批 | 总览、入口、配置、模块级数据流与依赖图 | 已完成 |
| 第 2 批 | 标注主链路、持久化与相关核心类 | 已完成 |
| 第 3 批 | 自动标注、自动训练与相关核心类 | 已完成 |
| 第 4 批 | 专项子系统、支撑设施与外围脚本 | 已完成 |
| 第 5 批 | 解耦、维护指引、问题风险与覆盖声明 | 已完成 |

拟覆盖内容均已覆盖；本报告额外统一了生成文件排除口径，并增加 18 个核心类的总览图。未将计划中的静态分析扩大为运行或调试。

## 3. 入口与配置

### 3.1 应用入口

[app.py](../../anylabeling/app.py) 的 `main()` 是 GUI、格式转换和训练 worker 的共同入口。它先设置线程相关环境变量并解析参数，再通过 `set_work_directory()` 确定工作目录。`help/checks/version/config/convert/train-worker/training-worker/rfdetr-worker` 在 `special` 表中分发并直接返回；GUI 相关模块随后才导入，见 [app.py:271-299](../../anylabeling/app.py#L271-L299)。

GUI 组合链为：

```text
main() → MainWindow → LabelingWrapper → LabelingWidget
```

对应 [app.py:446-450](../../anylabeling/app.py#L446-L450)、[mainwindow.py:136-217](../../anylabeling/views/mainwindow.py#L136-L217)、[label_wrapper.py:8-40](../../anylabeling/views/labeling/label_wrapper.py#L8-L40)。`MainWindow` 负责窗口外壳、状态栏、关闭事件、窗口几何状态，以及把标注工具栏安装到 `ToolsDock`（`QDockWidget`）承载的 `ToolBarScrollArea` 中，实现左侧垂直滚动、顶部水平滚动的可停靠工具栏。工具栏位置和可见性显式保存为 `window/toolbar_area`、`window/toolbar_visible`；旧 `window/state` 在启动和关闭时移除，避免 Qt 恢复浮动工具栏导致 Windows 几何异常，见 [mainwindow.py:617-743](../../anylabeling/views/mainwindow.py#L617-L743)、[mainwindow.py:817-871](../../anylabeling/views/mainwindow.py#L817-L871)。

**维护重点：**把 GUI 或训练依赖移到入口顶层，可能破坏轻量 CLI 的懒加载；隐藏训练命令被子进程实际调用，不能当作死代码删除。修改窗口持久化时，不得重新写回 `window/state` 或绕过显式工具栏键。

### 3.2 配置加载与保存

[get_config()](../../anylabeling/config.py) 的覆盖顺序为：

1. 从包内 [xanylabeling_config.yaml](../../anylabeling/configs/xanylabeling_config.yaml) 读取默认值；
2. 读取用户 YAML 文件或 YAML 字符串；空文件、仅注释、`null`、根节点非映射、不可读或非法 YAML 记录 warning 并回退默认配置，合法内容规范化旧键后覆盖默认值；
3. 用 CLI 参数再次覆盖。

默认工作目录为用户主目录，可由 `--work-dir` 改写。用户配置保存到该目录下的 `.xanylabelingrc`，旧 `.anylabelingrc` 在新文件不存在时复制迁移，见 [config.py](../../anylabeling/config.py)。这些是代码定义的运行时路径，未检查用户机器上的实际文件。

`update_dict()` 对非映射输入直接忽略并记录警告，对默认配置中不存在的键只记录警告并跳过。`save_config()` 先写同目录临时文件、`flush`/`fsync` 后用 `os.replace()` 原子替换正式文件，失败时清理临时文件并保留旧配置，避免写中断留下空 `.xanylabelingrc`。界面设置由 [SettingsController](../../anylabeling/views/labeling/settings/controller.py) 修改配置并延迟保存。`QSettings("anylabeling", "anylabeling")` 另用于窗口和界面状态，与 YAML 是两套持久化通道。

**维护重点：**新增配置键通常要同时核对默认 YAML、校验/旧键规范化、设置 schema 和运行时应用逻辑，否则可能出现设置无法持久化或文件值被跳过；不要绕过 `get_config()` 的空/非映射回退，也不要把 `save_config()` 改回直接 `open(..., "w")` 覆盖正式文件。回归用例见 [tests/test_config/test_config_loading.py](../../tests/test_config/test_config_loading.py)。

## 4. 模块划分表

划分依据为目录、职责分层及入口调用链。“可插拔”仅指功能边界独立，不表示存在通用插件框架。

| 模块名 | 职责 | 主要目录/文件 | 对外接口 | 依赖模块 | 类型 | 分析深度 | 维护提示 |
|---|---|---|---|---|---|---|---|
| 应用入口 | CLI 分发、GUI 初始化、更新启动 | [app.py](../../anylabeling/app.py)、[app_info.py](../../anylabeling/app_info.py) | `main()` | 配置、主窗口、转换、训练、更新 | 入口 | 深入 | 修改命令参数须同步训练 worker 的命令构造，不能只改帮助文本；应用显示名统一取 `app_info.__appname__`（外部链接、配置/更新内部标识不随显示名改） |
| 配置与设置 | 默认/用户/CLI 配置合并及保存 | [config.py](../../anylabeling/config.py)、[controller.py](../../anylabeling/views/labeling/settings/controller.py) | `get_config()`、`save_config()`、`SettingsController` | 默认 YAML、日志 | 支撑 | 深入 | 新增键需同步默认 schema 与设置 schema；未知键不会自动加入配置；空/非映射用户配置回退默认、保存需保持原子替换 |
| 主窗口与标注编排 | 文件、图形、菜单、右侧 tab、工具栏及自动标注状态协调 | [mainwindow.py](../../anylabeling/views/mainwindow.py)、[label_widget.py](../../anylabeling/views/labeling/label_widget.py) | `MainWindow`、`LabelingWidget` | §5.11 的拆分实现模块（当前 `labeling/` 顶层 31 个非 init 模块 + `actions/`、`file_list/`、`operator/` 子包 3/4/2 个非 init 模块，各含包 `__init__.py`） | 核心 | 深入（T8 两阶段后复核） | `label_widget.py` 当前 2275 行（`LabelingWidget` 类 2168 行、334 个方法，其中 267 个去掉 docstring 后为单语句方法；`FileSession` 委托已改为复用固定 `self.file_session`，其余控制器 `Ctor(self)` 形式委托剩 184 个），只余窗口外壳/事件/缩略图/UI 密度与控制器委托；改构造参数、信号连接或 `__init__` 装配顺序仍会多点联动，具体职责先查 §5.11 |
| T8 视图控制器群 | 标注数据、文件生命周期、对象编辑、缩放导航、属性面板、门禁、自动标注交接、工具栏策略、外观/状态、过滤、绘制模式、关系、引导循环、专项窗口 | [annotation_editor.py](../../anylabeling/views/labeling/annotation_editor.py)、[file_session.py](../../anylabeling/views/labeling/file_session.py)、[object_editor.py](../../anylabeling/views/labeling/object_editor.py)、[canvas_navigation.py](../../anylabeling/views/labeling/canvas_navigation.py)、[widgets/attributes_panel.py](../../anylabeling/views/labeling/widgets/attributes_panel.py) 等 | 见 §5.11 类名与宿主契约 | Qt、`widgets/`、`utils/`、`services/` | 支撑（视图控制器） | T8 新增 | 多数为“宿主回调型”控制器：通过 `host` 属性表读写 `LabelingWidget`；但并非全部无状态——`OperatorGate` 持有 `service`/`baseline`/`suppress`，`FileSession` 持有 `_import_runner` 等导入任务引用，`FileListController` 持有表格/索引/缩略图缓存。改宿主属性时须同步对应模块 docstring 的契约表 |
| 动作表与菜单装配 | 创建全部 `QAction`、菜单结构、菜单专用动作、工具条元组；`Ctrl+C/V/Z`（复制/粘贴对象、撤销）作用域收敛到画布（fork.94） | [actions/builder.py](../../anylabeling/views/labeling/actions/builder.py)、[actions/menus.py](../../anylabeling/views/labeling/actions/menus.py) | `build_actions(host)`、`build_menus(host)` | Qt、`utils.new_action`、`get_icon/get_theme` | 视图装配 | 新增（T8） | 新增动作只在 builder 中定义；新增内容修改类动作必须同步 `OperatorGate.OPERATOR_REQUIRED_ACTIONS`；菜单从 `host.actions` 取动作，不要再引用 `__init__` 局部变量；**标准编辑键不得做成窗口级快捷键**（`Ctrl+A/C/V/Z` 归焦点控件，见设计书 §4.5），画布动作要 `setShortcutContext(WidgetWithChildrenShortcut)` + `host.canvas.addAction()` |
| 工作区装配 | 画布视图、指令栏/面板按钮、操作员条、中央布局、右侧栏、拆分器、会话状态恢复 | [widgets/workspace.py](../../anylabeling/views/labeling/widgets/workspace.py)、[widgets/splitters.py](../../anylabeling/views/labeling/widgets/splitters.py) | `build_canvas_view()`、`build_instruction_bar()`、`build_operator_bar()`、`build_workspace()`、`restore_session_state()` | Qt、`widgets/` 面板、`settings`、`file_list.constants` | 视图装配 | 新增（T8） | 构建函数只装配并设置宿主属性，不持有状态；顺序（画布 → 动作 → 指令栏 → 操作员条 → 工作区 → 会话）不能随意调整 |
| 无边框窗口 chrome | 启动形态二选一、自绘标题栏与窗口按钮（QSS 悬停/按下背景 + 矢量字形）、菜单嵌入/显隐、全屏、Windows 原生命中测试 | [widgets/frameless/](../../anylabeling/widgets/frameless) | `FramelessWindow`、`FrameMenuBar`、`TitleBar`、`WindowButton`、`FramelessTheme` | Qt、`get_theme()`、QSettings（宿主） | 支撑 | 新增 | 模块不依赖业务代码，可整包复制；`WindowButton.paintEvent()` 必须先 `super().paintEvent(event)` 再画字形，否则 chrome QSS 的 `:hover`/`:pressed` 不生效（fork.93）；Windows 原生行为需实机回归；启动后不能切换形态 |
| 文件列表、搜索与统计 | 六列文件表（文件/对象/导入时间/推理/划分/审核，T32 加第 6 列、fork.127 表头为“审核”/`Review`）、多选与批量划分/移除/复制/设置标签、布尔/`split`/`tags` 查询、类别×划分统计及点击反筛、图片标签库（数据集词表，DB-only，双击写库） | [file_list/](../../anylabeling/views/labeling/file_list)（`table.py`、`controller.py`、`constants.py`、`tags_dialog.py`）、[batch_tags.py](../../anylabeling/views/labeling/utils/batch_tags.py)、[widgets/tag_library.py](../../anylabeling/views/labeling/widgets/tag_library.py)、[file_search.py](../../anylabeling/views/labeling/utils/file_search.py)、[dataset_statistics.py](../../anylabeling/views/labeling/utils/dataset_statistics.py)、[statistics_table.py](../../anylabeling/views/labeling/widgets/statistics_table.py) | `FileTableWidget`、`FileListController`、`BatchTagsDialog`、`apply_image_tags()`、`TagLibraryWidget`、`parse_search_query()`、`matches_query_label_data()`、`StatisticsTable` | 数据集库 `DatasetRepository`、配置 | 核心 | fork.37 复核 | 查询语法、统计计数和点击反筛必须共用同一 split/无对象语义；`FileListController` 是行/列/排序/缩略图/多选批量动作的唯一实现，`LabelingWidget` 只有薄委托；改文件表映射时同时检查排序与当前文件索引；只有普通单击和键盘导航会打开图片，扩展选择手势必须由控件自身状态判断；`标签` 列已移除，不要再把图片 tags 写回文件表；批量标签写入走 `apply_image_tags()` 的 mode/old_tags，替换指定标签不能退化成整组覆盖或批量添加；标签库的数据源只走 `DatasetRepository.tag_counts()`（`TagCatalog` 已删除，fork.117），不要在 UI 里复制扫描逻辑或再读 sidecar |
| 模型存储目录 | 解析自定义/默认模型目录、迁移及旧目录扫描 | [model_storage.py](../../anylabeling/services/auto_labeling/model_storage.py)、[model.py](../../anylabeling/services/auto_labeling/model.py)、[model_manager.py](../../anylabeling/views/labeling/model_manager.py) | `resolve_model_directory()`、`migrate_model_directory()`、`ModelManager`（视图控制器） | 用户配置、文件系统、模型下载 | 支撑 | fork.112 补充 | 配置目录优先，默认/旧目录用于兼容扫描；迁移遇同名跳过，失败保留旧文件，修改时不能把它当成全量原子迁移；模型类型映射已迁到 `services/inference/registry.py` |
| 画布与通用部件 | 图形编辑、缩放、列表及交互组件；Canvas 的几何/掩码/关系/评估层、笔刷/魔术棒工具与渲染管线已抽模块（fork.112 阶段 1–4） | [canvas.py](../../anylabeling/views/labeling/widgets/canvas.py)、[canvas_geometry.py](../../anylabeling/views/labeling/widgets/canvas_geometry.py)、[canvas_cuboid.py](../../anylabeling/views/labeling/widgets/canvas_cuboid.py)、[canvas_mask.py](../../anylabeling/views/labeling/widgets/canvas_mask.py)、[canvas_evaluation.py](../../anylabeling/views/labeling/widgets/canvas_evaluation.py)、[canvas_relations.py](../../anylabeling/views/labeling/widgets/canvas_relations.py)、[canvas_brush.py](../../anylabeling/views/labeling/widgets/canvas_brush.py)、[canvas_magic_wand.py](../../anylabeling/views/labeling/widgets/canvas_magic_wand.py)、[canvas_renderer.py](../../anylabeling/views/labeling/widgets/canvas_renderer.py)、[shape.py](../../anylabeling/views/labeling/shape.py) | `Canvas`、`Shape`、`EvaluationOverlay`、`BrushEditTool`、`MagicWandTool`、`CanvasRenderer` | Qt、标注编排 | 核心 | fork.112 复核 | `Shape` 同时连接画布、标签列表和文件读写，坐标/字段变更须检查三处一致性；Canvas 新模块不得反向 import `canvas`（`test_canvas_helpers.py` 守护）；工具/renderer 经 host 适配器访问 Canvas，状态以兼容 property 暴露；分组/旋转、历史/输入分发/视口仍在 Canvas |
| 导出目的地（fork.88） | 格式无关的“父目录 + 数据集名称”壳、命名/路径安全、空目录与冲突处理 | [services/export/destination.py](../../anylabeling/services/export/destination.py)、[widgets/export_destination_dialog.py](../../anylabeling/views/labeling/widgets/export_destination_dialog.py) | `default_dataset_name()`、`validate_*()`、`directory_state()`、`ExportDestinationDialog`、`choose_export_destination()`、`create_export_directory()` | 导出函数、`tests/test_utils/test_export_destination.py` | 支撑（service + dialog） | 新增（fork.88） | service 不得 import Qt；对话框只收集/预览/校验，不决定格式；MASK/PPOCR/VLM 已全部迁移到该壳（T25，fork.132，见 §5.27） |
| 标签持久化与转换 | XLABEL JSON 只读输入兼容（`LabelFile`）与多格式转换（格式实现已下沉 services，旧视图路径保留 shim）；内部标注只存 SQLite | [label_file.py](../../anylabeling/views/labeling/label_file.py)、[services/formats/label_converter.py](../../anylabeling/services/formats/label_converter.py)、[label_converter.py](../../anylabeling/views/labeling/label_converter.py)（当前 27 行 shim）、[converter.py](../../anylabeling/views/common/converter.py) | `LabelFile.load()`/`load_image_file()`（只读，无 `save()`）、`LabelConverter`、`handle_convert_command()` | `core`、`services/formats`、本地文件 | 核心 | fork.112 复核 | `LabelFile.save()` 已于 fork.119 删除（`label_file.py` 仅 153 行只读输入适配，加载时忽略旧 `checked`），写库走 `DatasetRepository.save_annotation()`/`annotation_import.store_annotation()`；改字段时需检查加载兼容、DB codec 和转换器；YOLO 导入按任意空白切分、跳过空行，坏行抛 `YoloAnnotationError`（文件:行:原因），不要再回到 `split(" ")` + `int()`；新代码直接 import `services.formats.label_converter`，视图 shim 仅兼容并额外导出 `logger` |
| 上传标注与选项对话框（fork.49，fork.90 增补 `.tlabel`，fork.122 T10 全格式 DB） | “上传”菜单的格式转换与落库；共享对话框基类与上传类选项对话框；类别来源与标签目录推断；外部 `.tlabel` 导入数据库；T10 非 YOLO 9 格式统一走 `format_import` | [utils/upload.py](../../anylabeling/views/labeling/utils/upload.py)、[utils/yolo_import.py](../../anylabeling/views/labeling/utils/yolo_import.py)、[utils/tlabel_upload.py](../../anylabeling/views/labeling/utils/tlabel_upload.py)、[widgets/base_dialog.py](../../anylabeling/views/labeling/widgets/base_dialog.py)、[widgets/upload_dialogs.py](../../anylabeling/views/labeling/widgets/upload_dialogs.py)、[services/dataset/annotation_import.py](../../anylabeling/services/dataset/annotation_import.py)、[services/dataset/format_import.py](../../anylabeling/services/dataset/format_import.py) | `upload_*_annotation(host, ...)`、`upload_tlabel_annotation(host, mode)`、`import_voc/dota/coco/mot/mask/mmgd/odvg/ppocr/vlm_r1`、`FormatImportResult`、`BaseDialog`、`UploadFolderDialog`、`TLabelUploadDialog`、`UploadConfirmDialog`、`UploadCategorySection`、`detect_class_source()`、`guess_label_dir()`、`store_annotation()`、`set_source_label()` | Qt、`LabelConverter`、`DatasetRepository`、`Popup` | 视图装配 + 存储适配 | 新增（fork.49） | YOLO hbb/obb/seg/pose 在 DB 模式必须走 `store_annotation()`，不要再写 JSON sidecar（DB 模式不读它）；其余 9 种格式在 DB 模式由 `services/dataset/format_import.py` 导入写库（T10/fork.122 已删除 `_reject_dataset_mode_upload()` 拒绝逻辑）；`LabelConverter` 上传转换器的 `write=False` 供 DB 导入/内存解析返回 payload 不落盘（默认 `write=True` 供 CLI/文件输出）；新增对话框一律继承 `BaseDialog`，基类文案用显式 `QCoreApplication.translate("BaseDialog", ...)`，子类用 `self.tr`（见 §5.13） |
| 数据集数据库存储层（T3/P0–P3a） | SQLite 建库/事务/备份、XLABEL↔DB 编解码、Repository CRUD、XLABEL 目录导入、T36 维护用例 `maintenance.py`（回收站/移动/数据集删除事务与守卫）、YOLO 数据集目录导入（fork.66）；P1 文件表/单图读写；P2 搜索/统计/类别页；P3a 导入项目/回收站；fork.31 类别顺序；fork.49 上传写库适配；fork.85 类别状态；fork.112 后台导入任务 | [services/dataset/](../../anylabeling/services/dataset)（`connection.py`、`codec.py`、`repository.py`、`importer.py`、`schema.py`、`annotation_import.py`、`yolo_dataset.py`、`image_import.py`、`import_job.py`、`creation.py`、`category_status.py`、`errors.py`、`triage.py`、`inbox.py`、`inbox_transfer.py`、`format_import.py`、`registry.py` 等，当前共 **22** 个 `.py`）、[import_job_runner.py](../../anylabeling/views/labeling/import_job_runner.py)、[trash_dialog.py](../../anylabeling/views/labeling/widgets/trash_dialog.py) | `DatasetDatabase`、`DatasetRepository`、`ImageAnnotation`、`import_xlabel_folder()`、`import_yolo_dataset()`、`store_annotation()/store_annotations()`、`plan_image_import()/import_image_plan()`、`ImportJob`/`ImportJobRunner`、`create_empty_dataset()`；`DatabaseLabelFile`/`FileSession`/`RightSidebarTabs`/`LabelManagerPanel`/`TrashDialog`/`upload_yolo_annotation` 适配 | sqlite3、PIL、`schema.py`、`FileSession`、`AnnotationEditor`、`file_search`、`dataset_statistics`、`formats.registry`（YOLO 导入） | 支撑（存储） | 新增（T3/P0）；P1/P2/P3a/fork.31/fork.49 接入；fork.66 YOLO 数据集导入；fork.112 后台导入 | Qt-free 存储包；P1 由 `FileSession._open_dataset_for_folder/_load_database_folder/_prepare_database_file` 与 `AnnotationEditor._save_database_labels` 调用；P2 用 `statistics_rows()`/`category_counts()`/`rewrite_categories()` 与 `matches_query_label_data()`；P3a 用 `import_xlabel_folder()` 与 `.trash/<image_id>/`；fork.31 用 `category_counts()` 的 `sort_index` 顺序与 `set_category_order()` 持久化类别上移/下移；fork.49 的 `annotation_import.store_annotation()` 把上传转换结果合并（`preserve_existing`）后写入 `save_annotation()`，不在库中的图片记为 skipped；fork.66 的 `import_yolo_dataset()` 在 `data.yaml` 同目录就地建库、按 `images/<split>` 写 split、把 `labels/<split>/*.txt` 经 **`formats.registry.get_adapter("yolo").read_label()`** 转成对象（fork.112 起不再 import `LabelConverter`）、类别按 `names` 顺序写入 `sort_index`，已存在的图片行跳过（幂等），Pose 布局不支持；fork.112 的“导入图片/文件夹到当前数据集”扫描/执行改由 `ImportJob` 后台线程 + `ImportJobRunner` QTimer 轮询，保留进度/取消/确认/重复预览；首次打开无库目录的迁移与 `import_project_dialog` 仍同步。schema 常量须与 `docs/dev/db_design_assets/schema.sql` 保持结构一致（`test_schema.py` 守护）；`save_annotation` 按 uuid upsert、缺失对象软删、回收站用 `deleted_at`。同步文件数据尚未接入 DB；项目文件由 T5/fork.129 以文件夹级 `.xalp` 清单实现（不存 DB）；训练自 fork.69 起经训练内核物化接入 DB，导出自 fork.87/88 起支持 DB 读取；非 YOLO 9 种上传格式 DB 导入已于 T10（fork.122）接入（见 §5.16） |
| 应用状态数据库与数据集注册表（fork.53，fork.92 自动登记，fork.115 增台账，fork.121 增训练血缘） | 机器级 `platform.db`：`operator` + `meta` + `dataset_registry` + `dataset_registry_event` + `inbox_transfer`（fork.115）+ `training_run`/`training_run_image`（fork.121，APP_SCHEMA_VERSION 4，11 个训练索引）；旧 `operators.db` 自动迁移、v2/v3 就地升级保留数据；打开/创建数据集立即登记 | `anylabeling/services/app_state.py`、`identity/session.py`、`identity/store.py`、`dataset/registry.py` | `RegistryStore`（list/add/add_from_folder/rename/touch/mark_missing/relocate/mark_deleted/remove_record/events/check_dataset）、`ensure_app_schema()`、`FileSession._register_dataset()`（新库 `add_from_folder()`，已存在则 `touch()` 刷新 `last_opened_at`，fork.93） | `sqlite3`、`MainWindow` 注入 provider | 外围（无 Qt） | 新增（fork.53）；fork.92 自动登记 | 状态机 `active\|missing\|deleted`；删除必须二次登录 + 备份 + 事件；注册表只存路径/显示名/状态，概览计数从数据集库实时算（不写回注册表）；路径 `%APPDATA%/X-AnyLabeling/platform/platform.db`（Linux/macOS 对应 XDG/Application Support） |
| 默认收件箱与转移（fork.115/T31） | 默认收件箱定位/首次使用物化登记；统一导入去向；收件箱→项目数据集 Move/Copy、冲突裁决、逐图回滚；平台库转出台账 | [inbox.py](../../anylabeling/services/dataset/inbox.py)、[inbox_transfer.py](../../anylabeling/services/dataset/inbox_transfer.py)、[import_destination_dialog.py](../../anylabeling/views/labeling/widgets/import_destination_dialog.py)、[inbox_transfer_dialog.py](../../anylabeling/views/labeling/widgets/inbox_transfer_dialog.py)、[inbox_ledger_dialog.py](../../anylabeling/views/labeling/widgets/inbox_ledger_dialog.py) | `ensure_default_inbox()`、`list_project_datasets()`、`plan/execute_inbox_transfer()`、三个 Dialog；`open_external_file()`、`transfer_inbox_images()`；`FileSession` 新增 30+ 方法 | 服务 Qt-free；`FileSession`、`FileListController`、Action/menus、`APP_SCHEMA_VERSION` 4（T31 引入时为 3）、operator 服务 | 数据集服务 + UI | 新增（fork.115） | 收件箱是普通数据集库而非第二存储；启动不物化/不自动打开；目标 split=none；Move 硬删源行/文件；台账不自动清理；转移当前同步执行；T32 已另基于 `image_file.state` 实现 30 天未处理提醒（§5.14A，非台账清理）；T33 训练血缘见 §5.15 |
| 长文本省略（fork.74） | 表格单元格按中间省略显示长路径，保留首尾 | [elide_delegate.py](../../anylabeling/views/common/elide_delegate.py) | `ElideMiddleDelegate` | `QStyledItemDelegate`、`QFontMetrics.elidedText` | 外围 UI | 新增（fork.74） | 项目没有“中间省略”的官方控件级实现，委托是 Qt 官方扩展点；不得改成自绘整行（会丢主题/选中态） |
| 共用图表与视图模式（fork.73/75/76） | QPainter 图表（环形图、100% 堆叠横条、热力图）与“显示”组合框（滚轮可切换），数据集中心与训练窗口共用 | [charts.py](../../anylabeling/views/common/charts.py)、[view_mode_switch.py](../../anylabeling/views/common/view_mode_switch.py) | `BarChart`、`HeatmapChart`、`ViewModeSwitch`、`bar_segments()`、`heat_color()` | PyQt6、主题色、`services/training/dataset/breakdown.py` 的图表模型 | 外围 UI | 新增（fork.73） | 几何计算是纯函数（可单测）；不引入 matplotlib/QtCharts；图表只做“形状”，精确值以表格为准；不新建独立 pytest 模块测裸 QWidget（本环境会在退出时崩溃） |
| 文件/文件夹对话框助手（fork.60，fork.61 完成迁移） | 统一原生文件/文件夹对话框调用 | `anylabeling/views/file_dialogs.py` | `choose_directory`/`choose_open_file`/`choose_open_files`/`choose_save_file` | PyQt6 | 外围 UI | 新增（fork.60） | 一律调用 Qt 静态 API，不设 `DontUseNativeDialog`；原生对话框不能嵌入自定义控件，因此预览子类已删除；fork.61 将当时 87 处/28 个文件的调用迁到 helper；当前仍有 4 处直接调用 `QFileDialog`：`views/training/training_window.py:406/427/466`、`views/training/rfdetr_dialog.py:301`（待迁移，2026-12-29 复核）；经 helper 的调用点保留各自标题/过滤器/起始目录与 options |
| 重复图片检测（fork.62） | 精确去重：SHA-256、标注指纹、分组与策略 | `anylabeling/services/dataset/duplicates.py`、`anylabeling/views/duplicate_review.py` | `sha256_file`/`annotation_hash`/`group_duplicates`/`actions_from_choices`、`DuplicateReviewDialog` | — | 数据集服务/UI | 新增（fork.62） | 身份是文件字节 SHA-256（schema v2 `image_file.content_sha256` + 索引）；不做 pHash；标注指纹忽略 id/uuid/score/editor/时间戳/split/relations；决策由用户在预览对话框选择（同标注：保留两份/保留一条；不同标注：各自保留/合并到一条），不自动删除；合并与新文件夹导入共用该模块 |
| 数据集中心与合并（fork.53） | 独立窗口管理已知数据集；合并服务与向导 | `views/dataset_center.py`、`views/dataset_center_merge.py`、`services/dataset/merge.py`、`DatasetRepository.overview()/update_dataset_metadata()` | `DatasetCenterWindow`、`MergeDialog`、`plan_merge()`、`merge_datasets()`、`create_target_dataset()`、`create_empty_dataset()`（fork.101） | 数据集服务 + `RegistryStore` + operator 服务 | 外围 UI | fork.53；fork.101 新增工具栏“新建空数据集” | 合并为并集：图片复制到 `imported/<源slug>-<session>/`，同名类别归并（`ux_category_name`），跨名映射可选，split 默认保留源，疑似重复仅提示，`import_session` 溯源；列表只读注册表，计数由 `_count_fill_timer` 渐进填充（fork.93），不要在 `_fill_table()` 里逐条聚合；fork.101 合并复制源图片保留源 `editor`/`modified_at`，`_new_empty_dataset()` 创建空库后登记并 `open_requested`；fork.102 远程 UNC 概览/打开前校验受 `REMOTE_TIMEOUT` 约束，超时条目记入 `_timed_out_uuids` 并跳过自动选中/概览，禁止主线程同步访问 UNC |
| 操作员身份与标注归属 | 本地账号库、会话状态、未登录门禁与浏览模式、归属盖章判据、JSON 归属字段 | [identity/](../../anylabeling/services/identity)、[operator/gate.py](../../anylabeling/views/labeling/operator/gate.py)、[operator_dialog.py](../../anylabeling/views/labeling/widgets/operator_dialog.py)、[operator_bar.py](../../anylabeling/views/labeling/widgets/operator_bar.py)、[label_file.py](../../anylabeling/views/labeling/label_file.py)、[batch.py](../../anylabeling/views/labeling/utils/batch.py) | `OperatorStore`、`OperatorService`、`OperatorSession`、`OperatorGate`、`get_operator_service()`、`content_signature()`、`stamp_attribution()` | 配置工作目录、`MainWindow`、`LabelingWidget`、自动标注批量写盘、Qt | 支撑 | T8 复核 | 账号库在系统应用数据目录（与 work_dir 无关），旧路径仅作迁移来源；新增修改类动作必须登记到 `OPERATOR_REQUIRED_ACTIONS`；归属只在内容签名变化时盖章，账号不是安全边界；`OperatorGate.baseline/suppress` 是唯一归属基线状态，不要另建字段 |
| 自动标注 | 模型配置、下载/加载、推理和结果回传（视图控制器 + Qt-free 推理服务）；ONNX 直载探测与来源标记；结果合并、占位清理与“完成对象”兜底（视图侧交接） | [model_manager.py](../../anylabeling/views/labeling/model_manager.py)、[services/inference/registry.py](../../anylabeling/services/inference/registry.py)、[services/inference/session.py](../../anylabeling/services/inference/session.py)、[model.py](../../anylabeling/services/auto_labeling/model.py)、[onnx_import.py](../../anylabeling/services/auto_labeling/onnx_import.py)、[provenance.py](../../anylabeling/services/auto_labeling/provenance.py)、[auto_labeling.py](../../anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.py)、[onnx_import_dialog.py](../../anylabeling/views/labeling/widgets/onnx_import_dialog.py)、[auto_labeling_handoff.py](../../anylabeling/views/labeling/auto_labeling_handoff.py) | `ModelManager`、`InferenceSession`、`get_model_class()`、`AutoLabelingWidget`、`AutoLabelingHandoff`、`inspect_onnx()`、`build_model_config()`、`tag_shape_source()`/`tag_auto_shapes()` | `core`、配置、模型适配器、标注 UI、画布/标签列表 | 核心 | fork.112 复核 | 模型 `type`、模型清单、注册表映射和适配器构造参数必须同步（93 类型在 `services/inference/registry.py`，新增模型只改注册表）；`ModelManager.predict_shapes()` 在视图边界把 QImage 转 numpy、把 `core.Shape` 转成视图 `Shape`；合并规则集中在 `AutoLabelingHandoff`，`LabelingWidget` 只保留同名委托；新增模型类型注册表测试与 `tests/test_architecture` 会检查延迟加载与 Qt-free |
| 模型评估（fork.104，fork.112 控制器化；T35 准备下沉） | 独立于标注的模型推理、四类任务匹配、指标汇总、结果持久化与只读对比界面 | [services/evaluation/](../../anylabeling/services/evaluation)（`metrics.py`、`runner.py`、`store.py`、`external_predictions.py`、`snapshot.py`、`preparation.py` 等 **7** 个 `.py`）、[evaluation_controller.py](../../anylabeling/views/labeling/evaluation_controller.py)、[evaluation_worker.py](../../anylabeling/views/labeling/evaluation_worker.py)、[evaluation_panel.py](../../anylabeling/views/labeling/widgets/evaluation_panel.py)、[evaluation_window.py](../../anylabeling/views/labeling/widgets/evaluation_window.py) | `compute_metrics()`、`EvaluationEngine`、`EvaluationController`、`EvaluationWorker`、`EvaluationStore`、`EvaluationPanel`、`EvaluationWindow`、`prepare_model_run()`（T35） | `DatasetRepository`/`DatasetDatabase`、`InferenceSession`、画布/文件表、Qt | 服务/UI | 新增（fork.104）；fork.112 复核；T35 准备下沉 | 评估表与标注表分离，评估只读叠加、不写标注；`EvaluationEngine`（Qt-free）经 `InferenceSession` 推理；评估下拉仅列自定义兼容模型（fork.107），metrics JSON schema 2（fork.108），叠加层显隐（fork.111）；worker 生命周期与逐图/完成落库归 `EvaluationController`（fork.112）；**T35（2026-12-29，不升版）起读真值、组 tasks、snapshot 与 `create_run` 在 Qt-free `services/evaluation/preparation.py`**，面板只收集参数/守卫/同步缓存/进度与文案（准备仍同线程执行，见 §5.33）；T30 外部 CSV 为只读预测输入 |
| 模型库共享/互跳（fork.105） | 自动标注与评估共用模型库；兼容模型双向显式跳转，不复制模型、不自动运行/晋级 | [searchable_model_dropdown.py](../../anylabeling/views/labeling/widgets/searchable_model_dropdown.py)、[auto_labeling.py](../../anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.py)、[evaluation_panel.py](../../anylabeling/views/labeling/widgets/evaluation_panel.py) | `ModelItem.evaluateRequested`/`modelEvaluateRequested`、`AutoLabelingWidget.select_model_by_name()`/`on_evaluate_model_requested()`、`EvaluationPanel.focus_model()`/`use_for_auto_labeling()` | `ModelManager.model_configs_changed`、`TYPE_TASKS`、`DatasetRepository.list_categories()` | 自动标注 / 评估 | 新增（fork.105） | 评估只显示兼容类型；`focus_model()` 只切页不运行；`use_for_auto_labeling()` 只选/加载同一模型，不运行、不切换替换开关、不复制配置；类别无交集需确认；模型库变化刷新两侧，评估运行中收到变更则结束后补刷；评估与自动标注 `selected` 状态独立，不合并 |
| 数据集格式事实与适配器（P1b/T13，fork.112 扩展） | YOLO `data.yaml`/split/`images`→`labels`/图片枚举；YAML 读写；**进程内静态格式适配器协议/注册表**（`contract/errors/registry/adapters/yolo`）与 YOLO 行编解码/布局读写 | [services/formats/](../../anylabeling/services/formats)（`yolo.py`、`yaml_io.py`、`contract.py`、`errors.py`、`registry.py`、`adapters/yolo.py`、`label_converter.py`） | `names_from_data()`、`read_dataset_names()`、`resolve_root()`、`split_dirs()`、`resolve_dir()`、`find_dataset_yaml(depth=)`、`label_path_for(root=)`、`iter_images()`、`load_yaml_config()`/`save_yaml_config()`；`get_adapter()/get_spec()/format_ids()/supports()`；`YoloAdapter.read/write/read_label`、`encode_lines(profile=)`、`count_label_rows()`、`remap_yolo_lines()` | 无（Qt-free、无翻译、不依赖任何上层服务/DB） | 上传 / 导出 / 数据集导入 / 训练物化共用 | 新增（P1b；fork.112 适配器） | 这里只放**格式事实**，不放交互策略（类别来源优先级在视图、Pose 拒绝在 `yolo_dataset.py`）；协议是**静态内建表 + 懒加载**，不做动态插件/热插拔；DB/JSON 来源由 `AnnotationSource/Sink` 协议隔离（目前只有协议，无实现）；YOLO 既有输出差异通过 `profile="export"`/`"training"` 保留（见 §17.6）；新增格式按同一形态加 `adapters/<format>.py` + 注册表项 + 测试，不要在各层复制解析 |
| 编辑笔刷 v2（fork.97，2026-12-15） | 孔内新建对象、多对象切换、矩形/圆/旋转框掩膜化、顶部大小条 | [canvas.py](../../anylabeling/views/labeling/widgets/canvas.py)、[annotation_editor.py](../../anylabeling/views/labeling/annotation_editor.py)、[brush_toolbar.py](../../anylabeling/views/labeling/widgets/brush_toolbar.py) | `BRUSH_SHAPE_TYPES`、`_shape_to_brush_mask()`、`_flush_brush_target()`、`_finalize_brush_target()`、`_brush_hole_at()`、`_brush_material_at()`、`brush_new_object_requested`、`on_brush_new_object()`、`BrushToolbar`、`set_brush_radius()` | 无新增外部依赖 | 标注工具、对象编辑、用户配置 | 修正/新增（fork.97） | 点击材料内才可挖孔（`target.mask[y,x] > 0`），孔内点击走新建；新对象以孔洞轮廓为外环且父对象保留孔；矩形/圆/旋转框仅修改后转 polygon；`canvas.brush.radius` 为图像像素（1–200），不改为屏幕像素；新对象的笔刷内撤销限制见 CHANGELOG |
| 标注撤销与提交（fork.98，2026-12-15） | 当前图片内对象级标注与关系统一撤销、离开笔刷自动提交、笔刷撤销按钮与焦点 | [canvas.py](../../anylabeling/views/labeling/widgets/canvas.py)、[shape_commands.py](../../anylabeling/views/labeling/shape_commands.py)、[object_editor.py](../../anylabeling/views/labeling/object_editor.py)、[attributes_panel.py](../../anylabeling/views/labeling/widgets/attributes_panel.py)、[relations.py](../../anylabeling/views/labeling/relations.py)、[draw_modes.py](../../anylabeling/views/labeling/draw_modes.py)、[file_session.py](../../anylabeling/views/labeling/file_session.py)、[brush_toolbar.py](../../anylabeling/views/labeling/widgets/brush_toolbar.py) | `relations_backups`、`undo_labels`、`peek_undo_label()`、`pop_undo_snapshot()`、`store_shapes(label=)`、`undo_shape_edit()`、`may_continue()`、`load_file()`、`on_brush_mode_changed()` | 无新增依赖 | 标注历史、文件切换、笔刷工具条 | 修正/扩展（fork.98） | 历史仅当前图片，切换/重置后清空；`relations_backups` 必须与 `shapes_backups` 同步 pop/trim；图片级 tags/description、文件删除与类别删除不纳入（`checked` 已于 fork.118 移除）；只有 `Esc` 是取消，其余离开路径提交；焦点规则沿用 fork.94 |
| 编辑笔刷入口（fork.96，2026-12-15） | 独立工具入口：点笔刷后可直接在已有 polygon 上开始编辑；与“编辑对象”互斥，有草稿时不进入 | [draw_modes.py](../../anylabeling/views/labeling/draw_modes.py)、[canvas.py](../../anylabeling/views/labeling/widgets/canvas.py)、[object_editor.py](../../anylabeling/views/labeling/object_editor.py) | `toggle_brush_mode()`、`set_brush_mode(allow_pending)`、`_brush_target_at()`、`_begin_brush_target()`、`brush_status`、`shape_selection_changed()` | 无新增依赖 | 标注工具、对象编辑、操作员门禁 | 修正（fork.96） | 无目标时只能由画布内“包含该点”的 polygon 设为目标（不按最近顶点吸附）；编辑笔刷激活期间“编辑对象”动作应禁用，退出后恢复；`edit_brush_mode` 不再因无选择而禁用，无效目标只给提示；笔刷只改 `shapes`，不得写 `pixmap` |
| 几何/孔洞适配（fork.95，2026-12-13） | 内外环面积、`outer+holes` → 零宽桥单环（弱简单多边形），供“一行一个多边形”的格式表达中空 | [services/formats/geometry.py](../../anylabeling/services/formats/geometry.py) | `ring_area()`、`holes_to_slit()` | 无（Qt-free、无翻译、无 I/O） | `LabelConverter.custom_to_yolo/coco/voc`、`training/dataset/readers/database.render_yolo_lines`、`formats/tlabel._shape_points` | 新增（fork.95） | 桥宽必须为 0：栅格面积等于 `outer - holes`，任何有宽度的通道都会引入系统性少算；孔环向会归一化为与外环相反，保证 shoelace 是减法；多孔按最近优先链式连接，跨边/中点越界检查失败时回退最近候选而不是丢孔；严格校验器可能判 `Ring Self-intersection`，这是弱简单多边形的预期结果，shapely `buffer(0)` 可恢复内环 |
| 外部 `.tlabel` 格式（fork.90，2026-12-07） | 第三方工业标注格式的实测契约：解析（`ybox` 中心式、归一化 `points`、`{"p":[x,y]}` 容错、`rbox` 不可信）、转换为三种任务的 XLABEL payload、图片标签派生、导出文档构造与写出（UTF-8/CRLF/`indent=2`） | [services/formats/tlabel.py](../../anylabeling/services/formats/tlabel.py) | `parse_tlabel()`、`load_tlabel_file()`、`bbox_corners()`、`paired_labels()`、`dimension_tags()`、`dimension_lookup()`、`dimensions_from_label()`、`build_payload()`、`tlabel_document()`、`dump_tlabel()`/`write_tlabel_file()`、`find_tlabel_for_image()`、`file_md5()`、`annotated_at_to_iso()`/`iso_to_annotated_at()`、常量 `SHAPE_TYPES`/`DIMENSIONS`/`DEFAULT_TAG_KEYS`/`EXTRA_KEY`/`SOURCE_FORMAT` | 无（Qt-free、无翻译、只读源文件；不 import `views.*`） | `utils/tlabel_upload.py`、`utils/export.py::export_tlabel_annotation` | 新增（fork.90） | 坐标以**图片真实尺寸**反归一化，不用文件里声明的尺寸（实测 3/10578 不一致）；`rbox` 既不读也不写零值，导出必由点重算；`mutilLabel` 导出先用图片标签的 `维度-值` 校正维度归属，纯按 `@` 位置只有 55% 正确；`objectId` 只是 `obj.names` 下标，类别以 `objectName` 为准；`OBB`/`SEG` 类别取配对 `bboxes[i]`（segments 自身 37.5% 是工具默认类）；fork.95 起带 holes 时写出零宽桥单环；改字段契约要同步设计书 §4.2.2 与 `tests/test_utils/test_formats_tlabel.py` |
| 训练运行时（D2，2026-12-02） | 框架无关的训练子进程机制：`Env`/解释器与路径解析、版本化 payload、worker 命令（含 frozen 走 CLI）、环境变量、探针（`EnvironmentManager`）、进程树终止、stdout 事件协议；默认数据根 `<work>/xanylabeling_data/trainer/<framework>` | [services/training/runtime/environment.py](../../anylabeling/services/training/runtime/environment.py) | `expand_training_path()`、`resolve_training_python()`、`resolve_training_data_directory(value, framework)`、`find_worker_script()`、`create_worker_payload()`、`build_worker_command()`、`build_probe_command()`、`build_app_worker_command()`、`build_worker_environment(extra)`、`parse_worker_output()`、`emit_worker_event()`、`handle_worker_output()`、`terminate_process_tree()`、`EnvironmentManager(worker_script_path, cli_command, extra_environment)` | 无（Qt-free、无翻译；仅依赖 `anylabeling.config.get_work_directory`） | Ultralytics 绑定层 + RF-DETR 绑定层（均已落地） | 新增（D2 第一批） | 这里放“怎么起子进程/怎么读事件”，不放“训练什么”（超参、worker 入口、导出留在框架包）；框架绑定层只声明 worker 脚本相对路径与 CLI 命令名；改事件前缀/协议版本会同时影响 worker 与 `trainer.parse`，两边用例要一起跑；`build_worker_environment` 不再内置任何框架变量，由绑定层传 `extra` |
| 模型工件共享层（T15，2026-12-02） | 断点续传（`.part`/`.part.meta`）、`.validated` 缓存标记、`.corrupt` 隔离、内容长度解析；A1 校验（字节数 + `size:mtime`） | [services/models/artifacts.py](../../anylabeling/services/models/artifacts.py) | `download_with_resume()`、`ensure_asset_validated()`、`is_validation_cached()`、`write_validation_marker()`、`quarantine_corrupt_file()`、`total_from_content_range()` | 无（Qt-free；仅以 `auto_labeling/types.py` 的 `DownloadCancelledError` 为取消信号） | 自动标注下载 + 训练基座下载 | 新增（T15） | 内容校验策略由调用方决定：`.onnx` 走 `safe_check_model` 子进程，`.pt` 按 A1 只做字节数与标记；改 `.part`/标记命名会同时影响自动标注与训练缓存，两侧用例要一起跑；不要把 `torch.load` 放进 UI 进程 |
| 训练数据内核（P1a，2026-12-01） | 数据集契约与读取（YOLO 导出/分类文件夹/数据集库）、划分×类别/标签交叉表、类别映射与派生训练视图、数据源门面 | [services/training/dataset/](../../anylabeling/services/training/dataset)（`contract.py`、`breakdown.py`、`readers/yolo.py`、`readers/database.py`、`view.py`、`source.py`） | `DatasetSnapshot`、`CategoryRow`/`SplitRow`/`DatasetEntry`、`MappingEntry`/`ClassMappingPlan`、`TrainingView`、`BreakdownRow`/`Grid`、`open_dataset_source()`/`DatasetSource`、`inspect_dataset()`、`build_training_view()`/`build_database_training_view()` | `services/formats/`（布局与 YAML 事实）、duck-typed `DatasetRepository` | 数据集服务/训练窗口共用 | 新增（P1a） | 契约靠数据类不靠继承：新训练框架只产出 `DatasetSnapshot`、消费 `TrainingView`，不得 import `services/auto_training/<framework>/`；内核不得 import `views.*`；`source.py` 是唯一接触 `DatasetDatabase`/`DatasetRepository` 的地方；`inspect_dataset()` 的缓存签名含 `data.yaml`/`images`/`labels`/`xanylabeling.db` 的 mtime，改缓存键要同步 `services/dataset/yolo_dataset.py` 的注释 |
| 训练窗口“数据”页（P2，2026-12-01） | 数据源选择（库/文件）、数据集中心下拉、概览、划分×类别/标签与类别×标签矩阵、类别映射（合并/排除/恢复）、导出提醒、比例控件 | [views/training/dataset_panel.py](../../anylabeling/views/training/dataset_panel.py) | `DatasetPanel`、`snapshot()`、`class_mapping_plan()`、`set_dataset_path()`、`reload_dataset()`、`open_dataset_source()` 门面、`log_message` 信号 | 训练数据内核、`services/formats/`、Qt、`views/common` 图表 | 视图装配（可复用） | 新增（P2） | 页面不得 import `services/auto_training/*`，框架特有行为只能经构造参数注入（`path_resolver`）或信号回传（`log_message`）；`config_widgets` 与对话框共享（`data`/`dataset_ratio` 是训练配置的输入）；字号必须用 `qss_font(FONT_*)`（fork.82 起训练目录要求 0 处字面量）；改文案时上下文是 `DatasetPanel`，`.ts` 按源文本恢复旧译文，新增文案仍需补 zh 翻译；对话框只经 `dialog.dataset_panel.*` 访问，不要再加回别名/委托层 |
| RF-DETR 导出注册（T16，2026-12-02） | 训练完成后把 ONNX 注册为自动标注模型：类别取数据页映射（合并/排除已收敛）、写 `rfdetr_seg`/`rfdetr` 配置、调用 `load_custom_model_config()` | [services/auto_training/rfdetr/export_auto_labeling.py](../../anylabeling/services/auto_training/rfdetr/export_auto_labeling.py) | `trained_class_names()`、`create_rfdetr_auto_labeling_config()` | `services/formats/yaml_io`、Qt 无（纯文件/字符串） | `RFDETRDialog` 导出完成回调 | 新增（T16 第三步） | `classes` 必须 0 基（适配器用 `classes[int(label)]`），不要照抄 COCO 配置的 1 基/类别 id 写法；`model_path` 相对配置文件、与 ONNX 同目录；`input_width/height` 不写（ONNX 静态形状优先，动态图才回退）；注册失败必须提示而不是静默；导出配置名必须是单路径段（字母/数字/点/下划线/连字符） |
| 训练预览条（T18 2a，2026-12-04） | 数据页下的可选样本预览：6 个缩略图、点击在标注窗口打开、无图占位；框架只提供图片列表 | [views/training/sample_preview.py](../../anylabeling/views/training/sample_preview.py) | `TrainingPreview`、`set_images()`、`image_activated` 信号 | 无（Qt + 字体令牌） | 所有训练框架（`supports_preview` 开关） | 新增（T18 2a） | 只是展示，不做图像处理；路径必须存在才显示；缩略图尺寸固定 150；点击由壳转给宿主 `load_file()`；新增文案进 `.ts` 并补 zh |
| 训练运行/图片级血缘（T33，fork.121） | 机器级训练台账：运行/模型/导出/数据集/成员 split/内容与标签 SHA-256/快照哈希/状态；按图片、模型、数据集查询；只读查询不创建/升级 DB；`TrainingLineageDialog`（By Image/Recent Runs） | [lineage.py](../../anylabeling/services/training/lineage.py)、[training_lineage_dialog.py](../../anylabeling/views/labeling/widgets/training_lineage_dialog.py)、[app_state.py](../../anylabeling/services/app_state.py) | `start_training_run()`/`finish_training_run()`/`record_exported_model()`、`runs_for_image()`/`runs_for_model()`/`runs_for_dataset()`/`list_runs()`/`images_for_run()`、`TrainingLineageDialog`；Train 菜单/文件表右键入口 | `TrainingWindow` 钩子、`DatasetRepository`/`DatasetDatabase` 只读映射、`inspect_dataset`/`dataset_entries`、Qt | 服务台账 + UI 查询 | 新增（fork.121）；不写数据集库 | GUI 线程同步采集（可能停顿数秒）；run 崩溃可停留 running；无清理/删除；快照=成员+哈希身份、不冻结标注字节；YAML view 路径记录；DB 映射 best-effort；与 T31/T32 解耦 |
| 训练监控（T19，2026-12-04） | 指标契约与聚合（归一化、best/latest/progress、降采样、错误列表）；KPI + loss/mAP 折线图 + 日志过滤/错误置顶面板 | [services/training/runtime/metrics.py](../../anylabeling/services/training/runtime/metrics.py)、[views/training/metrics_panel.py](../../anylabeling/views/training/metrics_panel.py)、[views/common/charts.py](../../anylabeling/views/common/charts.py)（`LineChart`） | `MetricPoint`、`MetricsAggregator`、`normalise_metrics()`、`TrainingMetricsPanel.ingest()/append_log()/set_total_epochs()`、`LineChart.set_series()` | 无（服务层 Qt-free；面板仅 Qt + 字体令牌） | 所有训练框架 | 新增（T19） | 指标线协议为 `{"event":"training_metrics","epoch":N,"metrics":{...}}`，原始列名由 `ALIASES` 归一化；UI 每秒最多刷新一次；日志面板保留 5000 行、错误单独置顶；新增框架只写指标源适配器，不要改面板；`LineChart` 不引入 matplotlib/QtCharts |
| 训练窗口壳（T17，2026-12-04；fork.121 加训练血缘钩子） | 所有训练框架共享的窗口：三 tab、数据页装配、训练环境输入与探测、日志、开始/停止/导出状态机、关窗隐藏后台继续（T22）、设置持久化、导出后注册到自动标注；`training_started/completed/error/stopped` 与导出后写平台训练台账（仅钩子，不改训练契约） | [views/training/training_window.py](../../anylabeling/views/training/training_window.py)、[framework.py](../../anylabeling/views/training/framework.py)、[runtime/settings.py](../../anylabeling/services/training/runtime/settings.py) | `TrainingWindow(controller, settings_path="", parent=None)`、`TrainingFrameworkController`（ABC 共 16 个方法：`prepare_window/build_config_page/collect_args/validate_args/collect_settings/apply_settings/collect_preset/apply_preset/preview_images/default_python/create_environment_manager/create_manager/expected_epochs/start/start_export/register_export`） | `DatasetPanel`、训练设置读写、`views.common` 字体令牌、Qt | 所有训练框架窗口 | 新增（T17 Phase 1） | 壳不得 import 任何具体框架；新框架只加控制器 + 菜单项；设置文件按框架数据根存放（`<trainer>/settings.json`）；`closeEvent` 只保存设置并 `hide()`（`event.ignore()`），非忙时释放数据页只读句柄，**不调用 `stop_training`**（训练后台继续；停止训练由停止按钮或 `prepare_for_application_close()`/应用退出确认处理）；字号必须 `qss_font(FONT_*)`；新增文案要进 4 个 `.ts` 并补 zh |
| RF-DETR 训练页（T16/T17，2026-12-02） | RF-DETR 配置页（任务/档位/分辨率步长/超参/高级 resume）与控制器（绑定 RF-DETR 管理器、导出、0 基 classes 注册） | [views/training/rfdetr_dialog.py](../../anylabeling/views/training/rfdetr_dialog.py) | `RFDETRConfigPage`、`RFDETRController`、`RFDETRDialog`（返回 `TrainingWindow` 的工厂） | 训练壳、RF-DETR 执行层、`rfdetr_seg` 写盘器 | 菜单“训练 → RF-DETR” | 迁移（T17 Phase 1） | 页面不得自己弹窗口/管进程；`dataset_dir` 取 `config_widgets["data"]` 的父目录；设置通过 `collect_settings/apply_settings`；导出注册走控制器，加载由壳统一调用 `load_custom_model_config()` |
| RF-DETR 执行层（T16，2026-12-02；fork.112 Qt 管理器移入 views） | RF-DETR 桌面训练的执行侧：档位表与参数校验、独立 worker（probe/train/export）、运行时绑定（`rfdetr-worker`）；Qt 信号管理器在 `views/training/rfdetr_manager.py` | [services/auto_training/rfdetr/](../../anylabeling/services/auto_training/rfdetr)（`config.py`、`worker.py`、`environment.py`、`trainer.py` 仅命令构造）与 [views/training/rfdetr_manager.py](../../anylabeling/views/training/rfdetr_manager.py) | `VARIANTS`、`default_train_args()`、`validate_train_args()`、`worker.main()`、`build_training_worker_command()`、`RFDETRTrainingManager`（views） | 共享训练运行时、模型工件层、`rfdetr`/`torch`（仅 worker 内） | `RFDETRDialog` | 新增（T16 第一步）；fork.112 复核 | GUI 进程不得 import `rfdetr`/`torch`；worker 是独立脚本，**不得引入相对导入**；分辨率步长按档位（分割 24、SegNano 12、检测 32），非法值必须在启动前拒绝；`worker.py` 的 `main()` 删除 payload（与 Ultralytics 一致）；训练完成后优先回报 `checkpoint_best_total.pth`；导出走 `from_checkpoint` + ONNX；服务层 `trainer.py` 只保留 Qt-free 命令构造 |
| Ultralytics 训练页（T18 2b-2，2026-12-04） | YOLO 配置页：任务类型、基础/模型/训练/高级设置、Pose 配置、设备与 CUDA 选择（环境输入/探测归壳）、配置导入保存、数据集校验、训练参数收集；`Project` 行带文件夹浏览（fork.94） | [views/training/ultralytics_page.py](../../anylabeling/views/training/ultralytics_page.py) | `UltralyticsConfigPage`、`get_current_config()`、`load_config_to_ui()`、`validate_training_dataset()`、`get_training_args()`、`browse_project_dir()` | `DatasetPanel`（经 `self.window`）、`services/auto_training/ultralytics`、Qt | 训练壳 | 新增（T18 2b-2） | 页面不得 import 壳或控制器实现（只用 `self.window`/`self.controller` 鸭子类型）；不得创建 DatasetPanel；`_tr` + `TRANSLATION_CONTEXT="UltralyticsDialog"` 保持译文上下文；不得直接启动/停止进程；路径字段一律带浏览按钮并走 `views/file_dialogs.py`，浏览后必须置 `_auto_project = False` 否则任务类型切换会覆盖用户选择 |
| Ultralytics 训练控制器（T18 2b-2，2026-12-04） | YOLO 执行层与壳的绑定：TrainingManager/ExportManager/重定向器、六个壳信号、环境探测共享、启动/停止/导出/注册、窗口关闭契约 | [views/training/ultralytics_controller.py](../../anylabeling/views/training/ultralytics_controller.py) | `UltralyticsController`、`UltralyticsSignals`、`UltralyticsEnvironmentManager`、`UltralyticsTrainingWindow`、`UltralyticsDialog` 工厂（`ultralytics_dialog.py`，当前 41 行） | 训练壳、`services/auto_training/ultralytics` | 菜单“训练 → Ultralytics” | 新增（T18 2b-2） | 控制器不得构建 UI 控件；`create_manager()` 必须返回带六个信号的 QObject；导出默认 ONNX（多格式选择器待恢复）；关闭统一“停止并关闭”；`register_export` 只写配置，加载由壳负责 |
| 自动训练（Ultralytics 执行层） | 训练配置页、进程启动、stdout 事件回传、模型导出、训练设置持久化；配置页/控制器由公共训练壳装配 | [ultralytics_page.py](../../anylabeling/views/training/ultralytics_page.py)、[ultralytics_controller.py](../../anylabeling/views/training/ultralytics_controller.py)、[ultralytics_dialog.py](../../anylabeling/views/training/ultralytics_dialog.py)（当前 41 行工厂；fork.84 初建时 32 行）、[trainer.py](../../anylabeling/services/auto_training/ultralytics/trainer.py)、[worker.py](../../anylabeling/services/auto_training/ultralytics/worker.py)、[environment.py](../../anylabeling/services/auto_training/ultralytics/environment.py)、[exporter.py](../../anylabeling/services/auto_training/ultralytics/exporter.py)、[export_auto_labeling.py](../../anylabeling/services/auto_training/ultralytics/export_auto_labeling.py)、[config.py](../../anylabeling/services/auto_training/ultralytics/config.py) | `UltralyticsController`、`UltralyticsConfigPage`、`UltralyticsDialog`（返回 `TrainingWindow`）、`TrainingManager`、`ExportManager`、`EnvironmentManager`、`create_auto_labeling_config()` | 训练数据内核、`DatasetPanel`（由 `TrainingWindow` 创建）、训练 worker、Ultralytics、Qt | 核心 | 深入 | payload、stdout 事件协议和隐藏 CLI 命令是跨进程契约，需成套修改；`worker.py` 的 `data` 只能是磁盘 `data.yaml`（库模式先经内核物化）；worker 脚本路径由绑定层的 `WORKER_RELATIVE_PATH`（`anylabeling/services/auto_training/ultralytics/worker.py`）声明，移动该文件必须同步该常量与冻结包路径，且 `worker.py` 被 `python worker.py payload` 直接执行，**不得引入相对导入**（导出动作因此留在该脚本内）；`_io.py` 只剩 `settings.json`（JSON），YAML 读写在 `formats/yaml_io.py`；导出/训练的分界在父进程侧：`exporter.py` 只做导出编排、`export_auto_labeling.py` 只写自动标注配置；当前数据页由 `TrainingWindow` 的 `DatasetPanel` 持有，`UltralyticsDialog` 不再保留别名/委托层，新增数据页行为不要再写回对话框/配置页 |
| 专项工作区 | 点云、PPOCR、VQA、图像/视频分类、聊天 | `views/labeling/{pointcloud,ppocr,vqa,classifier,video_classifier,chatbot}` | `LabelingWidget.open_*()` | 主标注窗口、各自服务与工具 | 可插拔 | 主链路深入、算法选读 | 视频分类依赖可选 QtMultimedia；点云采用延迟导入，不能移除异常和空值分支 |
| 更新服务 | 版本检查、下载和安装协调 | [update_controller.py](../../anylabeling/views/labeling/utils/update_controller.py)、[protocol.py](../../anylabeling/services/updates/protocol.py) | `UpdateController.check()` | 网络、主窗口、本地安装目录 | 支撑 | 主链路分析 | 控制器在窗口创建后附加；关闭流程依赖 `closing/prepare_for_close()` 防止迟到回调 |
| 公共资源与工具 | 日志、主题、Qt 工具、翻译资源 | [core/logging.py](../../anylabeling/core/logging.py)、[core/i18n.py](../../anylabeling/core/i18n.py)、[views/labeling/logger.py](../../anylabeling/views/labeling/logger.py)（shim）、[resources.py](../../anylabeling/resources/resources.py) | 工具函数、Qt 资源、`translate()` | PyQt6 等第三方库 | 支撑 | fork.112 复核 | 日志单例实现在 `core/logging.py`，旧 `views/labeling/logger.py` 仅 re-export；`core.i18n.translate()` 在 `app.py` 安装 QTranslator 后桥接 `QCoreApplication.translate`；`resources` import 被入口用于翻译加载，不能仅因无直接调用而删除 |
| 后端基础层（fork.112） | 后端共享的 Qt-free 基础：日志单例、翻译桥、几何点/距离/矩形、图像读取/转换、XLABEL schema、纯数据 `Shape`、设备选择 | [core/](../../anylabeling/core)（`logging.py`、`i18n.py`、`geometry.py`、`image.py`、`schema.py`、`shapes.py`、`device_manager.py`） | `logger`、`translate()/set_translator()`、`Point`、`to_rgb_array()`/`load_image_array()`、`Shape`、`create_xlabel_template()` | 无（Qt-free、不 import views；仅第三方 numpy/PIL/cv2/yaml） | 服务与视图共用基础 | 新增（fork.112） | 新后端代码不得从此包以外 import PyQt/views；`core.Shape` 与视图 `Shape` 字段对齐但视图版含 paint/make_path，当前没有自动 parity 测试；格式/模型/评估/存储服务均以 `core` 为底层契约；`tests/test_architecture` 会扫描全部 `core/` 与 `services/` |
| 翻译抽取与守卫（fork.49，fork.51 扩展） | 从源码抽取可翻译字符串（含动态写法）、补全 `.ts`、检测上下文不一致；`.qm` 编译 | [scripts/translation_scan.py](../../scripts/translation_scan.py)、[scripts/generate_languages.py](../../scripts/generate_languages.py)、[scripts/compile_languages.py](../../scripts/compile_languages.py)、`anylabeling/resources/translations/*.ts`/`*.qm`、[test_translations.py](../../tests/test_i18n/test_translations.py) | `scan()`、`missing_entries()`、`add_missing()`、`fill_translations()`、`translation_memory()`；`generate_languages.py --no-resources` | `pylupdate6`、`pyside6-lrelease`（仅生成时）、PyQt6（仅测试侧） | 外围工具 | fork.51 扩展 | `pylupdate6` 只抽取类体内、字面量参数的 `*.tr()`；以下写法必须由 `translation_scan.py` 补充抽取，否则重建 `.ts` 时会被 `--no-obsolete` 丢弃：自由函数 `host.tr`（需模块级 `TR_CONTEXT`，本仓库统一 `"LabelingWidget"`）、`self._tr`（取模块级 `TRANSLATION_CONTEXT`/`*_TRANSLATION_CONTEXT`，委托调用跳过）、`_translate("ctx", …)`（pyuic6 生成）、`QT_TRANSLATE_NOOP(ctx, …)`、模块级字符串常量、`for x in 常量元组` 循环；基类文案必须用显式上下文。改文案后跑 `python scripts/generate_languages.py --no-resources`，再**重跑一次确认 `.ts` 0 行变化**（幂等），最后跑守卫测试；不要手改 `.ts` 的 `<source>` |
| 构建、测试与脚本 | 打包、发布及回归测试 | [pyproject.toml](../../pyproject.toml)、[conftest.py](../../tests/conftest.py)、`packaging`、`scripts`、`tests` | 构建命令、pytest 配置 | 全部运行时模块 | 外围 | 抽样 | pytest 一次性文件按进程写入 `temporary/runs`，可复用缓存写入 `temporary/cache/pytest`；发布脚本会同时构建并上传，不是纯本地构建命令 |

## 5. 模块级数据流

### 5.1 启动与配置

CLI/默认 YAML/用户 YAML → `get_config()` → `MainWindow` → `LabelingWidget`；界面设置再经 `SettingsController` 写回用户 YAML。窗口尺寸等另写入 `QSettings`。翻译和模型 YAML 通过包资源读取，因此打包配置属于运行链路的一部分。

fork.89：PyInstaller 下 `__file__` 位于 bundle 根（`<version>/app.py`），`app.py` 改为冻结时用 `sys._MEIPASS / "anylabeling"` 定位 `resources/translations/<lang>.qm`；源码运行仍用 `__file__` 父目录。此前 onedir/onefile 会找不到打包 `.qm`，回退到旧 `resources.py` 嵌入副本，表现为标题栏/数据集中心新增文案英文。

fork.84 起，`MainWindow` 导入链不再在模块顶层加载 OpenAI SDK：`provider.py` 与 `chatbot_dialog.py` 把 `openai.OpenAI` 延迟到真正请求模型/发送消息时导入，`about_dialog.py` 的 markdown 转换也延迟到更新说明分支。同机离屏测量该段导入约 2.40 s → 1.02 s；PyInstaller onefile 的临时目录解压不在这一段内，单文件冷启动仍需 onedir 或 bootloader splash 才能明显改善。

### 5.2 图像标注与持久化

当前图像 → `LabelingWidget.load_file()`（[label_widget.py](../../anylabeling/views/labeling/label_widget.py) 的薄委托）→ [FileSession.load_file()](../../anylabeling/views/labeling/file_session.py) → DB `load_annotation`（`_prepare_database_file`）→ `Shape`、Canvas 和标签列表；不再从 `<image>.json` 工作模式读取。旧 XLABEL JSON 只经导入/输入兼容（`LabelFile.load`/codec）进入 DB。

保存时，[AnnotationEditor.save_labels()](../../anylabeling/views/labeling/annotation_editor.py) 将列表中的 `Shape` 转为字典，经 `OperatorGate.prepare_attribution()` 内容签名后走 `DatasetRepository.save_annotation()`（`annotation_object`/`image_file`/`image_tag`/关系）；**`LabelFile.save()` 已在 fork.119 删除**，生产无 JSON 写盘链路。签名基线保存在 `OperatorGate.baseline`；内容变化且已登录才写归属（DB 列为 `image_file.editor`/`modified_at`；输入兼容层 JSON 键为 `author`/`modified_at`）。fork.118 起旧 JSON `checked` 忽略。

独立 CLI 转换链为：`app convert` → `handle_convert_command()` → `LabelConverter`（旧 JSON/格式输入兼容）→ 本地格式文件，不创建 GUI；不属于内部标注存储。

### 5.2A fork 文件表、统计与模型目录

文件表由 [FileTableWidget](../../anylabeling/views/labeling/file_list/table.py)（`QTableWidget`）展示**六列**：文件/对象/导入时间/推理/划分/审核（`file_list/constants.py` 的 `FILE_COLUMN_COUNT=6`、`FILE_COL_STATE=5`，表头依次为 `Files/Objects/Import Time/Inference/Split/Review`），行/列/排序/缩略图/多选批量动作规则集中在 [FileListController](../../anylabeling/views/labeling/file_list/controller.py)，`LabelingWidget` 只保留 `fn_to_index` 与少量薄委托；右侧对象/类别/图像属性/描述/统计/评估使用 `QTabWidget`，与文件表通过纵向 `QSplitter` 调整比例，布局装配见 [workspace.build_workspace()](../../anylabeling/views/labeling/widgets/workspace.py)。fork.104 起“评估”页签由 [EvaluationPanel](../../anylabeling/views/labeling/widgets/evaluation_panel.py) 提供，评估完成后文件表“推理”列显示选中模型最新完成评估的对象数（`FileListController.apply_inference_counts()`），无结果显示 `—`（JSON 遗留工作模式已于 fork.116 退出）。

fork.33 起，**“对象”列只显示对象数量**：`build_row_cells()` 不再给该列 `setIcon()`，`apply_row_state(row, shape_count)` 只更新文本/排序键；旧 `checked` 状态的空心/实心圆图标、`status_icons`、`create_file_status_icon()` 与三个 `FILE_*_COLOR` 常量已删除。当时 fork.33 仅去掉圆点绘制而保留的 JSON `checked` 契约（行内 checkState/UserRole、快捷键与“检查状态”菜单），**已在 fork.118（T29 Batch 3b）全部移除**（2026-12-29 复核确认代码中已无 `create_file_status_icon`/`Ctrl+Alt+U` 等残留）；DB 不建 `checked`，图级审核改由 T32 `image_file.state`（fork.127 起第 6 列表头显示“审核”），对象级 `review_status` 保留。

对象编辑对话框（[LabelDialog](../../anylabeling/views/labeling/widgets/label_dialog.py)）的窗口标题为 `Object Edit`（中/日/韩：对象编辑/オブジェクト編集/객체 편집）；`label_list.itemClicked` 连接到新增的 `label_clicked()`，即使被点击的类别项已经是 current item（只有一个类别时的常见情况），也会把类别名填入输入框并交回焦点；`currentItemChanged` 继续处理键盘选择。fork.85 起，列表用 [LabelStatusDelegate](../../anylabeling/views/labeling/widgets/label_status_delegate.py) 在名称右侧绘制状态（启用绿/预留黄/未启用红），状态存于 `LABEL_STATUS_ROLE`（`utils/label_status.py`，值取 `Qt.UserRole + 1`）；`reserved`/`disabled` 项摘掉 `ItemIsEnabled`，并由 `AnnotatableProxyModel` 从补全模型过滤；`validate()` 对**新对象**拒绝非启用类别，`pop_up(allow_disabled=True)` 供编辑已有对象时保留原类别。`sort_labels()` 改为移动 item（不再 `clear`+`addItems`），否则状态/禁用标记会丢失。fork.86 起支持按“类别”页行序（1 基）输入数字：`set_category_order()` 由 `label_categories.apply_categories()` 在每次同步时写入；`LabelQLineEdit.textEdited` → `_on_edit_text_edited()` 进入数字模式，把补全模型换成空模型（避免内联补全改写数字）、高亮候选并显示 `N → 名称（回车采用）`/不可分配/无此序号；`Enter`/`Tab` 触发 `_commit_numeric_candidate()` 只把类别名填入输入框，再次确认才提交对象；点击列表项/非数字输入/`pop_up()` 都会退出数字模式。

fork.34 起，“图像属性”页的“标志”复选框区被 **标签库** 取代（[TagLibraryWidget](../../anylabeling/views/labeling/widgets/tag_library.py)，DB 词表由 `repository.tag_counts()` 提供；旧 `TagCatalog` 已删除，fork.117）：列出当前文件夹/数据集中已经出现、且当前图片尚未添加的 `tags`，支持搜索与收起/展开；**双击**标签会走 `LabelingWidget._on_tag_library_tag_clicked()` → `_save_file()`，立即写库并通过归属门禁盖章 `author`/`modified_at`，成功后标签从库中消失（当前图片 chips 同步）；单击只选中、Enter 也添加。fork.35 起，标签库在浏览模式下**保持可点击**，点击由 `_ensure_operator()` 弹出登录提示（不再被 `OperatorGate.apply()` 禁用）；右键标签（或 `Ctrl+单击`）通过 `_search_tag_from_library()` 把 `tags::标签名` 写入 `file_search` 并筛选。fork.36 起来源固定为**数据集全部活跃图片**（DB `tag_counts()`；fork.117 删除 JSON 的 `TagCatalog` 回退），文件表被搜索过滤时词表不变；标签项按文本宽度自适应（96–200px），避免长标签被压成“暗…”。fork.39 起搜索框从 body 移到标题栏（标题/计数/搜索/折叠同一行，减少纵向占用），批量标签对话框直接复用同一 `TagLibraryWidget`，不再用“从标签库添加”下拉。DB 模式用 `DatasetRepository.tag_counts()`（全部活跃图片，不再传 `rel_paths`）；旧 `TagCatalog`/`_tag_library_all_paths` 已随 fork.117 删除。原 `host.flag_widget` 仍保留并隐藏（分类对话框与归属签名继续使用图片级 `flags`），但不再有图片级 flags 复选框 UI。

fork.23 起，**“类别”页就是标签管理器**（[LabelManagerPanel](../../anylabeling/views/labeling/widgets/label_manager.py)）：表格按当前文件列表扫描出的类别列出 `Category`（可编辑）/`Status`（fork.85）/`Delete Categories`（fork.93，原 `Delete Objects`）/`Visible`/`Lock`/`Color`，底部 `From`/`To`/`Go` 是范围改名的写盘边界；原 `LabelModifyDialog` 模态窗口已删除，`工具 → 标签管理器` 与 `Alt+L` 只负责切页。fork.85 起状态/批量操作立即写库（`set_category_status()`/`delete_categories()`），表格改为多选，右键菜单提供批量启用/预留/停用/删除；`Delete Categories` 列仍只删除**范围内**该类别的对象（类别行留在词表里；整类删除走右键“批量删除…”），表头 tooltip 与复选框说明一致（fork.93）。`unique_label_list` 不再显示，仅作为“类别 → 颜色/锁定”的会话登记表保留。浏览模式下整张表只读（`OperatorGate.apply()` 调 `set_editing_enabled()`）。fork.31 起，“类别”页在可见时会随类别变化**自动重建**（`invalidate()` 起 120ms 合并定时器；隐藏时只置脏，切页时 `ensure_built()`），自动刷新保留 `From`/`To` 范围；DB 模式下类别按 `category.sort_index` 排序，底部 `↑`/`↓` 通过 `DatasetRepository.set_category_order()` 写库。fork.23–fork.39 曾过滤 `object_count == 0` 的类别；fork.40 起改为**全部列出**（空类别也显示，便于批量导入和导出顺序）；fork.41 把批量导入按钮从表头覆盖改为**右侧标签栏右上角**，仅在 Classes 页显示；fork.32 修复切页钩子：`RightSidebarTabs._on_right_tab_changed()` 原用 `page is label_manager_widget` 判断，而 tab page 实际是 `labels_panel` 容器，导致“启动停在其他页→导入图片→切到类别页”不重建；现改为同一性 + 祖先链判断，与面板自身的 `_is_visible_page()` 一致。fork.38 起范围行使用 `get_compact_spinbox_style()`/`get_compact_ok_btn_style()`：`From`/`To` 固定 52×22、`Go` 高 22/宽 ≤48、标签 12px，和 24×22 的上下移按钮同高；操作语义不变。

fork.22 起，**图片级元数据只有一处编辑入口**：右侧 `flags` 页标题为“图像属性”，当前可见布局为“Image Tags”小标题 + 图片标签编辑器（`ImageTagsWidget`）+ 标签库（`TagLibraryWidget`，见 [workspace.py](../../anylabeling/views/labeling/widgets/workspace.py) 装配）；`flag_widget` 仅 reparent 到该页并 `hide()` 保留为隐藏数据模型（供归属签名/分类对话框读取 flags），不再显示为可见标志列表；原先画布下方的图片标签条已移除，画布区域不再被它占用。`right_sidebar.ALWAYS_VISIBLE_TABS = ("flags",)` 使该页不可隐藏，`show_image_tags` 动作（`Ctrl+Shift+T`）改为“切到该页并聚焦标签控件”。fork.31 起，文件表**不再有 `标签` 列**，`FileListController.set_row_tags()` 一并删除；图片标签只在“图像属性”页展示，标题栏的“编辑图片标签”按钮也已移除。fork.32 补回**批量设置图片标签**入口：文件表右键 `Set Tags…` → [BatchTagsDialog](../../anylabeling/views/labeling/file_list/tags_dialog.py)（fork.37 起标题为“批量设置图片标签”，三种模式：添加、替换指定标签、删除全部；fork.39 起对话框内直接嵌入 `TagLibraryWidget` 供搜索/双击选择，不再用“从标签库添加”下拉）→ [apply_image_tags()](../../anylabeling/views/labeling/utils/batch_tags.py)，正常路径写数据库 `image_tag` 并盖章 `author`/`modified_at`；未变化的图片跳过，当前打开图片的标签同步刷新。替换模式只处理包含旧标签的图片：移除旧标签、追加新标签，其他标签保留；不含旧标签的图片不写盘。删除全部需二次确认。该入口点击时用 `host._ensure_operator()` 要求登录，未列入 `OPERATOR_REQUIRED_ACTIONS`（它没有常驻 `QAction`）。

搜索链为：搜索文本 → `parse_search_query()` → DB `image_summaries()` 快路径或内存 annotation payload（`SearchQuery.matches`/`matches_query_label_data`）→ 过滤后的文件表；不再扫描/读取 `<image>.json`（fork.117）。`,` 为 AND、`|` 为 OR、`!` 为取反，`split::` 和 `shape::` 与旧条件共用解析链，见 [file_search.py](../../anylabeling/views/labeling/utils/file_search.py)。

统计链为：DB `statistics_rows()` → `build_class_split_table()` → `StatisticsTable.set_entries()`；`collect_entries()` 的 JSON 读取已删除（fork.117），`StatisticsTable.refresh()` 保留签名但不读 sidecar；点击单元格产生 `StatisticsFilter`，再由 `LabelingWidget` 转成搜索文本反筛。类别单元格按“包含该类别的图片数”计数，总计行按文件数计数，两者不能混加，见 [dataset_statistics.py](../../anylabeling/views/labeling/utils/dataset_statistics.py)、[statistics_table.py](../../anylabeling/views/labeling/widgets/statistics_table.py)。fork.32 起**合计行/合计列/右下角单元格也可点击**：类别行×合计列 → `StatisticsFilter(label=...)`；无对象行×合计列 → `objectless=True`；合计行×划分列 → `StatisticsFilter(split=...)`；合计行标签与 `(合计, 合计)` → `StatisticsFilter(all_images=True)`，由 `RightSidebarTabs._on_statistics_filter_requested()` 转为清空搜索。表头点击仍只按划分过滤，`Class`/`Total` 表头不触发。

模型下载链增加了目录解析：`model_directory` 配置优先，否则使用默认目录；旧数据迁移失败时保留旧位置。`ModelManager` 扫描已下载文件时先查配置目录，再兼容默认和旧目录。迁移函数逐项移动、同名跳过并收集错误，见 [model_storage.py](../../anylabeling/services/auto_labeling/model_storage.py)（`model.py` 只保留调用方兼容入口）。

### 5.3 自动标注

`AutoLabelingWidget` 创建 `ModelManager`，并将推理结果信号转给父级 `new_shapes_from_auto_labeling()`，见 [auto_labeling.py:131-160](../../anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.py#L131-L160)。

模型列表来自 [models.yaml](../../anylabeling/configs/models.yaml) 和用户自定义模型配置；`ModelManager`（[views/labeling/model_manager.py](../../anylabeling/views/labeling/model_manager.py)）按 `type` 经 [services/inference/registry.py](../../anylabeling/services/inference/registry.py) 懒加载适配器，并共用 [InferenceSession](../../anylabeling/services/inference/session.py)。加载和推理均可放入 **QThread**，结果通过 Qt 信号返回标注状态，见 `predict_shapes()` 与 `predict_shapes_threading()`。

模型权重通过 HTTPS 下载，远程服务通过 HTTP 请求，均构成网络边界；已存在的 `.onnx/.pth/.pt` 缓存还可经 **multiprocessing.spawn 子进程**校验。

**ONNX 直载与自动标注安全（fork.104）：**“加载自定义模型”选择 `.onnx` 时先走 [onnx_import.py](../../anylabeling/services/auto_labeling/onnx_import.py) 的 `inspect_onnx()`，读取元数据/输入输出形状/类别，推断模型族与任务，再由 [OnnxImportDialog](../../anylabeling/views/labeling/widgets/onnx_import_dialog.py) 让用户确认显示名、类型与类别；缺 `names` 时按输出通道数生成 `class_0…` 占位名，生成的 YAML 写入 `<work>/xanylabeling_data/generated_models/`，YAML 配置仍作为高级入口。`AutoLabelingWidget` 的“保留已有标注”默认开启；[AutoLabelingHandoff](../../anylabeling/views/labeling/auto_labeling_handoff.py) 在结果进入画布前写 `source=auto`/`source_model`，并在保留模式下强制按追加处理（即使适配器硬编码 `replace=True`）；替换模式在单图和批量运行前分别由 `LabelingWidget.confirm_replace_existing_annotations()` 二次确认，批量确认按将受影响的图片数。模型来源形状（`source=auto/evaluation`）在 [Shape.paint()](../../anylabeling/views/labeling/shape.py) 中用虚线，`difficult` 改用点线/点划线以消除语义冲突；`source`/`source_model` 由 [provenance.py](../../anylabeling/services/auto_labeling/provenance.py) 的 `tag_shape_source()`/`tag_auto_shapes()` 统一写入 `other_data`（JSON 与 DB codec 两条序列化路径共用）。评估叠加层由 [Canvas.set_evaluation_shapes()](../../anylabeling/views/labeling/widgets/canvas.py) 独立持有，不进入对象列表和标注保存链路。

**模型库共享与显式互跳（fork.105）：**自动标注、评估共用同一 `ModelManager.model_configs`，评估面板只保留 `is_custom_model=True` 且 `type in TYPE_TASKS` 的自定义模型（检测/分割/分类/姿态兼容子集），内置模型不进入评估列表。`ModelManager.model_configs_changed` 驱动两侧刷新；自定义且兼容的模型项显示“在评估中查看”按钮（`ModelItem.evaluateRequested` → popup `modelEvaluateRequested`），`AutoLabelingWidget.on_evaluate_model_requested()` 调评估面板 `focus_model()` 切页并选中，不加载/不改自动标注当前模型。评估面板的“用于自动标注”按钮走 `use_for_auto_labeling()` → `AutoLabelingWidget.select_model_by_name()`：同步模型下拉选中态、必要时展示自动标注面板，并经既有 `on_model_selected()` 选中/加载同一模型；不运行推理、不切换“保留已有标注”开关。`DatasetRepository.list_categories()` 与模型 `classes` 无交集时弹出确认。评估面板与自动标注均订阅 `ModelManager.model_configs_changed` 刷新列表；评估运行期间收到变更则结束后补刷。评估当前模型与自动标注当前模型是独立会话状态，不合并。

**模型库持久化（fork.110）：**自定义模型登记表保存在应用级 `<work>/.xanylabelingrc` 的 `custom_models`，生成的 YAML 配置在工作目录 `xanylabeling_data/generated_models/`；数据集 `xanylabeling.db` 只保存 `evaluation_run` 的模型 key/name/type/path 等复现指纹，不保存模型库、不做模型外键。`ModelManager.load_model_configs()` 负责读写该列表；`AutoLabelingWidget._sync_host_custom_models()` 在初始化和 `model_configs_changed` 时把磁盘清单同步到 `LabelingWidget._config`，避免关闭/外观保存使用启动时旧快照覆盖 `custom_models`（fork.110 修复）。评估面板未打开数据集时仍调用 `_refresh_models()` 显示自定义模型，但运行/对比/用于自动标注与复制禁用。

**评估叠加层显隐（fork.111）：**`Canvas.show_evaluation_predictions`（默认 `True`）控制只读预测层；`_paint_evaluation_shapes()` 在关闭时直接返回，但保留 `evaluation_shapes`，因此切回显示不需要重查数据库或重新推理。`View → Show Evaluation Predictions`、评估页动作行的 24px 眼睛图标勾选按钮（图标-only，`eye`/`eye-off`，tooltip 说明虚线为预测）和 `Ctrl+Shift+E` 共用 `LabelingWidget.set_evaluation_overlay_visible()`→`CanvasNavigation.set_evaluation_overlay_visible()`；后者同步 `host._config["show_evaluation_predictions"]`、画布属性、QAction 勾选态与面板按钮。`SettingsRuntimeApplier.build_shortcut_action_map()` 映射新快捷键键，改键即时生效。该显隐是展示状态，不改变评估结果、`推理` 列计数、对象列表、撤销/保存/导出或数据库 schema；未实现逐预测/逐类别显隐。

**评估页布局（fork.106）：**`EvaluationPanel` 把全部内容放进 `QScrollArea`（`scroll_content`），垂直滚动条按需显示，水平滚动条仅在内容宽于视口时兜底；因此页签最小高度由滚动区决定，不再被指标区撑开，可让下方 `file_list_widget` 获得更多高度。`Confidence` 标签/spinbox/`Run`/`Cancel` 同一行，`Compare…`/`Use for Auto` 同一行；模型导入按钮为与 `model_combo` 等高的方形图标按钮（`circle-plus`，16px，图标-only）。该布局调整不改评估算法、存储或模型库互跳逻辑。

**转置输出兼容（fork.107）：**`YOLO.postprocess()` 在 NMS 前调用静态方法 `YOLO._normalize_output_layout()`：仅针对使用 NMS v8 的检测/分割类型，按配置类别数（检测 `4+nc`，分割 `4+nc+proto.shape[1]`）判断原始输出是否为通道在后 `[batch, anchors, channels]`；若是则转置为 `[batch, channels, anchors]`。标准通道在前输出、YOLO26 等端到端输出保持不变；proto 输出布局不变。`EvaluationPanel._refresh_models()` 只列自定义模型；评估页标签为 `Custom model`。

**评估指标摘要（fork.108–109）：**`EvaluationPanel` 指标区用带横/竖分隔线的 `QGridLayout` 展示，`TP/FP/FN/TN` 合为一行并用 tooltip 说明 TN 口径；主显 `timing.mean_ms` 单张耗时，值后括号显示模型输入尺寸与原图尺寸（如 `30.0 ms (800×800, 2048×2448)`，tooltip 说明顺序；另保留总耗时/加载行）。`Copy` 用 TSV（含 `指标/值` 表头）复制整表，指标 `QLabel` 设置 `TextSelectableByMouse` 支持单值 Ctrl+C。`EvaluationWorker` 从 QImage 记录每图 `image_width/height`，捕获模型实际输入尺寸并传入 `compute_metrics()`；metrics JSON schema 2 新增 `input_width`、`input_height`、`image_sizes`（去重排序列表）。`EvaluationPanel._format_input_size()`/`_format_source_sizes()` 对旧记录缺字段显示 `—`。数据库 schema 不变。

**SAM 内存与编码串行化（fork.20）：**SAM ViT 编码器的全局注意力需要一次性分配约 1 GiB，单次编码峰值约 5 GB；`segment_anything` 属于 `_ON_NEXT_FILES_CHANGED_MODELS`，后台预加载与交互编码并发时峰值约 10.5 GB。[encoder_lock.py](../../anylabeling/services/auto_labeling/encoder_lock.py) 的 `cpu_encoder_lock(providers)` 在 CPU-only 环境返回进程级共享锁，`sam_onnx.py`/`sam_hq.py`/`grounding_sam.py`/`sam_med2d.py`/`__base__/sam.py` 的 `run_encoder` 已接入，峰值降为单次编码水平；GPU/加速 provider 不加锁以保留预加载并行。新增 SAM 适配器时应沿用该锁，否则并发预加载仍可能 OOM。

**另一个已修复的累积问题：**ORT `InferenceSession.run()` 返回的 numpy 数组是会话 arena 的视图（`owndata=False`）；`image_embedding_cache` 缓存视图会让整个约 4 GB 的 arena 在 session 关闭后仍不释放（表现为每张图 +4 GB、切图不回收）。`sam_onnx.py`/`sam_hq.py` 的 `run_encoder` 现在先复制输出（`np.array(..., copy=True)`）再释放 session；新增会缓存编码输出的适配器时必须复制，不能缓存 ORT 视图。

**fork.40 的 BFC arena 修复：**用户报错 `BFCArena::AllocateRawInternal Failed to allocate memory for requested buffer of size 1073741824`，发生点是 SAM encoder 的 Add 节点；物理内存尚有余量，切换模型后恢复。`sam_onnx.py` 现在为 encoder/decoder 共用 `SessionOptions` 并设置 `enable_cpu_mem_arena=False`、`enable_mem_pattern=False`，让 ORT 按需分配，不再预申请/扩展 1 GiB 竞技场块；encoder 仍按 fork.20 的串行锁与“释放后重建”策略执行。该设置会略增分配开销，但不改变模型结果。

### 5.4 自动训练与导出

标注 UI / 训练菜单 → `UltralyticsDialog`/`RFDETRDialog`（工厂函数）→ `TrainingWindow`（公共壳）→ `UltralyticsController`/`RFDETRController` → `TrainingManager` → 临时 JSON payload → **subprocess.Popen 子进程** → 训练 worker。

父进程用 Python 线程读取子进程 stdout，将带前缀的 JSON 事件转为 UI 回调。导出 ONNX 后可生成自定义模型 YAML并回到自动标注，形成：

```text
导出数据集（data.yaml） → 训练视图（可选映射/划分） → 训练权重 → ONNX → 自动标注自定义模型
```

**训练输入契约（fork.63）：**

- 训练只读**磁盘上的数据集**（YOLO 导出目录的 `data.yaml`，或分类 imagefolder），不再把标注窗口的内存 `image_list` 现场转成数据集；fork.69 起也可选择数据集库作为数据源，训练前由内核物化为标准 YOLO 目录，因此训练进程收到的永远是磁盘 `data.yaml`；`UltralyticsDialog` 因此不再复制父窗口的 `image_list/output_dir/supported_shape`。
- **内核与执行层分离（P1a）**：框架无关的数据集契约/读取/统计/映射/物化在 [services/training/dataset/](../../anylabeling/services/training/dataset)，`services/auto_training/ultralytics/` 只保留训练执行层（配置/worker/启动/导出）。窗口通过 [source.open_dataset_source()](../../anylabeling/services/training/dataset/source.py) 拿快照，不再自己打开 `DatasetDatabase`；库源缺失/打开失败以 `error_kind` 返回，译文仍由对话框决定（内核无翻译）。
- **数据页可复用（P2，T17/T18 后由公共壳装配）**：“数据”页是 [DatasetPanel](../../anylabeling/views/training/dataset_panel.py)，由公共训练壳 [TrainingWindow](../../anylabeling/views/training/training_window.py) 在构建数据 tab 时创建（`self.data_panel = DatasetPanel(self, self.config_widgets)`）；Ultralytics/RF-DETR 只提供配置页与控制器。框架特有行为通过两个接口注入：构造参数 `path_resolver`（Ultralytics 传 `resolve_prepared_dataset`，做 WSL/相对路径归一化）与 `log_message` 信号（类别合并/排除的操作日志，对话框接到训练日志）；面板自身不 import 任何 `services/auto_training/*`。`UltralyticsDialog` 现为返回 `TrainingWindow` 的工厂函数（fork.84 初建时 32 行，T23 增 `session` 参数后当前 41 行），原对话框对面板的别名/委托兼容层已删除；关闭窗口走 `panel.clear_cache()`/`panel.close_source()`。
- [readers/yolo.py](../../anylabeling/services/training/dataset/readers/yolo.py) 提供 `inspect_dataset()`（Qt-free、只读、按 `data.yaml`/`images`/`labels`/`xanylabeling.db` 的 mtime 缓存）与 `dataset_entries()`；`DatasetSnapshot` 给出 split/类别/对象/缺失标注计数，`CategoryRow` 还带 `split_images/split_objects`（fork.68），驱动“数据”页的概览/类别分布/标签分布/类别映射。P1b 起布局事实（`names` 排序、split 目录、`images`→`labels`、`data.yaml` 定位）来自 [services/formats/yolo.py](../../anylabeling/services/formats/yolo.py)，上传与数据库导入共用同一份实现。
- [breakdown.py](../../anylabeling/services/training/dataset/breakdown.py)（fork.68/fork.70，P1a 移动）作为“网格 + 指标”引擎，把快照或库行统一成 `BreakdownRow` 并构建交叉矩阵（对象数/图片数/占该划分/占该类别 + 偏差提示），Qt-free、无翻译；数据集中心与训练数据页共用。
- [view.py](../../anylabeling/services/training/dataset/view.py)（P1a 移动）的 `build_training_view()` 决定是否需要派生视图：类别恒等且数据集已有 `train/val` 时**零拷贝**直接返回源 `data.yaml`；否则在 `<训练数据目录>/views/<task>/<数据集>_<时间戳>/` 下硬链接/软链接图片（失败才复制）、重写标签首列、写新 `data.yaml` 与 `class_map.yaml`。源数据集只读，标注与类别页不受影响。
- 类别映射/合并是**训练期视图**：多对一合并、排除类别、重命名训练类别都在派生视图里生效，不写数据库、不产生映射版本快照（设计书 §6.1 的落库映射表属后续任务）。界面入口在“数据 → 类别”页：工具条 `合并所选… / 排除所选 / 恢复默认映射` + 表格多选，也可直接双击“训练类别”单元格、勾选“参与训练”；类别表关闭末列拉伸，前 5 列自适应、“训练类别/参与训练”固定不小于 150/96 px（fork.64）。
- `dataset_ratio` 只在数据集缺少可用 `train/val` 时参与“按比例划分训练视图”；已有划分时控件禁用并显示现有数量，不静默重划（fork.63 前的 `create_yolo_dataset()` 工作区快照路径已在 2026-12-02 删除，T4 训练包导出应从数据库直接写目标框架数据集，不要复活旧链路）。
- “配置”页的 `Classes:` 索引输入框与 `Skip Empty Files`/`Only Checked Files` 随快照路径一并移除；类别裁剪改由映射表的“参与训练”勾选完成。
- **数据源默认与选库（fork.71；T18 后归 `DatasetPanel`）**：`TrainingWindow._build_ui()` 创建数据页时调用 `DatasetPanel.restore_data_source()`，把数据源恢复为上次选择、默认 `database`；`DatasetPanel._database_available()` 依次检查保存路径、数据集中心条目、父窗口 `dataset_root`，全都没有库时回退 `yaml` 并置 `_default_source_fallback`（空状态里给出原因）。库模式的下拉 `dataset_picker_combo` 由 `dataset_center_entries()`（`RegistryStore().list()`，过滤已删除）填充，缺失态加“（缺失）”后缀，末项 `__browse__` 触发文件对话框；路径输入框仍是唯一事实，`refresh_dataset_picker()` 在切换数据源、载入库、刷新时重建列表。
- **类别 × 标签对账（fork.71）**：`DatasetRepository.tag_coverage()` 返回每标签的`image_count` 与 `labeled_images`（`COUNT(DISTINCT)` 有对象的图片），差值为无对象背景图；`class_tag_grid(background=..., tag_order=...)` 追加 `(无对象图)` 行，footer 为去重后的标签图片总数，`tag_order` 保证“只有背景图”的标签也有一列。
- **矩阵引擎与口径（fork.70）**：`services/training/dataset/breakdown.py` 收敛为“网格 + 指标”引擎，`class_split_grid()` / `tag_split_grid()` / `class_tag_grid()` 都返回 `Grid(headers, rows, footer)`；指标为 `objects/images/share_col/share_row`，占比一律以**图片数**为分母；`合计`行取该划分的真实总量（对象模式=对象总数，图片/占比模式=图片总数，占比模式下显绝对计数）。`objectless_row()` 把无对象图片（含标签文件缺失）单列为 `(无对象图)`，文案复用标注侧的 `OBJECTLESS_ROW_LABEL`，与右侧栏统计一致。标签相关网格是共现口径（行/列重叠）：`tag_split_grid()` 没有 footer，`class_tag_grid()` 的行尾是类别图片数、列尾是标签图片数、交叉处留空；标签列默认前 30 个（`TAG_COLUMN_LIMIT`），超限提示“另有 N 个未显示”，`category_tag_counts()` 的排序按标签总图片数。对话框只负责标题/译文/下拉，不要在对话框里重算百分比。
- **单一数据源与库模式物化（fork.69）**：“数据”页的“数据源”只允许一个来源：`DatasetPanel.current_data_source()` 返回 `yaml` 或 `database`，`UltralyticsConfigPage.get_current_config()` 把 `data_source` 写入 `config["basic"]`。库模式用 `DatasetDatabase.open_for_reading()`（只读）打开 `xanylabeling.db`，统计全取库（`db_dataset.snapshot_from_repository()` 把库聚合成与 YAML 同形的 `DatasetSnapshot`）；训练前 `build_database_training_view()` 把库物化成标准 YOLO 目录（`views/<task>/db_<hash>/` + `data.yaml` + `class_map.yaml` + `source.json`），复用 `build_training_view()` 的链接/映射逻辑，标签行由 `db_dataset.render_yolo_lines()` 从 `annotation_object` 渲染（bbox/seg/obb 与 `LabelConverter.custom_to_yolo` 同规则）。指纹 = dataset/image_file/annotation_object/category 的最大 `updated_at`，未变化复用、变化重建；缺图直接中止。分类任务不支持库模式。**训练进程收到的永远是标准 `data.yaml`**，契约不变。
- **划分 × 类别/标签矩阵（fork.68/fork.69）**：“数据”页当前为 5 个 tab（`概览 / 类别分布 / 标签分布 / 类别×标签 / 类别映射`）。只给边际合计（每类总数、每划分总数）不足以发现切分偏置——边际相同的两组数据联合分布可以完全不同，故新增两个交叉表：
  - 类别 × 划分：`breakdown.class_split_grid()` 用 `DatasetSnapshot.categories[*].split_images/split_objects`（`inspect_dataset()` 新增按 split 累计，YAML 导出集与训练输入一致），四档指标 `对象数 / 图片数 / 占该划分 / 占该类别`（`breakdown.py` 的 `METRICS = ("objects","images","share_col","share_row")`），末列 `提示` 标出 `Val = 0`/`Test = 0`（该划分无样本）与 `训练占比 ≥90%`。
  - 标签 × 划分：**只来自数据集库**（`DatasetRepository.tag_split_counts()` → `rows_from_tag_split()`），因为 YOLO 导出不写图片 tag；界面必须保留“标签属于标注窗口当前打开的数据集、不属于训练文件”的来源提示，不能用它冒充训练输入。
  - 相关的 SQL 聚合：`category_split_counts()` 复用既有视图 `v_category_split_stats`（fork.68 之前该视图无任何调用者）；`tag_split_counts()` 按 `image_tag ⋈ image_file.split` 聚合，均排除软删除。
  - 参数与阈值集中在 `services/training/dataset/breakdown.py`（Qt-free、无翻译）：`SPLITS`、`METRICS`、`TRAIN_HEAVY_THRESHOLD`；对话框只负责标题、译文与指标切换，不要在对话框里重算百分比。

### 5.5 专项工作区与更新

- 点云：BIN/PLY/PCD → `FrameLoader(QThread)` → `Frame/AnnotationDocument` → `.label`、`.cuboids.json` 或数据集压缩包；
- PPOCR：图像/PDF → `PPOCRPipelineWorker` → 官方异步 API或自建远程服务 → JSON、预览页和块裁剪图；
- VQA/Chatbot/图像分类（fork.118）：VQA `vqaData`/Chatbot `chat_history` 写主窗口 `other_data` 后进 DB `extra`，批量/跨图/导出/导入经 `vqa_store`/`chat_store` 直接读写 repository；分类 flags 进 `flags_json`、对象属性进 `annotation_object`；均不再读写 sidecar。
- 视频分类：视频 → `SidecarData` → 同名 sidecar JSON；导出经 ffmpeg 子进程；
- 更新：检查和下载使用 Python 线程及 HTTPS，安装 helper 是独立进程。

### 5.6 操作员身份与标注归属（fork.4）

```text
注册/登录 → OperatorStore(SQLite) → OperatorSession → OperatorGate 门禁
                                              ↓
标注内容/tags 变化 → content_signature 比对 → stamp_attribution → save_annotation → SQLite（editor/modified_at）
```

- 账号库位于机器级应用状态库 **`platform.db`**（`session.py` 的 `default_database_path()`：Windows `%APPDATA%\X-AnyLabeling\platform\platform.db`，Linux/macOS 对应 XDG/Application Support 下的 `X-AnyLabeling/platform/platform.db`），与 `--work-dir` 无关；`operators/operators.db` 与 `<work_dir>/xanylabeling_data/operators/operators.db` 均只作为历史迁移来源。该文件内 `operator` 表只存账号，但同库还存有数据集注册表/事件、收件箱台账与训练血缘（共 7 表，`APP_SCHEMA_VERSION="4"`），不存项目标注内容；口令用标准库 PBKDF2-HMAC-SHA256 加每用户 salt。首个注册账号成为管理员，账号只禁用不删除，`none` 为保留名（大小写不敏感禁止注册）。
- 会话为进程级单例，只存在于内存，关闭软件即失效；`get_operator_service()` 是唯一访问点，`reset_operator_service()` 供测试替换。
- 未登录为“浏览模式”：`OPERATOR_REQUIRED_ACTIONS` 中的动作、图片 tags 控件和批量自动标注入口被禁用；浏览、训练、评估、导出、切换 split、导入外部标注不受影响。T8 后这些策略由 [OperatorGate](../../anylabeling/views/labeling/operator/gate.py) 统一执行，`LabelingWidget._apply_operator_gate()` 等只是薄委托。
- 写入保护与盖章：`save_labels()`/`save_attributes()` 先用 `content_signature()` 比对内容签名，只有标注内容、flags、tags、description 或 relations 变化才写 `author`/`modified_at`；切换 `split` 不更新归属（JSON-only `checked` 已在 fork.118 移除，归属规则保留对 split 等的约束）。内容确实变化但无操作员时可拒绝写盘，不会伪造作者；签名基线与 `suppress` 标志是 `OperatorGate.baseline`/`OperatorGate.suppress`。
- 旧文件与导入数据统一按 `author="none"` 读取（[label_file.py](../../anylabeling/views/labeling/label_file.py) 的 `ensure_attribution`），不反推文件修改时间；自动标注批量写盘（[batch.py](../../anylabeling/views/labeling/utils/batch.py)）按发起批量运行的操作员盖章；该批量写盘与属性面板保存在 DB 模式已改为写穿 SQLite（fork.113 T29 Batch 1）；JSON 分支已在 fork.118 移除。
- 界面表现：`MainWindow` 把 `OperatorBar` 放在菜单栏右上角 corner widget、把 `AttributionLabel` 放在状态栏永久控件，二者都不占画布高度；独立嵌入且无菜单栏时回退到画布上方。未登录时工具置灰，这是刻意的可见状态，不是缺陷。
- 契约同步：`docs/开始.md` §10、[讨论稿 §12A](数据库设计-讨论稿.md)、[设计书 §3.4](工业机器视觉数据平台-设计书.md) 记录同一契约；账号库为应用级、项目库为数据级，不共享存储、不做外键。项目数据库的操作者列 `image_file.editor`/`modified_at` 已落地（schema 固列，导入/写库契约见 §5.28；T6 已于 fork.132 核对关闭）。
- 已知边界：点云、PPOCR、VQA、图像分类、视频分类等专项工作区不在本批门禁和归属范围内；自动标注面板按钮本身未置灰，依赖写入保护兜底；归属只记最后修改人，不保留历史（历史/单一权威仍留给 T3 的数据库与 revision 审计）。

### 5.7 窗口 chrome 与启动形态（fork.7）

```text
启动 → _resolve_frameless(config / XANYLABELING_NATIVE_FRAME)
      ├─ true  → setMenuWidget(TitleBar(菜单栏 + 宿主按钮 + 窗口控制))
      └─ false → setMenuBar(QMenuBar) + 原生标题栏
菜单构建 → LabelingWidget.menu() → MainWindow.menuBar() → FrameMenuBar
```

- `MainWindow` 继承 [FramelessWindow](../../anylabeling/widgets/frameless/window.py)，启动时按 `frameless` 配置（默认 `true`）或环境变量 `XANYLABELING_NATIVE_FRAME` 决定形态；**运行中不切换**，切换需重启。
- 无边框模式用 `setMenuWidget()` 把自绘标题栏放在菜单栏区域，标题栏内嵌真实 `QMenuBar`；因此 `LabelingWidget.menu()`、子菜单、`Alt` 激活与快捷键都不用重写。工具条、状态栏、dock 仍由 `QMainWindow` 管理。
- 菜单显隐：`FrameMenuBar` 通过 `QAction.setVisible(False)` 隐藏顶层菜单入口，`menu_visibility_changed` 由 `MainWindow` 持久化到 `frameless/menu_visibility`；隐藏后快捷键仍有效。菜单溢出交给 Qt 内建的 menubar extension 按钮，不自绘折叠逻辑。
- 全屏（fork.31 更新）：`F11` 动作加入“视图”菜单，同时 `MainWindow._install_fullscreen_button()` 用同一个可勾选 `QAction` 在标题栏放**一个**全屏/退出全屏按钮（图标与文案随 `fullscreen_changed` 切换）；标题栏右键菜单不再提供全屏项。首版全屏保留标题栏，退出恢复进入前的最大化/普通状态。
- 标题栏宿主按钮（fork.31 更新）：菜单栏右侧只保留操作员芯片、侧栏开关、全屏切换与窗口控制；图片标签按钮已移除，图片标签入口回到 `视图 → 图片标签` / `Ctrl+Shift+T`。原生模式没有自绘标题栏，侧栏开关与全屏按钮回退到工具条。
- 窗口状态：`window/size`、`window/position` 恢复时用 `window_state.clamp_geometry()` 做多屏可见性校正；新增 `window/maximized` 持久化。
- 窗口按钮（fork.93）：`WindowButton`（最小化/最大化/还原/关闭）由 `FramelessTheme.stylesheet()` 的 `QToolButton#FramelessWindowButton|#FramelessCloseButton` 规则提供背景、`:hover`/`:pressed` 颜色与圆角，`paintEvent()` 只负责画矢量字形；**必须先 `super().paintEvent(event)`**，否则 QSS 背景不绘制、按钮悬停无反馈。关闭键悬停用 `#FF453A`、按下 `#d70015`，其余用 `surface_hover`/`surface_pressed`；回归用例 `test_window_buttons_paint_the_hover_and_pressed_background`（取 `grab()` 像素比较）。
- 标题栏数据集 chip（fork.56，fork.93 菜单改为最近条目）：`DatasetChip` 的菜单“Recent datasets”由 `recent_entries()` 排序——`last_opened_at` 由 `RegistryStore.touch()`（`FileSession._register_dataset()` 每次打开/切换数据集时调用）写入，最近打开在前，从未打开按名称垫底；列表上限 `MAX_RECENT_DATASETS`=12，超出追加“%d more in Dataset Center…”跳到中心；“Dataset Center…”与“Close dataset”始终在菜单中。
- 主题：`MainWindow.apply_theme(get_theme())` 生成标题栏/菜单栏 QSS，浅色模式不再依赖系统调色板；窗口激活/失活由 `FramelessWindow.event()` 切换标题颜色。
- 排版令牌与训练界面迁移（fork.81/fork.82）：`utils/style.py` 提供 `FONT_CAPTION…FONT_DISPLAY` 与 `qss_font(size, weight)`/`scaled_px`，所有内联 QSS 字号应走令牌。fork.82 把训练目录 15 处字面量（`DatasetPanel` 5、`ultralytics_widgets/style.py` 5、`custom_widgets.py` 4、`custom_dialogs.py` 1）迁移完成，训练目录现为 0 处；`test_font_tokens.py` 的棘轮基线 136 只降不升，并有训练目录专项断言。
- 界面缩放字体同步（fork.80/fork.81）：`FramelessWindow.apply_ui_scale(scale)` 把标题栏、菜单栏、状态栏的字体重置为当前 `QApplication.font()`（Qt 6 不会把运行时 `setFont` 推给已存在控件），标题栏 QSS 不再写死 `font-size: 12px`。fork.81 起 chrome **整体**缩放：`FramelessTheme.scaled()` 缩放标题栏高度/窗口按钮宽度/图标，`stylesheet(scale)` 缩放菜单项内边距，`_apply_chrome_theme()` 为唯一入口——只放大字体而高度固定 30 px 会把菜单栏压成零高矩形、菜单整条空白。宿主 `LabelingWidget._update_ui_density()` 在缩放变化后调用，并同步算子芯片、归属标签、浏览模式浮层；顶层窗口只要实现 `apply_ui_scale(scale)` 就会被调用（设置对话框用它重算令牌字号）；`SettingsRuntimeApplier` 改字体族时也走同一入口。
- 状态栏：`DocumentStatusBar` 左侧常驻 `[x,y|绝对路径]`；临时消息写入独立标签，应用层过滤器拦截 `QStatusTipEvent`，因此状态提示不会隐藏文档信息。
- Windows 原生能力（fork.21 更新）：`nativeEvent()` 只处理 `WM_NCCALCSIZE`（收回客户区）与 `WM_NCHITTEST`（缩放/命中）；其他平台用 `QWindow.startSystemResize()` 兜底。
  - `WM_NCHITTEST`：`lParam` 是物理屏幕坐标，先用 `ScreenToClient()` 转成本窗口客户区物理坐标，再与 `GetClientRect()` 的物理尺寸、`round(resize_margin * dpr)` 比较后返回 `HT*`；**不得**把全局物理坐标除以 `devicePixelRatio`——混合 DPI 副屏的逻辑原点不等于物理原点除以缩放，会把窗口中心误判成边框（fork.20 及以前的实现正是如此，fork.21 修复）。
  - **不再覆写 `WM_GETMINMAXINFO`**：实测 Qt/Windows 对 `WS_THICKFRAME` + `WM_NCCALCSIZE=0` 的无边框窗口已能最大化到工作区（主屏 1920×1032、200% 副屏 1536×912）；自写 `ptMaxSize`/`ptMaxPosition` 会让 200% 副屏上的窗口最大化到主屏，并污染还原 geometry。回归用例 `test_getminmaxinfo_is_not_overridden` 守门。

### 5.8 工具栏、导入入口与状态提示（fork.13，fork.17 更新）

```text
工具栏：ToolBar(QToolBar) → ToolBarScrollArea(QScrollArea) → QDockWidget(ToolsDock) → 左/顶停靠
       左侧：Vertical + 垂直滚动条按需；顶部：Horizontal + 水平滚动条按需
导入：文件列表右键 / 搜索框“+” → 新建空数据集（fork.101）/ 导入图片/文件夹到当前数据集（fork.100 复制/登记）/ 打开新文件夹（切换数据集）（保留旧切换行为）；无图片目录打开时创建空数据集（fork.101）
状态：画布 mouse_position_changed → [x,y|路径]；形状尺寸/长度提示不再带坐标
```

- 工具栏默认停靠左侧；`window/toolbar_area_scheme` 做一次性迁移，之后用户选择优先。
- `MainWindow._install_toolbar()` 创建无标题栏、不可浮动/关闭的 `ToolsDock`，把 `ToolsToolBar` 放进 `ToolBarScrollArea`；`_apply_toolbar_area()` 负责切换 `Vertical/Horizontal` 方向与滚动条策略，`dock_toolbar()` 只切换停靠区，不再把工具栏直接 `addToolBar()`。
- `ToolBarScrollArea.sizeHint()/minimumSizeHint()` 按工具栏自然宽度（左侧）或高度（顶部）加滚动条宽度申请停靠尺寸，避免顶部按整条工具栏超宽尺寸布局；`wheelEvent()` 把滚轮转给当前方向滚动条。
- 按钮短标签由 `LabelingWidget._short_tool_label()` 生成并写入 `QAction.iconText`；`ToolBar` QSS 使用 `min-width/min-height` 让按钮随文字自适应；按钮再按内容 `setFixedSize`，不再依赖 QToolBar extension 折叠。
- 工具栏不插入 `None` 分隔符：`populate_mode_actions()` 只添加真实动作，避免竖向工具栏把分隔符渲染成深色空块。
- `refresh_toolbar_geometry()` 在 `populate_mode_actions()`、`apply_toolbar_preferences()` 与方向切换后调用 `adjustSize()` 并刷新滚动区尺寸。
- 设置窗口新增“工具栏”页（`SETTINGS_PRIMARY_ORDER` 中的 `Toolbar`）：显示/隐藏标签、全选、逐项显隐；写入 `toolbar/show_labels`、`toolbar/hidden_actions`，`populate_mode_actions()` 按索引过滤。fork.84 起该页所有 `QCheckBox` 应用 `SettingsDialog._checkbox_style()`（主色选中态 + 白勾、`left_text` 边框），同时替换 `_build_bool_editor()` 原来的浅色白底勾选样式，修复浅/深色主题下对比度不足。
- 导入入口（fork.100/fork.101）复用 `import_images_dialog()` / `import_folder_to_dataset_dialog()`（Qt-free `services/dataset/image_import.py`，复制或原地登记图片）、`new_empty_dataset_dialog()`（`services/dataset/creation.py`，空数据集）与 `open_folder_dialog()`（打开/切换数据集）；右键菜单允许空列表使用，无数据集时导入两项禁用，新建空数据集始终可用。右键菜单按“新建/导入/打开 → 复制/缩略图 → 划分/设置标签 → 移动到文件夹/移动到回收站/打开回收站”分组，相关文案不带省略号。
- 状态栏消息标签位于文档标签之前，临时提示不会把文档信息推到右侧或隐藏。

### 5.9 浏览模式与登录守卫（fork.18）

```text
登录态：OperatorSession.is_logged_in
        ├─ True  标注模式：tools 可用、画布可编辑、chip 显示操作员名
        └─ False 浏览模式：13 个模式工具可点（点击弹登录，`OPERATOR_MODE_ACTIONS` 共 13 项）
                          19 个内容修改动作禁用（`OPERATOR_REQUIRED_ACTIONS` 共 19 项，含 T32 新增的 4 个 `triage_*` 动作）
                          Canvas.set_read_only(True)：可缩放/平移/选中，不可改
                          画布左上角 browse_mode_badge + 标题栏琥珀色 chip
写保护：保存时 _prepare_attribution() → _ensure_operator() 仍会要求登录
```

- 动作集合拆分：`OPERATOR_MODE_ACTIONS`（`create_*`、`edit_mode`、`edit_brush_mode`）在浏览模式下保持可用，点击后由入口守卫弹出登录；`OPERATOR_REQUIRED_ACTIONS`（编辑标签、删除、复制/粘贴、撤销、关系、分组、管理器、批量运行及 4 个 `triage_*` 审核动作，模块级元组实测 **19** 项；`OPERATOR_MODE_ACTIONS` 实测 **13** 项）在浏览模式下禁用。
- 入口守卫：`LabelingWidget._ensure_operator_for_edit()` 被 `toggle_draw_mode()`（创建类唯一入口，含数字快捷键、画笔、魔棒与自动标注交接）、`toggle_brush_mode()`、`_enter_edit_mode_from_toolbar()` 调用；取消登录时回退状态并在状态栏提示，不再静默失败。
- 画布只读：`Canvas.set_read_only()` 置位后在 `bounded_move_shapes()`、`bounded_move_vertex()`、`move_cuboid_face_by()`、`_update_rotation_handle_drag()`、`add_point_to_edge()` 与 `mouseDoubleClickEvent()` 早退；缩放、平移、选中不受影响。
- 状态提示：`OperatorBar` 未登录用 `warning_text` 色加粗显示；`LabelingWidget.browse_mode_badge`（视口左上角浮层，点击登录）在登录后隐藏，位置由 `_position_browse_mode_badge()` 跟随视口尺寸。
- 主题禁用态：`DARK/LIGHT` 的 `text_disabled`（`#6e6e73` / `#a1a1a6`）用于 palette Disabled 组、`QMenu::item:disabled` 与 `QToolButton:disabled`；`warning_text`（`#FF9F0A` / `#8A5300`）用于浏览模式 chip 与画布浮层文字（浅色下琥珀色对比度不足，故分主题取值）；`utils.qt.with_disabled_variant()` 为图标生成 32% 不透明度的 Disabled 位图，`new_action()` 统一套用。
- 画布右键菜单：`actions.canvas_menu`（15 个元组项 = 13 个动作 + 2 个 `None` 分隔位，`builder.py` 中定义）取代原 29 项 `actions.menu`；`populate_mode_actions()` 把它装入画布右键菜单并前插“按标签/按 Group ID 筛选”2 个子菜单（附 1 条分隔线），顶层共 **15 个可点入口**（13 动作 + 2 子菜单）；旧“检查状态”入口已随 fork.118 `checked` 清理移除；工具模式项只保留在工具栏与“编辑”菜单。

### 5.10 自动标注占位对象与工具栏固定按钮（fork.19）

```text
自动标注结果（追加模式）
  → 清理旧 AUTOLABEL_OBJECT 占位：对象列表行 + canvas.shapes 同时删除
  → load_shapes(新结果, replace=False)
完成对象：finish_auto_labeling_object()
  → _auto_labeling_list_item(shape)：缺行时按需补建，补不出则跳过
```

- 根因：旧实现只删占位对象的列表行、不删画布形状，第二次结果后留下“有形状无行”的孤儿，`finish_auto_labeling_object()` 对 `None` 调用 `setText` 崩溃（fork.19 修复）。
- `_auto_labeling_list_item(shape)` 是“完成对象”两个循环的唯一取行入口：先查 `find_item_by_shape()`，缺失时 `add_label(..., update_last_label=False, refresh_filters=False)` 补建；仍取不到则跳过，保证历史孤儿与中断会话不会再次崩溃。
- `clear_auto_labeling_marks()` 改为判空后删行（`remove_item(None)` 抛的是 `TypeError`，原 `except ValueError` 捕获不到）。
- 工具栏固定按钮：`_utility_toolbar_entries` 保存 `(key, title, action)`；`toolbar_entries()` 追加 `settings`/`shortcuts`；`populate_mode_actions()` 先按 `id()` 跳过 `actions.tool` 里的这两个 `QWidgetAction`，再按 key 决定是否插入，隐藏状态沿用 `toolbar/hidden_actions`。
- 维护提示：`Canvas.end_move(copy=True)` 仍直接向 `canvas.shapes` 追加形状、由调用方负责补建对象行；新增直接改 `canvas.shapes` 的路径时必须同步对象列表，否则会重现 fork.19 的孤儿问题。
- T8 起以上合并/清理/补行逻辑集中在 [AutoLabelingHandoff](../../anylabeling/views/labeling/auto_labeling_handoff.py)（`new_shapes_from_auto_labeling`/`clear_auto_labeling_marks`/`finish_auto_labeling_object`/`_auto_labeling_list_item`），`LabelingWidget` 的同名方法只是委托，排查时先看该模块。

### 5.11 label_widget.py 拆分（T8，两阶段，fork.19 内不升版）

```text
label_widget.py（9507 → 1805 [fork.31] → 2177 [fork.111] → 2184 [fork.112] → 2135 [fork.118] → **2275 行 [fork.139/T37 当前]**；当前 `LabelingWidget` 类 **2168 行**、**334** 方法）
├─ 窗口外壳/事件/缩略图/UI 密度 + 薄封装                        2275 行文件 / 2168 行类（334 方法；T34 起基类 QWidget；T37 固定 file_session）
├─ host_protocols.py          T37 核心控制器 host Protocol（6 个 Protocol 类） 238 行（纯 typing）
├─ actions/builder.py        build_actions(host)：全部 QAction   1835 行
├─ file_session.py           FileSession：打开/导航/保存/删除/导入  3979 行（FileSession 类 3879 行、112 方法）
├─ widgets/workspace.py      窗口装配（画布/布局/会话恢复）        887 行
├─ widgets/label_manager.py   LabelManagerPanel：“类别”页标签管理器 1201 行（DB-only，fork.117）
├─ file_list/{table,controller,constants,tags_dialog}.py       合计 2375 行（controller 1893 行、6 列含审核列 + Training History）
├─ utils/batch_tags.py       批量图片标签（DB-only、归属盖章）       170 行
├─ widgets/tag_library.py    标签库视图（搜索/折叠/点击）            323 行
（`utils/tag_library.py`/`TagCatalog` 已删除，fork.117）
├─ utils/batch.py            自动标注批处理（DB-only）              1233 行
├─ utils/crop.py             批量裁剪（DB 读 shapes）              520 行（fork.118）
├─ classifier/utils.py       分类 flags/属性 DB helper              678 行
├─ widgets/classifier_dialog.py / vqa_dialog.py / chatbot_dialog.py  2203 / 2009 / 2681 行（fork.118 DB 化）
├─ vqa/vqa_store.py / chatbot/chat_store.py   VQA/Chatbot DB helper（fork.118 新增）
├─ widgets/overview_dialog.py / shape_converter_dialog.py / shape_dialog.py  568 / 347 / 620 行（fork.118 DB）
├─ utils/dataset_tools.py / utils/shape.py   核心 Tools DB helper / 形状转换  167 / 612 行
├─ widgets/label_dialog.py   对象编辑/GroupID（DB）               1804 行
├─ special_workspaces.py     工具入口（无库提示；T16/T23 扩展）     490 行
├─ utils/file_meta.py        FileMeta/SPLIT/import-time 纯 helper      91 行（fork.119 删 `read_file_meta`）
├─ utils/export.py           GUI 导出壳 + ExportThread（循环/控制器在 services/export）  1305 行（T25/fork.132 后）
├─ services/formats/label_converter.py  格式转换（data/annotations 可选） 2894 行
├─ utils/visualization.py    可视化导出（当前图画布/其它图 DB）        938 行（fork.119）
├─ utils/upload.py           上传处理器（T10 全格式 DB）             1176 行（fork.122）
├─ widgets/upload_dialogs.py 上传对话框（preserve 选项）             260 行（fork.122）
├─ services/training/lineage.py  训练运行/图片血缘台账与查询（Qt-free） 1480 行（fork.121）
├─ widgets/training_lineage_dialog.py  训练血缘查询对话框            937 行（fork.121）
├─ services/app_state.py     机器级 platform.db（v4：+training_run/image）252 行（fork.121）
├─ label_file.py             旧 XLABEL 只读加载/图片读取               153 行（fork.119 删 `save`）
├─ services/dataset/triage.py 图级状态机/审计/30 天提醒（Qt-free）    1044 行（T38 轻量只读上下文解环；fork.128 曾 1021 行）
├─ services/dataset/format_import.py  9 格式上传 DB 导入（Qt-free）  1097 行
├─ widgets/triage_reminder_dialog.py  30 天提醒对话框                  304 行（fork.120）
├─ object_editor.py          ObjectEditor：选择/改名/锁定/显隐      597 行
├─ widgets/attributes_panel.py AttributesPanel：属性控件与保存      548 行（DB-only）
├─ annotation_editor.py      AnnotationEditor：新建/加载/保存/颜色   516 行（DB-only）
├─ canvas_navigation.py      CanvasNavigation：缩放/导航器         438 行
├─ auto_labeling_handoff.py  AutoLabelingHandoff                 453 行
├─ shape_commands.py         ShapeCommands：剪贴板/分组/显隐        448 行
├─ status.py / appearance.py 状态栏/标题/脏标记；主题/语言/提示     204 + 273 行
├─ actions/toolbar.py        ToolbarPolicy                       262 行
├─ operator/gate.py          OperatorGate                        257 行
├─ label_filters.py / draw_modes.py / special_workspaces.py /
│  label_loop.py / relations.py / right_sidebar.py / actions/menus.py
│  + constants.py / utils/label_text.py / widgets/splitters.py   250/262/490/191/166/216/251/15/23/43 行
└─ 三个包 `__init__.py`（actions/file_list/operator）            包入口
```

| 拆分项（类 / 函数） | 宿主契约（`LabelingWidget` 必须提供） | 判断依据 |
|---|---|---|
| `actions.builder.build_actions` / `actions.menus.build_menus` | `tr`、`_config`、动作目标方法、`menu()`/`toolbar()`、`canvas`、`label_list`、`update_file_menu()` | 动作定义与菜单只在建窗时执行，无运行期状态 |
| `widgets.workspace.build_*` / `restore_session_state` | 宿主全部控件属性与回调 | 纯装配，无状态、无业务判断 |
| `FileListController` | `_config`、`output_dir`、`filename`、`load_file()`、`status()` 等（见模块 docstring） | 文件表规则可单独构造测试；`LabelingWidget` 保留 `fn_to_index` 与委托 |
| `LabelManagerPanel` | `file_list_widget`、`output_dir`、`filename`、`label_info`、`unique_label_list`、`label_dialog`、`_get_rgb_by_label()`、`apply_label_visibility()`、`load_file()`、`_refresh_statistics_if_visible()`、`dataset_repository`（可选）、`right_tabs`（可选，判断是否当前页） | “类别”页的批量类别管理可单独构造测试（`test_label_manager.py`） |
| `OperatorGate` | `actions`、`canvas`、`image_tags_widget`、`label_manager_widget`、`filename`、`other_data`、`label_list`、`flag_widget`、`attribution_label`、`save_labels()`、`toggle_draw_mode()` 等 | 门禁/归属策略可独立测试；`baseline`/`suppress` 归 gate 所有 |
| `AutoLabelingHandoff` | 画布/列表/标签对话框、`_config`、`cache_auto_label*`、`set_dirty()` 等 | 合并规则无自有状态，可脱离窗口测试 |
| `ToolbarPolicy` | `tools`、`actions`、`_toolbar_show_labels`、`_toolbar_hidden_keys`、`settings`、`_utility_toolbar_entries` | 工具栏显隐/短标签/几何可独立测试 |
| `AttributesPanel` | `scroll_area`、`grid_layout`、`attributes`、`canvas`、`label_list`、`_prepare_attribution()` 等 | 属性控件规则可独立测试 |
| `ObjectEditor` | `label_list`、`unique_label_list`、`canvas`、过滤框、`_config`、`label_dialog` 等 | 选择/锁定/显隐规则可独立测试 |
| `AnnotationEditor` | `canvas`、`label_list`、`label_dialog`、`label_info`、`label_file`、`operator_gate` 等 | 标注数据操作可独立测试 |
| `FileSession` | `filename`/`image_path`/`label_file`/`dirty`、`files`、`actions`、`settings`、`async_exif_scanner` 等 | 文件生命周期可独立测试 |
| `CanvasNavigation` | `canvas`、`_canvas_scroll_area`、`zoom_widget`、`navigator_dialog`、每文件视图状态 | 缩放/导航状态机可独立测试 |
| `AppearanceController` / `DocumentStatus` / `RightSidebarTabs` / `LabelFilterController` / `ShapeCommands` / `DrawModeController` / `RelationController` / `LabelLoop` / `SpecialWorkspaces` | 各自模块 docstring 列出的宿主属性 | 无状态控制器，一行委托即可驱动，保持既有测试与信号目标 |

**维护重点：**新增编辑类动作必须同时改 `actions/builder.py` 与 `OperatorGate.OPERATOR_REQUIRED_ACTIONS`；这些控制器**不得 import `label_widget`**（会形成循环），共享常量放 `labeling/constants.py`、`schema.py` 或 `utils/label_text.py`；修改宿主属性/方法名时必须同步对应模块 docstring 的契约表，否则只会在运行时以 `AttributeError` 暴露。

### 5.12 数据集数据库存储层（T3/P0–P3a）

```text
<数据集目录>
├─ images/*.png|jpg            图片本体（DB 不存字节）
├─ *.json                      XLABEL 源标注（导入时只读；P1 不读取）
└─ xanylabeling.db             SQLite：13 表 143 列 3 视图（schema v6；含 evaluation_model 评估模型表、评估结果 3 表、image_file.state、image_state_audit）

导入（P0）：
iter_image_files(folder)
  ─► parse_xlabel_data(JSON)                 # codec：校验 shape/points/tags/relations
  ─► DatasetRepository.add_image(...)        # image_file / flags / split / editor
  ─► DatasetRepository.save_annotation(...)  # 类别、对象 upsert、tags、relations
  ─► import_session.stats_json

打开目录（P1）：
FileSession.import_image_folder(dir)
  ─► 存在 <dir>/xanylabeling.db ? DatasetDatabase.open + DatasetRepository
  ─► image_summaries() → FileListController.append_db_row(FileMeta)
  ─► setCurrentRow(0) + load_file(first)

单图读取（P1；fork.116 DB-only）：
FileSession.load_file() → 要求当前 dataset_repository，且图片在库内已注册
  ─► DatasetRepository.load_annotation(image_id)
  ─► ImageAnnotation(shapes, flags, tags, relations, extra)
  ─► DatabaseLabelFile(shapes=Shape[], flags, other_data, image_data)
  ─► FileSession._load_image_common()       # 画布/缩放/缩略图尾部（不再有 JSON 回退）

单图保存（P1；fork.116 DB-only）：
AnnotationEditor.save_labels()/AttributesPanel.save_attributes()
  ─► OperatorGate.prepare_attribution()     # author/modified_at
  ─► _save_database_labels() → DatasetRepository.save_annotation()
  ─► image_file.editor/modified_at + annotation_object upsert/soft-delete
  ─► 无 dataset_repository/未注册图：明确失败，不写 JSON、不弹另存为/输出目录

JSON/XLABEL 输入（T29 保留）：
File → Import Project (X-AnyLabeling) / Open Dir / YOLO 导入 / tlabel 上传
  ─► import_xlabel_folder/import_* → DatasetRepository（源 JSON 只读）
  ─► Open File/Recent/--filename 的 .json 被拒绝并提示输入入口；Open File 仅图片

模型评估（fork.104；fork.112 controller/engine 拆分；T35 准备下沉 Qt-free）：
EvaluationPanel.run_evaluation()                 # 面板做守卫、读模型/范围、同步 _id_to_path 缓存、进度/文案
  ─► preparation.prepare_model_run(...)           # services/evaluation/preparation.py，Qt-free（T35）
       ├─ DatasetRepository.load_annotation()     # 逐图只读已保存真值（失败记 load_errors 跳过）
       ├─ 组 tasks/params + snapshot.snapshot_hash() # 组 tasks 与快照哈希
       └─ store.create_run()                      # 建 evaluation_run（无匹配任务抛专用异常不建库行）
  ─► EvaluationController.start()                 # 视图控制器持有 worker 生命周期与落库
       ─► EvaluationWorker(QThread).run()
            ─► EvaluationEngine.run()             # services/evaluation/runner.py，Qt-free
                 ├─ InferenceSession.predict()    # 复用自动标注适配器
                 └─ compute_metrics()             # 指标在引擎内计算
       ─► EvaluationController._on_image_result() → EvaluationStore.add_image_result()
       ─► EvaluationController._on_run_completed() → store.finish_run()  # metrics_json 写入 evaluation_run
  ─► panel._load_latest_run()                     # 画布只读叠加 + 文件表“推理”列
  ─► EvaluationWindow.refresh()                   # 各模型最新完成评估的只读对比

- **默认收件箱与转移流程（T31，fork.115）**：见下一条；fork.116 Batch 2 后单图入口仍按 T31 去向弹窗，但 JSON 标签文件不再直接打开，仅经 Import Project/文件夹/上传输入。
- **评估输入边界（2026-12-27 复核；fork.114 更新；T35 准备已移入 `preparation.py`，输入边界不变）**：模型下拉只取模型库中 `is_custom_model=True` 且任务兼容（detect/segment/pose/classify）的自定义模型；真值来自当前打开数据集库中**已保存**的标注（`annotation_object` 及分类 flags），不读 JSON 兼容模式，也没有独立的真值文件入口；当前画布未保存改动不会自动保存参与。外部模型须先导入模型库、外部标注须先转成数据集库。新增**外部 CSV 预测**（fork.114/T30，检测+分割）：CSV 只提供预测，真值仍只读当前数据库；不写标注/JSON；缺 confidence 时 AP/mAP 为 `None`；仍无 CLI 评估入口。完整说明见设计书 §6.8、目标输入契约见 §6.2。
- **默认收件箱与转移流程（T31，fork.115）**：`Open File`/`Open Recent`/`--filename`/拖入/`Import Files…` → 已注册当前图直接定位；否则 `ImportDestinationDialog`（当前数据集/收件箱/最近项目）→ `ensure_default_inbox` 或打开项目 → `_import_images_into_dataset`（默认 `split='none'`）；收件箱右键 `Transfer to Project Dataset…` → `InboxTransferDialog`（Move 默认/Copy）→ `plan_inbox_transfer`（冲突 skip/keep_source）→ `execute_inbox_transfer`（逐图原子：复制校验→目标 DB→台账→Move 硬删源行/文件；失败回滚）→ `inbox_transfer` 台账（`platform.db`；T31 时 APP_SCHEMA_VERSION 3，fork.121 升 4）与 `InboxLedgerDialog`；收件箱 `<work_dir>/xanylabeling_data/inbox`，首次使用/Open Inbox 物化并登记，启动不物化/不打开；目标 `extra["inbox_transfer"]` 记录来源。
- **外部 CSV 预测评估流程（T30，fork.114）**：`ExternalPredictionImportDialog` → `prepare_external_csv`（不读 GT/不写 DB）→ `ExternalPredictionController`/`ImportJob` → `execute_external_run`（worker 自开 DB；只读 GT；`compute_metrics(confidence_available=...)`；单事务写 `evaluation_run`/`evaluation_image`/`evaluation_prediction`）→ Source 选中外部源 → 只读叠加/`推理`列/对比窗口；`snapshot_hash` 与模型评估共用 `services/evaluation/snapshot.py`；无 schema 变更；未实现“全部运行”历史开关。

搜索（P2/fork.30）：
FileSession._load_database_folder(pattern=...)
  ─► parse_search_query() → SearchQuery
  ─► 简单 label::/tags::/editor::(author::)/split::/shape::0/普通文件名，逗号 AND
       └─ _simple_database_filters() → image_summaries(labels=,tags=,split=,objectless=,filename=,editor=)
          （SQL EXISTS/NOT EXISTS/instr，不逐图 load_annotation）
  ─► 复杂布尔/属性/描述/正则
       └─ 逐图 load_annotation() → matches_query_label_data()（回退）
  ─► select_first=False：筛选只刷新文件表，不自动解码第一张图
  ─► checked:: 已移除，不再有图片级审核状态搜索

文件表（fork.29）：
image_summaries() → append_db_row()
  ─► 不再逐行 request_thumbnail()
  ─► fill_name_column() → request_visible_thumbnails()
       └─ 只请求视口附近行；滚动/排序时补

统计（P2/fork.32）：
DatasetRepository.statistics_rows()
  ─► 每图 split + 活动对象类别
  ─► RightSidebarTabs._refresh_statistics() → FileStatisticsEntry[]
  ─► StatisticsTable.set_entries()
  ─► 点击单元格 → StatisticsFilter
       ├─ 类别/无对象行：label / objectless（+ 划分列）
       ├─ 合计行：split（合计列或行标签 → all_images）
       └─ all_images → 清空搜索；其余 → file_search → 上面的搜索查询

批量图片标签（fork.32/fork.37/fork.103）：
文件表右键 Set Tags… → FileListController.set_tags_rows(rows)
  ─► host._ensure_operator()（图片标签属于内容修改）
  ─► host._refresh_tag_library() → BatchTagsDialog（添加 / 替换指定标签 / 删除全部；
     新标签为逗号分隔输入框并可双击内嵌 TagLibraryWidget 标签追加（单击仅选中，搜索手势才发 `tag_search_requested`）；替换模式的旧标签用可编辑下拉框选择）
  ─► 删除全部先二次确认
  ─► apply_image_tags(paths, tags, mode, old_tags, author, modified_at)
       └─ DB：repository.find_image → load_annotation → merge → save_annotation（fork.117 起无 JSON 分支）
  ─► merge：add 追加；replace 仅移除旧标签并追加新标签（不含旧标签的图片不变）；delete_all 清空
  ─► tags_by_path：当前打开图片更新 other_data/image_tags_widget
导入文件夹到当前数据集（fork.103）→ _import_images_into_dataset(offer_batch_tags=True)
  ─► report.imported_rel_paths → FileListController.set_tags_paths(paths, heading)
       heading = “为刚导入的图片设置标签（N 张）：”
       ─► 同一 _set_tags_for_paths 流程（登录、BatchTagsDialog、apply_image_tags）
       ─► 目标按路径而非可见行，搜索过滤隐藏的新图也会被覆盖
  ─► 取消对话框不回滚已导入图片；“导入图片到当前数据集”不触发
  ─► 未变化图片不重写；失败/更新数量进状态栏

类别页（P2/fork.31，fork.85 状态）：
DatasetRepository.category_counts()（ORDER BY sort_index；含 status/updated_by/图片数/对象数）→ LabelManagerPanel._collect_rows()
  ─► 全部类别（含 0 对象）都列出；状态列按写入值着色（启用绿/预留黄/未启用红）
  ─► 右键批量启用/预留/停用 → set_category_status(names, status, updated_by)
  ─► 右键批量删除 → 确认框列出类别与活动/回收站对象数，确认后 delete_categories(names, delete_objects=True) 连对象软删（仓库层默认仍拒绝有对象类别）
DatasetRepository.rewrite_categories(image_ids, renames, deletes)
  ─► LabelManagerPanel._rewrite_database()：文件表路径 → image_id
  ─► 重命名合并到目标 category；删除=对象 is_deleted=1
DatasetRepository.set_category_order(names)
  ─► move_up_button/move_down_button → move_selected_category()
  ─► 先按可见顺序重排全量类别槽位，再逐行 UPDATE category.sort_index
实时刷新：
AnnotationEditor.add_label/remove_labels/_save_*、ObjectEditor.edit_label/batch_edit、
FileListController 行增删排序、LabelManagerPanel.apply_changes、上传/撤销/Shape Manager
  ─► label_manager_widget.invalidate()
       ├─ 当前页 → QTimer(120ms) 合并 → rebuild()
       └─ 非当前页 → 只置脏；切到该页时 RightSidebarTabs._on_right_tab_changed()
            （同一性 + 祖先链判断）→ ensure_built() 重建

导入/回收站（P3a/fork.27/fork.101）：
FileSession.import_image_folder(dir)
  ─► 无 <dir>/xanylabeling.db 且目录有图片
       └─ _ensure_dataset_for_folder() → import_xlabel_folder()
          （来源 JSON 只读；跳过 .trash/_delete_；建库/打开失败直接报错，不回退 JSON）
  ─► 无 <dir>/xanylabeling.db 且目录没有图片（fork.101）
       └─ create_empty_dataset(require_empty=False)（空库、无图）
  ─► 有库：直接 DatasetDatabase.open
FileSession.new_empty_dataset_dialog()（fork.101）
  ─► choose_directory → create_empty_dataset(require_empty=True)
  ─► _open_dataset_for_folder() → _load_database_folder(0 行) → 状态栏提示
DatasetCenterWindow._new_empty_dataset()（fork.101）
  ─► create_empty_dataset() → registry.add_from_folder → open_requested
FileSession.import_project_dialog()
  ─► import_xlabel_folder() → import_session + image_file/object/tag/relation
  ─► 已有库：skip/replace（replace 前 VACUUM INTO 备份）

图片导入（fork.100，仅 DB 模式；fork.112 扫描/执行后台化）：
FileSession.import_images_dialog()/import_folder_to_dataset_dialog()
  ─► FileSession._import_images_into_dataset() → create_image_import_scan_job()
       └─ ImportJob（services/dataset/import_job.py，独立线程+事件队列，Qt-free）
            ─► plan_image_import(target_db, sources)（只读）
                 ├─ 源含 xanylabeling.db → 只取源库 is_deleted=0 的活动 image_file.rel_path
                 ├─ 普通目录 → 递归扫描图片，跳过 .trash/_delete_/__pycache__ 与嵌套数据集
                 ├─ 源 == 当前根或包含当前根 → ImageImportError(code=source_overlap)
                 ├─ 源在当前根内部 → 只登记（不复制）；已登记 rel_path 跳过
                 └─ 外部图片 → imported/<slug>-<token>/<源相对路径>，SHA-256 分组
  ─► ImportJobRunner（QTimer 30ms，主线程信号）→ _continue_image_import_after_scan()
  ─► 确认框（目标根、复制/登记数量、总大小；源是数据集时提示不含标注）
  ─► 同名冲突（仅多选不同目录同名文件等）逐项询问 skip/rename，可批量跳过/保留后续
  ─► DuplicateReviewDialog 处理 SHA-256 重复分组（用户选择，不自动删除）
  ─► create_image_import_execute_job() → ImportJob 后台执行 import_image_plan()
       （独立事务/每文件 try）→ copy2 + image_file.add_image
       （split=none、editor/modified_at 为空、无对象/标签、content_sha256、import_session_id）
       → import_session(source_format='image-files')；先 VACUUM INTO 到根下 .backup/
  ─► _finish_image_import() → _refresh_after_image_import() → _load_database_folder(pattern=当前搜索)
       → 恢复当前图片选择与文件名，不切换数据集/不加载新图

FileSession._trash_current_image()
  ─► move <root>/<rel_path> → <root>/.trash/<image_id>/<name>
  ─► repository.delete_image()：is_deleted=1、deleted_at
TrashDialog
  ─► restore_image() + move back；purge_image() + rmtree(.trash/<id>)
```

- 连接/事务：`DatasetDatabase`（WAL、`foreign_keys=ON`、`application_id=0x58414C42`、`user_version=5`（`SCHEMA_VERSION=5`）、`backup_to()`）。
- 路径：`image_file.rel_path` 是**相对 `dataset.root_path`（空串=DB 所在目录）**的路径，`file_name` 是 basename；当打开的就是图片目录时两者相同是预期，绝对路径由运行时 `dataset_root + rel_path` 还原，不入库。
- 退出：`LabelingWidget.closeEvent()` 调 `FileSession._close_dataset()`；`DatasetDatabase.close()` 先 `wal_checkpoint(TRUNCATE)` 再 close，正常退出后 SQLite 清理 `-wal`/`-shm`。其他进程仍持有连接时文件会保留，属正常。
- DB 模式打开目录会删除根下遗留的 `.xanylabeling_import_time.json`；该 sidecar 属已退出的旧 JSON 工作模式遗留，DB 以 `imported_at` 为准。
- 写入：按 `uuid` upsert；当前集合中消失的对象置 `is_deleted=1`，恢复置 0；关系每次按当前对象重建。
- 回收站：`delete_image()` 软删并写 `deleted_at`；`restore_image()` 检查原路径冲突；`purge_image()` 物理删除（对象/关系/tags 级联）。
- 归属：JSON `author` 映射为 `image_file.editor`；`modified_at` 同名；P1 保存仍由 `OperatorGate.prepare_attribution()` 盖章。fork.101 起合并复制源图片保留源 `editor`/`modified_at`（缺失为空/`none`），不写当前操作员；合并到已有重复目标时保留目标行原归属。
- 导入：默认 `skip`，可 `replace`/`error`；已存在库时先 `VACUUM INTO` 备份；源图片/JSON 不移动、不改写。
- P1/P2/P3a 已接：打开含库目录、文件表、单图读取/保存、划分写库、搜索、统计、类别读取/按范围改名/删除、X-AnyLabeling 导入建库、回收站删除/恢复/清空；**fork.27 起普通目录无库时自动建库/导入**。
- 尚未接入项：P3b 目录级 COCO/VOC/LabelMe/LabelImg 导入建库与“同步文件数据”（注意区分：非 YOLO “上传”写库已由 fork.122 T10 完成，二者入口不同）；`checked` 已于 fork.118 全部移除且不建 DB 字段（不再作为待接项）；训练已在 fork.69 接入数据集库（经训练内核物化，只读数据库）；**对外导出已全面 DB 化（T29 Batch 4，fork.119）**：YOLO 4 格式/VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM-R1/tlabel 的 GUI 导出全部从数据库读取标注（`LabelConverter` data/annotations 输入），不再读取 `<image>.json` sidecar（详见 §5.11/§5.18 与 §10.5）；YOLO 检测/分割/旋转框导出已在 fork.44 改为 `images/<split>`+`labels/<split>`+`data.yaml`，Pose 仍走关键点配置。**fork.49/fork.122**：界面“上传”的全部格式（YOLO 4 格式、COCO/VOC/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM-R1、tlabel）均已直接写入当前数据集（`store_annotation()`/`format_import`），不再有“格式拒绝”路径（见 §5.13/§5.16 与 T10）。**fork.66**：`File → Open YOLO Dataset…` 可把一个导出的 YOLO 数据集（`data.yaml`）**就地**导入为新数据集（建库、按 `images/<split>` 写 split、把 `labels/<split>/*.txt` 转成对象、类别按 `names` 顺序），Pose 暂无（布局不同，明确拒绝）。**fork.100**：新增数据库模式“导入图片/文件夹到当前数据集”（只复制/登记图片，不读取旁置标注；`services/dataset/image_import.py`），同步文件数据入口仍未接入。
- 空数据集（fork.101）：`services/dataset/creation.py` 是创建空库的唯一实现；`create_empty_dataset()` 创建 `<folder>/xanylabeling.db`（dataset 行存在、image_file 为 0 行），显式“新建空数据集”要求空目录（`require_empty=True`），打开没有图片的目录走 `require_empty=False` 并直接创建/打开；入口为文件菜单（`actions.new_empty_dataset`）、文件列表右键、搜索框“+”菜单、标题栏数据集 chip（`DatasetChip.new_dataset_requested`，由 `MainWindow` 连接）和数据集中心工具栏；空数据集可作为图片导入、合并与单独打开的目标；目录不可读/不可写/已有库时明确报错，不静默退回 JSON 模式。右键菜单按来源/复制/编辑/移动回收四组排列。
- 图片导入（fork.100）：`services/dataset/image_import.py` 是 Qt-free 唯一实现；复制目标是 `imported/<slug>-<token>/<源相对路径>`，源在数据集根内只登记不复制；新图片行不写 `editor`/`modified_at`（保持空/`none`），不读取旁置 JSON/XML/TXT。源数据集只取活动行，源库无法读时拒绝且不回退磁盘扫描；SHA-256 重复由 `DuplicateReviewDialog` 选择（不自动删除、不覆盖）。每个文件独立写库/清理本次新文件；导入前备份并写 `import_session(source_format='image-files')`。GUI 的“上传”入口自 T10（fork.122）起全部支持格式均可写当前库（YOLO 4 格式、`.tlabel` 及其余 9 种格式，见 §5.13/§5.16），已无 DB 模式格式拒绝路径。改此流程时同步 `tests/test_dataset_db/test_image_import.py`、文件表菜单/刷新用例与结构报告本节。
- 测试：`tests/test_dataset_db/`（schema 同步、建库、导入、往返、upsert/软删/恢复、大小写、回收站、P1/P2 适配器；fork.100 增加 `test_image_import.py`）。测试用 `dataset_tmp` 而不是 `tmp_path`：沙箱/跨用户环境下 pytest 目录曾出现 owner-only DACL 导致无法列举（本次 git 扫描仍观察到历史 `temporary/runs/pytest-*` 目录权限告警），故用可控权限的目录。

**维护重点：**schema 以 `anylabeling/services/dataset/schema.py` 为运行时源，`docs/dev/db_design_assets/schema.sql` 是评审/demo 副本；两者结构由 `test_schema.py` 对比，改表必须同步两处。存储层不得 import Qt 或 `views/labeling`，否则会破坏 Qt-free 单测与后续独立导入器。P1 的 `DatabaseLabelFile` 只实现 `FileSession` 需要的字段（`shapes/flags/other_data/image_data/filename/resolved_image_path`），不要把它扩成第二个 `LabelFile`；以 `Shape.to_dict()` 的契约做编解码测试。P2 的简单搜索（`label::`/`tags::`/`editor::`(`author::`)/`split::`/`shape::0`/普通文件名，逗号 AND）已下推 SQL，复杂查询仍逐图求值；不要为快路径改变标签/AND 语义。文件表仍是 `QTableWidget`，7553 行约 0.8s；缩略图只请求视口附近行，不要恢复“append 即请求全部”。`checked` 已从搜索语法/DB/文件表/动作/导出/批处理移除（fork.118/119）；图级审核由 T32 的 `image_file.state` + `image_state_audit` 承担（schema v5；目标 `asset.state`/`asset_state_audit`；对象 `review_status` 保留；不建 DB checked）。`rewrite_categories()` 只改对象/图片行，不写 editor/modified_at（与类别页既有缺口一致）。P3a 的回收站文件布局是 `<root>/.trash/<image_id>/<basename>`，来源 JSON 不移动；删除/恢复必须先移动文件再改 DB（失败回滚文件），不要只改 DB 留下孤儿。

### 5.13 上传标注与翻译流水线（fork.49）

```text
上传 YOLO 检测/分割/旋转框/姿态（fork.122 后为 DB-only，无 JSON 写回分支）：
upload_yolo_annotation(host, mode, LABEL_OPACITY)   # upload.py L659-839
  ─► repository/dataset_root 检查（缺失弹“先打开数据集”提示并 return）
  ─► _check_filename_exist(host)                 # 无图片/未保存则退出
  ─► pose：选 yaml → LabelConverter(pose_cfg_file)（必需，含类别+关键点）
     其余：_resolve_yolo_class_source(host, image_dir)
            ├─ dataset_category_names(repository)      # “类别”页 sort_index 顺序
            ├─ detect_class_source(image_dir)          # 最近的 classes.txt → data.yaml names
            └─ _pick_classes_file(host)                # 兜底文件框（取消即退出）
  ─► guess_label_dir(image_dir, dataset_root)     # images/<split> → labels/<split>
  ─► UploadFolderDialog(initial_path, hint_text=“类别来源”, preserve_option)
  ─► resolve_label_dir(dialog.folder(), image_dir) # labels → labels/<split> 下钻
  ─► UploadConfirmDialog.ask_annotations(preserve)
  ─► 逐图（只遍历非 .json 文件；无同名 .txt 记 skipped）：
       LabelConverter.yolo_to_custom / yolo_obb_to_custom / yolo_pose_to_custom(..., write=False)
         ├─ 解析：任意空白切分 + 跳过空行 + 行级校验（YoloAnnotationError: 文件:行:原因）
         └─ payload → store_annotation(repository, root, image, payload, preserve_existing=preserve)
                      └─ find_image(rel) → （preserve 时 load_annotation）→ save_annotation（写 DB）
  ─► 汇总弹窗（已上传/跳过/未入册/失败 + 前 5 条错误）
  ─► _refresh_after_dataset_upload(host, written) → 文件表对象数 / 标签管理器 / 统计 / 当前图刷新（无 JSON 勾选态刷新分支）
```

- **fork.122/T10**：其他上传格式（COCO/VOC/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM-R1）已全部改为 DB 导入（`_reject_dataset_mode_upload` 删除）；流程与边界见 §5.16。`utils/upload.py` 的 YOLO 流程同样只写 DB（函数 docstring 明确“JSON writes removed”，转换器固定 `write=False`）；JSON 写回分支已完全删除。
- `.tlabel`（fork.90）有自己的独立 DB 导入入口（`utils/tlabel_upload.py::upload_tlabel_annotation`，菜单“上传 → tlabel HBB/OBB/SEG”），不走通用 `format_import` 9 格式管线，但同样走 `store_annotation()` 写库并记录 `source_label_path`（`_reject_dataset_mode_upload()` 已于 fork.122 整体删除）；导出对应“导出 → tlabel HBB/OBB/SEG”（`utils/export.py::export_tlabel_annotation`）。格式解析/序列化只在 `services/formats/tlabel.py`，视图层只做范围确认、进度与汇总。
- 上传对话框族：`BaseDialog`（`add_path_row`/`add_checkbox`/`add_buttons`/`validate`）→ `UploadFolderDialog`（路径行 + 可选“保留已有标注” + 提示 + 可选扩展区）→ 具体流程；`TLabelUploadDialog`（无路径行，说明“按已登记图片找同名 .tlabel” + 保留已有标注 + 校验 imageHash）；`UploadCategorySection`（MMGD 的类别/阈值行）、`UploadConfirmDialog`（覆盖/保留/仅标签三类确认）、`UploadProgressDialog`。对话框放在 `widgets/`，流程仍留在 `utils/upload.py`。
- 翻译上下文规则（`test_translations.py` 强制）：`self.tr` 仅在类体内可靠；自由函数与类内非 `self` 接收者需要用模块级 `TR_CONTEXT`（本仓库为 `"LabelingWidget"`，`settings/runtime_applier.py`、`utils/async_exif.py` 等亦同）或显式 `translate("Context", ...)`（`pointcloud/camera.py`、`widgets/operator_dialog.py`、`utils/qt.py` 用此方式）。`scripts/translation_scan.py` 负责补 `pylupdate6` 抽不到的消息，并按上下文+源文复用旧译文（`translation_memory()`/`fill_translations()`），避免代码换类后译文丢失。
- **动态写法（fork.51）**：`self._tr(...)` 取模块级 `TRANSLATION_CONTEXT`（`LabelManagerPanel`/`TrashDialog`），`_translate("form", ...)` 取字面量上下文（`auto_labeling_ui.py`），`QT_TRANSLATE_NOOP(CONST, ...)`（`settings/schema.py`）、`self.tr(常量)` 与 `for x in 常量元组`（`StatisticsTable`）由 scanner 常量/序列解析覆盖；`StatisticsTable._header_labels()` 改为字面量以便原生抽取。重建 `.ts` 前必须确认 scanner 对这些写法仍返回条目（`test_scanner_resolves_dynamic_translation_patterns`）。
- `.ts`/`.qm` 现状（2026-12-29 复核，fork.137）：四语言各 **3673 条**（fork.137 只读/接管/多窗口 +15、fork.134 多窗口 +3）（fork.132 +9：VLM 单文件目的地/文件名校验/最终文件预览；fork.131 0；fork.130 +2：无选中/无数据集移入回收站提示；fork.127 +13、fork.128 +2、fork.129 +1；T23 0 新串）；`en_US`、`zh_CN` 0 未翻译/空译文；`ja_JP`、`ko_KR` 各 **1164** 条未翻译或空译文（较 fork.132 各 +18：fork.134 +3、fork.137 +15；早期增量 T30 +62、T31 +90、Batch 2 +8、Batch 3b +1、T32 +42、T33 +49、T10 +2、T21 +16、T20 +6、T27 +1、fork.127 +13、fork.128 +2、fork.129 +1、fork.130 +2、fork.131 0、fork.132 +9；Batch 4 无新增；旧 checked/导出 skip/格式不支持/Save As/Basic Settings 等未使用文案保留不 prune），运行时回退英文（CHANGELOG 已记录，属已知限制）。fork.49/fork.51 时的 2493/2632 条与 139 条未翻译为历史数字。
- 测试：`tests/test_utils/test_yolo_import.py`（目录推断/类别来源优先级）、`tests/test_utils/test_upload.py`（T10 后为 9 格式参数/汇总/刷新/取消/异常/保留选项 + YOLO；旧“不支持格式拒绝”用例移除）、`tests/test_dataset_db/test_format_import.py`（9 格式服务；23）、`tests/test_labeling/test_non_yolo_upload_db.py`（真实 UI+服务集成；18）、`tests/test_utils/test_label_converter_upload.py`（write=False/True；18）、`tests/test_dataset_db/test_annotation_import.py`（写库/合并/未入册）、`tests/test_utils/test_label_converter.py::TestLabelConverterYoloImport`（脏数据与错误信息）、`tests/test_i18n`（上下文与覆盖率、占位符顺序、动态写法抽取、右侧栏运行时中文、`.qm` 一致性）。
- **打包翻译（fork.84）**：Windows CPU/GPU spec 的 `datas` 增加 `anylabeling/resources/translations/*.qm`，使 onefile 运行时 `app.py` 能从 `_MEIPASS/anylabeling/resources/translations/<lang>.qm` 加载当前 `.qm`；此前 spec 未收集该目录，打包版只能回退到 `resources.py` 的旧嵌入副本，导致数据集中心等 fork.53 之后新增的上下文整块英文。`resources.py` 仍保留为 Qt 图标/资源兜底，发布前建议继续执行 `python scripts/compile_languages.py` 更新嵌入副本。

### 5.14 数据集中心与合并（fork.53，T11/P0+P1）

fork.58 起右侧概览为三个 tab（概览/类别/标签）：汇总表在“概览”内，类别表带“图片占比/对象占比”，标签表带“图片占比”；“标签库”改为显示完整词表（已用标签弱化标记、双击不写入并提示），以保留按标签搜索的入口并复用到批量标签窗口。


`platform.db`（机器级 app 状态库）新增 `dataset_registry` 与 `dataset_registry_event`，
`RegistryStore` 通过 `check_dataset()` 校验 `xanylabeling.db` 的 `application_id` 与 dataset 行；
数据集中心窗口在刷新时把失效项置 `missing`，删除走“二次登录 → `VACUUM INTO` 备份 → 删除文件 →
`mark_deleted` + 事件 + 应用日志”。

入口为 `文件 → 数据集中心…`、工具栏 `layers` 按钮与标题栏“当前数据集”chip（fork.56，fork.57 起位于标题栏中央；chip 菜单含打开中心/切换/关闭）；概览为“指标/数值/占比”表 + 类别/标签分页表（fork.55）。注册表刷新前会先校验并登记当前打开的数据集；概览/校验/合并源读取统一走 `open_for_reading()`（只读失败回退普通连接）。

fork.89：`refresh()` 对 `registry.list()`、单个 `check_dataset()`、`mark_missing()` 分别捕获异常，窗口以提示文本显示失败而不是让异常冒泡；UNC 注册表项在 2 秒 daemon 线程中检查，超时跳过本轮；填充表格时不为远程数据集同步加载概览，避免断开的 SMB 路径把打开窗口拖死。本地数据集的行为不变。

合并数据流：`plan_merge()` 只读打开源/目标 → 统计图片/对象、疑似重复（文件字节 SHA-256 分组，`duplicates.py`）、
缺失文件与类别决策 → `merge_datasets()` 写 `import_session(source_format='dataset-merge')` →
按 `.backup/` 备份目标 → 分批把源图片复制到 `<目标>/imported/<源slug>-<session>/` 并写
`image_file`/`annotation_object`（新 uuid，类别按映射归并/新建）/`image_tag`/`object_relation` →
更新 `import_session.stats_json`。每图 `SAVEPOINT`，单图失败只记错误不中断；源库只读。

规则：`rel_path` 跨库不可比，必须命名空间复制；`ux_category_name` 决定同名类别只能一行，
跨名映射只由用户显式指定；split 默认保留源；无 `image_file.content_sha256` 时无法精确分组，只提示不跳过。

### 5.14A 图级审核（Triage）状态与 30 天提醒（T32，fork.120；fork.127/128 UI 修订已并入本节）

```text
内容保存（Repository.save_annotation）
  ─► 旧/新 annotation 的 content_signature（shapes/flags/tags/description/relations；不含 extra/split/作者）
  ─► 签名变化：有内容 → labeling；清空 → unlabeled；review/finalized/rejected 编辑 → labeling
       └─ 写 image_file.state + image_state_audit（editor/reason='content_saved'/source）
  ─► 签名不变（如仅改 VQA/Chatbot extra）：不改状态、不写审计

显式动作（审核/Triage 菜单/文件表右键 + 画布左下角四个审核单选；需登录，fork.128 起为直接状态选择）
  submit(提交审核)→review / approve(通过)→finalized / reject(驳回)→rejected / reopen(标注中)→labeling
  ─► FileSession.apply_triage_action() → triage.set_images_state(repository, ids, target, action=..., editor=操作员, source=...)
       └─ 任意状态可直接设为目标（含 unlabeled）；同状态 no-op 并提示“审核状态已是…”；多选跳过同状态与不属于当前库的路径；逐图原子写 state + 一条 from→to 审计
       └─ 严格流转 API transition_images()/allowed_actions() 仍保留供服务层与测试使用，界面不再强制先提交再通过/驳回
  ─► 同步刷新文件表“审核”列（含颜色）与画布左下角单选；只读窗口由 ReadOnlyGate/数据层只读守卫拦截

30 天未处理提醒
  triage.unresolved_reminders(repository, days=30, now=...)
    ─► state ∈ {unlabeled, labeling, review}；activity=max(最近状态变更/imported_at, modified_at)；elapsed >= 30 天
    ─► finalized/rejected 不提醒；不自动清理/不改状态
  triage.inbox_reminder(work_dir) ─► 只读打开已存在收件箱（不物化/不登记/不迁移）
  FileSession.check_triage_reminder() ─► TriageReminderDialog（启动非模态一次 / 审核菜单总显示 / Open Inbox）
```

- Schema v5：`image_file.state` + `image_state_audit`（只追加、无 FK，purge 保留审计）；12 表/131 列/3 视图；v4→v5 回填有内容→labeling、空图→unlabeled；目标模型 `asset.state`/`asset_state_audit` 映射为 `image_file.state`/`image_state_audit`。
- 收件箱转移/合并复制源 `state`（`add_image(state=..., state_reason=...)` + `store_annotation(sync_state=False)`，初始审计）；`review_status` 对象字段不受影响；无 DB `checked`。
- UI（已并入 fork.127/128 修订）：文件表第 6 列表头为“审核”（`Review`，列索引 `FILE_COL_STATE=5`、0–4 列不变；`finalized` 绿/`rejected` 红/`review` 琥珀黄/`labeling`/`unlabeled` 默认色；tooltip `Review: %s`）；画布左下角四个审核单选始终可点（`unlabeled` 时无选中项）；顶层“审核/Triage”菜单 + 文件表右键子菜单；未登录门禁（4 个 `triage_*` 动作已加入 `OPERATOR_REQUIRED_ACTIONS`，共 19 项）与只读窗口守卫。
- 已知边界：审计 append-only 仅 API 层（无 DB trigger）；无 FK 导致 image id purge 复用可能关联旧审计；提醒最多展示最旧 20 条；打开收件箱后不重复弹（启动+菜单覆盖）；`rejected` 与 `finalized` 均不进入 30 天提醒；旧 v4 收件箱只读提醒返回 error、不迁移；状态列颜色与画布左下角审核单选已于 fork.127 增加（详见 §5.22/§5.23）。

### 5.15 训练运行/图片级血缘（T33，fork.121）

```text
训练启动（TrainingWindow.on_start_clicked → manager training_started）
  ─► TrainingWindow._record_lineage_start()
       ─► source = data_panel.current_data_source()/snapshot.root/repository db+uuid
       ─► lineage.start_training_run(_last_args, framework=controller.key, source=…, operator_name, app_version)
            ─► capture_training_snapshot：实际训练输入（args["data"]/["dataset_dir"]，即 DB 物化视图/YAML/imagefolder）
                 ├─ inspect_dataset + dataset_entries → 图片/标签/split
                 ├─ 每图 sha256(图片)、sha256(标签文件)、路径/相对路径、source 映射（DB 只读）
                 └─ snapshot_hash = sha256(sorted((content_sha, split, label_sha)))
            ─► 单事务写 platform.db training_run + training_run_image（APP_SCHEMA_VERSION 4）
       ─► 成功日志 "Training lineage: run <8位> (<N> images>"；失败只记日志、不写库、不阻塞训练
  ─► training_completed/failed/stopped → finish_training_run(status/best_weights/error)
  ─► export_completed → register_export 成功 → record_exported_model(model_path, config_path)
  ─► 关闭窗口/训练继续：run 可保持 running（已知边界）

查询（只读；platform DB 缺失/旧/损坏→空，不创建/升级/改 mtime/留 WAL）
  TrainingLineageDialog（Train 菜单 "Training Lineage…"；文件表右键 "Training History…"）
    ├─ By Image：lineage.runs_for_image(image_path=…) → run + membership + matched_by + content_matches
    │    ├─ Content matches / Content changed since training（路径命中但内容不同）
    │    └─ 任意历史图片路径可输入/浏览；不要求属于当前数据集
    └─ Recent Runs：list_runs(limit=50)；选中 → images_for_run(run_uuid, limit=200)
  模型/数据集查询 API：runs_for_model(model_path/model_config_path) / runs_for_dataset(dataset_uuid/dataset_path)
```

- 存储：`platform.db` v4（`APP_SCHEMA_VERSION` 4）新增 `training_run`（运行/模型/导出/配置/操作员/数据集模式-UUID-路径-root/data_yaml/快照哈希/source_fingerprint/计数/类别/args/status/error/项目/权重/时间/app_version）与 `training_run_image`（ordinal/image_path/source_path/路径键/rel_path/split/content_sha256/label_sha256/source_image_id/source_rel_path/source_dataset_uuid；`UNIQUE(run_uuid, ordinal)`；无删除 API）；11 个索引；v2/v3 就地升级保留 operator/registry/inbox_transfer；数据集体 schema v5 不变。
- 采集与写入：`training_started` 时读取**实际训练输入**（DB 物化视图 YAML，而非源 DB 标注；`source.json` fingerprint 记入 `source_fingerprint`）；`snapshot_hash` 不含路径/时间；图片缺失/不可读→`LineageError` 不写任何记录；DB 映射只读打开、按内容 SHA/basename 消歧，歧义/库不可读留空但不失败；`start` 单事务；`finish`/`export` 对旧库不升级、返回 False；`record_exported_model` 空参数保留旧值、再次导出为最新；`args_json` 过滤 password/token/secret 等。
- 查询语义：`runs_for_image(image_path/sha256)` 按内容 SHA（全局）或路径键（image_path/source_path）匹配；`content_matches` 以当前文件 sha 与记录比较；图片已改/已删时路径命中但 False，仅 sha 查询→True；每 run 返回命中 membership；`runs_for_model` 路径归一；`model_path`+`model_config_path` 同给为 AND；`runs_for_dataset` 同给为 OR；`list_runs` 默认 50/倒序；`images_for_run` ordinal 升序/可 limit；只读 `mode=ro`+`query_only`。
- UI：`TrainingLineageDialog`（By Image/Recent Runs；只读、非模态、`platform_db_path` 可注入；可编辑表格禁用；无删除/清理；Browse 走原生 helper）；入口 Train 菜单（`training_lineage` 无快捷键、不登录、不进 gate）与文件表右键 `Training History…`（当前图在所选目标中优先当前图，否则第一所选）；无当前图打开 Recent Runs；任意历史图可在对话框输入。
- 解耦与边界：不改 T31 `inbox_transfer`/T32 state/audit/checked/review_status；不写数据集库；不自动写回模型注册（仅登记导出路径）；采集在 GUI 线程同步执行；run 崩溃可停留 running；无清理/删除/过期；快照=成员+标签哈希身份，不冻结字节；YAML 重划分/映射记录 view 路径；DB 映射 best-effort；未实现目标 model/dataset_item 血缘、跨机器同步、训练包/映射/孔洞策略快照。
- 验证见 §16；设计书 §4.2.6；报告最终自检见文末。

### 5.16 非 YOLO 上传 DB 导入（T10，fork.122）

```text
上传菜单（COCO/VOC/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM-R1）
  ─► utils/upload.py 的 9 个 upload_* 处理器（共享 _dataset_upload_context：要求 repo+root，不要求当前图）
       ├─ 文件夹格式：UploadFolderDialog(preserve_option=True) → UploadConfirmDialog.ask_annotations(preserve)
       └─ 文件格式：choose_open_file → UploadConfirmDialog.ask_annotations(False, preserve_option=True) → dialog.preserve_existing
  ─► format_import.import_*(repository, dataset_root, 源文件/目录, [mode/classes/labels/thresholds], preserve_existing=…)
       ├─ 目标：repository.image_summaries() 全部 active 图片（排除回收站）
       ├─ LabelConverter.*_to_custom(..., write=False) → 内存 payload（不写 JSON；MOT/PPOCR 传 image_files；ODVG JSONL/JSON）
       ├─ 源映射：rel/abs/后缀/唯一 basename；VOC/DOTA/Mask/MMGD 按 <stem> 查标签；歧义/无目标 → unmatched
       └─ store_annotation(repo, root, target_path, payload, preserve_existing=…)
            └─ save_annotation（自动建类别；preserve 追加 / 默认替换；T32 状态随内容同步）
  ─► FormatImportResult（written/unmatched/no_annotation/failed）
  ─► _format_import_summary：Uploaded / Skipped(not in dataset) / Skipped(no matching annotation) / Failed + 前 5 错误
  ─► _refresh_after_dataset_upload：文件表对象数/标签管理器/统计/当前图（无当前图不 load_file）
```

- **格式层**：`LabelConverter` 9 个上传转换器 keyword-only `write=True`；`write=False` 不写文件并返回 payload；默认写文件行为/字节不变；MOT/PPOCR `image_files` 按目标图生成；ODVG 支持 JSONL/单对象/数组 JSON。
- **服务**：`FormatImportResult` + 9 个 `import_*`；目标=全部 active 图片；只经 `store_annotation` 写库；不写 JSON/不改源/不新建图片/不写 T31/T33；单条失败不中止；文件级失败（COCO/ODVG/MOT/PPOCR/VLM、不可读 classes/color_map）→ failed 不部分写入；非法 mode/MMGD 未选/缺阈值在校验阶段 ValueError（UI 捕获）；转换器单图不可读/坏条目由服务归 failed。
- **UI**：`_reject_dataset_mode_upload` 删除；9 处理器同步导入；无当前图也可导入；`UploadConfirmDialog` 增加 preserve 复选框（默认替换/勾选合并；旧行为文案不变）；汇总/错误/取消语义；`_refresh_after_dataset_upload` 兼容无当前图；不启用旧线程/不写 output_dir。
- **边界**：VOC/DOTA/Mask/MMGD 同名 stem 共享标签（未按目录消歧）；COCO/ODVG 整文件失败；PPOCR KIE 仍 `Label.txt` 行格式（选择器旧文案）；Mask 与 COCO RLE 带孔导入已由 T27（fork.125）支持（Mask 被包围类别会同时成孔与独立对象、COCO 薄线/孤立点仍拒绝，详见 §5.20）；MMGD 需 classes/阈值；MOT frame id 推断、GT 无目标→unmatched；ODVG 同目标第二条→unmatched；上传同步无进度/取消；不写 author、不要求登录；T32 状态随内容保存（与 YOLO 上传一致）。
- **验证**：`test_format_import.py` 23、`test_label_converter_upload.py` 18、`test_non_yolo_upload_db.py` 18、`test_upload.py` 61、`test_batch3a_boundaries.py` 8；`test_dataset_db` 249、`test_utils` 396、labeling 拆半 530/4 既有基线；详见 §16。

### 5.17 训练导出格式选择（T21，fork.123）

```text
训练完成（best_weights 非空）
  ─► TrainingWindow 动作条：export_format_combo（按 controller.export_formats 填充；单格式隐藏；
       初始/训练开始/错误/停止与 export_btn 同步禁用；完成且有 best_weights 启用；默认 default_export_format）
  ─► on_export_clicked：args["weights"]=best_weights；args["export_format"]=selected
       ├─ controller 有 start_selected_export（Ultralytics）→ 传格式 → manager.start_export(project, format)
       └─ 否则（RF-DETR）→ start_export(manager,args,…)（仅 ONNX；忽略额外键）
  ─► 导出完成（export_completed data.format 优先；缺失用选择/默认）
       ├─ ONNX → register_export → _record_lineage_export(model, config) → load_custom_model_config → 自动标注面板
       └─ 非 ONNX → 不 register/不 load/不弹 Apply Error；日志 “not registered for automatic labeling…”；
                    _record_lineage_export(model, "")（T33 记导出路径，配置空/保留旧值）
```

- 能力：`framework.py` `EXPORT_FORMAT_KEYS` 14 项（onnx/torchscript/openvino/engine/coreml/saved_model/tflite/edgetpu/tfjs/paddle/mnn/ncnn/imx/rknn）、`DEFAULT_EXPORT_FORMAT="onnx"`；基类 `export_formats=("onnx",)`；Ultralytics 全 14 项；RF-DETR 仅 onnx（`Export ONNX`）。
- 行为：默认 ONNX；选择不持久化；事件 format 优先；导出中改选不影响已启动；旧 `ExportFormatDialog` 保留代码但无入口；无权重不可导出；既有停止/失败提示保持。
- 边界：非 ONNX 需对应导出包（缺依赖由 Ultralytics/导出器报错）；非 ONNX 不注册自动标注；导出中未单独锁选择器（跟随导出按钮既有行为）；T33 导出路径仍登记、配置为空。
- 验证：`test_export_selector.py` 22；`test_auto_training` 239/3 既有环境；T33/T31/T32/T10/T29 回归；详见 §16。

### 5.18 T29 收尾：移除主应用 Save As / Change Output Dir（fork.123）

- **移除**：`actions.builder` 的 `save_as`（Ctrl+Shift+S）/`change_output_dir` 定义、Struct 字段、`file_menu_actions`/on_shapes_present 引用；File 菜单两项；`LabelingWidget`/`FileSession` 的 `save_file_as`/`save_file_dialog`/`change_output_dir_dialog`；`settings/schema.py` 的 `shortcuts.save_as`、分类项与 “Save As”/“Save To” 标记；`runtime_applier` 映射；`dialog.py` 两条说明；`xanylabeling_config.yaml` 的 `save_as`/`save_to`；旧提示 “Save As is not available…”/“output directory is not available…”。
- **保留**：`save`（Ctrl+S，DB-only）、`save_auto`、`save_with_image_data`；`views/file_dialogs.py` helper；点云独立 `save_as`/`_change_output_directory`；`convert --output`（仅格式转换）；主应用 `--output` 仍拒绝；JSON 输入兼容边界。
- **旧配置容错**：旧 `.xanylabelingrc` 的 `save_as`/`save_to` 被 `update_dict` 忽略（warning）、不进入生效配置、保存不写回；其它快捷键/默认值保留；`SettingsController` 加载→校验→保存测试覆盖；`save_to` 原占用键可重新分配。
- **文档**：`cli.md`/`get_started.md` 去掉主应用 `--output`、补 DB-only、`--nodata` 兼容说明；用户手册更新旧提示；`app.py --nodata` 帮助更新；英文手册冻结；旧 `.ts` 未使用串保留不 prune；点云/PPOCR/视频分类独立 sidecar 不纳入。
- **验证**：`test_json_mode_exit.py`、`test_file_dialogs.py`、`tests/test_settings`（含 `test_legacy_save_shortcuts.py`）、`test_config`、labeling 回归；详见 §16。

### 5.19 训练配置页分区统一（T20，fork.124）

```text
Ultralytics 配置页：Task Type 条（保留，独立于四区）
  → Data & Output：Project(+浏览)/Name
  → Model：Model(+浏览)/Pose Config(+浏览，仅 pose)
  → Training：Device(CUDA)/Epochs/Batch/Image Size/Workers/Single Class
  → Advanced（折叠，初始隐藏）：Training Strategy/Learning Rate/Warmup/
       Augmentation/Regularization/Loss Weights/Checkpoint and Validation + Efficiency preset

RF-DETR 配置页：
  → Data & Output（原 Dataset）：Dataset directory/Output directory(+浏览)
  → Model：Task/Model variant/Resolution+hint
  → Training：Device/Epochs/Batch size/Grad accum/LR/Encoder LR/Early stopping+Patience
  → Advanced（折叠，初始隐藏）：Training Strategy(EMA/TensorBoard)/Model(Backbone/Resume)

两页：仅移动控件/分组/标题；config_widgets 50 key/默认值、args/校验、preset/settings、
      任务切换、环境探测、CUDA、高级折叠、导出(T21)、血缘(T33) 全部不变。
```

- Ultralytics：`init_basic_settings`=Data & Output+Model+env 绑定；`init_train_settings`=Training+Advanced；`apply_environment_result` 移至 device 创建后（等价）；旧 `Basic Settings`/`Train Settings`/`Basic` 标题移除；Task Type 条保留在四区前。
- RF-DETR：`data_output_group`/`model_group`/`training_group`/`advanced_container`/`advanced_header_label` 属性；保留 `advanced_content_widget`/`advanced_group`/`advanced_toggle_btn`/`toggle_advanced_settings`；高级内局部 `Model` 组改名 `advanced_model_group`（可见标题仍 Model）。
- i18n：+6（UltralyticsDialog Data & Output/Model/Training/Advanced；RFDETRConfigPage Data & Output/Advanced；zh 数据与输出/模型/训练参数/高级）；RFDETRConfigPage 既有 Training 译文统一“训练参数”；旧标题串保留未用。
- 验证：`test_config_sections.py` 11；`test_auto_training` 250/3 既有环境；`test_auto_training+arch+i18n+app_info` 276/3；T21/T33/T31/T32/T10/T29 回归；详见 §16。

### 5.20 孔洞导入与并集补齐（T27，fork.125）

```text
导出侧（fork.95 未改）：主库 outer+holes → holes_to_slit 零宽桥单环（YOLO/COCO polygon/VOC/tlabel）
                                     → Mask 导出清孔；训练物化按 hole_policy
导入侧（fork.125）：
  YOLO-seg 环 → split_slit_ring（栈拆重复顶点闭子环；shapely is_valid + 再导出面积守卫）
                → outer+holes（退化/8字/重叠孔回退普通弱环）；仅 holes 非空写 key
  COCO RLE    → rle_to_shapes：RETR_CCOMP 材料外层 + 反相掩膜实际孔区域（修正 child contour 外扩 1px）
                → 逐像素重建校验；多外环→多 shape 共享 group_id；薄线/孤立点仍 losslessly 拒绝
  Mask        → extract_contours_with_holes（同上实际孔区域）；grayscale/RGB；无孔结果不变
  并集        → 纯带孔多边形：逐对象材料 OR → RETR_CCOMP 最大外环+其孔（覆盖即填、未覆盖保留）
                → 带孔+矩形：明确拒绝（status 新串；不 add/remove/dirty）；无孔走旧路径
数据流：payload.points/holes → _plain_points（规范化 numpy）→ store_annotation → codec outer/holes
        → row_to_shape → Shape.holes/画布/XLABEL → 导出
```

- 关键实现：`geometry.split_slit_ring`（+`slit_to_holes` 别名）；`adapters/yolo.py::read_label_payload`；`label_converter.py` `rle_to_shapes`/`rle_to_polygons`（兼容）/`extract_contours_with_holes`/`_contour_results`/`get_contours_and_labels`/`mask_to_custom`/`coco_to_custom`；`annotation_import._plain_points`；`views/labeling/shape_commands.py::union_selection`；`views/labeling/label_converter.py` shim 导出 `rle_to_shapes`；`format_import.py` docstring。
- 边界：COCO polygon 数组开缝不拆孔；并集仅最大外连通组件；带孔+矩形拒绝；少数共享外环顶点退化 slit 回退普通弱环；`rle_to_polygons` 带孔显式拒绝（importer 用 `rle_to_shapes`）；Mask 被包围类别同时成孔+独立对象；导出侧/`holes_to_slit`/DB schema 未改。
- i18n +1（并集拒绝串，`LabelingWidget`）；测试新增 `test_union_holes.py` 并扩展 9 个测试文件；验证：主验收批 212；合并回归批 603/6 subtests；labeling 全量 539/4 既有基线；i18n 补齐后定向 276/6 subtests；详见 §16。

### 5.21 训练多会话隔离（T23，fork.126）

```text
宿主每次“训练 → Ultralytics/RF-DETR”
  → TrainingSessionRegistry.allocate(framework)
       ├─ base 槽位空闲 → primary：root=<base>（旧 settings/物化/runs）
       └─ 已有 primary → non-primary：root=<base>/sessions/session-NN-<uuid8>
  → UltralyticsDialog/RFDETRDialog(parent, session) → 新窗口（标题 primary 原样 / 非 primary 加 [S2]…）
  → 每窗口独立：settings.json、TrainingManager/ExportManager+callbacks、data_directory（物化/外部 payload）、
                default_project_dir（默认 run）、日志目录、exported_onnx_path/register_export、T33 lineage run
  → destroyed → release 自身 session、移出 _training_windows、attr 回退剩余最后窗口
共享（有意）：<base>/weights 缓存；自动标注面板 last-loaded；platform.db（run UUID）；fork.126 时训练窗口共享宿主 DB（T12 方案 B/2A 于 fork.134/137 落地多窗口独立数据集后，见 §5.30/§5.32）
```

- 核心文件：`services/training/runtime/session.py`；`views/training/ultralytics_controller.py`（`session`/`load_session_config`/独立 managers/base 全局根）；`ultralytics_page.py`（默认 project 用 controller default、保存本会话 settings）；`ultralytics_dialog.py`/`rfdetr_dialog.py`（session 工厂与默认 output）；`training_window.py`（`training_session`/标题后缀）；`services/auto_training/ultralytics/{trainer,exporter,_io}.py`（`data_directory`/`settings_path`/`save_config_to_file`）；`views/labeling/special_workspaces.py`（每窗新建/会话/destroyed/回滚）；`views/labeling/label_widget.py`（全窗口 busy/两阶段退出/聚焦循环/destroyed 包装）。
- 边界（T12 相关部分为 fork.126 当时快照，现已由 fork.134/137 落地不同数据集多窗口与同数据集只读副窗口，见 §5.30/§5.32）：non-primary 数据页不继承 base 上次数据集；weights 共享；显式同 run 目录走既有确认、无跨窗口锁；自动标注面板 last-loaded；RF 不物化；关窗隐藏保留会话、sessions 目录可能累积；状态栏停止目标按可见忙→首个忙→最后；旧直接构造等价 primary 不注册。
- 验证：`test_training_sessions.py` 30；`test_auto_training` 280/3 既有环境；auto_training+arch+i18n+config+settings 376/1 skipped/3 failed；labeling 全量 541/4 既有基线；定向 60/4 subtests；i18n 0；详见 §16。

### 5.22 审核 UI 优化（T32 跟进，fork.127）

> 本节保留 fork.127 当时的实现快照；其中单选禁用规则、菜单严格流转与 `canvas_adjustment.py` 行数已在 fork.128（§5.23）修订（当前 `canvas_adjustment.py` 为 **762** 行，当前直接状态选择行为见 §5.14A/§5.23）。

```text
文件表第 6 列：标题“状态”→“审核”（State→Review）；tooltip Review: %s
  finalized 已定稿（通过）  → 绿色  success_text
  rejected  已驳回          → 红色  error_text
  review    待审核（提交审核）→ 黄色 warning_text
  labeling  标注中 / unlabeled 未标注 → 默认黑/白（清除前景色）

画布左下角 CanvasAdjustmentWidget 顶部：四个并排 QRadioButton（互斥）
  通过(approve) / 驳回(reject) / 提交审核(submit) / 标注中(reopen)
  checked = 当前图状态：finalized→通过、rejected→驳回、review→提交审核、labeling→标注中；
             unlabeled → 全不选 + 全禁用；checked 项可点（不置灰）；其余仅 allowed_actions 允许时可点
  clicked → review_action_requested(action) → FileSession.apply_current_review_action
          → apply_triage_action(action, [当前图])（登录门禁/审计/刷新）
          → sync_review_controls() 按 DB 实际状态回写（取消/失败即回退）
  同步点：load_file / _save_file / apply_triage_action / 文件表当前行状态刷新 / close_dataset / close_file

措辞：Reopen → Return to Labeling（退回标注）；状态仍 labeling=标注中；
      radio 第四项标“标注中”（结果状态），不再出现“重新打开/Reopen”
```

- 改动：`widgets/canvas_adjustment.py`（761 行；审核单选/信号/`set_review_state`/自绘 indicator/样式）；`widgets/workspace.py`（连接信号）；`file_session.py`（`current_triage_state`/`sync_review_controls`/`apply_current_review_action`/动词/同步点）；`label_widget.py`（包装）；`file_list/controller.py`（列名/tooltip/`state_color`/`_apply_state_color`/当前行同步/右键“Return to Labeling”）；`actions/builder.py`（菜单“Return to Labeling”）；`label_widget.py` 旧 checked API 不恢复。
- 边界：四选一不含未标注；radio 只改当前图（批量用菜单/右键）；颜色为 success/warning/error 文本色（黄色为琥珀/warning_text，非纯亮黄）；选中行高亮优先于自定义前景；旧 `State`/`Reopen` 翻译串保留未用；内部 action key/DB 状态/审计 reason 不变；T32 五状态不变。
- 测试：`test_canvas_adjustment.py` +2（四单选互斥/同排/映射/点击信号；33ms 定时器测试等待 43→73ms 去偶发）；`test_triage_actions.py` +3（颜色映射；单选全程状态/颜色/审计/仅当前图；未标注禁用/多选/登录取消回退）并更新菜单/列名/tooltip；`test_file_table.py`/`test_training_lineage_dialog.py`/`test_checked_removed.py` 更新；验证 139 passed/2 subtests（canvas_adjustment/checked_removed/file_table/triage_actions/training_lineage_dialog/i18n/architecture）；详见 §16。

### 5.23 审核直接状态选择（T32 跟进，fork.128）

```text
问题（用户反馈）：
  ① 菜单栏“审核”改状态 → 文件表“审核”列不变
  ② 左下角单选无法选择状态
根因：
  fork.127 仍按 T32 严格流转：unlabeled 四项全禁用；labeling 仅 submit 可点；
  menu “通过/驳回/退回”在非法流转时只提示不改状态；
  另 row_of 精确路径匹配，非规范当前路径刷新不到行；current_triage_state 读不到回退 unlabeled
修正：
  四动作/四单选 = 直接选择目标状态（任何状态→目标，含 unlabeled）
  四单选始终可点；checked=当前；unlabeled 无选中；点击其它项写入当前图
  菜单/右键直接设目标；同状态 no-op（“审核状态已是…”）；多选跳过同状态/foreign 并提示
  triage.set_images_state(ids, target, action/editor/reason/source/now)：原子、每图一条 from→to 审计
  transition_images / allowed_actions 严格语义保留（API/提醒/服务测试）
  FileListController.row_of：精确失败按 normcase(abspath) 匹配
  FileSession.current_triage_state：DB 解析失败→文件表当前行缓存
  _allowed_triage_actions：有目标行→四项全启用；顶部菜单仍受登录门禁
```

- 方向映射：`submit→review`（黄）、`approve→finalized`（绿）、`reject→rejected`（红）、`reopen→labeling`（默认黑/白）；`unlabeled` 无选中但可直接选择。
- 改动：`services/dataset/triage.py`（+`set_images_state`，约 100 行）；`file_session.py`（`apply_triage_action` 直接选择/同状态/foreign、`current_triage_state` 回退、`sync_review_controls` 不传 allowed）；`file_list/controller.py`（`row_of` 归一化、`_allowed_triage_actions` 四项）；`widgets/canvas_adjustment.py`（`set_review_state` 默认全启用，显式 allowed 兼容保留）；测试文件（triage、triage_actions、canvas_adjustment）；i18n +2。
- 边界：界面不再强制“先提交再通过/驳回”；空图可直接审核；一次直接设置一条 from→to 审计（不补写中间提交）；同状态 no-op；内容保存自动回 `labeling`/`unlabeled` 不变；`allowed_actions`/提醒规则不变；列名/颜色/措辞沿用 fork.127；`test_training_lineage_dialog`/`test_file_table`/`test_checked_removed` 无需改。
- 测试：服务直接选择 1 项；UI 新增直接菜单/等价路径 2 项、原单选/多选/右键/非法流转更新；widget 单选 2 项更新；见 §16/下方验证。全量 `tests/test_labeling` **545 passed / 4 failed / 54 subtests**（前版 544/4；新增 1 条路径测试），`tests/test_widgets` **137 passed / 1 failed**（既有 baseline），`tests/test_dataset_db`/`test_i18n`/`test_architecture` 全过；真窗口 offscreen 复核未标注/标注中/已定稿直接设置与行刷新。

### 5.24 项目文件 `.xalp` 与双击打开（T5，fork.129）

```text
数据集根目录：<文件夹名>.xalp（JSON v1；已有自定义名沿用）
  format_version=1 / project_uuid=dataset.uuid / name / database=xanylabeling.db /
  app_version / created_at / updated_at
创建/修复：FileSession._load_database_folder → ensure_project_file()
  打开/新建/收件箱/切换数据集时自动建；损坏/缺字段/旧值原子重写；幂等；失败仅 warning
打开：双击 .xalp（关联）/ app.py 首参 / --filename / Open File 过滤 / 拖入 / import_image_folder
  → resolve_project_directory() → 既有文件夹打开 + 自动修复
关联：xalp_association.py（命令/注册表项/注册/卸载）+ scripts/register_xalp_association.py
  --print（默认，不写系统）/ --register / --unregister / --exe / --python / --app
  源码 pythonw + app.py；打包可执行文件为 X-AnyLabeling.exe（spec `name='X-AnyLabeling'`，界面显示名 `X-AnySuite` 不改 exe 名）；HKCU 免管理员；只改 .xalp
```

- 改动：新增 `services/dataset/project_file.py`（清单/查找/解析/CLI 归一化，Qt-free）、`services/dataset/xalp_association.py`（关联，Windows-only 功能延迟导入 winreg）、`scripts/register_xalp_association.py`；修改 `file_session.py`（`_ensure_project_file`、`.xalp` 解析、Open File 过滤、`_load_database_folder` 调用）、`workspace.py`（启动 `.xalp`）、`app.py`（首个位置 `.xalp` → `--filename`、帮助补充）；i18n +1；新增 2 个测试文件（15 项）。
- 清单字段当前固定：`database` 相对根目录的 `xanylabeling.db`；`project_uuid` 与 `dataset.uuid` 一致；`created_at` 修复保留、`updated_at` 仅重写时更新；未知字段保留；`app_version` 每次升级会触发一次重写。
- 边界：无自定义数据库路径；重命名文件夹沿用旧 `.xalp` 名；清单损坏静默修复；不参与扫描/文件表/训练/导出；不写 DB schema；关联默认不安装（测试不写真实注册表）；Linux/macOS 无自动关联脚本；项目文件不是备份/权限。
- 测试：`test_dataset_db/test_project_file.py` 11（Qt-free：文件名/创建/幂等/修复/自定义名/路径/CLI/非法/关联命令与项/伪注册表 register+unregister/不误删其他程序关联）；`test_labeling/test_xalp_project.py` 4（自动建与修复、外部打开/`import_image_folder(project)`/Open File 过滤、启动 `.xalp`（损坏清单）加载、CLI/命令）；既有 5 个相关套件 133 passed；全量见下方验证。

### 5.25 标准键收敛第二批：Delete / Ctrl+D（T26，fork.130）

```text
用户确认方案 B（2026-12-29）：
  Delete：画布焦点 → 删除选中对象（关系/顶点等既有语义）
          文件表焦点 → 选中行移入回收站（QMessageBox 确认；复用 trash_rows：事务/回落/审计不变）
          无选中 → 状态提示；无数据集 → 状态提示；不删盘/不改对象
  Ctrl+D：仅画布焦点 → 快速复制选中对象；文件表/文本等不触发
  文本框/对象列表/类别表：保持原生编辑；不再被窗口级 Delete/Ctrl+D 抢走
实现：
  actions.delete / duplicate → WidgetWithChildrenShortcut + host.canvas.addAction
  FileListController.delete_action（WidgetWithChildrenShortcut，默认 shortcuts.delete_polygon）
    → delete_selected_rows()：selected_rows() → trash_rows(confirm=True)
  runtime_applier.apply_shortcuts("shortcuts.delete_polygon", value)
    同时更新 actions.delete 与 files.delete_action（单键/多键/空）
  菜单/右键显式“删除”“移入回收站”、Ctrl+Delete/Ctrl+Shift+Delete 不变
```

- 改动：`actions/builder.py`（delete/duplicate 加入画布作用域）；`file_list/controller.py`（`_create_delete_action`、`delete_selected_rows`、无选中/无数据集提示）；`settings/runtime_applier.py`（`shortcuts.delete_polygon` 同步文件表）；i18n +2；新增 `test_delete_shortcuts.py` 7 项；文档（用户手册 §7.1、设计书 §4.5、开始.md）。
- 边界：文件表 Delete 只作用于选中行；不新增 `Ctrl+Z` 撤销回收站；`Ctrl+D` 在文件表/文本无文件/对象行为；回收站确认/事务/光标回落沿用 fork.93；`delete_polygon`/`duplicate_polygon` 默认值不变；菜单/右键显式条目不变。
- 测试：新增 7 项；定向回归 `test_relations + test_file_table + test_delete_shortcuts + test_settings + test_pointcloud/test_workspace_controls + test_widgets/test_mainwindow_state` **168 passed / 1 failed / 1 skipped**（失败 `test_loading_blocks_file_actions_and_restores_edit_controls` 在 `d745cab` 基线 worktree 复现同失败）；全量 `tests/test_labeling` **556 passed / 4 failed / 54 subtests**（前版 549/4）；`tests/test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings` **479 passed / 1 failed / 1 skipped / 11 subtests**（既有 font_tokens 基线）；`app.py version` → `4.3.2+fork.130`。

### 5.26 图片分析模块 MVP（T28，fork.131）

```text
inputs：目录（递归/隐藏/.trash 跳过/扩展名）/ JSON 清单 / 文本清单 / 单图
decode：Pillow；EXIF 方向；忽略 alpha；8-bit RGB；BT.601 Y=0.299R+0.587G+0.114B
metrics（analysis_version=1.0.0, contract_version=1；definitions 随报告输出）：
  mean/min/max_brightness、overexposed_fraction(Y>=250)、underexposed_fraction(Y<=5)、
  contrast(std Y)、dynamic_range(max-min)、histograms(gray/r/g/b 256 counts)、
  laplacian_variance(3x3 内部像素总体方差)、tenengrad(Sobel 内部像素 mean(Gx^2+Gy^2))；
  <3px 两清晰度=0；精确公式：4x4 脉冲 Lap 2225 / Ten 1250；ramp Ten 64
outputs：JSON（schema_version/analysis_version/generated_at/input/definitions/images/summary）
  + CSV（固定列，失败行 error 非空）；原子写；直方图仅 JSON
CLI：python -m anylabeling.services.image_analysis <input>
  --json PATH|- / --csv PATH / --output-dir DIR / --no-histograms / --no-recursive / --extensions / --quiet
  无输出参数→stdout JSON；--json -→stdout 仅 JSON；退出码 0=至少1张成功，1=输入/无可分析/写失败
独立性：仅 NumPy+Pillow；不导入 PyQt6/views/dataset/标注/训练/评估；不写 DB/标注/源图
```

- 改动：新增 `services/image_analysis/`（`metrics.py`、`core.py`、`__main__.py`、`__init__.py`，4 文件 3 类）；新增 `tests/test_image_analysis/test_image_analysis.py` 11 项；用户手册 2.11；设计书 §4.2.8；`开始.md` T28；无 i18n；无 GUI/DB/schema 变更。
- 边界：MVP 无 GUI/菜单/DB 结果集/后台任务/进度/取消；候选扩展（噪声、色偏/白平衡、饱和度、EXIF 报表、分辨率/布局、重复/近重复、BRISQUE/NIQE、按数据集汇总/异常筛选）未授权未实施；阈值固定 250/5；EXIF 仅方向；alpha 丢弃；直方图仅 JSON；CSV 不含直方图；`--json -`+`--output-dir` stdout 仅 JSON、CSV 仍落盘；全失败退出 1。
- 测试：11 项全过（含真实 `icon.png`/`logo.png`/images 41 张、CLI 各模式/退出码/子进程 `-m`、Qt-free 源码与子进程断言）；`tests/test_image_analysis + test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings` **490 passed / 1 failed / 1 skipped / 11 subtests**（既有 font_tokens 基线）；`tests/test_labeling` **556 passed / 4 failed / 54 subtests**（fork.130 基线，本轮无 labeling 改动）。

### 5.27 导出 UI 壳化收尾与控制器（T25，fork.132）

```text
目的地壳（views/labeling/widgets/export_destination_dialog.py + services/export/destination.py）：
  目录型：YOLO/VOC/COCO/DOTA/MOT/MASK/PPOCR/tlabel → 父目录 + 名称（默认 dataset_YYYYMMDD / masks / ppocr_rec|kie）
  文件型（VLM-R1-OVD）：file_mode=True → 父目录 + 文件名（默认 vlm_r1_ovd.jsonl）
    文件已存在：覆盖/重命名/取消；prepare_file_destination 只建父目录/拒绝目录，不预删旧文件；覆盖由写入器截断替换
  非空目录：合并/重命名/取消；导出链路不再出现 shutil.rmtree（MASK/PPOCR 旧覆盖=删目录已移除）
  合并语义：保留无关旧文件；PPOCR 在 controller._reset_ppocr_output 重置自有 Label.txt/rec_gt.txt/ppocr_kie.json，旧 crop_img 保留
控制器（services/export/controller.py，Qt-free）：
  run_converter_export(COCO/MOT/MOTS/ODVG/VLM) / run_yolo_export / run_voc_export / run_dota_export /
  run_mask_export / run_ppocr_export / run_tlabel_export(TlabelExportResult)
  progress / is_cancelled / on_image 回调保持原 QProgressDialog 取值与取消时机
数据准备（services/export/source.py，Qt-free，DB-only）：
  ordered_unique_images / dataset_category_names / dataset_annotation_data / collect_dataset_annotations /
  empty_annotation_data / YOLO 路径映射 / tlabel_source 等
视图（views/labeling/utils/export.py）：
  仅壳（选配置、目的地壳、进度/弹窗/错误）+ ExportThread Qt 适配；旧 helper 以同名 shim 保留
```

- 改动：`services/export/destination.py`（文件模式规则与唯一文件替换）；`views/labeling/widgets/export_destination_dialog.py`（`file_mode`、文件名校验/预览/覆盖/重命名/取消）；`services/export/controller.py`、`source.py` 新增；`views/labeling/utils/export.py` MASK/PPOCR/VLM 改用共享壳、全部写盘循环迁出；i18n +9（3655/ja-ko 1146）。
- 测试：新增 `test_export_controller.py` 12 项（Qt-free 子进程、各循环/回调/取消/错误跟踪、PPOCR 重置、tlabel 汇总、文件目的地规则）与 `test_export_shell_migration.py` 7 项（file_mode 校验/预览/覆盖/取消/重命名、MASK/PPOCR/VLM 共享壳与合并不删目录、视图无 rmtree/旧对话框且 9 处走壳）；`tests/test_utils` 全量 **450 passed / 131 subtests**；导出/控制器/壳/架构/i18n 定向 **167 passed / 6 subtests**。
- 边界：导出不删除目录；合并保留无关旧文件（干净结果用重命名）；PPOCR 旧 crop 不删；VLM 覆盖由写入器截断替换（不预删旧文件，转换器失败时旧文件保留）；VLM 不强制 `.jsonl` 扩展名（默认名保证）；无新 GUI 入口/DB/schema/快捷键变更。

### 5.28 T6 操作员归属核对（fork.132，关闭）

```text
schema：image_file.editor / modified_at（D6；数据集 schema v5 固列；随首个数据集建表即存在，无单独 ALTER）
JSON→DB：author → editor，modified_at 同名；空 author + 有对象 → none；无归属写入不清空已有值（fork.90）
写入：画布保存（annotation_editor）与批量路径（batch_tags 等）统一写/盖章 editor/modified_at
tlabel 导入：annotatedBy → editor，annotatedAt → modified_at
旧 XLABEL JSON 导入/迁移：源 JSON 的 `author` 原值映射到 `editor`、源 `modified_at` 保留（测试中 `author="legacy-author"` 是夹具示例值，表示原值透传，不是固定字面量规则）
证据测试（47 passed）：test_schema / test_annotation_import / test_batch_tags /
  test_json_mode_exit::test_legacy_xlabel_folder_import... / test_label_file_author / test_operator_gate
```

- 结论：T6 的三个验收点（schema、迁移/导入契约、与 JSON 契约一致）均已满足；本轮无代码/schema 变更，仅核对与文档关闭（设计书 §3.4 增“T6 核对”、开始.md T6 完成、讨论稿 stale 更新）。
- 边界：一期仅图片级过渡列；对象级/历史审计为二期 B8；`updated_at` 只作行级时间；schema 资产（讨论稿/`demo.db`/`report.txt`）保持 v5 对应版本。

### 5.29 数据库设计定稿合并与 T4 核对（T1/T4，fork.133；无代码变更）

```text
T1（文档合并，2026-12-29，fork.133）：
  讨论稿：定稿 v1.0（原 v0.22）→ 标题/状态/基线/规模更新为 schema v5（12 表/131 列/3 视图/21 索引）
    §2.7 T32 图级审核/审计实现确认；§3 user_version=5 + platform.db v4 边界；§4.1 增评估 3 表 + image_state_audit
    §5.3 补 content_sha256/state；§5.10 image_state_audit；§7 图级审核/归属行；§11 T4 实际实现
    §15.4/§16 资产时点与 v1.0 记录
  资产：schema.sql 与 schema.py 的表/列/视图逐项一致（T1 脚本核对）；demo.db/queries.sql/report.txt/ER 明确为 v0.13 历史快照
  设计书 v2.18：§5 标明“目标模型 vs 当前落地”；新增 §5.4 落地库结构 / §5.5 导入契约 / §5.6 训练/评估契约 / §5.7 迁移验证边界；§6.6 增 T4 核对；§4.2.3 迁移方案标为已实施
  结构报告：本节 §5.29 合并摘要；§5.12/§5.15/§5.17/§10 等既有数据流交叉引用
T4（训练/评估导出，核对关闭，fork.133）：
  DB 源为训练窗口默认来源；services/training/dataset/source.py + readers/database.py 只读 xanylabeling.db；
  view.py::build_database_training_view 直接写 YOLO（`views/<task>/db_<sha1(dataset.uuid+task)[:10]>/` 下 `images/<split>` + `labels/<split>` + `data.yaml`（图片按 basename 去重链接/复制，非按 uuid 分目录）、`class_map.yaml`、`source.json` 指纹复用、缺失图拒绝）
  训练窗口 TrainingFrameworkController 适配器：Ultralytics + RF-DETR；模型导出格式 export_formats（T21：14/ONNX）
  评估：只读当前数据集库真值 + evaluation_* 三表；外部 CSV（T30）；不写标注/导出/训练
  验收：训练对话框可物化/导出并启动训练；DB→目标框架数据集无 JSON 中间；其他框架可按适配器接入
  边界：远程训练包 zip/runner 与 DatasetExportService 命名属 §6.6 后续方向；RF-DETR 自有数据页；T12 当时未做（后续 fork.134 方案 B、fork.137 2A 已落地，见 §5.30/§5.32）
```

- 改动：仅文档/版本（`docs/dev/数据库设计-讨论稿.md`、`docs/dev/工业机器视觉数据平台-设计书.md`、`docs/开始.md`、本报告、CHANGELOG、app_info）；无 Python/测试/schema/i18n 变更；应用文件 615/测试 261/类 950 唯一 867/services 345、i18n 3655/1146 均不变。
- 验证：schema 资产与代码逐项一致（`schema.sql` vs `schema.py`：12 表/131 列/3 视图相等）；T4 定向 `test_db_dataset + test_export_selector + test_rfdetr_dialog + test_dialog + test_training_window + test_training_window_lineage` **102 passed / 1 failed**；唯一失败 `test_dialog.py::test_data_tab_loads_a_dataset_and_exposes_the_mapping` 已在 `feeebcf` 基线 worktree 复现同失败（既有基线）；T1 文档链接核对见文末；`app.py version` → `4.3.2+fork.133`；未跑真实训练/导出/真实桌面/`black`/`flake8`（本轮无代码变更）。
- T1 验收：讨论稿已定稿并合并入设计书 §5.4–§5.7 与本报告 §5.29；`schema.py`/`schema.sql`/设计书/报告对 12 表/131 列/3 视图、schema v5 迁移、T6 归属、T32 triage/audit、导入契约、训练/评估契约表述一致；`开始.md` 文档清单已更新（设计书 v2.18、讨论稿定稿并入、阅读顺序）。边界：`demo.db`/`queries.sql`/`report.txt`/ER 图仍为 v0.13 快照，不作为 v5 验收；目标 §5 模型未落地表（asset/annotation_revision/dataset_item/train_class/label_mapping/lifecycle_audit 等）不得当作现有能力。
- T4 验收：训练对话框可物化数据集并启动训练；DB→YOLO 物化无 JSON 中间；适配器可接入 Ultralytics/RF-DETR；Ultralytics det/seg/obb/pose 渲染与窗口导出/启动测试覆盖；评估数据契约已核对。边界：远程训练包/runner、DatasetExportService 命名、RF-DETR 物化/数据页、T12 未纳入本期 T4。

### 5.30 多窗口数据集（T12 方案 B MVP，fork.134；2A 见 §5.32）

```text
T12 方案 B（用户 2026-12-29 批准分步 MVP）：
  入口：文件 → 新建窗口（New Window）→ 新 MainWindow（默认空数据集）
  每窗口独立：LabelingWidget/DB 连接/当前图/文件表选择/筛选/撤销/对比视图；标题“应用名 — 数据集名”
  同数据集互斥（fork.134 MVP 当时行为；fork.137 2A 已改为一写多读，见 §5.32）：WindowManager 记录 dataset root → window；第二窗口被带到已有窗口 + 状态提示，不建第二连接
    切换数据集/关闭数据集/关闭窗口释放归属；同窗口重复打开允许
  全局状态：快捷键/字体等设置保存后经 broadcast_settings 应用到其他窗口；
    主题配置/勾选同步（视觉仍重启生效）；操作员会话进程级共享（既有订阅同步）；
    语言重启生效；最近文件/布局/选择/撤销为每窗口本地
  启动副作用：仅首个主窗口触发 30 天提醒/更新检查（新窗口 skip_triage_reminder=True，不建第二 UpdateController）
  T23 边界：关闭非最后主窗口不触发训练退出确认/关闭；最后主窗口关闭才执行两阶段确认/关闭训练窗口
  关闭一个窗口保留其他窗口与数据集；最后一个主窗口关闭才退出应用
  文件：views/window_manager.py（新增）；mainwindow.py（新建窗口动作/open_new_window/标题/注销）；
    file_session.py（归属守卫/claim/release）；label_widget.py（T23 仅最后窗口）；workspace.py（设置广播）；
    appearance.py（主题同步）；i18n +3（3658/ja-ko 1149）
  测试：test_labeling/test_multi_window.py 8 项；T23 test_training_sessions.py 30 回归；file_table 64 回归
  边界（fork.134 当时；其中同数据集只读打开/跨窗口刷新已于 fork.137 2A 实现）：当时同一数据集两窗口并发/一致未开放、写冲突提示、跨窗口拖拽/标签同步、
    每窗口操作员会话、多进程同库写入；T23 训练窗口仍共享宿主当前 DB
```

- **改动**：新增 1 个应用文件 `views/window_manager.py`（fork.134 时 221 行；fork.137 2A 后当前 **315** 行、`WindowManager` 类 245 行/18 方法）与 1 个测试文件 `tests/test_labeling/test_multi_window.py`（8 项）；修改 `views/mainwindow.py`、`views/labeling/file_session.py`、`views/labeling/label_widget.py`、`views/labeling/widgets/workspace.py`、`views/labeling/appearance.py`；i18n 新增 3 条中文（四语言总数 3658、ja/ko 1149）；版本 `4.3.2+fork.134`。
- **测试**：新增 `test_multi_window.py` 8 项通过（新建窗口/独立视图；两窗口不同数据集独立 DB 连接与写入隔离；同数据集互斥与释放后重开；关闭一个窗口保留另一窗口/数据集；快捷键同步；主题勾选/配置同步；操作员登录/退出同步；非最后窗口不触发 T23、最后窗口才触发）；`test_auto_training/test_training_sessions.py` 30 passed；`test_labeling/test_file_table.py` 64 passed；全量 `tests/test_labeling` 分 4 块并行：**564 passed / 4 failed / 54 subtests passed**（`test_upload_shape_attributes.py` 1 failed + 2 subtests 与 `test_optional_qtmultimedia.py` 1 failed，均已在 `7c723c7` 基线 worktree 复现同失败）；其他套件 i18n+architecture+settings+widgets：215 passed / 1 skipped / 1 failed（`test_font_tokens` 139>136，HEAD 已 139，T12 未新增 `font-size`）。
- **验收映射（方案 B）**：多窗口打开**不同**数据集、独立数据库连接/视图状态、关闭/切换、同数据集互斥、全局状态（快捷键/主题/操作员会话）同步均有测试覆盖；原 T12 验收中“同一数据集可在两个窗口打开且数据一致、写入互不覆盖”属下一阶段，未在本期实现/宣称。
- **边界（fork.134 时）**：数据集归属只对本应用主窗口生效；手动打开 DB/只读工具不受该 UI 守卫（仍受 SQLite 锁约束）；同数据集并发/写冲突、跨窗口实时刷新/统计、每窗口操作员会话、多进程同时写未做；训练窗口仍共享宿主当前 DB；真实桌面双窗口/多显示器未自动化验证。**fork.137 2A 增补**：同数据集只读查看/刷新/接管已落地（§5.32）；双写/乐观并发/冲突提示仍属 2B。

### 5.31 RF-DETR 真实环境验证（T16，fork.135；CPU，部分完成）

```text
环境：独立 venv E:\dev-GitHub\.venvs\rfdetr-t16（Python 3.10）
  rfdetr 1.12.1 / torch 2.6.0+cpu / torchvision 0.21.0 / transformers 5.1.0
  pytorch_lightning 2.6.6 / torchmetrics 1.8.2；无 NVIDIA GPU（cuda=False）
  本机 Windows 页面文件 800MB，可用提交内存约 3.6–4.3GB
兼容性发现：
  rfdetr 1.12.1 + transformers 5.20.2 → ImportError: BackboneConfigMixin
  transformers 5.1.x 要求 torch>=2.4/运行时需 2.6；torch 2.4.1 被禁用
  rfdetr 最新 1.14.2 需 Python>=3.11/torch>=2.5；项目契约按 1.12.1 验证
数据：合成 YOLO-Seg 2 类（red_box/blue_box）、train 8/val 2、256×256、data.yaml
  （RF-DETR 仍不物化 DB 训练视图＝T19 缺口；DB 源与 COCO 源未验证）
训练（直接 RF-DETR，同 worker 参数 + CPU 默认）：
  res=144 batch=1 epochs=1 num_workers=0 multi_scale=False eval_batch_size=1
  16.8s；val/mAP_50=0.500、val/mAP_50_95=0.451
  val/segm_mAP_50=0.500、val/segm_mAP_50_95=0.470
  checkpoint_best_regular.pth / checkpoint_best_total.pth 126.4MB；last.ckpt 378.9MB
应用 worker/manager：
  probe → environment_detected（CPU、rfdetr 1.12.1、torch 2.6.0+cpu）
  manager 启动真实 worker：训练/验证完成、写 best_regular；
  保存完整 last.ckpt（约 379MB）时 MemoryError/`unexpected pos`，未收到 training_completed
  res 120 同样；res 96 与一次直接 worker 运行在提交内存压力下访问冲突退出
  → 本机页面文件/提交内存限制；GPU 或更大页面文件环境待复验
CPU 默认（fork.135，worker.py）：
  CPU-only/auto 无加速器：num_workers=0、multi_scale=False、eval_batch_size=1
  显式传参覆盖；GPU/MPS 保持 RF-DETR 默认；test_rfdetr.py +3 → 15 passed
导出/注册/推理：
  worker export from checkpoint_best_total.pth → rfdetr-seg-nano.onnx 123.1MB
  ONNX 静态 input [1,3,144,144]；dets [1,100,4] / labels [1,100,3] / masks [1,100,36,36]
  create_rfdetr_auto_labeling_config → rfdetr_seg、0 基 classes、相对 model_path、无 input_width/height
  RFDETR 适配器加载（safe_check_model 子进程校验 + .validated）成功
  真实推理 val_00.png：blue_box 0.684（28 点多边形）；res192 导出时 blue_box 0.625（12 点）
  1 epoch 合成数据默认 0.5 阈值下未检出 red_box（训练不足）
未验证：GPU/CUDA、Detect 真实训练、多 epoch/真实数据质量、DB 物化源（T19）、COCO 源、
  manager/worker 完整 training_completed（本机内存受限）
```

- **改动**：`services/auto_training/rfdetr/worker.py`（CPU-only 默认 `num_workers=0`/`multi_scale=False`/`eval_batch_size=1`；显式参数可覆盖；`_cpu_only_training` 检测 CUDA/MPS）；`tests/test_auto_training/test_rfdetr.py` +3（CPU 默认、显式覆盖、加速器保持框架默认）；版本 `4.3.2+fork.135`；无新增应用/测试文件，计数不变（616/262/951·868/345）。
- **验证**：`test_rfdetr.py` 15 passed；定向回归 `test_rfdetr + test_rfdetr_dialog + test_rfdetr_export + test_training_window + test_training_sessions + test_architecture` **79 passed**；真实环境证据见上（venv、worker probe、直接训练、worker export、ONNX 静态形状、注册与真实推理）；未跑 GPU、Detect、多 epoch、DB/COCO 源、`black`/`flake8`。
- **T16 状态**：不关闭为“完整验收”——CPU 真实链路（训练核心/验证/最佳权重、导出、注册、自动标注推理）已验证；`RFDETRTrainingManager` 完整 `training_completed` 受本机页面文件限制，GPU/DB 源/Detect/多 epoch 待复验；T19 DB 源物化缺口保持。
- **发现/建议**：RF-DETR 环境需固定兼容组合（本次 rfdetr 1.12.1 + torch 2.6.0+cpu + transformers 5.1.0）；GPU 环境或至少更大页面文件（/足够提交内存）重跑 manager 全链路；若要 CPU 完整训练，需进一步降低检查点/优化器状态内存或允许跳过 full-state checkpoint（未在本批改 RF-DETR/框架行为）。

### 5.32 T12 第二阶段 2A（同数据集只读副窗口 + 接管编辑 + 刷新，fork.137）

- **范围与决策**：用户 2026-12-29 确认“先 A 再 B”。2A 采用**单写者 + 只读副窗口 + 显式接管编辑 + 刷新**：同一数据集可在多窗口打开（一写多读），只读窗口数据随写者刷新、写入口在界面与数据层双重拦截；写者单一，故无并发写/丢写。2B（双写 + 图片级乐观并发 + 冲突提示 + 数据集级/批量独占锁）未开始，不宣称双写能力。
- **归属与模式**：`WindowManager` 由“数据集→独占窗口”扩为“写者 + 读者列表 + 窗口模式”；`claim_dataset` 仍只设写者（首个窗口），`add_reader` 注册只读窗口，`set_writer` 转移写者（旧写者降级读者），`release_dataset` 释放角色，`dataset_mode` 查询；`unregister_window` 释放；写者关闭后读者保持只读、不自动升级；读者切到无人拥有的数据集会成为写者。
- **只读打开与门禁**：`FileSession._open_dataset_for_folder` 对他人拥有的数据集以 `DatasetDatabase.open(read_only=True)` 打开并注册读者（不建第二写连接）；`host.dataset_read_only` 标识模式。新增 `views/labeling/operator/read_only.py`（`ReadOnlyGate`）：禁用写向 QAction、`upload_*`、画布只读、标签/类别/标签库编辑、审核单选，并配合 `OperatorGate`（只读窗口登录也不解锁）；文件表右键写项与写方法、`AnnotationEditor.save_labels`/`save_database_labels`、`FileSession` 保存/删除/回收站/移动/导入/上传/外部打开/收件箱/项目/新建/数据集中心、自动标注单图/批量（`run_prediction`/`run_vl_prediction`/`on_segment_everything_clicked`/`run_all_images`）、评估运行/CSV 导入/用于自动标注等均有直接只读守卫。`FileListController` 新增 `_read_only_blocked` 并在写方法/右键菜单生效；`AutoLabelingWidget`/`EvaluationPanel` 加 `TR_CONTEXT` 与只读状态；`sync_review_controls` 只读时禁用单选。
- **刷新**：`DatasetDatabase.data_version()` 读取 `PRAGMA data_version`；`MainWindow` 为只读窗口安装 1 秒 `QTimer`，窗口激活时检测写者提交（跳过搜索框聚焦/弹出菜单），变化时调用 `FileSession.refresh_dataset(automatic=True)`；`文件 → 刷新数据集` 可手动刷新（只读/写者均可；写者有未保存修改时走 `may_continue`）。刷新重读文件表/类别/统计/标签库/评估面板并保留当前图与搜索词；当前图被移动/回收时选首个匹配行或清空。写者不轮询；2A 仅同进程多窗口。
- **接管编辑**：`FileSession.take_over_editing`（`文件 → 接管编辑`）：旧写者有训练/评估进行时拒绝；否则调用旧写者 `may_continue`（保存/放弃/取消；放弃后清 dirty 并由重载丢弃）；先以读写连接打开本窗口，再 `set_writer` 转移写者并让旧写者以只读连接重开；失败走回滚（写者还原旧窗口、本窗口回只读）；旧写者关闭后直接接管。两端标题/动作/只读轮询/状态同步，旧写者标题追加 `[只读]`（`DocumentStatus._window_title` + `MainWindow`）；只读窗口数据集 chip 禁用、最近菜单禁用、`Refresh Dataset`/`Take Over Editing` 动作由 `_update_dataset_chip` 同步；`ReadOnlyGate.restore()` 在离开只读时恢复动作，再由 `OperatorGate` 重新计算。
- **T23 边界**：训练窗口仍为应用级 `TrainingSessionRegistry`；只读窗口可查看/启动训练（只读 DB 源）与导出；旧写者存在进行中训练/评估时禁止接管；空闲训练窗口不自动迁移、仍共享宿主当前 DB。
- **i18n**：+15（`LabelingWidget`：只读提示/刷新/接管/失败/只读模式/`Read-only`；`MainWindow`：`Refresh Dataset`/`Reload the current dataset from disk`/`Take Over Editing`/`Make this read-only window the dataset editor`/`Read-only`/新窗口 tooltip），四语言 3673、ja/ko 1164 unfinished（`.ts` 追加新条目并 `compile_languages.py --no-resources` 重编 `.qm`，未重建旧 `.ts`）。
- **测试**：`tests/test_labeling/test_multi_window.py` 10 项（同数据集只读打开与写入口/登录/自动标注/评估/回收站/标签门禁；按需+轮询刷新与当前图/搜索保留；接管取消/训练忙碌/放弃 dirty 成功/回接管；读者切换数据集保持原写者；写者关闭后读者保持只读并可接管）；i18n 18 项；file_table+browse+operator **82 passed**；triage+delete+image_tags+label_manager **69 passed / 2 subtests**；training_sessions+auto_labeling_finish **33 passed**；`test_app_info` 2 passed。
- **验证记录**：`tests/test_labeling` 全量 **566 passed / 4 failed / 54 subtests passed**（10 分 24 秒；失败与 fork.134 基线一致：`test_upload_shape_attributes` 1 failed + 2 subtests、`test_optional_qtmultimedia` 1 failed；较基线 564 增加 2 项即 `test_multi_window` 8→10）；i18n+architecture+app_info **26 passed**；`tests/test_dataset_db` **264 passed**；`app.py version` → `4.3.2+fork.137`；`git diff --check`、`compileall` 通过；`translation_scan` 0 未解析、四语言 0 缺失条目；报告 **480 个本地链接** 0 断链；全量运行后仅微调 `ReadOnlyGate.restore`（`save`/`delete_file` 交给 `DocumentStatus` 管理），调整后 `test_multi_window` 10 + file_table/browse/operator/delete 89 passed；未做真实桌面双窗口/多显示器/目视、多进程同库写、`black`/`flake8`。
- **边界（2B/后续，未实现）**：两窗口同时写；图片级/对象级乐观并发与冲突提示；数据集级/批量独占锁；跨窗口实时事件/增量刷新；自动升级写者；每窗口独立操作员会话；跨窗口拖拽/标签；多实例（多进程）同库写；真实桌面目视。

### 5.33 评估准备下沉 Qt-free（T35，2026-12-29；纯内部同行为迁移，不升 fork 版本）

用户确认 T35“这个要做，现在就动手实施”（开始.md T35）。本批只做 T35 核心必做范围：把 `run_evaluation()` 的读库真值、组 tasks/params、snapshot hash 与 `create_run` 移出 QWidget 面板到 `services/evaluation/`，**独立评估门面/CLI 与后台线程化未做**（独立门面留待用户确认输入/输出契约后另议，后台线程化按 T35 判据③默认保持同线程执行）。

```text
EvaluationPanel.run_evaluation()（evaluation_panel.py:974-1049，共 76 行；原 113 行）
  ─► 前置 UI 守卫不变：只读窗口 dataset_read_only / store 为空 / 外部 CSV 源 /
       外部导入进行中 / _worker 非空 / repository 为空 / 未选模型 / scope 空
  ─► path_to_id = self._path_to_id() 并同步面板缓存 self._path_to_id_cache、self._id_to_path（保留原顺序与副作用）
  ─► 调 services/evaluation/preparation.py::prepare_model_run(repository, self.store, paths=..., path_to_id=..., model_key=..., config=..., conf=float(spin.value()), app_version=...)（同线程、复用面板 self.store）
       ├─ 逐 path 按 normcase(abspath(path)) 查 image_id（查不到跳过）→ repository.load_annotation(image_id)
       │    └─ 单图读取异常记入 load_errors 并 continue（不中断其它图）
       ├─ 组 tasks / annotations / rows（与旧代码字段逐项一致；rows 用 updated_at="" + object_count=len(shapes)）
       ├─ not tasks → 抛 NoMatchingEvaluationImagesError（带 load_errors，不调 create_run、不写任何行）
       ├─ params = {"conf": conf, "iou": iou_threshold or nms_threshold or iou}（优先级与旧代码一致；删除原未使用的死局部 task_for_type 计算）
       ├─ snapshot = snapshot.snapshot_hash(rows, annotations)（直接调用共享服务函数）
       └─ store.create_run(..., match_params={"match_iou": 0.5, "tn_scope": "image"}, ...)（原参数原样传入；异常原样抛出）
  ─► 面板按异常类型映射原有翻译文案（0 新增文案，.ts/.qm 不动）：
       NoMatchingEvaluationImagesError → tr("No matching dataset images were found.")
       其它 Exception（建 run/snapshot 失败） → tr("Could not start evaluation: %s") % exc
  ─► 成功后设 progress 范围/值/可见、状态栏 tr("Evaluating…")，并调 self._controller.start(store=self.store, run_id=..., config=..., tasks=prepared.tasks, params=prepared.params, id_to_path=path_to_id, match_iou=0.5) 与 _sync_controls()
```

- **新增文件**：`services/evaluation/preparation.py`（142 行，Qt-free；`NoMatchingEvaluationImagesError` 8 行、`PreparedModelRun` dataclass 12 行、`prepare_model_run` 59–142 共 84 行）；`tests/test_evaluation/test_preparation.py`（10 个测试函数、参数化后 **14** 个用例）。
- **修改文件**：`views/labeling/widgets/evaluation_panel.py`（文件 1372→**1336** 行、`EvaluationPanel` 类 1317→**1280** 行/仍 66 方法；模块级 `_snapshot_hash` 薄包装按测试约定保留，`services/evaluation/__init__.py` 导出表未改）。`services/` 文件数 345→**346**（仍 **0 Qt / 0 views**）；`graph3` 实测非生成文件 **618**、有内部依赖文件 **448**、SCC 在 T35 时为 6 个/16 文件/最大 4（`preparation.py` 不在环内；T38 后为 **6 个/15 文件/最大 3**，见 §5.34）；`services/evaluation` 7 个 `.py` 共 **2756** 行。
- **行为/接口与版本判定**：数据库 schema v5 不变，评估三表字段与 `match_params` 不变；GT 仍只读库内已保存标注、不写标注/JSON；外部 CSV Source 与互斥守卫、只读窗口守卫、错误文案与进度参数均不变；`EvaluationPanel.run_evaluation()` 公开签名不变，调用方无需适配。按 `开始.md` §八.3 属**不改变外部可观察行为的纯内部重构，不升级 fork 版本号**（保持 `4.3.2+fork.137`），按 §八.8 仅本地提交、不自动 push。
- **已知边界**：`EvaluationStore` 实例仍由面板在 `_refresh_dataset()` 构造并传给服务，且准备仍在调用方（GUI）线程同步执行——因此把 SQL/组包/快照/建库细节剥出了 View、可用 Qt-free 单测直接覆盖，但**大库准备阶段的 GUI 线程耗时并未因本次迁移而减少**（线程化需先定“线程内自开只读 DB 连接”与取消规则，另行确认）；每图 `load_annotation` 失败原先在循环里瞬态写入的 `status_label` 最终会被各出口覆盖，服务改为收集到 `load_errors`/`NoMatchingEvaluationImagesError.load_errors` 返回，最终可见状态文案与旧代码一致，且 `load_errors` 可供诊断/测试读取。

### 5.34 T38 解 `triage→repository` 依赖环与 SCC 棘轮测试（2026-12-30；纯内部解耦，不升 fork 版本）

用户指令：“T38 出小方案并实施”，并要求“把本地这几个提交 push”。范围仅按 T38 待办判据：切断 `triage → repository` 模块引用、保留 `repository → triage` 内容状态同步单向边、提醒行为不变、加环不增长棘轮测试。**未顺手改 `repository.py` 的 `from . import triage` 包导入形式**（最小必要原则）。

- **小方案与实现（仅改 1 个产品文件 + 1 个测试文件）**：实测 `triage.py` 全文件对 `repository` 模块的 import 只有 `inbox_reminder` 函数内的 1 处延迟 import，而 `reminder_summary`/`unresolved_reminders` 对该对象只读 `.db`、`.dataset_id` 与 `_has_image_state`（经 `_has_state_column` 读取）：
  - `triage.py` 新增私有 frozen dataclass `_ReminderReadContext`（`db`/`dataset_id`/`_has_image_state` 三字段）与 `from dataclasses import dataclass`、`from .errors import DatasetNotFoundError`（`errors.py` 零内部 import，不新增依赖边）。
  - `inbox_reminder` 删除 `from .repository import DatasetRepository` 与 `DatasetRepository(database)` 构造，改为直接用已只读打开的 `database` 执行与 `DatasetRepository.__init__` 完全相同的 `SELECT id FROM dataset ORDER BY id LIMIT 1`（空表抛 `DatasetNotFoundError("dataset table has no row")`）和 `database.has_column("image_file", "state")` 组装 `_ReminderReadContext`，再调 `reminder_summary(read_ctx, ...)`。`triage.py` 由 1021→**1044** 行，AST 扫描 `import repository` 次数为 **0**。
  - `tests/test_architecture/test_import_cycles.py`（自包含 AST 模块 import 图 + Tarjan SCC，`@lru_cache` 缓存一次图结果，不依赖 gitignore 的 `temporary/` 脚本；`graph3` 同口径含函数内延迟 import）：① `triage.py` 禁止任何 `repository` import（含懒加载）；② `repository` 与 `triage` 不处于同一 SCC；③ 全局 SCC 棘轮（`count<=6`、`max_size<=3`、`files<=15`，实测当前即为 6/`[3,3,3,2,2,2]`/15 文件）及 `label_widget` 不入环。
- **依赖环实测变化**：`graph3.py` 原脚本实测：`triage` 退出所有 SCC；SCC 仍为 **6 个**但大小列表由 `[4,3,3,2,2,2]` 降为 **`[3,3,3,2,2,2]`**，SCC 总文件 **16→15**、最大分量 **4→3**。残余 `{__init__,importer,repository}` 3 文件环是 `__init__` 聚合导出与 `repository` 的 `from . import triage` 在 `graph3` 规则下产生父包边所致（精确边：`dataset→importer`、`dataset→repository`、`importer→repository`、`repository→dataset`），纯模块对 `repository↔triage` 已不存在。`services/` 仍 **346** 个 `.py`（0 Qt/0 views）；`tests/` `.py` **263→264**；非生成 AST 类 **954/871→955/872**（仅 +`_ReminderReadContext`）。
- **行为与版本判定**：30 天提醒返回字典、`immutable=True`/`fallback_writable=False` 只读打开、不物化/不登记/不改 mtime、v4 不迁移、空表/坏库 `error` 字符串均保持原值（`test_dataset_db` 全量 264 项含上述边界全过）；无 UI/翻译/文案/schema 变化。按 `开始.md` §八.3 为**纯后端内部解耦不升 fork 版本**（保持 `4.3.2+fork.137`）；按 §八.8 本为本地提交，但用户本次**明确指令把本地几个提交一并 push**，故本地验证提交后普通 push 到 `origin/main`（禁止 force push）。
- **验证与边界**：实测记录见 §16 T38 条目；首轮新写测试脚本曾误在循环内写 `del path_to_mod` 导致 2 项自身 `UnboundLocalError`（同轮产品相关 271 项通过），删除多余代码并加 `@lru_cache` 复跑全绿，已如实报告。**未执行**：全仓 pytest、真实桌面 30 天弹窗目视（离屏提醒 UI 测试已覆盖）。

### 5.35 T34：`LabelingWidget` 改继承 `QWidget`（fork.138，2026-12-30）

用户确认：“单独实施 T34”，`__init__` 选方案 ① `super().__init__(parent)`。属继承基类与公开方法面契约变化，按 `开始.md` §八.3 **升一次 fork 版本至 `4.3.2+fork.138`**，并按 §八.8 验证、提交后**自动普通 push** 到 `origin/main`。

- **代码改动（仅 `label_widget.py` 3 行 + `app_info.py` 版本）**：
  - `label_widget.py:108`：`class LabelingWidget(LabelDialog):` → `class LabelingWidget(QtWidgets.QWidget):`（`QtWidgets` 在 `:7` 已导入）。
  - `:221`：`super(LabelDialog, self).__init__()` → `super().__init__(parent)`（标准 Qt 父对象初始化；原写法跳过 `LabelDialog.__init__` 且无参调 `QDialog.__init__`）。
  - `:1694`：`super(LabelingWidget, self).keyPressEvent(event)` → `super().keyPressEvent(event)`（旧 MRO 下指向 `LabelDialog.keyPressEvent`——其 `Delete` 分支因 `label_widget.py` 无 `linking_list` 而不转发 super 直接吞事件；现在直达 `QWidget.keyPressEvent` 正常 `ignore`）。
  - `:1606` `return super().eventFilter(obj, event)` 原本已是新式 `super()`，基类改变后自动解析到 `QWidget.eventFilter`，无需改文本。
  - `LabelDialog` import 保留（`:236` 仍创建 `self.label_dialog = LabelDialog(...)` 子对话框实例）；`label_widget.py` 全文 `LabelDialog` 仅剩 L55 import、L236 子对话框构造与 L1274 docstring 说明，`super(LabelDialog` 为 0。
- **接口/兼容性影响（本次升版的直接原因）**：`LabelingWidget` 不再是 `LabelDialog` 或 `QDialog` 子类，`QDialog` 的 `exec/accept/reject` 与原先从 `LabelDialog` 继承来的 **41 个未覆写方法**（`pop_up`、`validate` 等）不再出现在 `LabelingWidget` 实例上；`self.label_dialog` 子对话框的 `pop_up`/`validate` 等能力不受影响。调用方若曾错误依赖 `isinstance(lw, QDialog)` 或调用泄漏方法需改为使用 `lw.label_dialog`（实施前全仓 grep/AST 检查未发现此类生产调用）。用户可见操作、快捷键默认值、菜单文案、i18n、DB schema、画布绘制均未改动。
- **测试夹具装配契约记录（本次实测确认）**：`LabelingWidget.menu()`（`label_widget.py:446`）按既有装配约定访问 `self.parent.parent.menuBar()`，因此 `LW` 的构造 `parent` 必须是 `LabelingWrapper`、且 wrapper 的 `parent` 必须是带 `menuBar()` 的主窗口对象（不能传裸 `QWidget`/`None`）；新测试用轻量 `QMainWindow + LabelingWrapper` 满足该契约。
- **新增测试**：`tests/test_labeling/test_labeling_widget_qwidget_base.py` 5 项（MRO 断言、`41` 类泄漏方法/`QDialog` 接口不存在而 `label_dialog` 子实例完好、`super().__init__(parent)` 后立即 `parentWidget() is parent` 且无需等 layout reparent、Esc 笔刷/标签取消分支与非 Esc/Delete 走新 `super` 行为、`LabelingWrapper` 关闭事件转发）。
- **验证摘要（完整命令与基线对比见 §16 与文末）**：新增测试 5 passed；定向 `test_delete_shortcuts`/`test_mainwindow_state`/`test_operator_gate`/`test_annotation_undo`/`test_label_widget_brush_mode`/`test_training_sessions`/`test_multi_window`/`test_xalp_project`/架构/i18n/schema 守卫全绿；全量 `test_labeling` 分 4 块合并 **571 passed / 4 failed / 54 subtests passed**——正好是 fork.137 基线 `566 + 5 新增 = 571`，4 个失败与既有基线文件 `test_upload_shape_attributes`（3 计）和 `test_optional_qtmultimedia`（1 计）完全一致，**0 新增回归**。`test_auto_labeling/test_layout.py` 经 `HEAD` 基线 worktree 实测存在同样的 1 项 AMG 失败与另一项挂起（且 `sys.modules` 证明它不加载 `label_widget`），与本批无关。

### 5.36 绘制管线漏导入缺陷修复（fork.139，2026-12-30）

- **用户报告的崩溃**：多边形绘制时（开启“绘制时填充”`fill_drawing()`、已有 ≥2 个顶点）在 `paintEvent → _paint_canvas → CanvasRenderer.paint_canvas` 抛 `NameError: name 'copy' is not defined`（`canvas_renderer.py:195`），导致绘制过程报错崩溃。
- **根因**：fork.112 阶段 4（提交 `66d9773`）从 `canvas.py` 抽出 `CanvasRenderer` 和 `BrushEditTool` 时，`canvas.py` 原本有 `import copy` 而 `canvas_renderer.py` 只写了 `import math`，漏掉了模块级 `import copy`（`__getattr__` 只代理 `self.host` 属性，代理不了模块全局名 `copy`）。四边形填充预览（`:206`）同样受影响。
- **AST 同源扫描发现并同批修复**：对全部 `canvas*.py` 做模块全局名静态扫描，发现同一拆分批次的 `canvas_brush.py:998` `_paint_brush_overlays` 在绘制 `difficult=True` 的笔刷编辑掩膜轮廓时使用 `Qt.PenStyle.DashLine` 但漏了 `from PyQt6.QtCore import Qt`（同样会触发 `paintEvent` `NameError`）。对全部 `canvas*.py` 复扫后未再发现未定义模块全局名。
- **改动（2 行 import，零行为副作用）**：`canvas_renderer.py` 顶部补 `import copy`；`canvas_brush.py` 顶部补 `from PyQt6.QtCore import Qt`。不改 `CanvasRenderer` 的 `__getattr__` 委托机制，不改任何绘制顺序/颜色/几何逻辑。
- **版本与回归测试**：缺陷修复属用户可观察行为修复，按 §八.3 升版一次至 **`4.3.2+fork.139`**。新增 `tests/test_canvas/test_paint_missing_imports.py` 3 项（真实 `Canvas` 走 `canvas._paint_canvas(QPaintEvent)` 验证多边形填充预览浅拷贝形状含 `line[1]` 光标顶点且原 `current` 不变、四边形 3+1 顶点预览闭合填充、笔刷 `difficult=True` 虚线轮廓绘制后 `painter.pen().style() == DashLine`）；修复前 3 项均精确复现对应 `NameError`（红），修复后 3 项全过（绿）。

### 5.37 T36：数据集维护用例服务化（fork.139，2026-12-30）

- **目标与边界**：把分散在 `TrashDialog`、`DatasetCenterWindow`、`FileListController`、`FileSession` 中的 FS+DB/注册表多步维护操作下沉到 Qt-free `anylabeling/services/dataset/maintenance.py`（999 行；0 Qt/0 views，不依赖 QWidget/host）。标准库 `sqlite3` 只能保证单库事务、`shutil` 只保证单次文件操作，无法提供跨 NTFS + `xanylabeling.db` + `platform.db` 的原子事务，因此服务采用“原子 DB 事务（`repository.db.transaction()`）+ 可逆同盘暂存（`shutil.move` 到 staging 目录）+ 失败补偿移回”的组合不变量。
- **守卫协议**：`MaintenanceGuard`（纯 frozen dataclass，无 Qt）在每个公开入口第一步 `check()`：只读抛 `MaintenanceError(code="read_only")`、需登录而 `operator_id is None` 抛 `"login_required"`、需二次认证而未完成抛 `"reauth_required"`、目标根命中 `open_dataset_roots` 抛 `"dataset_open"`。视图同时保留原 `_read_only_blocked()`/`_ensure_operator()`/`_require_login()` 与确认弹窗以保留状态栏提示、登录框与返回类型。回收站恢复/purge 在服务内硬编码 `require_login=True`（调用方传默认匿名 guard 也拒绝，彻底堵住数据集中心 `_open_trash` 未登录写绕过）。
- **核心事务流与不变量**：
  1. **移入回收站**：`move_images_to_trash_fs` / `move_one_image_to_trash_fs` — 去重、`_is_within` 规范化越界预检（修掉 `../` 触发未捕获 `DatasetFormatError` 崩溃）、`find_image` 入保护、`mkdir` 用 `_mkdirs_tracked` 放进 try（权限失败仅失败当前项不中断批次）、`shutil.move` 到 `.trash/<id>/` + `with db.transaction(): delete_image`（检查 False 返回值），失败 `_move_back` 补偿移回并 `_rmdir_quiet` 清理新建空目录；源 legacy `.json` 不动（fork.118）。`FileSession` 用返回的 `moved_paths` 算 `removed_before`（修复失败项误入 `seen` 导致的光标错位），保留二元组与 fork.93 邻居回落。
  2. **恢复**：`restore_trash_items` — 预检 `source`/`target` 冲突返回 `trash_file_missing`/`target_exists` 代码，`mkdir`+移动+`db.transaction()` 内 `restore_image`（检查返回值）任一失败移回原位并清理新建空目录，成功后 `rmdir` 空 `.trash/<id>`。
  3. **彻底删除/清空**：`purge_trash_items` — 先把每项 `.trash/<id>` 目录 `shutil.move` 到 `.trash/.purge-staging-<uuid>/<id>` 暂存（同盘可逆），在单条 `db.transaction()` 内 `purge_image`；返回 False 或异常则事务回滚并把暂存目录移回原 `.trash/<id>`（不再出现旧实现“先删 DB 行再 `ignore_errors` 删目录”导致的丢行留孤儿文件）；提交后删除暂存副本（残留也仅是 DB 不引用的临时目录）。可选 `backup=True` 时先 `backup_dataset_db`，备份失败抛 `code="backup_failed"` 且零 FS/DB 写入。
  4. **移动/移出**：`move_dataset_images` — 同名/目标文件或目标 `.json` 已存在抛/返回 `target_exists`（不覆盖）；移图片与 legacy sidecar（由视图传 `label_path_for=self.label_file_for` 保持 `host.output_dir` 规则），`with db.transaction():` 执行 `move_image`（库内）或 `delete_image`（移出，按判据②保留原语义）并检查返回值；失败逆序把 label 与图片各自尝试移回并收集 `rollback_errors`。视图只调用本服务并做行更新。
  5. **数据集删除**：`delete_dataset` — 守卫后先 `backup_dataset_db`（默认 `database` 存 `<root>/.backup/`；`database_and_images` 存 `<root.parent>/<root.name>-backup/` **避免被整根删除连带删掉备份**，文件名 `xanylabeling-delete-<时间戳>-<uuid6>.db` 防同秒重名）。`database` 模式把 `db`/`-wal`/`-shm` 暂存到 `.db-deleting-<uuid>` 后调 `registry.mark_deleted`（内部写 `dataset_registry_event` 审计），失败把暂存文件全部移回原位；`database_and_images` 模式把整根同盘移到兄弟目录 `.<root>.deleting-<uuid>` 后 `mark_deleted`，失败把整根移回原位（备份仍安全留在原位）；成功后才删除暂存副本。返回真实存在的 `backup_path`。
- **i18n 与审计边界**：服务不 import Qt、不调用 `tr`，返回机器可读 `code` 与原始 `detail`；视图把 `code` 映射回原有 `self._tr`/`host.tr`/`self.tr` 字面量（少量跨上下文提示用 `QCoreApplication.translate` 显式已有 context 字面量），`tests/test_i18n` 全过且 `.ts/.qm` 零修改。不向 `image_state_audit` 写伪维护记录（该表 CHECK 限 triage 状态，避免污染 triage 审计语义）；数据集级审计沿用 `mark_deleted` 的 `dataset_registry_event`。
- **模块依赖与规模**：`maintenance.py` 仅显式 import `.connection.DatasetDatabase` 与 `.errors.DatasetError`（无 `from . import`），未加入 `services/dataset/__init__.py` 顶层导出，单向被 4 个视图模块依赖，`test_import_cycles.py` SCC 棘轮（6 个 SCC、最大 3、15 文件、`label_widget` 不入环）实测不变。`services/` 文件数 **346→347**，`services/dataset/` **22→23**（12,981 行），非生成应用 `.py` **619**（`git ls-files` 跟踪），`tests/` `.py` **266→268**（+`test_maintenance.py`、+`test_trash_view_adapter.py`），AST 类 **955/872→959/876**（+4：`MaintenanceError`/`MaintenanceGuard`/`MaintenanceItemResult`/`MaintenanceBatchResult`）。`TrashDialog` 文件 416 行/类 392 行/17 方法；`DatasetCenterWindow` 文件 1362 行/类 1244 行；三视图文件移除闲置 `import shutil`。

### 5.38 T37：`host` Protocol 契约与固定 `FileSession` 实例（fork.139，2026-12-30）

- **目标与取舍**：判据①要求为 `FileSession`/`FileListController`/`AnnotationEditor` 定义 `Protocol` 契约且“不含或逐步收敛 `_config` 等私有字段”；判据②要求 `LabelingWidget` 固定持有 `FileSession` 并消除临时实例状态陷阱。采用官方标准库 `typing.Protocol`（结构类型，无需被标注类显式继承），新建视图层叶子模块 `anylabeling/views/labeling/host_protocols.py`（**238** 行；**纯 `typing` import，0 个 `anylabeling` import**——连 `TYPE_CHECKING` 内部引用也没有——因此依赖图出边为 0，不引入环/SCC）。不加 `@runtime_checkable`（仅作静态契约，零运行时类型检查开销）。
- **双层 Protocol 设计**：
  - 公共 Protocol（`get_type_hints` 展开后 **0 个 `_` 私有成员**）：`FileSessionHostProtocol`（76 字段）、`FileListControllerHostProtocol`（29 字段）、`AnnotationEditorHostProtocol`（23 字段）。`LabelingWidget` 结构化满足这些 Protocol 而无需继承它们（保持 T34 `QtWidgets.QWidget` 基类）。
  - 过渡 `*InternalHostProtocol(公共, Protocol)`：显式冻结列出现有私有成员（分别 **17 / 9 / 11** 个，含 `_config`、`_no_selection_slot` 等；成员集合由带词法作用域的 AST 提取，含 `self.host.x`、`host = self.host` 别名合并与 `getattr/hasattr/setattr` 字面量，排除内层参数 `host` 遮蔽）。docstring 注明**禁止新增私有成员**；测试用 `priv_keys <= FROZEN_WHITELIST` 保证私有依赖**只减不增**（收敛减少私有访问时测试无需放宽）。三个控制器 `__init__(self, host: "…InternalHostProtocol")` 以 `TYPE_CHECKING` import + 字符串注解声明（运行期零新 import）。
  - 成员类型用 `Callable[..., Any]`（纯方法调用）或 `Any`（状态/信号/可写或混合访问）；docstring 显式记录 5 个懒创建/注入成员（`training_lineage_dialog`、`triage_reminder_dialog`、`_dataset_center_window`、`_should_restore_navigator` 由控制器写宿主，`dataset_registry` 由 `MainWindow` 注入）在空 `LabelingWidget` 上尚未生成。
- **固定 `FileSession` 实例与委托复用**：`label_widget.py:308` 在 `self.files = FileListController(self)` 后初始化 `self.file_session = FileSession(self)`（`FileSession.__init__` 只设两个字段、无信号/定时器/DB 副作用，单实例安全）。48 个薄方法/属性委托改为复用 `self.file_session`（`self.file_session.` 属性访问计 **47** 处：46 个单语句方法 return + `image_list` property；另有 `may_continue` 与 `closeEvent` 的 `_close_dataset` 两处写 `session = getattr(self, "file_session", None) or FileSession(self)` 兼容回退——供 `test_pointcloud/test_integration.py` 与 `test_training_sessions.py` 中以 `SimpleNamespace` 假宿主未绑定调用 `LabelingWidget.may_continue`/`closeEvent` 的用例继续使用，真实实例同样命中固定实例）。`label_widget.py` 内 `FileSession(self)` 总数由 **49 → 3**（1 处初始化 + 2 处回退），`FileSession(self).` 直接调用 **0** 处。
- **导入 runner 生命周期归属**：`LabelingWidget` → `self.file_session` → `_import_runner` → `ImportJobRunner`（Qt parent 仍为 `self.host`）。`_start_import_job`（`file_session.py` 原逻辑未改）把 runner 写到固定实例的 `_import_runner`，终态闭包 `close_progress` 用 `if self._import_runner is runner: self._import_runner = None` 防旧任务误清新任务引用并 `runner.deleteLater()`；此前 `_import_runner` 被写在用完即弃的临时实例上、外部无法从稳定宿主读取，现在可通过 `widget.file_session._import_runner` 一致观察。`closeEvent` 未新增取消 runner 行为（保持同行为）。
- **规模与依赖变化**：`views/labeling` 顶层非 init 模块 **30 → 31**；非生成应用 `.py` **620**、`services/` **347**（不变）、`tests/` `.py` **268**（不变，新测试放进既有测试文件）；非生成 AST 类 **959/876 → 965/882**（+6 个 Protocol 类，唯一名同步 +6）。`label_widget.py` **2271 → 2275 行**、类 **2164 → 2168 行**、方法数仍 **334**，单语句方法 **268 → 267**（`may_continue` 变为 2 语句），`__init__` **258 → 260** 行（`115–374`），`closeEvent` **99 → 100** 行；其余控制器 `Ctor(self).m()` 单语句委托由 **231 → 184**。`file_session.py` **3979** 行/`FileSession` 类 **3879** 行/112 方法（含 T36 减量与 T37 注解）。新增 `host_protocols.py` 后实测 T38 SCC 棘轮（6 SCC、最大 3、15 文件、`label_widget` 不入环）全部通过。

### 5.39 评估模型列表按数据集持久化（fork.140，2026-12-30）

> **存储已被取代（fork.141，2026-12-30）**：本节 `.xalp` 扩展键方案仅为 fork.140 初版记录。经用户对比复审，自 **fork.141 / schema v6** 起模型列表改存数据集库 `evaluation_model` 表，首次可写打开已将旧 `.xalp` 键一次性迁入数据库并删除该键；**当前实现以 §5.40 为准**。

- **需求与旧问题**：用户要求“模型评估”页签下拉里的模型列表**随数据集走**（关闭软件再开同一数据集无需重导；切换数据集不串扰）。原 `_refresh_models` 直接取全局 `ModelManager.get_model_configs()` 里的自定义兼容模型（`config.yaml` 的 `custom_models` 全局共享），所有数据集看到同一份全局列表。外部 CSV 源本就读当前 `xanylabeling.db` 的 `evaluation_run`，天然按数据集隔离。
- **存储设计（`.xalp` 扩展键而非改 DB schema）**：在数据集根目录的 `.xalp` 项目清单中存可选顶层扩展键 `evaluation_models`（元素 `{config_file, name, display_name}`）。`.xalp` 随数据集文件夹走、`ensure_project_file` 明确保留未知扩展键、原子写（`os.replace`）；不新增 SQLite 表/字段（schema 仍 v5 不变、12 表/131 列）。`project_file.py` 增加公开原子写 `write_project_file(path, manifest)`（内部委托原 `_write_project_file`，文件仍 333 行）。清单 `format_version` 仍为 1，旧版打开/修复也保留该键。
- **Qt-free 模型列表模块**：新增 `services/evaluation/model_library.py`（259 行，0 Qt/0 views，纯函数 0 类），提供条目规范化/去重（`upsert_entry_list`/`sanitize_entries` 按 `normcase(abspath(config_file))` 合并）、清单读取（`load_dataset_model_entries` 对缺失/坏 JSON 返回空列表不抛异常）、原子持久化（`upsert_dataset_model_entry` 保留核心字段/未知键与 `app_version`）与配置解析（`resolve_model_configs`）。解析顺序：① 优先匹配当前 `ModelManager` 可用自定义配置（按规范化 `config_file`），② 匹配不到（如全局 `custom_models` 超上限淘汰或被清理）时从磁盘读 YAML，用与 `ModelManager` 相同的 `load_model_config`（保数字字符串类名）与 `_custom_` 前缀规则构建可用 config（可直接传给 `run_evaluation` → `EvaluationController.start`）。缺失 YAML/不支持类型/坏 YAML 条目本轮不显示但**不自动删清单记录**。
- **面板数据流（View → Service）**：
  - `_dataset_model_entries` + `_dataset_root_key` 记录当前数据集列表；`_refresh_dataset` 与 `_refresh_models`（`root_key` 不一致时）重读当前 `.xalp`。
  - 有数据集：`self._model_configs = resolve_model_configs(self._dataset_model_entries, configs, TYPE_TASKS)`，仅含本数据集评估模型；外部 CSV 与 `latest_completed_run_any` 回退选中逻辑不变。
  - `_import_model`：仍调原 `provider.import_custom_model_file(load=False)`，再经 `_add_model_to_dataset_list(result)` 写本数据集 `.xalp`、刷新并按规范化 `config_file` 选中。自动标注模型“评估”按钮 `focus_model(name)`：模型未在列表中时若属于自定义 `TYPE_TASKS` 则显式加入本数据集列表（持久化）并选中。
  - 只读窗口（`dataset_read_only=True`）：`_add_model_to_dataset_list` 只更新内存 `_dataset_model_entries`，不写 `.xalp`。无数据集（`self.store is None`）：显示全局自定义兼容模型作预览；此时导入不写入任何数据集清单，后续打开数据集只显示该数据集自己的列表。
- **依赖与规模**：`model_library.py` 显式绝对 import `anylabeling.services.dataset.project_file`（5 个符号），运行期按需 import `anylabeling.app_info.__version__` 与 `services.auto_labeling.model.load_model_config`（无 `from . import`），`git add` 后实测 T38 SCC 棘轮（6 SCC、最大 3、15 文件、`label_widget` 不入环）与后端 Qt-free 守卫全过。`services/` **347→348**、`services/evaluation/` **7→8**（3015 行）、非生成应用 `.py` **620→621**（含 resources 共 **622**）、`tests/` `.py` **268→269**（+`test_model_library.py`）；AST 类仍 **965/882**（纯函数模块不加类）。`EvaluationPanel` 类 1387 行/文件 1450 行/67 方法（新增 `_add_model_to_dataset_list` 1 方法）。schema/i18n 均无变化。

### 5.40 评估模型列表迁入 `evaluation_model` 表（schema v6，fork.141，2026-12-30）

- **决策背景**：用户对比 `.xalp` 与建表后拍板采用 `xanylabeling.db` 新表（理由：模型列表与 `evaluation_run` 同库、随 `backup_to` 备份恢复、T12 2A 只读副窗口 `PRAGMA data_version` 轮询能感知模型变更、只读连接底层拒写；而 `.xalp` 定位本为项目身份/打开便利）。属数据库 schema 变化与用户可观察持久化变化，升版 `4.3.2+fork.141`。
- **Schema v6（`schema.py` / `connection.py` / `schema.sql` 三处一致）**：
  - `SCHEMA_VERSION=6`、`PRAGMA user_version = 6`；新增单一来源 `EVALUATION_MODEL_DDL` 常量插入 `SCHEMA_SQL` 视图段之前，`_apply_v6_migration` 用同一常量做 `CREATE TABLE IF NOT EXISTS` 替换——保证新建库与迁移库 DDL/列完全一致。`MIGRATION_DESCRIPTIONS[6]`、`SCHEMA_DESCRIPTION` 更新，`table_counts()` 表列表纳入新表。
  - `evaluation_model` **12 列**：`id` PK、`dataset_id`（`NOT NULL REFERENCES dataset(id) ON DELETE CASCADE`）、`model_key`、`display_name`、`model_type`、`model_path`、`config_file`、`precision`（默认 `'fp32'`，为后续 FP32/FP16 变体预留）、`config_json`（`json_valid` CHECK，默认 `'{}'`）、`sort_index`（默认 0）、`created_at`、`updated_at`；`UNIQUE (dataset_id, model_key)`（`sqlite_autoindex_*` 不计入显式索引）。总计 **13 表 / 143 列 / 3 视图 / 21 显式索引**（v5 为 12/131/3/21）。
  - 迁移沿用 `_migrate_dataset`（`user_version` 逐级前进、单事务、写 `schema_migration`；只读 `open` 不迁移）。`test_schema.py` 验证 v5→v6 后 `PRAGMA table_info` 与新建库逐列一致且原数据保留，只读打开 v5 旧库不建表。
- **`services/evaluation/model_library.py`（440 行 Qt-free，改由 DB 承载）**：
  - `list_dataset_model_entries(db)` 查表（`table_exists` 为 False 时返回空列表，兼容未迁移 v5 只读打开）；`save_dataset_model(db, config, model_key=..., precision=...)` 拒绝 `read_only` 连接，单事务按 `(dataset_id, model_key)` upsert（保留既有 `sort_index`、新建取 `MAX+1`），`snapshot["name"] = model_key`。
  - **`config_json` 参数快照与无损 int 键编码**：快照随入库保存完整模型配置；`_encode_jsonable` 用 `__int_key_dict_items__` 包装纯 int 键 dict（如分类/RF-DETR 的 `classes={0:'cat'}`），`_decode_jsonable` 解回 int 键，避免 JSON 把键变 `"0"` 破坏类别名解析。`resolve_model_configs` 对 `fp32` 条目优先匹配 `ModelManager` 实时 config（按规范化 `config_file`），否则直接用快照构建可用 config（外部 YAML 删除、全局库淘汰均不影响），最后才兜底磁盘 YAML；结果统一 `config['name'] = model_key`。
  - **一次性 `.xalp` 迁移 `migrate_legacy_xalp_to_db(db, root)`**：可写连接 + 表存在 + `.xalp` 有非空 `evaluation_models` 时，读原 YAML 构建快照（缺 YAML 的无快照不完整项跳过），外层单事务 upsert 入库后从 `.xalp` 移除该键并原子写回（`project_file.write_project_file` 仅在此处复用）。保证只迁一次、DB 清空后不复活，且 UNIQUE 约束保证即使清理失败重复执行也不重复行。
- **面板接线**：`_refresh_dataset` 清 `_session_only_models` 并在可写库执行一次遗留迁移；`_refresh_models` 有数据集时只读当前库表（`session_models=_session_only_models` 合并会话内只读导入项）。`_add_model_to_dataset_list` 先按规范化 `config_file` 在 `ModelManager` 中查真实 `name` 作为 `model_key`，可写库 `save_dataset_model` 入库、只读连接或 `dataset_read_only` 仅写 `_session_only_models`（不写库）。无数据集时仍显示全局自定义模型预览；`focus_model` 自动标注“评估”按钮逻辑不变（内部走同一 `_add_model_to_dataset_list` 入库）。
- **规模与依赖**：无新增 `.py` 文件（改既有 `schema.py` 403 行、`connection.py` 545 行、`model_library.py` 440 行、`evaluation_panel.py` 类 1399/文件 1462/67 方法，以及既有测试文件）；`app_non_gen` 仍 **621**、`services/` **348**（0 Qt/0 views）、`services/evaluation/` **8**（3196 行）、`tests/` `.py` **269**、AST 类仍 **965/882**。新表在 SQLite/数据库 schema 层，`.xalp` 仅作一次性迁移源。已确认后续方向 T39（标准 ONNX 契约与独立转换脚本）、T40（统一推理单元）登记于 `开始.md` 待办，本批未实施其代码。

### 5.41 模型评估“当前图片”逐图结果累计显示修复（fork.142，2026-12-30）

- **根因**：每次模型运行独立建 `evaluation_run`（新 `run_id`），DB 并未删 A 的旧预测行；但 `_load_latest_run` 把 `_active_run` 设为 `latest_completed_run(model_key)`（单个最新 run），叠加层 `predictions_for_image(run_id, ...)` 与推理列 `counts_for_run(run_id)` 只查这一个 run。用“当前图片”先评 A（run1）再评 B（run2）后，所有 UI 只读 run2，A 的结果在界面不可见（A 的 run1 行留在库里但无任何 UI 读取）。
- **修复口径（模型源按图取最新完成结果合并，外部 CSV 保持单轮）**：
  - `EvaluationStore.latest_image_results_for_model(model_key)`：SQL 子查询对每个 `image_id` 在该模型 `status='completed'` run 中取 `MAX(run_id)`，联回本图 `evaluation_image`（含 `object_count/duration_ms/result_json`）与 `image_file` 宽高，再按源 `run_id` 分组（每批 ≤500 参数 `IN` 分块）拉 `payload_json` 预测列表，返回每图一行带 `predictions` 与源 `run_id`。失败/取消 run 不参与；只读查询不改库。
  - `preparation.py::build_latest_model_summary(repository, store, model_key)`（Qt-free）：汇总 `counts_by_image` 与 `predictions_by_image`；对 GT 可读（只读 `load_annotation`）的图片组装 records，调同一个 `compute_metrics`（继承最近 run 的 `task/match_iou/input_width/input_height/model_load_ms`）重算合并指标（不平均 mAP），生成带 `image_count=len(counts_by_image)` 的 `view_run` 放进 `LatestModelSummary`（内存对象，含 `_merged_latest_per_image` 标记，不写库）。
  - `EvaluationPanel`：`self._latest_summary` 非空（非外部 CSV 模型源）时，`_update_overlay` 按当前 `dataset_image_id` 取合并预测列表（无记录清空画布叠加，防把 A 的框留到 C 图）、`_update_counts` 用合并 `counts_by_image`、`_update_summary` 沿用原逻辑显示合并指标；`_on_image_result_saved` 把当前 run 部分计数合并到 `_last_counts_by_image` 上防运行中 A 计数闪回 `—`。外部 CSV（`_is_external_selected()`）保持原单轮路径。
  - 同样适用于“选中图片/全部图片”只重跑子集时其他已评图片不被抹成 `—`。schema 不变（仍 v6 13/143/3/21），无新文案/i18n 改动。
- **规模变化**：无新增 `.py` 文件（`store.py` 315 行、`preparation.py` 234 行、`evaluation_panel.py` 1496 行/类 1432/67 方法数不变）；非生成应用 `.py` 仍 **621**，`services/evaluation` 仍 **8** 文件（3358 行），`tests/` `.py` 仍 **269**；AST 类 **965/882 → 966/883**（新增 `LatestModelSummary` 1 个 dataclass 类）。对比窗口 `evaluation_window.py` 仍用 `latest_completed_runs_by_model()` 未改（见 CHANGELOG 边界说明）。


### 5.42 “属性与标签”页与单选图片属性（标签组，schema v7，fork.143，2026-12-30）

- **需求与边界（用户逐项确认）**：右侧原“图像属性”（`Image Attributes`）tab 更名 **“属性与标签”**（`Attributes & Tags`），解决扁平标签在高基数维度（如拍摄日期几十上百个值）下难挑选、易漏标、易重复标的问题。属性**值本身仍是普通图片标签存 `image_tag`**（`tags::` 搜索、标签库、右键查找照常可用），只有“组名 + 有序候选标签列表”存在新表 `tag_group`；本期统一**单选**。单选互斥只在**主动写标签入口**（属性下拉框、标签 chips 新增、标签库双击添加、批量设置标签添加/替换）生效且只触达本次所涉组；**外部导入/合并若带入多个同组候选标签则原样保留并在下拉框标红显示冲突**，不静默删标签。删除组定义或移除候选选项从不删除图片上的标签。
- **Schema v7（`schema.py` 420 行 / `connection.py` 550 行 / `docs/dev/db_design_assets/schema.sql`）**：
  - `SCHEMA_VERSION=7`、`PRAGMA user_version=7`；新增 `TAG_GROUP_DDL` 单一 DDL 源常量并插入 `SCHEMA_SQL` 视图段之前（`tag_group` **7 列**：`id` PK、`dataset_id` FK `ON DELETE CASCADE`、`name`、`options_json`（`json_valid` 默认 `'[]'`）、`sort_index`、`created_at`、`updated_at`，`UNIQUE(dataset_id, name)` 走 `sqlite_autoindex`）。
  - `MIGRATIONS[7]` / `MIGRATION_DESCRIPTIONS[7]` 用 `CREATE TABLE IF NOT EXISTS` 幂等建表并记 `schema_migration(version=7)`，不修改任何旧表或既有标签；`SCHEMA_DESCRIPTION` 更新。全库由 v6 的 **13 表/143 列**变为 **14 表/150 列/3 视图/21 显式索引**。只读 `open` 不迁移。
- **Qt-free 领域服务 `services/dataset/tag_groups.py`（610 行，0 Qt/0 views，26 个模块级函数 + 2 个类）**：
  - 数据类 `TagGroup(frozen dataclass: id/name/options/sort_index)`、异常 `TagGroupError(DatasetError)`。
  - `has_tag_group_table` 检查表存在性，未迁移 v6 只读库或最小测试桩安全返回 False（`list_tag_groups` 返回空列表），写接口 `_require_table` 明确抛 `TagGroupError`。
  - CRUD 与排序：`create_tag_group`/`rename_tag_group`/`update_tag_group_options`/`ensure_tag_group_options`（输入新值自动追加候选）/`delete_tag_group`/`move_tag_group`/`reorder_tag_groups`，重名/空名抛 `TagGroupError`。
  - 纯标签规则：`group_tag_matches`、`replace_group_value`（替换或清空组值并保留原插入位置、不动无关标签）、`enforce_group_replacements`（只对传入标签所触及的组做互斥收敛）、`enforce_single_select`、`evaluate_image_group_status`（输出 `empty`/`single`/`conflict`）。
  - 查漏查询与批量设置：`filter_image_ids_by_group_issue(repository, group_id, "missing"|"conflict")` 用 `image_tag` 参数化 `IN` 聚合 SQL 过滤活跃图片（自动排除 `is_deleted=1`，空候选组的 conflict 为空集、missing 为全部活跃图）；`set_group_value_for_images` 提供 Qt-free 按图批量写值。
- **互斥写链路接入点**：
  - `views/labeling/utils/batch_tags.py`（189 行）：`merge_image_tags` 新增可选参数 `tag_groups=()`，末尾调 `enforce_group_replacements`；`apply_image_tags` 一次性读 `list_tag_groups(repository)`（异常容错为空）传给 `_write_database`。
  - `LabelingWidget._on_image_tags_changed`（chips 保存脏标记前）：对 `tags` 中**新增的、且属于组候选列表**的标签调用 `enforce_group_replacements`，删除 chip 不触发互斥清理；`_on_tag_library_tag_clicked` 在构造新 `tags` 后同样调用 `enforce_group_replacements` 再走 `_save_file` 立即写库盖归属。
- **View 层组件（3 个新模块 + `workspace.py` 接线）**：
  - `views/labeling/widgets/tag_groups_panel.py`（344 行）：`TagGroupsPanel`（标题栏“图片属性 (N)” + `管理…` + 清除筛选按钮 + 最大高 168 的 `QScrollArea` 承载行列表，空态提示可隐藏）与 `TagGroupRow`（属性名 `QLabel` + Qt 官方 `QComboBox`（`setEditable(True)` + `QCompleter` `MatchContains` 模糊过滤）+ `…` `QMenu` 按钮；信号 `value_committed(group_id, text)`、`filter_requested(group_id, "missing"|"conflict")`）。冲突态把行标签与输入框边框/文字标为 `theme["error"]` 并显示 `冲突 (N)：A / B`；菜单含“仅看未填写此属性的图片”“仅看属性值冲突的图片”及“清除此属性值”。`set_editing_enabled` 统一控制下拉框与“管理…”按钮。
  - `views/labeling/widgets/tag_group_manager_dialog.py`（439 行）：`TagGroupManagerDialog(BaseDialog)`（`self.tr` 类上下文，运行 `BaseDialog` 基类按钮文案走 `QCoreApplication.translate("BaseDialog", ...)`）。内部暂存 `_groups` 列表副本（新建/重命名 `QInputDialog.getText`、删除确认 `QMessageBox.question`、选项增删与从 `repo.tag_counts()` 标签库下拉添加、`Up/Down` 排序），`accept()` 先 `validate()` 查重名再统一 `_commit()` 落库并调 `QWidget` 层 `QDialog.accept(self)`（避开 `BaseDialog.accept` 的 `validate` 二次弹窗）。
  - `views/labeling/tag_groups_controller.py`（335 行）：`TagGroupsController(host)`（14 方法）桥接面板与 `LabelingWidget`。`commit_group_value` 先经 `host.operator_gate.ensure_operator()` 登录门禁与只读守卫，必要时 `ensure_tag_group_options` 入组新值，调 `replace_group_value` 改 `other_data["tags"]` 并同步 `image_tags_widget` 后走 `host.save_labels(image_path)` 立即落库（失败回滚内存标签）；`open_manage_dialog` 弹管理对话框；`apply_issue_filter` 清空顶部 `file_search`、按 SQL 查出 `image_id` 集合并**重建文件表行集合**（调 `files.append_db_row` + `table.setCurrentCell` + `host.load_file`，不隐藏行、不重开数据库连接，故上下翻页/批量标签只作用于筛出的子集）；`clear_issue_filter` 恢复完整文件表；`set_editing_enabled` 在浏览模式禁编辑但筛选/清除筛选按钮仍可用。
  - 接线与刷新钩子：`workspace.py::build_workspace` 在属性 tab 顶部放置 `host.tag_groups_panel`（tab 元组 `("flags", host.tr("Attributes & Tags"), attributes_panel)`，内部 key 保持 `"flags"` 以兼容 `ALWAYS_VISIBLE_TABS` 与用户 `right_tabs.hidden` 配置）；`LabelingWidget.__init__` 在 `build_workspace` 前创建 `self.tag_groups_controller`；`file_session.py` 在 `_open_dataset_for_folder`、`_close_dataset`、图片加载完成（`_load_image_common` 标签刷新处）、`_load_database_folder` 触发 `tag_groups_controller.refresh()` / `reset_for_dataset_change()`；`_apply_dataset_access_mode`、`_on_tags_persisted`、`_on_batch_tags_persisted`、切到本 tab（`right_sidebar.py`）均同步刷新属性面板；`operator/gate.py`（浏览模式门禁）与 `operator/read_only.py`（只读副窗口门禁）同步禁启属性编辑控件。
- **规模与测试**：非生成应用 `.py` **621 → 625**，`services/` **348 → 349**（`services/dataset/` **23 → 24**），`tests/` `.py` **269 → 271**，AST 类 **966/883 → 972/889**。新增测试 `tests/test_dataset_db/test_tag_groups.py`（9 项）与 `tests/test_labeling/test_tag_groups_panel.py`（7 项），并更新 `test_schema.py`（v7 迁移/14 表 150 列）与既有 `Image Attributes` tab 文本断言。i18n 新增 38 个源串（41 个含重复上下文条目），`generate_languages.py --no-resources` 四语言 `.ts/.qm` 重编通过且二次运行哈希不变（同时清理了 1136 条 `--no-obsolete` 未使用历史条目）。

### 5.43 标签组行放大字体裁切修复（fork.144，2026-12-30）

- **缺陷与根因**：用户截图显示“时间/261130”行未聚焦时文字只露上半截、点击聚焦后第一行展开而第二行“专案/MA105”被截断。根因是 `TagGroupRow` 给可编辑 `QComboBox` 内部 `lineEdit` 套了 `get_lineedit_style()`（`height: 24px; padding: 5px 8px` 且 `QLineEdit:focus { border: 3px solid }`）：主窗口放大字体后内部输入框仍锁 24px，聚焦态内容区仅余约 8px 高，文字被裁切，`QScrollArea` 聚焦滚动又挤压相邻行；同时内层 `QLineEdit` 与外框 `QComboBox` 双层边框叠加。面板小标题 `self.tr("Image Attributes")` 还命中旧译文“图像属性”。
- **修复（`views/labeling/widgets/tag_groups_panel.py`）**：`_combo_style()` 只在 `QComboBox` 上画单层 `1px` 圆角边框（`:focus` 仍为 `1px`），内部 `QComboBox QLineEdit` 为 `border:none; background:transparent; padding:0`，箭头用统一 `new_icon_path("caret-down")`；新增 `_row_height_for_font()` 按字体度量计算行高与下拉框高（`max(scaled_px(30), height + scaled_px(12))`），行/下拉框垂直策略 `Fixed` 并设最小/最大高；`TagGroupRow.apply_ui_scale()` 与 `TagGroupsPanel.apply_ui_scale()` 重算行高、滚动区视口高度（最多 4 行）与令牌样式（`qss_font(FONT_BODY)`/`FONT_SMALL`、`scaled_px`），去掉 `_rows_layout` 尾部 `addStretch`。小标题改为 `self.tr("Attributes")`（`TagGroupsPanel` 上下文中文译文“属性”，`.ts/.qm` 已重编）。
- **验证**：`test_tag_groups_panel.py` 新增 `test_panel_layout_not_clipped_at_scaled_font_and_title_is_attributes`；`test_tag_groups_panel + test_i18n + test_app_info + test_architecture` 共 **37 passed**；挂载微软雅黑真实字体在深色主题、`ui_scale=1.25` 下渲染未聚焦/聚焦两张 PNG 目视确认文字完整、聚焦无跳动无双层框。

## 6. 模块依赖图

箭头表示已确认的主要组合/调用方向，不是完整 import 清单。

> 2026-12-24 复核：T3 及后续新增模块（数据集存储、评估、训练壳、训练内核、格式层）已接入主流程；下方静态 SVG/JPG 与旧 Mermaid 仍是 fork.3 的 18 类历史图，保留用于对照，**当前依赖以 §6.1 的 Mermaid 与 §10 的文字/数字为准**。

[![模块依赖图](code_structure_assets/module_dependencies.jpg)](code_structure_assets/module_dependencies.svg)

[打开 SVG 矢量图](code_structure_assets/module_dependencies.svg)

<details><summary>展开 Mermaid 源码</summary>

```mermaid
flowchart LR
    APP["应用入口 app.main"]
    CFG["配置与设置"]
    MAIN["MainWindow / LabelingWrapper"]
    LABEL["LabelingWidget 标注编排"]
    ACTIONS["actions/ 动作表与菜单（T8）"]
    WORKSPACE["workspace/ 工作区装配（T8）"]
    FILELIST["file_list/ 文件表与控制器（T8）"]
    GATE["operator/ 门禁与归属（T8）"]
    HANDOFF["auto_labeling_handoff（T8）"]
    CANVAS["Canvas / Shape / 通用部件"]
    FILETABLE["FileTableWidget 文件表"]
    STATS["StatisticsTable 统计"]
    SEARCH["搜索与统计聚合"]
    STORAGE["模型目录解析与迁移"]
    DATA["LabelFile / Schema"]
    CONVERT["LabelConverter / CLI 转换"]
    AUTOUI["AutoLabelingWidget"]
    AUTOSVC["ModelManager / 模型适配器"]
    TRAINUI["UltralyticsDialog"]
    TRAINSVC["TrainingManager"]
    TRAINWORKER["训练 Worker"]
    SPECIAL["专项工作区"]
    UPDATE["更新控制与协议"]
    SUPPORT["日志 / 主题 / Qt 资源"]
    FS[("本地 JSON / YAML / 模型文件")]
    NET{{"GitHub Releases / 更新下载"}}

    APP --> CFG
    APP --> MAIN
    APP --> CONVERT
    APP --> TRAINWORKER
    MAIN --> LABEL
    LABEL --> ACTIONS
    LABEL --> WORKSPACE
    LABEL --> FILELIST
    LABEL --> GATE
    LABEL --> HANDOFF
    WORKSPACE --> CANVAS
    WORKSPACE --> FILELIST
    ACTIONS --> LABEL
    GATE -->|"OperatorService 会话"| LABEL
    HANDOFF --> AUTOUI
    HANDOFF --> CANVAS
    LABEL --> CANVAS
    LABEL --> FILETABLE
    FILETABLE --> SEARCH
    LABEL --> STATS
    STATS --> SEARCH
    SEARCH --> DATA
    LABEL --> DATA
    DATA --> CONVERT
    LABEL --> AUTOUI
    AUTOUI -->|"QThread + Qt 信号"| AUTOSVC
    AUTOSVC --> STORAGE
    STORAGE --> FS
    AUTOSVC --> CFG
    LABEL --> TRAINUI
    TRAINUI --> TRAINSVC
    TRAINSVC -->|"subprocess + payload/stdout"| TRAINWORKER
    LABEL --> SPECIAL
    APP --> UPDATE
    UPDATE -->|"threading + HTTPS"| NET
    CFG --> SUPPORT
    AUTOSVC --> SUPPORT
    LABEL --> SUPPORT
    CFG --> FS
    DATA --> FS
    AUTOSVC --> FS
    TRAINSVC --> FS
```

上图中的 `code_structure_assets/*.svg/jpg` 仍为 fork.3 的 18 类总览图，未按 T8 或后续版本重绘；T8 模块关系以本节 Mermaid 与 §5.11 为准（`ACTIONS --> LABEL`、`GATE --> LABEL` 表示这些模块回调宿主方法，不是 import 依赖）。

</details>

### 6.1 当前主要模块依赖（2026-12-29，fork.137 复核）

```mermaid
flowchart LR
    APP["app.main"] --> CFG["config / settings"]
    APP --> MAIN["MainWindow"]
    MAIN --> LABEL["LabelingWidget + T8 控制器群"]
    MAIN --> WM["WindowManager（多窗口归属/读写模式/广播，fork.134/137）"]
    MAIN --> CENTER["DatasetCenterWindow"]
    MAIN --> CHIP["DatasetChip"]
    LABEL --> VIEWS["Canvas（+ canvas_*） / Shape / LabelFile / 标签与属性控件"]
    LABEL --> AUTOUI["AutoLabelingWidget"]
    LABEL --> TRAIN["UltralyticsDialog / RFDETRDialog 工厂 → TrainingWindow"]
    LABEL --> EVALUI["EvaluationPanel / EvaluationWindow"]
    LABEL --> SPECIAL["点云 / PPOCR / VQA / 分类 / 视频 / 聊天"]
    LABEL --> FILESESSION["FileSession"]
    FILESESSION --> RUNNER["ImportJobRunner（QTimer）"]
    RUNNER --> IMPORTJOB["services/dataset/import_job（线程+队列）"]
    IMPORTJOB --> IMAGEIMPORT["services/dataset/image_import"]
    FILESESSION --> DB[("DatasetRepository / DatasetDatabase（SQLite）")]
    FILESESSION --> REG["RegistryStore（platform.db）"]
    CENTER --> REG
    CENTER --> MERGE["services/dataset/merge"]
    MERGE --> DB
    AUTOUI --> MGR["views/labeling/model_manager（Qt 控制器）"]
    MGR --> SESSION["services/inference/session（Qt-free）"]
    SESSION --> REGISTRY["services/inference/registry（93 模型）"]
    SESSION --> MODELS["services/auto_labeling 适配器（Qt-free，输出 core.Shape）"]
    AUTOUI --> AUX["onnx_import / provenance（services/auto_labeling）"]
    EVALENGINE --> AUX
    MGR --> QTBOUNDARY["image_bridge（QImage→numpy）；core.Shape↔view.Shape 边界"]
    TRAIN --> SHELL["TrainingWindow 壳"]
    SHELL --> PANEL["DatasetPanel"]
    SHELL --> CTRL["Ultralytics/RFDETR Controller"]
    CTRL --> REDIRECT["views/training/redirectors + rfdetr_manager"]
    REDIRECT --> TRAINPROC["TrainingManager / ExportManager / worker（子进程）"]
    PANEL --> KERNEL["services/training/dataset（Qt-free）"]
    KERNEL --> FORMATS["services/formats（Qt-free）"]
    FORMATS --> FREG["formats/registry → adapters/yolo"]
    KERNEL --> DB
    EVALUI --> EVALCTRL["views/labeling/evaluation_controller"]
    EVALCTRL --> EVALWORKER["views/labeling/evaluation_worker（QThread）"]
    EVALWORKER --> EVALENGINE["services/evaluation/runner（Qt-free Engine）"]
    EVALENGINE --> SESSION
    EVALUI --> EVALSTORE["services/evaluation/store"]
    EVALUI --> EVALPREP["services/evaluation/preparation（T35 读真值/组任务/snapshot/create_run）"]
    EVALPREP --> EVALSTORE
    EVALCTRL --> EVALSTORE
    EVALSTORE --> DB
    MODELS --> CORE["anylabeling/core（Qt-free：logging/i18n/geometry/image/schema/shapes）"]
    FORMATS --> CORE
    MGR --> FS[("本地 YAML / 模型文件")]
    DB --> FS
    CFG --> FS
```

说明：fork.112 后 `services/` 与 `core/` 不再有指向 `views/` 或 PyQt 的边（§10.3 与 `tests/test_architecture` 验证）；原先 `MGR -.-> VIEWS` 的逆向依赖已通过 `core.Shape`/`core.logging`/`core.image` 与视图边界转换消除。`views` 仍会 import `services`（**56** 个文件，`graph3` AST 口径；fork.112 时为 46 个），这是桌面 MVC 中 View/Controller 依赖 Service 的正常方向。模型适配器返回的 `core.Shape` 在 `views/labeling/model_manager.py` 的 `predict_shapes()` 边界经 `image_bridge`/转换逻辑转成视图 `Shape`，评估引擎直接消费 `core.Shape`。图中的 `FILESESSION --> REG` 是经 `MainWindow` 注入 provider 的运行时调用，不是 import；`AUTOUI`/`EVALENGINE` 经 `AUX` 使用 `onnx_import`/`provenance`；`EVALUI`（Panel）在 `_refresh_dataset` 构造 `EvaluationStore` 并持有句柄，`EVALCTRL` 通过传入的 store 落库；T35 起 `run_evaluation` 的读真值/组 tasks/snapshot/`create_run` 经 `EVALPREP`（Qt-free `preparation.py`）执行。

## 7. 核心业务流程详述

### 7.1 手动绘制与自动标注汇合

[Canvas.finalise()](../../anylabeling/views/labeling/widgets/canvas.py#L3596-L3644) 将 `current` 加入 `shapes`、保存撤销快照，再发出 `new_shape`。[AnnotationEditor.new_shape()](../../anylabeling/views/labeling/annotation_editor.py#L411-L516)（`LabelingWidget.new_shape()` 只是 [label_widget.py:1404](../../anylabeling/views/labeling/label_widget.py#L1404) 的薄委托）补全标签、组号和属性，通过 `add_label()` 建立列表项并标脏。

自动标注结果由 `LabelingWidget.new_shapes_from_auto_labeling()`（[label_widget.py:2182](../../anylabeling/views/labeling/label_widget.py#L2182) 的委托）接收，实际实现在 [AutoLabelingHandoff.new_shapes_from_auto_labeling()](../../anylabeling/views/labeling/auto_labeling_handoff.py#L52-L208)：先拒绝路径不匹配的迟到结果，再按 `replace` 保留锁定图形、合并新图形，并更新关系、描述、flags 和 tags。两条路径最终都进入 `Shape`、Canvas 和标签列表，不另设自动标注持久化通道。

`LabelListWidgetItem` 将 `Shape` 存入 Qt `UserRole`，Canvas 保存同一批对象，因此列表和画布是共享对象引用，不是两份独立数据。

### 7.2 标脏与自动保存

`auto_save=True` 时，[DocumentStatus.set_dirty()](../../anylabeling/views/labeling/status.py#L37-L67)（`LabelingWidget.set_dirty()` 是 [label_widget.py:492](../../anylabeling/views/labeling/label_widget.py#L492) 的委托）仍按旧习惯拼出 `<stem>.json`（有 `output_dir` 时拼到该目录下）并传给 `save_labels(filename)`，但 `AnnotationEditor.save_labels` 的 `filename` 参数仅为调用兼容保留、实际只写当前 `dataset_image_id` 对应的 SQLite 行（无 JSON 落盘）；若保存因未登录等原因被拒则保持 `dirty=True`。关闭时的未保存提示依赖 `dirty/may_continue()`。“标脏”同时控制写盘频率、撤销按钮和关闭行为。

### 7.3 自动标注模型体系

[ModelManager.load_model_configs()](../../anylabeling/views/labeling/model_manager.py) 合并内置和自定义模型。`load_model()` 创建 `QThread + GenericWorker`，`_load_model()` 先卸载旧模型，再按 `type` 经 `_get_model_class()`（`services.inference.registry` 的别名）解析适配器，并用 `InferenceSession` 构造。

新增模型通常要同时维护：

```text
models.yaml/自定义 YAML → type → services/inference/registry.get_model_class() → Model 子类
```

[Model](../../anylabeling/services/auto_labeling/model.py) 定义 `predict_shapes()` 和 `unload()` 抽象接口，静态统计有 46 个直接子类。[OnnxBaseModel](../../anylabeling/services/auto_labeling/engines/build_onnx_engine.py) 虽名为 BaseModel，实际由适配器组合实例化，共发现 40 处构造调用。

### 7.4 训练 worker 双协议

| 环境 | payload 与入口 | stdout 协议 |
|---|---|---|
| 内部环境 | 直接保存训练参数；经 `python -m anylabeling.app ... training-worker`（`WORKER_CLI_COMMAND="training-worker"`；`app.py` 亦保留 `train-worker` 别名）进入 worker 入口 | `__XANYLABELING_TRAIN_EVENT__=`，无版本字段 |
| 外部环境 | 写入 `version/action/args/paths/options`；由选定 Python 执行 `worker.py payload` | `__XANYLABELING_WORKER_EVENT__=`，解析时校验版本 |

外部 payload 只接受 `probe/train/export`，并校验字段和训练参数白名单，见 [worker.py:539-587](../../anylabeling/services/auto_training/ultralytics/worker.py#L539-L587)（`load_payload()`）。两种协议不能仅改前缀后互换。

内部导出由 `ExportManager` 在 Python 线程中执行；外部导出复用版本化 worker。训练对话框不再复制父窗口的 `image_list`（fork.63 起训练输入是磁盘数据集，见 §5.4），因此不存在“打开时的数据快照与后续修改不一致”的问题；训练期间改标注不会影响本次运行，必须重新导出才能进入下一次训练。

### 7.5 专项子系统

- **点云：**`AnnotationDocument` 管理 uint32 标签，低 16 位为语义 ID、高 16 位为实例 ID，并维护锁、计数、dirty 和 undo/redo；`Cuboid` 提供三维几何，见 [model.py](../../anylabeling/views/labeling/pointcloud/model.py)、[cuboid.py](../../anylabeling/views/labeling/pointcloud/cuboid.py)。
- **PPOCR：**源文件位于 `xanylabeling_data/paddleocr/files`，结果位于 `jsons`；官方异步 API、自建文档整体解析和逐页解析是三条不同路径，见 [pipeline.py:355-441](../../anylabeling/views/labeling/ppocr/pipeline.py#L355-L441)。
- **VQA：**字段写入父窗口 `other_data["vqaData"]` 并触发保存，`set_dirty()`/`save_labels()` 只写 SQLite（`extra_json` 等，由 `vqa_store`/`save_annotation` 落库；`LabelFile.save` 已删、不写 sidecar），见 §5.5；导出可生成 JSONL。
- **聊天与图像分类：**聊天使用 OpenAI 客户端和线程池；图像分类直接同步主窗口 `flag_widget`。两者与 VQA、视频模块共享聊天模型配置。
- **视频分类：**`SidecarData` 保存标签、颜色和时间段，视频同名 JSON 经校验后原子替换；导出经 ffmpeg，见 [sidecar.py](../../anylabeling/views/labeling/video_classifier/sidecar.py)、[exporter.py](../../anylabeling/views/labeling/video_classifier/exporter.py)。

## 8. 核心类表

### 8.1 筛选标准与统计口径

核心类至少满足两项：被引用次数居前、位于主流程、承担状态管理或核心算法、被测试源码直接引用。

AST 统计排除 import、类定义本身和字符串，统计构造、继承、类型标注和属性使用节点。2026-12-29 按 HEAD `69f77eb` 重算了源码/测试引用次数（`Name`/`Attribute` 的 Load 节点计数，排除 import 与类定义自身名称）（`Name`/`Attribute` 出现次数，按类名合并）与测试引用；测试列单独统计 `tests`，不代表用例数或覆盖深度。同名类可能合并，故数值用于筛选，不等同精确运行时扇入。`Model` 因项目内存在同名类，不采用类名排名，改用 46 个直接子类作为依据。

- 主流程/状态管理并有测试引用：`LabelingWidget`、`Canvas`、`ModelManager`、`UltralyticsDialog`、`TrainingManager`、`ExportManager`、`AnnotationDocument`、`PPOCRPipeline`、`PPOCRDataManager`、`VideoClassifierDialog`、`StatisticsTable`；
- 高引用并承担核心数据/算法：`Shape`、`LabelFile`、`LabelConverter`、`Cuboid`、`OnnxBaseModel`；
- 核心抽象和大量直接子类：`Model`；
- 位于文件表主流程并承担列/排序/当前文件状态：`FileTableWidget`，T8 起其行为由 `FileListController` 承载；直接类名测试引用仍为 0，相关行为主要由 `test_file_table.py` 间接覆盖，未据此声称覆盖充分；
- fork.4 新增身份与归属：`OperatorStore`（账号库）、`OperatorService`/`OperatorSession`（会话与门禁状态），由 `test_operator_store.py`、`test_operator_gate.py` 直接覆盖；
- T8 新增的拆分类：`FileListController`、`OperatorGate`、`AutoLabelingHandoff`，分别由 `test_file_table.py`、`test_operator_gate.py`、`test_image_tags.py`/`test_auto_labeling_finish.py` 直接或间接覆盖。

> 口径提醒：下表“源码/测试引用”已按 2026-12-29 fork.137 HEAD `69f77eb` 重算（旧 2026-12-27 数字已被本次覆盖）（不是 fork.3 的旧“第 N/648”排名，也不再使用旧分母）；`label_widget.py`、`FileSession` 等行号与规模已按当前代码更新。

| 类名 | 文件 | 职责 | 关键属性与方法 | 被谁引用 | 引用了谁 | 维护提示 |
|---|---|---|---|---|---|---|
| `LabelingWidget` | [label_widget.py](../../anylabeling/views/labeling/label_widget.py) | 窗口外壳、Qt 事件、会话状态与拆分控制器委托（**T34/fork.138 起继承 `QtWidgets.QWidget`**，不再继承 `LabelDialog`；子对话框 `self.label_dialog` 组合保留） | `filename/image_data/other_data/dirty`、`label_list`/`canvas`、`label_dialog`；`__init__`、`closeEvent`、`eventFilter`、`keyPressEvent` | `LabelingWrapper`、`MainWindow`、多个专项窗口与 utils；测试引用见 §8.1 口径 | `QWidget`、§5.11 控制器模块、`LabelDialog`（仅子实例）、`Canvas`、`Shape`、自动标注/训练 UI | 文件 2337 行（`LabelingWidget` 类 2230 行、334 个方法、267 个单语句方法，fork.143 标签组刷新钩子后）；`__init__` 264 行（115–378，`:221` 为 `super().__init__(parent)`、`:308` 初始化 `self.file_session`）、`closeEvent` 99 行；原继承 `LabelDialog` 泄漏的 41 个方法已随基类切换消除（升 fork.138 的原因）；改业务逻辑优先改对应控制器模块 |
| `AnnotationEditor` | [annotation_editor.py](../../anylabeling/views/labeling/annotation_editor.py) | 新建/加载图形与 flags、DB 保存标注（fork.116 起 JSON 分支移除）、颜色映射、类别页失效通知 | `new_shape()`、`add_label()`、`load_labels()`、`load_shapes()`、`save_labels()`/`save_database_labels()`、`_save_database_labels()`、`_invalidate_label_manager()`、`_get_rgb_by_label()` | `LabelingWidget`（一行委托）；经真实窗口测试覆盖 | `Shape`、`ImageAnnotation`、`AutoLabelingMode`、`label_list`/`canvas` | 文件 516 行（类 481 行，`new_shape` 411–516）；保存前经 `self.host._prepare_attribution()` 委托到 `OperatorGate.prepare_attribution()`；新增/删除/改名/保存后必须调 `_invalidate_label_manager()`，否则“类别”页不会实时刷新；改序列化字段须同步视图 `Shape` 与 DB `codec.py`（`shape_to_row`/`row_to_shape`） |
| `FileSession` | [file_session.py](../../anylabeling/views/labeling/file_session.py) | 打开/上一张/下一张/最近/关闭/删除/导入与 `load_file` 加载流程；加载后只在不属于输入控件时把焦点交给画布（fork.94）；fork.100 当前数据集图片导入；fork.101 新建空数据集/无图片目录建库；fork.103 批量标签；fork.115 收件箱/去向/转移；fork.116 `load_file` DB-only、Open File 仅图片、JSON 仅导入输入、`auto_db`/`_delete_` 移除（fork.123 又彻底删除 Save As/Change Output Dir 动作与入口方法，见 §5.18） | `load_file()`、`open_next_image()`、`save_file()`、`delete_image_file()`、`import_image_folder()`、`import_images_dialog()`、`import_folder_to_dataset_dialog()`、`new_empty_dataset_dialog()`、`_ensure_dataset_for_folder()`、`_refresh_after_image_import()`、`_offer_batch_tags_after_import()`、`_focus_canvas_after_load()`；T31 新增 `open_external_file()`、`import_external_files()`、`open_inbox()`、`transfer_inbox_images()`、`open_inbox_ledger()` 等（当前 `FileSession` 类共 **112** 方法） | `LabelingWidget`（一行委托） | 文件表控制器、`async_exif_scanner`、`services/dataset/repository.py`、`services/dataset/{image_import,creation,inbox,inbox_transfer}.py`、Qt 对话框 | 当前文件 **3996** 行、`FileSession` 类 **3896** 行（112 方法，`DatabaseLabelFile` 另 27 行）；最长方法是 `_load_image_common`（含标签/标签组刷新共 **180** 行；次长为 `transfer_inbox_images` **175** 行），`load_file` 为 2557–2620（**64** 行）；改缩放/属性/统计联动时要同时看文件打开链路；`_focus_canvas_after_load()` 是“点文件行后 Ctrl+A 能全选”的唯一保证，不要改回无条件 `canvas.setFocus()`；图片导入刷新只重建文件表并恢复当前行，不调用 `load_file`，避免丢失未保存标注；文件夹导入成功后按 `imported_rel_paths` 开批量标签，导入图片不触发 |
| `ObjectEditor` / `CanvasNavigation` / `ToolbarPolicy` / `AttributesPanel` / `OperatorGate` / `AutoLabelingHandoff` / `FileListController` | 见 §5.11 | 对象编辑/缩放导航/工具栏/属性/门禁/自动标注/文件表 | 各模块公开方法（`LabelingWidget` 同名委托） | `LabelingWidget`；定向测试或真实窗口测试 | Qt 与 `widgets/` 组件 | 见 §5.11 行数；均按“宿主契约”方式工作，改宿主属性须同步契约表 |
| `FileListController` | [file_list/controller.py](../../anylabeling/views/labeling/file_list/controller.py) | 六列文件表（含第 6 列“审核”）行/列/排序/缩略图/划分/多选批量动作（含批量设置标签）/右键菜单与 `fn_to_index` | `table`、`fn_to_index`、`_import_times`、`_show_thumbnails`；`append_row()`、`sort_by_column()`、`refresh_row()`、`remove_row()`/`remove_rows()`、`set_split()`/`set_split_rows()`、`set_tags_rows()`、`set_tags_paths(paths, heading=...)`、`_set_tags_for_paths()`、`_sync_open_image_tags()`、`context_target_rows()`、`apply_config()` | `LabelingWidget`；`test_file_table.py` 间接覆盖 | Qt、`FileTableWidget`、文件元数据、`ThumbnailLoader`、`BatchTagsDialog`、`utils.batch_tags` | host 契约见模块 docstring；`fn_to_index` 是唯一文件→行映射，排序/删除后必须 `rebuild_index()`；批量删除从后往前删行，批量划分经 `set_split_rows()` 写库后必须 `refresh_row` 与刷新统计（`FileListController` 无 `write_split` 方法名）；`标签` 列及其 `set_row_tags()` 已在 fork.31 删除；批量标签必须先 `_ensure_operator()`，写入统一下沉到 `apply_image_tags()`；fork.103 的 `set_tags_paths()` 供文件夹导入按路径批量打标签，不依赖可见行 |
| `OperatorGate` | [operator/gate.py](../../anylabeling/views/labeling/operator/gate.py) | 浏览模式门禁、登录守卫、归属盖章判据 | `baseline`、`suppress`；`apply()`、`open_login()`、`logout()`、`ensure_operator()`、`ensure_for_edit()`、`prepare_attribution()` | `LabelingWidget`（薄委托）；`test_operator_gate.py` 直接测试 | `OperatorService`、`operator_dialog`、`identity.attribution`、Qt | `OPERATOR_*_ACTIONS` 必须覆盖所有内容修改类动作；`baseline` 只在加载/保存后更新，浏览模式下不得伪造作者 |
| `AutoLabelingHandoff` | [auto_labeling_handoff.py](../../anylabeling/views/labeling/auto_labeling_handoff.py) | 自动标注结果合并、关系/描述/flags/tags 回写、占位清理与完成对象兜底 | `new_shapes_from_auto_labeling()`、`clear_auto_labeling_marks()`、`finish_auto_labeling_object()`、`_auto_labeling_list_item()`、`find_last_label/gid()` | `LabelingWidget` 同名委托；`test_image_tags.py`/`test_classification_flags.py` 直接测试，`test_auto_labeling_finish.py`/`test_relations.py` 经真实窗口 | `AutoLabelingMode`、画布/列表/标签对话框、`utils.normalize_image_tags` | 直接改 `canvas.shapes` 的路径必须同步对象列表，否则重现 fork.19 的“有形状无行”孤儿 |
| `OperatorStore` | [store.py](../../anylabeling/services/identity/store.py) | 本地账号库：注册、认证、管理员改口令/禁用 | `register()`、`authenticate()`、`change_password()`、`set_disabled()`；`name_key` 唯一 | `OperatorService`；测试 6 次 | sqlite3、passwords | 名字大小写不敏感唯一、`none` 保留；账号只禁用不删除，删除会断开已写入的归属 |
| `OperatorService` | [session.py](../../anylabeling/services/identity/session.py) | 账号库 + 进程级会话，向 UI 广播登录状态 | `store`、`session`、`login()`、`register()`、`current_operator_name` | `LabelingWidget`、`OperatorBar`、`batch.py` | `OperatorStore`、`OperatorSession` | 进程级实例由 `get_operator_service()` 提供；不得持久化登录状态，否则违反“关闭即退出” |
| `DatasetDatabase` | [services/dataset/connection.py](../../anylabeling/services/dataset/connection.py) | 建库/打开/事务/在线备份；PRAGMA 与 schema 版本 | `create()`、`open()`、`close()`、`transaction()`、`backup_to()`、`table_counts()` | `DatasetRepository`、导入器、测试 | sqlite3、`schema.py` | T3/P0 新增；`create()` 拒绝覆盖非空库；`open()` 校验 `application_id`/`user_version`；WAL 连接必须在每个连接上重设 `foreign_keys` |
| `DatasetRepository` | [services/dataset/repository.py](../../anylabeling/services/dataset/repository.py) | 数据集/类别/图片/对象/标签/关系/导入批次；回收站；P2 统计/类别批量；fork.31 类别顺序；fork.40 空类别导入/改名/删除；fork.85 类别状态与删除约束 | `add_image()`、`load_annotation()`、`save_annotation()`、`delete_image()`/`restore_image()`/`purge_image()`、`ensure_category()`、`rename_category()`、`delete_category()`、`category_object_count()`、`category_usage()`、`set_category_status()`、`delete_categories()`、`non_enabled_category_counts()`、`image_summaries()`、`statistics_rows()`、`category_counts()`、`rewrite_categories()`、`set_category_order()` | 导入器、`FileSession`、`RightSidebarTabs`、`LabelManagerPanel`、`TrashDialog`、导出预检、训练快照、测试 | `DatasetDatabase`、`codec`、`category_status` | T3/P0 新增；`save_annotation` 按 uuid upsert + 缺失对象软删；`rel_path` 唯一索引 NOCASE；`editor`/`modified_at` 只在调用方声明内容变化时写入；`rewrite_categories` 只改对象/图片行，不写归属；`category_counts()` 按 `sort_index` 返回全部类别（含 0 对象），只统计活跃图片并带 `status`/`updated_by`；`set_category_order()` 只重写 `sort_index`，未知/重复名直接返回 False；`set_category_status()` 只改状态与 `updated_by`；`delete_categories()` 默认拒绝仍有对象的类别，`delete_objects=True` 时在同一事务先软删该类别的全部对象（活动+回收站）再软删类别并返回 `deleted_objects`；`ensure_category()` 不改已有类别状态 |
| `ImageAnnotation` | [services/dataset/codec.py](../../anylabeling/services/dataset/codec.py) | 一张图的标注载荷（shapes/flags/tags/description/split/relations/extra/归属） | dataclass 字段 | `DatasetRepository`、导入器、测试 | 无（纯数据） | 与 `Shape.to_dict()` 的字段契约对齐；修改 shape 字段时同步 `shape_to_row`/`row_to_shape` 与往返测试 |
| `DatabaseLabelFile` | [file_session.py](../../anylabeling/views/labeling/file_session.py) | DB 模式的轻量 label-file 载体，让 `load_file` 的公共尾部无需区分 JSON/DB | `filename`、`image_data`、`resolved_image_path`、`shapes`、`flags`、`other_data` | `FileSession` | `Shape`、`ImageAnnotation` | P1 新增；只实现 `FileSession`/`LabelFile` 消费到的字段，不要扩成第二个 `LabelFile`；`filename` 用图片路径，保存由 repository 接管 |
| `TrashDialog` | [widgets/trash_dialog.py](../../anylabeling/views/labeling/widgets/trash_dialog.py) | 回收站列表：恢复/永久删除/清空；文件移动与 DB 软删/恢复 | `repository`、`root`、`changed`；`refresh()`、`_restore()`、`_purge()`、`_empty()` | `FileSession.show_trash_dialog()` | `DatasetRepository`、`.trash/<image_id>/` | P3a 新增；恢复时先移动文件再改 DB，失败回滚文件；删除前检查原路径冲突；来源 JSON 不随删 |
| `FramelessWindow` | [window.py](../../anylabeling/widgets/frameless/window.py) | 窗口 chrome：启动形态、标题栏/菜单嵌入、全屏、原生 hit test | `frameless`、`menu_bar`、`title_bar`；`toggle_fullscreen()`、`nativeEvent()` | `MainWindow`；`test_frameless_window.py` 覆盖 | Qt、`FrameMenuBar`、`TitleBar`、`window_state` | 启动后不改形态；Windows 原生行为需实机回归；`menuBar()` 覆写必须保留原生模式路径 |
| `FrameMenuBar` | [menu_bar.py](../../anylabeling/widgets/frameless/menu_bar.py) | 真实 `QMenuBar` 与顶层菜单显隐 | `add_menu()`、`set_menu_visible()`、`visibility_state()`、`menu_visibility_changed` | `FramelessWindow`、`MainWindow`；测试 | Qt | 显隐用 `QAction` 可见性，不要重排菜单；溢出依赖 Qt 内建 extension 按钮 |
| `FileTableWidget` | [file_list/table.py](../../anylabeling/views/labeling/file_list/table.py) | 六列文件表控件（列宽自适应、右键、多选手势、`Ctrl+A` 全选并认领 `ShortcutOverride`、QListWidget 兼容表面） | `fill_name_column()`、`count()`、`selectedItems()`、`currentItem()`、`selected_rows()`、`selection_only_gesture()`；配合 `FileTableItem`/`FileNameDelegate` | 由 `FileListController` 创建；直接类名测试引用 0，行为经 `test_file_table.py` 间接覆盖 | Qt、`file_list.constants` | 行/列/排序/批量语义在 `FileListController`，改表格显示时两边都要看；`_auto_fill_name_column`/`_adjusting_columns` 参与列宽持久化判据；`_selection_only_gesture` 是“Ctrl/Shift 只选不打开”的唯一判据，不要改回 `QApplication.keyboardModifiers()`（会被同进程残留键态污染）；`Ctrl+A` 的 `ShortcutOverride` 认领要保留（fork.94 起 `Ctrl+A` 已无应用级动作，但用户仍可在设置里绑一个） |
| `StatisticsTable` | [statistics_table.py](../../anylabeling/views/labeling/widgets/statistics_table.py) | 类别×划分统计展示与点击过滤（含合计行/合计列） | `_statistics`；`set_entries()`、`refresh()`、`cell_filter()`、`header_filter()` | 源码 1 次；`LabelingWidget`；测试 4 次 | `dataset_statistics`、Qt | 类别单元格按图片数、合计行按文件数；合计行×划分列给 split、类别行×合计列给 label、右下角给 `all_images`（清空搜索）；修改统计口径时必须同步 `StatisticsFilter` 和搜索转义 |
| `TagLibraryWidget` | [tag_library.py](../../anylabeling/views/labeling/widgets/tag_library.py) | “图像属性”页标签库：只列未添加标签、搜索、收起/展开、点击 | `set_entries()`、`set_editing_enabled()`、`set_collapsed()`；`tag_clicked` 信号 | `LabelingWidget.tag_library_widget`；`test_tag_library_widget.py` 直接测试，`test_file_table.py` 覆盖点击写盘 | Qt、标签条目数据由宿主（`DatasetRepository.tag_counts()` 查询后）注入 | 视图不负责写盘：点击只发 `tag_clicked`，由 `LabelingWidget._on_tag_library_tag_clicked()` 立即保存并盖章；条目在回调里重建，点击用 `QTimer.singleShot(0)` 延后发出，避免在 `itemClicked` 内删除该 item |
| `LabelManagerPanel` | [label_manager.py](../../anylabeling/views/labeling/widgets/label_manager.py) | “类别”页：跨文件范围改名/删除对象 + 会话级显隐/锁定/颜色 + 实时刷新 + 类别排序 + 生命周期状态与批量操作（fork.85） | `table`、`from_input`/`to_input`/`range_button`、`move_up_button`/`move_down_button`；`invalidate()`、`ensure_built()`、`rebuild()`、`flush_refresh()`、`apply_changes()`、`move_selected_category()`、`selected_label()`、`set_editing_enabled()`、`_apply_status()`、`_delete_categories()` | `LabelingWidget.label_manager_widget`；`test_label_manager.py` 直接测试，`test_file_table.py` 覆盖托管与门禁联动 | `label_info`、`unique_label_list.lock_states`、`label_dialog` 历史、`DatasetRepository`（DB-only）、Qt、`utils/label_status` | `Go` 是范围改名的写盘边界；状态/批量操作立即写库（需登录）；`invalidate()` 只在“类别”页是当前页时用 120ms 定时器重建，隐藏时只置脏；重建保留用户选的 `From`/`To`；表格为 `ExtendedSelection`，右键对一个/多个类别执行启用/预留/停用/删除；批量删除在确认框列出类别/活动对象/回收站对象数量，确认后连同对象一起软删（取消不改动）；面板已改为 DB-only（fork.117 删除 JSON 扫描与 `TagCatalog` 分支）：类别与计数统一查 `DatasetRepository.category_counts()`，范围改名/删除走 `rewrite_categories()`（不写 `editor`/`modified_at`），类别状态/删除连对象走 `set_category_status()`/`delete_categories()` |
| `Canvas` | [canvas.py](../../anylabeling/views/labeling/widgets/canvas.py) | 鼠标交互、事件编排、绘制协调、历史/选择/分组/旋转与兼容门面；几何/掩码/Cuboid/关系/评估、笔刷/魔术棒工具、渲染管线委托 `canvas_*` 模块 | `shapes/current/selected_shapes/shapes_backups/scale/pixmap`；`finalise()`、`load_shapes()`、`paintEvent()`；兼容 property（评估显示、`_brush_*`、`_magic_wand_*` 等） | `LabelingWidget`；测试 24 次（18 文件）+ `test_canvas_helpers.py`（10 例） | `Shape`、`AutoLabelingMode`、`canvas_geometry/cuboid/mask/evaluation/relations/brush/magic_wand/renderer`、OpenCV/NumPy、Qt | 列表与画布共享 `Shape`；改坐标或缓存时需同步撤销快照、选择状态和重绘；fork.112 后 4409 行/246 方法（原 242 签名保留），30 信号仍在 Canvas；工具/renderer 经 host 访问 Canvas，必须经兼容包装以保持 monkeypatch 语义 |
| `BrushEditTool` / `MagicWandTool` | [canvas_brush.py](../../anylabeling/views/labeling/widgets/canvas_brush.py)、[canvas_magic_wand.py](../../anylabeling/views/labeling/widgets/canvas_magic_wand.py) | Canvas 工具状态机：编辑笔刷 target/掩码基线/undo-redo/punch/hole；魔术棒选区预览/阈值拖拽/完成多边形 | `BrushEditTool`（38 方法）、`MagicWandTool`（10 方法）；状态通过 Canvas 兼容 property 暴露 | `Canvas` 包装；`test_canvas_helpers.py`、`test_brush_edit.py`、`test_magic_wand.py` | `canvas_mask`、`Shape`、Qt、OpenCV/NumPy | 工具不 import `canvas`；内部调用绕回 Canvas 包装以保持 monkeypatch 语义；`is_brush_mode`/`brush_radius`/`is_magic_wand_mode` 等配置仍由 Canvas 持有 |
| `CanvasRenderer` | [canvas_renderer.py](../../anylabeling/views/labeling/widgets/canvas_renderer.py) | Canvas 渲染管线：`paint_canvas` 编排 + 8 个 pass（compare-left/loading/KIE/masks/grid/crosshair/attributes/compare-split） | `paint_canvas()`（346 行，含 shapes/degrees 与 labels/text 主循环）、`_paint_bitmap()`、8 个 `_paint_*` pass | `Canvas._paint_canvas()`；`test_display_modes.py`、`test_groups.py`、`test_canvas_helpers.py` | `Shape`、`Qt`、OpenCV/NumPy、Canvas host | 绘制顺序、`Shape.scale`、颜色恢复与 `p.end()` 时机必须保持；`paintEvent`、`_paint_groups`/`_paint_rotation_handles`/`_display_color`、`render_visualization` 仍在 Canvas；labels/shapes/degrees 主循环已随 `paint_canvas` 迁入 renderer |
| `Shape` | [shape.py](../../anylabeling/views/labeling/shape.py) | 标注数据、序列化、几何与绘制 | `label/points/holes/group_id/other_data/shape_type`；`to_dict()`、`load_from_dict()`、`make_path()`、`move_by()`；`holes` 为 polygon 的内环列表 | 源码 `Name`/`Attribute` 引用 219 次（89 个文件）；测试 114 次（41 个文件）（2026-12-29 口径） | Qt、图像/几何工具、logger | 新字段须同步 `KEYS/to_dict/load_from_dict`；`locked` 被序列化移除，不能当作已持久化字段；`holes` 仅在非空且 `shape_type == "polygon"` 时写出，`make_path()` 用奇偶填充，空 holes 必须保持原路径（`test_shape_copy` 精确断言） |
| `LabelFile` | [label_file.py](../../anylabeling/views/labeling/label_file.py) | XLABEL JSON **只读**输入适配与图片字节读取（`save()` 已于 fork.119 删除） | `shapes/flags/image_path/image_data/other_data`；`load()`、`load_image_file()`、`is_label_file()` | 源码 `Name`/`Attribute` 引用 3 次（3 文件）；测试 18 次（6 文件） | `Shape`、`core.schema`/本地 schema、`.utils`、PIL、文件系统（不引用 `LabelConverter`） | 只读兼容边界：加载时忽略旧 `checked`、保留 `other_data`/扩展字段与相对路径解析；内部写库只走 `DatasetRepository.save_annotation()`，不得再添加 JSON 写盘 |
| `LabelConverter` | [services/formats/label_converter.py](../../anylabeling/services/formats/label_converter.py)（旧视图路径为 27 行 shim） | XLABEL 与 YOLO/VOC/COCO 等格式互转及坐标计算；YOLO 行编解码委托 `adapters/yolo` | `classes/pose_classes/custom_data`；`yolo_to_custom(..., write=False)`、`custom_to_yolo(..., data=)`、`custom_to_coco()` 等 | CLI、上传/导出工具、测试（`LabelFile` 不引用它）；测试引用 98 次（9 文件） | `core`、`services/formats`、OpenCV、NumPy、XML/YAML/JSON | 新格式需同步任务表、扩展名、CLI 分支和成对转换方法；注意四点矩形、归一化及旋转坐标约定；`custom_to_yolo` 的 `data=` 供数据库导出绕过 JSON，seg 模式接受矩形/四边形并转多边形（fork.87）；fork.112 起实现 Qt-free，YOLO 导入/导出/数据集导入/训练物化共用 `parse_yolo_rows`/`read_label_payload`/`encode_lines`/`count_label_rows`/`remap_yolo_lines` |
| `ModelManager` | [model_manager.py](../../anylabeling/views/labeling/model_manager.py)（fork.112 从 services 迁入） | 模型配置、下载、加载线程、推理入口、目录扫描和信号；模型构造委托 `InferenceSession` | `loaded_model_config`、两类线程及锁；`load_model()`、`predict_shapes[_threading]()` | `AutoLabelingWidget`；测试 21 次（5 文件） | `InferenceSession`、`GenericWorker`、配置、模型目录、结果 DTO、`image_bridge`、`core.Shape`↔视图 `Shape` | 修改加载顺序须保留旧模型卸载、锁和线程清理；目录扫描还须兼容默认/旧位置；`predict_shapes()` 必须保留 QImage→numpy 与 `core.Shape`→视图 `Shape` 边界转换；93 类型注册表在 `services/inference/registry.py` |
| `Model` | [model.py](../../anylabeling/services/auto_labeling/model.py) | 模型公共接口、权重定位、下载与校验 | `config/output_mode`；`get_model_abs_path()`、`predict_shapes()`、`unload()` | 46 个直接子类（2026-12-27 复核仍为 46）；由 manager 动态构造；测试类名引用 2 处 | `core.image`/`core.i18n`/`core.logging`、配置、模型目录、网络、本地权重（`load_image_from_filename` 静态方法会读 `<stem>.json` 内嵌 `imageData` 兜底） | 路径逻辑会删除无效缓存并重下；自定义目录、取消下载和校验子进程需一起考虑 |
| `OnnxBaseModel` | [build_onnx_engine.py](../../anylabeling/services/auto_labeling/engines/build_onnx_engine.py) | ONNX Runtime session 与输入输出封装 | `ort_session/providers/sess_opts`；`get_ort_inference()` | 40 处（34 个文件）；各模型适配器组合使用；直接测试引用 0 | ONNX、ONNX Runtime | provider 和 session 选项被 40 处共享；改 CPU/GPU 选择需检查所有可选运行环境 |
| `UltralyticsDialog` | [ultralytics_dialog.py](../../anylabeling/views/training/ultralytics_dialog.py) | 工厂函数：构造 `UltralyticsTrainingWindow(TrainingWindow)` 并注入 `UltralyticsController`，保留公开名 | `UltralyticsDialog(parent=None, session=None)` 返回 `TrainingWindow`（`UltralyticsTrainingWindow` 实例） | `LabelingWidget`（菜单入口）；测试经工厂构造 | `TrainingWindow`、`UltralyticsController`、`ultralytics_page` | 41 行工厂（T23 增 `session` 参数后）；数据页在 `TrainingWindow` 的 `DatasetPanel`，配置在 `UltralyticsConfigPage`，控制器在 `ultralytics_controller.py`；新增框架不得复制 shell，只新增控制器 + 菜单项 |
| `TrainingManager` | [trainer.py](../../anylabeling/services/auto_training/ultralytics/trainer.py) | 训练子进程、停止状态和事件分发 | `training_process/is_training/stop_event`；`start_training()`、`_run_training()` | 源码 2 次；模块级 manager 和测试；测试 3 次 | 两种 worker、payload、进程树工具 | 改参数或事件必须同步两套协议、worker 白名单及解析器；payload 清理由 `finally` 负责 |
| `ExportManager` | [exporter.py](../../anylabeling/services/auto_training/ultralytics/exporter.py) | 内部/外部导出、依赖处理和导出状态 | `export_process/is_exporting/stop_event`；`start_export()`、两类 export worker | 源码 2 次；训练对话框；测试 5 次 | Ultralytics、外部 worker、自动标注配置 | 内部导出并非子进程，外部导出才是；修改停止或日志逻辑不能混用两条路径 |
| `AnnotationDocument` | [model.py](../../anylabeling/views/labeling/pointcloud/model.py) | 点云标签/三维框文档状态与撤销 | `_labels/_baseline/_dirty_count/_undo/_cuboids`；`assign_semantic()`、实例编辑、`undo/redo()` | 源码 1 次；PointCloudDialog；测试 7 次 | `Frame`、`Cuboid`、NumPy | 修改写入必须同步计数、baseline、revision 和锁；外部数组视图只读，不应绕过 |
| `Cuboid` | [cuboid.py](../../anylabeling/views/labeling/pointcloud/cuboid.py) | 三维框校验和几何算法 | `center/size/rotation/locked`；`corners()`、`contains()`、`resized()`、`rotated()` | 源码 12 次；文档、视口和导入导出；测试 23 次 | NumPy、几何常量 | 导出直接使用 center/rotation/scale；修改旋转顺序或尺寸约束须检查所有格式 |
| `PPOCRPipeline` | [pipeline.py](../../anylabeling/views/labeling/ppocr/pipeline.py) | 服务探测、远程解析、结果规范化和取消 | 服务/API 设置；`parse_record()`、三类远程请求、结果规范化 | 源码 3 次；Dialog、PipelineWorker；测试 13 次 | DataManager、requests、PIL、渲染工具 | 官方 API、自建文档和逐页接口须分别修改；取消逻辑还涉及请求辅助线程 |
| `PPOCRDataManager` | [data_manager.py](../../anylabeling/views/labeling/ppocr/data_manager.py) | 文件记录、JSON 结果和 API 设置持久化 | 根目录及记录路径；`scan_records()`、`import_files()`、`save_record_data()` | 源码 2 次；Dialog、Pipeline；测试 3 次 | 本地文件、PIL/QtPdf、配置常量 | 删除记录会联动源文件、JSON 和图像目录；修改命名或 `_ppocr_meta` 需保留旧记录兼容性 |
| `VideoClassifierDialog` | [video_classifier_dialog.py](../../anylabeling/views/labeling/widgets/video_classifier_dialog.py) | 视频、时间段、撤销、AI 和导出状态 | `_sidecar/_dirty/_undo_stack` 及 worker 集合；`load_video()`、`_save_sidecar()`、`closeEvent()` | 源码 3 次；主标注窗口及测试；测试 4 次 | SidecarData、VideoLoadWorker、导出控制器、ffmpeg/HTTP | 必须保留迟到 worker 过滤和关闭时保存/释放顺序，避免旧结果写入新视频 |
| `TrainingWindow` | [training_window.py](../../anylabeling/views/training/training_window.py) | 公共训练壳：Data/Config/Train 三 tab、Data 页装配、环境、日志、启停/导出状态机、设置与预设、导出注册 | `controller`、`data_panel`、`config_widgets`；`stop_training()`、`prepare_for_application_close()`、`state_changed` | `UltralyticsController`/`RFDETRController` 工厂；测试经 `test_training_window.py`、`test_training_windows.py` | `DatasetPanel`、`TrainingFrameworkController`、训练设置读写、Qt | 壳不得 import 具体框架；新增框架只加控制器 + 菜单项；`closeEvent` 只保存设置并 `hide()`（`event.ignore()`），非忙时释放数据页只读句柄，**不调用 `stop_training`**（训练后台继续；停止训练由停止按钮或 `prepare_for_application_close()`/应用退出确认处理）；业务编排放在 `views/training` 控制器中 |
| `DatasetPanel` | [dataset_panel.py](../../anylabeling/views/training/dataset_panel.py) | 训练数据页：数据源选择（库/YAML）、数据集下拉、概览、5 个 tab 的矩阵、类别映射与导出提醒 | `dataset_tabs`、`source_database`、`snapshot()`、`class_mapping_plan()`、`set_dataset_path()`、`reload_dataset()` | `TrainingWindow`；`UltralyticsController`/`RFDETRController` 经壳复用；测试 `test_dataset_panel.py`、`test_db_dataset.py` | `services/training/dataset`、`services/formats`、`views/common` 图表、Qt | 页面不得 import `services/auto_training/*`；框架差异只能经 `path_resolver`/`log_message` 注入；数据集内容与快照读取经 `open_dataset_source()` 门面（不直接查数据集库 SQL）；**例外**：`RegistryStore` 只读介质不可写时 `_registry_entries_read_only()`（`dataset_panel.py:247-275`）直接用 `sqlite3.connect(...?mode=ro)` 查 `platform.db` 的 `dataset_registry`；字号必须用 `qss_font(FONT_*)` |
| `EvaluationPanel` | [evaluation_panel.py](../../anylabeling/views/labeling/widgets/evaluation_panel.py) | 评估页签：模型/范围选择与守卫、运行/取消、指标摘要、TSV 复制、只读预测叠加层与“推理”列同步（T35 起准备下沉 `preparation.py`；fork.140 按数据集隔离；**fork.141 起模型列表存当前库 `evaluation_model` 表**） | `model_combo`、`model_configs`（由 `list_dataset_model_entries` 解析 DB 条目/快照生成）、`_session_only_models`（仅只读会话条目）；`focus_model`、`_import_model`、`_add_model_to_dataset_list` | `MainWindow` 右侧 tab、自动标注模型“评估”按钮（`focus_model`） | `QtWidgets.QWidget`、`EvaluationStore`（`self.store.db`）、`preparation.py`、`model_library.py`（DB + 快照解析 Qt-free） | 文件 **1496** 行（类 **1432** 行、`67` 方法）；fork.142 起模型源叠加层/推理列/指标区按各图最新完成结果合并显示（外部 CSV 仍按单轮 run） |
| `EvaluationController` / `EvaluationWorker` | [evaluation_controller.py](../../anylabeling/views/labeling/evaluation_controller.py)、[evaluation_worker.py](../../anylabeling/views/labeling/evaluation_worker.py) | 评估控制器（worker 生命周期、`EvaluationStore` 写入、取消/关闭）与 QThread 适配器 | `start()`、`cancel()`、`shutdown()`、`worker`/`pending_run_id`；`EvaluationWorker.run()`；信号 `progress_changed`/`run_completed`/`run_failed`/`worker_finished` | `EvaluationPanel`；`test_evaluation/` 覆盖 | `EvaluationEngine`、`EvaluationStore`、Qt | 控制器不得操作 UI 控件；`EvaluationWorker` 只做线程/信号适配，推理在 `EvaluationEngine`；关闭时先 interrupted 再等 3s |
| `EvaluationEngine` / `EvaluationStore` | [services/evaluation/runner.py](../../anylabeling/services/evaluation/runner.py)、[store.py](../../anylabeling/services/evaluation/store.py) | Qt-free 评估引擎（任务循环、模型加载、推理、匹配/指标）与结果存储（evaluation_run/image/prediction） | `EvaluationEngine.run()`/`run_metrics()`；`create_run()`、`add_image_result()`、`finish_run()`、`latest_completed_run()`/`latest_completed_runs_by_model()` | `EvaluationController`/`EvaluationWorker`；`test_evaluation/` 覆盖 | `DatasetDatabase`/`DatasetRepository`、`InferenceSession`、`core.image`、`provenance` | fork.112 后 `runner.py` 不再 import Qt 或 `views`；模型解析走 `services/inference/session.get_model_class`（公开注册表）；评估表与标注表分离，算法/指标口径变更需同步 schema 与 CSV/UI |
| `ExternalPredictionImportDialog` / `ExternalPredictionController` / `ExternalRunPlan` | [external_prediction_import_dialog.py](../../anylabeling/views/labeling/widgets/external_prediction_import_dialog.py)、[external_prediction_controller.py](../../anylabeling/views/labeling/external_prediction_controller.py)、[external_predictions.py](../../anylabeling/services/evaluation/external_predictions.py) | T30 外部 CSV 预测：导入对话框（任务/编码/校验摘要/0 预测确认）、后台 ImportJob 控制器、外部运行 plan（目标图/预测/错误计数） | `ExternalRunPlan` 字段；`ExternalPredictionController.start/cancel/is_running/shutdown`；`prepare_external_csv`/`execute_external_run` | `EvaluationPanel`；`tests/test_evaluation/test_external_predictions.py`、`test_external_prediction_panel.py` | Qt、`ImportJob`/`ImportJobRunner`、`DatasetRepository`、`EvaluationStore`、`compute_metrics`、`snapshot_hash` | CSV 只作预测输入；不改 schema；缺 confidence 时 AP/mAP 为 `None`；plan/params 字段需与服务同步；未实现“全部运行”历史 |
| `ImportDestinationDialog` / `InboxTransferDialog` / `InboxLedgerDialog` / `TransferPlan` | [import_destination_dialog.py](../../anylabeling/views/labeling/widgets/import_destination_dialog.py)、[inbox_transfer_dialog.py](../../anylabeling/views/labeling/widgets/inbox_transfer_dialog.py)、[inbox_ledger_dialog.py](../../anylabeling/views/labeling/widgets/inbox_ledger_dialog.py)、[inbox_transfer.py](../../anylabeling/services/dataset/inbox_transfer.py) | T31 收件箱/去向/转移：目标选择、Move/Copy、冲突裁决、台账只读查看与转移计划（来源/目标/冲突/解析后路径） | `ImportDestinationDialog.selected_target()`；`InboxTransferDialog.selected_target()/selected_mode()`；`plan_inbox_transfer()`、`execute_inbox_transfer()`、`list_transfers()` | `FileSession`；`tests/test_labeling/test_inbox_flows.py`、`tests/test_dataset_db/test_inbox_transfer.py` | Qt、`services/dataset/inbox.py`、`inbox_transfer.py`、`DatasetDatabase/Repository`、`platform.db` | 收件箱是普通数据集库；Move 硬删源行/文件；台账不自动清理；转移当前同步执行；冲突仅跳过/保留来源新副本/取消，不合并 |
| `TriageReminderDialog` | [triage_reminder_dialog.py](../../anylabeling/views/labeling/widgets/triage_reminder_dialog.py) | T32 30 天未处理提醒：总数/按状态计数/最旧天数/最旧 20 条、Open Inbox/Close、无提醒/无收件箱 | `set_summary()`；`open_inbox_requested` 信号；注入 `state_text` | `FileSession.check_triage_reminder()`；`tests/test_labeling/test_triage_reminder_dialog.py` | `services/dataset/triage.inbox_reminder`（经 host）、Qt | 只读查询/展示；不物化/不打开收件箱、不改状态/不清理；启动非模态、菜单总显示；仅显示最旧 20 条但计数为总数 |
| `TrainingLineageDialog` | [training_lineage_dialog.py](../../anylabeling/views/labeling/widgets/training_lineage_dialog.py) | T33 训练运行/图片血缘只读查询：By Image（路径/Browse/Check、Model/Run/Framework/Status/Started/Split/Content/Dataset）、Recent Runs（最近 50、选中运行前 200 张成员图片）、Refresh、空/错误态 | `platform_db_path` 注入；`lineage.runs_for_image/list_runs/images_for_run`；`Browse` 走 `views/file_dialogs.choose_open_file` | `FileSession.show_training_lineage()`/Train 菜单/文件表右键；`tests/test_labeling/test_training_lineage_dialog.py` | `services/training/lineage`、Qt、`file_dialogs` | 只读非模态；不创建/升级 platform DB、不写文件/标注/JSON、不要求登录、不进 operator gate、无删除/清理；表格不可编辑；最多 50 runs/200 images |
| `FormatImportResult` | [format_import.py](../../anylabeling/services/dataset/format_import.py) | T10 上传导入结果：`written`（目标图/对象数）、`unmatched`（源条目无目标）、`no_annotation`（目标无源）、`failed`；计数属性 | `import_voc/dota/coco/mot/mask/mmgd/odvg/ppocr/vlm_r1`；`store_annotation()` | `upload.py` 9 处理器；`tests/test_dataset_db/test_format_import.py` | `LabelConverter`、`annotation_import`、`DatasetRepository`（均 Qt-free） | 只写 DB、不写 JSON/不改源/不新建图片；单条失败不中止；文件级失败不部分写入；同名 stem 共享、PPOCR KIE 行格式、MMGD classes/阈值、MOT frame id 为边界（Mask 与 COCO RLE 孔洞导入已于 T27 补齐，残留边界见 §5.16/§5.20） |
| `DatasetCenterWindow` | [dataset_center.py](../../anylabeling/views/dataset_center.py) | 机器级数据集中心：注册表列表、渐进计数、概览/分布/标签、打开/重命名/缺失重定位、删除二次登录 + 备份 + 审计、合并入口 | `REMOTE_TIMEOUT`、`_fill_table()`、`_start_counter_fill()`、`refresh()`、`_new_empty_dataset()` | `MainWindow`（菜单/芯片）；`test_widgets/test_dataset_center.py` 覆盖 | `RegistryStore`、`DatasetRepository`、`merge`、Qt | 列表只读注册表，计数由定时器逐行填充；UNC 远程条目不得在主线程同步打开；删除必须二次登录 + 备份 + 事件留痕；合并规则在 `services/dataset/merge.py`，窗口不自行按名称映射类别 |
| `RegistryStore` | [registry.py](../../anylabeling/services/dataset/registry.py) | 机器级 `platform.db` 的数据集注册表：登记、状态机（active/missing/deleted）、最近打开、事件审计 | `list()`、`add_from_folder()`、`touch()`、`mark_missing()`、`relocate()`、`mark_deleted()`、`events()`、`check_dataset()` | `FileSession`、`DatasetCenterWindow`、训练数据集下拉；`test_dataset_db/test_registry.py` 覆盖 | `app_state.ensure_app_schema()`、sqlite3 | 只存路径/显示名/状态，不缓存概览计数；数据集库 `xanylabeling.db` 与机器级 `platform.db` 必须分清；注册失败只记日志、不阻塞打开数据集 |
| `WindowManager` | [window_manager.py](../../anylabeling/views/window_manager.py) | 多窗口注册、数据集写者/读者归属与读写/只读模式、跨窗口设置与主题广播（T12 方案 B fork.134；2A fork.137 扩为写者+读者模型） | `register_window()`、`claim_dataset()`/`add_reader()`/`set_writer()`/`dataset_mode()`/`release_dataset()`、`broadcast_settings()`/`broadcast_theme()` | MainWindow、`FileSession`（经窗口归属属性访问）；`test_multi_window.py` 10 项覆盖 | Qt 顶层窗口注册表与模式状态（实例由 MainWindow/应用侧持有） | 文件 315 行（类 245 行、18 方法）；写者关闭后读者保持只读、不自动升级（须显式接管）；归属守卫只管本应用主窗口，多进程同库写与 2B 双写未做（本次核对补录，fork.134–137 建表时遗漏） |
| `ImportJob` / `ImportJobRunner` | [services/dataset/import_job.py](../../anylabeling/services/dataset/import_job.py)、[views/labeling/import_job_runner.py](../../anylabeling/views/labeling/import_job_runner.py) | 图片/文件夹导入的后台扫描与执行：服务层线程+事件队列，视图层 QTimer 轮询进度/取消/终态 | `ImportJob(task)`、`cancel()`、`drain()/poll()/next_event()`、`create_image_import_scan_job()`/`create_image_import_execute_job()`；`ImportJobRunner.start()/cancel()/is_running()`；信号 `progress_changed`/`finished`/`failed`/`cancelled` | `FileSession._import_images_into_dataset()`；`tests/test_dataset_db/test_import_job.py`、`tests/test_labeling/test_import_job_runner.py` | 标准库 `threading`/`queue`（服务）；Qt `QTimer`（runner）；`image_import` | 服务层严格 Qt-free；任务通过 `progress(done,total)`/`cancel_check()` 协作；终止事件恰好一个；`cancelled_result`/`cancel_exceptions` 统一取消语义；runner 只在主线程发信号、不跨线程动 UI；数据库连接由任务线程自行打开 |

### 8.2 DTO、异常和支撑类归并

- `AutoLabelingResult`、`AutoLabelingMode`、SAHI `ObjectPrediction`、`Frame`、`ClassDefinition`、`PPOCRFileRecord`、`SidecarData`、`Segment`、`ExportConfig` 按 DTO/值对象归并；
- `GenericWorker`、各 Qt 信号 redirector、模型/视频 worker 属于线程与事件适配器；
- `LabelFileError`、`PoseGroupError`、`PoseClassError` 等异常不逐个展开；
- XLABEL 常量和模板集中于 [core/schema.py](../../anylabeling/core/schema.py)（旧 [views/labeling/schema.py](../../anylabeling/views/labeling/schema.py) 为兼容 shim）。
- T35 运行准备结果载体与空任务异常：`PreparedModelRun`（dataclass：`run/tasks/params/snapshot_hash/load_errors` 与 `image_count` 属性）与 `NoMatchingEvaluationImagesError`（携带 `load_errors` 元组），均在 Qt-free 的 `services/evaluation/preparation.py`。
- 视图门禁与训练会话辅助类（满足部分核心特征但体量/入口集中，结构见专节）：`ReadOnlyGate`（fork.137 只读写入门禁，`views/labeling/operator/read_only.py` 共 169 行，见 §5.32）、`TrainingSession`/`TrainingSessionRegistry`（T23 训练多会话隔离，`services/training/runtime/session.py` 245 行/2 类，见 §5.21）；DTO/数据类如 `VQABatchResult`/`ChatBatchResult`/`ChatImportResult`、`TriageError`/`TriageTransitionError`/`LineageError` 等异常与 `FormatImportResult` 结果载体按职责归并不逐个展开（`FormatImportResult` 因跨 9 格式写库接口已列上表）。

## 9. 类级关系图

### 9.1 核心类总览

下图与 SVG/JPG 资源仍是 fork.3 的 18 类历史总览；fork.4 新增的 `OperatorStore`/`OperatorService`/`OperatorBar` 及归属写入关系见 §5.6，fork.7 的 `FramelessWindow`/`FrameMenuBar` 见 §5.7，fork.104 之后的 `TrainingWindow`/`DatasetPanel`/`EvaluationPanel` 等见 §8 与 §6.1。当前结构定位以 §4/§5/§6.1/§8/§10 为准。

[![核心类关系总览](code_structure_assets/core_classes_overview.jpg)](code_structure_assets/core_classes_overview.svg)

[打开 SVG 矢量图](code_structure_assets/core_classes_overview.svg)

<details><summary>展开 Mermaid 源码</summary>

```mermaid
classDiagram
    LabelingWidget *-- Canvas : canvas
    LabelingWidget *-- FileListController : files（T8）
    FileListController *-- FileTableWidget : table
    FileTableWidget ..> FileTableItem : 单元格
    LabelingWidget *-- OperatorGate : operator_gate（T8）
    OperatorGate ..> OperatorService : 会话与门禁
    LabelingWidget *-- AutoLabelingHandoff : auto_labeling_handoff（T8）
    AutoLabelingHandoff ..> AutoLabelingMode : 占位标记
    LabelingWidget *-- StatisticsTable : statistics_table
    StatisticsTable ..> LabelingWidget : StatisticsFilter 反筛
    Canvas o-- Shape : shapes
    LabelingWidget ..> LabelFile : 旧兼容只读 load（主链路经 FileSession）
    LabelFile ..> Shape : 反序列化
    LabelingWidget ..> ModelManager : 经 AutoLabelingWidget
    ModelManager ..> Model : 动态构造
    ModelManager ..> OnnxBaseModel : 经模型适配器
    LabelingWidget ..> UltralyticsDialog : 训练入口
    UltralyticsController ..> TrainingManager : 训练
    UltralyticsController ..> ExportManager : 导出
    LabelingWidget ..> AnnotationDocument : 经 PointCloudDialog
    AnnotationDocument o-- Cuboid : 三维框
    LabelingWidget ..> PPOCRPipeline : 经 PPOCRDialog
    PPOCRPipeline *-- PPOCRDataManager : 持久化
    LabelingWidget ..> VideoClassifierDialog : 视频工作区
```

</details>

T8 说明：新增的 `FileListController`/`OperatorGate`/`AutoLabelingHandoff` 是普通 Python 类（非 QObject），由 `LabelingWidget` 持有；动作表与工作区装配是无状态函数，未画入类图。

### 9.2 标注主链路局部图

```mermaid
classDiagram
    direction LR
    MainWindow *-- LabelingWrapper : labeling_widget
    LabelingWrapper *-- LabelingWidget : view
    LabelingWidget *-- FileTableWidget : file_list_widget
    LabelingWidget *-- StatisticsTable : statistics_table
    StatisticsTable ..> LabelingWidget : StatisticsFilter 反筛
    LabelingWidget --|> QWidget : T34/fork.138 起继承 QtWidgets.QWidget（原 LabelDialog 继承已去除）
    LabelingWidget *-- LabelDialog : label_dialog 组合
    LabelingWidget *-- Canvas : 构造并注入配置
    LabelingWidget *-- LabelListWidget : label_list
    LabelingWidget ..> LabelFile : 仅旧兼容只读 load（save 已删）
    LabelingWidget ..> Shape : 创建与修改
    Canvas o-- Shape : shapes/current/line
    Canvas ..> LabelingWidget : Qt 信号回调
    LabelListWidget *-- LabelListWidgetItem : 模型项
    LabelListWidgetItem o-- Shape : UserRole 共享引用
    LabelListWidget --> Canvas : 外部赋值 canvas
    LabelFile ..> Shape : load_from_dict
```

### 9.3 自动标注局部图

```mermaid
classDiagram
    direction LR
    LabelingWidget *-- AutoLabelingWidget : auto_labeling_widget
    AutoLabelingWidget *-- ModelManager : model_manager
    ModelManager ..> GenericWorker : 加载与推理任务
    ModelManager ..> InferenceSession : 委托模型生命周期
    InferenceSession ..> Model : 经注册表按 type 构造
    ModelManager ..> AutoLabelingResult : Qt 信号
    AutoLabelingWidget ..> AutoLabelingResult : 转发父窗口
    Model ..> AutoLabelingResult : predict_shapes 返回
    Model ..> Model : load_image_from_filename 静态方法自读 <stem>.json 内嵌图兜底
    YOLO --|> Model : 间接模型基类示例
    RemoteServer --|> Model : 远程适配器
    YOLO *-- OnnxBaseModel : self.net 之一（另有 DnnBaseModel/TrtBaseModel 分支）
    RemoteServer ..> Shape : JSON 转图形
```

### 9.4 自动训练局部图

```mermaid
classDiagram
    direction LR
    LabelingWidget ..> UltralyticsDialog : start_training
    UltralyticsDialog ..> TrainingWindow : 工厂返回公共壳
    TrainingWindow *-- DatasetPanel : data_panel
    TrainingWindow *-- TrainingFrameworkController : controller（按框架注入一种实现）
    UltralyticsController ..|> TrainingFrameworkController
    DatasetPanel ..> DatasetSource : open_dataset_source()
    UltralyticsController ..> TrainingManager : 启动/停止
    UltralyticsController ..> ExportManager : 导出
    %% 注：TrainingManager 以 subprocess 驱动 worker.py 模块函数；ExportManager 内部导出在 Python 线程执行、外部导出才走子进程 worker.py（不虚构 worker 类节点）
    TrainingWindow ..> AutoLabelingWidget : 壳统一 load_custom_model_config()
    RFDETRDialog ..> TrainingWindow : 同一壳
    RFDETRController ..|> TrainingFrameworkController
```

训练 worker 是模块函数而非类，故未在类图中虚构节点；其进程协议见第 5、7 节。

### 9.5 专项子系统局部图

```mermaid
classDiagram
    direction LR
    LabelingWidget ..> PointCloudDialog : 延迟打开
    LabelingWidget ..> PPOCRDialog : 打开文档工作区
    LabelingWidget ..> VideoClassifierDialog : 可选 QtMultimedia
    PointCloudDialog *-- AnnotationDocument : document
    PointCloudDialog *-- CuboidViewport : viewport
    PointCloudDialog ..> FrameLoader : 后台加载
    FrameLoader ..> Frame : load_frame
    AnnotationDocument *-- Frame : frame
    AnnotationDocument o-- Cuboid : cuboids/undo
    Frame o-- Cuboid : frame cuboids
    PPOCRDialog *-- PPOCRDataManager : data_manager
    PPOCRDialog *-- PPOCRPipeline : pipeline
    PPOCRDialog *-- PPOCRPipelineWorker : 解析任务
    PPOCRPipeline *-- PPOCRDataManager : 持久化
    PPOCRPipelineWorker ..> PPOCRPipeline : parse_record
    PPOCRDataManager ..> PPOCRFileRecord : 扫描与更新
    VideoClassifierDialog *-- SidecarData : _sidecar
    VideoClassifierDialog ..> VideoLoadWorker : 后台探测
    VideoClassifierDialog ..> ExporterController : 导出控制
    SidecarData o-- Segment : segments
```

实线通常表示继承或持有，`o--` 表示共享对象聚合，点线表示调用、动态构造或事件依赖。`Canvas → LabelingWidget` 等回边是 Qt 协作关系，不据此直接认定 import 循环。

## 10. 解耦评估

除专门说明外，本节均有直接代码或静态统计证据【置信度：高】。运行影响未验证。

### 10.1 循环依赖

**A. 大循环分量已拆解；T38（2026-12-30）进一步切断 `triage → repository` 反向边。**当前按同一 AST 口径（618 个非生成文件，含函数内延迟 import；`from pkg import sub` 同时记录包 `__init__` 与 `sub` 模块边，即原 `graph3` 脚本口径；T38 未增删 `anylabeling` 文件、有内部依赖文件仍为 **448** 个）实测：**6 个大小 >1 的 SCC，sizes=`[3, 3, 3, 2, 2, 2]`，合计 15 个文件，最大 SCC 3 个文件**。对比：fork.137（T38 前）为 6 个 SCC `sizes=[4,3,3,2,2,2]` 共 16 文件（最大 4，T32 在 `services/dataset` 经一条函数内延迟边引入 4 文件环）；fork.112 为 5 个 `[3,3,2,2,2]` 共 12 文件；fork.111 为 6 个 `[120,8,3,2,2,2]` 共 137 文件。若只看模块顶层语句（不含函数内延迟 import、其余 `graph3` 规则相同），T38 后仍为 **4** 个 SCC（共 **10** 个文件：与 T38 前完全相同，因为 `triage→repository` 本来就是函数内延迟边，移除后 `triage` 不参与顶层 SCC，`dataset` 顶层环本就是 `__init__/importer/repository` 这 3 个文件；`repository` 与 `triage` 互不共环）。原 120 文件大分量（`services/auto_labeling` 适配器 → `model.py` → `views/labeling/utils`/`widgets/auto_labeling` → `ModelManager`）在以下 fork.112 改动后消失：
- `ModelManager` 迁到 `views/labeling`，模型适配器不再 import views；
- 日志/几何/图像/形状数据/i18n/schema 下沉 `core`，服务层不再依赖 `views`；
- `shape.py` 改用 `core.geometry`，去掉对 `utils` 包（包 `__init__` 会加载 `batch`）的依赖；
- `views/labeling/widgets/__init__.py` 改为**惰性再导出**（`__getattr__`），不再在 `from ...widgets import X` 时加载整棵控件树；
- `anylabeling/__init__.py` 延迟导出 CLI/check 助手、`config.py` 改为 `import anylabeling.configs`，消除了 `anylabeling` 包入口与格式层之间的静态环；
- `views/common/device_manager.py` 实现迁到 `core/device_manager.py`、`config.py` 改用 `core.logging`，消除后端运行时经 `app_info`/`config` 传递加载 `views` 的路径（`tests/test_architecture` 断言后端 import 后 `sys.modules` 无 `anylabeling.views*`）。

当前 SCC 明细（2026-12-30 T38 后，`graph3` 含延迟 import 口径，6 个 / 15 文件）：

| 大小 | 成员 | 性质 |
|---:|---|---|
| **3** | `services/dataset/{__init__,importer,repository}` | T38 切断 `triage→repository` 后 `triage` 已退出所有 SCC；本环为残余包聚合环：`__init__` 导出 `importer`/`repository`、`importer`→`repository`，而 `repository` 的 `from . import triage` 在 `graph3` 规则下同时产生指向父包 `dataset` 的边（`dataset/__init__ → importer → repository → dataset/__init__` 与 `dataset/__init__ → repository → dataset/__init__`）。纯模块对之间 `repository` 与 `triage` 已无环 |
| 3 | `views/labeling/{label_file, utils/__init__, utils/visualization}` | 视图聚合 `utils/__init__` 与 `visualization`/`label_file` 的既有小循环 |
| 2 | `views/labeling/utils/shape.py` ↔ `widgets/shape_converter_dialog.py` | 函数内延迟导入既有循环 |
| 2 | `anylabeling/widgets/frameless/{__init__,window}` | 无边框窗口包内部既有循环 |
| 2 | `services/auto_labeling/visualgd/datasets/{__init__,coco}` | 第三方模型目录内部既有循环 |

**B. 后续可选清理方向：**T38 已完成 `triage → repository` 反向解耦；`services/dataset` 残余 3 文件环来自包 `__init__` 聚合与 `repository.py` 的 `from . import triage` 父包边（可选小改为 `from .triage import <具体函数>` 去掉父包边，属后续另批最小优化，未纳入本次授权改动）；`utils/__init__.py` 仍较“胖”，可仿照 `widgets/__init__.py` 惰性化，从而消除 `label_file/utils/visualization` 3 文件环；`utils/shape.py` 与 `shape_converter_dialog.py` 可把 UI 启动器移出几何工具模块；`identity/__init__.py` 可仅保留显式导出名。它们都是小型既有循环，不再涉及服务→视图方向，优先于大规模重排。
### 10.2 扇入/扇出与最高耦合位置

统计为 **618** 个非生成 Python 文件的直接内部 import（其中 **448** 个文件有内部依赖；2026-12-29 按原 `graph3.py` AST 口径在 T35 后重算，T35 前 fork.137 为 617/447，fork.112 为 590/424），含函数内延迟 import，不含字符串动态分发。分类仅按本项目比例：高约为 ≥10%，中为 2%—10%，低为 <2%。

| 耦合位置 | 文件扇入/扇出 | 判断与原因 |
|---|---:|---|
| [model_manager.py](../../anylabeling/views/labeling/model_manager.py)（fork.112 迁入 views） | 1 / 13 | 配置/下载/线程/信号仍集中在 Qt 控制器；93 个模型类型映射已移出为 `services/inference/registry.py`（扇入 2 / 扇出 0，延迟 import 未计入静态边） |
| [shape.py](../../anylabeling/views/labeling/shape.py) | 19 / 2 | 较 fork.111 的 62 个扇入大幅下降：日志/几何/图像/形状数据已下沉 `core`，服务层改用 `core.Shape` 并在视图边界转换；剩余扇入主要来自视图控件与 `utils/__init__.py` 聚合导出 |
| [model.py](../../anylabeling/services/auto_labeling/model.py) | 47 / 7 | 扇入高；46 个直接子类，公共下载、模型目录、读取和抽象接口变更会跨模型传播；不再反向 import views |
| [label_widget.py](../../anylabeling/views/labeling/label_widget.py) | 1 / 41 | 当前 **2275 行**（`LabelingWidget` 类 2168 行、334 方法）；直接内部 import 由 28 增到 41（新增对拆分实现模块与后续服务的显式依赖）；它仍是“状态集中点”：宿主属性、Qt 事件与信号连接都在这里，但业务实现已下移到控制器 |
| [file_list/controller.py](../../anylabeling/views/labeling/file_list/controller.py)、[widgets/workspace.py](../../anylabeling/views/labeling/widgets/workspace.py)、[actions/builder.py](../../anylabeling/views/labeling/actions/builder.py)、[operator/gate.py](../../anylabeling/views/labeling/operator/gate.py)、[auto_labeling_handoff.py](../../anylabeling/views/labeling/auto_labeling_handoff.py) | 1/15、1/15、2/5、1/3、1/8（2026-12-29 `graph3` 实测；T8 初版曾为 1/13、1/13） | 五个“宿主回调型”模块：扇入少（主要被 `label_widget` 使用），扇出集中在 widgets/utils/services；它们通过宿主属性表反向调用宿主方法，属有意的视图装配耦合，不应被当作可复用的业务服务层 |
| [widgets/__init__.py](../../anylabeling/views/labeling/widgets/__init__.py) + [utils/__init__.py](../../anylabeling/views/labeling/utils/__init__.py) | 12/0、24/15 | `widgets/__init__.py` 已惰性再导出（直接边 0）；`utils/__init__.py` 仍较胖（扇出 15）并参与 `label_file`/`visualization` 3 文件环，使用少量工具仍可能触发额外模块加载 |

另需关注 [services/formats/label_converter.py](../../anylabeling/services/formats/label_converter.py)（当前 **2894 行**、`LabelConverter` 类 2551 行/53 方法，扇入 **4** / 扇出 8）与 [views/common/converter.py](../../anylabeling/views/common/converter.py)（扇入 1 / 扇出 2）：前者已 Qt-free 并委托 YOLO 适配器；旧 [views/labeling/label_converter.py](../../anylabeling/views/labeling/label_converter.py) 仅 **27** 行兼容 shim（fork.125 起）。`services/formats/adapters/yolo.py`（当前 **1469** 行，扇入 4 / 扇出 6）承接 YOLO 行编解码/布局，仍是格式层最大的单文件。

### 10.3 跨层引用、全局状态与隐式依赖

- **服务层反向依赖 UI 数据层（fork.112 已消除；T36 新增 `maintenance.py` 同样 Qt-free）：**2026-12-29（T35 后）静态复核显示，当前 **348** 个 `services/` 文件中 **0 个 import `views.*`、0 个使用 PyQt6/PySide6**（fork.111 为 63/320 与 63/320；fork.112 降至 329 个；此后各版本增量后达 337 个，fork.129 +2 `project_file`/`xalp_association`、fork.131 +4 `image_analysis`、fork.132 +2 `export/controller`/`source` 至 345 文件，T35 再 +1 `evaluation/preparation.py` 至 **346** 文件，仍 0/0）；`anylabeling/core/` 同样 0/0。原依赖由 `core` 承接：`core/logging.py` 被 68 个文件引用、`core/i18n.py` 57、`core/geometry.py` 51、`core/image.py` 49、`core/shapes.py` 49；`core` 模块全部由 `tests/test_architecture/test_backend_is_qt_free.py` AST 扫描守护。`services/evaluation/runner.py` 现为纯 Qt-free `EvaluationEngine`，QThread 适配器移入 `views/labeling/evaluation_worker.py`；`services/auto_training/ultralytics/{trainer,exporter}.py` 去除 redirector 类后 Qt-free，Qt redirector 与 RFDETR 信号管理器移入 `views/training/`；[services/formats/label_converter.py](../../anylabeling/services/formats/label_converter.py) 已迁入服务层，旧 [views/labeling/label_converter.py](../../anylabeling/views/labeling/label_converter.py) 只是兼容 shim（当前 **27** 行，fork.125 增 `rle_to_shapes` 导出后为 27 行）。**显式例外**：`views/labeling/model_manager.py` 与 `views/labeling/worker.py` 是 Qt 控制器，旧 `services/auto_labeling/{model_manager,worker}.py` 路径已迁移且不保留会重新引入 Qt 的兼容别名（调用方与测试路径同批更新）；纯数据模块 `logger`/`schema`/`label_converter` 则保留旧路径 shim。
- **视图对服务的依赖是正常方向：**当前 **56** 个 `views/` 文件 import `services`（fork.112 为 46 个）。格式层真实入口：`services/dataset/yolo_dataset.py` → `formats.registry.get_adapter("yolo")`；训练 DB→YOLO 物化 → `encode_lines(profile="training")`；上传/导出/CLI 的 YOLO 仍经 `LabelConverter` 外观委托共享原语（未改视图调用面）。`services/formats/{contract,registry,adapters/yolo}.py` 不 import Qt/views/`services.dataset`（`tests/test_formats/test_registry.py` 守护）。
- **UI 直接持久化访问与残留兼容旁路（2026-12-29 复核）：**早期报告所列三处旧例已修复/消除——① `vqa/utils.py:176-189` 已改为仅经 `label_payload_for_path(..., fresh=True)` 读库（worker 线程自开只读连接，源码注释明确 legacy sidecar 绝不读取；仅剩 L204–216 读取模型/供应商配置文件 JSON）；② `FileSession.delete_image_file()`/`delete_file()`（`file_session.py:3026-3030`）只是 2 行包装，统一走 `_trash_current_dataset_image()` 确认进回收站（不再删标签 JSON）；③ `LabelManagerPanel` 的 JSON 扫描/`json.dump` 分支已于 fork.117 删除。**仍存在的直接旁路**：`DatasetPanel._registry_entries_read_only()`（[dataset_panel.py:247-275](../../anylabeling/views/training/dataset_panel.py#L247-L275)）在 RegistryStore 只读介质打不开时直接 `sqlite3.connect(mode=ro)` 查 `platform.db`；`Model.load_image_from_filename()`（[model.py:452-482](../../anylabeling/services/auto_labeling/model.py#L452-L482)）在 Qt-free 后端模型层直接检查并解析 `<stem>.json` 的 `imageData`（被 SAM/grounding/open_vision 等 **11** 个适配器文件调用（11 处 `self.load_image_from_filename(...)` 调用点），属旧内嵌图片输入兼容残留）。
- **宿主回调型耦合（T8 新增；T37 已收敛核心部分）：**`FileListController`/`OperatorGate`/`AutoLabelingHandoff` 等控制器与 `actions`/`workspace` 构建函数通过 `host` 回调 `LabelingWidget`。2026-12-29 全库普查口径（计 `self.host.<attr>` 与 `getattr` 字面量）下 `views/labeling` 有 27 个 `__init__` 持 `self.host` 的类；**T37 已为核心三控制器建立显式 Protocol**：新增 `views/labeling/host_protocols.py`（238 行，纯 `typing` 无内部 import），`FileSession`/`FileListController`/`AnnotationEditor` 分别有公共 `*HostProtocol`（76/29/23 个成员，0 私有）与过渡 `*InternalHostProtocol`（另列冻结私有白名单 17/9/11 个，禁止新增、只减不增由测试守护），三者 `__init__` 均用 `TYPE_CHECKING` 加字符串注解。`LabelingWidget` 持有稳定 `self.file_session`（`:308`），48 个方法/属性薄委托复用该实例（46 个单语句方法调用 + `image_list` 属性直接访问，`may_continue` 与 `closeEvent` 保留 `getattr` 假宿主回退），其余控制器 `Ctor(self).m()` 委托剩 **184** 个。`FileSession._import_runner` 现落在宿主固定会话实例上（终态 `close_progress` 以 `is runner` 自清引用并 `deleteLater()` 的闭包逻辑不变，`ImportJobRunner` Qt parent 仍为宿主）。未覆盖其余控制器的 Protocol 仍属后续渐进收敛方向。
- **全局状态：**[config.py:12-13](../../anylabeling/config.py#L12-L13) 保存配置路径和工作目录；`services/auto_training/ultralytics/trainer.py` 的模块级 `_training_manager`、`exporter.py` 的模块级 `_export_manager`（两者 Qt-free，仅进程驱动/callback 列表）、[DeviceManager](../../anylabeling/core/device_manager.py)（fork.112 从 views/common 迁入 core，旧路径保留 shim）有进程级共享状态；`Shape` 的颜色和线宽含类级状态。fork.4 另有进程级 `OperatorService`（[session.py](../../anylabeling/services/identity/session.py)），它保存当前登录操作员并向各窗口广播；该共享是有意的（各窗口必须对“当前是谁”达成一致），但只能经 `get_operator_service()` 访问，且不得持久化到配置文件或 QSettings。模型管理器/评估 worker/导入 job 均为实例状态（由面板或 `ImportJobRunner` 持有），不再新增模块级单例。
- **导入副作用：**[model.py:14](../../anylabeling/services/auto_labeling/model.py#L14) 修改默认 socket 超时，[label_file.py:10](../../anylabeling/views/labeling/label_file.py#L10)（`ImageFile.LOAD_TRUNCATED_IMAGES = True`）修改 Pillow 全局开关。
- **隐式共享配置：**[chatbot/config.py](../../anylabeling/views/labeling/chatbot/config.py) 文件扇入为 8，聊天、VQA、图像分类和视频分类共享模型/供应商配置。

### 10.4 修改影响预估

- `Shape`、`Model`：结构性影响高，依据分别是 19 和 47 个直接引用文件（当前 AST）；测试引用分别为 98 和 2 次，后者不能只依赖基类测试保障适配器回归。
- `ModelManager`、`LabelingWidget`：影响高，分别涉及 93 个模型类型和 41 个直接内部 import；测试引用（`Name`/`Attribute` Load）数为 21 和 138（2026-12-29），但覆盖深度未执行验证。
- `OnnxBaseModel`：40 处构造调用而直接测试类名引用为 0，属于高影响、测试安全网不明确。
- T8 拆分模块：`FileListController`/`OperatorGate`/`AutoLabelingHandoff` 与 `actions`/`workspace` 的影响面集中在 `label_widget.py`，但宿主契约变更会导致服务静默失效（`getattr` 回退/AttributeError），改宿主属性时必须跑对应定向测试。
- Git 历史可用，但本轮未做 recent churn 的定量统计，所有“近期变更频率”判断置信度为低，未纳入分级；T8 首次给出“基线 vs 重构后”的 pytest 对比（见 §16，6 failed 为 T8 当时基线），后续版本的测试结果见 §16 各版本记录，回归有效性仍受环境与既有测试债限制。

### 10.5 单一职责与 MVC 符合度（2026-12-29 fork.137 全文核对后的多角色复核）

> **统计口径（与 §1.1/§8 一致）**：行数按 `str.splitlines()`；表中同时标注**类行数**（`end_lineno - lineno + 1`）与**文件行数**（避免旧版把文件总行数当成类行数，例如把 `ultralytics_controller.py` 文件 981 行/全文件 42 方法写成 `UltralyticsController` 类规模）。方法数仅计类体直接 `def`（含 `@property` 方法）；“单语句方法”指去掉 docstring 后类体只剩 1 条语句的方法；单语句控制器委托特指 `return Ctor(self).method(...)`。依赖扇入/扇出沿用 `graph3.py` AST 口径（T35 后 **618** 个非生成文件、含函数内延迟 import，`from pkg import sub` 同时记包与 `sub` 边）；宿主属性统计在 `views/labeling` 内计 `self.host.<attr>` 与 `getattr(self.host, "<字面量>")`。标注 `[推断]` 的为基于代码路径的合理推断而非实测结果，其余均为已核对代码/本次 AST 事实。

#### 10.5.1 总体结论（MVC 与单例约束）

**MVC 符合度：当前是“Qt 视图内宿主回调控制器 + 局部严格 Controller→Service 边界”的分层桌面架构，不是严格 MVC。** 分项结论：

1. **后端 Model/Service 层的依赖方向达标（高置信）**：`core/`（8 文件/1040 行）与 `services/`（**348** 个 `.py`）经 AST 扫描为 **0 个 import PyQt6/PySide6、0 个 import `views.*`**（0 views 依赖含 `views` import；88,358 行为 T35 前统计，T35 加 142 行 `preparation.py`）（`tests/test_architecture/test_backend_is_qt_free.py` 守护，本次实跑通过）。数据集编解码与仓储（`services/dataset`）、格式事实与适配器（`services/formats`）、推理会话与注册表（`services/inference`）、训练内核与运行时（`services/training`）、图片分析（`services/image_analysis`）、导出执行循环（`services/export`）都是可脱离 GUI 测试的后端模型/服务。
2. **主标注链路 Model 没有独立：View（`QWidget` 子类）同时持有 Model 状态，且 View 控件之间共享可变领域对象引用。** `LabelingWidget` 持有 `filename/image_path/image_data/other_data/dirty/label_file/dataset_image_id` 等会话 Model 字段（`label_widget.py:133-137` 等），并持有 Qt 画布/标签列表；`Canvas` 持有 `shapes`、撤销快照 `shapes_backups`、选择/视图状态。对象列表项 `LabelListWidgetItem` 与 `Canvas.shapes` **共享同一批可变 `Shape` 对象引用**（见 §7.1），撤销/回滚依赖快照而非独立 Model 仓库；视图控件自身处理鼠标键盘事件后调用宿主保存/业务方法。因此 Model 不具备“独立于 View、由 Controller 统一驱动”的严格 MVC 形态，而是典型的 Qt Graphics/Widget 桌面形态。
3. **视图层 Controller 名不副实的两类情况并存**：① 局部真 Controller/Service 协作——训练壳 `TrainingWindow` + `TrainingFrameworkController`（ABC 16 方法）+ 框架 Controller → Qt-free `TrainingManager`/`ExportManager`/worker，以及 `EvaluationController`（只管 worker 生命周期与结果落库，`EvaluationStore` 由面板持有）、导出 `services/export/controller.py`（Qt-free 写盘循环，`views/labeling/utils/export.py` 只做壳与 `ExportThread`）；② **宿主回调型伪独立控制器**——`FileSession`、`FileListController`、`AnnotationEditor` 等大量方法直接 `QMessageBox` 弹窗、`status` 提示、操作 `canvas`/`label_list` 并直接写 SQLite，反向通过 `host` 读写 `LabelingWidget` 私有属性（`_config`、`_no_selection_slot` 等），既做 View 事件响应又做业务编排与持久化。
4. **数据集维护跨层事务已下沉 Qt-free 服务（T36/fork.139 已解决），其余视图直写仍需关注**：原 `TrashDialog`（恢复/purge/清空）、`DatasetCenterWindow._delete_files`、`FileListController._move_one_file`、`FileSession.move_images_to_trash`/`_trash_current_image` 的多步 FS+DB 操作与回滚已于 T36 统一收进 `services/dataset/maintenance.py`（999 行，0 Qt/0 views），四个视图类不再直接使用 `shutil` 删移文件，只弹确认/登录守卫提示、调服务、刷新并映射错误码；服务内 `MaintenanceGuard` 强制只读/登录/二次认证/打开根前置校验，不可由视图绕过（详见 §5.37）。其他上传/导出壳转换已在 T25/T10 下沉。
5. **Model 层内部曾出现的循环耦合已部分解除（T38）**：`DatasetRepository`（仓储）保存内容时调用 `triage.apply_content_change`（审核状态机，`repository.py:23` `from . import triage`）的单向耦合保留；原先 `triage.py` 在 `inbox_reminder()` 内反向 `from .repository import DatasetRepository` 形成的 `repository ↔ triage` 模块双向引用，已在 T38（2026-12-30）通过轻量只读上下文 `_ReminderReadContext` 消除，`triage` 不再 import `repository`、不在任何 SCC 中（`graph3` 口径下仍余 `{__init__,importer,repository}` 3 文件包聚合环，见 §10.1/§5.34）。
6. **单例与全局状态（对照 [开始.md](../开始.md) §一.4“尤其避免单例导致的全局状态、隐藏依赖和测试困难”）**：仍存在且有据可查的全局共享点包括——`config.py:12-13` 模块级 `current_config_file`/`_work_directory` 与 `get_config()`；`OperatorService` 进程级单例（`get_operator_service()`，`identity/session.py:246`）；`DeviceManager` 的 `__new__` 单例（`core/device_manager.py`）；训练遗留全局实例 `trainer.py:433` 模块级 `_training_manager = TrainingManager()`（`get_training_manager()`）与 `exporter.py:482` 懒加载单例 `_export_manager`（`get_export_manager()`）——**T23 已让每个训练会话 Controller 持有独立的 `TrainingManager`/`ExportManager`，但这两个旧全局实例仍为遗留调用方保留**，新旧并存时调用方若误用旧 getter 会拿到非当前会话实例。`LabelingWidget` 会话状态与 `WindowManager` 多窗口归属均为实例状态（非新增全局单例）；`services/image_analysis` 无全局可变状态。

#### 10.5.2 “上帝类”与拆分评估（按开始.md §三.10 四维口径，不给单一“是/否”标签）

评估维度：**①职责/契约越界**（UI、业务规则、持久化、格式、进程/线程编排等变更原因混合）× **②代码量/方法数** × **③状态所有权与生命周期** × **④修改影响面、测试边界与宿主耦合**。体量数字为 2026-12-29 AST 实测（`类行数` / `文件行数`，`init` 为 `__init__` 行数）。

| 类（位置） | 体量：类行/文件行、方法数、`init` | ①职责/契约越界证据 | ③状态所有权与生命周期 | ④影响面、测试边界与宿主耦合 | 多维综合判断与建议方向 |
|---|---|---|---|---|---|
| `Canvas`（`widgets/canvas.py`） | 类 **4340** / 文件 4409；**246** 方法；`init` 257；**30** 信号 | 仍集中鼠标/键盘交互分发、选择、撤销历史快照、分组/旋转句柄、视口/缩放状态、部分绘制 pass 与 30+ 兼容 property；纯几何/cuboid/掩码/评估叠加/关系/笔刷/魔术棒/渲染管线（labels/shapes/degrees 主循环）已拆到 8 个 `canvas_*` 模块（阶段 1–4） | 拥有 `shapes/current/selected_shapes/shapes_backups/scale/pixmap` 等大量核心编辑状态；`shapes` 与列表项共享可变 `Shape`；兼容 property 把部分工具状态转发给 `BrushEditTool` 等 | 视图内主链路最高扇出类之一（文件扇入 0、扇出 15），被 `LabelingWidget` 与测试广泛驱动；画布专项测试多，但全链路状态联动仍需离屏 `MainWindow` 级测试 | **体量与状态所有权维度突出，职责维度已部分收敛（工具/渲染/几何外移）**。剩余阶段 5（历史/输入/视口）是否继续拆，建议按真实变更热点决定，不为行数指标强拆（延续 §17.7 判断） |
| `FileSession`（`file_session.py`） | 类 **3879** / 文件 **3979**；**112** 方法；`init` 3 行（`host` 与 `_import_runner=None`，`host` 带 `Protocol` 注解） | **多类变更原因混合**：文件导航/打开、数据集 DB 打开/切换/守卫、图像解码、导入编排与进度框；回收站 FS+DB 已随 T36 下沉 `maintenance.py`（本类只留确认/光标刷新适配）；实例字段 `_import_runner` 在宿主固定 `self.file_session` 上跨调用保留 | 状态主要在宿主，仅 `_import_runner` 与单次调用内的 `_created_empty_dataset` | 被 `LabelingWidget.file_session` 单实例持有（测试亦可自建实例）；`host` 契约已类型化为 `FileSessionHostProtocol` / `FileSessionInternalHostProtocol` | 行数已下降、状态归属明确；剩余重点是导入/打开长流程职责拆分（非本批范围） |
| `LabelingWidget`（`label_widget.py`） | 类 **2168** / 文件 **2275**；**334** 方法（**267** 单语句，其中其余控制器 `Ctor(self).m()` 委托 **184** 个；`FileSession` 固定实例薄委托 48 处）；`init` 260；`closeEvent` 100 | 宿主装配、Qt 事件、信号、动作/菜单绑定、会话 Model 字段、UI 密度与薄委托；基类为 `QtWidgets.QWidget`（T34），T37 起在 `:308` 固定持有 `self.file_session` 供委托复用 | 持有主会话 Model 状态与 `dataset_*` 标记，被控制器共享读写；`host` 契约对核心三控制器已由 `host_protocols.py` 的 Protocol 声明 | 文件扇出仍高；`host` 私有成员在过渡 Internal Protocol 白名单中受只减不增棘轮约束 | 继承错位（T34）与临时 `FileSession(self)` 状态陷阱（T37）均已消除；行数与共享宿主状态耦合仍为长期收敛重点 |
| `PointCloudDialog`（`widgets/pointcloud_dialog.py`） | 类 **3069** / 文件 **3165**；**122** 方法；`init` 63 | 点云文件/帧加载、3D 视口交互、框体与语义编辑、AI 推理交接、标注 sidecar 序列化（`.label`/`.cuboids.json`/压缩包）与导出集中在一个对话框类；此前 §8/§10.5 未单列其体量，属**遗漏的重点大类** | 对话框实例内持有文档/帧/视口/任务 worker 等多组状态（配合 `AnnotationDocument`） | 独立专项工作区，文件扇出 **20**（全库第 3）；点云独立 sidecar 不纳入 SQLite 属既定边界（开始.md T29），不污染主标注库 | **职责、体量、方法数三维都高，但与主标注 Model 耦合低**。是否优先拆取决于点云业务迭代频率；可优先把点云 IO/sidecar 序列化与导出编排出对话框到 Qt-free 模块 |
| `ChatbotDialog`（`widgets/chatbot_dialog.py`） | 类 **2561** / 文件 **2681**；**52** 方法；**`init` 高达 805 行**（122–926） | **单类混 5 类变更原因**：805 行 UI/布局装配、OpenAI 网络客户端调用（6 处引用，已按 fork.84 延迟导入）、本地模型/供应商 JSON 配置读写与文件操作（`open`×4、`json.dump`/`json.load`）、临时目录清理（`shutil`×2，如 `:2005` `shutil.rmtree`）、DB 读写（`dataset_repository` 3 处配合 `chat_store`） | 对话框实例持有会话/消息列表、模型参数与 worker/流式状态；DB 会话存于 `extra`（Chatbot DB 化 fork.118），但配置与网络状态仍散在控件属性 | 独立工作区入口，与主标注画布交互少；`__init__` 805 行使构造分支与控件状态难以单测，往往需构造完整窗口 | **职责混合（网络+持久化+UI 装配）与超长 `__init__` 维度风险突出**，此前风险表只笼统提“聊天”未点名体量。建议把 805 行 `__init__` 分段抽纯构建函数、把 OpenAI 请求与配置读写下沉 Qt-free 服务（OpenAI SDK 保持按需导入） |
| `LabelConverter`（`services/formats/label_converter.py`） | 类 **2551** / 文件 **2894**；**53** 方法；`init` 45（另有多个异常类，文件内 `json.dump` 用于导出落盘） | **多格式转换外观胖类**：一个类覆盖 YOLO/VOC/COCO/DOTA/MOT/MOTS/MMGD/Mask/ODVG/VLM 等格式的解析、坐标变换、RLE/掩膜轮廓提取（T27 扩充）、上传 payload 生成与导出写文件；变更原因随任一格式的导入规则、导出格式或几何政策变化而扩散 | 主要持有 `classes/pose_classes/custom_data` 等转换配置与输入缓存，状态相对轻；`write=False` 支持纯内存 payload 供 DB 写库（T10），默认 `write=True` 仍写文件 | 扇入 4 / 扇出 8；`tests/test_label_converter*.py` 等覆盖广；格式扩展或公共辅助函数改动影响多个上传/导出路径 | **按职责（单格式单一）看属多职责集合类，但它是“多格式外观 + 兼容转换器”定位且 Qt-free**。按项目既定渐进策略，随第二个消费者/真实需求把非 YOLO 格式逐个收编进 `formats/adapters/<fmt>`，不建议一次性重写 |
| 其他大体量视图类：`VideoClassifierDialog`、`SettingsDialog`、`PPOCRDialog`、`AutoLabelingWidget`、`VQADialog`、`ClassifierDialog`、`PPOCRTableBlockEditor` | `VideoClassifierDialog` **2402**/3184 文件、121 方法；`SettingsDialog` **2328**/2401 文件、91 方法（`settings/dialog.py`）；`PPOCRDialog` **2279**/2510 文件、101 方法；`AutoLabelingWidget` **2067**/2158 文件、82 方法（`init` **356**）；`VQADialog` **1920**/2009 文件、62 方法；`ClassifierDialog` **1861**/2203 文件、65 方法；`PPOCRTableBlockEditor` **1418**（`ppocr/editors.py:3353-4770`，该文件共 **4801** 行）、68 方法 | 共性：单个 QWidget 子类同时承载复杂控件装配/表格委托、内部状态机/撤销或播放状态、工作流规则（视频时间段与 AI 分析、自动标注参数与队列、VQA 表单/跨图重命名与导出、分类属性与标签规则、PPOCR 块/表格编辑解析）；`AutoLabelingWidget` 还持有模型选择与推理触发编排 | 多数状态保存在控件实例属性上，生命周期跟随对话框/页签，独立 sidecar 或 DB `flags_json`/`extra_json` 边界已明确；`SettingsDialog` 则集中全部设置 schema 编辑与校验交互 | 多在专项工作区或设置页内闭环，对主标注 Model 影响面小于 `FileSession`；但各自文件长、测试多依赖完整控件树 | **代码量维度长、职责以“重型对话框 + 内嵌表单状态机”为主**；按开始.md §三.10 不得因行数或“对话框”标签直接判死刑，建议只在涉及该模块的新需求批次顺带剥离纯规则/序列化函数（PPOCR `editors.py` 与 `widgets.py` 的解析器重复见 §13.1） |
| `DatasetRepository`（`services/dataset/repository.py`） | 类 **1413** / 文件 1494、40 方法（公开 39） | 跨多聚合 CRUD 与统计，在保存内容时调用 Triage 内容状态同步（`apply_content_change`；T38 后为单向调用、无反向 import 环） | 无 UI 状态；连接/事务由 `DatasetDatabase` 管；`rewrite_categories()` 不写 `editor`/`modified_at`（归属一致性边界） | 扇入 13（`graph3`）；Qt-free 可独立单测 | 仓储跨聚合偏宽；与 `triage` 的模块循环已于 T38 消除（见 §5.34/§10.1），不再是 UI 上帝类风险点 |
| `EvaluationPanel`（`widgets/evaluation_panel.py`）与 `EvaluationController`（154 行文件/137 行类、10 方法） | 面板类 **1387** / 文件 1450、67 方法、`init` 45（fork.140 后）；控制器类 137、10 方法 | T35 后读真值、组 tasks、snapshot 与 `create_run` 已移入 Qt-free `services/evaluation/preparation.py`（`run_evaluation` 由 113 行缩至 76 行，`evaluation_panel.py:974-1049`）；面板仍负责模型/范围 UI、守卫、`_id_to_path`/`_path_to_id_cache` 同步、进度/文案，并在 `_refresh_dataset()` 构造持有 `self.store` | 面板持有 `self.store`、`self._worker`（兼容属性）与模型配置缓存；`self.store` 随数据集刷新重建 | `run_evaluation` 直接调 `prepare_model_run`，准备逻辑已有 Qt-free 服务单测与面板集成测试覆盖；准备仍由面板同线程同步调用，准备阶段不跨线程 | **T35 后评估用例准备已从 View 剥到 Qt-free Service**（面板不再直接循环 `load_annotation` 或调 `create_run`）；剩余视图耦合为 store 句柄持有与面板缓存同步，线程化未做 |
| `DatasetCenterWindow` / `TrashDialog` | 中心类 **1244** / 文件 1362；回收站类 **392** / 文件 416（17 方法） | 窗口/对话框负责二次登录与三按钮/确认弹窗、目录选择、预览、守卫提示与刷新；**T36 起多步 FS+DB+注册表事务、备份、暂存回滚与守卫复验全部调用 `services/dataset/maintenance.py`**（视图不再直接 `shutil.rmtree`/`shutil.move`/`restore_image`/`purge_image`） | 窗口持有注册表列表/概览缓存；`TrashDialog` 持有 `changed`/`_preview_path` | 服务返回 `code` 由视图映射原 `tr` 文案，守卫由服务 `MaintenanceGuard` 兜底不可绕过 | T36 已收敛维护事务并升服务层守卫（fork.139）；后续宿主 `Protocol` 见 T37 |

#### 10.5.3 按模块的 MVC 分层与职责边界现状

| 模块/层次 | 当前事实（2026-12-29 fork.137） | 单一职责判断 | MVC 位置判断 |
|---|---|---|---|
| 入口与配置 | `app.py`（471 行）分发 `help/checks/version/config/convert/train-worker/training-worker/rfdetr-worker`；`config.py`（302 行）保留 `current_config_file`/`_work_directory` 全局变量；`SettingsController` 校验/延迟保存 | 入口职责清晰；配置仍是模块级全局门面 | 入口非 MVC 核心；全局配置状态为遗留共享，新代码不宜再挂全局 |
| 标注主界面与 Canvas | `LabelingWidget` 类 2168 行/334 方法（宿主+状态+薄委托，固定持有 `file_session`）；`Canvas` 类 4340 行/246 方法（8 个 `canvas_*` 已拆）；`FileSession` 类 3879 行/112 方法；`FileListController` 类 1762 行/文件 1878、73 方法；`host_protocols.py` 238 行（6 个 Protocol） | `Canvas` 工具/渲染/几何与 `FileSession` 会话入口已拆；T37 为三个核心控制器补显式 host 契约 | `LabelingWidget` 属 View（窗口/控件编排），`FileSession`/`FileListController`/`AnnotationEditor` 属 View 内 Controller，数据写入经 Service/Repository |
| 领域数据与格式 | `core.Shape` 纯数据；视图 `Shape` 文件 916 行（`shape.py`，含 `to_dict` 140–167 与 `QPainter` 绘制），`utils/shape.py` 为另一文件 612 行；`core.Shape`↔视图 `Shape` 转换在 `ModelManager._shape_for_view`/`_shape_for_backend`，有 `tests/test_auto_labeling/test_model_manager_boundary.py` 转换测试（覆盖 label/points/瞬时字段等）；`LabelFile` 153 行只读 XLABEL 输入；`LabelConverter` 类 2551 行/53 方法 + 视图 shim **27** 行；`services/formats` 11 文件/6390 行 | 纯数据下沉有效；视图 `Shape` 兼数据/几何/绘制；`LabelConverter` 仍多格式集中；`core.Shape` 与视图 `Shape` 序列化完整往返 parity 测试仍无（现有的是 ModelManager 边界字段转换测试） | 领域数据有 Qt-free 位置，但画布编辑对象本身含绘制（View/Model 混合）；输入 JSON 已退到 `LabelFile` 只读兼容 |
| 数据集存储与审核状态 | `services/dataset/` **24** 个 `.py` / 13,674 行（**schema v7：14 表/150 列/3 视图/21 显式索引**；`schema.py` 420 行含 `tag_group` DDL，`connection.py` 550 行含 v6/v7 幂等迁移；fork.143 新增 `tag_groups.py` 610 行单选标签组 Qt-free 服务）；`DatasetRepository` 类 1413/40 方法；`maintenance.py` 999 行（T36 维护事务已下沉） | 存储事务与维护用例已分层：T36 起回收站/移动/删除多步 FS+DB 不变量收在 Qt-free `maintenance.py`，视图只做确认与刷新；v6 新增 `evaluation_model` 数据集评估模型表，v7 新增 `tag_group` 单选图片属性定义表（属性值仍存 `image_tag`） | 存储层是标准 Qt-free Repository/Service；**用例级“数据维护服务”缺失，导致 View/视图控制器直接编排多步持久化** |
| 自动标注 | `services/auto_labeling` 251 文件/55,365 行（适配器返回 `core.Shape`，0 Qt/0 views）；`ModelManager` 类 1027/文件 1088、44 方法；`InferenceSession`（77 行）与注册表（93 类型，`registry.py` 162 行）共享推理后端；`AutoLabelingWidget` 类 2067 行/82 方法（`init` 356） | 适配器/会话/注册表职责改善大；`ModelManager` 仍混配置库/下载/目录/线程/信号与推理转换；`Model.load_image_from_filename` 保留读旁侧 JSON 内嵌图的旧职责 | 后端模型服务（Qt-free）+ 视图控制器（`ModelManager`）+ 重型面板（`AutoLabelingWidget`），依赖方向正确 |
| 训练 | `TrainingWindow` 类 879/文件 932、47 方法（关窗隐藏后台继续，见 §4）；`framework.py` 151 行（`TrainingFrameworkController` ABC 16 方法）；`UltralyticsConfigPage` 类 1430/39 方法；`UltralyticsController` 类 804/32 方法（所在 `ultralytics_controller.py` 文件 981 行）；`RFDETRConfigPage` 类 395/13 方法、`RFDETRController` 类 108/13 方法（同在 `rfdetr_dialog.py` 580 行）；`DatasetPanel` 类 1468/54 方法（文件 1564）；`services/training` 15 文件/4464 行、`services/auto_training` 17 文件/3179 行；`lineage.py` 1480 行/39 函数 | 框架无关内核、worker、会话隔离（T23）与设置读写已分离；配置页仍长但按四区组织；壳承担窗口状态机与 View 角色 | **最接近规范 MVC 的模块**：框架差异由 `TrainingFrameworkController` 接口注入，Controller 调 Qt-free 执行内核；残留旧全局 manager getter 是例外隐患 |
| 评估 | `services/evaluation` **8 文件/3358 行**（`store.py` 315 行含按图最新查询、`preparation.py` 234 行含 `build_latest_model_summary`、`runner.py`、`metrics.py`、`model_library.py` 等）；`EvaluationPanel` 类 1432/文件 1496、67 方法 | 引擎/worker/控制器/准备服务/面板已分（T35 把 run 准备与 `create_run` 移出面板）；`EvaluationStore` 句柄构造与外部 CSV 来源/任务状态仍在面板 | **View→Service 准备→Controller→Worker→Engine→Store 方向已通**：面板 `run_evaluation` 只收集参数并调 Qt-free `prepare_model_run` 再交控制器启动（准备仍同步在 GUI 线程） |
| 数据集中心/注册表 | `platform.db`（`APP_SCHEMA_VERSION="4"`，7 表）；`RegistryStore` 与 `merge.py` 为 Qt-free 服务；`DatasetCenterWindow` 类 1245/文件 1357、41 方法 | 注册表与合并规则在服务层；窗口仍直接执行删除编排、备份调用与 `shutil.rmtree`、UNC 防护 | 规则 Service 化部分到位，删除维护用例未完全 Service 化 |
| 身份、门禁与多窗口 | `OperatorStore`/`OperatorService` 在 `services/identity`（5 文件/876 行，Qt-free）；`OperatorGate`（257 行）+ `ReadOnlyGate`（169 行）在视图侧；`WindowManager`（315 行/类 245）管多窗口写者/读者；`OPERATOR_REQUIRED_ACTIONS` 19 项、`OPERATOR_MODE_ACTIONS` 13 项 | 身份存储/会话/门禁策略分离；进程级操作员会话与多窗口模式共享；只读权限同时靠 QAction 禁用与视图方法内守卫重复实现 | 服务 + 视图门禁，基本合理；**操作员会话为进程级单例**，2A 允许每窗口独立只读标记但不支持每窗口独立身份 |
| 对外导出 | `services/export` **4 文件/1005 行**（`destination.py`、Qt-free `controller.py`/`source.py`）；`views/labeling/utils/export.py` 从旧 2089 行缩至 **1305 行**（壳 + `ExportThread`）；全部 GUI 导出 DB-only | T25 把写盘循环与数据源抽到 Qt-free 层，视图壳大幅变薄，MVC/SRP 改善显著 | 导出是“View 壳 → Qt-free controller/source → LabelConverter/文件”的正确分层方向（仅循环触发仍在 Qt 线程包装） |
| 图片分析（T28） | `services/image_analysis/` 4 文件/**873** 行（仅 NumPy+Pillow），版本化 `analysis_version=1.0.0`/`contract_version=1`，CLI + JSON/CSV 契约，无 GUI/菜单/DB（见 §5.26） | **符合深度解耦与 SRP 的后端样板**：单一分析职责、显式输入输出契约、无 Qt/DB/标注依赖 | 独立 Model/Service 模块样板；缺 View/Controller 适配（MVP 既定范围，未实现 GUI） |

#### 10.5.4 多角色视角的真实冲突（只列有代码证据、存在需求/交互/架构/实施冲突的视角）

- **现场操作员与最终用户（数据安全与交互响应 vs 逻辑分散）**：
  1. **破坏性变更的不变量分散且只读保护靠多点手工守卫**：删除/恢复/移出数据集/数据集删除的确认、归属、备份、文件移动与回滚分别写在 `TrashDialog`、`DatasetCenterWindow`、`FileListController`、`FileSession` 中；fork.137 为只读副窗口不得不在 `ReadOnlyGate`（禁用 QAction）之外，又在 `FileSession`/`AnnotationEditor`/`FileListController`/`AutoLabelingWidget`/`EvaluationPanel` 各写入口分别加 `dataset_read_only`/`_read_only_blocked` 判断。这样做的收益是纵深防御，代价是**新增任何一个写入口时若漏加守卫或漏禁按钮，只读窗口的“不可写”承诺就可能破防**（`DatasetRepository`/`save_annotation` 本身不感知窗口只读模式；数据库连接的 `read_only=True` 是底层兜底，但窗口内若因接管失败或未用只读连接重开而存在句柄差异就会依赖应用层检查）。
  2. **多窗口操作员身份共享与“各窗口不同身份”的预期冲突**：操作员会话进程级单例，2A 中写者窗口与只读副窗口共享同一登录人；现场无法让 A 窗口以操作员甲编辑、B 窗口同时以操作员乙登录（2A 明确把“每窗口独立操作员会话”留作 2B/后续）。
  3. **运行评估前的界面静默期（T35 已剥离代码位置、未做线程化）**：T35 后读库组任务/snapshot/`create_run` 已移到 `preparation.py::prepare_model_run`，但仍由面板 `run_evaluation()` 在 GUI 线程同步调用，后台 `EvaluationWorker` 在这之后才开始推理。`[合理推断，未实测]` 大图片库上准备阶段进度条尚未进入模型推理的问题仍存在（因本次按判据保持同线程以最小风险换可测性，后续线程化需先定线程内 DB 连接与取消契约）。
- **程序员（重构/修改效率 vs 隐式耦合）**：
  1. **字符串属性名契约已有首批 Protocol 收敛（T37，非全部完成）**：T8 拆分后留下的 `self.host` 隐式属性依赖已由 T37 为 `FileSession`/`FileListController`/`AnnotationEditor` 建立 `host_protocols.py` Protocol（公共 Protocol 不含私有字段，私有成员隔离在过渡 Internal 白名单并配只减不增棘轮测试）；但其余控制器（`ObjectEditor` 等）仍靠 docstring/约定访问 `host` 属性，IDE 重命名风险尚未全库消除。
  2. **继承污染公共面（已于 T34/fork.138 消除）**：原先 `LabelingWidget` 继承 `LabelDialog` 并把 41 个未覆写方法（`pop_up`、`validate` 等）暴露给主窗口调用方的问题，已通过基类改为 `QtWidgets.QWidget` 消除（`super().__init__(parent)` 标准初始化，`LabelDialog` 仅保留为 `self.label_dialog` 子对话框组合）；剩余公共面耦合来自视图本身的 `host` 属性表。
  3. **控制器实例语义已部分对齐（T37）**：`FileSession` 原先 49 处 `FileSession(self)` 临时新建导致 `_import_runner` 落在临时实例上的陷阱已消除（固定 `LabelingWidget.file_session` 单实例）；但 `AnnotationEditor(self)`、`CanvasNavigation(self)` 等其他 11 个控制器仍在 `label_widget.py` 中每次 `Ctor(self)` 新建（本批 `Ctor(self).m()` 委托由 231 降至 **184** 个），若这些控制器未来增加跨调用实例状态仍需同样处理。
- **调试与测试人员（可复现验证 vs 环境/桩噪声）**：
  1. **测试桩与隐式契约脱节**：因为控制器没有 `Protocol`/接口契约，测试用 `SimpleNamespace`/`Mock` 拼 host 时字段滞后于实现（§13.1 已记录的 `SimpleNamespace` 桩缺方法失败即此类测试债）；而离屏真 `MainWindow` 测试又重、慢且串行易受模态弹窗/定时器/Qt 生命周期影响。
  2. **同一 HEAD 下测试运行方式改变结果（本次实测证实）**：本机在不设 `aclshim` 时，`tmp_path` 创建 `pytest-of-Gingam` 后 `os.scandir` 报 `PermissionError [WinError 5]`（pytest fixture setup 阶段即失败，未进入测试函数）；不设 `OPENBLAS_NUM_THREADS=1` 时，后端子进程 import 测试曾因 OpenBLAS 内存分配失败返回 1。详见 §16 本次验证记录——**这类失败不是产品代码逻辑失败，但会直接干扰调试定位**。
  3. **隐藏的 `<stem>.json` 图像输入旁路**：后端 `Model.load_image_from_filename` 在存在同名 `.json` 且含 `imageData` 时优先返回 JSON 内嵌的 base64 图像字节，找不到/无 `imageData` 才读图片文件。DB-only 时代主程序已不再更新图片旁 `.json`，若目录里残留旧 JSON 内嵌图，`[合理推断]` 可能让 11 个调用方适配器在推理时看到的图与当前磁盘图片内容不一致，极难排查。
- **产品 / 平台架构（开始.md §1.3“模块深度解耦、外部数据独立进入”目标 vs 当前入口位置）**：
  - **训练模块**：Ultralytics 已支持外部 YOLO `data.yaml` 直接训练（绕过标注 UI）且 DB 源走只读物化；但 RF-DETR 尚不物化 DB 视图（T19 缺口，DB 源训练未真实验收），多会话只隔离了目录/设置、未隔离权重缓存与共享自动标注注册目标。
  - **评估模块**：模型须先加入应用模型库为自定义兼容模型，GT 强制来自当前打开的 `xanylabeling.db`（外部标注须先导入建库），外部预测已支持 CSV（T30，限检测+分割，缺 confidence 时 AP/mAP 为 `None`）；评估本身没有脱离 `MainWindow`/右侧 `EvaluationPanel` 的独立服务门面或 CLI（§5.12 明确“仍无 CLI 评估入口”）。因此“外部模型/外部预测独立进入评估”目前只能在 GUI 内半独立完成，距离 §1.3 要求的模块间显式契约解耦还差一个 Qt-free 评估门面/任务入口。
  - **正面参照**：T28 `services/image_analysis` 用纯 Python 输入契约 + JSON/CSV 输出版本化契约 + CLI 做到了完全独立；训练内核 `services/training/dataset` 与 T25 导出 `services/export/controller.py`/`source.py` 也证明“把用例下沉 Qt-free 服务、视图留薄壳”在本仓库可落地。架构债集中在把标注/评估的剩余编排从 Widget 中剥出来，而不是再做一轮目录搬迁。

#### 10.5.5 建议优先级（分析建议与已登记待办区分）

> 待办状态更新（2026-12-30 fork.139）：**T34**（`LabelingWidget` 改继承 `QWidget`，fork.138，§5.35）、**T35**（评估准备下沉，§5.33）、**T36**（数据集维护用例服务化，fork.139，§5.37）、**T37**（`host` Protocol + 固定 `FileSession` 实例，fork.139，§5.38）、**T38**（解 `triage→repository` 环 + SCC 棘轮，§5.34）**五项均已实施完成**。当前无 T 编号的新增遗留（T12 2B、T16/T19 复验等既有子项见各自待办行）。

按“数据安全/契约收益 ÷ 改动风险”排序，遵循最小必要改动、不做大跃进：

1. ~~数据集维护用例服务化~~ **已完成（T36，随 fork.139，见 §5.37）**：已抽 Qt-free `services/dataset/maintenance.py`（守卫/备份/暂存回滚/审计边界），`TrashDialog`/`DatasetCenterWindow`/`FileListController`/`FileSession` 已改为只弹确认/提示、调服务、按结果刷新。
2. **评估用例准备下沉 + 独立评估门面**（准备下沉已完成，见 T35/§5.33；门面后置未做）：在 `services/evaluation/` 增加 Qt-free 的运行准备/任务构建函数（读 GT、组 tasks、算 snapshot、`create_run`），`EvaluationPanel` 只收集参数与展示；如产品确认对齐 §1.3 的独立评估目标，再评估包一层不依赖 `LabelingWidget` 的评估服务门面与 CLI（需先定契约，不默认做）。
3. ~~收敛宿主契约与 `FileSession` 实例语义~~ **已完成（T37，随 fork.139，见 §5.38）**：已建 `host_protocols.py`（公共 Protocol + 过渡私有白名单 Protocol），`LabelingWidget` 固定持有 `self.file_session` 供 48 个薄委托/属性复用，导入 runner 引用生命周期归属明确并配测试。
4. **解 `services/dataset` 新增循环与补测试护栏**（已完成，见 T38/§5.34，2026-12-30；下述为原方案思路留档）：`triage.inbox_reminder` 改为接收只读打开所需的参数或使用不依赖 `DatasetRepository` 聚合类的轻量查询（或把仓储传给它的依赖倒置），并去掉 `repository.py` 经包 `__init__` 属性的耦合边；可在 `tests/test_architecture` 增加“SCC 数量/规模不增长”的棘轮测试（需用户授权后实施）。
5. **确认两处后端残留旁路的全局语义（需用户决策后再改）**：① `Model.load_image_from_filename()` 是否仍在 DB-only 场景优先读 `<stem>.json` 内嵌 `imageData`（建议默认直接读图片文件或仅接受显式传入的 image bytes，旧内嵌 JSON 仅作为显式导入源）；② `get_training_manager()`/`get_export_manager()` 遗留全局单例的实际调用点排查，避免误用返回非会话实例。
6. **大体量对话框按真实热点拆装配/业务，不追行数**：优先把 `ChatbotDialog` 805 行 `__init__` 分段为纯布局函数并把 OpenAI 请求/配置读写移出对话框；`PointCloudDialog`（类 3069 行）在下次点云需求批次顺带剥离 sidecar IO；`LabelingWidget` 改继承 `QWidget`（已于 T34/fork.138 完成，见 §5.35）与 `LabelConverter` 继续按格式 adapter 化作为中期专项（继承改动会影响外部 `isinstance`/`issubclass` 与潜在调用方）。
7. **验证环境可复现性**：本机跑 pytest 固定使用项目已有的 `aclshim`（`PYTHONPATH=temporary/aclshim`）与 `OPENBLAS_NUM_THREADS=1`（必要时 `QT_QPA_PLATFORM=offscreen`），并把该运行口径写进测试运行说明；基线失败与真实回归分开对比（本轮验证记录见 §16 与文末）。

**fork.112 已落地且本次复核仍然成立的结构收益**：`services`/`core` 0 Qt/0 views 方向守护有效（`services` 346 文件仍 0/0）；自动标注与评估共用 `InferenceSession`（93 模型类型注册表懒加载）；评估 worker 生命周期/落库归 `EvaluationController`、引擎 Qt-free；图片导入扫描/执行由 `ImportJob` 后台线程 + `ImportJobRunner` QTimer 轮询；YOLO 行编解码收敛到 `formats/adapters/yolo.py` 并经 `registry`/`LabelConverter` 复用；Canvas 阶段 1–4 拆出的 8 个模块与 `Shape` 边界转换测试仍在；T29 后内部标注写盘与 GUI 导出/训练物化统一以 SQLite 为源（旧 JSON 仅只读输入兼容，除上文点名的 `Model.load_image_from_filename` 图像内嵌数据兜底）。

**本次复核未执行项**：全量 pytest、真实桌面双窗口/鼠标键盘目视、真实模型推理与训练/导出全链路（仅静态核对与上述定向测试）；`black`/`flake8` 未运行（遵循不自行安装依赖规则）。下文 §16 中各 `fork.N` 验证数字均为当时历史快照。

## 11. 新人上手路径

| 顺序 | 文件 | 读它是为了什么 |
|---:|---|---|
| 1 | [pyproject.toml](../../pyproject.toml) | 确认 Python、PyQt6、可选推理依赖和命令入口 |
| 2 | [app.py](../../anylabeling/app.py) | 理解 CLI 分发、配置加载及 GUI 创建顺序 |
| 3 | [mainwindow.py](../../anylabeling/views/mainwindow.py) | 理解窗口组合、工具栏停靠和显式窗口状态持久化 |
| 4 | [label_wrapper.py](../../anylabeling/views/labeling/label_wrapper.py) | 理解外壳到实际标注部件的组合关系 |
| 5 | [label_widget.py:115-374](../../anylabeling/views/labeling/label_widget.py#L115-L374)、[widgets/workspace.py](../../anylabeling/views/labeling/widgets/workspace.py)、[actions/builder.py](../../anylabeling/views/labeling/actions/builder.py) | 先看 `__init__` 的装配顺序与两个装配模块，不建议从首行顺序读完 2271 行 |
| 6 | [file_list/controller.py](../../anylabeling/views/labeling/file_list/controller.py)、[operator/gate.py](../../anylabeling/views/labeling/operator/gate.py)、[auto_labeling_handoff.py](../../anylabeling/views/labeling/auto_labeling_handoff.py) | T8 拆出的三个宿主回调型控制器：文件表规则、浏览模式/归属、自动标注合并（每个都有宿主契约 docstring） |
| 7 | [canvas.py:3596-3644](../../anylabeling/views/labeling/widgets/canvas.py#L3596-L3644)、[shape.py:140-167](../../anylabeling/views/labeling/shape.py#L140-L167) | 分别理解图形完成事件和序列化结构 |
| 8 | [label_file.py](../../anylabeling/views/labeling/label_file.py) | 理解旧 XLABEL JSON 只读加载、`checked` 忽略与 `ensure_attribution`（原子 `save` 已删，写库读 `annotation_editor.py` 的 `save_database_labels` 与 `services/dataset/repository.py`） |
| 9 | [model_manager.py](../../anylabeling/views/labeling/model_manager.py)、[services/inference/session.py](../../anylabeling/services/inference/session.py)、[services/inference/registry.py](../../anylabeling/services/inference/registry.py) | 在主线之后理解模型注册/加载与评估共用的推理会话，不必先读全部适配器 |
| 10 | [file_search.py](../../anylabeling/views/labeling/utils/file_search.py)、[dataset_statistics.py](../../anylabeling/views/labeling/utils/dataset_statistics.py)、[model_storage.py](../../anylabeling/services/auto_labeling/model_storage.py) | 分别理解 fork 新增的查询/统计语义和模型目录兼容策略 |

## 12. 维护场景定位

| 场景 | 优先查看的 2—3 个文件 |
|---|---|
| 改绘制/编辑 UI | [canvas.py](../../anylabeling/views/labeling/widgets/canvas.py)、[shape.py](../../anylabeling/views/labeling/shape.py)、[test_shape_boundary.py](../../tests/test_canvas/test_shape_boundary.py) |
| 修标签读取或兼容问题 | [label_file.py](../../anylabeling/views/labeling/label_file.py)、[label_converter.py](../../anylabeling/views/labeling/label_converter.py)、[test_label_file_load.py](../../tests/test_labeling/test_label_file_load.py) |
| 新增自动标注模型 | [services/inference/registry.py](../../anylabeling/services/inference/registry.py)、[model.py](../../anylabeling/services/auto_labeling/model.py)、[models.yaml](../../anylabeling/configs/models.yaml)、[views/labeling/model_manager.py](../../anylabeling/views/labeling/model_manager.py) |
| 改配置或快捷键 | [config.py](../../anylabeling/config.py)、[xanylabeling_config.yaml](../../anylabeling/configs/xanylabeling_config.yaml)、[runtime_applier.py](../../anylabeling/views/labeling/settings/runtime_applier.py) |
| 改登录/门禁/标注归属 | [operator/gate.py](../../anylabeling/views/labeling/operator/gate.py)（`OPERATOR_*_ACTIONS`、`prepare_attribution`、`baseline/suppress`）、[identity/session.py](../../anylabeling/services/identity/session.py)、[label_file.py](../../anylabeling/views/labeling/label_file.py)（`ensure_attribution`）、[test_operator_gate.py](../../tests/test_labeling/test_operator_gate.py) |
| 增删动作或改菜单 | [actions/builder.py](../../anylabeling/views/labeling/actions/builder.py)、[actions/menus.py](../../anylabeling/views/labeling/actions/menus.py)、[test_file_table.py](../../tests/test_labeling/test_file_table.py)（工具栏） |
| 改文件表/列/排序/缩略图/多选批量动作 | [file_list/controller.py](../../anylabeling/views/labeling/file_list/controller.py)、[file_list/table.py](../../anylabeling/views/labeling/file_list/table.py)、[test_file_table.py](../../tests/test_labeling/test_file_table.py) |
| 改类别管理（标签管理器）/类别页 | [widgets/label_manager.py](../../anylabeling/views/labeling/widgets/label_manager.py)、[operator/gate.py](../../anylabeling/views/labeling/operator/gate.py)（只读门禁）、[test_label_manager.py](../../tests/test_labeling/test_label_manager.py) |
| 改自动标注结果合并/完成对象 | [auto_labeling_handoff.py](../../anylabeling/views/labeling/auto_labeling_handoff.py)、[auto_labeling.py](../../anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.py)、[test_auto_labeling_finish.py](../../tests/test_labeling/test_auto_labeling_finish.py) |
| 改窗口布局/右侧栏/画布视图 | [widgets/workspace.py](../../anylabeling/views/labeling/widgets/workspace.py)、[widgets/splitters.py](../../anylabeling/views/labeling/widgets/splitters.py)、[mainwindow.py](../../anylabeling/views/mainwindow.py) |
| 改窗口 chrome/标题栏/菜单 | [widgets/frameless/window.py](../../anylabeling/widgets/frameless/window.py)、[title_bar.py](../../anylabeling/widgets/frameless/title_bar.py)、[menu_bar.py](../../anylabeling/widgets/frameless/menu_bar.py)、[mainwindow.py](../../anylabeling/views/mainwindow.py)；设计见 [无边框窗口模块-讨论稿](无边框窗口模块-讨论稿.md) |
| 改训练数据集读取/统计/映射/物化 | [services/training/dataset/](../../anylabeling/services/training/dataset)（`readers/yolo.py`、`readers/database.py`、`breakdown.py`、`view.py`、`source.py`、`contract.py`）、[services/formats/](../../anylabeling/services/formats)（`yolo.py`、`yaml_io.py`）、[test_dataset_view.py](../../tests/test_auto_training/test_dataset_view.py)、[test_dataset_breakdown.py](../../tests/test_auto_training/test_dataset_breakdown.py)、[test_dataset_source.py](../../tests/test_auto_training/test_dataset_source.py)、[test_training_view.py](../../tests/test_auto_training/test_training_view.py)、[test_formats_yolo.py](../../tests/test_utils/test_formats_yolo.py) |
| 改训练窗口“数据”页 UI | [dataset_panel.py](../../anylabeling/views/training/dataset_panel.py)、[training_window.py](../../anylabeling/views/training/training_window.py)（`self.data_panel`）、[ultralytics_page.py](../../anylabeling/views/training/ultralytics_page.py)、[test_dataset_panel.py](../../tests/test_auto_training/test_dataset_panel.py)、[test_dialog.py](../../tests/test_auto_training/test_dialog.py) |
| 改 Ultralytics 训练窗口结构 | [ultralytics_dialog.py](../../anylabeling/views/training/ultralytics_dialog.py)（工厂）、[ultralytics_page.py](../../anylabeling/views/training/ultralytics_page.py)、[ultralytics_controller.py](../../anylabeling/views/training/ultralytics_controller.py)、[test_dialog.py](../../tests/test_auto_training/test_dialog.py) |
| 改训练动作条/配置预设/预览 | [training_window.py](../../anylabeling/views/training/training_window.py)、[framework.py](../../anylabeling/views/training/framework.py)、[sample_preview.py](../../anylabeling/views/training/sample_preview.py)、[test_training_window.py](../../tests/test_auto_training/test_training_window.py)、4 个 `.ts` 与 `zh_CN.qm` |
| 改训练壳翻译/环境块 | [training_window.py](../../anylabeling/views/training/training_window.py)（`TRANSLATION_CONTEXT`/`_tr`/`_build_environment_group`/`state_changed`/关窗隐藏）、[ultralytics_page.py](../../anylabeling/views/training/ultralytics_page.py)（Env 绑定壳）、[test_training_windows.py](../../tests/test_auto_training/test_training_windows.py)、4 个 `.ts`/`qm` |
| 改后台训练/状态栏 | [training_window.py](../../anylabeling/views/training/training_window.py)（顶层窗口/`prepare_for_application_close`）、[label_widget.py](../../anylabeling/views/labeling/label_widget.py)（`attach_training_window`/状态栏）、[special_workspaces.py](../../anylabeling/views/labeling/special_workspaces.py)、[builder.py](../../anylabeling/views/labeling/actions/builder.py)（显示训练窗口动作）、[menus.py](../../anylabeling/views/labeling/actions/menus.py) |
| 改训练监控/指标/日志面板 | [metrics.py](../../anylabeling/services/training/runtime/metrics.py)、[metrics_panel.py](../../anylabeling/views/training/metrics_panel.py)、[charts.py](../../anylabeling/views/common/charts.py)（`LineChart`）、[test_metrics.py](../../tests/test_auto_training/test_metrics.py)、[test_metrics_panel.py](../../tests/test_auto_training/test_metrics_panel.py)、各 worker 的指标源 |
| 改训练进度/真实 epoch | RF-DETR [worker.py](../../anylabeling/services/auto_training/rfdetr/worker.py) 的 `ProgressTap`/`_EPOCH_RE`/`stream_tensorboard_metrics`（TB step ≠ epoch）；[metrics.py](../../anylabeling/services/training/runtime/metrics.py) 的 `latest_value`/同 epoch 合并；[metrics_panel.py](../../anylabeling/views/training/metrics_panel.py) 的进度条与日志 Epoch 兜底 |
| 新增训练框架 / 改训练壳 | [training_window.py](../../anylabeling/views/training/training_window.py)、[framework.py](../../anylabeling/views/training/framework.py)、[runtime/settings.py](../../anylabeling/services/training/runtime/settings.py)、[test_training_window.py](../../tests/test_auto_training/test_training_window.py)、菜单 `builder.py` 与 `special_workspaces.py` |
| 改 RF-DETR 训练页 | [rfdetr_dialog.py](../../anylabeling/views/training/rfdetr_dialog.py)、[test_rfdetr_dialog.py](../../tests/test_auto_training/test_rfdetr_dialog.py)、4 个 `.ts` 与 `zh_CN.qm` |
| 改 RF-DETR 导出注册 | [export_auto_labeling.py](../../anylabeling/services/auto_training/rfdetr/export_auto_labeling.py)、[rfdetr_dialog.py](../../anylabeling/views/training/rfdetr_dialog.py)（`RFDETRController.register_export()`）、[test_rfdetr_export.py](../../tests/test_auto_training/test_rfdetr_export.py) |
| 改 RF-DETR 训练窗口/菜单 | [rfdetr_dialog.py](../../anylabeling/views/training/rfdetr_dialog.py)、[builder.py](../../anylabeling/views/labeling/actions/builder.py)、[special_workspaces.py](../../anylabeling/views/labeling/special_workspaces.py)、[test_rfdetr_dialog.py](../../tests/test_auto_training/test_rfdetr_dialog.py)、4 个 `.ts` 与 `zh_CN.qm` |
| 改 RF-DETR 训练（档位/参数/worker） | [rfdetr/config.py](../../anylabeling/services/auto_training/rfdetr/config.py)、[rfdetr/worker.py](../../anylabeling/services/auto_training/rfdetr/worker.py)、[rfdetr/trainer.py](../../anylabeling/services/auto_training/rfdetr/trainer.py)、[test_rfdetr.py](../../tests/test_auto_training/test_rfdetr.py)、`app.py`（`rfdetr-worker` 分发） |
| 改训练子进程/探针/事件协议 | [runtime/environment.py](../../anylabeling/services/training/runtime/environment.py)、框架绑定层 `services/auto_training/*/environment.py`、[test_environment.py](../../tests/test_auto_training/test_environment.py)、worker 脚本 |
| 改模型下载/续传/校验/隔离 | [artifacts.py](../../anylabeling/services/models/artifacts.py)、[model.py](../../anylabeling/services/auto_labeling/model.py)、[trainer.py](../../anylabeling/services/auto_training/ultralytics/trainer.py)（`resolve_training_model_path`）、[test_artifacts.py](../../tests/test_models/test_artifacts.py)、[test_model_download.py](../../tests/test_models/test_model_download.py) |
| 改训练 payload/事件 | [trainer.py](../../anylabeling/services/auto_training/ultralytics/trainer.py)、[worker.py](../../anylabeling/services/auto_training/ultralytics/worker.py)、[environment.py](../../anylabeling/services/auto_training/ultralytics/environment.py) |
| 改 PPOCR 服务或结果 | [pipeline.py](../../anylabeling/views/labeling/ppocr/pipeline.py)、[data_manager.py](../../anylabeling/views/labeling/ppocr/data_manager.py)、[config.py](../../anylabeling/views/labeling/ppocr/config.py) |
| 改依赖、打包或更新 | [pyproject.toml](../../pyproject.toml)、[build_executable.sh](../../scripts/build_executable.sh)、[package_updates.py](../../scripts/package_updates.py) |

## 13. 已知代码问题与风险

### 13.1 已确定的问题

| 位置 | 问题与建议 |
|---|---|
| ~~`ultralytics_dialog.py`（fork.63 前旧行号）~~ | **已修正（fork.63）**：`self.training_status = "idle"` 由比较改为赋值；`start_training()` 已加入任务类型/数据集校验分支，状态迁移由 `tests/test_auto_training/test_dialog.py` 的对话框用例覆盖 |
| [~~types.py:1-10~~](../../anylabeling/services/auto_labeling/types.py) | **已修正（2026-12-02，T15）**：`DownloadCancelledError` 原来连续定义两次（前者被遮蔽），现在只保留一个，并作为模型工件层的取消信号 |
| [editors.py:858-948](../../anylabeling/views/labeling/ppocr/editors.py#L858-L948)、[widgets.py:218-308](../../anylabeling/views/labeling/ppocr/widgets.py#L218-L308) | `_parse_span_int` 和 `_PPOCRHTMLTableParser` 基本重复；建议提取共同实现，防止表格解析行为分叉 |
| [app.py:42-50](../../anylabeling/app.py#L42-L50)、[mainwindow.py:108-115](../../anylabeling/views/mainwindow.py#L108-L115) | WSL 检测重复实现；建议统一，避免平台判断漂移 |
| [label_list_widget.py:135-139](../../anylabeling/views/labeling/widgets/label_list_widget.py#L135-L139) | `find_item_by_shape()` 未找到 Shape 时返回 `None`，调用方需自行处理缺失；建议明确缺失项契约并补测试（原“异常被注释”的旧描述已不适用） |
| [label_widget.py:1906](../../anylabeling/views/labeling/label_widget.py#L1906)、[canvas.py:1898](../../anylabeling/views/labeling/widgets/canvas.py#L1898)、[canvas.py:3178-3182](../../anylabeling/views/labeling/widgets/canvas.py#L3178-L3182)、[canvas.py:3241](../../anylabeling/views/labeling/widgets/canvas.py#L3241)、[canvas.py:3276-3277](../../anylabeling/views/labeling/widgets/canvas.py#L3276-L3277) | 存在注释掉的设置/UI/几何代码；建议确认保留原因后删除或转为有效任务。静态证据不足以把对应功能判为死代码 |
| [services/dataset/yolo_dataset.py](../../anylabeling/services/dataset/yolo_dataset.py) | **已修正（fork.112，T14）**：当前服务层 0 处 import `views.*`；`yolo_dataset.py:30` 使用 `from ..formats.registry import get_adapter`（L258/L352 调 `read_label()`）；`services/formats/label_converter.py` 当前为 2894 行 Qt-free 实现，旧视图路径为 27 行 shim；后续不得新增同类反向引用（`yolo_dataset.py:30` 的 `get_adapter` 在 L258/L352 调用 `adapter.read_label()`，复核仍准确） |
| `tests/test_labeling`（T8 基线记录：6 个失败，基线与重构后相同；后续版本基线见 §16） | `test_label_widget_attributes::test_save_attributes_uses_standard_shape_serialization`（伪对象缺 `_prepare_attribution`）、`test_label_widget_brush_mode::test_draw_mode_disables_active_action`（伪对象缺 `_apply_operator_gate`）、`test_label_widget_metrics::test_window_title_includes_annotation_checked_status`（标题已在 fork.13 改为 `[x,y\|路径]`，用例仍断言旧格式）、`test_upload_shape_attributes` 的 2 个用例（属性配置合并断言）属**用例未跟上实现**的测试债，不是产品回归；T8 未擅自修改这些用例，建议单独排期修正 |

此外，按包对比时 `tests/test_canvas`（6 失败）、`tests/test_auto_labeling`（3 失败）、`tests/test_auto_training`（3 失败）在基线树中即失败且集合与重构后一致，属本轮之前已存在的失败，未在 T8 范围内处理；`tests/test_widgets` 的 `test_brightness_contrast_updates_are_throttled` 为计时抖动（单跑复现 1/3），本次未改动该类。

按 `TODO`/`FIXME`/`deprecated`/`临时处理` 检索到 38 处（30 个文件；其中 TODO/FIXME 25 处），不等于 38 个缺陷。明确废弃兼容点包括 `output` 参数 [label_widget.py:126-130](../../anylabeling/views/labeling/label_widget.py#L126-L130) 和矩形两点旧格式 [label_file.py:76-85](../../anylabeling/views/labeling/label_file.py#L76-L85)；移除前需保留迁移测试。

### 13.2 风险：当前未必是缺陷，但修改时容易出问题

- 配置分散在 YAML、QSettings 和多类 JSON 中；API key 也会写入聊天/PPOCR 设置文件，调整存储或日志时需注意敏感信息。
- 自动保存直接在 `set_dirty()` 内同步调用 `save_labels()` 写 SQLite（GUI 线程，附带文件表/统计/标签库刷新联动），高频编辑可能放大 DB 写频率与状态联动；且仍先拼一个 `.json` 形参字符串（后端忽略该文件名）。
- 模型动态导入、QtMultimedia/QtPdf 等条件依赖使静态覆盖可能不完整。
- 核心大文件与共享全局状态较多，局部修改可能产生跨窗口、跨线程副作用。
- 模型缓存校验失败后会删除并重新下载，修改该逻辑需考虑异常断网及已有本地文件保护。
- 模型目录迁移是逐项 `move`、同名跳过并收集错误，不是全量原子迁移；跨卷或权限失败时可能只有部分条目移动，排障需同时检查新旧目录。
- 统计刷新同步在 GUI 线程调用 `repository.statistics_rows()` 聚合当前库活动对象（fork.117 已删除逐图 `collect_entries()` 读取标注 JSON sidecar 的旧路径），大库/大结果集时仍可能阻塞 UI；修改刷新策略需保留统计与搜索的一致性。
- 更新与远程服务端点存在硬编码默认值，环境切换时需同步配置和打包元数据。
- 本地账号只是身份约定：机器级 `platform.db`（含 `operator` 表，旧名 `operators.db` 仅为迁移来源）和项目库 `xanylabeling.db` 的 `image_file.editor` 都在本机磁盘上，能改文件的人可以改写 `editor`（导入的源 XLABEL JSON 亦可自带 `author`），口令与 PBKDF2 只能防止直接读出明文，不构成防篡改或不可抵赖。
- 归属是单值“最后修改人”：多人先后编辑同一张图片时只保留最后一次，不会保留历史；需要完整历史应等 T3 的 revision 审计，不要在此字段上叠加数组。
- 门禁依赖 `OPERATOR_REQUIRED_ACTIONS` 清单：新增编辑类动作若未登记，界面不会置灰，只能靠写入保护兜底，用户会遇到“改了才要求登录”的打断。
- 专项工作区（点云/PPOCR/VQA/分类）与自动标注面板按钮未纳入门禁；它们改动的不是主标注 JSON 的 `author` 约定，但会让部分工作流在未登录状态下仍可产生内容。
- 无边框窗口的 Windows 原生行为（`WM_NCHITTEST`、`WM_GETMINMAXINFO`）只有静态与离屏验证，未在真实桌面回归；出问题时可用 `frameless: false` 回退，但**回退需重启**。
- 标题栏/菜单栏与 Qt 内建 overflow 按钮的样式可能不完全一致；`QMenuBar` 内建 extension 的配色未单独定制。
- 菜单显隐状态存于 QSettings；若用户换了工作目录或配置，菜单显示状态可能与预期不同，属于按应用保存而非按项目保存。
- 标题栏宿主按钮（操作员芯片、侧栏开关、全屏按钮）沿用原 `QToolButton` 控件，键盘焦点/可访问性未专门调整；全屏按钮的图标颜色在启动时按当时主题生成，运行中换主题不会重绘（与侧栏开关一致）。
- 全屏只有一个 `FramelessWindow.fullscreen_action`（`F11` + 视图菜单 + 标题栏按钮）；`MainWindow._sync_fullscreen_button()` 只改文案/图标，**不要**给标题栏按钮另建 `QAction` 或 `setChecked` 之外的独立状态，否则会出现“图标显示未全屏、窗口已全屏”的分叉。
- **`nativeEvent` 不得调用 `super().nativeEvent()`**：fork.7 曾因此在 Windows 上启动即崩溃（PyQt6 重入虚函数），fork.8 改为返回 `(False, 0)`；后续再覆写 Qt 原生事件时需沿用该写法。
- **拆分模块的宿主契约是隐式接口（T8）**：`FileListController`、`OperatorGate`、`AutoLabelingHandoff` 与 `workspace`/`actions` 构建函数都通过 `host` 属性表回调 `LabelingWidget`；重命名或删除宿主属性不会在 import 期报错，只会在运行时以 `AttributeError`/静默 `getattr` 回退暴露。改宿主属性时必须同步对应模块 docstring 并跑定向测试。
- **文件表“只选不打开”只能依据控件自身手势（fork.22）**：`FileTableWidget._selection_only_gesture` 在 Ctrl/Shift 按下与 Ctrl/Shift+导航键时置位，`file_selection_changed()` 只看它。不要改回 `QApplication.keyboardModifiers()`：同进程内其它测试/控件残留的修饰键状态会让导航被误判为批量选择（fork.22 开发中因此让 `test_image_switch` 失败）。
- **图片标签与图片标志只有“图像属性”页一处 UI（fork.22/fork.31），批量写入走文件表右键（fork.32/fork.37）**：该页在 `RightSidebarTabs.ALWAYS_VISIBLE_TABS` 中，旧配置里隐藏 `flags` 的项会被丢弃；fork.31 删除了文件表 `标签` 列与标题栏“编辑图片标签”按钮，图片标签只在“图像属性”页读写，`FileListController.set_row_tags()` 已不存在。fork.32 的批量入口是 `Set Tags…` → `apply_image_tags()`：DB-only 写入用 `save_annotation` 重写该图全部对象/关系（读的是库里的已保存内容）并盖章归属（fork.117 起 `apply_image_tags` 无 JSON 分支）；不要把未保存的内存形状合并进批量写，也不要在批量写后把当前图片标记为脏。fork.37 的 `mode` 只能是 `add`/`replace`/`delete_all`：`replace` 必须传 `old_tags`，只处理包含旧标签的图片并保留其它标签；不要用“空的 replace”实现删除全部，删除全部走 `delete_all` 且先二次确认。
- **“类别”页的标签管理器只走 DB（fork.23；fork.117 DB-only）**：`LabelManagerPanel._rewrite_files()` 仅走 `_rewrite_database()` → `repository.rename_category/delete_category/rewrite_categories()`；JSON 读写分支已删除（fork.117），无库返回 False/空行。批量改写不统一盖 `author`/`modified_at`，后续服务化时再统一。
- **原生文件对话框与编辑人筛选（fork.42，fork.60 修正）**：文件/文件夹选择使用 Qt 静态 API（默认 `DontUseNativeDialog=False`，即系统原生对话框）；fork.42 曾把 `file_dialog_preview.py` 显式设为 `False` 导致该预览子类崩溃，fork.59 曾把它改回非原生，fork.60 直接删除该子类，统一走 `views/file_dialogs.py` 的四个 helper（原生政策集中、返回值归一化），并删除图片/JSON 预览面板。**当前仍有 4 处直接调用 `QFileDialog`**：`training_window.py:406/427/466`、`rfdetr_dialog.py:301`（2026-12-29 复核），新增入口不要继续复制。搜索新增 `editor::张三`/`author::张三`（精确、不区分大小写），DB 走 `image_summaries(editor=...)` 的 `f.editor` 过滤，JSON 走 `_LabelData.editor`；文件表不新增列，文件名 tooltip 显示“编辑人：%s”。文件表右键“移动到文件夹…”→ `FileListController.move_rows_to_folder()`：目标在数据集根内时 `shutil.move` 图片+同名 JSON 后 `DatasetRepository.move_image()` 更新 `rel_path/file_name`；目标在根外时先确认“移出数据集”，移动文件后 `delete_image()` 软删并从文件表移除（文件保留在新目录）。失败回滚文件并保留原行；成功后更新文件表路径、`fn_to_index`、当前图片、标签库路径。缺失文件仍只由 `load_file()` 弹“移除/跳过”，不做自动重定位。移动/删除都必须先处理当前图片未保存修改（`may_continue()`）。
- **DB 模式覆盖到 P3a（fork.30/fork.39/fork.101）**：打开含库目录、文件表、单图读写、划分、搜索、统计、类别读取/按范围改名/删除、X-AnyLabeling 导入建库、回收站删除/恢复/清空已接 DB；普通目录无库时首次打开会自动建库/导入（fork.27）；无图片目录也会创建空数据集（fork.101，`create_empty_dataset(require_empty=False)`，状态栏“已创建空数据集：%s”）。fork.39 起 `import_image_folder()` 对**任何目录**都先 `_ensure_dataset_for_folder()`，建库失败直接返回（不再静默回退到 JSON 读写）；`auto_db` 参数已在 fork.116 移除。图片文件被外部删除/移走时，`load_file()` 的 `_handle_missing_file()` 只弹“从列表移除/跳过”，移除时把 DB 行软删除并从文件表删行，不扫描全盘、不自动改其他 `rel_path`。P3b 目录级 COCO/VOC/LabelMe/LabelImg 导入建库、同步文件数据仍未接入（注意非 YOLO“上传”写库已由 fork.122 全部接入，入口不同；YOLO 数据集目录导入见 `services/dataset/yolo_dataset.py`，fork.66）；项目文件由 T5/fork.129 以 `.xalp` 清单实现（不存 DB）；训练数据源已在 fork.69 支持数据集库（经训练内核物化，只读数据库）；**fork.119 起所有 GUI 导出（YOLO/VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM-R1/tlabel）均从 DB 读取标注**（`LabelConverter` data/annotations 输入；旧 JSON 读取仅 CLI/输入转换），不再读 `<image>.json` sidecar；导出快照在 GUI 线程构建。首次自动导入是同步操作，超大目录会阻塞；文件表仍是 `QTableWidget`，7553 行约 0.8s（fork.29 已把缩略图改为视口懒加载；数万行虚拟化要求已写入设计书 §4.4）；简单 `label::`/`tags::`/`editor::`(`author::`)/`split::`/`shape::0`/普通文件名搜索已下推 SQL，复杂布尔/属性/描述/正则仍逐图求值；统计反筛不再自动加载第一张图。`checked` 已从搜索语法、DB、文件表/审核动作/快捷键/画布审核 UI/写入及导出 skip 移除（fork.118/119；不建 DB checked）；图级审核由 T32 `image_file.state`（目标 `asset.state`）+ `image_state_audit` 承担（fork.120；schema v5）。类别批量编辑不写 `editor/modified_at`。`Save As`/`Change Output Dir` 动作与主应用入口已于 fork.123 移除；`--output`/`Save As` 配置键被忽略；拖入/外部打开单图走 T31 导入去向弹窗（`ImportDestinationDialog`），不再落入 JSON 临时列表。导入冲突仍是整批 skip/replace，不是逐项清单。
- **DB 模式首行加载依赖选择信号（fork.24/P1）**：`_load_database_folder()` 先设 `_no_selection_slot` 再 `setCurrentRow(0)`，随后显式 `load_file()`；`load_file()` 在目标行不是当前行时会先清空 `host.filename` 再切行，否则首图会被“点击当前文件”判断吞掉。改选择/加载逻辑时要同时验证已有库目录、无库自动建库目录与只读副窗口路径。
- **文件表不再绘制审核状态圆点（fork.33）**：`FileListController.build_row_cells()`/`apply_row_state()` 只维护对象数量；`create_file_status_icon()`、`FILE_*_COLOR`、`status_icons` 已删除，`apply_row_state(row, checked, shape_count)` 改为 `apply_row_state(row, shape_count)`。`checked` 的行内 checkState/UserRole、快捷键与“检查状态”菜单/动作已删除（fork.118）；`FileMeta.checked` 移除；T32 用文件表第 6 列（fork.120 初名“状态”，fork.127 起表头为“审核”/`Review`）+ `image_file.state` 展示图级审核；不要恢复对象列圆点或旧 checked 勾选。
- **对象编辑对话框的行为（fork.33）**：`LabelDialog` 的窗口标题是 `Object Edit`；`label_clicked()` 连接 `itemClicked`，用于“点击的类别项已经是 current item”时（单类别列表）仍填充输入框。不要用 `currentItemChanged` 代替它，也不要删除该连接，否则单类别场景会退回“需要手动再输入一次”。
- **候选弹窗、Tab 循环与类别 ID（fork.91）**：startswith 补全必须是 `PopupCompletion`，不能退回 `InlineCompletion`（否则“黑”会被立即改写，其他“黑*”类别不可见）。`Tab`/`Shift+Tab` 的拦截必须放在 `LabelQLineEdit.event()` 而不是 `keyPressEvent()`：`QLineEdit` 在 `event()` 里先处理 Tab 焦点遍历，只在 `keyPressEvent()` 拦截不会生效（已实测）。循环只包含 `ItemIsEnabled` 的类别，候选文本来自 `item.text()`；ID 用 `LABEL_ID_ROLE` + delegate 绘制，禁止拼进 `item.text()`，否则 `findItems`、补全、上传和 `label_categories` 的 `(名称, 状态)` 判据全部失真。ID 只在 `_category_order` 非空（已设置数据集类别顺序，即数据库模式）时写入；未打开数据集/未设置顺序时无权威顺序，必须保持为空。
- **对象编辑对话框的类别来源（fork.67，fork.85 状态，fork.86 序号，fork.87 顺序）**：`LabelDialog.label_list` 只是**会话列表**——启动时用 `.xanylabelingrc` 的 `labels` 播种，之后仅由 `add_label_history()`（新建/改名对象）与“上传 → 标签类别”追加。DB 模式下类别权威在 `category` 表（“类别”页读 `category_counts()`、统计读 DB），因此打开数据集和每次 `LabelManagerPanel.rebuild()` 都必须调用 `LabelingWidget.refresh_label_dialog_categories()` → `label_categories.refresh_from_repository()` → `LabelDialog.set_dataset_labels()` 做覆盖式同步；否则会出现“类别页 3 个类别、对象编辑只有 1 个”的不一致（fork.67 反馈）。同步逻辑放在视图层的 `views/labeling/label_categories.py`（状态经 `add_category_item()` 交给对话框设置 flags/tooltip）；该模块本身不直接 import Qt，但经 `utils/label_status` → `utils/theme` 间接依赖 PyQt，不是 backend 模块；勿把来源改回配置文件；新增会改变类别集合或状态的路径必须走 `rebuild()` 或显式调用同步。`apply_categories()` 以 `(名称, 状态)` 为变更判据，只改名称不会重建；**数据库同步必须传 `sort=False`**（fork.87）——对象编辑列表严格跟随 `category.sort_index`，不能被“Sort Labels”按名称重排；`LabelDialog._dataset_order` 为真时 `add_label_history()` 也追加而不排序。`apply_categories()` 即使条目未变也会刷新 `set_category_order()`，因为顺序本身可能已变（排序后的列表与数据库顺序可能暂时相同）。
- **`file_list.column_widths` 是自由映射（fork.34）**：列宽键是数据（`"0"`、`"4"`…），不是 schema；默认配置必须声明 `column_widths: {}`，且 `update_dict()` 通过 `_FREEFORM_CONFIG_KEYS` 整体合并，不能再逐键校验，否则每次启动都会出现 `Skipping unexpected key in config: column_widths` 并丢失已保存列宽。
- **标签库的写盘、登录、词表与查找（fork.34–fork.36）**：`TagLibraryWidget` 只出视图、`tag_clicked`/`tag_search_requested`，写盘在 `LabelingWidget._on_tag_library_tag_clicked()`（`_ensure_operator()` → 加 tag → `_save_file()`，由归属门禁盖章）；`save_labels()` 成功后必须走 `_on_tags_persisted()`，批量标签成功后走 `_on_batch_tags_persisted()`，导入/移除行走 `_invalidate_tag_library()`，否则标签库词表缓存或 DB `tag_counts()` 查询会停留在旧数据（JSON `TagCatalog` 已删）。标签库在浏览模式必须保持可点击，由点击处理弹出登录提示；不要让 `OperatorGate.apply()` 禁用它。库中只列当前图片“尚未添加”的 tags；**单击只选中，双击/Enter 才添加**（降低误触写盘），移除仍用图片标签 chips 的 ×。词表是**数据集**级：DB 用全部活跃图片（`tag_counts()`；JSON `TagCatalog` 已在 fork.117 删除）；搜索过滤不改变词表。chip 宽度按最长标签自适应（96–200px），不要退回固定 112px 网格（曾把 4 字标签压成“暗…”）。右键/`Ctrl+单击` 走 `_search_tag_from_library()` 写 `tags::`；`tags::` 的 JSON 求值在 `file_search._matches_tags()`，DB 快路径在 `DatasetRepository.image_summaries(tags=...)`，两处必须同时维护。原 `flag_widget` 已隐藏但仍是图片级 `flags` 的存储/签名来源，不要删除。
- **“类别”页的实时刷新依赖显式 `invalidate()`（fork.31）**：`LabelManagerPanel.invalidate()` 只在“类别”页是当前页时用 120ms 定时器重建，隐藏时只置脏并在切页时 `ensure_built()`；新增会改变类别集合的路径（例如新的批量编辑命令）必须调用它，否则页面保持旧数据。切页钩子 `RightSidebarTabs._on_right_tab_changed()` 必须用“同一性 + 祖先链”判断面板是否在该页（tab page 是 `labels_panel` 容器），不要退回 `page is label_manager_widget`（fork.32 修复的正是该缺陷）。DB 模式重建查 `category_counts()`（JSON 扫描分支已随 fork.117 删除）。不要在 paint/resize 之类的路径里调用 `rebuild()`。
- **统计合计单元格的语义（fork.32）**：`filter_for_cell()` 对合计行返回 `split`，对合计列返回 `label`/`objectless`，对右下角和合计行标签返回 `all_images=True`；`RightSidebarTabs._on_statistics_filter_requested()` 收到 `all_images` 时清空搜索框（不写空条件）。表头 `Class`/`Total` 仍不可点击；改统计口径时同步 `StatisticsFilter`、搜索转义和 `test_statistics_table.py`/`test_dataset_statistics.py`。
- **YOLO 检测/分割/旋转框导出的目录契约（fork.44，fork.87 数据源修正）**：`export_yolo_annotation()` 对 `hbb/obb/seg` 固定写 `<root>/images/<split>/...`、`<root>/labels/<split>/...`，`split` 只取 `train/val/test/none`，空划分也建目录；导出根生成 `data.yaml`（`path` 绝对路径、`train/val/test`、`nc`、`names`），`none` 只注释说明、不参与训练。DB 模式以 `image_file.split` 为准；`YOLO Pose` 仍走关键点配置和旧目录结构。默认导出根改为图片目录同级 `dataset_YYYYMMDD`（fork.88 的“父目录 + 数据集名称”对话框；原 `yolo_dataset` 可手填）。**fork.88 起 YOLO/VOC/COCO/DOTA/MOT 共用 `ExportDestinationDialog`**：空目录不提示，非空只提供合并/重命名/取消，不再删除目录；路径/名称规则在 `services/export/destination.py`。**fork.87 起 DB 模式的标注数据源是 `DatasetRepository.load_annotation()`（`_dataset_annotation_data()`），不再读图片旁 JSON sidecar**；`LabelConverter.custom_to_yolo(..., data=...)` 接受外部数据，seg 分支把 `rectangle`（含 2 点旧格式）/`polygon`/`quadrilateral` 都转成 YOLO 多边形；DB 模式跳过 JSON `checked` 状态过滤。**fork.119 起所有 GUI 导出（YOLO/VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM-R1/tlabel）均以 DB 为标注源**：`export.py` 在 GUI 线程构建 `{abspath: data}` 快照；`LabelConverter` 的 `data=`/`annotations=` 输入不读 sidecar，`None` 时保留旧 JSON 读取仅供 CLI/输入转换。改导出时必须验证旁置旧 sidecar 不生效、无库拒绝、源 JSON 哈希不变。
- **上传落盘/落库与翻译上下文（fork.49）**：DB 模式下 DatasetRepository 是唯一数据源，任何“上传”都必须落到库里；只写 JSON sidecar 的上传会显示成功但界面不变（fork.49 之前的真实缺陷）。YOLO 四格式（fork.49）与其余 9 种非 YOLO 格式（fork.122 T10）均已接入 DB 写库（`_reject_dataset_mode_upload()` 已删除，非 YOLO 走 `format_import` → `store_annotation`）；新增格式必须直接写库，不要新增 JSON sidecar 写盘路径。JSON 工作模式已退出；`preserve_existing` 在 DB 模式先读库内标注再合并（fork.49 的语义保留）。翻译方面：**`pylupdate6` 只认类体内的 `*.tr()`**；自由函数用 `host.tr`/`self.tr` 时依赖模块级 `TR_CONTEXT`，类内非 `self` 接收者（`self.host`、`parent`、`panel`、`dialog`、`widget`、`_widget`）必须用显式 `QCoreApplication.translate("Context", ...)`；基类方法里写 `self.tr` 会登记到基类而运行时按子类查，必须用显式上下文。`tests/test_i18n` 会把这些规则变成失败用例；改文案后忘了重编 `.qm` 也会被 `.qm` 一致性用例抓到。
- **译文必须保持 `%` 占位符的顺序与类型（fork.50）**：界面字符串用 Python `%` 按位置套参数，译文里只允许改文字、不允许调换 `%d`/`%s` 的先后或互换类型（例如 `Classes: %d from %s` 不能译成“来自 %s 的 %d 个”，否则 `%d` 收到字符串直接 `TypeError` 崩溃）。fork.49 曾因此让“上传 → YOLO Seg”在打开对话框前崩溃；现在 `tests/test_i18n` 的 `test_placeholder_order_matches_source` 会逐条比较源文与译文的有序说明符，`test_classes_hint_template_accepts_its_arguments` 复现该崩溃路径。需要调整语序时，应改写句子结构而不是挪动占位符（如需真正的重排，只能改成 `%(name)s` 命名占位并同步调用点）。
- **重建 `.ts` 会丢弃 `pylupdate6` 抽不到的动态文案（fork.51）**：`pylupdate6 --no-obsolete` 把 `self._tr(...)`、`self.tr(常量)`、`for x in 常量元组`、`_translate("form", ...)`、`QT_TRANSLATE_NOOP(...)` 这些消息当废弃条目删除，导致整块界面回到英文（fork.49 丢掉了右侧栏、回收站、自动标注面板各 30–47 条）。现在由 `scripts/translation_scan.py` 统一补充抽取；改动文案或新增类似写法后，必须跑一次 `generate_languages.py --no-resources` 并**再跑一次确认 `.ts` 无变化**，否则说明新写法没被 scanner 覆盖。不要为了让 `pylupdate6` 满意而删除这些 helper。
- **不要向控件/对话框注入翻译函数（fork.52）**：`TagLibraryWidget(translate=…)`、`BatchTagsDialog(translate=host.tr)` 这类设计会让“抽取时的上下文（类名）”与“运行时的上下文（`LabelingWidget`）”永久不一致，`.ts` 里就算有条目也不生效（fork.51~fork.52 期间图像属性页标签库因此一直英文）。控件一律用自己的 `self.tr`；确需跨上下文时，由调用方用自己的 `tr` 包装**文本**（传字符串）而不是传函数。新增控件时若发现构造函数里有 `translate`/`tr` 回调参数，应视为需要修改的设计。
- **CPU/GPU 打包环境（fork.45–fork.48）**：根目录 [`environment-cpu.yml`](../../environment-cpu.yml) 安装 `python=3.12` + `.[cpu,dev]`，并显式列出 `onnx`/`onnxruntime`；[`environment-gpu.yml`](../../environment-gpu.yml) 安装 `.[gpu,dev]`，并显式列出 `onnx`/`onnxruntime-gpu`（默认 CUDA 12）。`dev` extra 已包含 PyInstaller 和 PySide6（`pyside6-lrelease`），不要在同一个环境混装 `onnxruntime` 与 `onnxruntime-gpu`。GPU 的 CUDA/cuDNN 运行库不由 Conda 文件安装，需在目标机安装并加入 `PATH`。**Conda 会把 pip 子进程 cwd 设为 environment.yml 所在目录**，所以 YAML 必须与 `pyproject.toml` 同目录；[`scripts/setup_conda_env.ps1`](../../scripts/setup_conda_env.ps1) 传入仓库根 YAML 的绝对路径，避免使用复制到 `D:\cbg` 的副本。详细步骤见 [`docs/dev/Windows-CPU打包与安装包教程.md`](Windows-CPU打包与安装包教程.md)。
- **类别顺序只在 DB 模式可调整（fork.31/fork.38/fork.40/fork.85）**：`category.sort_index` 是导出顺序权威；`move_up_button`/`move_down_button` 只有存在 `dataset_repository` 时才启用，`set_category_order()` 只重写该列并把未知/重复名视为失败。纯 JSON 目录没有顺序权威，不要为它伪造一个会话内顺序。DB 模式的 YOLO（hbb/obb/seg）、COCO（rectangle/polygon）、DOTA、MOT/MOTS/ODVG 导出必须走类别顺序查询（`services/export/source.py::dataset_category_names`，在 `export.py` 中以别名 `_dataset_category_names` 导入使用），用与“类别”页相同的 `category_counts()`（含 0 对象类别）顺序创建 `LabelConverter(classes=...)`，不得再弹 `classes.txt`；YOLO/COCO Pose 仍需关键点 YAML。**类别 `status` 不得参与排序/过滤**：导出/训练前只对“非启用类别仍有对象”给出提示（`non_enabled_category_counts()` + `_warn_non_enabled_categories()`），否则 class id 会整体偏移。这里只保证类别集合/顺序来自 DB（`_dataset_category_names()`）；fork.119 起所有 GUI 导出的标注内容也都来自 DB；`LabelConverter` 的旧 JSON 读取仅保留给 CLI `convert`/输入转换。
- **右侧栏最小宽度受页面 `sizeHint` 影响（fork.23）**：`build_workspace()` 用 `sizeHint * 0.8` 计算最小宽度，多列表格（现为六列）原本会把 220 抬到 315；`LabelManagerPanel` 覆盖了 `sizeHint()`/`minimumSizeHint()` 让表格横向滚动，改列数或控件时要重新验证侧栏可拖窄。
- **`label_widget.py` 当前为 2275 行**（`LabelingWidget` 类 **2168 行**、**334** 个方法，T37 后行数含固定 `file_session` 初始化与假宿主回退；自 fork.112 的 2184 行经后续各批功能增加）；剩余实现是窗口外壳/Qt 事件/缩略图/UI 密度与控制器委托，继续拆的收益递减，且需要处理 `eventFilter`、`resizeEvent`、`closeEvent` 与 UI 密度的联动。
- **“上帝类”/拆分评估改为用户 2026-12-27 确认的多维口径**（职责/契约 × 代码量 × 状态所有权 × 修改影响/可测试性，见 [开始.md](../开始.md) §三第 10 条）：不再用单一阈值或“是/否”标签。`Canvas`（类 4340 行/246 方法，文件 4409 行；8 模块已拆，事件/历史/选择/视口与分组旋转仍集中）按代码量和职责都应继续关注；`LabelingWidget`（类 2168 行/334 方法，267 个单语句方法，其余控制器 `Ctor(self)` 新建剩 184 个，`FileSession` 已固定复用）主要是宿主状态集中点，但代码量已长，按新口径仍应评估进一步收敛/拆分，不能仅凭“转发多”豁免。PPOCR 编辑器、PointCloud/Video/Ultralytics 对话框等仍按普通维护风险逐个评估，不按 1000–2000 行阈值自动豁免。
- **视图层仍直接执行“文件系统 + 数据库”多步变更（2026-12-27 复核）**：`TrashDialog`（restore 先移动文件再改 DB、失败回滚；purge 用 `shutil.rmtree` 删 `.trash` 目录）、`DatasetCenterWindow`（删除含二次登录编排；`database.backup_to()` 底层执行 `VACUUM INTO` 备份，但窗口自行 `_delete_files()` 执行 `shutil.rmtree` 删根目录/删库文件，再走 `mark_deleted`+事件）、`FileListController.move_rows_to_folder()`→`_move_one_file()`（`shutil.move` 图片并在存在旧 sidecar 时一并移动，随后 `move_image`/`delete_image` 更新库、失败回滚文件）、`FileSession.move_images_to_trash()` 各自在视图层持有部分不变量与回滚（`LabelManagerPanel` 的 JSON 类别重写已于 fork.117 删除，但 `rewrite_categories()` 仍不写 `editor`/`modified_at`）；新增入口若不抽取共享服务，会复制出不一致的删除/恢复/归属行为。`DatasetPanel._registry_entries_read_only()` 在 RegistryStore 只读打不开时直接 `sqlite3` 读 `platform.db`。详见 §10.5。
- **评估准备仍在 GUI 线程同步执行（位置已随 T35 迁至服务）**：T35（2026-12-29）起读真值（`load_annotation`）、组 tasks、snapshot hash 与 `store.create_run` 由 Qt-free `services/evaluation/preparation.py::prepare_model_run`（`:59-142`）承担，`EvaluationPanel.run_evaluation()`（`evaluation_panel.py:974-1049`）同步调用它后再启动 `EvaluationController`（控制器仍只管 worker 生命周期与逐图/完成落库）。准备代码已从 View 剥离并可 Qt-free 测试，但因保持同线程（T35 默认范围），大库准备阶段的 GUI 线程阻塞风险（合理推断，未实测压测）不变；后续线程化须先定线程内自开只读 DB 连接与取消/迟到规则。
- **SAM 类模型在 CPU 上仍是内存大户**：单次编码约 5 GB 峰值（ViT-L float 实测 5.31 GB），fork.20 的串行锁只消除并发双份峰值；页面文件不足或其它程序占用过多时仍可能 OOM。`_ON_NEXT_FILES_CHANGED_MODELS` 中尚未接入锁的适配器（`segment_anything_2`、`grounding_sam2`、`yolov8_sam2`、`efficientvit_sam`、`geco` 等）遇到同类报错时按 §5.3 方式处理。
- **本机 pytest 环境限制（T8 记录）**：DSH Windows 沙箱下 pytest 以 `mode=0o700` 创建临时目录会让受限进程无法列举（`WinError 5`）；部分测试文件在解释器退出阶段以 `0xC0000409` 结束（基线与重构后一致，与本任务无关）。本地验证需注入放宽 `os.mkdir` mode 的 `sitecustomize.py`（只在 `temporary/`），并按测试包分批执行。

- **数据集注册表与删除/缺失状态（fork.53，fork.92 自动登记）**：`platform.db` 是机器级单文件（当前 `APP_SCHEMA_VERSION="4"` 共 **7** 表：`operator`、`meta`、`dataset_registry`、`dataset_registry_event`、fork.115 的 `inbox_transfer`、fork.121 的 `training_run`/`training_run_image`），用户手工删除会丢注册表（数据集文件仍在，可重新“添加文件夹”）；外部删除的数据集必须置 `missing` 并禁用打开/合并，禁止抛异常；删除必须二次登录 + 备份 + 事件留痕，否则用户绕过软件删除后中心会报错或静默失效。`FileSession._register_dataset()` 在打开/创建 `xanylabeling.db` 后立即登记（已存在则调 `touch()` 刷新 `last_opened_at`，chip 的“最近数据集”依赖它，fork.93），真实 host 的 provider 由 `MainWindow` 注入；测试 host 没有 provider，不能直接写机器级 `platform.db`。注册失败只记日志，不得阻塞打开数据集。
- **文件列表“移除”在数据库模式必须进回收站（fork.92）**：右键 `Move to Recycle Bin` 调 `FileSession.move_images_to_trash()`，文件移到 `<root>/.trash/<image_id>/` 并 `delete_image()` 软删；禁止只从表格 `removeRow` 造成“界面消失但下次重建又出现”。恢复/彻底删除仍只能走回收站对话框；导出/统计/训练所有查询必须过滤 `is_deleted=1`，回收站图片不得进入产物。fork.116 起不再有 JSON 工作模式；Open File/Recent 对 `.json` 提示走输入入口，旧 JSON 测试已迁 DB。**光标位置（fork.93）**：批量 `move_images_to_trash()` 与单图 `_trash_current_image()` 在重建列表前记录 `currentRow()`，重建后落在同一位置（上方被删的行数从行号抵扣、末尾夹紧到 `count()-1`）；当前图仍在列表则回到它的新行号。禁止无条件 `setCurrentRow(0)`，否则删掉正在看的图会跳回第一张。
- **数据集中心打开只读注册表（fork.93）**：`DatasetCenterWindow._fill_table()` 只读 `platform.db` 的 `dataset_registry`（状态/名称/最后打开/路径），计数列留空并由 `_start_counter_fill()` + `_count_fill_timer` 每个事件循环填一行（`_fill_next_counters()`），选中行在 `_on_selection_changed()` 里立即填充并进 `_overview_cache`。禁止在填表循环里对每条目调用 `overview()`/`category_split_counts()`——30 个 2000 图数据集实测那样会让打开从 174 ms 涨到 1264 ms。远程/UNC 条目仍不参与计数预取。
- **类别缓存必须按数据集隔离（fork.92）**：`LabelManagerPanel` 的缓存键必须包含 `dataset_repository`/`dataset_root`，不能只比较文件列表（两个库可以有同名文件，零图库列表为空）；`_close_dataset()` 要 `panel.invalidate()` 并 `refresh_label_dialog_categories()`，否则关闭/切换数据集后对象编辑仍显示上一个库的类别。生产代码已无 JSON 工作模式恢复调用（`apply_categories(..., track_order=False)` 参数仍保留给兼容/测试，生产零调用），关闭数据集/未同步类别顺序时不得伪造 1 基序号/ID 或把配置 labels 当成数据集类别顺序。
- **合并的类别与路径不可按名字推断（fork.53）**：`rel_path` 跨库不可比，必须命名空间复制；`ux_category_name` 决定同名类别只能一行，跨名映射只能由用户显式指定，绝不能按目录/文件名自动映射；无内容哈希时“疑似重复”只提示不自动跳过。
- **T29/T32/T33/T10/T21/T20/T27/T23/T5/T26/T28/T25/T6/T1/T4/T12 方案 B 完成状态 + T16 真实环境验证 + 排期状态清理（2026-12-29；fork.136）**：Batch 1 DB 写穿；Batch 2 核心 JSON 工作模式退出；Batch 3a 数据层 JSON 路径退出；Batch 3b 批处理/裁剪/共享工作区/核心 Tools/checked 清理；Batch 4 GUI 导出全面 DB 化、导出 checked skip 移除、可视化 DB-only、`file_meta.read_file_meta`/`LabelFile.save` 删除、训练物化只读 DB 回归；T32 图级五态/审计/30 天提醒；T33 platform.db v4 训练台账/查询；T10 非 YOLO 9 格式上传 DB 导入；T21 训练导出格式选择器（14 格式/RF-DETR ONNX；非 ONNX 不注册自动标注）；T29 收尾（移除主应用 Save As/Change Output Dir 动作/快捷键/设置；CLI/get_started/用户手册更新；`--output` 仅 convert）；T20 训练配置页四区统一（纯整理）；T27 孔洞导入与并集补齐；T23 训练多会话隔离（训练侧；当时 T12 多窗口数据集待办，后续已落地）；fork.127 T32 审核 UI 优化（审核列/颜色、左下角四单选、重新打开→退回标注）；fork.128 审核 UI 修正（四选一直接状态选择，含未标注；菜单/单选直接设目标状态、同状态 no-op、路径归一化）；fork.129 T5 项目文件 `.xalp` 与双击打开；fork.130 T26 Delete/Ctrl+D 焦点规则（文件表 Delete→回收站、Ctrl+D 仅画布、快捷键同步、文本/表格原生）；fork.131 T28 图片分析 MVP（Qt-free 服务/CLI/JSON/CSV：亮度/曝光/对比度/动态范围/直方图/Laplacian/Tenengrad，无 GUI/DB）；fork.132 T25 导出壳化收尾（MASK/PPOCR/VLM 走共享壳、VLM file_mode、无目录删除、Qt-free 导出 controller/source）与 T6 归属核对关闭（`editor`/`modified_at`、JSON `author`→DB `editor`、导入/画布/批量盖章）。**T29 核心范围与收尾、T32（含 fork.127/fork.128）、T33、T10、T21、T20、T27、T23、T5、T26、T28（MVP）、T25、T6、T1、T4 完成；T12 方案 B（fork.134，不同数据集多窗口 + 同数据集互斥）与 2A（fork.137，单写者+只读副窗口+接管编辑+刷新）完成；T16 真实环境验证（CPU，部分完成，fork.135）完成，GPU/DB 源/完整 manager 链路待复验；T12 2B（双写/图片级乐观并发/写冲突）待实施；fork.136 完成排期状态清理（T3 收口、T16/T19/T22/T12 状态口径统一，纯文档）；fork.137 完成 T12 2A**；旧 `.ts` 未使用串保留、英文手册冻结、点云/PPOCR/视频分类独立 sidecar 不纳入；`数据库设计-讨论稿.md` 已定稿 v1.0 并合并入设计书 §5.4–§5.7；`schema.sql` 与代码 schema v5 一致，`demo.db`/`queries.sql`/`report.txt`/ER 仍为 v0.13 历史快照。

## 14. 支撑设施与外围补充

- **设置与设备：**`SettingsController` 负责校验/延迟保存，`SettingsRuntimeApplier` 将键映射到 QAction、Canvas 和 Shape。[DeviceManager](../../anylabeling/core/device_manager.py) 是单例，按“环境变量 → 用户 YAML → 自动检测”选择设备，并缓存 ONNX provider；fork.112 起实现位于 `core`，`views/common/device_manager.py` 仅兼容再导出。
- **更新与资源：**[protocol.py](../../anylabeling/services/updates/protocol.py) 强制 HTTPS，验证 Ed25519 清单、版本、平台、SHA-256 和大小；自动安装只在符合要求的冻结安装环境启用。[installer.py](../../anylabeling/services/updates/installer.py) 是独立更新 helper。
- **外围脚本：**[build_executable.sh](../../scripts/build_executable.sh) 调用 PyInstaller 和各平台打包；[package_windows.ps1](../../scripts/package_windows.ps1) 调用 Inno Setup；[package_updates.py](../../scripts/package_updates.py) 准备并签名更新清单；[generate_update_key.py](../../scripts/generate_update_key.py) 生成 Ed25519 私钥；[generate_languages.py](../../scripts/generate_languages.py) 重新提取翻译；[compile_languages.py](../../scripts/compile_languages.py) 编译现有翻译和资源（`--no-resources` 只编 `.qm`）；[build_and_publish_pypi.sh](../../scripts/build_and_publish_pypi.sh) 构建并上传 PyPI；[generate_release_notes.py](../../scripts/generate_release_notes.py) 依赖 Git 标签；[format_code.sh](../../scripts/format_code.sh) 执行 `black .`。fork.89 起构建脚本把 `TEMP/TMP` 指到 `build/tmp`（Git Bash 用 `cygpath -w` 转 Windows 路径），防止 onefile 更新助手在构建冒烟阶段因用户临时目录不可写而中止。
- **翻译生效链路（fork.36 起）：**源码/磁盘运行优先从 `anylabeling/resources/translations/<lang>.qm` 加载（[app.py](../../anylabeling/app.py)），打包版本再回退到 Qt 资源 `:/languages/translations/<lang>.qm`。日常改翻译只需 `python scripts/compile_languages.py --no-resources`（只编 `.qm`）；**发布打包前必须运行不带 `--no-resources` 的同一脚本**，把 `.qm` 重新嵌入 `resources.py`。`resources.py` 是 RCC 生成的约 4.94 MB/117,668 行资源包，不手改；fork.4 曾因漏重编出现登录界面漏译。
- **pytest 临时目录：**[tests/conftest.py](../../tests/conftest.py) 按 PID 和 UUID 为每个测试进程建立 `temporary/runs` 下的独立目录，区分 pytest fixture 与 `tempfile`/子进程临时文件；[pyproject.toml](../../pyproject.toml) 将可复用缓存固定到 `temporary/cache/pytest`。显式 `--basetemp` 优先，但 pytest 会删除已有的显式路径，不得传共享目录。

## 15. 术语表

| 术语 | 含义 | 出现位置 |
|---|---|---|
| XLABEL | 项目原生 JSON 标注结构 | [core/schema.py](../../anylabeling/core/schema.py)（旧 [views/labeling/schema.py](../../anylabeling/views/labeling/schema.py) 为 shim） |
| `other_data` | 未纳入基础字段的扩展数据 | [shape.py:103](../../anylabeling/views/labeling/shape.py#L103)、[label_file.py:147-153](../../anylabeling/views/labeling/label_file.py#L147-L153) |
| GID | `group_id` 对应的图形组号 | [label_widget.py](../../anylabeling/views/labeling/label_widget.py) |
| `AutoLabelingMode` | OBJECT/ADD/REMOVE 等交互标记，保存时过滤 | [types.py:42-72](../../anylabeling/services/auto_labeling/types.py#L42-L72) |
| `checked` | 旧 XLABEL JSON 的图片级审核字段；DB schema 不建列、搜索语法已移除 `checked::`；文件表/审核动作/快捷键/画布审核 UI/写入/导出 skip 已移除（fork.118/119），旧 JSON 导入忽略；`LabelFile.save` 已删（fork.119），`load` 仍忽略 checked；图级审核由 T32 `image_file.state`（目标 `asset.state`）+ `image_state_audit` 承担（fork.120），对象级 `review_status` 保留 | [label_file.py:136-139](../../anylabeling/views/labeling/label_file.py#L136-L139)（`load` 注释明确不拷贝 `checked`） |
| Sidecar | 与视频同名的独立分类/时间段 JSON | [sidecar.py](../../anylabeling/views/labeling/video_classifier/sidecar.py) |
| AMG | 代码中无提示全图分割模式，使用 `auto_grid` 标记 | [auto_labeling.py:1204-1229](../../anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.py#L1204-L1229)（`on_segment_everything_clicked` 中 L1228 写 `auto_grid`） |
| SAHI | 项目内切片推理适配工具包名称；全称未在代码中定义 | `services/auto_labeling/utils/sahi` |
| VQA | 项目中的自定义问答标注工作区，数据键为 `vqaData` | [vqa_dialog.py:624-647](../../anylabeling/views/labeling/widgets/vqa_dialog.py#L624-L647)（`save_current_image_data` 写 `vqaData`）、[vqa_dialog.py:435-459](../../anylabeling/views/labeling/widgets/vqa_dialog.py#L435-L459)（`_flush_current_vqa_to_database` 写库） |
| PPOCR | 项目中的 PaddleOCR 文档解析工作区，含自建服务和官方 API 两类路径 | [pipeline.py](../../anylabeling/views/labeling/ppocr/pipeline.py) |
| `author` | XLABEL JSON 顶层归属字段，记录最后一次内容修改的操作员名；缺省与 `"none"` 都表示未记录 | [attribution.py](../../anylabeling/services/identity/attribution.py) |
| `modified_at` | 与 `author` 配套的本机 ISO 8601 时间戳（含 UTC 偏移），不是可信时间源 | 同上 |
| 浏览模式 / 标注模式 | 未登录/已登录两种会话状态；前者画布只读（可缩放平移选中、不可改），后者可编辑标注 | [operator_bar.py](../../anylabeling/views/labeling/widgets/operator_bar.py)、[canvas.py](../../anylabeling/views/labeling/widgets/canvas.py) |

## 16. 覆盖声明

### 实际覆盖

- 入口与配置、标注及持久化、自动标注、训练/导出、点云、PPOCR、VQA、聊天、图像/视频分类、设置、更新、打包脚本；
- fork.1/fork.2 的文件表格化、右侧 tab、工具栏停靠、搜索语法、统计反筛、类别措辞及模型目录；
- fork.4 的本地操作员账号、会话与门禁、XLABEL `author`/`modified_at` 归属、批量自动标注盖章、四个语言的界面翻译；
- fork.7 的无边框窗口模块（标题栏/菜单嵌入/窗口按钮/全屏/命中测试/主题）与主窗口接入、菜单显隐与全屏、`frameless` 启动配置与原生回退；
- fork.100 的当前数据集图片导入：`services/dataset/image_import.py`（源数据集活跃行、命名空间复制、根内只登记、SHA-256 重复分组、同名冲突改名、`import_session('image-files')`、备份与错误清理）、`FileSession` 导入对话框/确认/进度/刷新、文件列表与“+”菜单入口拆分；`tests/test_dataset_db/test_image_import.py` 6 例与 `test_file_table.py::test_image_import_menu_and_copy_flow`；
- fork.104 的 ONNX 直载、自动标注安全与模型评估：`onnx_import.py` 元数据/输入输出探测与四类任务推断、缺 `names` 占位、生成 YAML；`OnnxImportDialog` 确认；`AutoLabelingHandoff`/`batch.py` 默认保留、替换二次确认与 `source=auto`/`source_model`；`Shape` 来源虚线样式；`services/evaluation` 的指标/后台线程/存储与右侧“评估”页签、非模态对比窗口、只读画布叠加和文件表“推理”列；schema v4 的 `evaluation_run`/`evaluation_image`/`evaluation_prediction`。新增 `tests/test_evaluation/`（指标、存储、ONNX 导入、自动标注安全、MainWindow 离屏评估集成）；定向执行见下。
- fork.103 的文件夹导入批量标签：`FileSession._import_images_into_dataset(offer_batch_tags=...)` 只在文件夹导入传 `True`，成功后按 `report.imported_rel_paths` 调用 `FileListController.set_tags_paths(paths, heading=...)`；`BatchTagsDialog` 支持自定义标题；目标按路径而非可见行；新增 `test_folder_import_offers_batch_tags_for_only_new_images`。
- fork.102 的数据集中心远程防卡死与日志修正：`DatasetCenterWindow` 新增 `REMOTE_TIMEOUT`、`_timed_out_uuids`、`_read_overview()`、`_load_remote_overview()`，修复 `_fill_table()` 自动选中排序第一的不可达 UNC 条目后主线程同步读取概览导致 AppHangB1；选中/打开/合并前拦截超时条目；`ColoredFormatter` 使用 `record.getMessage()`；新增 `tests/test_widgets/test_dataset_center.py` 2 例与 `tests/test_labeling/test_logger.py`。
- fork.101 的空数据集与入口整理：`services/dataset/creation.py`（显式空目录/打开无图目录两种创建语义、失败清理）、文件菜单/右键/“+”/chip/数据集中心五处“新建空数据集”、无图片目录打开即建空数据集、右键菜单按语义分组与省略号清理、合并保留源图片 `editor`/`modified_at`；新增 `tests/test_dataset_db/test_creation.py` 4 例、合并源归属用例、文件表空目录/新建空数据集用例与 chip/center 用例；
- fork.17 的工具栏滚动窗格（`ToolsDock` + `ToolBarScrollArea`）、停靠方向与滚动条策略、分隔符移除与几何刷新；
- fork.18 的浏览模式（画布只读、模式工具可点并引导登录、状态浮层）、主题禁用态与图标禁用变体、画布右键菜单精简；
- fork.19 的自动标注占位对象清理与取行兜底、工具栏“设置/快捷键”按钮显隐；
- fork.20 的 SAM 编码器 CPU 串行锁（`encoder_lock.py` + 5 个适配器接入）与对应的内存实测、并发回归用例；
- fork.21 的无边框多屏修复（`WM_NCHITTEST` 改 `ScreenToClient` 物理坐标、移除 `WM_GETMINMAXINFO` 覆写）与真实双屏验证；
- fork.22 的文件表多选（`ExtendedSelection` + 控件级 `Ctrl+A` 拦截 + 手势判据）、批量划分/移除/复制、`标签` 列，以及图片标签并入“图像属性”页（页内标签编辑器 + 标志列表、`ALWAYS_VISIBLE_TABS`、`show_image_tags_editor()`）；
- fork.23 的标签管理器并入“类别”页（`LabelManagerPanel`、可编辑类别列、`From/To/Go` 提交边界、未登录只读门禁、侧栏最小宽度修正），原 `LabelModifyDialog` 删除；
- T3/P0–P3a 的数据集 SQLite 存储层与接入（`services/dataset/` + `FileSession`/`AnnotationEditor`/`FileListController`/`LabelingWidget`/`RightSidebarTabs`/`LabelManagerPanel`/`TrashDialog`）：T3 初始 8 表 86 列 3 视图，fork.104 后为 11 表 121 列 3 视图（评估三表）、连接/事务/在线备份、XLABEL↔DB 编解码、Repository、XLABEL 目录导入器、打开含库目录、文件表、单图读取/保存、划分写库、搜索、统计、类别读取/按范围改名/删除、导入项目、回收站删除/恢复/清空；fork.66 新增 `yolo_dataset.py`（YOLO 数据集目录导入）；P3b 目录级 COCO/VOC/LabelMe/LabelImg 导入建库与同步文件数据仍未接入（非 YOLO “上传”写库已于 fork.122 T10 全部接入）；项目文件由 T5/fork.129 以 `.xalp` 清单实现（不存 DB）；训练（fork.69 经物化，Ultralytics DB 源）与导出已接入（fork.119 起全部 GUI 导出 DB-only）；
- fork.31 的界面收敛与“类别”页：标题栏删除图片标签按钮、全屏改为共用 `fullscreen_action` 的单按钮并从右键菜单移除、文件表五列（删除 `标签` 列与 `set_row_tags()`）、“类别”页实时刷新（120ms 合并 + 祖先链可见性判断 + 保留 `From`/`To`）、`category.sort_index` 顺序（`set_category_order()` + 上移/下移按钮、无对象类别过滤）；
- fork.32 的批量标签与统计合计：文件表右键 `Set Tags…`（追加/替换、登录门禁、当前图片内存同步、`apply_image_tags()` 的 DB/JSON 两路写入与归属盖章、未变化跳过）、`RightSidebarTabs._on_right_tab_changed()` 祖先链修复（启动停在其他页→导入→切到类别页会重建）、统计合计行/合计列/右下角单元格可点击过滤（`StatisticsFilter(all_images=True)` 清空搜索）；
- fork.33 的对象列与对象编辑：文件表对象列去掉审核状态圆点（删除 `status_icons`/`create_file_status_icon()`/`FILE_*_COLOR`，`apply_row_state()` 只更新数量）、`LabelDialog` 窗口标题 `Object Edit` 与 `label_clicked()`（单类别列表单击即填入）；`checked` 的 JSON/快捷键/菜单契约保留；
- fork.34 的标签库与配置告警：默认配置声明 `file_list.column_widths` 并由 `_FREEFORM_CONFIG_KEYS` 整体合并；“图像属性”页的“标志”区换成 `TagLibraryWidget`（只列当前文件列表已用、当前图片未添加的 tags，搜索/收起，点击即 `_save_file()` 并盖归属）、`TagCatalog` JSON 缓存、`DatasetRepository.tag_counts(rel_paths)` DB 计数；`flag_widget` 保留但隐藏；
- fork.35 的 tags 搜索与登录提示：`file_search` 新增 `tags::`（JSON `_matches_tags()` + DB `image_summaries(tags=...)` 快路径）；标签库在浏览模式保持可点击、由 `_ensure_operator()` 弹登录；右键/`Ctrl+单击` 发 `tag_search_requested` → `_search_tag_from_library()` 写 `tags::`；
- fork.36 的标签库词表与资源流程：标签库来源改为文件夹/数据集（JSON `_tag_library_all_paths`、DB `tag_counts()`），搜索过滤不再缩水；单击只选、双击/Enter 添加；chip 宽度按最长标签自适应；`app.py` 优先加载文件系统 `.qm`，`compile_languages.py --no-resources` 让 `resources.py` 只在发布前生成；
- fork.85 的类别生命周期状态（schema v3）：`services/dataset/category_status.py`（三态常量/归一化）、`category.status` + `updated_by`（迁移把 `in_class_list=0` 映射为 `disabled` 并删除旧列）、`DatasetRepository` 状态/删除/非启用统计与“计数只算活跃图片”、合并保留源状态、`LabelManagerPanel` 状态列与批量操作、`LabelStatusDelegate`/`AnnotatableProxyModel`、`LabelDialog` 非启用项禁用与手打校验（编辑已有对象保留原类别）、导出预检与训练数据页的非阻断提示；
- **T8（fork.19 内不升版）的 `label_widget.py` 拆分（两阶段）**：第一阶段 `actions/`（动作表 + 菜单 + 工具栏策略）、`file_list/`（表格 + 控制器）、`operator/gate.py`、`auto_labeling_handoff.py`、`widgets/workspace.py`、`widgets/splitters.py`、`utils/label_text.py`、`constants.py`；第二阶段 `annotation_editor.py`、`file_session.py`、`object_editor.py`、`canvas_navigation.py`、`widgets/attributes_panel.py`、`status.py`、`appearance.py`、`label_filters.py`、`shape_commands.py`、`draw_modes.py`、`special_workspaces.py`、`label_loop.py`、`relations.py`、`right_sidebar.py`；`label_widget.py` 9507 → 1805 行（fork.31 后），`__init__` 2816 → 239 行；
- 模块和核心类关系、跨线程/进程/网络边界、引用统计、维护路径、已知问题和风险；
- fork.63 的训练视图层（当时位于 `services/auto_training/ultralytics/` 的 `dataset_view.py`/`training_view.py`，P1a 起已迁至 `services/training/dataset/` 的 `readers/yolo.py`、`contract.py` 与 `view.py`：`DatasetSnapshot`/`inspect_dataset()`/`dataset_entries()`、`ClassMappingPlan`/`build_training_view()`/`class_map.yaml` 记录）与配套用例 `tests/test_auto_training/test_dataset_view.py`、`test_training_view.py`；
- 核心类表当前 **51 个数据行**（合并单元格内 **66** 个类名条目；**2026-12-29 fork.137 复核补入遗漏的 `WindowManager` 行**；fork.122 至 fork.137 时曾为 50 行/65 条目；新增 `TrainingWindow`/`DatasetPanel`/`EvaluationPanel`/`ExternalPredictionImportDialog`/`ExternalPredictionController`/`ExternalRunPlan`/`ImportDestinationDialog`/`InboxTransferDialog`/`InboxLedgerDialog`/`TransferPlan`/`EvaluationStore`/`EvaluationWorker`/`DatasetCenterWindow`/`RegistryStore`/`TriageReminderDialog`/`TrainingLineageDialog`/`FormatImportResult`；fork.118 新增 `VQABatchResult`/`ChatBatchResult`/`ChatImportResult`、fork.120 新增 `TriageError`/`TriageTransitionError`、fork.121 新增 `LineageError`、fork.122 新增 `_TargetImage`/`_ImageIndex` 未入门禁类表）：原 28 类（18 类进入总览图，fork.4 的 2 个身份类与 fork.7 的 2 个窗口类见 §5.6/§5.7，T8 的主要拆分类见 §5.11/§8）；T3 的 `DatasetDatabase`/`DatasetRepository`/`ImageAnnotation`/`DatabaseLabelFile`/`TrashDialog` 见 §5.12/§8（P1–P3a 已接读写/搜索/统计/类别/导入/回收站，不计入原 28 类的引用排名）；
- 最终统计排除生成文件，依赖循环及扇入/扇出已按同一范围复核。
- **2026-12-27 静态一致性复核（不升版、不改代码）**：以 HEAD `66d9773` 重算 590 个非生成文件/AST/依赖/SCC/规模，核对 466 个本地 Markdown 链接与 45 个 `#L` 锚点；修复 4 个越界锚点（Canvas 拆分后旧行号）、多处 fork.112 未同步的数字/调用链/依赖边与 T14 过期条目。结果：0 断链、0 越界；`services/` 329 个文件 0 Qt/0 views；SCC 5 个/12 文件；`tests` 223 个 `.py`；i18n 四语言各 3351 条、ja/ko 842 条 unfinished。**本轮验证**：重跑 `tests/test_architecture` **6 passed**（2.69s）、`python anylabeling/app.py version` → `4.3.2+fork.112`、`git diff --check` 通过；**未重跑其余 pytest/真实桌面/模型/打包**。

- **T35 评估准备下沉 Qt-free（2026-12-29，不升版）覆盖**：新增 `services/evaluation/preparation.py`（读已保存 GT、组 tasks/params、共享 `snapshot_hash`、无匹配任务异常与 `create_run`）与 `EvaluationPanel.run_evaluation` 调用接线；新增 `tests/test_evaluation/test_preparation.py`（10 个测试函数、参数化后 14 用例：Qt-free 源码+子进程无 PyQt/views 断言、任务/snapshot/`create_run` 字段与标注表不改写、iou 优先级与未映射路径过滤、单图读库失败跳过记 `load_errors`、无任务不建行、建 run 异常原样传播；面板正常准备并交 `_controller.start`、无任务/建 run 失败状态文案、只读守卫）。
- **T35 验证（2026-12-29 实测）**：conda python（`x-anylabeling-cpu`）在 `PYTHONPATH=temporary/aclshim`、`OPENBLAS_NUM_THREADS=1`、`QT_QPA_PLATFORM=offscreen` 下按 pyproject 默认 `addopts` 分进程串行执行：`tests/test_evaluation` 全包 **120 passed in 33.71s**（既有 106 + 新增 14）；`tests/test_architecture + tests/test_i18n + tests/test_dataset_db/test_schema.py + tests/test_app_info.py` **31 passed in 8.10s**（`test_backend_is_qt_free` 6/6 过、`.ts/.qm` 一致与四语言字符串注册全过，证明 i18n/schema 未变）；`graph3.py` 实测 `services` 346 文件 0 PyQt/0 views、SCC 仍 6/16/最大 4。排障过程如实记录：最初给 4 个面板测试各建 1 个离屏 `MainWindow`，与包内既有 22 个窗口测试同进程合跑时触发既有跨测试 `_svg_renderer` `@lru_cache` 残留已销毁 `QSvgRenderer` 的 `RuntimeError`（报告 §16 fork.105 记录已提及该既有缓存污染现象）并引发原生 Qt `Aborted`（faulthandler 栈显示崩在 `MainWindow.__init__`/`pytest_unconfigure` GC，非 T35 断言）；把本测试模块改为共用 1 个模块级离屏 `MainWindow` 并在自建窗口前做 `_svg_renderer.cache_clear()` 测试隔离（不改产品代码）后，全包 120 用例完整跑通无原生崩溃。未执行：全仓 pytest、真实桌面点击评估、真实大模型大库性能压测、`black`/`flake8`。

- **T38 循环依赖与提醒回归覆盖（2026-12-30）**：新增 `tests/test_architecture/test_import_cycles.py`（3 项：AST 全量扫描 `triage.py` 0 处 `repository` import、`repository`/`triage` 分属不同 SCC、`graph3` 口径 SCC 数量≤6/最大≤3/总文件≤15 棘轮）；既有 `test_triage.py`/`test_triage_reminder.py`/`test_inbox.py` 等覆盖只读收件箱提醒、缺失收件箱不物化、损坏/旧 v4 库 `error` 行为不变。
- **T38 验证（2026-12-30 实测，conda `x-anylabeling-cpu` + `PYTHONPATH=temporary/aclshim` + `OPENBLAS_NUM_THREADS=1` + `QT_QPA_PLATFORM=offscreen`，默认 `addopts` 分进程串行）**：① `test_architecture + test_dataset_db` **273 passed in 27.35s**（架构 9 + dataset_db 264，含 3 项新环测试）；② `test_labeling/test_triage_actions.py + test_labeling/test_triage_reminder_dialog.py + test_widgets/test_canvas_adjustment.py` **33 passed, 2 subtests passed in 73.00s**；③ `test_i18n + test_app_info.py` **20 passed in 7.06s**（版本 `4.3.2+fork.137` 未变、i18n 未变）；④ `test_architecture` 加图缓存复跑 **9 passed in 6.01s**；⑤ `graph3.py` 原脚本实测 SCC `sizes=[3,3,3,2,2,2]`、15 文件、最大 3，`services` 346 文件 0 PyQt/0 views。过程记录：首轮新测试脚本内误在循环里写 `del path_to_mod` 造成自身 2 项 `UnboundLocalError`（同轮产品 271 项通过），修正后复跑全部通过；非 T38 产品断言失败。未跑全仓 pytest、真实桌面弹窗、`black`/`flake8`。

- **T34 / fork.138 `LabelingWidget` 改继承 `QWidget` 验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts 或显式 `-o addopts=` 均如实注明；`aclshim`+`OPENBLAS_NUM_THREADS=1`+offscreen）**：① 新测试 `test_labeling_widget_qwidget_base.py` **5 passed**（pytest 默认 addopts）；② 定向分组：`test_labeling_widget_qwidget_base + test_delete_shortcuts + test_widgets/test_mainwindow_state` **18 passed**；`test_operator_gate + test_annotation_undo` **19 passed**；`test_label_widget_brush_mode` **11 passed**；`test_training_sessions` **30 passed**；`test_multi_window + test_xalp_project` **14 passed**；`test_architecture + test_i18n + test_app_info + test_schema` **34 passed**（后端 Qt-free、SCC 棘轮含新基类 `LabelingWidget` 不入环、i18n 未变、版本守卫全过）；③ 全量 `tests/test_labeling`（58 个文件按 `i%4` 分 4 块限时跑）合计 **571 passed / 4 failed / 54 subtests passed**（四块分别 121/3、220/0、95/0、135/1 失败）——4 个失败为既有基线 `test_upload_shape_attributes`（1 用例 + 2 子测试计 3，单独复跑同为 3 failed/4 passed）与 `test_optional_qtmultimedia`（单独复跑同为 1 failed/1 passed，子进程模拟 import 异常断言），与 fork.137 CHANGELOG 记录基线一致、较基线仅 +5 新增全过用例。**未执行/无关项说明**：`test_auto_labeling/test_layout.py` 的 `test_amg_requires_confirmation_once_per_session` 在 `HEAD`（`4992521`）基线 worktree 复现同 `AssertionError: False is not true`（1 failed/5 passed），另一项 `initial_show` 在基线亦超时挂起，且收集后 `sys.modules` 确认不加载 `label_widget`，与本批无关；未做真实桌面鼠标键盘/窗口对话框目视、全仓 pytest、`black`/`flake8`（环境未安装）。新测试首两轮曾因漏写 `import resources`（SVG 图标未注册导致 `get_icon` 返回 None）和用裸 `QWidget`/`None` 父对象违反 `lw.parent.parent.menuBar()` 既有装配契约而在夹具 setup 报错，补齐后全绿，非被测基类逻辑错误。

- **fork.139 绘制管线漏导入修复验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）**：`tests/test_canvas/test_paint_missing_imports.py` 修复前 **3 failed**（依次精确报 `NameError: name 'copy' is not defined`（:195）、`NameError`（:206）、`NameError: name 'Qt' is not defined`（`canvas_brush.py:998`）），补两行 import 后 **3 passed**；全量 `tests/test_canvas` **349 passed / 1 failed / 92 subtests passed**——唯一失败 `test_groups.py::test_shape_label_keeps_fixed_screen_size_while_zooming`（像素宽 `181 != 141`）在排除新测试后（346 passed/1 failed）与 `HEAD`（`3bac4d3`）干净临时 worktree 单独运行（同 `181 != 141`，1 failed/20 passed）完全一致，且报告 §17 早已记录该既有基线失败，与本批无关。未做真实桌面鼠标手绘交互目视（offscreen 已走真实 `paint_canvas` painter 绘制链）。

- **T36 数据集维护用例服务化验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）**：① 新增 `tests/test_dataset_db/test_maintenance.py` **23 passed**（2.37s，覆盖正常 move/restore/purge/数据集删除与真实 `RegistryStore` `dataset_registry_event` 审计、DB 写失败与 `restore_image` 失败回滚文件位置且保留原字节、mkdir `PermissionError` 仅当前项失败不中断批次、purge `purge_image` 返回 False 时暂存目录移回、备份失败零写入、`backup=True` 备份库可用独立连接打开且含原行、四种守卫 `read_only`/`login_required`/`reauth_required`/`dataset_open` 与回收站匿名守卫直调服务均被拒绝且 FS/DB 零改动、移出/移动 legacy `.json` 双向回滚）；② 视图层：`test_trash_dialog.py` **6 passed**（3 旧预览 + 3 新未登录/只读/登录后 restore+purge），新增 `test_trash_view_adapter.py` **2 passed**（二元组与 4 类精确英文错误串、上方失败项不计 `removed_before` 的光标端到端断言）；③ 既有定向（含 `test_dataset_center`/`test_file_table`/`test_delete_shortcuts`/`test_json_mode_exit`/`test_multi_window`/`test_tools_db`/`test_operator_gate`/`test_i18n`/`test_architecture`）**162 passed**；④ `test_maintenance.py` 暂存后整组跑 `test_dataset_db + test_architecture + test_app_info.py + test_trash_dialog + test_trash_view_adapter` **306 passed**（T38 SCC 棘轮与 0 Qt/0 views 守卫在纳入新 `maintenance.py` 后全过）。**未验证**：`DatasetCenterWindow` 三按钮 modal 删除框真实桌面点击、全仓 pytest、`black`/`flake8`；保留未改的“移出数据集进回收站无法恢复”历史语义问题已记录在 CHANGELOG fork.139 §2.3。

- **T37 `host` Protocol + 固定 `FileSession` 实例验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）**：① `test_labeling_widget_qwidget_base.py` **7 passed**（T34 5 项 + T37 新增 2 项，含私有 Protocol 只减不增棘轮与真实宿主 `dir()` 成员核对）；② `test_file_table.py + test_labeling_widget_qwidget_base.py` **71 passed**（含改走 `widget.file_session` + `widget.import_images_dialog()` 薄委托且保留 `_import_runner is None` 断言的调整用例）；③ 14 个覆盖 11 处类级 monkeypatch、自建 `FileSession`、签名守卫、`import_job`/`import_job_runner`、`operator_gate` 及假宿主 closeEvent 的文件组修回退前 196 passed/4 subtests + `test_pointcloud` 2 项因未绑定 `may_continue` 假宿主缺 `file_session` 报错，补回退后 `test_pointcloud/test_integration.py + test_training_sessions.py` **40 passed / 4 subtests passed**；④ `test_architecture + test_i18n + test_app_info + test_multi_window` **39 passed**（`host_protocols.py` 已 `git add` 纳入 SCC 图后棘轮全过）；⑤ 全量 `tests/test_labeling`（59 个 `test_*.py` 按 `i%4` 分 4 块**串行**逐块跑）合计 **575 passed / 4 failed / 54 subtests passed**——4 个失败仍为既有基线文件 `test_upload_shape_attributes.py`（3 计）与 `test_optional_qtmultimedia.py`（1 计），0 新增回归（首次尝试 4 块并发因本机提交内存/页面文件耗尽触发 `MemoryError`/protobuf `out of memory` 基础设施报错，改串行后正常跑完）。**未执行**：mypy/pyright（环境未安装）、全仓 pytest、真实桌面交互、`black`/`flake8`。

- **fork.140 评估模型列表按数据集持久化验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）**：① 新增 `tests/test_evaluation/test_model_library.py` **10 passed**（纯 Qt-free：隔离/恢复/去重/字段保留/`ensure_project_file` 修复保留/坏 JSON 容错恢复/全局缓存清空后 YAML 回退且数字类名保字符串/缺失与坏 YAML 跳过/Qt-free AST）；② `tests/test_evaluation` 全目录 + `test_architecture` + `test_app_info.py` 合计 **144 passed**（含新增 3 项面板隔离重开恢复/只读不写 `.xalp`/无数据集导入不绑定后续数据集测试，以及更新后的自动标注 `evaluate_button` 加入与移除刷新测试）；③ `git add` 新文件后守卫组合（`test_architecture`（含 SCC 棘轮、后端 Qt-free）、`test_i18n`、`test_app_info.py`、`test_project_file.py`、`test_schema.py`、`test_multi_window.py`、`test_xalp_project.py`）**59 passed**（schema 仍 v5、i18n 0 新串、只读多窗口不变）。**未验证**：真实桌面走完 `OnnxImportDialog` 弹窗的鼠标目视导入、全仓 pytest、`black`/`flake8`（环境未安装）；过程曾有一次旧夹具未更新+失败断言组合下触发原生 `0xE06D7363` 退出，修好后上述完整组合均干净退出全绿。

- **fork.141 评估模型列表迁库表（schema v6）验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）**：① `tests/test_dataset_db` + `tests/test_architecture` **297 passed**（13 表/143 列/3 视图/21 显式索引与 `schema.sql` DDL 同步通过，v5→v6 迁移后列定义与新建库一致、原数据保留，只读打开 v5 不迁移，旧夹具清理修复后整组 0 失败；SCC 棘轮与后端 Qt-free 全过）；② `tests/test_evaluation` 全目录 + `test_check_status.py` + `test_checked_removed.py` + `test_i18n` + `test_app_info.py` **163 passed**（新版 `test_model_library.py` 12 项真实 SQLite 测试：CRUD/关库重开恢复/跨库隔离/int 键 classes 保真与删 YAML 后快照恢复/FP32-FP16 precision 变体共存/只读连接拒写/未迁移 v5 只读容错/**双连接 data_version 写者提交后变化**/`.xalp` 一次性迁移后不复活；面板测试含删外部 YAML 后新面板从库快照恢复、只读不写库、`.xalp` 自动入库仅一次）；③ DB 迁移/合并/收件箱/血缘/多窗口/`.xalp` 大组 **138 passed**；④ `test_json_mode_exit`/`triage_reminder_dialog`/`triage_actions`/`test_app_info` **39 passed**。**未验证**：真实桌面双窗口 1s 轮询目视同步、全仓 pytest、真实 TensorRT/FP16 对比推理（T40 后续）、`black`/`flake8`。

- **fork.142 “当前图片”推理结果保留修复验证（2026-12-30 实测，conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）**：新增 Store 合并查询单测与端到端面板测试 `test_current_image_scope_runs_keep_previous_images_results`（真实 worker 对暗图 A 出 1 框、亮图 B 出 2 框，`current` 范围依次跑 A、B 后 A 推理列仍 `"1"`、B `"2"`、未评 C `"—"`，合并指标 `images="2"`/`counts="3 / 0 / 0 / 0"`，切回 A 画布叠加 1 框、切 B 2 框、切 C 0 框，新建面板实例从库恢复合并视图仍成立）均通过；全量 `tests/test_evaluation` + `test_architecture` + `test_app_info.py` + `test_i18n` + `test_multi_window.py` 共 **176 passed**（外部 CSV 按单轮范围显示的原断言原样通过）。未做真实桌面鼠标目视、未改评估对比窗口取数、未跑全仓 pytest 与 `black/flake8`。

- **fork.143 “属性与标签”页与单选图片属性（schema v7）验证（2026-12-30 实测，conda `x-anylabeling-cpu`，offscreen）：**① `tests/test_dataset_db` 全目录（含新增 `test_tag_groups.py` 9 项、更新后的 `test_schema.py` 14 表/150 列/3 视图与 `schema.sql` DDL 同步、v5→v7 与 v6→v7 幂等迁移、v6 只读打开不建表且服务返回空组）**297 passed**；② 后端与互斥/架构组（`test_schema`/`test_tag_groups`/`test_batch_tags`/`tests/test_architecture`）**37 passed**，`git add` 后 SCC 棘轮与 Qt-free 守卫 **9 passed**；③ 面板与文件表/门禁/多窗口/标签库回归：`test_tag_groups_panel.py` + `test_file_table.py` + `test_labeling_widget_qwidget_base.py`（含 T37 私有 Protocol 白名单只减不增棘轮）+ `test_check_status.py` + `test_checked_removed.py` **86 passed**；另一批 `test_tag_groups_panel` + `test_batch_tags` + `test_operator_gate` + `test_multi_window` + `test_tag_library_widget` **50 passed / 1 failed**（唯一失败为测试漏写回车触发 `file_search_changed()`，补调用后已通过）；④ i18n：`tests/test_i18n` **18 passed**（zh_CN 3717 条全翻译完成、0 unfinished），`python scripts/generate_languages.py --no-resources` 二次运行前后 4 个 `.ts` SHA-256 完全一致（幂等通过）；⑤ 标注回归：`test_file_table.py` + `test_tag_groups_panel.py` **71 passed**，其余 `tests/test_labeling`（排除既有基线失败文件 7 项 deselected）**506 passed / 7 deselected / 43 subtests passed**，0 新增回归。未执行：真实桌面鼠标手动点击/下拉手输目视、全仓 pytest、`black`/`flake8`（环境未安装）。

### 未覆盖及原因

- 未运行完整应用交互、模型推理、训练、导出、更新或打包；T8 只做了离屏 `MainWindow` 冒烟 + 结构快照比对 + 定向 pytest，**不提供真实桌面交互、性能或全量通过率结论**；T3/P0 只做了 Qt-free 存储层单测，T3/P1 做了离屏 `MainWindow` 打开/保存冒烟，**不提供真实桌面交互、DB 大目录性能或全量回归结论**；
- **pytest 环境仍受限**：本机沙箱下 pytest 临时目录需 `sitecustomize` 放宽 mode 才能运行，且部分测试文件在退出阶段崩溃（基线与重构后一致）。因此本批按测试包分批执行，并以独立 `git worktree`（HEAD `104ada3`）作为基线逐包对比。**第一阶段与第二阶段结束后分别跑过同一套对比，两轮结果完全相同**，下表为第二阶段结束后的结果（括号内为第一阶段结果，两者一致）：
- fork.22 的定向验证（2026-11-19）：`tests/test_labeling/test_file_table.py` 26 passed（新增 7 个用例覆盖 Ctrl/Shift 单击、Shift+方向键、表格内 `Ctrl+A`、批量划分、批量移除、`标签` 列、属性页托管标签编辑器）；`test_file_table + test_image_tags + test_utils/test_file_meta` 60 passed；`tests/test_labeling tests/test_settings tests/test_config tests/test_identity tests/test_widgets tests/test_utils` 合计 **529 passed / 1 skipped / 7 failed / 186 subtests**。7 条失败与 `temporary/baseline-fork21/src`（HEAD 只读导出树）逐条一致：6 条为 §13.1 已记录的测试债，1 条为已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`。fork.22 曾引入 `test_image_switch::test_configured_image_jump_updates_navigation` 失败（手势判断误用 `QApplication.keyboardModifiers()`，被同进程残留键态污染），改为控件自身手势标志后该文件 4 passed。
- fork.22 的翻译验证：四语言 `.ts` 新增 10 条（`LabelingWidget` 9 + `SettingsDialog` 1），`scripts/compile_languages.py` 重编 `.qm`（2183 条、0 unfinished）并重建 `resources.py`；从 `:/languages/translations/<lang>.qm` 加载并抽查全部新字符串，四语言均返回预期译文。真实桌面 GUI 交互（Ctrl+单击、右键批量菜单、高 DPI）未执行。
- fork.23 的定向验证（2026-11-19）：`tests/test_labeling/test_label_manager.py` **12 passed**（行/范围、改名与删除的范围限制、重名与空名拒绝、未登录不可应用、锁定只读会话、显式解锁不写盘、删除后禁用编辑、选中类别作为默认类别、invalidate 重建）；`test_file_table` **27 passed**（新增“类别页托管面板 + Alt+L 切页 + 门禁联动”）；`test_file_table + test_label_manager + test_operator_gate + test_browse_mode` **55 passed**。全量 6 包 **539 passed / 1 skipped / 6 failed / 186 subtests**，失败集合与基线导出树一致（6 条既有测试债）。
- fork.23 的翻译验证：新增 `LabelManagerPanel` 上下文 22 条、删除废弃的 `LabelModifyDialog` 上下文，重编 `.qm`（2205 条、0 unfinished）并重建 `resources.py`；从资源路径加载并抽查 `Category`/`Go`/`Duplicate category: %s` 等，四语言均返回预期译文。离屏冒烟确认类别页承载面板、`Alt+L` 切页、未登录只读；真实桌面交互未执行。
- T3/P0–P3a 的验证（2026-11-21）：`tests/test_dataset_db` **19 passed**（P0：schema 与设计资产结构一致、T3 初始 8 表 86 列 3 视图（fork.104 起改为 11 表 121 列 3 视图）、建库/PRAGMA、XLABEL 目录导入与源文件只读、往返、uuid upsert/软删/恢复、NOCASE 唯一、回收站与恢复冲突、坏 JSON 报告；P1：DB 目录检测/文件行、DB 保存写穿 repository；P2：DB 搜索过滤、统计/类别计数、类别重命名+软删；fork.29：`image_summaries` 的 label/split/objectless SQL 过滤、`label::bolt,split::train` 快路径）。离屏 `MainWindow` 冒烟（`temporary/p3/smoke_p3.py`）：打开 1 图 DB，`_trash_current_image()` 后 DB 行不可见、图片在 `.trash/1/a.png`、来源 `a.json` 仍在；`TrashDialog` 显示 1 行，`_restore()` 后 DB 行恢复、图片回原路径、`.trash` 文件消失；结果 `p3 smoke ok`。fork.27 追加 `temporary/diag/smoke_auto_db.py`：只有图片+JSON 的目录首次打开自动生成 `xanylabeling.db`（约 0.09s，2 行，加载 `bolt`）；删除源 JSON 后二次打开仍从 DB 加载 2 行/`bolt`（约 0.03s）；结果 `auto db smoke ok`。fork.28 追加 `temporary/diag/smoke_close.py`：`rel_path='images/a.png'`、`file_name='a.png'`；根下预置 sidecar 被清理；`window.close()` 后 `-wal`/`-shm` 均不存在；结果 `close smoke ok`。fork.29 的 7553 图 DB 性能冒烟：`image_summaries` 0.07s、文件表 7553 行约 0.84s（缩略图懒加载，原约 7.8s）、统计刷新 0.16s、`label::` 搜索约 0.53s（原 1.16s）且筛选后 `filename=None` 不自动加载图片。fork.30：`checked::` 从搜索字段/求值器/帮助文案移除（旧输入回退为文件名文本），普通文件名子串走 `instr(file_name, ?)` SQL；`tests/test_utils/test_file_search.py` 的 checked 用例已删除，`tests/test_dataset_db` 仍 19 passed。所用 conda 环境 Python 3.12.14 / SQLite 3.53.4。测试目录使用 `dataset_tmp`（普通 mode 目录）而非 `tmp_path`：当前 DSH 沙箱下 pytest 的 `mode=0o700` 目录带 owner-only DACL，无法列举；这不是产品缺陷。**未执行**：真实桌面菜单/文件选择/确认框、导入冲突逐项选择、大目录导入进度、真实 7553 张 TIFF 解码、同步/导出/训练、打包与全量回归。
- fork.31 的定向验证（2026-11-22，本机 DSH 沙箱 + `temporary/fork31/sitecustomize.py` 放宽目录 mode）：`tests/test_dataset_db` **20 passed**（新增 `category_counts()` 按 `sort_index` 排序、`set_category_order()` 重排/拒绝未知与重复名）；`tests/test_labeling/test_label_manager.py` **20 passed**（新增 8 条：DB 顺序、无对象类别过滤、上移/下移写库并保持选中、无 DB 禁用、可见页自动重建、隐藏页切页重建、自动刷新保留范围、容器页祖先链可见性）；`tests/test_labeling/test_file_table.py` **30 collected**，新增“五列表头/无标签列”“标题栏无图片标签按钮”“全屏单按钮与右键菜单移除”“可见类别页自动刷新”用例通过，其余 4 条失败与 HEAD 基线逐条相同（DB 模式测试债）。与 HEAD 导出树（`temporary/fork31/baseline`，HEAD `f31a952`）同环境对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db`：当前树 **331 passed / 11 failed / 53 subtests passed**，基线 **321 passed / 10 failed / 53 subtests passed**；失败集合唯一差异是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`（基线本次未触发），其余 10 条（4 条文件表 DB 模式测试债、3 条 `SimpleNamespace` 桩缺方法、1 条上传属性、2 条 subtest）与基线完全一致；新增 12 个用例（file_table 3、label_manager 8、repository 1）全部通过。
- fork.31 的翻译验证：四语言新增 6 条（`MainWindow` 2、`LabelManagerPanel` 4）、删除 `TitleBar` 上下文 2 条不再使用的全屏文案；`scripts/compile_languages.py` 重编 `.qm` 各 **2262 条 / 0 unfinished** 并重建 `resources.py`；从 `resources/translations/<lang>.qm` 加载并抽查 7 个新字符串（含 `Full Screen`/`Exit Full Screen`/`Move Up`/`Move Down`/顺序提示/排序错误），四语言均返回预期译文；真实桌面语言切换观感未执行。
- fork.32 的定向验证（2026-11-23，同一沙箱 shim）：`tests/test_dataset_db/test_batch_tags.py` **8 passed**（追加/替换/清空、属性盖章、未变化不重写、缺失文件建档、坏 JSON 失败、DB 未知图失败、DB 合并与 `editor`/`modified_at`）；`tests/test_utils/test_dataset_statistics.py` + `tests/test_widgets/test_statistics_table.py` **39 passed**（合计行/列/右下角语义与点击载荷）；`tests/test_labeling/test_file_table.py` **34 collected / 30 passed / 4 failed**，新增“启动后切到类别页会重建”“右键批量标签写入选行并同步当前图片”“统计合计清空/设置搜索”“批量标签对话框解析”用例通过，4 条失败与 HEAD 基线逐条相同（DB 模式测试债）；`tests/test_utils/test_file_meta.py` + `test_image_tags.py` + `test_operator_gate.py` + `tests/test_dataset_db` 合计 **73 passed**。与 HEAD 导出树（`temporary/fork31/baseline`，HEAD `f31a952`）对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db`：当前 **345 passed / 11 failed / 53 subtests**，基线 **321 passed / 10 failed**；失败集合唯一差异是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`。本批新增 12 个用例（batch_tags 8、file_table 4）全部通过。
- fork.32 的翻译验证：`LabelingWidget` 上下文新增 11 条（`Set Tags…`、对话框标题/说明/占位符/两种模式、清空确认、三条状态提示）；重编 `.qm` 各 **2273 条 / 0 unfinished** 并重建 `resources.py`；从 `.qm` 加载并抽查 11 条，四语言均返回预期译文；真实桌面弹窗观感与输入法未执行。
- fork.33 的定向验证（2026-11-23，同一沙箱 shim）：`tests/test_labeling/test_label_dialog.py` **2 passed**（窗口标题 `Object Edit`；单类别列表单击 `itemClicked` 也填充输入框）；`test_kie_linking.py` 7 passed；`test_file_table.py` 新增“对象列无状态图标”用例通过；`test_file_table.py` + `test_label_widget_metrics.py` **40 passed / 5 failed**，5 条失败中 4 条为文件表 DB 模式测试债、1 条为基线的 `SimpleNamespace` 桩缺方法，均与 HEAD 基线逐条相同。与 HEAD 导出树对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db`：当前 **347 passed / 11 failed / 53 subtests**，基线 **321 passed / 10 failed**；失败集合唯一差异仍是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`；新增 3 个用例通过、删除 1 个圆点用例。
- fork.33 的翻译验证：`LabelDialog` 上下文新增 `Object Edit`（对象编辑/オブジェクト編集/객체 편집）；`scripts/compile_languages.py` 重编 `.qm` 各 **2274 条 / 0 unfinished** 并重建 `resources.py`；从 `.qm` 加载并抽查四语言译文，均返回预期结果。
- fork.34 的定向验证（2026-11-23，同一沙箱 shim）：`tests/test_utils/test_tag_library.py` **3 passed**（计数/排序、增量 update/remove、坏文件与缺失文件）；`tests/test_widgets/test_tag_library_widget.py` **4 passed**（只列未添加、搜索、点击延后发信号、折叠）；`test_dataset_db/test_repository.py::test_tag_counts_exclude_soft_deleted_images` 通过（软删过滤 + `rel_paths` 限定）；`tests/test_config/test_normalization.py` **5 passed**（默认配置声明 `column_widths`，动态键合并无告警）；`test_file_table.py::test_tag_library_click_adds_tag_and_writes_attribution` 通过（点击后 JSON 立即写入 `tags`、`author`、`modified_at`，库中条目消失）。与 HEAD 导出树对比（`tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py`）：当前 **361 passed / 11 failed / 53 subtests**，基线 **321 passed / 10 failed**；失败集合唯一差异仍是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`。
- fork.34 的翻译验证：`LabelingWidget` 上下文新增 10 条（标签库标题/搜索/收起/展开/提示/计数/空状态/保存失败/添加成功）；重编 `.qm` 各 **2284 条 / 0 unfinished** 并重建 `resources.py`；四语言抽查通过。
- fork.35 的定向验证（2026-11-23，同一沙箱 shim）：`test_file_search.py` 的 `tags::` 用例通过（大小写、AND、NOT、缺失文件）；`test_repository.py::test_image_summaries_sql_filters` 增加 `tags=["defect"]`/`tags=["blur","defect"]` 快路径断言并通过；`test_tag_library_widget.py` 的 Ctrl+单击用例通过（只发 `tag_search_requested`、不添加）；`test_file_table.py` 验证未登录时标签库仍 enabled、点击调用 `_ensure_operator()`，以及 `_search_tag_from_library("defect")` 写入 `tags::defect`、逗号转义为 `a\,b`。本轮 `tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py tests/test_utils/test_file_search.py`：**389 passed / 10 failed / 149 subtests**；失败集合与 HEAD 基线**完全相同**（时序抖动 `test_brightness_contrast_updates_are_throttled` 本次通过，未引入新失败）。
- fork.35 的翻译验证：替换标签库提示 1 条、新增 `Show images with this tag`；重编 `.qm` 各 **2285 条 / 0 unfinished**，四语言抽查通过。
- fork.36 的定向验证（2026-11-23，同一沙箱 shim）：`test_tag_library_widget.py` 验证单击不添加、双击添加、Ctrl+单击只查找、长标签 item 宽度 96–200px；`test_file_table.py` 验证双击写盘/盖章、搜索过滤后词表仍含其他图片标签、未登录仍可点击；本轮 **392 passed / 10 failed / 149 subtests**，失败集合与 HEAD 基线**完全相同**。`scripts/compile_languages.py --no-resources` 只编 `.qm` 并跳过 `resources.py`；本批 `resources.py` 无 diff，源码运行优先加载文件系统 `.qm`。
- fork.36 的翻译验证：标签库提示改为“双击添加……”并新增“Double-click to add.”；四语言 `.qm` 各 **2286 条 / 0 unfinished**。
- fork.37 的定向验证（2026-11-23，同一沙箱 shim）：`test_batch_tags.py` 覆盖添加/替换指定标签/删除全部：替换只移除旧标签并保留其它标签、不含旧标签的图片不写盘、删除全部清空；`test_file_table.py` 的批量替换集成用例验证 DB 中 `["keep","old"] → ["keep","new"]`、第二张 `["old"] → ["new"]`、未选中的第三张不变；对话框用例验证三种模式、旧标签/新标签解析与标签库下拉。`scripts/compile_languages.py --no-resources` 编译 `.qm` 各 **2299 条 / 0 unfinished**，`resources.py` 仍无 diff。
- fork.37 的最终回归：`tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py tests/test_utils/test_file_search.py` **395 passed / 11 failed / 149 subtests**；失败集合与 HEAD 基线逐条相同（唯一差异仍是时序抖动 `test_brightness_contrast_updates_are_throttled`）。
- fork.38 的定向验证（2026-11-23）：`test_label_converter.py` **32 passed / 7 subtests**，新增“显式 classes 保持顺序/去重”与“`_dataset_category_names()` 只取 `object_count > 0` 的类别”；`test_label_manager.py::test_range_controls_match_reorder_button_height` 验证 `From`/`To`/`Go` 与上下移按钮同为 22px、`Go` 宽 ≤48px。本轮全量集合（追加 `test_label_converter.py`）**429 passed / 10 failed / 156 subtests**，10 条失败与 HEAD 基线逐条相同（`test_brightness_contrast_updates_are_throttled` 本次未触发）。
- fork.39 的定向验证（2026-11-23）：`test_folder_open_always_creates_database` 验证无库目录首次打开生成 `xanylabeling.db`；`test_missing_file_can_be_removed_from_db_list` 验证删除磁盘文件后 `remove_missing_path()` 从文件表和 DB 活跃行移除；`test_tag_library_widget.py`/`test_batch_tags_dialog_parses_tags_and_mode` 验证搜索栏仍在标题栏、批量对话框复用标签库；四语言 `.qm` 各 **2303 条 / 0 unfinished**，`resources.py` 仍无 diff。最终回归同集合分两组：`test_labeling` **251 passed / 10 failed / 51 subtests**，其余 **286 passed / 1 failed / 105 subtests**；合计 **537 passed / 11 failed / 156 subtests**，10 条与 HEAD 基线逐条相同，第 11 条是已知 `test_brightness_contrast_updates_are_throttled` 时序抖动。
- fork.40 的定向验证（2026-11-23）：`test_category_names.py` 2 条解析用例、`test_label_manager.py::test_batch_import_appends_categories`、`test_categories_without_objects_are_listed`、`test_repository.py::test_empty_category_can_be_renamed_and_deleted` 通过；标签库标题栏高度/计数与侧栏最小宽度回归通过；四语言 `.qm` 各 **2310 条 / 0 unfinished**。SAM BFC arena 关闭只做代码级修复，未在本轮用真实模型复测 OOM。最终回归同集合分两组：`test_labeling` **252 passed / 10 failed / 51 subtests**，其余 **290 passed / 1 failed / 105 subtests**；合计 **542 passed / 11 failed / 156 subtests**，10 条与 HEAD 基线逐条相同，第 11 条为已知时序抖动。
- fork.41 的定向验证（2026-11-23）：`test_category_import_button_is_shown_on_classes_tab` 验证按钮只在 Classes 页显示；`test_move_to_folder_updates_db_and_file_table` 验证图片+JSON 移动、文件表新路径、DB `moved/<name>` 可查且旧路径消失；四语言 `.qm` 各 **2315 条 / 0 unfinished**。最终回归同集合分两组：`test_labeling` **254 passed / 10 failed / 51 subtests**，其余 **290 passed / 1 failed / 105 subtests**；合计 **544 passed / 11 failed / 156 subtests**，10 条与 HEAD 基线逐条相同，第 11 条为已知时序抖动。
- fork.42 的定向验证（2026-11-23）：`test_move_outside_dataset_removes_row` 验证根外移动后文件保留、文件表行与 DB 活跃行消失；`test_image_summaries_sql_filters` 验证 `editor=张三/李四`；`test_editor_search_matches_attribution` 验证 JSON `editor::`/`author::`；`test_file_and_folder_choosers_use_native_dialogs` 验证不再带非原生选项；四语言 `.qm` 各 **2319 条 / 0 unfinished**。`tests/test_pointcloud` 整组在本沙箱跑到约 54% 时进程异常退出（0xC0000409），单条原生对话框用例通过，未纳入统计。最终回归（不含 pointcloud）：`test_labeling` **255 passed / 10 failed / 51 subtests**，其余 **291 passed / 1 failed / 105 subtests**；合计 **546 passed / 11 failed / 156 subtests**，10 条与 HEAD 基线逐条相同，第 11 条为已知时序抖动。
- fork.43 的定向验证（2026-11-23）：`test_train_menu_has_planned_tool_entries` 验证 Ultralytics 与四个占位 action 均已注册；四语言 `.qm` 各 **2325 条 / 0 unfinished**。最终回归：`test_labeling` **256 passed / 10 failed / 51 subtests**，其余沿用 fork.42 的 **291 passed / 1 failed / 105 subtests**；合计 **547 passed / 11 failed / 156 subtests**，失败集合与基线相同。
- fork.44 的定向验证（2026-11-23）：`test_yolo_seg_export_uses_split_directories_and_data_yaml` 验证 `images/{train,val,none}`、`labels/{train,val,none}`、四个空目录与 `data.yaml`（`names`/`path`）；`test_yolo_split_prefers_database_over_json` 验证 DB `split` 覆盖 JSON；`test_yolo_split_export_strips_dataset_images_prefix` 验证数据集根下 `images/` 不重复；`test_yolo_export_preserves_nested_directories` 验证 hbb/obb/seg 新布局与 pose 旧布局。`test_utils` **172 passed**；其余非 pointcloud 组 **295 passed / 0 failed / 105 subtests**；`test_labeling` 沿用 **256 passed / 10 failed / 51 subtests**；合计 **551 passed / 10 failed / 156 subtests**，10 条与 HEAD 基线相同。四语言 `.qm` 各 **2326 条 / 0 unfinished**。
- fork.45 的定向验证（2026-11-23）：`environment-cpu.yml` / `environment-gpu.yml` 用 PyYAML 解析通过，确认 `python=3.12`、`pip`、`setuptools`、`wheel` 与对应 `.[cpu,dev]` / `.[gpu,dev]`；本轮**没有**在干净机器上执行 `conda env create`，也未实际打包 exe。
- fork.46 的定向验证（2026-11-23）：`scripts/setup_conda_env.ps1 -Device gpu -DryRun` 通过，输出正确仓库根、环境名、YAML 路径与最终命令；两份 YAML 继续解析通过；未实际创建环境/打包。
- fork.47 的定向验证（2026-11-24）：核对 conda `pip.py` 的 `pip_workdir = dirname(abspath(args.file))`，确认 pip cwd 是 YAML 所在目录；脚本 DryRun 输出仓库根 YAML 绝对路径；两份 YAML 解析通过；未实际创建环境。
- fork.48 的定向验证（2026-11-24）：两份 YAML 的 pip 段显式包含 `onnx` + `onnxruntime`/`onnxruntime-gpu`，PyYAML 解析通过；未实际创建环境；运行时代码未变。
- fork.49 的定向验证（2026-11-25，本机 DSH 沙箱 + `temporary/fork31/sitecustomize.py`）：
  - 解析器：`tests/test_utils/test_label_converter.py::TestLabelConverterYoloImport` **9 passed**（Tab/双空格/CRLF/空行/`0.0` 类号通过；类号越界、奇数坐标、hbb 多余列、obb 列数不足均抛带“文件:行:原因”的 `YoloAnnotationError`；`write=False` 不落盘）。
  - 目录/类别推断：`tests/test_utils/test_yolo_import.py` **17 passed**（`images/<split>` → `labels/<split>`、`labels` 下钻 split、classes.txt 优先于 data.yaml、`names` 字典按数字键排序、坏 YAML 跳过、仓库类别顺序与异常容错）。
  - 写库：`tests/test_dataset_db/test_annotation_import.py` **7 passed**（建库导入后写对象/自动建类别、`preserve_existing` 追加、不保留时替换、未入册跳过、根外路径失败、批量聚合、`build_annotation` 保留既有 tags/flags/split/extra）。
  - 上传流程：`tests/test_utils/test_upload.py` **7 passed**（hbb/obb/seg/pose 四种 JSON 模式不再需要 classes 文件且 `write=True`；DB 模式调用 `store_annotation`、`write=False` 且不产生 JSON；不支持格式在 DB 模式被拒绝）。
  - 翻译：`tests/test_i18n/test_translations.py` **9 passed**（0 个未解析上下文；四语言均无缺失条目；`en_US`/`zh_CN` 全量有译文；`.qm` 抽样与 `zh_CN.ts` 一致；上传对话框 8 条文案实测中文）。`pyside6-lrelease` 重编后 `.ts/.qm` 各 **2493 条**：`en_US`、`zh_CN` 0 未翻译，`ja_JP`、`ko_KR` 各 130 条新文案未翻译（回退英文，未重译）。
  - 回归：`tests/test_utils tests/test_dataset_db tests/test_i18n` **249 passed / 0 failed / 103 subtests**；`tests/test_widgets tests/test_config tests/test_settings tests/test_identity` **155 passed / 1 skipped / 14 subtests**；`tests/test_labeling` **256 passed / 10 failed / 51 subtests**，10 条失败与 §13.1 记录的基线逐条相同（4 条文件表 DB 模式测试债、3 条 `SimpleNamespace` 桩缺方法、3 条上传属性用例/子用例），本批未修改这些用例。
  - **未执行**：真实桌面上的上传对话框交互（文件框/确认框/进度条）、真实 DB 数据集上的批量上传验收、`black`/`flake8`（本机环境未安装，按规则未自行安装）、`scripts/generate_languages.py` 不带 `--no-resources` 的 `resources.py` 重建（按 fork.36 约定留到发布前）。
- fork.50 的定向验证（2026-11-25，本机 DSH 沙箱）：`tests/test_i18n` **14 passed**（新增四语言 `test_placeholder_order_matches_source` 与 `test_classes_hint_template_accepts_its_arguments`），`tests/test_utils/test_upload.py` **9 passed**（新增 `test_class_source_text_formats_in_chinese`），合计 **23 passed**。反向验证：临时恢复 fork.49 的错误译文 `类别：来自 %s 的 %d 个` 后，两条新用例均失败且报出用户看到的 `TypeError: %d format: a real number is required, not str`；恢复 `类别：%d 个，来自 %s` 后全绿，证明守卫确实覆盖该缺陷。四语言 `.qm` 重编各 2493 条；运行时代码无改动。**未执行**：真实桌面点击“上传 → YOLO Seg”的完整交互（本机无 GUI 会话），用户侧副本需同步本次提交。
- fork.51 的定向验证（2026-11-25，本机 DSH 沙箱）：对比 fork.48 `zh_CN.ts` 确认 fork.49 重建丢失 172 条、替换 5 条；扩展 `translation_scan.py` 后 `scan()` 返回 **3193 条**、0 未解析（`LabelManagerPanel` 32、`TrashDialog` 14、`auto_labeling_form` 47、`StatisticsTable` 9、`SettingsDialog` 260 等动态上下文重新可见）。`tests/test_i18n` **16 passed**（新增 `test_right_sidebar_widgets_are_translated`、`test_scanner_resolves_dynamic_translation_patterns`），`tests/test_utils + tests/test_widgets + tests/test_dataset_db + tests/test_i18n` **340 passed / 1 failed / 105 subtests**（唯一失败为已记录的 `test_brightness_contrast_updates_are_throttled` 计时抖动）。离屏运行时核对：tab 标题“对象/类别/图像属性/描述/统计”、统计表头“类别/训练/验证/测试/未划分/合计”、类别页表头“类别/删除/可见/锁定/颜色”、回收站“回收站/恢复”、`auto_labeling_form` “框置信度”、设置页“编辑图片标签”均为中文；`Classes` 等 5 条被跨上下文替换的译文已还原。生成器幂等性：重跑 `generate_languages.py --no-resources` 后四语言 `.ts` **0 行变化**。四语言 `.qm` 各 2632 条（`en_US`/`zh_CN` 0 未翻译，`ja_JP`/`ko_KR` 各 139 条未翻译）。**未执行**：真实桌面右侧栏人工验收（本机无 GUI 会话）。
- fork.52 的定向验证（2026-11-25，本机 DSH 沙箱）：确认 `TagLibraryWidget`/`BatchTagsDialog` 通过注入 `host.tr` 取上下文，与 `pylupdate6` 登记的类名不一致——这是“图像属性”页英文的结构性原因（不是 `.ts` 缺条目）。移除注入后离屏核对：标签库标题“标签库”、占位“搜索标签…”、收起提示“收起标签库”、空状态“当前文件列表中没有其他标签。”；批量对话框标题“批量设置图片标签”、三种模式“添加到现有标签/替换指定标签/删除所有图片标签”。`tests/test_i18n` **17 passed**（新增 `test_image_attributes_tag_library_is_translated`）；`tests/test_i18n + tests/test_widgets + tests/test_utils + tests/test_dataset_db` **342 passed / 105 subtests**；`test_tag_library_widget.py` **4 passed**；`test_file_table.py` **41 passed / 4 failed**（既有 DB 模式测试债）。重跑生成器仅 `<location line>` 变化、译文零增减。四语言 `.qm` 各 2632 条（`en_US`/`zh_CN` 0 未翻译，`ja_JP`/`ko_KR` 各 139 条未翻译）。**未执行**：真实桌面人工验收。
- T3/P1–P3a 的翻译验证：P1 新增 14 条、P3a 新增 34 条、fork.27 新增 5 条（自动建库状态/错误），P2 未新增；`pyside6-lrelease` 重编 `.qm` 各 **2258 条 / 0 unfinished** 并重建 `resources.py`；从 `:/languages/translations/zh_CN.qm` 加载并抽查 `Import Project`、`Move this image and its annotation to the recycle bin?`、`Empty Recycle Bin`、`Creating dataset database…`，均返回预期中文。
- fork.53 的定向验证（2026-11-25，本机 DSH 沙箱）：`tests/test_dataset_db + test_widgets + test_utils + test_identity + test_i18n` **374 passed / 108 subtests**（registry 4、overview 1、merge 4、数据集中心 3）；`tests/test_labeling` **256 passed / 10 failed**，失败与 fork.49 记录的既有测试债一致（4 文件表 DB 模式、3 `SimpleNamespace` 桩、3 上传属性）。离屏翻译核对：`数据集中心`/`添加文件夹…`/`图片：%d（回收站：%d）`/`划分：训练 …`/`确认密码`/`合并数据集`/`开始合并`/`数据集中心…` 均为中文；四语言 `.qm` 各 2730 条，zh/en 0 未翻译。生成器幂等性：重跑 `generate_languages.py --no-resources` 后译文零增减。**未执行**：真实桌面点击数据集中心/合并向导（本机无 GUI 会话）。
- fork.54 的定向验证（2026-11-25，本机 DSH 沙箱）：新增 `open_for_reading()` 回退与“当前数据集自动登记”后，`tests/test_dataset_db + test_widgets + test_utils + test_identity + test_i18n` **374 passed / 1 failed（既有计时抖动）/ 108 subtests**；`test_registers_the_dataset_open_in_the_window` 通过，`test_image_tags_widget` 12 passed。标签高度修复为“隐藏页首次渲染宽度未知”判断，**未在真实桌面复验**。
- fork.55 的定向验证（2026-11-25，本机 DSH 沙箱）：工具栏入口、概览表格、“打开数据集”文案与合并目标“名称（路径）”落地；`tests/test_dataset_db + test_widgets + test_utils + test_identity + test_i18n` **376 passed / 108 subtests**（新增同名目标下拉用例与表格断言）；四语言 `.qm` 各 2737 条，zh/en 0 未翻译。**未执行**：真实桌面查看工具栏图标与表格排版。
- fork.56 的定向验证（2026-11-25，本机 DSH 沙箱）：新增 `DatasetChip` 与 `LabelingWidget.dataset_changed`/`close_dataset()`；`tests/test_widgets/test_dataset_chip.py` **3 passed**，`tests/test_widgets` **91 passed / 1 failed（既有计时抖动）**；离屏中文核对 chip 文本/菜单；四语言 `.qm` 各 2748 条（zh/en 0 未翻译）。
- fork.57 的定向验证（2026-11-25，本机 DSH 沙箱）：`TitleBar.add_center_widget()`/`FramelessWindow.add_center_widget()` 落地，chip 改为标题栏中央并在窄窗口下夹紧；`tests/test_widgets/test_frameless_window.py` **20 passed**、`tests/test_mainwindow_state.py` **5 passed**、`tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n` **381 passed / 108 subtests**。**未执行**：真实桌面查看居中效果。
- fork.58 的定向验证（2026-11-25，本机 DSH 沙箱）：概览三 tab + 占比列、标签库完整词表（已用标签不消失、双击不重复写入）落地；`tests/test_widgets/test_tag_library_widget.py` **9 passed**、`test_dataset_center.py` **5 passed**、`tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n` **382 passed / 1 failed（既有计时抖动）/ 108 subtests**；`tests/test_labeling` **255 passed / 11 failed → 修正后回到既有 10 条测试债基线**（新增的标签库断言已按新契约更新）。
- fork.59 的定向验证（2026-11-25，本机 DSH 沙箱）：`FileDialogPreview` 恢复`DontUseNativeDialog=True` 并对空 `layout()` 防御（fork.42 起该对话框改为原生导致“打开文件”崩溃）；新增 `tests/test_widgets/test_file_dialog_preview.py` **2 passed**，`tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n` **383 passed / 1 failed（既有计时抖动）**。**未执行**：真实桌面点击“打开文件”。
- fork.60 的定向验证（2026-11-26，本机 DSH 沙箱）：新增 `views/file_dialogs.py` 四个助手并迁移主窗口打开/保存与自动标注自定义模型配置；删除 `FileDialogPreview` 与其测试；`tests/test_widgets/test_file_dialogs.py` **6 passed**，`tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n` **388 passed / 1 failed（既有计时抖动）/ 108 subtests**；四语言 `.qm` 各 2752 条。**未执行**：真实桌面确认原生打开/保存对话框。
- fork.61 的定向验证（2026-11-26，本机 DSH 沙箱）：87 处对话框调用（28 个文件）全部迁移到`views/file_dialogs.py` helper（AST 审计确认无残留 `QFileDialog.*` 直接调用、无多目标解包）；`tests/test_widgets + test_utils` **301 passed / 105 subtests**；`tests/test_settings + test_dataset_db + test_identity + test_i18n` **136 passed / 1 skipped / 12 subtests**；`tests/test_labeling` **256 passed / 10 failed（既有测试债基线）**；`tests/test_pointcloud/test_dialog.py` **25 passed**。`test_cuboids`/`test_export_dialog`/`test_task_dialog` 的崩溃/挂起在 fork.60 HEAD 上同样复现，属本机离屏环境既有问题，不计入本批回归。**未执行**：真实桌面逐个打开 87 个入口。
- fork.62 的定向验证（2026-11-26，本机 DSH 沙箱）：新增 SHA-256 精确去重模块与预览对话框，schema 升 v2（含 v1→v2 迁移）；合并与新文件夹导入均按用户选择处理重复；`tests/test_dataset_db` **58 passed**；`tests/test_widgets + test_utils + test_settings + test_dataset_db + test_identity + test_i18n` **446 passed / 1 failed（既有计时抖动）/ 1 skipped / 117 subtests**；四语言 `.qm` 各 2771 条，zh/en 0 未翻译。**未执行**：真实桌面重复预览窗口。
- fork.63 的定向验证（2026-11-26，本机 DSH 沙箱 + `temporary/fork63/shim/sitecustomize.py` 放宽 `os.mkdir` 的 mode，同 fork.31 记录的环境限制）：新增 `dataset_view.py`/`training_view.py` 与 `tests/test_auto_training/test_dataset_view.py`（11 例）、`test_training_view.py`（9 例），改写训练对话框的“数据/配置”页。`tests/test_auto_training` **105 passed / 3 failed**（3 条为 §13.1 既有基线：正则 `match` 转义、`~` 展开依赖 HOME、静默进程停止时序）；`tests/test_i18n + test_utils + test_dataset_db` **274 passed / 103 subtests**；`tests/test_widgets + test_labeling` **359 passed / 11 failed**，失败集合与 fork.61/62 记录的 10 条测试债 + 1 条计时抖动完全一致。离屏对话框冒烟（`temporary/fork63/smoke_dialog.py`）：三 tab 标题、数据集加载后概览 10 行、类别 3 行与表头、`dataset_ratio` 在已划分数据集上禁用并显示 `train 3 / val 2`、类别映射编辑被 `get_current_class_mapping()` 捕获、`get_training_args()` 返回派生视图 `data.yaml`（`nc: 1`）且同目录写出 `class_map.yaml`、传参不再含 `classes`。服务冒烟（`temporary/fork63/smoke_dataset_view.py`）：恒等映射零拷贝、合并/排除后的标签重写与空标签文件、无划分数据集按 0.8 切出 8/2。翻译：本窗口新增 100 条中文译文，四语言 `.ts` 由 2771 → 2875 条，zh/en 0 未翻译、ja/ko 133 条未翻译（较基线 128 条 +5）；`translation_scan` 3455 条 0 未解析；重跑 `generate_languages.py --no-resources` 四次 `.ts/.qm` 哈希零变化（幂等），`zh_CN.qm` 与 `.ts` 一致。**未执行**：真实桌面点击训练窗口各页、真实 Ultralytics 训练（本机无 GPU/GUI 会话）。
- fork.64 的定向验证（2026-11-26，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：修复“状态”行被压成碎片（整宽标签 + `minimumHeight` + 摘要单行，路径留在 `数据集` 输入框）并新增类别映射工具条（合并/排除/恢复、表格多选、两列最小宽度 150/96）。`tests/test_auto_training` **107 passed / 3 failed**（新增 2 例：三按钮的合并/排除/恢复与少于两行时的提示，另断言列宽与状态行最小高度）；`tests/test_i18n` **18 passed**；生成器连续两次运行 `.ts/.qm` 哈希一致。离屏渲染 1200×800：状态为完整一行，`类别` 页三个按钮可见，7 列宽度 `[182,112,125,175,187,212,137]` 全部可读。**未执行**：真实桌面点击合并对话框。
- fork.65 的定向验证（2026-11-26，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：`QTableWidget::item` 的 12 px 内边距被样式感知代理从编辑器矩形扣除，30 px 行只剩 5 px 编辑框；新增 `FullCellEditorDelegate`（`updateEditorGeometry` 用整格矩形）与 `EditableTable`，行高 30 → 38。修复后离屏实测：行高 38、单元格 `(781,0,212,38)`、编辑器 `(781,0,212,38)`；`tests/test_auto_training + test_i18n` **126 passed / 3 failed**（新增编辑器用例，3 条为既有基线）。**未执行**：真实桌面双击编辑。
- YOLO 字体/效率（2026-12-13）：ensure_plots_available() 在 Arial.Unicode.ttf 缺失时自动关闭 plots，避免下载失败中断数据集检查；训练页 Advanced 新增 Efficiency preset（imgsz 800/workers 0/mosaic 0/overlap off/mask ratio 1/plots off），并新增 Mosaic、Overlap Mask、Mask Ratio 可配置项入 args。 `tests/test_auto_training + tests/test_i18n` 226 passed / 2 failed（既有基线）。
- RF-DETR OOM 提示（2026-12-12）：describe_training_error() 将 OutOfMemoryError 映射为 out_of_memory + 可行动建议；Seg2XLarge+768+batch32 在 24GB 上属配置性 OOM，非代码回归。 `tests/test_auto_training/test_rfdetr.py` 12 passed。
- RF-DETR 早停联动（2026-12-12）：Early stopping 复选框与 Patience 数字框同行，未勾选时禁用 Patience；默认 100、可设 1000； `tests/test_auto_training/test_rfdetr_dialog.py` 8 passed。
- fork.103 的定向验证（2026-12-21，本机 DSH Windows 沙箱 + `temporary/fork103/shim/sitecustomize.py` 放宽目录 mode）：新增文件夹导入批量标签用例与既有图片导入/批量标签用例 **5 passed**；`tests/test_dataset_db + test_i18n + dataset_chip + dataset_center + mainwindow_state + test_logger.py` **142 passed**；完整 `tests/test_labeling/test_file_table.py` **48 passed / 4 failed**（4 条既有 JSON/import-time 测试债，与前两批基线一致）。**未执行**：真实桌面文件夹导入点击、打包；`resources.py` 未重新嵌入。
- fork.111 的定向验证（2026-12-23，本机 DSH Windows）：`tests/test_evaluation + tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py + tests/test_auto_labeling/test_model_persistence.py + tests/test_app_info.py + tests/test_settings/test_runtime_applier.py` **53 passed / 1 skipped**（新增评估面板眼睛按钮与 View action 双向同步、隐藏保留 `evaluation_shapes`/`推理` 计数、快捷键改键即时生效断言；i18n 通过）；`tests/test_canvas/test_display_modes.py + tests/test_settings + tests/test_config` **75 passed / 1 skipped / 9 subtests passed**（新增画布像素级显隐用例；设置字段 140→141、快捷键 82→83、非快捷键 58 不变；配置键/快捷键默认加载通过）；sidebar 最小宽度/拖动/页签可见性 **3 passed**。离屏 `MainWindow` 检查：评估页无标题行；默认宽度下动作行为 Compare/Use/Copy/24px 眼睛按钮，行宽 **546 < 视口 566**；最小侧栏宽度 243 时评估内容宽 **406**，与未加叠加按钮时一致，既有横向滚动未被扩大；内容高 311 / 视口 294，垂直滚动有效。**未执行**：真实桌面点击/快捷键/重启后显隐偏好保持目测、打包；`resources.py` 未重新嵌入（只运行 `generate_languages.py --no-resources` 并手动补 zh_CN 后重编 zh_CN.qm）。
- fork.110 的定向验证（2026-12-22，本机 DSH Windows）：`tests/test_evaluation + tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py + tests/test_auto_labeling/test_model_persistence.py` **42 passed**（新增关闭窗口后 `.xanylabelingrc` 仍保留 `custom_models`；无数据集时评估下拉仍列自定义模型且运行/复制按钮禁用；评估内部标题标签已移除）；sidebar 最小宽度/拖动/页签可见性 **3 passed**。**未执行**：真实桌面关闭后重启目测、打包；`resources.py` 未重新嵌入。
- fork.109 的定向验证（2026-12-22，本机 DSH Windows）：`tests/test_evaluation + tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py` **40 passed**（面板断言平均耗时行同时包含模型输入 `640×640` 与原图 `64×64`，不再有独立尺寸行；TSV 复制仍包含两尺寸）；sidebar 最小宽度/拖动/页签可见性 **3 passed**。**未执行**：真实桌面目测、打包；`resources.py` 未重新嵌入。
- fork.108 的定向验证（2026-12-22，本机 DSH Windows）：`tests/test_evaluation + tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py` **40 passed**（新增 metrics schema 2/尺寸聚合用例；面板断言输入尺寸 `640×640`、原图尺寸 `64×64`、四联计数、平均耗时、可选中文本和 TSV 复制）；sidebar 最小宽度/拖动/页签可见性 **3 passed**；离屏构造 240 图指标，指标网格带行/列分隔线、`Copy` 按钮可用，整个评估页仍在既有 `QScrollArea` 中，文件表保留空间。**未执行**：真实桌面目测、打包；`resources.py` 未重新嵌入；旧评估库的真实记录只通过代码路径保证缺字段显示 `—`，未另跑迁移样例。
- fork.107 的定向验证（2026-12-22，本机 DSH Windows）：`tests/test_evaluation` **18 passed**（内置兼容模型/不支持的自定义模型均不进评估下拉且无“在评估中查看”按钮）；`tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py` **21 passed**（`test_yolo_output_layout.py` 3 passed：检测通道在后、分割按 proto 通道数、标准/端到端输出不改写）；sidebar 3 项 **3 passed**。另用真实本地模型 `yolov8m_lf_20251120.transd.onnx`（检测 19 类，输出 `(1, 8400, 23)`）和 `yolov8m_lf_20261220.transd.onnx`（分割 3 类，输出 `(1, 13125, 39)` + `(1, 32, 200, 200)`）实跑 preprocess → inference → postprocess，均正常返回（黑图 0 个检测；随机噪声图在分割模型上得到 7 个检测与 7 个 800×800 mask，mask 分支也通过）。**未执行**：真实桌面点击评估/自动标注、打包；`resources.py` 未重新嵌入。
- fork.106 的定向验证（2026-12-22，本机 DSH Windows）：`tests/test_evaluation + tests/test_i18n` **36 passed**（评估用例新增滚动区/最小高度/导入按钮/控制行对齐断言）；sidebar 最小宽度、拖动、6 页签可见性 **3 passed**；离屏缩短窗口实测 `right_splitter` 为 `[225, 262]`、评估页 viewport/内容高度 `205/274`、垂直滚动条最大值 `69`、文件表高度 `228`，即评估内容可滚动而文件表仍保留空间。**未执行**：真实桌面视觉复核、打包；本批无新增文案/数据库变更。
- fork.105 的定向验证（2026-12-22，本机 DSH Windows）：`tests/test_evaluation` **18 passed**（新增模型库同步刷新/双向跳转 2 例，含移除模型后两侧刷新、评估→自动标注不运行推理、自动标注→评估只切页选中、模型项能力过滤）；`tests/test_i18n` **18 passed**；最终分组回归 `tests/test_evaluation + test_i18n + test_app_info.py` **38 passed**；`test_batch_range + test_layout + test_model_manager_loading + test_model_cache_deletion::test_delete_click_does_not_select_model` **37 passed / 6 subtests passed**；sidebar 最小宽度/拖动/页签可见性用例 **3 passed**。一次把 evaluation/i18n/layout/cache-deletion/sidebar 全并在一起的运行在 sidebar setup 复现 `pointcloud/icons.py::_svg_renderer` 的 `QSvgRenderer has been deleted`（Qt SVG 渲染器 LRU 缓存跨测试销毁，发生在本批改动路径之外）；拆分集合分别通过。**未执行**：真实桌面点击“在评估中查看/用于自动标注”、真实模型加载、打包、`resources.py` 重新嵌入（只运行 `generate_languages.py --no-resources`）。
- fork.104 的定向验证（2026-12-21，本机 DSH Windows，`danger-full-access`）：`tests/test_evaluation` **16 passed**（指标边界、评估存储与隔离、ONNX 探测/占位类别/RF-DETR 签名、默认保留/替换确认/来源标记、真实 `MainWindow` 离屏评估集成含运行→叠加→推理列→对比窗口→重开恢复）；`tests/test_i18n` **18 passed**（生成器加手补 zh_CN 后）；`tests/test_labeling/test_file_table.py` 右侧栏宽度与 6 页签相关用例通过；`tests/test_dataset_db/test_schema.py` 与迁移断言更新后通过。最终合并定向回归（evaluation/i18n/schema/duplicates/batch_range/layout/classification_flags/auto_labeling_finish/sidebar/app_info）**69 passed / 10 subtests passed**。一次较大的合并运行（evaluation/auto_labeling/labeling/dataset_db/canvas/config/i18n）在 **185 passed** 后因 8 条失败停止，失败为环境相关的 Windows symlink 特权、既有临时文件权限/文件表 JSON/import-time 测试债，未涉及本批新增代码；全量 pytest 未继续跑完。**未执行**：真实 ONNX 模型推理（测试使用生成的探测用 ONNX 与 dummy 模型）、真实桌面交互、打包、`resources.py` 重新嵌入（只运行 `generate_languages.py --no-resources`）。
- fork.102 的定向验证（2026-12-21，本机 DSH Windows 沙箱 + `temporary/fork102/shim/sitecustomize.py` 放宽目录 mode）：`test_dataset_center.py` + `test_logger.py` **11 passed**；`test_dataset_db + test_i18n + dataset_chip + dataset_center + mainwindow_state + test_logger.py` **142 passed**；用真实 `platform.db` 副本（含不可达 `\\172.18.20.161` 远程条目）离屏构造中心，0.08 s 返回并选中本地 `0919train(Local)`，未阻塞。**未执行**：真实桌面点击复测、打包；`resources.py` 未重新嵌入。
- fork.101 的定向验证（2026-12-21，本机 DSH Windows 沙箱 + `temporary/fork101/shim/sitecustomize.py` 放宽目录 mode）：`tests/test_dataset_db` **97 passed**（新增 `test_creation.py` 4 例与合并源归属用例）；`tests/test_dataset_db + tests/test_i18n + tests/test_widgets/test_dataset_chip.py + test_dataset_center.py + test_mainwindow_state.py` **139 passed**；`tests/test_labeling/test_file_table.py` **47 passed / 4 failed**（4 条为既有 JSON/import-time 语义测试债，与 fork.100 基线一致）；新增文件表图片导入/空目录/新建空数据集 UI 用例、chip 新动作与数据集中心新建用例均通过。**未执行**：真实桌面点击五处新建入口/只读目录手测、无图片目录上的训练数据源手测、打包；`resources.py` 未重新嵌入（仅 `generate_languages.py --no-resources`）。
- fork.100 的定向验证（2026-12-21，本机 DSH Windows 沙箱 + `temporary/fork100/shim/sitecustomize.py` 放宽目录 mode）：`tests/test_dataset_db/test_image_import.py` **6 passed**（命名空间复制、源数据集只取活跃行、根内只登记、源根重叠拒绝、SHA-256 重复选择、多选同名冲突改名/跳过）；`tests/test_dataset_db` **92 passed**；`tests/test_i18n` **18 passed**；`tests/test_labeling/test_file_table.py::test_image_import_menu_and_copy_flow` **1 passed**；`tests/test_labeling/test_file_table.py` 同文件 **45 passed / 4 failed**（4 条均为既有基线：文件表 JSON/import-time 语义测试债，未改动其语义）。**未执行**：真实桌面点击导入/打开文件夹对话框、大目录导入性能与真实 `xanylabeling.db` 源数据集手测、打包；`resources.py` 未重新嵌入（本批只运行 `generate_languages.py --no-resources`，发布前需按规则重跑不带 `--no-resources`）。
- fork.98 的定向验证（2026-12-15，本机完全权限）：① `test_annotation_undo` **8 passed**，覆盖对象编辑字段（类别/flags/分组/描述/难度/KIE/审核状态/属性）、多步撤销、批量编辑、关系撤销、工具切换提交、图片切换提交、`may_continue` 提交；② `test_brush_toolbar + test_brush_edit + test_label_widget_brush_mode + test_brush_new_object + test_shape_holes` **54 passed / 14 subtests**（含撤销/重做按钮与焦点归还、2 个新用例）；③ `test_i18n` **18 passed**；④ 关系“删除形状后撤销恢复关系”回归与登录上下文一起跑 **8 passed**。`test_label_widget_attributes` 的三个测试桩补齐后三条均通过。全量回归（完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_settings + test_config + test_auto_training/test_db_dataset` **1091 passed / 14 failed / 255 subtests / 1 skipped**；14 条均为既有基线（5 cuboid 测试桩、1 标签字号、4 文件表 JSON/import-time、1 窗口标题桩、1 上传信号、2 上传属性）；原基线的 `test_save_attributes_uses_standard_shape_serialization` 因补桩通过，较 fork.97 的 15 failed 少 1 条。**未执行**：真实桌面快捷键/焦点手测、打包。
- fork.97 的定向验证（2026-12-15，本机）：① 定向 `test_brush_edit + test_label_widget_brush_mode + test_brush_new_object + test_brush_toolbar + test_i18n` → **66 passed / 14 subtests**（i18n 18）。② 真实 `MainWindow` 离屏冒烟：带孔 JSON → 顶部大小条出现、slider/spin/`Alt+滚轮` 同步并写入 `canvas.brush.radius`；Ctrl+单击选中父对象并做小修改 → 单击孔洞创建 `hole_class` 新对象（4 点），父对象保留孔；再单击新对象材料切换目标；退出后工具条隐藏。③ 全量回归（完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_settings + test_config + test_auto_training/test_db_dataset` **1080 passed / 15 failed / 255 subtests / 1 skipped**，15 条与既有基线一致；`test_i18n` 18 passed。**未执行**：真实桌面手工点击、打包。
- fork.96 的定向验证（2026-12-15，本机）：① 新增/更新 `test_brush_edit`（无选区待命点选、点空白保持待命、跳过锁定对象、拆分后重新点选）与 `test_label_widget_brush_mode`（无选区保持按钮可用、控制器无选区进入待命、未完成草稿拒绝），定向 **31 passed / 11 subtests**。② 真实 `MainWindow` 离屏冒烟：加载已保存 JSON 的 polygon → 无选择点编辑笔刷进入待命（不报错）→ 对象内单击自动选中并挖孔（`holes=1`，对象行仍 1）→ 绘制模式点笔刷切回编辑并待命 → 有未完成草稿时拒绝进入且草稿保留；笔刷激活时“编辑对象”动作禁用（不并存）。③ 全量回归（完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_auto_training/test_db_dataset` **1007 passed / 15 failed / 243 subtests**；15 条与 fork.95 记录的基线完全一致；`test_i18n` **18 passed**。**未执行**：真实桌面手工点击、打包。
- fork.95 的定向验证（2026-12-13，本机 DSH 沙箱；`tmp_path` 因沙箱拒绝 `chmod` 无法用于既有临时目录用例）：① 新增 `test_shape_holes`（序列化/命中/绘制/移动复制）、`test_geometry_slit`（单孔/多孔面积、环向归一化、shapely `buffer(0)`、栅格孔）、`test_export_holes`（YOLO/COCO/掩膜/训练物化），及 `test_brush_edit` 的单击挖孔/拆分/保留孔用例；定向合计 **34 passed / 11 subtests**。② 既有画布：`test_brush_edit + test_shape_copy + test_magic_wand` **67 passed**；`test_display_modes + test_label_widget_brush_mode` **15 passed**；`.tlabel` 相关 **28 passed**。③ 真实 `MainWindow` 离屏冒烟：实心 polygon 单击中心挖孔（`holes=1`）→ 横向擦断 → 退出后 `shapes=2`、对象行 2、两行均 `ring (1)`、两对象同 `group_id=1`。④ 项目环境探针：零宽桥面积 6000（80×80−20×20）、`fillPoly` 孔心 0、Qt 奇偶填充 `contains=False`、pycocotools `frPyObjects` 面积 6000、YOLO/COCO/掩膜落盘后重新栅格化保留孔。⑤ 全量回归（完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_auto_training/test_db_dataset` **1001 passed / 15 failed / 243 subtests**；15 条均为既有基线（5 cuboid 测试桩、1 组标签字号、4 文件表 JSON/import-time、2 `SimpleNamespace`、1 上传信号、2 上传属性），不在本批改动路径；`test_i18n` **18 passed**。workspace-write 下 `tmp_path` 因沙箱拒绝 `chmod` 报 `WinError 5`，上述全量在 `danger-full-access` 下执行。**未执行**：真实训练器（ultralytics/torch 未安装）端到端、真实桌面手工点击、打包。
- fork.94 的定向验证（2026-12-13，本机 DSH 沙箱 + `temporary/fork93/shim/sitecustomize.py`）：① 焦点根因用离屏探针实测（`temporary/fork94/test_focus_probe.py`）：导入后焦点 `Canvas`、手动 `setFocus()` 后 `FileTableWidget`、点一行后又是 `Canvas`（`canvas.hasFocus()=True`），同时 `auto_label` 为 `Ctrl+A`；修复后点行焦点保持 `FileTableWidget`。② 新增/更新用例：`test_file_table::test_ctrl_a_selects_every_row_instead_of_auto_labeling`（不再需要手动 `setFocus`）、`test_mainwindow_state::test_standard_editing_keys_belong_to_the_focused_widget`（`Ctrl+Alt+A` + 四个画布动作的 `WidgetWithChildrenShortcut` 与 `canvas.actions()` 成员关系）、`test_config` 的两条迁移用例、`test_dialog::test_basic_settings_adds_editable_project_and_environment`（Project 行浏览按钮存在且可点）；定向合计 **11 passed**，`test_i18n` **18 passed**（新增 `Select Project Directory` / `Select the output directory of the training runs` 两条中文）。③ 包级 `test_widgets test_labeling test_settings test_config test_utils test_dataset_db test_i18n` **844 passed / 12 failed**：其中 11 条为 fork.93 已登记的既有失败（字号棘轮、画布节流计时、4 条文件表 DB/JSON 语义、3 条 `SimpleNamespace` 桩、2 条上传属性），额外 1 条 `test_optional_qtmultimedia::test_widgets_import_without_qtmultimedia` 是本机沙箱子进程管道抖动（同一日志里出现 `_readerthread` 的 `PytestUnhandledThreadExceptionWarning`；单独运行 **2 passed**，再次跑 `tests/test_labeling` 得 **304 passed / 9 failed**，失败集合与 fork.93 基线一致），与本批改动无关。**未执行**：真实桌面点击“项目→浏览”与真实键盘 `Ctrl+A/C/V/Z` 的焦点手测（离屏无法驱动 Qt 快捷键映射表）。
- fork.93 的定向验证（2026-12-12，本机 DSH 沙箱 + `temporary/fork93/shim/sitecustomize.py` 放宽 `os.mkdir` mode，同 fork.31/fork.63 记录的环境限制）：① 窗口按钮 hover 用 `grab()` 像素验证——原实现悬停 `alpha=0`，补 `super().paintEvent()` 后普通键 `#e5e5e5`/按下 `#d5d5d5`、关闭键 `#ff453a`/`#d70015`，主题一致；② 数据集中心基准（`temporary/bench-dataset-center/`，30 数据集 × 2000 图 × 10000 对象）：打开 **1264 ms → 174 ms**、`refresh()` **1133 ms → 146 ms**，`_count_fill_queue` 30 条逐行填完后 30 行计数全有值；③ 定向套件 `test_dataset_center + test_i18n + test_dataset_db/test_ui_adapter + test_dataset_chip + test_frameless_window` **61 passed**；`test_file_table -k "trash or remove"` **6 passed**（含新增“删当前图停邻居行/删末行退上一张”两例）；④ 包级 `test_widgets test_dataset_db test_utils test_i18n test_identity test_config test_settings` **559 passed / 2 failed**、`test_labeling` **304 passed / 9 failed**；用 pristine HEAD 工作树（`git worktree add --detach`）复跑得到 `test_labeling` **302 passed / 9 failed**（失败集合完全相同，新增 2 例通过），`test_font_tokens` 棘轮 140 > 136 与 `test_canvas_adjustment` 节流计时两条在 HEAD 上同样失败，属既有测试债/计时抖动，非本批引入；⑤ 翻译：`generate_languages.py --no-resources` 新增 2 条文案（`Recent datasets`/`%d more in Dataset Center…`），补 zh_CN 译文后复跑 `.ts` 哈希零变化（幂等），`test_i18n` 全绿（含 `删除类别` 表头断言）。**未执行**：真实桌面点击三键/chip 菜单/表头 tooltip、真实多数据集体感、`black`/`flake8`（环境未安装）。
- RF-DETR 高级设置对齐（2026-12-12）：高级区改为 YOLO 同款“标题+折叠按钮+分组”（Training Strategy：EMA/TensorBoard；Model：Backbone/Resume）；训练组新增 Early stopping patience（默认 100、范围 1–100000），进入 args/settings 并校验；菜单顺序改为 Ultralytics → RF-DETR → 显示训练窗口。 `tests/test_auto_training/test_rfdetr_dialog.py` 8 passed；`tests/test_auto_training + tests/test_i18n` 223 passed / 2 failed（既有基线）。
- YOLO 崩溃修复（2026-12-09）：状态栏 `Training: %1/%2` 误用 Python `%` → `.replace`；`append_log`/`_on_metrics` 增加线程检查与 QueuedConnection 转主线程，避免跨线程写 `QTextDocument`。新增 2 条用例（子线程日志、占位符文案）；`test_training_window` 14 passed；全量 **361 passed / 3 failed / 1 skipped**（2 条既有基线 + 字号棘轮 136→140，4 处新增来自其他模块，待用户确认）。
- T22 顶层窗口修正的验证（2026-12-05）：`TrainingWindow` 改为 `QWidget` 顶层窗口（`parent=None`，flags 含 `WindowMinMaxButtonsHint`/`WindowCloseButtonHint`），原先 `self.parent()` 依赖改为 `self.host`；`test_training_windows.py` **5 passed**（含“真正顶层窗口”断言），全量 `test_auto_training` **200 passed / 2 failed**（既有基线）。**未执行**：Windows 任务栏/最小化/最大栏目视。
- T22 后台训练的验证（2026-12-05，本机 DSH 沙箱 + 同一 shim）：训练窗口改为顶层任务栏窗口（`Qt.Window` + `WA_DeleteOnClose=False`），训练中关窗=隐藏不停止；主窗状态栏显示“训练中 N/M + 停止”；菜单“显示训练窗口”恢复；应用退出统一确认（RF-DETR 也覆盖）。`test_training_window` 12 passed（含新增关窗隐藏、退出确认两条）；全量 **345 passed / 2 failed / 1 skipped**（既有基线）。**未执行**：真实 Windows 任务栏/最小化/状态栏目视。
- 折线图交互/数据来源审计（2026-12-05，本机 DSH 沙箱 + 同一 shim）：`LineChart` 补 epoch 横轴刻度与 hover（最近点竖线 + 数值框，自绘）；`_epoch_label` 用例通过；`test_charts + test_auto_training + test_i18n` **225 passed / 2 failed**（既有基线）。审计结论：Ultralytics 训练前把数据库物化为标准 YOLO 目录（`build_database_training_view`），RF-DETR 直接取 `.db` 所在目录、不会物化（缺口）；数据库物化目录按 `(uuid, task_type)` 固定，指纹变化会 `rmtree`，并行训练前需改为每会话独立目录。
- 早停/停止进度语义的验证（2026-12-05，本机 DSH 沙箱 + 同一 shim）：`finish_training()` 早停停真实 epoch（警告色、状态“提前结束 N/M”）、正常跑完 100%、手动停止“已停止 N/M”；2 条新用例通过；全量 **344 passed / 2 failed / 1 skipped**（既有基线）。
- 训练监控修正的验证（2026-12-05，本机 DSH 沙箱 + 同一 shim）：同 epoch 合并/`latest_value`、进度条（指标 + 日志兜底）、开始按钮门控 3 组新用例通过；`test_auto_training + test_i18n + test_dataset_db + test_settings + test_font_tokens` **342 passed / 2 failed / 1 skipped**（既有基线）。**未执行**：真实 RF-DETR 复测（`Epoch N/M` 解析需在用户环境确认）。
- 训练壳一致性修复的验证（2026-12-04，本机 DSH 沙箱 + 同一 shim）：`test_training_windows.py` **3 passed**（两窗同壳、环境组只在配置页、YOLO 在 zh_CN 下显示中文 tab/按钮）；`test_auto_training + test_i18n + test_dataset_db + test_settings + test_font_tokens` **339 passed / 2 failed / 1 skipped**（既有基线）。**未执行**：真实桌面目视（配置页顶部环境组与滚动区布局）。
- T19 的验证（2026-12-04，本机 DSH 沙箱 + 同一 shim）：`test_metrics.py` **5 passed**、`test_metrics_panel.py` **5 passed**（KPI/图表、日志过滤、错误置顶、results.csv 行解析），`test_training_window.py` 新增指标信号用例；`test_auto_training + test_i18n + test_dataset_db + test_settings + test_font_tokens` **336 passed / 2 failed / 1 skipped**（既有基线）。**未执行**：真实 YOLO/RF-DETR 训练曲线目视；TensorBoard tag 映射需在用户环境冒烟后微调。
- T18 2b-2 的验证（2026-12-04，本机 DSH 沙箱 + 同一 shim）：Ultralytics 拆为
  `ultralytics_page.py`（1375 行）+ `ultralytics_controller.py`（881 行），
  `ultralytics_dialog.py` 缩为 32 行工厂；`test_dialog + test_dataset + test_rfdetr_dialog`
  **54 passed**；`test_auto_training` **180 passed / 2 failed**；`+ test_i18n`
  **198 passed / 2 failed**（既有基线）。**未执行**：真实桌面目视、真实训练/导出/注册链路、
  多格式导出选择器（暂以 ONNX 默认）。
- T18 2b-1 的验证（2026-12-04，本机 DSH 沙箱 + 同一 shim）：Ultralytics 窗口 tab 可点击、向导按钮删除、底部动作条与数据页训练图预览落地；`test_dialog.py` **35 passed**；`test_auto_training + test_i18n + test_dataset_db + test_font_tokens + test_settings` **325 passed / 2 failed / 1 skipped**（既有基线）。**未执行**：真实桌面目视。
- T18 2a 的验证（2026-12-04，本机 DSH 沙箱 + 同一 shim）：壳动作条/预设/预览落地；`test_training_window.py` **11 passed**（新增配置预设往返、预览可选、无预览三条）；`test_auto_training + test_i18n + test_dataset_db + test_font_tokens` **276 passed / 2 failed**（既有基线）。**未执行**：真实桌面目视（动作条布局、缩略图清晰度）。
- T17 Phase 1 的验证（2026-12-04，本机 DSH 沙箱 + 同一 shim）：`test_training_window.py` **8 passed**（tabs、设置恢复/保存、校验拦截、外部解释器、停止/关闭、探测状态、导出注册）；`test_rfdetr_dialog.py` **7 passed**（页面默认分割/步长、collect_args、无数据集拦截、data.yaml 父目录、0 基注册、页面可独立构造）；`test_auto_training + test_i18n + test_dataset_db + test_font_tokens` **273 passed / 2 failed**（既有基线）。**未执行**：真实桌面目视、rfdetr 环境下的探测与训练。
- RF-DETR 导出注册的验证（2026-12-02，本机 DSH 沙箱 + 同一 shim）：`test_rfdetr_export.py` **6 passed**（合并/排除、0 基 classes、类型、相对 model_path、空类别/缺文件报错）；`test_rfdetr_dialog.py` **6 passed**（含导出后注册调用）；`test_auto_training + test_i18n + test_dataset_db + test_font_tokens` **265 passed / 2 failed**（既有基线）。**未执行**：真实 rfdetr 训练→导出→自动标注推理全链路（本机无 torch/rfdetr）。
- RF-DETR 训练窗口的验证（2026-12-02，本机 DSH 沙箱 + 同一 shim）：`test_rfdetr_dialog.py` **5 passed**（三 tab、默认分割、切检测后步长 32、`collect_train_args`、无数据集拒绝启动、data.yaml 父目录）；`test_auto_training + test_i18n + test_dataset_db + test_font_tokens` **258 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）；i18n **18 passed**（qm 3020 条全完成）。**未执行**：真实桌面目视、真实 rfdetr 训练/导出、导出后自动标注注册。
- RF-DETR 执行层的验证（2026-12-02，本机 DSH 沙箱 + 同一 shim）：`test_rfdetr.py` **11 passed**（档位步长、参数校验、CPU+auto 拒绝、任务/档位不匹配、数据根与 worker 脚本、命令走 `rfdetr-worker`、worker 未知动作与缺依赖探测）；CLI 实测 `python -m anylabeling.app … rfdetr-worker --payload probe.json` 输出 `environment_error: PyTorch 不可用`（本机未装 torch）。`test_auto_training` 157 passed / 2 failed；`test_dataset_db + test_i18n + test_models` 263 passed / 1 failed（均既有基线）。**未执行**：真实 rfdetr 环境下的 probe/train/export。
- D2 第二批的验证（2026-12-02，本机 DSH 沙箱 + 同一 shim）：`services/training/runtime/environment.py` 承接解释器/`Env`、payload、worker 命令、环境变量、探针、进程树、事件解析；Ultralytics 绑定层 362→约 110 行；`test_environment.py` 9 处 monkeypatch 改指 runtime；`test_auto_training + test_dataset_db + test_i18n + test_models`：**409 passed / 3 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序、Windows 符号链接权限）。**未执行**：冻结包下的 `training-worker` 探针分支、真实外部解释器探针、真实训练/停止。
- T15 的验证（2026-12-02，本机 DSH 沙箱 + 同一 shim）：`services/models/artifacts.py` 承接续传/标记/隔离，`model.py` 699→482 行改用它且保留原公开名；`resolve_training_model_path()` 的 URL 走本进程续传（`<trainer>/weights`）、裸 `.pt` 名查缓存后回退 Ultralytics、本地路径拒绝空文件。`tests/test_models/test_artifacts.py` **9 passed**（206 续传、服务器忽略 Range 重启、未完成保留 `.part`、取消丢弃、标记失效、隔离、Content-Range 解析）；`test_auto_training + test_dataset_db + test_i18n + test_models`：**409 passed / 3 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序、Windows 符号链接权限）。**未执行**：真实断网续传、真实训练基座下载。
- 2026-12-02 的数据页兼容层移除验证（本机 DSH 沙箱 + 同一 shim）：`test_dialog.py` 102 处 `dialog.<数据页属性>` 改为 `dialog.dataset_panel.*`，删除 `_DATA_PAGE_ALIASES`、25 个委托方法与 4 个代理属性；`_prepare_to_close` 改调 `panel.clear_cache()/close_source()`（保留原 `getattr` 写法会静默跳过关库，且 AttributeError 在 Qt 槽内会让 PyQt6 直接 fail-fast，单测曾以 0xC0000409 退出）。`tests/test_auto_training + test_i18n + test_dataset_db`：**233 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）。**未执行**：真实桌面打开/关闭训练窗口。
- 2026-12-02 的清理与导出拆分验证（本机 DSH 沙箱 + 同一 shim）：逐项确认 12 个符号无生产调用方后删除（`create_yolo_dataset`/`is_prepared_dataset`/`format_classes_display`/`parse_string_to_digit_list`/`_link_or_copy_image`/`validate_classes`/`validate_data_file`/`validate_task_requirements`/`get_label_infos`/`get_task_valid_images`/`get_statistics_table_data` + 4 个失效常量），`test_dataset.py` 同步删除 7 个用例（含 1 条既有基线失败）；`create_auto_labeling_config()` 及助手移到 `export_auto_labeling.py`，`exporter.py` 692→514 行。尝试把 worker 的导出动作拆到 `export_worker.py` 时，`test_standalone_probe_reports_structured_result_without_site_packages` 直接以脚本执行 `worker.py` 并失败（脚本模式无包上下文），因此**回退 worker 拆分**并保留自包含脚本，导出/训练分界放在父进程侧。`tests/test_auto_training + test_dataset_db + test_i18n`：**233 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）。**未执行**：真实桌面导出一次模型、真实外部训练环境执行 worker（本机无 GUI/训练环境）。
- P2 的定向验证（2026-12-01，本机 DSH 沙箱 + `temporary/p1a/shim/sitecustomize.py`）：`UltralyticsDialog` 的数据页（47 个方法、约 1.3k 行）整体搬到 `DatasetPanel`，删除后对话框从 3857 行降到约 2.6k 行；面板新增 `path_resolver` 注入（Ultralytics 传 `resolve_prepared_dataset`）与 `log_message` 信号（合并/排除写训练日志），不再 import `services/auto_training/*`。`tests/test_auto_training/test_dataset_panel.py` **3 passed**（YAML 数据集概览/映射、缺库提示、`path_resolver` 被调用）；`tests/test_i18n + test_auto_training + test_dataset_db`：**240 passed / 3 failed**（3 条为 §13.1 既有基线）；`test_utils/test_formats_yolo + test_yolo_import + test_upload` **30 passed**。翻译：新增 `DatasetPanel` 上下文（91 条从 `UltralyticsDialog` 按源文本恢复），四语言 `.ts` 2972 条，zh/en 0 未翻译、ja/ko 456 条未翻译（与基线相同），生成器连跑两次哈希一致。**未执行**：真实桌面点击“数据”页（本机无 GUI 会话）。
- P1b 的定向验证（2026-12-01，本机 DSH 沙箱 + `temporary/p1a/shim/sitecustomize.py`）：新增 `services/formats/`（`yolo.py` 的 `names_from_data`/`read_dataset_names`/`resolve_root`/`split_dirs`/`resolve_dir`/`find_dataset_yaml(depth=)`/`label_path_for`/`iter_images`，`yaml_io.py` 承接原 `training/dataset/io.py`），上传、数据库导入、训练统计三处改为调用它；`services/dataset/yolo_dataset.py` 删除私有 `_names`/`_resolve_dir`/`find_dataset_yaml` 与 split 解析，`read_yolo_dataset()` 语义不变（仍只接受目录直接子级 `data.yaml`、仍拒绝 Pose）；`yolo_import.py` 删除 `_sort_name_keys` 与自带 YAML 解析。`tests/test_utils/test_formats_yolo.py` **6 passed**；`tests/test_utils/test_upload.py + test_yolo_import.py + test_formats_yolo.py` **30 passed**；`tests/test_utils/test_formats_yolo.py + test_yolo_import.py + tests/test_dataset_db/test_yolo_dataset.py + tests/test_auto_training + tests/test_i18n` **197 passed / 3 failed**（3 条为 §13.1 既有基线）。**未执行**：真实桌面走“上传 → YOLO”与“文件 → 打开 YOLO 数据集”菜单（本机无 GUI 会话）。
- P1a 的定向验证（2026-12-01，本机 DSH 沙箱 + `temporary/p1a/shim/sitecustomize.py` 的 `os.mkdir` 兼容 shim，同 fork.63 记录的环境限制）：训练数据层下沉到 `services/training/dataset/`（契约 `contract.py`、YAML `io.py`、`readers/{yolo,database}.py`、`breakdown.py`、`view.py`、门面 `source.py`），`services/auto_training/ultralytics/` 只保留执行层（配置/worker/启动/导出/设置 JSON）；`style.py` 归位到 `views/training/widgets/ultralytics_widgets/`；`services/dataset/yolo_dataset.py` 去掉对训练层的反向依赖（导入建库后不再调用 `clear_cache()`，改由快照签名包含 `xanylabeling.db` 的 mtime 失效）。`tests/test_auto_training + test_dataset_db + test_i18n`：**237 passed / 3 failed**（3 条为 §13.1 既有基线：正则 `match` 转义、`~` 展开依赖 HOME、静默进程停止时序；fork.71 同口径基线 233 passed / 3 failed，本批 +4 为新增 `test_dataset_source.py`）。**未执行**：真实桌面点击训练窗口（本机无 GUI 会话）。
- fork.79 的定向验证（2026-12-01）：模型文件三方法拆分与断点续传 10 条用例通过（Range/If-Range 续传、服务端忽略 Range 时重下、字节不足保留 `.part`、取消丢弃、`.corrupt` 隔离与成功后清理、本地模型校验失败不下载）；`tests/test_models + tests/test_auto_labeling + tests/test_i18n`：**272 passed / 4 failed**，失败项为既有环境问题（符号链接需管理员权限 ×2、`remote_server` 目录权限 ×2），已在未改动的 HEAD 上复现。顺带修复：`Model` 里两处 `raise <翻译字符串>` 会抛 `TypeError: exceptions must derive from BaseException`，改为 `FileNotFoundError`/`RuntimeError`。
- fork.82 的定向验证（2026-12-02，离屏 + 真实主题）：训练样式函数在 1.0/1.25/1.375 三档下实测字号——高级选项 10/12/14、表格项 13/16/18、表头 12/15/16、日志 11/14/15、状态行 14/18/19；`DatasetPanel()` 实际构造两档：提示标签 `font-size: 11px` → `15px`、字体度量 14 → 19 px、面板尺寸不变；全仓 `font-size: Npx` 字面量 151 → 136，训练目录 0 处；`test_font_tokens + test_frameless_window` **26 tests OK**（含新增“训练目录 0 处字面量”断言）。**未执行**：`tests/test_auto_training` 的 pytest 用例（沙箱无法运行 pytest）、真实桌面目视。
- fork.81 的定向验证（2026-12-02，真实启动链路：`init_theme("dark")` + `Fusion` + `app.setStyleSheet(get_app_stylesheet())` + `MainWindow`）：fork.80 在 2560×1440（scale 1.375）下菜单栏几何正常但**绘制像素为 0**（`QMenuBar` 需要 33 px、标题栏固定 30 px，菜单项矩形被压成零高）；fork.81 后同一窗口标题栏 41 px、菜单栏 hint 37 px、绘制像素 1362。三档尺寸（1400×900 scale 1.0、2560×1440、2580×1460）逐项核对：标题/菜单/工具栏/芯片/浮层字体高度 15/21 px 一致；标题图标 16/22 px、窗口按钮 42×30 / 58×41、全屏按钮 30×24 / 41×33、侧栏开关 26×26 / 36×36、工具栏按钮 81×53 / 88×60 同步缩放。设置对话框 1.0 倍页标题 15 px、放大后重开缓存对话框 21 px（`apply_ui_scale()` 契约）。`python -m unittest`（frameless_window + font_tokens + operator_gate + toolbar_layout + brush_mode）**45 tests OK**；新增棘轮测试基线 151 处硬编码字号。**未执行**：真实桌面目视截图对比、pytest 全量、其余 151 处字号逐项迁移。
- fork.80 的定向验证（2026-12-02，离屏真实 `MainWindow`）：尺度 1.0/1.25 下逐项测量标题文本、菜单栏、工具栏、工具按钮、算子芯片、登录按钮、浏览浮层、状态栏文档标签与 `QMenu` 弹出菜单，全部同为 9pt/12px 或 11.25pt/15px（修复前标题/菜单为 12px、工具栏为 15px）；窗口在 2400×1300 与 1400×900 之间来回缩放后仍一致，标题图标 16→20px、工具栏图标 18→22px 同步缩放；运行时改字体族的钩子把 app/标题/菜单/工具栏/芯片统一为 13pt。`tests/test_widgets/test_frameless_window + test_operator_gate + test_toolbar_layout + test_label_widget_brush_mode` **40 tests OK**（含顺带补齐的 T8 重构 mock 缺口 `_apply_operator_gate`）。**未执行**：真实桌面目视截图对比、pytest 全量（沙箱仍限制 pytest 临时目录）。
- fork.84 的定向验证（2026-12-04，离屏 + 导入计时）：`MainWindow` 导入 **2.397 s → 1.017 s**；导入后 `openai not in sys.modules`，`chatbot_dialog` 冒烟导入通过且 OpenAI 未加载。`tests/test_settings/test_dialog_layout.py` **16 passed**（新增工具栏 checkbox 样式断言）；`tests/test_i18n` **17 passed / 1 error**（`test_scanner_resolves_dynamic_translation_patterns` 因本机沙箱对 `temporary/runs/.../fixtures/pytest-of-Gingam` 的权限错误，未进入用例）；`QTranslator` 加载当前 `zh_CN.qm` 抽查数据集中心/菜单文案为中文。**未执行**：重新打包 exe 后的冷启动计时、真实 Windows 桌面浅/深色目视、数据集中心 exe 内点击；当前环境没有 PyInstaller 且未重新打包；PyInstaller onefile 解压段仍是主要启动成本。
- fork.78 的定向验证（2026-12-01）：模型校验缓存 6 条用例通过（标记写入/命中、大小或 mtime 变化失效、文件删除失效、失败不写标记、`use_cache=False` 强制校验）；`tests/test_auto_labeling` 98 passed / 3 failed，失败项为既有环境问题（符号链接需要管理员权限、remote_server 目录权限），已用 `git stash` 在未改动的 HEAD 上复现。
- fork.76 的定向验证（2026-12-01，离屏）：探针复现“宿主先按 `No dataset` 定宽 153 px、`set_dataset` 后仍是 153 px”的中间省略；修复后宽度随文本增长到 288 px、文本完整。环形图角度纯函数与数据中心集成用例通过；`test_charts.py` 7 passed、`test_dataset_center.py` 6 passed、`test_dataset_chip.py` 7 passed。`.ts` 2969 条，zh/en 0 未翻译。
- fork.75 的定向验证（2026-12-01，离屏）：回收站对话框选中一行后`preview.pixmap()` 非空、信息区含 `images/a.png` 与 `Train`；文件缺失时提示“missing”。`test_trash_dialog.py` **3 passed**；`test_dataset_center.py` **6 passed**（概览图表、组合框、滚轮切换、回收站按钮）；`.ts` 2968 条，zh/en 0 未翻译。整轮 `test_i18n + test_widgets + test_auto_training + test_dataset_db`：**348 passed / 4 failed**（3 条既有基线 + 计时抖动）。
- fork.74 的定向验证（2026-12-01，离屏）：数据集 chip 在 460 px 时完整显示、缩到 150 px 时改为“前缀 + …”且 tooltip 保留完整路径；数据中心路径列安装`ElideMiddleDelegate` 且 tooltip 为完整路径。`test_dataset_chip.py` **6 passed**、`test_dataset_center.py` **5 passed**；`test_widgets + test_auto_training + test_dataset_db + test_i18n`：**344 passed / 4 failed**（3 条既有基线 + 计时抖动）。
- fork.73 的定向验证（2026-12-01，离屏）：数据中心“分布”页在`选中→表格/图表切换` 后栈页索引变化、图表行数与类别一致；训练窗口`class_view_switch` 切换栈页 0↔1、图表行来自 `split_bar_rows()`；`test_widgets + test_auto_training + test_dataset_db + test_i18n`：**343 passed / 4 failed**（3 条既有基线 + `test_brightness_contrast_updates_are_throttled` 计时抖动，已在未改动的 HEAD 复现）。`.ts` 2950 条，zh/en 0 未翻译。
- fork.72 的定向验证（2026-12-01，离屏）：数据集 chip 对 18 字中文名不再截断，超长名按 460 px 省略且 tooltip 保留完整路径；`test_dataset_chip.py` **5 passed**。
- fork.71 的定向验证（2026-12-01，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：默认数据源为库；无可达库时回退 yaml 并给出原因；选库下拉按数据集中心填充（缺失态标记、末项浏览）；类别×标签在 22 张亮场图/7 张有对象时给出`(无对象图)=15`、footer `22`，只有背景图的标签也保留列。`tests/test_auto_training + test_dataset_db + test_i18n`：**233 passed / 3 failed**（3 条为既有基线）。`.ts` 2942 条，zh/en 0 未翻译。**未执行**：真实桌面交互。
- fork.70 的定向验证（2026-11-30，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：类别分布 4 档指标（对象/图片/占该划分/占该类别）与 `(无对象图)` 行；合计行取真实总量（多类别图片不重复计入）；类别×标签二维 `bolt=[2,1] nut=[1,0]`、列尾`全部标签=[2,1]`，切“占该类别”为 `100.0%/50.0%`，行列互换后表头 `Tag | bolt | nut`；标签列 35 个时默认显示 30 并提示“5 more”，勾选后全列。`tests/test_auto_training + test_dataset_db + test_i18n`：**228 passed / 3 failed**（3 条为既有基线）。`.ts` 2938 条，zh/en 0 未翻译。**未执行**：真实桌面交互。
- fork.69 的定向验证（2026-11-30，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：库模式 5 个 tab（概览/类别分布/标签分布/类别×标签/类别映射）；合成库 3 图 4 对象，类别矩阵 `bolt=[2,0,0,0]`、标签矩阵 `blur=[2,0,0,0]`、类别×标签 `bolt/blur=100.0% / bolt/defect=50.0% / nut/blur=50.0%`；`get_training_args()` 产出 `views/detect/db_*/data.yaml`（`nc: 2`）、`labels/train/{a,b}.txt`、`source.json`；改一条标注后指纹变化会重建，未改则复用；缺图抛错并给出文件名。`tests/test_auto_training + test_dataset_db + test_i18n`：**222 passed / 3 failed**（3 条为既有基线）。`.ts` 2930 条，zh/en 0 未翻译。**未执行**：真实桌面跑通一次训练。
- fork.68 的定向验证（2026-11-30，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：“数据”页 4 个 tab；类别×划分矩阵在合成数据集上为 `bolt=[2,1,0,0]` 合计 3、列合计 `train=5/val=3/total=8`，`提示` 列给出 `Test = 0`；切到“占比”后为 `40.0% / 33.3% / 37.5%`、合计行 `100.0%`；无库时标签页给出来源提示与 `Unavailable`，有库（`tag_split_counts()`）时矩阵为 `blur=[3,1,0,0]` 合计 4、列合计 5。`tests/test_auto_training + test_dataset_db + test_i18n`：**209 passed / 3 failed**（3 条为既有基线）；新增 `test_dataset_breakdown.py` 10 条、`test_repository.py` 新增 2 条、`test_dialog.py` 新增 2 条、`test_dataset_view.py` 1 条断言扩展。`.ts` 2912 条，zh/en 0 未翻译。**未执行**：真实桌面查看矩阵列宽与滚动。

- fork.66 的定向验证（2026-11-26，本机 DSH 沙箱 + 同一 `sitecustomize` shim）：新增 `services/dataset/yolo_dataset.py` 与 `File → Open YOLO Dataset…`（`FileSession.open_yolo_dataset()`）。合成数据集实测：`data.yaml` 同目录生成 `xanylabeling.db`，3 张图 / 5 个对象 / 2 类别，`splits={train:2,val:1}`，类别顺序 `[bolt,nut]`、对象数 `{bolt:2,nut:3}`，`images/train` 行的 `split=train`，矩形 4 点；重复导入 `images=0/skipped=3`（幂等）；`images/none` 目录写成 `none` 划分；缺标签文件只计 `missing_labels`；Pose（`kpt_shape`）被明确拒绝；`task` 非法值抛 `ValueError`。`tests/test_dataset_db/test_yolo_dataset.py` **11 passed**；`tests/test_dataset_db + test_i18n + test_auto_training` **195 passed / 3 failed**（3 条为既有基线）；`.ts` 2904 条，zh/en 0 未翻译。**未执行**：真实桌面走“打开 YOLO 数据集”菜单与任务类型对话框。

| 测试包 | 基线 | 重构后 | 失败集合 |
|---|---|---|---|
| `tests/test_labeling` | 214 passed / 6 failed / 51 subtests | 214 passed / 6 failed / 51 subtests | 相同 |
| `tests/test_canvas` | 307 passed / 6 failed / 89 subtests | 307 passed / 6 failed / 89 subtests | 相同 |
| `tests/test_auto_labeling` | 74 passed / 3 failed | 74 passed / 3 failed | 相同 |
| `tests/test_auto_training` | 82 passed / 3 failed | 82 passed / 3 failed | 相同 |
| `tests/test_auto_training`（fork.63 后） | — | 105 passed / 3 failed | 仍为上述 3 条 |
| `tests/test_settings` | 48 passed / 1 skipped | 48 passed / 1 skipped | 相同 |
| `tests/test_utils` | 162 passed / 121 subtests | 162 passed / 121 subtests | 相同 |
| `tests/test_widgets` | 73 passed | 72 passed / 1 failed（`test_brightness_contrast_updates_are_throttled`，单跑 3 次 1 失败 2 通过，属计时抖动，未改该类） | 仅该 flaky 用例 |
| `tests/test_ppocr` | 35 passed | 35 passed | 相同 |
| `tests/test_identity` | 19 passed / 3 subtests | 19 passed / 3 subtests | 相同 |
| `tests/test_config` | 4 passed | 4 passed | 相同 |
| `tests/test_updates` | 53 passed / 21 skipped | 53 passed / 21 skipped | 相同 |
| `tests/test_pointcloud`（全量） | 无汇总：本机基线即卡住（进程无 CPU 进展，40 分钟后终止） | 未重跑全量 | 无法对比 |
| `tests/test_pointcloud/test_integration.py`（唯一直接引用 `LabelingWidget`） | 10 passed / 4 subtests（单独运行） | 10 passed / 4 subtests | 相同 |

- 未逐行阅读全部模型算法、OpenGL/相机投影、PPOCR 富文本编辑器及第三方库，按计划只覆盖公共接口；
- 动态注册、条件导入和实际导入顺序可能不完整；本批复核了 T8 涉及的模块及其直接依赖，没有重新执行全项目逐行分析；
- T8 当时未重跑全项目引用排名；2026-12-29 已按 fork.137 HEAD 重算源码/测试引用次数（§8.1），但未逐行重新分析全项目；
- `black`/`flake8`/`pre-commit` 在本机环境未安装（按协作规则未自行安装），**格式与 lint 未执行**；提交前只做了等价性自检（`symtable` 未定义名/未使用导入检查、`compileall`、离屏冒烟、结构快照）；
- fork.20 的 SAM 编码锁验证：真实 ViT-L 模型两路并发峰值由 10.55 GB 降到 5.42 GB（串行 22.3s）；输出视图钉住 arena 的修复用小型 ONNX 探针验证（保留副本时连续运行 RSS 平直，保留 ORT 视图时每次 +arena）；`tests/test_models/test_sam_encoder_lock.py` 6 passed；`tests/test_models`+`tests/test_auto_labeling` 的 4 个失败（符号链接权限/沙箱权限）在基线工作树同样存在。真实 ViT-L 的“逐图缓存后回落到基线”复测因用户旧应用占用约 8.8 GB、提交内存只剩约 3 GB 而未在本轮执行，需重启应用后验证。
- README 和全部注释未逐项核对。
- fork.85 的定向验证（2026-12-05，本机 DSH 沙箱；pytest 临时目录在 workspace-write 下不可用，本批在完全权限下运行，只写仓库 `temporary/`）：`tests/test_dataset_db` + `tests/test_auto_training/test_db_dataset.py` + `tests/test_labeling/{test_label_manager,test_label_dialog,test_label_dialog_categories}.py` + `tests/test_i18n` + `tests/test_utils/test_upload.py` **168 passed**；新增 schema v2→v3 迁移、类别状态/使用计数/删除约束、合并保留源状态、类别页状态列与批量操作、对象编辑状态列/禁用/补全过滤/手打校验、训练快照状态、i18n 守卫等用例。分组全量：`test_dataset_db + test_auto_training + test_labeling` **563 passed / 11 failed**；`test_settings + test_utils + test_widgets + test_canvas + test_identity` **707 passed / 7 failed / 1 skipped**。所有失败均已在 HEAD worktree（`temporary/worktree-check`，`58f7370`）逐条复跑确认是既有基线失败（文件表 DB 测试债 4、`SimpleNamespace` 桩 2、上传属性 1、auto_training 环境/计时 2 等），本批未新增失败；期间修掉一条本批引入的回归（导出预检对 `Mock` 仓储调用 `len()`，已加类型守卫并复跑通过）。**注意**：训练窗口测试的共享设置文件 `C:\Users\<user>\xanylabeling_data\trainer\ultralytics\settings.json` 会被用例写入临时数据集路径，导致后续运行误加载；本批已清除该残留，属既有测试隔离问题。**未执行**：真实桌面点击/中文输入法观感、真实数据集导出/训练、打包与全量回归。
- fork.86 的定向验证（2026-12-07，本机 DSH 沙箱；同 fork.85 需完全权限运行 pytest）：`tests/test_dataset_db` + `test_labeling/{test_label_manager,test_label_dialog,test_label_dialog_categories}.py` + `test_auto_training/test_db_dataset.py` + `test_i18n` **168 passed**（新增：确认后连对象删除并清空回收站对象、取消不删除、数字序号高亮/回车填名/越界不可接受/不可分配/顺序变化、`apply_categories` 写入序号顺序与无库清空）。分组全量 `test_dataset_db + test_auto_training + test_labeling` **572 passed / 11 failed**，失败集合与 fork.85 的 HEAD 基线逐条一致（既有测试债/环境/计时），本批未新增失败。离屏真实按键顺序验证“输入 10 → 提示 → 回车填 `cls10`、补全模型恢复”；`python -m py_compile` 与 `git diff --check` 通过。**未执行**：真实桌面中文输入法下的数字/补全交互、真实数据集批量删除后的统计/导出复核。
- fork.87 的定向验证（2026-12-07，本机 DSH 沙箱；完全权限运行 pytest）：`tests/test_utils/test_export.py` + `test_labeling/{test_label_manager,test_label_dialog,test_label_dialog_categories}.py` + `tests/test_dataset_db` + `tests/test_i18n` **197 passed**（新增：seg 模式下矩形/polygon 转换、数据库数据源优先于 JSON、无库返回 None、数据库顺序忽略 Sort Labels、新增类别追加不重排）。分组全量 `test_dataset_db + test_auto_training + test_labeling + test_utils/test_export.py + test_i18n` **632 passed / 11 failed**，失败集合与 HEAD 基线逐条一致（既有测试债/环境/计时），本批未新增失败。用用户提供的 `xanylabeling.db`（schema v2、30 图、6 图有对象、6 rectangle + 1 polygon）只读复现：修复前 seg 导出全空，修复后 6 个 txt 均非空，矩形输出 4 点（每行 9 段）、polygon 正常；只读 v2 库的 `category_counts()` 回退 `enabled` 成功。`py_compile` 与 `git diff --check` 通过。**未执行**：真实桌面触发完整导出对话框、hbb/obb/pose 全格式真实数据集复核、打包。
- fork.91 的定向验证（2026-12-07，本机 DSH 沙箱；完全权限运行 pytest）：对象编辑相关测试 **84 passed**（新增候选弹窗、Tab/Shift+Tab 循环、禁用类别跳过、ID 与类别顺序一致、无 DB 顺序不显示 ID、delegate 宽度）。分组全量 `test_dataset_db + test_auto_training + test_labeling + test_utils + test_i18n` **855 passed / 11 failed**，失败集合与 HEAD 基线逐条一致，本批未新增失败。离屏真实按键验证“输入 black → 3 个候选 → Tab/Shift+Tab 循环；数字序号 Tab 仍优先”；`py_compile` 与 `git diff --check` 通过。**未执行**：真实桌面中文输入法下的 Tab/候选弹窗交互、打包。
- fork.92 的定向验证（2026-12-08，本机 DSH 沙箱；完全权限运行 pytest）：新增 4 例（打开数据集自动登记 platform.db、批量回收站移动且活动列表/`image_summaries()` 排除、repository 切换无 invalidate 也重建类别、JSON labels 清除顺序/ID）通过；`test_ui_adapter + test_label_manager + test_label_dialog + test_label_dialog_categories + test_i18n` **91 passed**。分组全量 `test_dataset_db + test_auto_training + test_labeling + test_utils + test_i18n` **858 passed / 12 failed**，失败集中在训练环境/计时、文件表 JSON 旧用例、SimpleNamespace 桩等；这些用例不在本批改动路径内，未逐条在干净 HEAD worktree 复跑。`tests/conftest.py` 新增 autouse 隔离，避免 UI 测试把临时数据集写进机器级 `platform.db`。**未执行**：真实桌面右键回收站/恢复点击、真实平台库跨机器迁移、打包。
- fork.89 的定向验证（2026-12-07，本机 DSH 沙箱）：`app.py`、`dataset_center.py` AST 解析通过；源码 `python anylabeling/app.py version` 输出 `4.3.2+fork.89`；用抛 `RuntimeError` 的假 `RegistryStore` 构造 `DatasetCenterWindow`，窗口正常创建并显示错误提示，不再让异常冒泡；`tests/test_settings/test_dialog_layout.py + tests/test_i18n` **33 passed / 1 环境错误**（`test_scanner_resolves_dynamic_translation_patterns` 因沙箱 `temporary/runs/.../fixtures` 权限错误未进入用例）。**未执行**：重新打包后的 onedir/安装包、真实 Dataset Center 点击、断开 UNC 的 GUI 回归、完整 `build_executable.sh win-cpu-installer`（当前机器缺 Inno Setup；脚本 `bash -n` 也受 MSYS 沙箱限制）。
- fork.88 的定向验证（2026-12-07，本机 DSH 沙箱；完全权限运行 pytest）：`tests/test_utils` + `tests/test_i18n` **237 passed**（新增目的地服务 8 例、对话框内联校验/空目录不提示/非空合并/取消 5 例；导出测试改用 `default_dataset_name()` 默认目录）。分组全量 `test_utils + test_dataset_db + test_auto_training + test_labeling + test_i18n` **812 passed / 11 failed**，失败集合与 HEAD 基线逐条一致，本批未新增失败。离屏渲染新对话框（560×423）布局正常；`py_compile` 与 `git diff --check` 通过。**未执行**：真实桌面点击完整导出流程、Windows 原生“新建文件夹”交互、MASK/PPOCR/VLM 迁移、打包。

本批同时建立了后续文档维护规则：每次代码变化按差异更新本报告，而不是把本报告当作一次性静态快照。

- fork.112 的定向验证（2026-12-25，本机 DSH 沙箱；`PYTHONPATH=temporary/aclshim` 或完全权限运行 pytest）：后端/格式/数据集/评估/i18n/config **231 passed**（`test_formats` 56、`test_dataset_db` 110、`test_evaluation` 23、`test_architecture` 6、`test_i18n` 18、`test_config` 18）；`tests/test_utils` **263 passed / 103 subtests**；Canvas+评估+相关 labeling/settings/widgets 组合 **443 passed / 1 skipped / 1 failed / 92 subtests**（唯一失败为既有分组字体像素 `181 != 141`；`tests/test_canvas` 单独为 346 passed / 1 failed，基线 331/6，5 个 cuboid 失败因新增 `_read_only=False` 修复）；`tests/test_auto_labeling` **102 passed / 3 failed**（符号链接权限 1 + Windows `NamedTemporaryFile` 2，均环境基线）；`tests/test_models` **173 passed / 1 failed**（符号链接权限）；`tests/test_auto_training` **207 passed / 3 failed**（`~` 展开、静默进程停止时序、训练窗口 `export_hint` 可见性基线）；文件导入 UI+runner **10 passed**，`test_import_job*` 18 passed。静态：`services/` 329 文件 0 Qt/0 views；工作树 591 `anylabeling` Python（非生成 590）/223 tests；SCC 5 个/12 文件/最大 3（fork.111 为 6 个/137/120）；`import anylabeling` 与后端 import 不加载 `anylabeling.views*`；`python anylabeling/app.py version` = `4.3.2+fork.112`；`compileall` 通过。**未执行**：真实桌面交互、真实模型推理/训练/导出、打包、`black`/`flake8`；`tests/test_labeling/test_relations.py` 部分用例会触发模态登录框阻塞，未作为结论；完整 `test_labeling` 仍有既有失败。详见 §17。
- fork.113 的定向验证（2026-12-27，T29 Batch 1；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：属性/批处理/Split DB 写穿定向组合（`test_file_table + test_label_widget_attributes + test_annotation_undo + test_relations + test_batch_db_auto_labeling + test_batch_range + test_image_tags + test_classification_flags + test_multitask_batch_ai + test_ui_adapter + test_architecture`）**152 passed / 20 subtests**；追加 `test_auto_labeling + test_i18n + test_check_status + test_label_manager` **164 passed / 3 failed / 6 subtests**，3 条失败均为既有环境基线（Windows symlink 权限 1、`NamedTemporaryFile` 权限 2；`test_auto_labeling` 全量另有同因 3 条）。`python anylabeling/app.py version` 输出 `4.3.2+fork.113`；`git diff --check` 通过。**未执行**：全量 pytest、真实桌面交互、真实导出/训练、打包、`black`/`flake8`。
- fork.114 的定向验证（2026-12-27，T30 外部 CSV 预测评估；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：服务 `test_external_predictions.py + test_metrics.py` **72 passed**；UI `test_external_prediction_panel.py` 17 条、`test_evaluation` 合计 **106 passed**；`tests/test_evaluation + tests/test_architecture` **112 passed**；`tests/test_dataset_db + tests/test_evaluation + tests/test_architecture` **222 passed**；最终 `tests/test_evaluation + tests/test_i18n + tests/test_architecture` **130 passed**；`test_i18n` 单独 **18 passed**；`python anylabeling/app.py version` → `4.3.2+fork.114`；`git diff --check` 通过。**未执行**：全仓 pytest、真实桌面/外部 CSV 样例联调、性能压测、打包、`black`/`flake8`。
- fork.115 的定向验证（2026-12-27，T31 收件箱/导入去向/转移台账；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`test_inbox.py + test_inbox_transfer.py + test_operator_store.py + tests/test_dataset_db` **163 passed**（新用例 31 个）；`test_inbox_flows.py + test_file_dialogs.py` **45 passed**；合并定向 `test_inbox_flows + test_file_dialogs + test_inbox + test_inbox_transfer + test_operator_store + test_evaluation + test_architecture` **210 passed / 3 subtests**；`tests/test_i18n` **18 passed**；`python anylabeling/app.py version` → `4.3.2+fork.115`。UI 代理全量组合 `tests/test_labeling tests/test_widgets tests/test_dataset_db` 为 **659 passed / 7 failed**，7 条经单独复现为 HEAD 既有失败（非本轮模块；见 CHANGELOG）。**未执行**：全仓 pytest、真实桌面鼠标交互、转移大文件/大批量性能、打包、`black`/`flake8`。
- fork.116 的定向验证（2026-12-27，T29 Batch 2 核心 JSON 工作模式退出；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：旧 JSON 测试迁移 + 新增 `test_json_mode_exit.py` 目标清单 **219 passed / 8 subtests**；`tests/test_dataset_db + tests/test_architecture` **147 passed**；`tests/test_labeling` 全量 **397 passed / 5 failed**（5 条既有基线：窗口标题 fake host、视频分类导入、`test_upload_shape_attributes` Windows 权限）；`test_evaluation` **106 passed**；`test_inbox_flows` **38 passed**；`test_widgets/test_file_dialogs + test_canvas/test_navigation` **97 passed**；最终合并复核 `test_annotation_undo + test_relations + test_auto_labeling_finish + test_image_switch + test_check_status + test_label_widget_attributes + test_file_table + test_file_dialogs + test_navigation + test_json_mode_exit + test_dataset_db + test_i18n + test_architecture + test_app_info` **386 passed / 8 subtests**；`python anylabeling/app.py version` → `4.3.2+fork.116`；`git diff --check` 通过。T31 `test_inbox_flows` 与全量 evaluation 同进程合跑时在末尾出现 offscreen Qt `QThreadStorage`/`QPaintDevice` 崩溃（单套/子集 39、106、38 等通过）；全仓 pytest、真实桌面、打包/`black`/`flake8` 未执行。
- fork.117 的定向验证（2026-12-27，T29 Batch 3a 数据管理层 JSON 路径退出；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：最终合并复核 `test_dataset_db + test_file_search + test_dataset_statistics + test_file_meta + test_upload + test_tlabel_upload + test_statistics_table + test_label_manager + test_file_table + test_batch3a_boundaries + test_batch3a_labels + test_architecture + test_i18n + test_app_info` **373 passed / 125 subtests**；`tests/test_evaluation` **106 passed**；代理分项 `tests/test_dataset_db` **142 passed**、目标 label_manager/file_table/batch3a_labels **95 passed**、`test_labeling` 全量 **411 passed / 5 failed**（5 条既有基线：窗口标题 fake host、视频分类导入、`test_upload_shape_attributes` Windows 权限）、完整 `tests/test_utils` **273 passed / 132 subtests**；`python anylabeling/app.py version` → `4.3.2+fork.117`；`git diff --check` 通过。未跑全仓 pytest、真实桌面、打包/`black`/`flake8`；T30/T31 同进程合跑 Qt 崩溃风险仍存在（分套通过）。
- fork.118 的定向验证（2026-12-27，T29 Batch 3b 原 3b/3c 合并：共享工作区/批处理/裁剪/核心 Tools/checked；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：新增/迁移针对性合并 **219 passed**（另 1 条 `test_canvas_adjustment` 节流时序失败，单跑通过）；`test_i18n + test_architecture` **24 passed**；`tests/test_dataset_db + tests/test_auto_labeling` **270 passed / 3 failed**（既有环境基线）；`test_utils + test_settings + test_widgets + test_canvas + test_architecture + test_i18n + test_app_info.py` **833 passed / 1 skipped / 3 failed**（节流时序 + `test_font_tokens` 139>136、`test_canvas/test_groups` 182≠142；后两项在干净 fork.117 工作树以 140>136、181≠141 复现）；`test_config + test_identity + test_formats` **96 passed**；`tests/test_evaluation` **106 passed**；`tests/test_labeling` 全量 **463 passed / 51 subtests / 4 failed**（`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3 既有基线）；合计已完整取得结果的套件 **1768 passed / 10 failed（既有基线/环境）/ 1 skipped**。`python anylabeling/app.py version` → `4.3.2+fork.118`；`git diff --check` 通过。未跑全仓单进程 pytest/真实桌面/打包/`black`/`flake8`；pointcloud/ppocr/updates 组合运行在 26% 进程退出未得 summary；`test_models + test_auto_training` 有同名 `test_rfdetr` 收集冲突。
- fork.119 的定向验证（2026-12-27，T29 Batch 4 导出 DB 化/checked skip 移除/LabelFile 收尾；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_utils + tests/test_formats + tests/test_architecture + tests/test_i18n + tests/test_dataset_db + tests/test_auto_training/{test_dataset_view,test_training_view,test_exporter,test_db_dataset}.py` **609 passed / 132 subtests**；`tests/test_labeling` 全量 **464 passed / 54 subtests / 4 failed**（4 条既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；`tests/test_evaluation` **106 passed**；合计 **1179 passed / 4 failed（既有基线）/ 186 subtests**。分项：converter 目标 140、导出 5 文件 86、`test_utils` 全量 347、cleanup 定向 73、训练 40；`python anylabeling/app.py version` → `4.3.2+fork.119`；`git diff --check` 通过。未跑全仓单进程 pytest/真实桌面/打包/`black`/`flake8`；pointcloud/ppocr/updates 组合运行退出未得 summary；`test_models + test_auto_training` 同名 `test_rfdetr` 收集冲突。
- fork.120 的定向验证（2026-12-27，T32 图级 triage 状态/审计/30 天提醒 + schema v5；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_dataset_db` **203 passed**（triage 42/reminder 11/schema 5/merge 8/inbox_transfer 22/…）；`test_utils + test_formats + test_evaluation` **509 passed / 132 subtests**；`tests/test_labeling` 拆两半 **488 passed / 54 subtests / 4 failed**（4 条既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；单进程全量在本机 28% 挂起，已终止）；核心合并 `test_dataset_db + test_auto_labeling + test_utils + test_formats + test_architecture + test_i18n` **757 passed / 4 failed**（3 条既有环境 + 1 条 architecture 组合顺序依赖；`test_architecture` 单独 6 passed）；`test_widgets` **134 passed / 2 failed**（既有 font/throttle 基线）；`test_auto_training` **228 passed / 3 failed**（既有环境）；`test_i18n + test_architecture` **24 passed**；`python anylabeling/app.py version` → `4.3.2+fork.120`；`git diff --check` 通过。未跑全仓单进程 pytest/真实桌面/打包/`black`/`flake8`。
- fork.121 的定向验证（2026-12-27，T33 训练运行/图片级血缘 + platform.db v4；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_dataset_db + test_identity + test_architecture` **254 passed / 3 subtests**（dataset_db 226 含 `test_training_lineage.py` 23；T31/T32/身份/架构无回归）；`tests/test_auto_training` **217 passed / 3 failed**（既有环境：dialog 数据源/导出提示、environment 用户目录、trainer 进程终止；clean HEAD 37a3c46 worktree 同样失败）；`test_training_window.py`+`test_training_windows.py` 19 passed；`tests/test_labeling` 拆两半 **279 + 233 = 512 passed / 54 subtests / 4 failed**（既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；新增 `test_training_lineage_dialog.py` 23）；`tests/test_auto_labeling` **128 passed / 3 failed**（既有 symlink/`NamedTemporaryFile`）；`test_i18n + test_architecture` **24 passed**；`python anylabeling/app.py version` → `4.3.2+fork.121`；`git diff --check` 通过。未跑真实训练/真实桌面/全仓单进程 pytest/打包/`black`/`flake8`。
- fork.122 的定向验证（2026-12-28，T10 非 YOLO 上传全部 DB 导入；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_dataset_db + test_identity + test_architecture + test_i18n + test_app_info` **297 passed / 3 subtests**（dataset_db 249 含 `test_format_import.py` 23；T31/T32/T33/身份/架构/i18n 无回归）；`tests/test_utils` **396 passed / 132 subtests**（含 `test_label_converter_upload.py` 18、`test_upload.py` 61；既有 converter 41+37 全绿）；`tests/test_labeling` 拆两半（27/26 文件）**283 + 247 = 530 passed / 54 subtests / 4 failed**（既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；新增 `test_non_yolo_upload_db.py` 18；`test_batch3a_boundaries.py` 8）；`tests/test_auto_training` **217 passed / 3 failed**（既有环境）；`python anylabeling/app.py version` → `4.3.2+fork.122`；`git diff --check` 通过。未跑真实桌面模态/大数据集性能/全仓单进程/打包/`black`/`flake8`。
- fork.123 的定向验证（2026-12-28，T21 导出格式选择器 + T29 收尾；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_auto_training` **239 passed / 3 failed**（既有环境：dialog 数据源/导出提示、environment 用户目录、trainer 进程终止；HEAD 同样失败；含 `test_export_selector.py` 22；T33 钩子/窗口回归全过）；`tests/test_labeling` 拆两半 **283 + 247 = 530 passed / 54 subtests / 4 failed**（既有基线 `test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；T29 删除断言/旧配置容错/菜单/快捷键/文件对话框更新通过）；`test_config + tests/test_settings + test_file_dialogs + test_i18n + test_architecture + test_app_info` **105 passed / 1 skipped / 9 subtests**；`test_dataset_db + test_identity + test_utils` **667 passed / 135 subtests**；`app.py version` → `4.3.2+fork.123`；`git diff --check` 通过。未跑真实训练/多格式导出（缺依赖/GPU）/真实桌面/全仓单进程/打包/`black`/`flake8`；点云 cuboids/import 等既有环境基线单列。
- fork.124 的定向验证（2026-12-28，T20 训练配置页分区统一（纯整理）；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_auto_training + tests/test_architecture + tests/test_i18n + tests/test_app_info.py` **276 passed / 3 failed**（既有环境：dialog 数据源/导出提示、environment 用户目录、trainer 进程终止；HEAD 同；含新 `test_config_sections.py` 11、i18n 18、arch 6、app_info）；`test_auto_labeling/test_model_persistence.py` 1 passed；`app.py version` → `4.3.2+fork.124`；`git diff --check`/`py_compile` 通过。未跑真实训练/真实桌面/全仓单进程/打包/`black`/`flake8`；labeling/T10 等未改模块未重跑（上一轮 530/4、667 通过）。
- fork.125 的定向验证（2026-12-28，T27 孔洞导入与并集补齐；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：主验收批（geometry_slit/yolo_codec/label_converter*/format_import/non_yolo_upload_db/union_holes）**212 passed**；合并回归批（`test_formats` 全量、label_converter*、upload、export_db、export_holes、tlabel、`test_dataset_db` 全量、architecture 等）**603 passed / 6 subtests**；`tests/test_labeling` 全量 **539 passed / 4 failed**（既有基线 `test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；HEAD 同）；i18n 补齐后定向批 **276 passed / 6 subtests**；`app.py version` → `4.3.2+fork.125`；`git diff --check` 通过。未跑真实桌面/完整 labeling 单进程/打包/`black`/`flake8`；COCO polygon 数组开缝导入未做（已知边界）。
- fork.126 的定向验证（2026-12-28，T23 训练多会话隔离；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_auto_training` **280 passed / 3 failed**（HEAD 同 3 条既有环境：dialog 数据源/导出提示、environment 用户目录、trainer 进程终止；基线 250/3；新增 30 用例全过、`test_dialog` 多窗口用例通过）；auto_training+architecture+i18n+config+settings **376 passed / 1 skipped / 9 subtests / 3 failed**；`tests/test_labeling` 全量 **541 passed / 4 failed / 54 subtests**（既有基线 `test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；定向（training_lineage_dialog/json_mode_exit/auto_labeling_finish/union_holes/pointcloud integration）**60 passed / 4 subtests**；`app.py version` → `4.3.2+fork.126`；`git diff --check`/`compileall` 通过；i18n 0 新串。未跑真实训练/导出/外进程/真实桌面任务栏/打包/`black`/`flake8`；T12 多窗口数据集未做。
- fork.127 的审核 UI 验证（2026-12-28，T32 跟进；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`test_canvas_adjustment + test_checked_removed + test_file_table + test_triage_actions + test_training_lineage_dialog + test_i18n + test_architecture` **139 passed / 2 subtests**（四单选互斥/横排/状态映射/点击信号；状态色；单选全程 labeling→review→finalized→labeling→rejected 含审计/仅当前图；unlabeled 全禁用/多选只改当前图/登录取消回退；列名/菜单/tooltip/lineage/checked_removed 更新）；`tests/test_labeling` 全量 **544 passed / 4 failed / 54 subtests**（既有基线 `test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；`tests/test_widgets` 全量 **137 passed / 1 failed**（既有 `test_font_tokens` 139>136 基线；`test_image_grid` 审核行索引已适配）；`test_i18n + test_architecture + test_canvas_adjustment + test_image_grid` **38 passed / 2 subtests**；`app.py version` → `4.3.2+fork.127`；`git diff --check` 通过；offscreen 截图（中文/英文/多状态）人工核对单选布局/颜色。未跑真实桌面/`black`/`flake8`。
- fork.128 的审核 UI 修正验证（2026-12-28，T32 跟进；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_labeling` 全量 **545 passed / 4 failed / 54 subtests**（4 条既有基线；新增路径刷新测试通过）；`tests/test_widgets` **137 passed / 1 failed**（既有 `test_font_tokens` 基线）；`tests/test_dataset_db` 全过（含新增 `set_images_state` 直接选择测试）；`test_i18n`/`test_architecture` 全过；定向 `triage_actions + test_dataset_db/test_triage + canvas_adjustment` **66 passed / 2 subtests**；`app.py version` → `4.3.2+fork.128`；offscreen 真窗口复核：未标注四个单选可点→通过=finalized/行 Finalized/单选通过；标注中菜单通过→finalized/行 Finalized；已定稿 radio 驳回→rejected/Rejected。未跑真实桌面/`black`/`flake8`。
- fork.129 的 T5 验证（2026-12-28；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`test_dataset_db/test_project_file.py` 11 passed；`test_labeling/test_xalp_project.py` 4 passed；`test_inbox_flows + test_shared_workspaces_db + test_batch3a_labels + test_file_table + test_json_mode_exit` **133 passed**；`tests/test_labeling` 全量 **549 passed / 4 failed / 54 subtests**（4 条既有基线）；`tests/test_dataset_db + tests/test_widgets + tests/test_i18n + tests/test_architecture` **425 passed / 1 failed**（既有 `test_font_tokens` 基线）；`scripts/register_xalp_association.py --print` 输出命令/注册表项/未注册状态（未执行 `--register`）；`app.py version` → `4.3.2+fork.129`；offscreen 真窗口冒烟：打开文件夹生成 `images.xalp`、新窗口 `filename=project` 加载 3 行、`open_external_file(project)` 重载；未跑真实桌面/`black`/`flake8`、未修改系统注册表。
- fork.130 的 T26 验证（2026-12-29；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`test_labeling` 全量 **556 passed / 4 failed / 54 subtests**（4 条既有基线）；`test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings` **479 passed / 1 failed / 1 skipped / 11 subtests**（既有 `test_font_tokens` 基线）；定向回归 **168 passed / 1 既有基线失败 / 1 skipped**（`test_pointcloud/test_workspace_controls.py::test_loading_blocks_file_actions_and_restores_edit_controls` 已在 `d745cab` 基线 worktree 复核同失败）；新增 `test_delete_shortcuts.py` 7 passed；真窗口 offscreen 复核文件表 Delete→回收站/取消、画布 Delete 仅删对象、搜索框原生 Delete、Ctrl+D 焦点区分、改键同步；`app.py version` → `4.3.2+fork.130`；未跑真实桌面/`black`/`flake8`。
- fork.131 的 T28 验证（2026-12-29；Qt-free 测试，无需 Qt；本机 conda env）：`tests/test_image_analysis/test_image_analysis.py` **11 passed**（精确公式/亮度曝光/直方图/目录+JSON+文本清单+单图/错误捕获/JSON+CSV/CLI 各输出模式与退出码/子进程 `-m`/真实 icon+logo+images 41 张/源码+子进程 Qt-free）；`tests/test_image_analysis + test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings` **490 passed / 1 failed / 1 skipped / 11 subtests**（既有 `test_font_tokens` 基线）；`tests/test_labeling` **556 passed / 4 failed / 54 subtests**（fork.130 基线，本轮未改 labeling）；`python -m anylabeling.services.image_analysis anylabeling/resources/images --no-histograms --output-dir ...` → 41 张、0 失败；`app.py version` → `4.3.2+fork.131`；未跑真实桌面（无 GUI）/`black`/`flake8`。
- fork.132 的 T25/T6 验证（2026-12-29；本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_utils` 全量 **450 passed / 131 subtests**；导出/控制器/壳/架构/i18n 定向 **167 passed / 6 subtests**；T6 定向 **47 passed**；`tests/test_labeling` **556 passed / 4 failed / 54 subtests**（4 条既有基线；本轮未改标注/画布逻辑）；`tests/test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings + test_image_analysis` **490 passed / 1 failed / 1 skipped / 11 subtests**（既有 font_tokens 基线）；`app.py version` → `4.3.2+fork.132`；未跑真实桌面/`black`/`flake8`。
- fork.133 的 T1/T4 验证（2026-12-29；无代码变更）：T1 `schema.sql` 与 `schema.py` 表/列/视图逐项一致（12/131/3）；T4 定向 `test_db_dataset + test_export_selector + test_rfdetr_dialog + test_dialog + test_training_window + test_training_window_lineage` **102 passed / 1 failed**（`test_dialog.py::test_data_tab_loads_a_dataset_and_exposes_the_mapping`，已在 `feeebcf` 基线 worktree 复现同失败）；设计书/讨论稿/开始/报告交叉引用核对；`app.py version` → `4.3.2+fork.133`；未跑真实训练/导出/`black`/`flake8`（无代码变更）。
- fork.134 的 T12 方案 B 验证（2026-12-29；`QT_QPA_PLATFORM=offscreen`）：`test_multi_window.py` 8 passed；`test_training_sessions.py` 30 passed；`test_file_table.py` 64 passed；全量 `tests/test_labeling` 分 4 块并行为 **564 passed / 4 failed / 54 subtests passed**（失败与 `7c723c7` 基线一致：upload shape attributes 3 计 + optional qtmultimedia 1 计，均已在基线 worktree 复现）；i18n+architecture+settings+widgets 215 passed / 1 skipped / 1 failed（font ratchet 139>136，HEAD 基线即 139，T12 无 `font-size` 新增）；i18n 四语言 3658/ja-ko 1149；`app.py version` → `4.3.2+fork.134`；`git diff --check` 通过。未做真实桌面双窗口/多显示器、多进程同库并发、`black`/`flake8`。
- fork.135 的 T16 真实环境验证（2026-12-29）：独立 venv `rfdetr 1.12.1 + torch 2.6.0+cpu + transformers 5.1.0`；`rfdetr-worker probe` 成功；合成 YOLO-Seg 2 类/8 train/2 val 直接训练 1 epoch（res144/batch1/CPU 默认）16.8s，val mAP50 0.5 / segm mAP50-95 0.47；worker export 成功（ONNX 123.1MB，static `[1,3,144,144]`）；注册 `rfdetr_seg` 0 基 classes 并真实推理 `blue_box` 0.684；CPU 默认后 `test_rfdetr.py` 15 passed、定向回归 79 passed。未达成：manager 真实 worker 保存 379MB `last.ckpt` 受本机 800MB 页面文件/低提交内存限制（MemoryError），`training_completed` 未出现；GPU/Detect/多 epoch/DB 物化（T19）/COCO 未验证。

## 17. fork.112 单一职责 / MVC 重构（2026-12-25）

> **历史章节边界**：本节记录 fork.112（2026-12-25）当次重构的最终结果与当时规模/测试快照；其后 fork.113–137 已改变文件数、类行数、方法数、测试包与依赖环数。**当前结构以 §1–§10.5（2026-12-29 已按 fork.137 HEAD `69f77eb` 复核）为准**，本节中个别沿用“当前”字样的数字均指 fork.112 当时值。

本节记录本批架构改动的最终状态；§4、§6.1、§8、§10.1–§10.5、§16 已按同一结果更新。2026-12-27 的只读复核进一步校正了本节的过期规模/调用链（`ModelManager` 1088/44、`EvaluationController` 154/10、`core` 1040 行、`canvas_cuboid` 25 个函数、labels/shapes/degrees 已迁入 renderer），见 §10.5 与文末自检。本批不改变数据库 schema、UI 文案/快捷键、CLI 任务名与输出格式、既有 YOLO golden；只调整内部模块归属、接口与边界转换。

### 17.1 分析方式与授权边界

- 先做只读多角色分析：格式层（协议/适配器/DB-JSON 边界）、Canvas（职责/兼容面/拆分阶段）、导入（生产者-消费者与取消），再由 lead 汇总决策并实施；实施时格式、Canvas、导入三条线并行，写范围互不重叠。
- 用户已确认边界：后端严格 Qt-free（`core/`、`services/` 不 import PyQt6/PySide6 与 `views.*`）；授权拆分 `Canvas`；格式采用进程内适配器协议+注册表（非动态插件）；文件导入后台线程+队列并保留进度/取消；允许迁移内部路径/接口，纯模块保留旧路径兼容别名。
- 旧路径兼容策略：`views/labeling/{logger,schema,label_converter}.py` 保留为 re-export shim（`label_converter` 额外导出 `logger`）；`views/common/device_manager.py` 成为 `core/device_manager.py` 的 shim。**Qt 控制器例外**：`ModelManager`、`GenericWorker`、`EvaluationWorker`、训练 redirector、`RFDETRTrainingManager` 是 Qt 对象，旧 `services/...` 路径已迁移且不再保留会重新引入 Qt 的别名；调用方与测试 import 同批更新。

### 17.2 后端基础层与严格 Qt-free

| 新增/迁移 | 内容 |
|---|---|
| `anylabeling/core/`（8 文件/1040 行＝7 个实现文件 1036 行 + `__init__.py` 4 行） | `logging.py`（日志单例，原 `views/labeling/logger.py`）、`i18n.py`（`translate()`/`set_translator()`，`app.py` 安装 QTranslator 后桥接 `QCoreApplication.translate`）、`geometry.py`（纯 Py 点/距离/线段与 `distance_to_line`）、`image.py`（PIL/OpenCV 图像读取、HEIC 回退）、`schema.py`、`shapes.py`（纯数据 `Shape`）、`device_manager.py`（从 `views/common` 迁入） |
| 格式实现下沉 | `services/formats/label_converter.py`（2342 行，Qt-free）；`views/labeling/label_converter.py` 25 行 shim；`services/dataset/yolo_dataset.py` 不再 import 旧转换器 |
| 自动标注适配器 | 当前 `services/` 中 62 个文件使用 `core.logging`（`auto_labeling` 59 个）；`auto_labeling` 内 48 个文件使用 `core.geometry`、48 个使用 `core.shapes`、48 个使用 `core.image`、56 个使用 `core.i18n`；11 个文件用 `threading.Thread` 做 SAM 预加载；`model.py` 去掉 QObject/QFile/LabelFile |
| 远程服务 | `remote_server.py` 去掉 QApplication/`self.tr`/UI 控件直接访问；新增 Qt-free `remote_context.py`，由 `batch.py` 注入图片列表/批量范围/取消探针/进度/保存回调；批量结束清理 context；进度回调恢复 `processEvents` |
| 训练 | `views/training/{redirectors,rfdetr_manager}.py` 承接 Qt 信号对象；`services/auto_training/ultralytics/{trainer,exporter}.py` 与 `rfdetr/trainer.py`（仅命令构造）Qt-free |
| 运行时依赖 | `app_info` 改从 `core.device_manager` 取设备、`config.py` 用 `core.logging` 且 `import anylabeling.configs`；后端模块 import 后 `sys.modules` 无 `anylabeling.views*`（架构测试子进程断言） |

**守卫**：`tests/test_architecture/test_backend_is_qt_free.py`（AST 扫描 `core/`、`services/` 禁止 Qt/views；扫描 `config.py`/`app_info.py`；子进程 import 后端后断言未加载 views）与 `tests/test_formats/test_registry.py`（协议/注册表/适配器不 import Qt/views/`services.dataset`）。fork.112 当时静态统计：`services/` 329 文件 **0 个 Qt、0 个 views import**（fork.137 当前为 **345** 文件仍 0/0）。

### 17.3 共享推理与 MVC 控制器

- `ModelManager`/`GenericWorker` 移至 `views/labeling/{model_manager,worker}.py`；`ModelManager` 文件 1088 行（类 1027 行）/44 方法。原 376 行 `_get_model_class` if 链由 `services/inference/registry.py`（93 个模型类型映射，懒加载、支持 `register_model_class`/`unregister_model_class`，93 个全部可解析）替代；`services/inference/session.py` 统一配置解析、构造、参数、预测、输入尺寸、卸载、加载耗时；`ModelManager` 与评估引擎共用。
- 视图边界：`ModelManager.predict_shapes()` 经 `views/labeling/image_bridge.py` 把 `QImage` 转 numpy（文件存在时留给 worker 用路径加载，避免 GUI 线程重复解码；非 RGB32 先转 RGB32）、把 `core.Shape` 转视图 `Shape` 并复制 `cache_label/cache_description/selected/_closed` 等瞬时字段；`existing_shapes` 反向转 `core.Shape` 后进后端；异常在 `try` 内捕获，不逃逸到 Qt 槽。新增 `test_model_manager_boundary.py` 6 例。
- 评估：`services/evaluation/runner.py` 重写为 Qt-free `EvaluationEngine`（`InferenceSession` + `core.image`）；`views/labeling/evaluation_worker.py` 仅 QThread 适配（engine 构造移入 try）；新增 `evaluation_controller.py`（154 行/10 方法）负责 worker 生命周期、逐图/完成结果写入 `EvaluationStore`、取消/关闭、store 异常兜底与超时 worker 脱离；`EvaluationPanel` 仍负责读真值、组任务、`store.create_run`、信号/摘要与叠加层同步，`closeEvent` 会调用 `shutdown()`，运行中禁止重复启动并延迟数据集刷新；`test_evaluation` 23 例（含控制器异常兜底 2 例）。
- 新增 `test_inference_registry.py` 3 例（内置类型/未知类型/扩展注册）。

### 17.4 文件导入后台任务

- `services/dataset/import_job.py`（384 行，标准库 `threading`+`queue`，Qt-free）：`ImportJob` 生产者-消费者、协作取消、`cancel_exceptions`/`cancelled_result`、唯一终态、事件 `drain()/poll()/next_event()`；`create_image_import_scan_job()`/`execute_job()`。
- `views/labeling/import_job_runner.py`（97 行）：QTimer 30ms 轮询、主线程发信号、不跨线程操作 UI。
- `FileSession` 导入扫描/执行异步化，保留确认、同名冲突、重复预览、进度/取消/刷新/批量标签；新增 `test_import_job.py`（13 例）、`test_import_job_runner.py`（5 例），`test_file_table.py` 增加扫描取消/源重叠/执行失败 UI 用例。

### 17.5 格式适配器（进程内静态协议 + 注册表）

- `services/formats/contract.py`：`ImageRef`/`FormatRecord`/`FormatSpec`/`CodecConfig`/`ImportInput`/`ExportTarget`/`FormatIssue`/`ImportResult`/`ExportResult`/`FormatAdapter` 协议，以及 `AnnotationSource`/`AnnotationSink` 协议（DB/JSON 隔离，只有协议无实现）。
- `errors.py`：`FormatError` 层级（Unsupported/Config/Parse/Validation/Write/Dependency）。`registry.py`：静态内建表 + 懒加载，`get_adapter/get_spec/format_ids/format_specs/supports`；不做 entry-point/热插拔。`adapters/yolo.py`（fork.112 时 1458 行；fork.137 现 **1469** 行）：hbb/seg/obb/pose 读、`encode_lines`、`count_label_rows`、`remap_yolo_lines`、高层 `read(dataset)`/`write`。
- 生产接入：`services/dataset/yolo_dataset.py` 经 `get_adapter("yolo").read_label()` 导入；训练 `render_yolo_lines()` → `encode_lines(profile="training")`、`_count_label_file()` → `count_label_rows()`、`_map_lines()` → `remap_yolo_lines()`；上传/导出/CLI 的 YOLO 仍经 `LabelConverter` 外观委托共享原语，行为/golden 不变。
- 新增 `tests/test_formats/` 4 文件 56 例（协议/注册表/懒加载/Qt-free、YOLO 编解码/适配器/消费者接入、语义 profile 记录）。

### 17.6 YOLO 既有语义决策（未在本批统一 golden）

本批把差异显式化为两个 profile，避免“边重构边改语义”：

| 维度 | `profile="export"` | `profile="training"` | 后续决策 |
|---|---|---|---|
| seg 小数位 | raw float（`0.0`） | 6 位（`0.050000`） | 统一前需同步 `test_label_converter.py` 与 `test_db_dataset.py` golden |
| rectangle→seg | 接受 rectangle/quadrilateral | 仅 polygon | 建议训练也接受 rectangle，或在导出拒绝（需产品确认） |
| 零宽高 hbb | 不跳过 | 跳过 | 建议统一跳过退化框 |
| label 路径 | `label_path_for(root=...)` 数据集根规则 | 无 root 历史规则 | 训练读取器是否传 root 待定 |
| 图片扩展名 | `formats/yolo.py` 无 `.gif` | 导入器含 `.gif` | 统一扩展名集合 |
| 错误类型 | adapter `FormatError`；`LabelConverter` 映射回 `YoloAnnotationError` 等 | 同左 | 后续是否统一新错误类型 |

`YoloAdapter.read(dataset)`/`write` 在 fork.112 时已有测试但生产未接；其余格式适配器、DB/JSON `AnnotationSource`/`Sink` 实现与 CLI 转换迁移在该时点后仍按各自进度推进（注：非 YOLO 上传写库 T10、导出壳/控制器 T25、训练物化 T4 后续已分别落地，但非 YOLO 格式尚未新增 `formats/adapters/` 插件实现，CLI 文件转换仍走 `views/common/converter.py`/`LabelConverter`）。

### 17.7 Canvas 拆分（阶段 1–4）

- `Canvas` 7059 → **4409 行**（-2650）；原 242 个方法签名与 30 个信号全部保留（现 246 方法含 4 个 property），新增 30 个工具状态兼容 property。基线 `tests/test_canvas` 331 passed/6 failed → 当前 346 passed/1 failed（唯一失败为既有分组字体像素 `181 != 141`；5 个 cuboid 失败因新增类级 `_read_only=False` 修复）。
- 阶段 1（纯函数）：`canvas_geometry.py` 381 行（裁剪/线段/邻点/命中，13 个模块级函数）、`canvas_cuboid.py` 467 行（25 个模块级函数）、`canvas_mask.py` 260 行（掩码/轮廓/魔术棒算法，12 个函数）。
- 阶段 2（叠加层）：`canvas_evaluation.py` 59 行（`EvaluationOverlay`，评估层独立于 `shapes`、隐藏不清空）、`canvas_relations.py` 290 行（关系线段/布局/命中/绘制，dict 身份不变）。
- 阶段 3（工具）：`canvas_brush.py` 1035 行/38 方法（`BrushEditTool`：target 生命周期、掩码基线、undo/redo 栈、press/drag/punch/hole、overlay/cursor）；`canvas_magic_wand.py` 160 行/10 方法（`MagicWandTool`：选区预览、阈值拖拽、完成多边形）。`is_brush_mode`/`brush_radius`/`eraser_mode`/`_brush_drawing`/`is_magic_wand_mode` 等配置仍由 Canvas 持有；22+8 个状态通过兼容 property 暴露。
- 阶段 4（渲染）：`canvas_renderer.py` 894 行/12 方法（`CanvasRenderer`：`paint_canvas` 346 行编排，含 shapes/degrees 与 labels/text 主循环 + 8 个 pass：compare-left/loading/KIE/masks/grid/crosshair/attributes/compare-split；`_paint_bitmap` 一并迁入）。`paintEvent`（`display_mode` 颜色保存/恢复）、`_paint_groups`/`_paint_rotation_handles`/`_display_color`、`render_visualization` 仍在 Canvas；绘制顺序、`Shape.scale`、`p.end()` 时机不变。
- 兼容：新模块不 import `canvas`（`test_canvas_helpers.py` AST 守护）；工具/renderer 通过 host 对象（Canvas）与 `__getattr__` 转发访问，所有 overlay 与内部调用经 Canvas 兼容包装分发（monkeypatch 语义保持）；事件分发保留在 Canvas；翻译改用显式 `QCoreApplication.translate("Canvas", ...)`；原 5 处 `self.tr` 已迁。
- 测试：`tests/test_canvas` 346 passed / 1 failed / 92 subtests；Canvas+评估+相关 labeling/settings/widgets 组合 443 passed / 1 skipped / 1 failed / 92 subtests。新增 helper 测试 10 例。
- 未完成（阶段 5 及视情况）：`_paint_groups`/`_paint_rotation_handles`/`_display_color`/`paintEvent`/`render_visualization` 仍在 Canvas（labels/shapes/degrees 主循环已迁入 renderer）；历史/输入分发/视口对象化未做；完整 `test_relations.py` 仍受无关 operator 登录模态阻塞。
### 17.8 最终架构指标与验证

- 规模：`git ls-files` 跟踪的 `anylabeling` Python 文件 591 个（排除生成 `resources.py` 后非生成 590）、`tests` 223 个；916 个类定义/833 个唯一类名（+`BrushEditTool`/`MagicWandTool`/`CanvasRenderer`）。
- 依赖：590 个非生成文件、424 个有内部依赖；**SCC 5 个、共 12 个文件（最大 3）**，fork.111 为 6 个、137 文件（最大 120）；`label_widget.py` 与 Canvas 新模块不在 SCC。剩余小环：`services/identity` 3、`views/labeling/{label_file,utils/__init__,utils/visualization}` 3、`utils/shape↔shape_converter_dialog` 2、`frameless` 2、`visualgd/datasets` 2。`widgets/__init__.py` 改为惰性再导出、`config.py` 改 `import anylabeling.configs`、`shape.py` 去 `.utils` 依赖是最后一批降环改动。
- 正则/架构：`services/` 329 文件 0 Qt、0 views；`views` 对 `services` 依赖 46 文件（正常方向）；`core` 同样 0/0。
- 测试汇总：后端/格式/数据集/评估/i18n/config 231 passed；`tests/test_utils` 263 passed/103 subtests；`tests/test_auto_labeling` 102 passed/3 env（符号链接权限 1 + Windows `NamedTemporaryFile` 2）；`tests/test_models` 173 passed/1 env（符号链接）；`tests/test_auto_training` 207 passed/3 baseline（`~` 展开、静默进程停止时序、训练窗口 `export_hint` 可见性）；Canvas 组合 443 passed/1 skipped/1 known fail；导入 UI + runner 10 passed；`test_import_job*` 18 passed。
- 未执行：真实桌面交互、真实推理/训练/导出、打包、`black`/`flake8`；`test_labeling` 全量仍有既有失败/登录模态阻塞（`test_relations.py` 中调用 `new_shapes_from_auto_labeling` 的部分用例），本批以定向回归与结构扫描为准。

---

**文档自检（2026-12-24 复核）：**按当前 `git ls-files`（anylabeling 558、tests 211）复核文件/类统计、模块规模、行号锚点与依赖数字；当前 557 个非生成源码文件、878 个类定义/796 个唯一类名；全部 Markdown 相对链接与 `#L` 行号锚点经脚本检查，0 断链、0 越界；核心类表当时 36 个数据行（42 个类名条目），新增 T17/T18/T11 fork.104 后的关键类；§5.11 行数、§8 类规模、§10 依赖数字与 §6.1 当前依赖图已更新；§10.5 增补单一职责与 MVC 符合度复核；§13.1/§15 的过时行号与重复段落已修正；顶部历史条目与 §16 验证日志保留为历史快照，不再当作当前结构。**核心类表在 fork.3 的 22 类基础上新增 T8 的拆分类（`FileListController`/`OperatorGate`/`AutoLabelingHandoff`/`AnnotationEditor`/`FileSession` 以及其余控制器，完整清单见 §5.11）；总览图与 SVG/JPG 资源未重绘，新增关系以 §6 Mermaid 与 §9.1 Mermaid 说明为准；所引项目文件均确认存在；T8 两阶段的规模、行号、模块表和验证结果按实际代码与本机实测更新；fork.21 的窗口原生行为按真实双屏实测更新（§5.7），并新增 `WM_GETMINMAXINFO` 守门用例；fork.22 按本批实际代码更新文件表列/选择语义、右侧 tab 名称与“图像属性”页归属、`FileTableWidget`/`FileListController` 接口表、模块行数与 §16 定向验证结果；fork.23 新增 `LabelManagerPanel` 类表行与“类别”页归属说明、`LabelModifyDialog` 删除后的宿主契约、侧栏最小宽度与直接写 JSON 的风险条目、§5.11 模块行数与 §16 验证结果；T3/P0 新增 `services/dataset/` 模块行、§5.12 数据流、`DatasetDatabase`/`DatasetRepository`/`ImageAnnotation` 类表行与 §16 验证结果；T3/P1 扩为打开目录/单图读写并新增 `DatabaseLabelFile`；T3/P2 扩为搜索/统计/类别页；T3/P3a 新增导入/回收站数据流、`TrashDialog` 类表行、回收站/导入限制与离屏冒烟结果；fork.49 新增“上传标注与选项对话框”“翻译抽取与守卫”两个模块行、§5.13 数据流与规则、§13.2 的上传/翻译风险条目和 §16 定向验证结果，并同步 §1.1 文件计数与 §5.12 的 P3b 例外；fork.50 修正 zh_CN 占位符译文并在 §13.2 增补“译文必须保持 `%` 占位符顺序/类型”的风险条目、§16 增补反向验证结果（先证明守卫能复现崩溃，再证明修复有效）；fork.51 把“动态翻译写法会被 `.ts` 重建丢弃”的风险写入 §13.2、扩展 §4 翻译模块行与 §5.13 的写法清单、更新当时的 `.ts` 条数（历史值 2632，2026-12-24 复核为 3351）并增补 §16 的恢复与幂等性验证；fork.52 在 §13.2 增补“不得向控件注入翻译函数”的结构性风险、更新 §16 的标签库运行时验证；同日新增设计书 §4.7（数据集中心定位、统计口径、注释、合并并集语义与冲突策略、与项目的关系），第二轮补 R1–R3 决策记录与 U1–U11 未决事项及实现假设清单，属纯文档、未改代码结构，故未升 fork 版本；未把未执行的真实桌面/打包验证写成已通过；上帝类口径按用户 2026-11-19 说明收敛为仅 `Canvas`。`docs/开始.md` T8 已标记完成，T3 标记为“进行中（fork.49：YOLO 上传写库）”，并新增 T10（其他上传格式写库）与 T11（数据集中心，fork.53 已实现 P0+P1）；fork.53 另新增“应用状态数据库/注册表”与“数据集中心与合并”两个模块行、§5.14 数据流、§13.2 的注册表/合并风险条目和 §16 定向验证结果，并登记 T12（多窗口打开，后续升级）。

**文档自检（2026-12-25，fork.112 后）：**按当前工作树（`anylabeling` 591 Python / 非生成 590、`tests` 223）更新 §1.1、§4 模块表、§6.1 依赖图、§8 类表（新增 `EvaluationController`/`EvaluationEngine`/`InferenceSession`/`ImportJob`/`ImportJobRunner` 行）、§10.1–§10.5、§16 验证与 §17；§10.1 的 SCC 数字以 `temporary/audit-20261224/graph3.out` 为准（5 个分量/12 文件/最大 3）；行号锚点仅保留稳定入口，迁移后的 Qt 控制器以 `views/labeling/model_manager.py` 与 `views/labeling/evaluation_controller.py` 为准；`docs/user/{zh_cn,en}/custom_model.md` 的“新增模型”说明改为注册表机制；`docs/dev/自动标注与模型评估-讨论稿.md` 的旧 `model_manager` 路径改为新路径并标注 fork.112 迁移。用户未提交的两份文档（`Windows-CPU打包与安装包教程.md`、`工业机器视觉数据平台-设计书.md`）未修改。

**文档自检（2026-12-27，fork.112 一致性与 MVC/SRP 复核）：**以 HEAD `66d9773` 的代码为最终证据，2026-12-27 仅做静态核对，不改代码、不升 fork 版本。统计复核：`git ls-files` 跟踪 `anylabeling` Python 591 个（排除生成 `resources.py` 后非生成 590）、`tests` 223 个；另有 10 个被忽略 `.py`（build 8、`setup.py`、`auto_labeling_ui.py`）不计入；916 个类定义/833 个唯一类名；590 个非生成文件中 424 个有内部依赖；`services/` 329 文件 0 Qt/0 views；`views→services` 46 文件；`core` 8 文件/1040 行；SCC 5 个/12 文件（最大 3）；核心类表 46 个数据行/53 个类名条目；四语言 `.ts` 各 3351 条、`ja_JP`/`ko_KR` 各 842 条 unfinished。链接复核：466 个本地 Markdown 链接（421 个无锚点 + 45 个 `#L` 锚点），**0 断链、0 越界**；此前 4 个越界锚点均在 `canvas.py` 拆分后失效，已改为 `Canvas.finalise()` 当前行号。

本次主要勘误：① 当前规模/行号：`label_widget.py` 2177→2184、`LabelingWidget` 2094→2101、`closeEvent` 76→83，`FileSession` 2414→2503（最长流程改为 `_load_image_common` 179 行），`ModelManager` 1009/42→1088/44，`EvaluationPanel` 966/48→984/49，`EvaluationController` 128→154 行，`core` 1036→1040 行，`DatasetCenterWindow` 用文件 1357 行/类 1245 行，`RegistryStore` 用文件 519 行/类 413 行，`canvas_cuboid` 28→25 个模块级函数。② 当前事实：`Canvas` 的 labels/shapes/degrees 主循环已随 `paint_canvas` 迁入 `CanvasRenderer`（旧报告误写为仍在 Canvas）；评估链路补上 `EvaluationController`/`EvaluationEngine`，并明确 Panel 仍负责读真值、组任务与 `create_run`；`FileSession` 后台化只覆盖“导入图片/文件夹到当前数据集”；图片导入已改为 ImportJob 扫描+执行两段；`dataset` schema `user_version` 从 1 更正为 4；类别批量删除改为确认后连对象软删；合并疑似重复改为 SHA-256、列名 `content_sha256`；`LabelConverter` YOLO 方法写全名；`yolo_dataset` 反向依赖 T14 标为已修正；`TODO/FIXME/deprecated/临时处理` 由 41 处更正为 38 处；文件对话框“全部经 helper”改为仍有 4 处直接 `QFileDialog`；`label_categories` 更正为视图层模块而非 Qt-free；`ModelManager`/Canvas 行号与新旧引用计数按 HEAD 重算。③ 依赖/职责：`§10.2` 的 `shape` 扇入 16→19、`actions/builder` 2/5、`widgets/__init__` 12/0；`§6.1` 修正 `MGR→PROV`、`EVALENGINE→DB`、`KERNEL→CORE` 等失实边并补 `EVALSTORE`/`AUX`；`§10.5` 按多角色复核重写，明确“Train 最接近 MVC、评估只补齐一半、数据集变更多步事务仍在 View、T8 控制器并非全部无状态”，并给出 `host`/控制器生命周期证据（26 个类、322 个宿主属性/方法名、585 个类-属性组合；269 个单语句方法中 232 个每次新建控制器）。

**2026-12-27 后续决策补充（不改代码、未升 fork 版本）：** ① 用户确认 SQLite 为唯一内部标注存储；XLABEL JSON/`LabelFile` 与其他标注格式只作输入兼容层；对外导出与训练物化保留但只读数据库；专项工作区 sidecar 暂不纳入。目标契约、分阶段迁移方案与验收写入设计书 §4.2.3，待办登记为 T29；当前代码仍保留的 JSON 兼容模式/写路径是待清理差距，不是目标。② “上帝类”评估改为多维口径（职责/契约 × 代码量 × 状态所有权 × 修改影响/可测试性），写入开始.md §三第 10 条与 T8；§10.5/§13.2 据此更新。③ 明确当前评估输入边界：模型库自定义兼容模型 + 当前数据集库已保存标注真值；外部预测结果无独立入口（设计书 §6.8 与报告 §5.12）。设计书内容版本 v1.96→v1.97。

**本轮实际验证**：`tests/test_architecture` **6 passed**（2.69s）、`python anylabeling/app.py version` → `4.3.2+fork.112`、`git diff --check` 通过、报告 466 个本地链接/45 个 `#L` 锚点 0 断链 0 越界。**未重跑**：其余 pytest、真实桌面交互、模型推理/训练/导出、打包、`black`/`flake8`；§16 中的各版本测试通过数、失败数、性能数据均为当时快照，本次未重新验证。顶部 fork.N 历史条目与 §16 验证日志按用户要求保留为历史快照；当前结构以正文 §1–§17 与本节为准。开始本轮时工作区已有用户未提交的 `Windows-CPU打包与安装包教程.md` 与 `工业机器视觉数据平台-设计书.md`；前者本轮未改动、保留原有 WIP，后者先做最小勘误（v1.96）并随上一批文档提交，后续再按用户 2026-12-27 决策补 §4.2.3（v1.97）；原 WIP 一并保留。

**文档步骤自检（2026-12-27，T29/收件箱/CSV 决策补录与导出勘误；该文档步骤当时不升版、不改代码；随后 fork.113 Batch 1 见下）：** 本轮按用户 2026-12-27 决策补录：设计书 §4.2.3 扩大 T29 范围（共享工作区 VQA/图像分类/Chatbot、导出全面 DB 化、JSON-only `checked` 移除、Batch 1→T30→其余批次与 T31 先于 Batch 2），新增 §4.2.4 默认收件箱与跨数据集转移（T31，待实现）与 §4.2.5 外部 CSV 预测评估（T30，待实现），并对 §3.2/§4.4/§4.5/§5.1/§6.3/§6.7/§6.8 做最小交叉引用；`docs/开始.md` 升设计书引用至 v1.98、T29 状态改“进行中（2026-12-27 盘点完成，准备 Batch 1）”、追加 T30–T33；`CHANGELOG-fork.md` 在 fork.112 下追加“2026-12-27 后续决策（不升版、未改代码）”。**导出声明勘误**：仅 YOLO 4 格式（hbb/obb/seg/pose）与 tlabel 真正从 DB 读标注；VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 在 DB 模式仍读 `<image>.json` sidecar（缺失时为空/跳过/报错），待 `T29` Batch 4；已修正用户手册导出说明与报告 §5.12/§10.5/§13.2 的过度声明，并补 T29 写穿/导出缺口风险条目。**链接复核**：报告仍为 466 个本地 Markdown 链接（421 个无锚点 + 45 个 `#L` 锚点），0 断链、0 越界；设计书 0 本地链接/0 锚点；`开始.md` 2 个本地链接（均有效）；用户手册 62 个本地文件链接、99 个标题锚点，另有 2 个 `#13-文件列表` 标题锚点为既有断链（本轮未触及）；`CHANGELOG-fork.md` 15 个本地链接，其中 9 个历史相对链接失效（本轮未触及、未改）。**本轮验证**：`git diff --check` 通过；本轮文档工作未改代码、未运行 pytest/应用冒烟、未升级 fork 版本；代码事实以基线 `66d9773` 为准，当前 HEAD `0683f2d` 为 docs-only 提交（随后工作树中的 T29 Batch 1 改动由实施任务负责，不在本轮代码核对范围）。**未验证/遗留**：T29/T30/T31/T32/T33 均未实现；共享工作区字段落位、转移台账存放位置、30 天提醒状态、CSV 真实样例与分类 GT 口径待后续确认。

**2026-12-27 fork.113（T29 Batch 1）增量自检：** `AttributesPanel.save_attributes`、`batch.save_auto_labeling_result` 与 `FileListController` 的 DB 模式写穿/读取已落地；`checked` 仍为 JSON 兼容且本批未建 DB 字段（1 条 DB 测试改为不把旧 JSON `checked` 当审核事实）；未改 schema/版本策略以外配置，版本升至 `4.3.2+fork.113`；`tests` 224 个（新增 `test_batch_db_auto_labeling.py`），报告 466 个本地链接/45 个 `#L` 锚点仍 0 断链、0 越界。定向回归 152 passed / 20 subtests；自动标注/i18n/check_status/label_manager 组合 164 passed / 3 failed（3 条为既有 Windows 环境基线）。完整文件/类/锚点统计仍以上一轮 fork.112 静态基线为主，仅更新受 Batch 1 直接影响的规模、行为与缺口；**T29 全部完成后需再做一次全量结构统计/锚点刷新**。

**2026-12-27 fork.114（T30 外部 CSV 预测评估）增量自检：** 非生成应用 Python **594** 个（fork.114 新增 `external_predictions.py`、`snapshot.py`、`external_prediction_controller.py`、`external_prediction_import_dialog.py`）、`tests` **226** 个（新增 `test_external_predictions.py`、`test_external_prediction_panel.py`）、AST **924 个类定义/841 个唯一类名**、核心类表 **47 个数据行/59 个类名条目**；`services/` 仍 0 Qt/0 views（新服务 Qt-free）；i18n 四语言各 **3413** 条、ja/ko 各 **904** 条 unfinished；报告 **469 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。T30 仅新增外部 CSV 评估输入，未改 schema、未写标注/JSON；T29 的 JSON 退出/导出 DB 化/共享工作区/checked 清理仍未完成。**验证**：`tests/test_evaluation + tests/test_i18n + tests/test_architecture` **130 passed**；未跑全仓 pytest、真实桌面点按、真实 CSV 样例联调、性能压测/打包。完整结构统计仍以 fork.112 静态基线为主并含 Batch 1/T30 增量；T29 全部完成后需再做一次全量结构刷新。

**2026-12-27 fork.115（T31 默认收件箱/导入去向/转移台账）增量自检：** 非生成应用 Python **599** 个（fork.115 新增 `services/dataset/inbox.py`、`inbox_transfer.py`、`views/labeling/widgets/import_destination_dialog.py`、`inbox_transfer_dialog.py`、`inbox_ledger_dialog.py`）、`tests` **229** 个（新增 `test_inbox.py`、`test_inbox_transfer.py`、`test_inbox_flows.py`）、AST **936 个类定义/853 个唯一类名**、核心类表 **48 个数据行/63 个类名条目**；`services/` **333** 文件 0 Qt/0 views；平台库 `inbox_transfer` 表 + `APP_SCHEMA_VERSION` 3；数据集库 schema v4 未变；i18n 四语言各 **3503** 条、ja/ko 各 **994** 条 unfinished；报告 **478 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。收件箱按首次使用/Open Inbox 物化并登记、启动不物化/不自动打开；转移当前同步执行、目标不自动打开、台账不自动清理；T29 的 JSON 退出/导出 DB 化/共享工作区/checked 清理仍未完成，下一步 Batch 2。**验证**：合并定向 **210 passed**、i18n **18 passed**；全量组合 659 passed/7 既有失败；未跑全仓 pytest、真实桌面/鼠标、转移性能压测/打包。完整结构统计仍以 fork.112 静态基线为主并含 Batch 1/T30/T31 增量；T29 全部完成后需再做一次全量结构刷新。

**2026-12-27 fork.116（T29 Batch 2 核心 JSON 工作模式退出）增量自检：** 非生成应用 Python **599** 个（无新增应用文件）、`tests` **231** 个（新增 `test_json_mode_exit.py`、`db_ui_helpers.py`，迁移 9 个旧 JSON 测试文件）、AST **936 个类定义/853 个唯一类名**、核心类表 **48 个数据行/63 个类名条目**；`services/` **333** 文件 0 Qt/0 views；数据集库 schema v4 未变；i18n 四语言各 **3511** 条、ja/ko 各 **1002** 条 unfinished；报告 **478 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。Batch 2 已退出核心 JSON 工作模式/入口/内部写回（`load_file`/`AnnotationEditor`/`AttributesPanel` DB-only、Open File 仅图片、JSON 仅导入输入、Save As/Change Output Dir/主应用 `--output`/`auto_db`/`_delete_` 退出；内部 `LabelFile.save` 调用清零）；**剩余 Batch 3/4**：LabelManager/batch/batch_tags/file_meta/TagCatalog/search/stats/upload/crop 的 JSON 分支、共享工作区 VQA/图像分类/Chatbot、核心 Tools、JSON-only checked、VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 导出。**验证**：最终合并 386 passed、目标清单 219 passed、test_labeling 397/5 既有失败、evaluation 106、inbox 38；未跑全仓 pytest/真实桌面/打包。T29 全部完成后需再做一次全量结构刷新。

**2026-12-27 fork.117（T29 Batch 3a 数据管理层 JSON 路径退出）增量自检：** 非生成应用 Python **598** 个（删除 `views/labeling/utils/tag_library.py`，无新增应用文件）、`tests` **232** 个（删除 `test_tag_library.py`，新增 `test_batch3a_boundaries.py`/`test_batch3a_labels.py`，迁移 9 个旧 JSON 测试文件）、AST **931 个类定义/848 个唯一类名**（删除 TagCatalog/上传 JSON 辅助类共 5 类）、核心类表 **47 个数据行/62 个类名条目**；`services/` **333** 文件 0 Qt/0 views；数据集库 schema v4 未变；i18n 四语言各 **3511** 条、ja/ko 各 **1002** 条 unfinished；报告 **475 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。Batch 3a 已退出文件表元数据/Split/import-time、`LabelManagerPanel._rewrite_files`、`batch_tags`、`file_meta` 写路径、`TagCatalog`、`file_search`、`dataset_statistics`、`upload` 的 JSON 路径；YOLO/tlabel DB-only、其他上传格式拒绝；**Batch 3b/4 剩余**：`utils/batch.py`/`utils/crop.py`、共享工作区 VQA/图像分类/Chatbot、核心 Tools、JSON-only checked、`file_meta.read_file_meta`/`LabelFile` 收尾、VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 导出。**验证**：最终合并 373 passed / 125 subtests、evaluation 106、test_dataset_db 142、test_labeling 411/5 既有失败、test_utils 273/132；未跑全仓 pytest/真实桌面/打包。T29 全部完成后需再做一次全量结构刷新。

**2026-12-27 fork.118（T29 Batch 3b，原 3b/3c 合并）增量自检：** 非生成应用 Python **601** 个（新增 `utils/dataset_tools.py`、`vqa/vqa_store.py`、`chatbot/chat_store.py`）、`tests` **237** 个（新增 `test_batch3b_batch.py`、`test_checked_removed.py`、`test_classifier_db.py`、`test_shared_workspaces_db.py`、`test_tools_db.py`，迁移/扩展 13 个测试文件）、AST **934 个类定义/851 个唯一类名**（新增 `VQABatchResult`/`ChatBatchResult`/`ChatImportResult` 3 类）、核心类表 **47 个数据行/62 个类名条目**；`services/` **333** 文件 0 Qt/0 views；数据集库 schema v4 未变；i18n 四语言各 **3512** 条、ja/ko 各 **1003** 条 unfinished（新增 1 条裁剪提示）；报告 **475 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。Batch 3b 已退出批处理/批量裁剪 JSON 路径与 checked skip；VQA/Chatbot/图像分类共享工作区 DB 化（`extra`/`flags_json`/`annotation_object`）；核心 Tools（Overview/Shape Converter/Shape Manager/Group ID）DB 迁移；JSON-only checked 文件表/动作/菜单/快捷键/设置/画布审核 UI/写入移除（`FileMeta.checked` 删除；导出 skip 与 `LabelFile` codec 留 Batch 4）。**验证**：针对性合并 219 passed；已验证套件合计 1768 passed / 10 既有基线或环境失败；未跑全仓单进程/真实桌面/打包。**剩余**：Batch 4 导出 DB 化与 checked skip、`LabelFile`/`file_meta.read_file_meta` 收尾、非 YOLO 上传 DB 导入（T10/T29）、T32/T33。T29 全部完成后需再做一次全量结构刷新。

**2026-12-27 fork.119（T29 Batch 4 导出 DB 化与收尾）增量自检：** 非生成应用 Python **601** 个（无新增/删除应用文件；`LabelFile.save` 删除、`file_meta.read_file_meta` 删除）、`tests` **240** 个（新增 `test_label_converter_data.py`、`test_export_db.py`、`test_batch4_cleanup.py`，迁移/扩展 12 个测试文件）、AST **934 个类定义/851 个唯一类名**、核心类表 **47 个数据行/62 个类名条目**；`services/` **333** 文件 0 Qt/0 views；数据集库 schema v4 未变；i18n 四语言各 **3512** 条、ja/ko 各 **1003** 条 unfinished（Batch 4 无新增；旧 checked/导出 skip 文案保留）；报告 **473 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。Batch 4 已把 GUI 导出 VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM-R1 全部改为 DB（`LabelConverter` data/annotations 可选输入，None 保留 CLI/输入转换旧路径）；YOLO/tlabel 去剩余 JSON 回退；导出 checked skip/only-checked 移除；可视化多图 DB-only；`file_meta.read_file_meta`/`LabelFile.save` 移除；训练物化只读 DB 回归 40 passed。**T29 核心范围完成**；剩余非 YOLO 上传 DB 导入（T10/T29）、`Save As`/`Change Output Dir` 菜单提示动作、CLI 独立文件转换、旧 `.ts`/cli/get_started/英文手册过时描述、点云/PPOCR/视频分类独立 sidecar、T32/T33。**验证**：已验证套件合计 1179 passed / 4 failed（既有基线）/ 186 subtests；未跑全仓单进程/真实桌面/打包。

**2026-12-27 fork.120（T32 图级 triage/审计/30 天提醒）增量自检：** 非生成应用 Python **603** 个（新增 `services/dataset/triage.py`、`views/labeling/widgets/triage_reminder_dialog.py`）、`tests` **244** 个（新增 `test_dataset_db/test_triage.py`、`test_triage_reminder.py`、`test_labeling/test_triage_actions.py`、`test_triage_reminder_dialog.py`；`*_ui.py` 原名校验被 `.gitignore` 忽略而改名）、AST **937 个类定义/854 个唯一类名**（新增 `TriageError`/`TriageTransitionError`/`TriageReminderDialog`）、核心类表 **48 个数据行/63 个类名条目**；`services/` **334** 文件 0 Qt/0 views；数据集库 schema **v5：12 表/131 列/3 视图**（`image_file.state` + `image_state_audit`）；i18n 四语言各 **3554** 条、ja/ko 各 **1045** 条 unfinished；报告 **474 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。T32 已落地：五态状态机、内容签名自动同步、submit/approve/reject/reopen 批量服务、只追加审计、v4→v5 迁移/回填、收件箱转移/合并保留状态、文件表第 6 列状态、审核菜单/右键与登录门禁、`TriageReminderDialog` 启动非模态+菜单+只读收件箱查询（不物化/不清理）、对象 `review_status` 保留、无 DB checked。**验证**：dataset_db 203、utils/formats/evaluation 509、labeling 488/4 既有基线、widgets 134/2 既有基线、training 228/3 既有环境、i18n+arch 24；未跑全仓单进程/真实桌面/打包。**剩余**：T33 训练/图片级血缘、非 YOLO 上传 DB 导入（T10/T29）、`Save As`/`Change Output Dir` 菜单提示动作、CLI 转换/旧文档/`.ts` 清理、点云/PPOCR/视频分类独立 sidecar；审计 append-only 仅 API 层（无 DB trigger）、image id purge 复用风险、提醒排除 rejected、打开收件箱后不重复弹为已知边界；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5（历史评审资产，运行时/schema.sql/设计书/本报告已同步）。

**2026-12-27 fork.121（T33 训练运行/图片级血缘）增量自检：** 非生成应用 Python **605** 个（新增 `services/training/lineage.py` 1480 行、`views/labeling/widgets/training_lineage_dialog.py` 937 行）、`tests` **247** 个（新增 `test_dataset_db/test_training_lineage.py`、`test_auto_training/test_training_window_lineage.py`、`test_labeling/test_training_lineage_dialog.py`；迁移 `test_inbox_transfer.py`/`test_operator_store.py`/`test_file_table.py`/`test_operator_gate.py`/`test_browse_mode.py`）、AST **939 个类定义/856 个唯一类名**（新增 `LineageError`/`TrainingLineageDialog`）、核心类表 **49 个数据行/64 个类名条目**；`services/` **335** 文件 0 Qt/0 views；平台库 **v4：7 表**（新增 `training_run`/`training_run_image` + 11 索引；v2/v3 升级保留数据）；数据集库 schema v5 未变；i18n 四语言各 **3603** 条、ja/ko 各 **1094** 条 unfinished（T33 +49）；报告 **478 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。T33 已落地：实际训练输入成员采集（DB 物化视图/YAML/imagefolder）+ 内容/标签 SHA + 成员快照哈希、运行/导出/模型/数据集关联、`training_started`/`completed`/`failed`/`stopped`/导出钩子、按图片/模型/数据集/运行查询、`TrainingLineageDialog`（By Image/Recent Runs/运行图片）、只读查询不创建/升级 DB、不改训练契约/物化、与 T31/T32 解耦；i18n 49、文档设计书 v2.06/用户手册 4.1.3/开始/CHANGELOG。**验证**：dataset_db+identity+architecture 254、auto_training 217/3 既有环境、labeling 512/4 既有基线、auto_labeling 128/3 既有、i18n+arch 24；未跑真实训练/真实桌面/全仓单进程/打包/`black`/`flake8`。**剩余**：非 YOLO 上传 DB 导入（T10/T29）、`Save As`/`Change Output Dir` 菜单提示动作、CLI 转换/旧文档/`.ts` 清理、点云/PPOCR/视频分类独立 sidecar；T33 边界：GUI 线程采集可能停顿、run 崩溃可停留 running、无清理/删除、快照=成员+哈希身份非字节冻结、YAML view 路径记录、DB 映射 best-effort、未实现目标 model/dataset_item 血缘/跨机器同步/训练包快照；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

**2026-12-28 fork.122（T10 非 YOLO 上传全部 DB 导入）增量自检：** 非生成应用 Python **606** 个（新增 `services/dataset/format_import.py` 1094 行；`label_converter.py` 2649 行、`upload.py` 1176 行、`upload_dialogs.py` 260 行）、`tests` **250** 个（新增 `test_dataset_db/test_format_import.py`、`test_utils/test_label_converter_upload.py`、`test_labeling/test_non_yolo_upload_db.py`；迁移 `test_upload.py`/`test_batch3a_boundaries.py`）、AST **942 个类定义/859 个唯一类名**（新增 `FormatImportResult`/`_TargetImage`/`_ImageIndex`）、核心类表 **50 个数据行/65 个类名条目**；`services/` **336** 文件 0 Qt/0 views；数据集库 schema v5 未变；平台库 v4 未变；i18n 四语言各 **3605** 条、ja/ko 各 **1096** 条 unfinished（T10 +2）；报告 **480 个本地链接/45 个 `#L` 锚点**，0 断链、0 越界。T10 已落地：`LabelConverter` 9 个上传转换器 `write=False` 内存 payload（MOT/PPOCR `image_files`、ODVG JSONL/单对象/数组；默认写文件不变）；`format_import` 9 个 `import_*`（目标=全部 active 图片；`preserve_existing` 追加/替换；不写 JSON/不改源/不新建图片/不写 T31/T33；单条失败不中止；文件级失败不部分写入）；`upload.py` 删除拒绝 helper、9 处理器真实导入、统一汇总/错误/取消/保留选项；`UploadConfirmDialog` 复选框；无当前图也可导入；i18n +2；文档设计书 v2.07/用户手册 4.1.4/开始/CHANGELOG。**验证**：dataset_db+identity+arch+i18n+app_info 297、utils 396、labeling 530/4 既有基线、auto_training 217/3 既有环境；未跑真实桌面模态/大数据集性能/全仓单进程/打包/`black`/`flake8`。**剩余**：T29 收尾（`Save As`/`Change Output Dir` 菜单提示动作、CLI `convert`、旧 `.ts`/cli/get_started/英文手册、点云/PPOCR/视频分类独立 sidecar）；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；其余排期任务 T20/T21/T23/T26/T27/T28、T1/T4/T5/T6；T10 边界：同名 stem 共享、PPOCR KIE 行格式、Mask 孔洞、COCO RLE、MMGD classes/阈值、MOT frame id、ODVG 同目标重复、同步无进度/取消。

**2026-12-28 fork.123（T21 训练导出格式选择器 + T29 收尾）增量自检：** 非生成应用 Python **606** 个（无新增/删除应用文件；`training_window.py` 907 行/46 方法、`framework.py` 151 行、`ultralytics_controller.py` 928 行；`label_widget.py` 2154 行/326 方法、`file_session.py` 3543 行、`builder.py` 1824 行）、`tests` **252** 个（新增 `test_auto_training/test_export_selector.py`、`test_settings/test_legacy_save_shortcuts.py`；迁移 `test_json_mode_exit.py`/`test_file_dialogs.py`/`test_settings`/`test_auto_training` 等）、AST **942 个类定义/859 个唯一类名**、核心类表 **50 个数据行/65 个类名条目**；`services/` **336** 文件 0 Qt/0 views；数据集库 schema v5 未变；平台库 v4 未变；i18n 四语言各 **3621** 条、ja/ko 各 **1112** 条 unfinished（T21 +16）；报告本地链接见下（0 断链）。T21 已落地：`EXPORT_FORMAT_KEYS` 14 格式/RF-DETR ONNX、`export_format_combo`、args 传格式、非 ONNX 不注册自动标注/仍记 T33 导出路径；T29 收尾：主应用 Save As/Change Output Dir 菜单/动作/快捷键/设置/死方法移除、旧配置容错、`--output` 仅 convert、cli/get_started/用户手册/`--nodata` 帮助更新、旧 `.ts` 未使用串保留、英文手册冻结。**验证**：auto_training 239/3 既有环境、labeling 530/4 既有基线、config/settings/file_dialogs/i18n/arch/app_info 105/1 skipped、dataset_db+identity+utils 667；未跑真实训练/多格式导出/真实桌面/全仓单进程/打包/`black`/`flake8`。**剩余**：T20/T23/T26/T27/T28、T1/T4/T5/T6；旧 `.ts` 未使用串未 prune；英文手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；T33/T10 边界见前版；T21 非 ONNX 依赖对应导出包/不注册自动标注/选择不持久化；旧 `ExportFormatDialog` 无入口保留。

**2026-12-28 fork.124（T20 训练配置页分区统一）增量自检：** 非生成应用 Python **606** 个（无新增/删除应用文件；`ultralytics_page.py` 1492 行/38 方法、`rfdetr_dialog.py` 555 行/26 方法）、`tests` **253** 个（新增 `test_auto_training/test_config_sections.py` 11）、AST **942 个类定义/859 个唯一类名**、核心类表 **50 个数据行/65 个类名条目**；`services/` **336** 文件 0 Qt/0 views；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3627** 条、ja/ko 各 **1118** 条 unfinished（T20 +6）；报告 **480 个本地链接**，0 断链。T20 已落地：两页统一 Data & Output→Model→Training→Advanced；Ultralytics 拆分 Basic/Train Settings、Device 入 Training、Advanced 独立折叠、Task Type 条保留；RF-DETR Dataset→Data & Output、Advanced Settings→Advanced、高级内 Model 组保留；`config_widgets` 50 key/默认值/args/校验/preset/settings/任务切换/环境/CUDA/导出/血缘不变；i18n 6（RFDETR Training 统一训练参数）；文档设计书 v2.09/用户手册 4.1.6/开始/CHANGELOG。**验证**：auto_training+arch+i18n+app_info 276/3 既有环境；`test_config_sections.py` 11；T21/T33/T31/T32/T10/T29 回归；未跑真实训练/真实桌面/全仓单进程/打包。**剩余**：T23/T26/T27/T28、T1/T4/T5/T6；旧标题/旧 `.ts` 未使用串保留未 prune；英文手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；T33/T10/T21/T29 边界见前版。

**2026-12-28 fork.125（T27 孔洞导入与并集补齐）增量自检：** 非生成应用 Python **606** 个（无新增/删除应用文件；`geometry.py` 409 行、`adapters/yolo.py` 1469 行、`formats/label_converter.py` 2894 行、`format_import.py` 1097 行、`annotation_import.py` 263 行、`shape_commands.py` 448 行）、`tests` **254** 个（新增 `test_labeling/test_union_holes.py`；扩展 `test_geometry_slit.py`/`test_yolo_codec.py`/`test_yolo_adapter.py`/`test_label_converter*.py`/`test_export_holes.py`/`test_format_import.py`/`test_annotation_import.py`/`test_non_yolo_upload_db.py`）、AST **942 个类定义/859 个唯一类名**（无新增类）、核心类表 **50 个数据行/65 个类名条目**；`services/` **336** 文件 0 Qt/0 views；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3628** 条、ja/ko 各 **1119** 条 unfinished（T27 +1）；报告 **480 个本地链接**，0 断链。T27 已落地：① YOLO-seg 零宽开缝 `split_slit_ring`→outer+holes（shapely 有效性+再导出守卫；上传/打开/`yolo_to_custom`）；② COCO RLE `rle_to_shapes` 带孔→外环+内环（实际孔区域；多连通域 group_id；孔内岛屿；薄线/孤立点仍拒绝；`rle_to_polygons` 兼容）；③ Mask `RETR_CCOMP`+实际孔区域保留内环（grayscale/RGB；T10 上传保留；无孔结果不变）；④ 并集纯带孔多边形保留最大外轮廓的孔/带孔+矩形明确拒绝（状态栏新串；无孔旧行为不变；不再 warning 填实）；`_plain_points` 规范化 holes；导出侧/`holes_to_slit`/DB schema 未改。**验证**：主验收批 212、合并回归批 603/6 subtests、labeling 全量 539/4 既有基线、i18n 补齐后定向 276/6 subtests；未跑真实桌面/完整 labeling 单进程/打包/`black`/`flake8`。**剩余**：T23/T26/T28、T1/T4/T5/T6；COCO polygon 数组开缝不拆孔；并集仅最大外连通组件；少数共享外环顶点退化 slit 回退普通弱环；旧 `.ts` 未使用串保留未 prune；英文手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；T33/T10/T21/T20/T29 边界见前版。

**2026-12-28 fork.126（T23 训练多会话隔离）增量自检：** 非生成应用 Python **607** 个（新增 `services/training/runtime/session.py` 245 行/2 类；`training_window.py` 932 行/47 方法、`ultralytics_controller.py` 981 行/42 方法、`ultralytics_page.py` 1521 行/39 方法、`rfdetr_dialog.py` 580 行/26 方法、`special_workspaces.py` 490 行、`label_widget.py` 2205 行/327 方法、`trainer.py` 439 行、`exporter.py` 500 行、`_io.py` 88 行）、`tests` **255** 个（新增 `test_auto_training/test_training_sessions.py` 30；更新 `test_dialog.py` 多窗口用例）、AST **944 个类定义/861 个唯一类名**（新增 `TrainingSession`/`TrainingSessionRegistry`）、核心类表 **50 个数据行/65 个类名条目**；`services/` **337** 文件 0 Qt/0 views；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3628** 条、ja/ko 各 **1119** 条 unfinished（T23 0 新串）；报告 **480 个本地链接**，0 断链。T23 已落地：每次开窗新建会话；primary 复用 base、non-primary `<base>/sessions/session-NN-<uuid8>`；每控制器独立 `TrainingManager`/`ExportManager` 与 callbacks；settings/物化/默认 run/日志/导出/lineage 各窗口独立；primary/non-primary settings 互不继承；run 内 settings 复制本会话；多窗口 busy/两阶段退出确认/destroyed 释放/聚焦循环；weights 缓存共享 base；无参旧构造兼容。**验证**：auto_training 280/3 既有环境、misc 376/1 skipped/3 failed、labeling 全量 541/4 既有基线、定向 60/4 subtests；i18n/arch/config/settings 全过；未跑真实训练/导出/外进程/真实桌面任务栏/打包。**剩余**：T26（Delete/Ctrl+D 作用域，需先定义文件表焦点语义）、T28（图片分析，仅登记未授权）、T1/T4/T5/T6、T12；T23 边界（T12 未做、non-primary 数据页、weights 共享、显式同 run 目录无跨窗口锁、自动标注面板 last-loaded、RF 不物化、会话目录累积）；旧 `.ts` 未使用串保留未 prune；英文手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；T33/T10/T21/T20/T27/T29 边界见前版。

**2026-12-28 fork.127（T32 审核 UI 优化）增量自检：** 非生成应用 Python **607** 个（无新增/删除文件；`canvas_adjustment.py` 761 行、`file_session.py` 3612 行、`label_widget.py` 2214 行、`file_list/controller.py` 1776 行、`builder.py` 1824 行）、`tests` **255** 个（无新增文件；在 canvas_adjustment/triage_actions/file_table/training_lineage_dialog/checked_removed 中新增/更新用例）、AST **944 个类定义/861 个唯一类名**、核心类表 **50 个数据行/65 个类名条目**；`services/` **337** 文件 0 Qt/0 views；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3641** 条、ja/ko 各 **1132** 条 unfinished（fork.127 +13）；报告 **480 个本地链接**，0 断链。fork.127 已落地：文件表第 6 列“状态”→“审核”（Review/Review: %s）；审核列颜色 已定稿绿/已驳回红/待审核黄/标注中与未标注默认；左下角四单选 通过/驳回/提交审核/标注中（check=当前状态、仅允许转移可点、仅当前图、登录门禁/失败回退、load/save/action/row 刷新同步、unlabeled 全禁用）；“重新打开/Reopen”→“退回标注/Return to Labeling”，状态仍“标注中”，不再用“重新打开”；旧 checked API 不恢复；无 schema/DB/状态机/审计/导出变更。**验证**：`tests/test_labeling` 全量 544/4 既有基线；`tests/test_widgets` 137/1（既有 font_tokens 基线）；7 范围定向 139/2 subtests；i18n+arch+canvas+image_grid 38/2 subtests；offscreen 截图核对；未跑真实桌面/`black`/`flake8`。**剩余**：T26（Delete/Ctrl+D 作用域，需先定语义）、T28（图片分析，仅登记未授权）、T1/T4/T5/T6、T12；四选一不含未标注、radio 不批量、颜色跟随主题文本色（黄=warning_text）、旧 `.ts` 未使用串保留；T23/T27/T33/T10/T21/T20/T29 边界见前版；英文/ja/ko 手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

**2026-12-28 fork.128（T32 审核 UI 修正：直接状态选择）增量自检：** 非生成应用 Python **607** 个（无新增/删除文件；`services/dataset/triage.py` 1021 行并新增 `set_images_state`；`file_session.py` 3625 行、`file_list/controller.py` 1793 行、`canvas_adjustment.py` 762 行）、`tests` **255** 个（无新增文件；`test_dataset_db/test_triage.py` +1、`test_labeling/test_triage_actions.py` 替换 1 条+新增 1 条、`test_widgets/test_canvas_adjustment.py` 更新）、AST **944 个类定义/861 个唯一类名**（无新类）、核心类表 **50/65**；`services/` **337** 文件 0 Qt/0 views；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3643** 条、ja/ko 各 **1134** 条 unfinished（fork.128 +2：`Review state is already %s.`、`No review state was changed.`）；报告 **480 个本地链接**，0 断链。fork.128 已落地：用户反馈的 ① 菜单改状态后文件表“审核”列不变 ② 左下角单选无法选择——根因是 fork.127 仍按 T32 严格流转（unlabeled 全禁用、labeling 仅 submit、菜单通过/驳回只提示不改）叠加非规范路径刷新不到行；现四动作/四单选改为直接设置目标状态（任意状态含 unlabeled；四单选始终可点；菜单/右键直接写入；同状态 no-op；多选跳过同状态/foreign；每图一条 from→to 审计），新增 `triage.set_images_state`，严格 `transition_images`/`allowed_actions` 保留；`row_of` 归一化 + `current_triage_state` 行缓存回退；“审核/Review”列、绿/红/黄/默认颜色、通过/驳回/提交审核/标注中、退回标注措辞沿用 fork.127；i18n +2；无 schema/DB 迁移（界面流转语义改为直接选择，严格 API 保留）。**验证**：`tests/test_labeling` 全量 **545 passed / 4 failed / 54 subtests**（4 条既有基线）；`tests/test_widgets + tests/test_dataset_db + tests/test_i18n + tests/test_architecture` **414 passed / 1 failed**（既有 `test_font_tokens` 139>136 基线）；定向 66/2 subtests；真窗口 offscreen 复核；`app.py version` → `4.3.2+fork.128`；`git diff --check` 通过；未跑真实桌面/`black`/`flake8`。**剩余**：T26（Delete/Ctrl+D 作用域，需先定语义）、T28（图片分析，仅登记未授权）、T1/T4/T5/T6、T12；界面不再强制先提交再通过、空图可直接审核、不补写中间审计、同状态不写审计；列名/颜色/措辞边界同 fork.127；T23/T27/T33/T10/T21/T20/T29 边界见前版；英文/ja/ko 手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

**2026-12-28 fork.129（T5 项目文件 `.xalp` 与双击打开）增量自检：** 非生成应用 Python **609** 个（新增 `services/dataset/project_file.py`、`services/dataset/xalp_association.py`；未计 `scripts/register_xalp_association.py`）、`tests` **257** 个（新增 `test_dataset_db/test_project_file.py`、`test_labeling/test_xalp_project.py`，+15 项；工具/服务改动影响既有 5 套件 133 项已复核）、AST **946 个类定义/863 个唯一类名**（+2 异常类）、核心类表 **50/65**；`services/` **339** 文件 0 Qt/0 views（`project_file.py` Qt-free；`xalp_association.py` 仅注册时延迟导入 winreg）；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3644** 条、ja/ko 各 **1135** 条 unfinished（fork.129 +1 `Project files (*.xalp)`）；报告 **480 个本地链接**，0 断链。fork.129 已落地：T5 `.xalp` 清单 v1（`<文件夹名>.xalp`/`project_uuid=dataset.uuid`/`database=xanylabeling.db`/`app_version`/时间戳）；打开文件夹/新建/收件箱/切换自动建与修复（原子、幂等、保留 created_at/未知字段、失败不阻塞）；双击首参/`--filename`/Open File 过滤/拖入/`import_image_folder` 解析为文件夹并加载；Windows HKCU 关联脚本 `--print/--register/--unregister/--exe`（默认不写注册表）与便携命令行；i18n +1；测试 +15；无 DB schema/标注/导入导出/收件箱/审核变更。**验证**：`test_labeling` 549/4 既有基线；`dataset_db+widgets+i18n+arch` 425/1（既有 font_tokens 基线）；定向 133 passed；真窗口 offscreen 冒烟；`--print`；未实际注册关联/真实桌面/`black`/`flake8`。**剩余**：T26（Delete/Ctrl+D 作用域，需先定语义）、T28（图片分析，仅登记未授权）、T1/T4/T6、T12；边界：`database` 固定 `xanylabeling.db`、重命名沿用旧 `.xalp` 名、损坏静默修复、关联仅 Windows 且需手动安装、不备份数据；审核/训练/收件箱边界见前版；英文/ja/ko 手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

**2026-12-29 fork.130（T26 Delete/Ctrl+D 焦点规则）增量自检：** 非生成应用 Python **609** 个（无新增/删除文件）、`tests` **258** 个（新增 `test_labeling/test_delete_shortcuts.py`，+7 项）、AST **946 个类定义/863 个唯一类名**（无新类）、核心类表 **50/65**；`services/` **339** 文件 0 Qt/0 views；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3646** 条、ja/ko 各 **1137** 条 unfinished（fork.130 +2：无选中/无数据集回收站提示）；报告 **480 个本地链接**，0 断链。fork.130 已落地：用户确认方案 B——文件表焦点 Delete 把选中行移入回收站（表级 `delete_action`、`WidgetWithChildrenShortcut`、复用 `trash_rows` 确认/事务/光标）；画布焦点 Delete 仍删选中对象；Ctrl+D 仅画布复制对象；文本框/对象列表/类别表保持原生编辑；`actions.delete/duplicate` 收敛到画布，`shortcuts.delete_polygon` 变更同步画布与文件表 Delete；菜单/右键显式条目、Ctrl+Delete/Ctrl+Shift+Delete 不变；i18n +2；测试 +7；无 DB/标注/审核/回收站语义变更。**验证**：`test_labeling` 556/4 既有基线；`dataset_db+widgets+i18n+arch+settings` 479/1/1skip（既有 font_tokens 基线）；定向 168/1 既有基线（已用基线 worktree 复核）；新增 7 passed；真窗口 offscreen 复核；未跑真实桌面/`black`/`flake8`。**剩余**：T28（已确认 MVP，进行中）、T1/T4/T6、T12；边界：文件表 Delete 只作用于选中行、不新增撤销、Ctrl+D 不复制文件/对象（非画布焦点）、回收站规则沿用 fork.93；审核/训练/收件箱/项目文件边界见前版；英文/ja/ko 手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

**2026-12-29 fork.131（T28 图片分析 MVP）增量自检：** 非生成应用 Python **613** 个（新增 `services/image_analysis/` 4 文件：`metrics.py`/`core.py`/`__main__.py`/`__init__.py`）、`tests` **259** 个（新增 `test_image_analysis/test_image_analysis.py`，11 项）、AST **949 个类定义/866 个唯一类名**（+3：`MetricError`/`ImageAnalysisError`/`ImageInput`）、核心类表 **50/65**；`services/` **343** 文件 0 Qt/0 views（`image_analysis` 仅 NumPy+Pillow）；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3646** 条、ja/ko 各 **1137** 条 unfinished（fork.131 0）；报告 **480 个本地链接**，0 断链。fork.131 已落地：T28 MVP 独立 Qt-free 服务包+CLI/JSON/CSV：目录（递归/隐藏/.trash/扩展名）、JSON/文本清单、单图；BT.601 亮度/曝光（250/5）/对比度/动态范围/256-bin 直方图/Laplacian 方差/Tenengrad；`analysis_version=1.0.0`/`contract_version=1` + `definitions`；JSON 报告 + 逐图 CSV 原子写；失败图 `error`、summary；CLI 各输出模式/退出码；真实 `icon.png`/`logo.png`/images 41 张验证；不导入 Qt/views/dataset，不写 DB/标注/训练/评估/源图；无 GUI/DB/后台任务（MVP 边界），候选扩展未实施。**验证**：新增 11 passed；`image_analysis+dataset_db+widgets+i18n+arch+settings` 490/1/1skip（既有 font_tokens 基线）；`test_labeling` 556/4 既有基线（无 labeling 改动）；CLI 真实目录 41 张/0 失败；`app.py version` → `4.3.2+fork.131`；`git diff --check` 通过；未跑真实桌面（无 GUI）/`black`/`flake8`。**剩余**：T1/T4/T6、T12、T25（导出 UI 壳化）等；T28 后续：GUI 薄适配/DB 结果集/候选扩展/对标调研需另行确认；审计/训练/项目文件/收件箱/审核边界见前版；英文/ja/ko 手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

**2026-12-29 fork.132（T25 导出壳化/控制器 + T6 归属核对）增量自检：** 非生成应用 Python **615** 个（新增 `services/export/controller.py`、`services/export/source.py`）、`tests` **261** 个（新增 `test_utils/test_export_controller.py` 12 项、`test_export_shell_migration.py` 7 项）、AST **950 个类定义/867 个唯一类名**（+1：`TlabelExportResult`）、核心类表 **50/65**；`services/` **345** 文件 0 Qt/0 views（`services/export` 三文件 Qt-free）；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3655** 条、ja/ko 各 **1146** 条 unfinished（fork.132 +9：VLM 单文件目的地/文件名校验/最终文件预览）；报告 **480 个本地链接**，0 断链（若新增链接以下方校验为准）。fork.132 已落地：T25——MASK/PPOCR/VLM-R1-OVD 全部改用共享 `ExportDestinationDialog`（VLM 新增 `file_mode=True`；已存在文件覆盖/重命名/取消，`prepare_file_destination` 只建父目录/拒绝目录、不预删旧文件，覆盖由写入器截断替换）；移除 MASK/PPOCR 的 `shutil.rmtree`，导出不删除目录，非空仅合并/重命名/取消；PPOCR 重置自有追加文件保证合并幂等，旧 crop 保留；新增 Qt-free `services/export/controller.py`（YOLO/VOC/DOTA/MASK/PPOCR/tlabel/converter 写盘循环、进度/取消/错误跟踪、tlabel 汇总）与 `source.py`（DB-only 准备/YOLO 路径/tlabel 来源），视图只保留壳与 `ExportThread` 适配；旧 helper shim 保留；i18n +9；测试 +19。T6——核对关闭：`editor`/`modified_at` schema v5、JSON `author`→DB `editor`、导入/画布/批量盖章、旧 JSON 迁移，47 项证据通过；无代码/schema 变更，仅设计书 §3.4/开始/讨论稿关闭。**验证**：`test_utils` 450/131；定向 167/6；T6 47；`dataset_db+widgets+i18n+arch+settings+image_analysis` 490/1/1skip（既有 font_tokens 基线）；`test_labeling` 556/4 既有基线；`app.py version` → `4.3.2+fork.132`；`git diff --check` 通过；未跑真实桌面/`black`/`flake8`。**剩余**：T1/T4、T12；T28 后续 GUI/DB/候选扩展待确认；T25 已关闭。边界：导出不删除目录、合并保留无关旧文件（干净结果用重命名）、PPOCR 旧 crop 不删、VLM 覆盖由写入器截断替换（不预删旧文件）且不强制 `.jsonl`；T6 一期仅图片级过渡列、对象级/历史审计为二期 B8；审核/训练/回收站/项目文件边界见前版；英文/ja/ko 手册冻结；点云/PPOCR/视频分类独立 sidecar；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步未来 schema（当前 v5 一致）。

**2026-12-29 fork.133（T1 数据库文档定稿合并 + T4 训练/评估导出核对关闭）增量自检：** 非生成应用 Python **615** 个、`tests` **261** 个、AST **950 个类定义/867 个唯一类名**、核心类表 **50/65**、`services/` **345** 文件，均与 fork.132 相同（无代码变更）；数据集库 schema v5（12 表/131 列/3 视图/21 索引）、平台库 v4 未变；i18n 四语言各 **3655** 条、ja/ko 各 **1146** 条 unfinished（无新串）；报告 **480 个本地链接**，0 断链。fork.133 已落地：T1——讨论稿定稿 v1.0（schema v5、T32 审核/审计、`platform.db` v4 边界、T4 实际实现、资产时点），合并入设计书 §5.4–§5.7 与报告 §5.29；设计书 §5 明确“目标模型 vs 当前落地”；`schema.sql` 与代码逐项一致，demo/queries/report/ER 明确为 v0.13 历史快照；开始.md 文档清单/阅读顺序与 T1 关闭。T4——核对关闭：训练 DB 源/物化（`build_database_training_view` 直接读库写 YOLO，无 JSON 中间）、训练窗口适配器（Ultralytics/RF-DETR）、模型导出格式（T21）、评估只读契约；定向 102 项通过/1 项既有基线失败（已用 `feeebcf` worktree 复核）；无代码/schema 变更。**验证**：schema 资产逐项一致；T4 定向 102/1 既有基线；无代码变更故未重跑全量；`app.py version` → `4.3.2+fork.133`；`git diff --check` 通过。**剩余**：T12 多窗口数据集（需先确认范围；属 U12 后续升级）；T28 后续 GUI/DB/候选扩展待确认；T1/T4/T6/T25 均已关闭。边界：T1 不改 schema/代码；demo 资产 v0.13 快照；目标 §5 模型（asset/annotation_revision/dataset_item 等）未落地；T4 远程训练包/runner、`DatasetExportService` 命名、RF-DETR 物化/数据页、T12 不在本期验收；T12 仍待用户确认。

**2026-12-29 fork.134（T12 方案 B 多窗口数据集 MVP）增量自检：** 非生成应用 Python **616** 个（新增 `views/window_manager.py` 221 行、1 类 `WindowManager`）、`tests` **262** 个（新增 `test_labeling/test_multi_window.py` 8 项）、AST **951 个类定义/868 个唯一类名**（+1：`WindowManager`）、核心类表 **50/65**、`services/` **345** 文件（未变）；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3658** 条、ja/ko 各 **1149** 条 unfinished（+3：“New Window”“Open another window for a different dataset”“This dataset is already open in another window.”）；报告 **480 个本地链接**，0 断链。T12 方案 B 已落地：`文件 → 新建窗口`（`New Window`）；`WindowManager`（窗口注册/关闭、数据集 root→window 归属、设置与主题广播）；每窗口独立 `MainWindow`/DB 连接/当前图/文件表选择/筛选/撤销，标题“应用名 — 数据集名”；同一数据集互斥（第二窗口聚焦拥有者 + 状态提示，不建第二连接；切换/关闭释放）；快捷键/字体保存后跨窗口生效、主题配置/勾选同步（视觉仍重启）、操作员会话进程级同步；新窗口不重复启动提醒/更新检查；关闭一个窗口保留其他窗口/数据集，仅最后主窗口关闭走应用退出与 T23 训练窗口两阶段确认；关闭非最后主窗口不触发 T23。**验证**：`test_multi_window.py` 8 passed；`test_training_sessions.py` 30 passed；`test_file_table.py` 64 passed；全量 `tests/test_labeling` 分 4 块并行为 **564 passed / 4 failed / 54 subtests passed**（失败项与 `7c723c7` 基线一致：`test_upload_shape_attributes.py` 1 failed+2 subtests、`test_optional_qtmultimedia.py` 1 failed，均已在基线 worktree 复现）；i18n+architecture+settings+widgets 215 passed / 1 skipped / 1 failed（`test_font_tokens` 139>136，HEAD 已 139，T12 未新增 `font-size`）；`app.py version` → `4.3.2+fork.134`；`git diff --check` 通过。**边界**：同一数据集在两个窗口同时打开/写入互不覆盖、跨窗口刷新/统计同步、写冲突提示、跨窗口拖拽/标签同步、每窗口操作员会话、多进程同库写入均未做（T12 下一阶段）；T23 训练窗口仍共享宿主当前 DB；数据集归属只对本应用主窗口生效；真实桌面双窗口/多显示器/`black`/`flake8` 未验证。**下一项**：T16 真实 RF-DETR 环境验证（待用户环境）；T12 后续阶段需确认范围。

**2026-12-29 fork.135（T16 真实环境验证 + RF-DETR CPU 默认）增量自检：** 非生成应用 Python **616** 个、`tests` **262** 个、AST **951 个类定义/868 个唯一类名**、核心类表 **50/65**、`services/` **345** 文件（均与 fork.134 相同；无新增文件）；数据集库 schema v5/平台库 v4 未变；i18n 四语言各 **3658** 条、ja/ko 各 **1149** 条 unfinished（无新串）；报告 **480 个本地链接**，0 断链。T16 已落地：`services/auto_training/rfdetr/worker.py` 对 CPU-only/auto 无加速器训练默认 `num_workers=0`、`multi_scale=False`、`eval_batch_size=1`（显式参数优先，GPU/MPS 保持框架默认；`_cpu_only_training` 检测 CUDA/MPS）；`tests/test_auto_training/test_rfdetr.py` +3（15 passed）。**真实环境验证（CPU，部分）**：独立 venv `rfdetr 1.12.1 + torch 2.6.0+cpu + torchvision 0.21.0 + transformers 5.1.0 + pytorch_lightning 2.6.6`（rfdetr 1.12.1 与 transformers 5.20.2 不兼容；torch 2.4.1 被 transformers 禁用；rfdetr 1.14.2 需 Python≥3.11/torch≥2.5）；合成 YOLO-Seg 2 类、8 train/2 val；直接训练 1 epoch（res144、batch1、CPU 默认）16.8s，val mAP50 0.5 / segm mAP50-95 0.47，产出 best_regular/best_total（126.4MB）；worker probe、worker export（ONNX 123.1MB，static `[1,3,144,144]`，dets/labels/masks）、`create_rfdetr_auto_labeling_config`（`rfdetr_seg`、0 基 classes、相对 model_path、无 input_width/height）、`RFDETR` 适配器加载与真实推理（`blue_box` 0.684，28 点多边形）均通过；静态导出无需 `input_width/height`。**限制/待复验**：本机无 GPU、页面文件 800MB、可用提交内存约 3.6–4.3GB；`RFDETRTrainingManager` 真实 worker 完成训练/验证并写 best_regular，但保存完整 `last.ckpt`（约 379MB）时 `MemoryError`/`unexpected pos`，未收到 `training_completed`；res 96 与一次直接 worker 运行在提交压力下访问冲突退出；GPU/CUDA、Detect 真实训练、多 epoch/真实数据质量、DB 物化源（T19 缺口）与 COCO 源未验证。**验证**：`test_rfdetr.py` 15 passed；定向回归 `test_rfdetr + test_rfdetr_dialog + test_rfdetr_export + test_training_window + test_training_sessions + test_architecture` **79 passed**；`app.py version` → `4.3.2+fork.135`；`git diff --check` 通过。**下一项**：T12 后续（同数据集并发/写冲突，需确认范围）；T16 待 GPU 或更大页面文件环境复验 manager 全链路/Detect/DB 源。

**2026-12-29 fork.136（排期状态清理，纯文档）增量自检：** 非生成应用 Python **616** 个、`tests` **262** 个、AST **951 个类定义/868 个唯一类名**、核心类表 **50/65**、`services/` **345** 文件、数据集库 schema v5/平台库 v4、i18n 四语言各 **3658** 条/ja-ko **1149** 条 unfinished，均与 fork.135 相同（无代码/测试/schema/i18n 变更）；报告 **480 个本地链接**，0 断链。**完成内容**：`docs/开始.md` 增状态口径；T3 由“进行中（截至 fork.112）”收口为已完成（由 T29/T32/T33/T10/T6/T1 收口，历史过程记录保留）；T16 改为“代码已完成 + 真实环境验证（CPU，部分完成，fork.135）+ DB 物化缺口/GPU/Detect/多 epoch/COCO 待复验”，明确暂不关闭为完整验收；T19 改为“监控功能完成 + 真实训练曲线验证与 RF-DETR DB 物化缺口未完成”；T22 标注“多会话隔离已由 T23/fork.126 补齐”；T12 明确方案 B 完成、第二阶段未开始（待用户确认并发/冲突方案）；T29 当前剩余同步。设计书 v2.21 状态/变更记录、本报告、CHANGELOG fork.136、版本 `4.3.2+fork.136`。**验证**：`tests/test_app_info.py` 2 passed（版本）；链接 0 断链（报告 480）；`git diff --check` 通过；无代码变更故未重跑全量测试。**下一步**：向用户说明 T12 第二阶段并发/冲突方案并等待确认；T16 GPU/DB 源复验待环境；RF-DETR DB 物化缺口（T19）待排期。


**2026-12-29 fork.137（T12 第二阶段 2A）增量自检：** 非生成应用 Python **617** 个（新增 `views/labeling/operator/read_only.py` 1 类 `ReadOnlyGate`）、`tests` **262** 个（无新增文件，`test_multi_window.py` 8→10 项）、AST **952 个类定义/869 个唯一类名**（+1：`ReadOnlyGate`）、核心类表 **50/65**、`services/` **345** 文件（未变）；数据集库 schema v5/平台库 v4（2A 无 schema 变更）；i18n 四语言各 **3673** 条、ja/ko 各 **1164** 条 empty/unfinished（+15：只读/刷新/接管/只读标题等）；报告 **480 个本地链接**，0 断链。**完成内容**：`WindowManager` 写者/读者/模式；同数据集后续窗口只读（`read_only` 连接）；`ReadOnlyGate` + 各写入口直接守卫（保存/编辑/文件表/审核/导入/删除/自动标注/评估/批处理等，只读登录不解锁）；`PRAGMA data_version` 1s 轮询（激活态）+ 手动刷新，保留当前图/搜索；`文件 → 接管编辑`（旧写者保存/放弃/取消、训练/评估中禁止、失败回滚、写者关闭后读者可接管）；标题 `[只读]`、chip/最近菜单/动作同步；i18n +15；`test_multi_window.py` 10 项；设计书 v2.22 §4.2.9、用户手册 §2.12、开始 T12/T23/T29、CHANGELOG fork.137、版本 `4.3.2+fork.137`。**验证**：`test_multi_window.py + test_i18n` **28 passed**；file_table+browse+operator **82 passed**；triage+delete+image_tags+label_manager **69 passed / 2 subtests**；training_sessions+auto_labeling_finish **33 passed**；`test_app_info` 2 passed；`git diff --check`、`compileall`、0 未解析/0 缺失、链接 0 断链通过。**未执行**：真实桌面双窗口/多显示器/目视、多进程同库写、`black`/`flake8`。**边界/下一步**：2B（双写 + 图片级乐观并发 + 写冲突 + 数据集级/批量独占锁）待实施；T16 GPU/DB 源复验待环境；RF-DETR DB 物化缺口（T19）待排期；T7/T22/T28 用户项保留。


---

**文档自检（2026-12-29，fork.137 全文一致性与多角色 MVC/SRP 复核；纯文档、不升 fork 版本）：**以当前 HEAD `69f77eb`（版本 `4.3.2+fork.137` 不变）代码与 AST 索引为最终证据逐章核对 §1–§17。按用户明确决策严格遵循 `开始.md` §八.3 纯文档不升版，仅在本报告与 `CHANGELOG-fork.md`（fork.137 下补充说明）落笔，不改代码/schema/测试/i18n/设计书。**本轮修正的“遗漏/多记/错误”概览**：① 过时规模与类指标：头部 `services` 333→**345** 文件（仍 0 Qt/0 views），非生成应用 `.py` **617**（`git ls-files` 全部 `anylabeling` `.py` **618**）、`tests` **262**、AST 类 **952/869**（原正文残留 606/942/859 与 610/609 自相矛盾）；`label_widget.py` 2271 行/`LabelingWidget` 类 2164 行/334 方法（268 单语句、231 委托），`FileSession` 文件 3986/类 3891/112 方法（原 3283、99 方法等旧值），`LabelManagerPanel` 文件 1201/类 1108/45 方法，`label_converter.py` 2894 行/类 2551 行/53 方法（原 2342/2345/2455 等），`shim` 25→**27** 行、`UltralyticsDialog` 工厂 32→**41** 行（`session` 参数补入），`TrainingWindow` 壳 `closeEvent` 隐藏后台继续（原“关闭即停/`stop_training`”错误）与 `TrainingFrameworkController` 16 方法，§5.11 图内 30 余项文件行数同步重算并修正 `special_workspaces.py` 重复且错写的 285/261（现 **490**）。② 多记/已删除能力仍写成现状：`LabelFile.save()` 与原子写盘说明（`LabelFile` 仅 153 行只读输入）、JSON 模式写 `<stem>.json` 上传分支与 `upload_yolo` 的 `write=repository is None`（实际固定 `write=False` 且 DB-only）、§5.12 P3b 与 §10.5 中“VOC/COCO 等仍读 `<image>.json` 待 Batch 4”（Batch 4 早已完成）、两处“非 YOLO 上传被 `_reject_dataset_mode_upload` 拒绝”残留（T10 已删）、`checked` 契约“仍保留/将移除”残留与“检查状态”右键菜单、`OPERATOR_REQUIRED_ACTIONS` 15→**19** 项（补 T32 四项 `triage_*`）、`LabelManagerPanel`/`vqa/utils.py`/`delete_file()` 的 JSON 读写旧描述、`Model` 依赖 `LabelFile` 旧关系、`LabelFile → LabelConverter` 不存在的类图边、文件表“五列”漏第 6 列“审核”（`Review`，`FILE_COLUMN_COUNT=6`）、图像属性页可见内容误列隐藏的 `flag_widget`（实际可见 Image Tags + `ImageTagsWidget` + `TagLibraryWidget`）、`user_version=4`→**5**、`platform.db` 路径与 7 表/APP_SCHEMA_VERSION 4、T6 项目库 `editor` 列“尚未落地”（已落地）、`vqa` 保存“仍由 LabelFile”改 DB `extra`、账号库 `operators/operators.db` 旧路径改 `platform/platform.db`、统计刷新“读 JSON sidecar”改 DB `statistics_rows()`、T25 导出/MASK/PPOCR/VLM 状态、T21 多格式选择器“待恢复”旧残留、T23 段落的 T12“未做”当时快照说明。③ 错误与格式结构：§4 导出目的地行 T25 状态矛盾、§4 L187 训练血缘行仅 7 列缺“类型”单元格（补为 8 列）及本次修复后全 17 张 Markdown 表列数 0 失配、章节号 `5.14` 重复（Triage 小节改为 `5.14A`，沿用 `5.2A` 先例，不挪动 §5.15–§5.32 以免破坏 `开始.md`/设计书/讨论稿对 `§5.29`、`§5.32` 的外部引用）、`§4.3` 不存在内部引用改 `§4`、`§5.14A` 补入 fork.127/128 直接状态选择（`set_images_state`）与审核列颜色/左下角单选当前口径并给 §5.22 加快照提示。④ 遗漏补入：`§6.1` 补 `WindowManager` 节点且 `views→services` 依赖文件数 46→**56**；§8.1 核心类表补 `WindowManager` 行（表由 50/65 变 **51 数据行/66 类名条目**），§8.2 补 `ReadOnlyGate`/`TrainingSession` 归并说明，§10.5 重点补此前未单列的 `PointCloudDialog`（类 3069/122）、`ChatbotDialog`（类 2561、`__init__` **805** 行）及 `AutoLabelingWidget`/`SettingsDialog` 等体量指标，补 `Model.load_image_from_filename` 仍优先读 `<stem>.json` 内嵌 `imageData`（影响 11 个适配器文件）与遗留全局训练 manager getter 并存风险，补 `LabelingWidget` 继承 `LabelDialog` 经 `super(LabelDialog, self)` 跳过初始化导致 41 个对话框方法泄漏的事实。⑤ 依赖/SCC/扇出按原 `graph3.py` 脚本同口径重算：**SCC 由 5 个/12 文件/最大 3 变为 6 个/16 文件/最大 4**（fork.120 起新增 `services/dataset` 4 文件分量，核心是 `repository ↔ triage` 一方向懒加载引用；纯顶层语句+包 init 边口径为 4 个/10 文件，纯模块→子模块顶层边为 0 环），`services/dataset` 文件数 **22**、`tests/test_dataset_db` **20 个 test_*.py（共 22 个 .py）**。⑥ 链接/锚点/内部引用：修正 `app.py`/`mainwindow.py`/`annotation_editor.py#L413-L518`（越界）/`label_widget.py` 多处漂移 `#L` 锚点与 §13.1/§15 锚点，Pillow 开关定位改 `label_file.py#L10`。**当前链接实测：报告本地链接 485 个（含 #L 锚点 43 个），0 断链、0 越界，Markdown 表列数 0 失配，章节编号 0 重复**。顶部 `fork.N` 说明、§17 重构记录、§16 各 `fork.N` 验证记录与文末 2026-12-24 至 fork.137 的历次增量自检均作为历史快照保留（原数字如当时的 480 链接/50·65 类表/5 SCC 不改写），当前事实以正文 §1–§10.5 与本次自检为准。

**本轮实际执行的验证（如实记录失败与通过两次运行）：**
1. AST/内存检查：自建全仓 AST 索引（非生成 `anylabeling` `.py` 617 个、952 类/869 唯一类名）核对 §5.11/§8 行数/方法数/`__init__`/`closeEvent`/`Shape.to_dict`/`Canvas.finalise` 跨度；用内存 SQLite `:memory:` 执行 `schema.py` DDL 实测 schema v5＝12 表/131 列/3 视图/21 显式索引，`app_state.py` `APP_SCHEMA_VERSION="4"`＝7 表；XML 解析四语言 `.ts` 各 3673 条、`en_US`/`zh_CN` unfinished 0、`ja_JP`/`ko_KR` 各 1164。
2. 依赖与环：直接以 Python 运行既有只读脚本 `temporary/audit-20261224/graph3.py` 与 `temporary/audit-20261227/lead_metrics.py`（两脚本只 print 不写文件）得到上述 graph3 口径 SCC/扇入扇出及类指标，并另用独立 Tarjan 脚本交叉核对顶层-only 与纯模块边口径。
3. pytest（conda 环境 `D:\soft\miniconda3\envs\x-anylabeling-cpu\python.exe`）：① 默认系统 `python -m pytest` 无 pytest 模块（未安装依赖）；② conda python 直接跑 `tests/test_architecture`（未设 OpenBLAS 线程数）→ **5 passed / 1 failed**（失败 `test_importing_backend_does_not_transitively_load_views` 子进程报 `OpenBLAS error: Memory allocation still failed after 10 retries`）；设进程级 `OPENBLAS_NUM_THREADS=1` 后 → **6 passed**（3.24s）；③ 合并跑 `test_architecture + test_schema.py + test_registry.py + test_app_info.py`（仅设 `OPENBLAS_NUM_THREADS=1`，未加 `aclshim`）→ **21 passed / 1 error**（`test_adapter_is_stateless_across_calls` 在 fixture `tmp_path` setup 报 `PermissionError [WinError 5]` 拒绝访问 `.../fixtures/pytest-of-Gingam`，未进入测试函数；其中 `test_package_schema_matches_design_asset` 已通过）；④ 设 `PYTHONPATH=temporary/aclshim`、`OPENBLAS_NUM_THREADS=1`、`QT_QPA_PLATFORM=offscreen` 后跑 `test_architecture + test_dataset_db/test_schema.py + tests/test_formats + test_app_info.py` → **74 passed in 3.23s**。这证实了 §13.2 记录的 `mode=0o700` DACL 与低提交内存环境约束在本机仍存在，不属于本次文档改动引起的回归。
4. CLI 与静态格式：`D:\soft\miniconda3\envs\x-anylabeling-cpu\python.exe anylabeling/app.py version` 输出 `4.3.2+fork.137`；链接/锚点脚本、Markdown 表列数检查、章节编号重复检查通过；提交前 `git diff --check` 与 `git status` 复核（不含任何代码或临时文件入库）。

**本轮未执行**：全量 pytest、真实桌面 GUI 交互/双窗口目视、真实模型推理/训练/导出全链路、`black`/`flake8`（已确认当前 conda 环境未安装 black/flake8/pre-commit，按规则未自行安装）。Task 2 的 MVC/SRP 结论与改进建议仅落在 §10.5 与本回复中，属分析建议而非已确认需求，故未写入设计书或 `开始.md` 待办表；如需把其中某项立项，请用户确认后另行授权与登记 T 编号。


**待办补充记录（2026-12-29 同日稍后，纯文档、版本仍 `4.3.2+fork.137`）：**按用户后续指令，`docs/开始.md` 待办表追加 **T34**（`LabelingWidget` 改继承 `QWidget` 单独立项）与 **T35**（`run_evaluation` 准备下沉 Qt-free，独立评估门面/CLI 视契约后置），本报告 §10.5.5 同步标注；其余三条架构建议仍待用户理解说明后决定是否登记。代码、schema、i18n 均未改动。


---

**T35 代码批次自检（2026-12-29，评估准备下沉 Qt-free；不升 fork 版本、仅本地提交不 push）：**版本仍为 `4.3.2+fork.137`（`app_info.py` 未改），代码基线在 fork.137 `69f77eb` 之上增加本次本地 `refactor(evaluation)` 提交（实际哈希以 Git 记录为准）。代码/测试改动仅 3 文件：新增 `anylabeling/services/evaluation/preparation.py`（142 行）与 `tests/test_evaluation/test_preparation.py`（14 用例），修改 `anylabeling/views/labeling/widgets/evaluation_panel.py`（文件 1372→1336 行，`run_evaluation` 974–1049 共 76 行）；`.ts/.qm`、schema、设计书均不改（设计书未绑定准备代码位置）。重算规模：`anylabeling` `.py` **619**（非生成 **618**）、`services/` **346**（仍 0 Qt/0 views）、`tests/` `.py` **263**、非生成 AST 类 **954/871**；`services/evaluation` **7** 文件/2756 行。`graph3` 实测：617→**618** 非生成文件、有内部依赖 **448** 文件，SCC 仍 **6 个/16 文件/最大 4**（新模块不入环），`views→services` 仍 **56** 文件。链接复核：报告本地链接 **486** 个（含 #L 锚点 **43** 个），0 断链、0 越界；Markdown 表列数 0 失配、章节编号 0 重复。验证结果（`tests/test_evaluation` 120 passed、`arch+i18n+schema+app_info` 31 passed 及既有跨测试 `QSvgRenderer` 缓存污染/原生 Qt abort 的隔离过程）如实记录于 §16 T35 条目。`开始.md` 同批完成：T35 标为已完成（含落点）、T16 行内 3 个未转义反引号竖线转义为 `\|`（全待办表 5 列齐整）、T36–T38 登记为待办并写明用户给定顺序弹性与建议顺序。


**T38 批次自检（2026-12-30，解 `triage→repository` 依赖环 + SCC 棘轮测试；不升 fork 版本，按用户明确指令随本地批次普通 push）：**版本仍 `4.3.2+fork.137`（`app_info.py` 未改）；代码改动仅 `services/dataset/triage.py`（1021→1044 行，0 处 import `repository`），测试改动仅新增 `tests/test_architecture/test_import_cycles.py`（3 项，图结果 `lru_cache` 缓存）。规模：非生成应用 `.py` **618**（`anylabeling` `.py` **619**）、`services/` **346**（0 Qt/0 views）、`tests/` `.py` **264**、AST 类 **955/872**；`graph3` 实测 SCC **6 个/sizes [3,3,3,2,2,2]/15 文件/最大 3**（`triage` 退出所有 SCC，残余包 `__init__` 边环如实记录 §10.1/§5.34）。提醒行为/schema/i18n 未变；验证 `273 passed` + `33 passed/2 subtests` + `20 passed` 全绿（过程与未跑项见 §16 T38 条目）。报告本地链接 **486** 个（含 #L 锚点 **43** 个），0 断链 0 越界；表列数与章节号复检一致。T34（改继承 `QWidget`）影响方案同日整理交付用户审阅（T34 仍为待办、未改继承代码），剩余待办 T34/T36/T37 建议顺序更新为 T36→T37→T34。


**T34 / fork.138 批次自检（2026-12-30，最新当前基线）：**版本 **`4.3.2+fork.138`**（`app_info.py` `__version__` 已升，`pyproject.toml` 经 `version.attr` 引用同一值；fork.138 升版依据为继承基类与公开方法面契约变化）。代码改动：`label_widget.py` 3 行（L108/L221/L1694）+ 新增测试文件 `tests/test_labeling/test_labeling_widget_qwidget_base.py`（5 项）；`label_widget.py` 规模仍为 **2271** 行文件/类 **2164** 行/**334** 方法，但 `LabelingWidget.__bases__` 为 `(QtWidgets.QWidget,)`（0 处 `super(LabelDialog`）。规模计数：非生成应用 `.py` **618**、`services/` **346**（0 Qt/0 views）、`tests/` `.py` **265**（T38 264 再 +1 本测试文件）、非生成 AST 类 **955/872**（未新增应用类）。结构报告已同步当前版本（L45/L68/基线行）、§5.11、新增 §5.35、§6/§8/§9.2（Mermaid 继承改 `QWidget`）/§10.5/§16；§9.1 历史总览与历史 fork.N/自检快照按约定保留。验证结论（`test_labeling` 571 passed/4 既有基线 failed + 定向全绿）见 §16。**最新链接复核：本地链接 486 个（含 #L 锚点 43 个），0 断链 0 越界**。剩余待办 T36/T37 未动代码。


**fork.139 缺陷修复批次自检（2026-12-30，当前最新基线）：**版本 **`4.3.2+fork.139`**（`app_info.py` 已升，`pyproject.toml` 经 attr 自动读取）。代码改动仅两行缺失 import（`canvas_renderer.py` `import copy`、`canvas_brush.py` `from PyQt6.QtCore import Qt`）+ 版本文件 + 新增 `tests/test_canvas/test_paint_missing_imports.py`（3 用例）；非生成应用 `.py` 仍 **618**、`services/` **346**（0 Qt/0 views）、`tests/` `.py` **266**（265+1）、AST 类 **955/872** 不变（未增删类）；`canvas_renderer.py` 895 行（894+1 import）、`canvas_brush.py` 1036 行（1035+1 import）。新增 §5.36、同步当前版本/基线行（并顺带修正 L45 上一批遗留的 `fork.137 为fork.137 为` 重复字面值）、§16 验证条目；`canvas`/`canvas_renderer`/`canvas_brush` 模块职责与依赖方向未变（仍不 import `canvas.py`，不新增内部文件边）。**最新链接复核：本地链接 486 个（含 #L 锚点 43 个），0 断链 0 越界**。


**T36 批次自检（2026-12-30，fork.139 内第二批，当前最新基线）：**版本保持 **`4.3.2+fork.139`**（本批 bug 修复已升一次版，T36 一致性修复与内部下沉共用该版本号，§八.4 不重复递增）。代码改动：新增 `services/dataset/maintenance.py`（999 行、4 个新类、0 Qt/0 views），改 `trash_dialog.py`/`dataset_center.py`/`file_session.py`/`file_list/controller.py` 四视图（移除三处闲置 `import shutil`）；测试新增 `test_maintenance.py`（23 项）、`test_trash_view_adapter.py`（2 项）并扩充 `test_trash_dialog.py`（+3 项，共 6 passed）。规模（`git ls-files` 口径）：非生成应用 `.py` **619**（含 resources 共 **620**）、`services/` **347**（0 Qt/0 views）、`services/dataset/` **23**（12,981 行）、`tests/` `.py` **268**、AST 类 **959/876**；设计书升 v2.23（§4.7 删除备份落点与暂存回滚、T36 维护段及变更记录），`开始.md` T36 标完成、剩余待办更新为 T37（实施中），CHANGELOG fork.139 增 §2 T36 子节。同步本报告正文 §1.1 计数、新增 §5.37、§10.5 表格行/第 4 点/待办块与建议 1、§16 验证条目（L45 版本说明仍为 fork.139 准确未变）。**最新链接复核：本地链接 485 个（含 #L 锚点 43 个），0 断链 0 越界**。

**T37 / fork.139 批次自检（2026-12-30，本批最终当前基线）：**版本保持 **`4.3.2+fork.139`**（`app_info.py` 未改；T37 为纯内部同行为重构本身不升版，本批版本号由绘制崩溃修复与 T36 数据可观察一致性修复支撑）。代码改动：新增 `views/labeling/host_protocols.py`（238 行、6 个 Protocol 类、纯 typing 零内部依赖边），`label_widget.py` 固定 `self.file_session`（`:308`）并复用于 48 个薄委托/属性（2 处兼容假宿主回退），`file_session.py`/`file_list/controller.py`/`annotation_editor.py` 加 `TYPE_CHECKING` 类型注解；`label_widget.py` 2275 行/类 2168 行/334 方法/`__init__` 260 行（115–374）。规模（`git ls-files`）：非生成应用 `.py` **620**（含 resources 共 **621**）、`services/` **347**、`tests/` `.py` **268**、AST 类 **965/882**。新增 §5.38，同步 §1.1/§5.11/§8.1/§10.3/§10.5/§16/§17 当前正文指标与 `__init__` 锚点（历史 fork 自检快照保留原值）。验证：全量 `test_labeling` 串行 4 块 **575 passed / 4 failed / 54 subtests passed**（0 新增回归）+ 定向各组全绿（详见 §16 T37 条目）。**最新链接复核：本地链接 485 个（含 #L 锚点 43 个），0 断链 0 越界；17 张表列数 0 失配、章节编号 0 重复。**

**fork.140 批次自检（2026-12-30，当前最新基线）：**版本 **`4.3.2+fork.140`**（`app_info.py` 已升，`pyproject.toml` 经 attr 自动读取；评估模型列表从全局共享改为按数据集持久化属用户可观察行为变化）。代码改动：新增 `services/evaluation/model_library.py`（259 行纯函数 Qt-free 模块，0 新类），`project_file.py` 加公开原子写 `write_project_file`，`evaluation_panel.py` 切数据集绑定列表并加 `_add_model_to_dataset_list`（类 1387 行/文件 1450 行/67 方法）；测试新增 `test_model_library.py`（10 项）并在 `test_evaluation_panel.py` +3 项、更新 1 项与 3 处夹具入场。规模（`git ls-files`）：非生成应用 `.py` **621**（含 resources 共 **622**）、`services/` **348**（0 Qt/0 views）、`services/evaluation/` **8**（3015 行）、`tests/` `.py` **269**、AST 类 **965/882** 不变。schema 仍 v5，i18n `.ts/.qm` 零修改；设计书升 v2.24（§6.8 评估模型来源与列表规则、§4.7 清单扩展键说明、文末变更记录），中文用户手册 §9.1 同步一条评估模型列表说明（英文手册按规则冻结不改），CHANGELOG 新增 `4.3.2+fork.140` 版本节。任务 2/3 仅分析未写代码、未新增 T 待办（待用户拍板方向后再登记/实施）。**最新链接复核：本地链接 485 个（含 #L 锚点 43 个），0 断链 0 越界；17 张表列数 0 失配、章节号 0 重复。**

**fork.141 批次自检（2026-12-30，当前最新基线）：**版本 **`4.3.2+fork.141`**（`app_info.py` 已升；数据库新增 `evaluation_model` 表 schema v5→v6 与用户可观察持久化变更升一次版并按 §八.8 push）。代码改动：`schema.py` 新增单一来源 `EVALUATION_MODEL_DDL`（12 列）、`SCHEMA_VERSION=6` 与 `PRAGMA user_version=6`，`connection.py` `_apply_v6_migration`/`MIGRATION_DESCRIPTIONS[6]`/`SCHEMA_DESCRIPTION`/`table_counts`，`schema.sql` 同步；`model_library.py` 改走 DB + `config_json` 快照（保 int 键 classes）与一次性 `.xalp` 迁移，`evaluation_panel.py` 改从库表读列表（只读会话导入仅写内存）；无新增 `.py` 文件，规模非生成应用 `.py` **621**、`services/` **348**、`tests/` `.py` **269**、AST 类 **965/882** 不变。schema 现为 **13 表/143 列/3 视图/21 显式索引**，已同步设计书 v2.25（§5.4/§6.8/§4.2.7 等）、讨论稿 v1.1（§4.1/§5.11/变更记录）、中文手册、`开始.md`（含 T39/T40 待办登记）；i18n 未变。新增 §5.40、给 §5.39 加取代说明，修正 §10.5 数据集存储行 T36 陈旧表述，同步 §8.1/§10.5/§16。**最新链接复核：本地链接 485 个（含 #L 锚点 43 个），0 断链 0 越界；17 张表列数 0 失配、章节号 0 重复。**


**fork.142 缺陷修复批次自检（2026-12-30，当前最新基线）：**版本 **`4.3.2+fork.142`**（`app_info.py` 已升，用户可观察缺陷修复按 §八.3 升版并自动普通 push）。代码改动：`store.py` 加 `latest_image_results_for_model`（315 行），`preparation.py` 加 `LatestModelSummary`/`build_latest_model_summary`（234 行、+1 dataclass 类），`evaluation_panel.py` 接合并视图（1496 行/类 1432/67 方法不变）；无新增 `.py` 文件，AST 类 **966/883**。schema 仍 v6（13 表/143 列/3 视图/21 显式索引），i18n 零改动。新增 §5.41、同步 §8.1 与 §10.5 评估行当前数值及 §16 验证条目、AST 当前计数；外部 CSV 单轮语义与对比窗口未动。**最新链接复核：本地链接 485 个（含 #L 锚点 43 个），0 断链 0 越界；17 张表列数 0 失配。**

**fork.143 批次自检（2026-12-30，当前最新基线）：**版本 **`4.3.2+fork.143`**（`app_info.py` 已升；UI tab 改名、单选图片属性新功能与 DB schema v6→v7 变化按 §八.3 升一次版并自动普通 push）。新增 4 个应用 `.py`（Qt-free `services/dataset/tag_groups.py` 610 行、视图控制器 `views/labeling/tag_groups_controller.py` 335 行、控件 `widgets/tag_groups_panel.py` 344 行与 `widgets/tag_group_manager_dialog.py` 439 行）与 2 个测试 `.py`；修改 `schema.py`/`connection.py`/`schema.sql`（schema v7：`tag_group` 7 列，全库 **14 表/150 列/3 视图/21 显式索引**），`label_widget.py`（2337 行/类 2230/334 方法，`__init__` 264 行）、`file_session.py`（3996 行/类 3896/112 方法）、`workspace.py`、`right_sidebar.py`、`operator/gate.py`、`operator/read_only.py`、`utils/batch_tags.py` 接入标签组刷新与单选约束。规模（`git ls-files`）：非生成应用 `.py` **625**、`services/` **349**（0 Qt/0 views，SCC 棘轮不变）、`tests/` `.py` **271**、AST 类 **972/889**。i18n 新增 38 源串（zh_CN/en_US 3717 条全完成，ja/ko 未译回退英文）并重编 `.qm`（幂等验证通过；`pylupdate6 --no-obsolete` 同时清理了 1136 条未使用历史条目）。设计书升 v2.27（§4.5/§5.4 等）、数据库讨论稿增补 v1.2（§4.1/§5.12）、中文用户手册更新（仅 `zh_cn`）、英文手册按规则冻结。新增 §5.42 并同步 §1.1/§8.1/§10.5/§16 当前数值，历史 fork 自检快照保留原值。

**fork.144 缺陷修复批次自检（2026-12-30，当前最新基线）：**版本 **4.3.2+fork.144**；修复 `widgets/tag_groups_panel.py` 在放大字体下给 `QLineEdit` 锁 24px 高与 3px focus 边框导致文字裁切/聚焦滚动挤压相邻行的显示问题，并统一小标题为“属性”（`Attributes` 上下文译文补齐）。无新增 `.py` 文件与 DB schema 变化（仍为 schema v7：14 表/150 列/3 视图）；非生成应用 `.py` **625**、`services/` **349**、`tests/` `.py` **271** 不变。定向测试与架构/i18n 合计 **37 passed**，离屏真实字体渲染目视通过；详见 §5.43 与 CHANGELOG fork.144。
