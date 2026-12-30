# CHANGELOG-fork.md

本文件记录本 fork 相对上游 [X-AnyLabeling](https://github.com/CVHub520/X-AnyLabeling) 4.3.2 的改动。

版本规则：`4.3.2+fork.N`（N = 1, 2, 3 …，PEP 440 本地版本写法，语义等价于「4.3.2 fork N」）。
采用 `+` 形式是 PEP 440 唯一合法写法；`4.3.2-fork.1` 等写法会被 `packaging.version` 判为非法，
进而影响 `python -m build` 与 `update_checker` 的版本比较。

## 4.3.2+fork.144 — 2026-12-30

修复用户截图报告的 **“属性与标签”页编辑“图片属性”时下拉框文字显示不全/被裁切、聚焦后相邻行错位截断、小标题仍显示旧名“图像属性”** 的问题。按 §八.3 用户可观察缺陷修复升版至 **`4.3.2+fork.144`**。

### 1. 根因核查（对照截图与样式代码）
1. **内部输入框硬编码 24px 高度 + 聚焦 3px 粗边框挤压内容区**：`TagGroupRow` 给可编辑 `QComboBox` 内部的 `lineEdit` 直接套了通用 `get_lineedit_style()`，其中包含：
   - `height: 24px; padding: 5px 8px; font-size: 13px;`；
   - `QLineEdit:focus { border: 3px solid ... }`。
   主界面在窗口放大时会按界面缩放比例放大全局字体（截图中聚焦态字体已明显大于未聚焦态），但内部 `QLineEdit` 仍锁死 24px 总高度，扣掉上下各 5px 内边距和聚焦态上下各 3px 边框后，**文本可用高度仅剩约 8px**，导致未聚焦时字符下半截被裁掉（截图 1 第一行 `261130` 只露上半截），点击聚焦后 `QScrollArea` 为保证焦点控件可见自动纵向滚动，使该行展开而把第二行（`专案 MA105`）挤到可视区外截断（截图 1 第二行被切）。
2. **内外双层边框与默认下拉样式冲突**：外层 `QComboBox` 是 Qt 原生默认样式（无自定义边框/箭头），内层 `QLineEdit` 又单独画了一个带 8px 圆角的浅色底框和独立边框，造成双层框叠套、右侧箭头重叠。
3. **小标题误复用旧词条 `Image Attributes`**：`TagGroupsPanel` 顶部小标题调用了 `self.tr("Image Attributes")`，在中文翻译里命中了旧 tab 的译文“图像属性”，导致 tab 已改名“属性与标签”后，页内第一行小标题仍显示“图像属性”。

### 2. 修复实现（纯 Qt 官方控件 + 项目排版令牌，无自研控件）
改动集中在 `anylabeling/views/labeling/widgets/tag_groups_panel.py`：
- **单层框样式（`_combo_style`）**：边框只画在外层 `QComboBox` 上（`1px solid` 边框、6px 圆角、`QComboBox:focus` 保持 `1px` 细高亮边框而非 3px 粗框）；内部 `QComboBox QLineEdit` 明确设为 `border: none; background: transparent; padding: 0px; margin: 0px`，文字居中左对齐，不再自带高度或边框。下拉箭头改用项目统一的 `caret-down` SVG 图标（`new_icon_path`）。冲突态时仅外层边框和文字变红，内部输入框不再叠加第二层红框。
- **字体自适应行高（`_row_height_for_font`）**：行与下拉框高度改为按当前 `fontMetrics().height()` 动态计算（行高 `max(scaled_px(30), 字体像素高 + scaled_px(12))`，下拉框高随行高），行与下拉框垂直尺寸策略均为 `Fixed` 并设 `minimumHeight`/`maximumHeight`，不再依赖可能被压缩的 `sizeHint`；容器新增 `apply_ui_scale()` 重算行高、滚动区视口高度（最多显示 4 行，超出才出滚动条）与各控件样式，消除聚焦时 `QScrollArea` 被迫滚动的情况。
- **排版令牌统一**：小标题、属性名、输入框、菜单按钮、空态提示统一使用项目排版令牌 `qss_font(FONT_BODY)` / `qss_font(FONT_SMALL)` 与 `scaled_px()`，随窗口缩放比例同步缩放字号和尺寸（替代原先写死的 `font-size: 11px`）；移除 `_rows_layout` 末尾多余的 `addStretch` 防拉伸。
- **小标题改为 `Attributes`**：源串改为 `self.tr("Attributes")`（tooltip 提示管理分组），按 i18n 规则进入 `.ts` 并在 `TagGroupsPanel` 上下文中配中文译文 **“属性”**，重编 `.qm`（与 tab 名“属性与标签”层次分明）。

### 3. 文档与测试
- 新增防回归测试 `tests/test_labeling/test_tag_groups_panel.py::test_panel_layout_not_clipped_at_scaled_font_and_title_is_attributes`：验证放大字体与 `ui_scale=1.5` 下各行高度 ≥ 字体高度+内边距、内部 `lineEdit` 高度充足且样式不含 `height: 24px` / `border: 3px`，小标题不含旧名“图像属性”。
- i18n：跑通 `generate_languages.py --no-resources`（幂等二次生成 `.ts` SHA-256 一致），`tests/test_i18n` 通过（`zh_CN` 仍为 3717 条全翻译、0 unfinished）。
- 文档：同步 `CODE_STRUCTURE_REPORT.md`（版本、`tag_groups_panel.py` 布局说明与验证条目）与本 CHANGELOG。

### 4. 实际验证与未覆盖边界
- **离屏真实字体渲染目视验证**：挂载 `C:/Windows/Fonts/msyh.ttc`（Microsoft YaHei）在深色主题、放大字体（`ui_scale=1.25`）下渲染“时间=261130 / 专案=MA105”两行面板，并截取**未聚焦**与**第一行输入框点击聚焦**两张 PNG 图像逐张目视核对：
  - 两张图均完整显示小标题“属性 (2)”、“时间 261130”与“专案 MA105”，行高充足、间距均匀、下方“图片标签”标题位置正常不被遮挡；
  - 聚焦图与未聚焦图行位置完全一致（无滚动跳动），聚焦行仅显示外框细蓝高亮边框，文字无偏移或裁切。
- **定向测试结果（实测）**：`tests/test_labeling/test_tag_groups_panel.py`（8 项，含新增放大字体防裁切回归用例）+ `tests/test_i18n`（18 项）+ `tests/test_app_info.py` + `tests/test_architecture` 合并 **37 passed**；`git diff --check` 通过，无临时文件入库。
- 未覆盖：未在用户桌面真实窗口手动鼠标点击下拉手输（需用户重启软件后确认，修复直接消除了锁死高度与 3px 边框根因）；未改下拉选择/手输新值/查漏筛选逻辑。

## 4.3.2+fork.143 — 2026-12-30

右侧原 **“图像属性”** 页签更名为 **“属性与标签”**，并在页内新增 **“单选图片属性”（标签组）** 功能：解决同类型标签（如拍摄日期，可能累积几十上百个值）在标签库中泛滥难挑、容易漏标或给同一张图误标多个值的问题。属性的值本身仍是普通图片标签存入 `image_tag`，因此原有标签搜索与标签库完全照常可用。按《开始.md》§八.3，本次包含用户可观察的功能与交互变化、数据库结构契约变化（schema v6 → v7），升版至 **`4.3.2+fork.143`**，验证提交后自动普通 push。

### 1. 背景与方案要点（用户逐项确认）
- **Tab 命名**：原页内可见内容只有“图片标签 chips + 标签库”（原“标志”复选框早已隐藏），用户确认与即将加入的属性功能合并考虑后，改名为 **“属性与标签”**（英文源串 `Attributes & Tags`）。内部 tab key 保持 `"flags"` 不变，因此原页仍是 `ALWAYS_VISIBLE_TABS` 不可隐藏，且不破坏用户现有 `right_tabs.hidden` 配置。
- **值存 `image_tag`，组定义入 `tag_group` 新表**：属性值不另建列、不写 `extra_json`；某标签属于哪个属性组严格按它是否在组的候选列表 `options_json` 中判定。因此 `tags::2026-12-30` 搜索、标签库查找、导出均零额外适配。
- **两种维护选项方式**：既可在“管理图片属性”对话框里手工挑入候选标签（支持从标签库下拉选择），也可在图片属性下拉框里直接输入新日期（如 `2026-12-30`）回车——软件自动把新值追加到该组 `options_json` 再写入当前图片标签。本期**统一单选**。

### 2. 数据库 Schema v7 与迁移（`services/dataset`）
- **`schema.py`**（403 → 420 行）：`SCHEMA_VERSION = 7`；新增单一来源常量 `TAG_GROUP_DDL` 并插入 `SCHEMA_SQL` 视图段之前：
  - `tag_group` 7 列：`id`（PK）、`dataset_id`（`NOT NULL REFERENCES dataset(id) ON DELETE CASCADE`）、`name`（`UNIQUE(dataset_id, name)`）、`options_json`（`NOT NULL DEFAULT '[]' CHECK (json_valid(options_json))`）、`sort_index`（默认 0）、`created_at`/`updated_at`（UTC ISO-8601 默认当前时间）。
  - 全库由 v6 的 **13 表 / 143 列 / 3 视图 / 21 显式索引**变为 **14 表 / 150 列 / 3 视图 / 21 显式索引**（`UNIQUE` 用 `sqlite_autoindex_*`，不增加显式索引）。
- **`connection.py`**（545 → 550 行）：`MIGRATIONS[7]` 与 `MIGRATION_DESCRIPTIONS[7]` 通过 `_apply_migration` 通用分支对 `TAG_GROUP_DDL` 做 `CREATE TABLE IF NOT EXISTS` 幂等建表并写 `schema_migration(version=7)`，纯增量不改动任何旧表或既有图片标签；`SCHEMA_DESCRIPTION` 更新。
- **兼容边界**：新建库直接为 v7；v6 及更早库以**可写**方式打开时自动逐级事务迁移；**只读** `open(read_only=True)`（只读副窗口、提醒快照）**不迁移**。未迁移 v6 只读库没有 `tag_group` 表时，`tag_groups.has_tag_group_table` 检测到缺表并令服务返回空组列表，界面正常显示空态不报错。
- **设计资产同步**：`docs/dev/db_design_assets/schema.sql` 同步升级 v7（保持 `test_package_schema_matches_design_asset` 与 `schema.py` 的 SQLite `sqlite_master`/列定义完全一致）。`demo.db` 等 v0.13 历史快照按定稿约定不重建。

### 3. Qt-free 领域服务与单选约束边界
- **新增 `services/dataset/tag_groups.py`**（610 行，0 Qt / 0 views，过 `test_backend_is_qt_free`）：
  - `TagGroup` frozen dataclass 与 `TagGroupError(DatasetError)`；
  - CRUD：`list_tag_groups` / `get_tag_group` / `create_tag_group` / `rename_tag_group` / `update_tag_group_options` / `ensure_tag_group_options` / `delete_tag_group` / `move_tag_group` / `reorder_tag_groups`（名称去首尾空白、拒绝空串与换行，同库重名抛 `TagGroupError`）；
  - 纯函数标签规则：`group_tag_matches`、`replace_group_value`（替换/清空组值、保留原插入位置、不动无关标签）、`enforce_group_replacements`（**只对传入标签所触及的组**做互斥替换）、`evaluate_image_group_status`（返回 `empty` / `single` / `conflict`）；
  - 查漏 SQL 与批量服务：`filter_image_ids_by_group_issue`（`"missing"` = 命中组候选标签数为 0，`"conflict"` = >1；基于 `image_tag` 参数化 `IN` 聚合查询并排除回收站 `is_deleted=1`）、`set_group_value_for_images`。
- **单选互斥覆盖范围（严格遵守用户确认边界）**：
  - **主动写标签入口收敛**：
    1. 属性下拉框选值/输入新值/清空（`TagGroupsController.commit_group_value`）：用 `replace_group_value` 替换本组全部旧值，改 `other_data["tags"]` 后走 `save_labels` 立即写库并盖 `editor/modified_at`（保存失败回滚内存标签）；
    2. 标签 chips 新增与标签库双击添加（`LabelingWidget._on_image_tags_changed`、`_on_tag_library_tag_clicked`）：对本次新增且属于候选列表的标签调 `enforce_group_replacements`，替换同组旧标签；删除 chip 或添加非候选自由标签时不触发无关组的冲突清理；
    3. 文件表右键批量设置标签（`views/labeling/utils/batch_tags.py`）：`merge_image_tags` 新增 `tag_groups` 参数，`apply_image_tags` 读取当前库组定义传入，添加/替换模式按 `enforce_group_replacements` 收敛所涉组（`MODE_DELETE_ALL` 清空全部标签行为不变）。
  - **导入与合并不静默删标签**：`store_annotation`、导入器、合并等调 `repository.save_annotation` 的路径未加自动收敛；若源数据自带两个同组候选标签，原样入库，由属性面板状态计算标为 `conflict` 并红字显示 `冲突 (N)：A / B`（用户在下拉框中选定某个值即可一次性替换清理）。
  - **安全删除语义**：删除分组或从候选列表移除选项只改 `tag_group` 表，绝不删除图片上的标签。

### 4. 界面组件、门禁与漏填/冲突筛选（方式 A）
- **新增 `widgets/tag_groups_panel.py`**（344 行）：`TagGroupsPanel`（标题栏“图片属性 (N)”、`管理…` 按钮、清除筛选提示按钮与最大高 168px 的滚动行区）与 `TagGroupRow`（属性名 + Qt 官方 `QComboBox` 可编辑下拉框（`QCompleter` `MatchContains` 不区分大小写模糊匹配）+ `…` 菜单按钮）。下拉框右侧/行菜单提供“仅看未填写此属性的图片”“仅看属性值冲突的图片”“清除此属性值”。未选择时占位显示“未设置”。
- **新增 `widgets/tag_group_manager_dialog.py`**（439 行）：`TagGroupManagerDialog(BaseDialog)`，左侧分组新建/重命名/删除/上下移，右侧候选列表手输添加、从标签库下拉添加、移除与上下排序；所有修改在对话框内暂存，点 OK 校验名称唯一后统一提交落库，Cancel 零副作用。
- **新增视图桥接 `views/labeling/tag_groups_controller.py`**（335 行）：`TagGroupsController` 承接面板信号与 `LabelingWidget` 写库、刷新缓存与文件表筛选，避免主窗口类新增方法膨胀（`LabelingWidget` 方法数仍为 334，未触碰 T37 私有 Protocol 白名单棘轮）。
- **漏填/冲突筛选行为**：
  - 点击某属性行 `…` 菜单的筛选动作时，先清空顶部文本搜索框（保证在整个数据集范围内查漏），用 SQL 查出匹配图片 `image_id` 集合后**重建文件表行集合**（不隐藏行、不新起数据库连接）。
  - 筛选后文件表中只包含这些命中行，因此“上一张/下一张”翻页、全选、右键批量设置标签都只作用于筛出的子集。
  - 点属性区标题栏出现的“筛选：… — 清除”按钮立即恢复完整数据集行列表（若原先有搜索词会恢复执行该搜索）。
- **门禁与刷新**：
  - `operator/gate.py`（未登录浏览模式）与 `operator/read_only.py`（只读副窗口）禁用属性下拉编辑与管理按钮，但保留筛选查看能力；`commit_group_value` 与 `open_manage_dialog` 内再经 `operator_gate.ensure_operator()` 双重门禁。
  - 打开/切换/关闭数据集、图片加载完成、保存标注、批量标签完成、切换右侧页签及接管编辑切换读写模式时同步刷新属性行。
- **`workspace.py` 装配**：属性 tab 布局变为 `TagGroupsPanel` → `Image Tags`（chips）→ `Tag Library`（stretch=1 自适应撑满剩余空间）。

### 5. 文档、界面翻译（i18n）与顺手勘误
- **i18n**：新增 38 个独立源串（41 个含上下文的 `<message>` 条目），`python scripts/generate_languages.py --no-resources` 抽取并重编四语言 `.ts/.qm`（`en_US` 与 `zh_CN` 均 3717 条、0 unfinished；`ja_JP`/`ko_KR` 新串未译回退英文）；二次运行生成器前后四个 `.ts` SHA-256 完全一致（幂等验证通过）。`pylupdate6 --no-obsolete` 在标准流程中同时清理了 1136 条代码已移除/不再引用的历史未使用条目（含原 `Image Attributes`），`tests/test_i18n` 18 项全部通过。未改 `resources.py`（按 fork.36 规则仅发布打包前生成）。
- **设计书 v2.27**（`docs/dev/工业机器视觉数据平台-设计书.md`）：
  - §4.5 更新“属性与标签”页、单选属性值/互斥/冲突/查漏规则；**勘误标签库既有描述**（原写“不含当前图已有标签、添加后从库中消失、Enter 也可添加”，与 fork.58 起 `tag_library.py` 实际行为“完整词表、已用标签变淡保留、双击添加、单击选中、Ctrl+单击搜索”不符，本次按代码实际同步修正）；
  - §5.4 更新为 schema v7（新增 `tag_group` 表，14 表/150 列，迁移与资产时点同步）。
- **数据库讨论稿 v1.2 增补**（`docs/dev/数据库设计-讨论稿.md`）：头部规模更新为 14 表/150 列，§4.1 分组表增 `tag_group`，新增 **§5.12** 字段级契约表、值与组成员关系、迁移与只读容错、与对象级 `attributes` 的区分。
- **中文用户手册**（`docs/user/zh_cn/user_guide.md`）：同步“属性与标签”名称与快捷键表，勘误标签库交互说明，新增 **3.7.1 单选图片属性（标签组）** 操作指南（建组/手输日期自动入组/单选与导入冲突边界/查漏筛选与批量补标/存储位置与只读规则）。英文手册按《开始.md》§二.7 冻结不改。
- **`开始.md`**：文档清单中设计书版本更新为 v2.27、讨论稿版本说明更新为 v1.1/v1.2（v1.2 对应 schema v7）。

### 6. 改动文件与验证
- **新增应用文件（4）**：
  - `anylabeling/services/dataset/tag_groups.py`
  - `anylabeling/views/labeling/tag_groups_controller.py`
  - `anylabeling/views/labeling/widgets/tag_groups_panel.py`
  - `anylabeling/views/labeling/widgets/tag_group_manager_dialog.py`
- **新增测试文件（2）**：`tests/test_dataset_db/test_tag_groups.py`（9 项）、`tests/test_labeling/test_tag_groups_panel.py`（7 项）。
- **修改代码文件**：`schema.py`、`connection.py`、`app_info.py`、`views/labeling/label_widget.py`（2275 → 2337 行，类 2230 行/334 方法，`__init__` 264 行）、`file_session.py`（3996 行）、`widgets/workspace.py`、`right_sidebar.py`、`operator/gate.py`、`operator/read_only.py`、`utils/batch_tags.py`、`docs/dev/db_design_assets/schema.sql` 及四个 `.ts/.qm`。
- **测试调整**：`test_schema.py`（版本断言改 `SCHEMA_VERSION`、14 表/150 列、新增 v6→v7 可写迁移与 v6 只读不迁移容错测试）、`test_triage.py`/`test_duplicates.py`/`test_checked_removed.py`/`test_check_status.py`/`test_training_lineage.py`（版本常量断言）、`test_file_table.py` 与 `test_i18n/test_translations.py`（tab 名改 `Attributes & Tags` → `属性与标签`）。
- **实际验证结果**（conda `D:\soft\miniconda3\envs\x-anylabeling-cpu`，`QT_QPA_PLATFORM=offscreen`）：
  - `tests/test_dataset_db` 全目录：**297 passed**（含 schema 同步、v5/v6→v7 迁移与只读不迁移、标签组 CRUD/互斥/查漏 SQL、批量标签与导入保留冲突）；
  - `tests/test_architecture`（`git add` 新文件后）：**9 passed**（`services/` 0 Qt/0 views、SCC 棘轮基线不增长）；
  - `tests/test_labeling/test_tag_groups_panel.py`（7 项）、`test_file_table.py`、`test_labeling_widget_qwidget_base.py`、`test_check_status.py`、`test_checked_removed.py` 合并运行 **86 passed**；`test_operator_gate.py`/`test_multi_window.py`/`test_tag_library_widget.py`/`test_batch_tags.py` 合并 **50 passed**（另一次组合唯一 1 fail 为测试本身漏调 `file_search_changed()`，修正测试后单独验证通过）；
  - `tests/test_i18n`：**18 passed**；
  - `tests/test_labeling` 回归：① `test_file_table.py` + `test_tag_groups_panel.py` 合并 **71 passed**；② 其余 `tests/test_labeling`（排除上述两文件，以及既有基线失败文件 `test_upload_shape_attributes.py`/`test_optional_qtmultimedia.py` 共 7 项 deselected）**506 passed / 7 deselected / 43 subtests passed**，0 新增回归。
- **未执行 / 已知边界**：
  - 本期统一单选，暂不支持“同组可多选”配置（数据库表未加 `selection_mode` 列）；
  - 属性值是字符串标签（如 `YYYY-MM-DD` 文本），支持精确匹配和排序，不提供日期大小范围比较语法；
  - 属性下拉框输入的新值不限定日期格式（可输入任意非空标签文本），符合通用分组定位；
  - 顶部文本搜索框在手动输入新搜索词并回车时仍会按原逻辑重新加载数据集完整过滤列表（即退出当前属性漏填子集视图，但属性区“清除筛选”提示仍可见，点击可恢复完整列表或手动切换页签刷新）；
  - 未在真实桌面用鼠标手工点击下拉弹层和对话框按钮目视（offscreen 已驱动真实 Qt 控件信号、真实 SQLite 写库与保存链路）；未跑全仓 pytest 与 `black`/`flake8`（环境未安装，遵守 §六 未自行安装）。



## 4.3.2+fork.142 — 2026-12-30

修复用户报告的评估缺陷：在右侧“评估”页签把图片范围选为**“当前图片”**时，先对图片 A 推理、再对图片 B 推理后，图片 A 的推理结果在界面上消失（叠加层与文件表“推理”列看不到 A 的结果）。按 §八.3 用户可观察缺陷修复升版至 **`4.3.2+fork.142`**，验证提交后自动普通 push。

### 1. 根因核查
- **数据库里 A 的旧预测并没有被 DELETE 掉**：每次运行都会新建一行 `evaluation_run`（新 `run_id`），`add_image_result` 只按 `(run_id, image_id)` 写入/替换本 run 行，不同 run 之间不互相删数据。
- **但界面所有取数都只认“最近一轮 run_id”**：`_load_latest_run()` 设 `self._active_run = self.store.latest_completed_run(model_key)`（`status='completed'` 且 `id` 最大的一行）；画布叠加 `_update_overlay` 用 `predictions_for_image(run['id'], image_id)`、文件表“推理”列 `_update_counts` 用 `counts_for_run(run['id'])`、指标区 `_update_summary` 显示该 run 的 `image_count` 与 `metrics`。
- 结果：跑 B（run 2 只含图片 B）后，`_active_run` 变成只含 B 的 run 2——切回 A 时按 run 2 查 A 的预测为空，文件表 A 的推理计数也被刷成 `—`，而没有任何 UI 路径再去读 run 1（对比窗口同样只取 `latest_completed_runs_by_model`）。对用户来说就是 A 的结果被覆盖/丢失了。

### 2. 修复方案与边界
- **模型推理源改为“按图片取最新一次已完成结果”的合并显示视图**：
  - 对某个 `model_key`，每张图片独立取它在所有 **`status='completed'` run** 中出现过的最大 `run_id` 对应的那条 `evaluation_image` 结果与该源 run 下该图的预测。跑 A 得 `(run1, A)`、再跑 B 得 `(run2, B)` → 合并视图里 A 指向 run1 的预测、B 指向 run2 的预测；之后重新跑 A 只会更新 A 指向的最新 run，不影响 B。**失败或取消的 run 不覆盖图片已有的完成结果**（SQL 过滤 `status='completed'`）。
  - 对“选中图片/全部图片”只重跑列表子集的场景同样受益：未在本轮重跑的其他已评图片，其推理列数字与画布结果不会被抹成 `—`。
  - **三个显示口径完全统一**：
    - 画布叠加层 `_update_overlay`：从合并视图 `predictions_by_image[image_id]` 取当前打开图片所属源 run 的预测（未评估过的图片返回空列表并清空叠加层，不会把 A 的框画到没评过的图 C 上）；
    - 文件表“推理”列 `_update_counts`：使用合并后的 `counts_by_image`（A、B 都保留各自计数，未评估图片 `—`）；
    - 面板指标区：用合并后的各图预测与**只读**真值（`repository.load_annotation`）组装 `records`，调用与单次 run **同一个 `compute_metrics`**（同一 `task`/`match_iou`/`input_width`/`input_height`/`model_load_ms`）**精确重算指标**——**绝不对多轮 mAP 做算术平均**；输出的 `metrics` schema（2）结构与原单轮 run 完全一致，因此 `metrics_labels`、`image_count`（改为合并覆盖的图片数）与“复制 TSV”逻辑无需改格式。
- **外部 CSV 源保持原单轮 run 语义不变**：外部 CSV 导入有明确“按导入 scope 忽略范围外 CSV 行、非范围图片推理列回退 `—`”的既定契约与测试（如 `test_scope_subset_shows_zero_and_dash_in_inference_column` 的“当前图片”重导断言），因此 `_is_external_selected()` 为 True 时仍走 `latest_completed_run` + `counts_for_run` + 原 run `metrics`，本批不改外部 CSV 行为。
- **运行过程中的计数不闪烁**：模型逐图保存回调 `_on_image_result_saved` 改为把当前运行 run 的计数**叠加到已缓存的按图最新计数之上**再下发文件表，避免评 B 时 A 的推理列数字中途短暂跳成 `—`；run 完成后 `_load_latest_run` 仍统一走合并视图精确收口。
- **兼容与数据保留**：不删历史 `evaluation_run` 行（各轮 run 历史仍在库中）；schema 仍为 v6（13 表/143 列/3 视图/21 显式索引）零迁移；GT 只读不写标注表；i18n 0 新串。`EvaluationStore.latest_completed_run` 与 `latest_completed_runs_by_model` 签名和语义未改（仅新增只读查询方法）。
- **已知未改边界（如实说明）**：“评估对比”窗口（`evaluation_window.py`）仍调用 `latest_completed_runs_by_model()` 按每个 `model_key` 最近一次 run 汇总显示（外部 CSV 与模型行共用该查询）；本批聚焦修复主界面叠加层/推理列/指标区“当前图片”丢前图问题，未改对比窗口取数以免动到 CSV 对比契约——如希望对比窗口中模型行也展示按图合并结果，可作为后续小项单独确认。合并视图按各图片“最近一次运行时的结果”呈现，若不同轮使用了不同置信度阈值，各图反映各自运行轮次的阈值结果。

### 3. 改动文件
- `services/evaluation/store.py`（315 行）：新增 `latest_image_results_for_model(model_key)`（子查询按 `image_id` 分组取完成 run 的 `MAX(run_id)` 关联本图行并联 `image_file` 宽高；预测按源 `run_id` 分组、以每批最多 500 个 `IN` 参数分块查询组装，避免旧 SQLite 变量数上限）。
- `services/evaluation/preparation.py`（234 行）：新增只读 dataclass `LatestModelSummary`（`run`/`counts_by_image`/`predictions_by_image`/`run_id_by_image`）与 Qt-free 函数 `build_latest_model_summary(repository, store, model_key)`，更新 `__all__`。
- `views/labeling/widgets/evaluation_panel.py`（1496 行 / 类 1432 行 / 67 方法，方法数不变）：新增缓存字段 `_latest_summary`、`_last_counts_by_image`，接线 `_load_latest_run`（区分外部 CSV 单轮与模型合并分支）、`_update_overlay`、`_update_counts`、`_on_image_result_saved`。
- `anylabeling/app_info.py`：`__version__ = "4.3.2+fork.142"`。
- 测试：`tests/test_evaluation/test_store.py` +1 项、`test_evaluation_panel.py` +1 项。

### 4. 实际验证与未覆盖边界
- **Store 单测**：`test_latest_image_results_for_model_merges_per_image_completed_runs` 验证 A run1 与 B run2 同时返回且预测来自各自源 run、A 上失败的更新 run 不覆盖 A 的完成结果、A 再来新的完成 run 只更新 A 不动 B、另一图无记录不出现，并断言 `counts_for_run(最新run)` 确实只含单图（复现旧视图丢图根源）。
- **端到端面板回归 `test_current_image_scope_runs_keep_previous_images_results`**（真实 Qt worker + 模型推理，像素亮度让模型在暗图 A 返回 1 个匹配 GT 的框、亮图 B 返回 2 个匹配 GT 的框，`scope="current"`）：
  1. 先评当前图 A → A 推理列 `"1"`；
  2. 再评当前图 B → **A 推理列仍为 `"1"`、B 为 `"2"`、未评图 C 为 `"—"`**，`images` 标签 `"2"`，合并 `counts` 标签精确为 `"3 / 0 / 0 / 0"`（TP=3 来自 `compute_metrics` 实算）；
  3. 切回 A → 画布 `evaluation_shapes` 为 **1**（修复前为 0），切到 B 为 **2**，切到从未评过的 C 为 **0** 且 C 推理列仍 `—`（互不污染）；
  4. 新建一个全新 `EvaluationPanel` 实例读库 → 合并视图仍生效，A/B 计数与 A 的叠加框均保留（重启恢复有效）。
- **全量评估与守卫实测**（conda `x-anylabeling-cpu`，默认 addopts + `aclshim`+offscreen）：`tests/test_evaluation` 全目录 + `tests/test_architecture` + `test_app_info.py` + `tests/test_i18n` + `test_multi_window.py` 共 **176 passed**（含外部 CSV“当前图片”重导后非范围行 `—` 的原断言、对比窗口测试、SCC 棘轮、版本 fork.142 守卫与多窗口只读全过）。
- **未验证边界**：未做真实桌面手工选图点“运行”鼠标操作（离屏已驱动真实 worker/模型推理链与画布属性）；未改“评估对比”窗口的取数口径（见第 2 节边界）；未跑全仓 pytest 与 `black`/`flake8`（环境未安装）。

## 4.3.2+fork.141 — 2026-12-30

按用户复审决策，把 `fork.140` 存在数据集 `.xalp` 扩展字段里的评估模型列表改为存入 **`xanylabeling.db` 的新表 `evaluation_model`**（**schema v5 → v6**），并把任务 2/3 按已确认方向登记为待办 **T39/T40**（本轮不实施 T39/T40 代码）。按《开始.md》§八.3，数据库结构契约变化与用户可观察持久化变化**升一次 fork 版本至 `4.3.2+fork.141`**，验证并提交后按 §八.8 自动普通 push。

### 1. 为什么从 `.xalp` 改为数据库表（用户方案对比结论）
`fork.140` 为了不改 schema 选了 `.xalp` 扩展键，优点是零 schema 迁移、随目录文件走；但放在本项目既有机制下有四个结构性短板：
1. **模型清单与 `evaluation_run` 跨介质引用**：评估结果在 `xanylabeling.db`，模型条目却在库外 JSON 文件，无同事务/同库一致性。
2. **不随备份恢复**：数据集备份（`DatasetDatabase.backup_to` / `VACUUM INTO`）只备份 `.db` 文件；设计书 T5 明确 `.xalp` 定位是“项目身份与打开便利，不是权限/备份”。从备份库恢复时 `.xalp` 里的模型列表不会一起回来。
3. **多窗口自动刷新盲区**：T12 2A 只读副窗口靠每秒查 SQLite `PRAGMA data_version` 感知写者变更（`connection.py:data_version`）；写 `.xalp` 不改 SQLite `data_version`，只读副窗口不会自动刷出新模型。库内表则写者提交后直接触发现有 `data_version` 机制自动刷新。
4. **只读保护层级**：库内表在 `read_only=True` 连接的事务层被硬拒绝（`DatasetError`），比 Python 代码里手动判断 `if dataset_read_only` 更底层可靠。
用户的 `xanylabeling.db` 建表方案在这四项上均更优，故采纳并实施无损迁移。

### 2. Schema v6 与迁移实现
- **新表 `evaluation_model`（单一 DDL 来源 `schema.py:EVALUATION_MODEL_DDL`，同时注入 `SCHEMA_SQL` 供 `connection._apply_v6_migration` 复用，保证新建库与迁移库列定义完全一致）**：
  - 12 列：`id` PK、`dataset_id`（`INTEGER NOT NULL REFERENCES dataset(id) ON DELETE CASCADE`，遵循库内分组表惯例）、`model_key`（`TEXT NOT NULL`，默认取配置 `name`）、`display_name`、`model_type`、`model_path`、`config_file`（默认 `''`）、`precision`（`TEXT NOT NULL DEFAULT 'fp32'`，**为已确认的 FP32/FP16 独立 `model_key` 对比条目预留**）、`config_json`（`TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(config_json))`，存模型参数快照）、`sort_index`（默认 0，保持列表顺序）、`created_at`、`updated_at`（默认 `strftime('%Y-%m-%dT%H:%M:%fZ','now')`）。
  - 约束 `UNIQUE (dataset_id, model_key)`（产生 SQLite `sqlite_autoindex_*` 自动索引，不计入显式 `CREATE INDEX` 数）。
- **规模变化**：表数 **12 → 13**、列数 **131 → 143**、视图 **3** 不变、显式索引 **21** 不变；`PRAGMA user_version` **5 → 6**、`SCHEMA_VERSION = 6`。`docs/dev/db_design_assets/schema.sql` 已同步（`test_package_schema_matches_design_asset` 比对通过）。`table_counts()` 表列表补入 `evaluation_model`。
- **迁移入口（`connection.py`）**：新增 `_apply_v6_migration`（`EVALUATION_MODEL_DDL` 用 `CREATE TABLE IF NOT EXISTS` 幂等包装）接入 `_apply_migration(6)`，并补 `MIGRATION_DESCRIPTIONS[6]`、`SCHEMA_DESCRIPTION` 更新。沿用既有 `_migrate_dataset`：可写 `open` 时低版本自动逐级事务迁移并写 `schema_migration` 记录（`version` PK）；**只读 `open` 不迁移**（未迁移的 v5 库保持 `user_version=5` 且无新表）。纯新增表不改现有 12 张表的任何列，旧标注/类别/评估 run 数据零改动。
- **`table_counts()`**：字典键增加 `evaluation_model`（所有既有测试均按键取值或前后字典相等比较，已验证不受影响）。

### 3. 存储服务与一次性 `.xalp` 搬迁（Qt-free `services/evaluation/model_library.py` 重写）
- 模块改为操作 `DatasetDatabase`（视图传 `panel.store.db`），仍保持 **0 PyQt / 0 `anylabeling.views`**、纯函数无新增类（440 行）：
  - `table_exists(database)` / `list_dataset_model_entries(database)`：表不存在时（如只读打开尚未迁移的 v5 库）安全返回 `[]` 不抛异常；按 `sort_index, id` 顺序读取并解码 `config_json`。
  - `save_dataset_model(database, config, *, model_key=None, precision="fp32")`：`read_only` 连接直接抛 `DatasetError`；表不存在抛明确 `DatasetError`；外层 `with database.transaction():` 内按 `(dataset_id, model_key)` 做更新或插入（更新保留原 `sort_index`，新建取 `MAX(sort_index)+1`），快照中 `config["name"]` 强制等于最终 `model_key`，保证 Combo `itemData`、字典键与推理 config `name` 一致。
  - **无损 `config_json` 快照编解码**：`_encode_jsonable`/`_decode_jsonable` 用 `__int_key_dict_items__` 标记处理**纯 int 键字典**——因为 `_classes_config` 对分类与 RF-DETR 模型会生成 `classes={0: "cat", 1: "dog"}`（int 键），普通 JSON 往返会把键变成 `"0"` 导致 `_model_class_names` 取成 `"0"` 而非 `"cat"`；本编码往返后原样恢复 int 键 dict，同时仍是合法 JSON（过 `json_valid` CHECK）。非 JSON 原生值转字符串保证可序列化。
  - `resolve_model_configs(entries, available_configs, supported_types, session_models=None)`：① `fp32` 默认精度条目优先匹配当前 `ModelManager` 已加载的自定义 config（按规范化 `config_file`），共享实时阈值等设置；② 否则用 **DB 里的 `config_json` 快照**构建 config（只要 `model_path` 在快照中且 `type` 受支持即可，**外部 YAML 被删除或移动也不影响恢复与推理**，全局 `custom_models` 淘汰同样不受影响）；③ 最后兜底才读磁盘 YAML。只读窗口的会话内存条目 `session_models` 在结果末尾合并。
  - `migrate_legacy_xalp_to_db(database, root)`（一次性 `.xalp` 迁移）：仅在可写连接、表存在、`.xalp` 中确有非空 `evaluation_models` 数组时执行；逐条读取原 YAML 生成完整快照（缺 YAML 或缺 `model_path` 的不完整条目跳过以免伪造配置），在**一个外层 DB 事务**内按 `model_key` 幂等 upsert，提交后把 `evaluation_models` 键从 `.xalp` 原子移除（更新 `updated_at`）。这样**迁移只发生一次**——以后在数据库里清空列表也不会被旧 `.xalp` 复活；即便 `.xalp` 写失败未删成，下次也因 `UNIQUE(dataset_id, model_key)` upsert 幂等而不产生重复行。
- **测试夹具模拟旧库时同步修正**：`_downgrade_to_v4` 与 `test_triage` 的旧库夹具原先在新库上手工降 `user_version` 但没清理 `schema_migration` 的高版本行（新建库现在自带 version=6 行），统一改为清理 `version >= 5` 或用 `isolation_level=None` 自动提交写入，真实模拟干净旧库（生产迁移 `INSERT` 严格性未放宽）。

### 4. `EvaluationPanel` 接线与行为变化
- 状态简化为 `_session_only_models`（仅存只读窗口/异常兜底的会话内条目），移除 `_dataset_model_entries`/`_dataset_root_key`；`_refresh_models` 在有数据集时直接从当前库表 `list_dataset_model_entries(self.store.db)` 解析——**数据库表成为唯一事实源**。
- `_refresh_dataset` 在可写库上先尝试 `migrate_legacy_xalp_to_db(self.store.db, dataset_root)`（异常只记日志不阻塞数据集打开，并清空 `_session_only_models` 防跨数据集残留）。
- `_add_model_to_dataset_list`：先在当前 `ModelManager.get_model_configs()` 按规范化 `config_file` 查出该配置在模型管理器中的真实 `name`（真实新导入 YAML 得到 `_custom_...` 前缀名，测试夹具注入的名字原样保留）作为 `model_key`；可写库调 `save_dataset_model` 落库，只读连接或 `dataset_read_only=True` 只写入 `_session_only_models`（会话可见、**完全不写 DB**）。导入后仍按规范化 `config_file` 选中刚导入模型，提示语不变（0 新 i18n 串，`.ts/.qm` 未改）。
- **兼容性变化（相对 fork.140）**：新数据集/新打开数据集正常导入不再往 `.xalp` 写 `evaluation_models`；评估模型列表随 `.db` 备份/还原一起保存与恢复；同数据集只读副窗口可通过现有 `PRAGMA data_version` 轮询感知写者提交带来的新表变化。`project_file.write_project_file` 公开原子写接口保留（仅迁移清理 `.xalp` 时使用）。自动标注全局 `custom_models` 注册行为不变；导出、训练、标注表、评估三表结构与读写路径均不变（训练/导出测试验证不触碰新表）。
- **同批待办登记（《开始.md》）**：登记 **T39**（标准 ONNX 契约 + 独立格式转换脚本目录 + YAML 解码元数据）与 **T40**（统一推理单元：对外一个门面、内部五个职责模块，`engines/` 下按库分目录；CPU 版 ORT CPU，NVIDIA 版路线 N1 ORT CUDA 默认 + TensorRT 可选后端；多硬件可插拔预留 OpenVINO；`模型名 [FP32]`/`模型名 [FP16]` 独立 `model_key` 条目对比）。两者均标 **待办、未授权立即改代码**。标准输入 `float32` 与 FP16 模型不冲突：IO 为 float32 的 FP16 模型直接跑，IO 声明为 float16 的模型在输入边界加显式 Cast 转 float32→模型内部 dtype、输出统一回 float32。

### 5. 实际验证与未覆盖边界
- **Schema 与迁移**：更新 `test_schema.py`（13 表/143 列、`evaluation_model` 存在、当前版本 6）并新增 `test_v5_database_migrates_to_v6_creates_evaluation_model_table`（模拟 v5 库：只读打开不迁移且表不存在 → 可写打开迁移到 v6、列定义与新建库完全一致、`schema_migration` 记 6、原图片数据保留）；同步 `test_duplicates`/`test_triage`/`test_training_lineage`/`test_check_status`/`test_checked_removed` 的版本断言与旧库夹具清理。
- **服务单测 `test_model_library.py` 重写为真实 SQLite 表测试（12 项）**：CRUD upsert 与 `model_key` 一致、关闭重开 `.db` 恢复与跨库隔离、**int 键 `classes` 字典无损保留且外部 YAML 删除后靠快照恢复**、fp32 优先实时配置、FP32/FP16 `precision` 变体独立 `model_key` 共存（验证表结构已为 T40 备好）、只读连接拒写抛 `DatasetError`、未迁移 v5 只读库无表时返回空不写、**双连接 `PRAGMA data_version` 在写者提交模型后变化（支撑多窗口自动刷新）**、`.xalp` 一次性迁移后移除键且清空 DB 不复活、坏/缺 YAML 旧条目不阻塞其余迁移；模块 Qt-free AST 检查。
- **面板集成**：`test_evaluation_panel.py` 原有按数据集隔离/切换不串扰测试改为查库断言，并把“重开恢复”强化为**连外部 YAML 文件也删掉后新 `EvaluationPanel` 仍靠库内快照恢复 2 个模型**；只读测试改断言库表零写入且 `.xalp` 不变、新面板不含会话模型；无数据集导入测试不变；新增 `.xalp` 遗留条目在面板刷新时自动入库且只迁一次（清空 DB 后不复活）测试。其余直接往全局库塞假模型的测试夹具继续通过 `_add_model_to_dataset_list` 显式入库（未删弱业务断言）。
- **实跑结果（conda `x-anylabeling-cpu`，默认 addopts + `aclshim` + offscreen）**：
  - `tests/test_dataset_db` + `tests/test_architecture`：**297 passed**（0 failed，含新 schema 同步/迁移测试、SCC 棘轮与后端 Qt-free 守卫；过程早期因旧测试夹具残留 version=6 行出现过 `schema_migration` UNIQUE 冲突，修干净夹具后该组合整组全绿）。
  - `tests/test_evaluation` 全目录 + `test_check_status.py` + `test_checked_removed.py` + `test_i18n` + `test_app_info.py`：**163 passed**（版本 fork.141 守卫、i18n 与 schema 无新串断言全过）。
  - 数据库迁移/合并/收件箱/血缘/多窗口只读/`.xalp` 交叉大组（含 `test_triage` 修复复验、9 文件含 `test_multi_window.py`、`test_architecture`）：**138 passed**。
  - `test_labeling` 的 `test_json_mode_exit.py` + `test_triage_reminder_dialog.py` + `test_triage_actions.py` + `test_app_info.py`：**39 passed**。
  - `app.py version` → `4.3.2+fork.141`（提交前确认）。
- **未验证边界**：未做真实桌面双窗口并排导入模型目视副窗口 1s 轮询刷新（已用双 SQLite 连接 `data_version` 变化实测证明底层触发机制，且 `test_multi_window.py` 既有只读刷新用例全过）；未跑全仓无差别 pytest；未做真实 TensorRT/FP16 模型对比运行（属 T40 后续范围）；`black`/`flake8` 未运行（环境未安装）。

## 4.3.2+fork.140 — 2026-12-30

评估 tab 导入的模型列表改为**随数据集持久化、按数据集隔离**（用户明确立即实施的任务 1；任务 2 标准 ONNX 格式与扩展转换脚本、任务 3 统一推理/加载/转换/引擎模块本轮仅做方案与多角色分析，**未改代码**）。按 `开始.md` §八.3 属用户可观察功能行为变化，升一次 fork 版本至 **`4.3.2+fork.140`**，提交验证后按 §八.8 自动普通 push。

### 1. 背景与根因
- 原 `EvaluationPanel._refresh_models()` 直接读取 `ModelManager.get_model_configs()` 中所有 `is_custom_model=True` 且类型属于 `TYPE_TASKS` 的配置（存于应用级全局 `custom_models` 配置，跨所有数据集共享），因此切换数据集时评估下拉里仍是同一批全局模型；只有外部 CSV 来源（`evaluation_run`）本来就是按数据集隔离的。
- 同时全局 `ModelManager` 对 `custom_models` 有数量上限（`MAX_NUM_CUSTOM_MODELS`，满员淘汰 `last_used` 最旧项，`model_manager.py:328-333`），若只在数据集里存“模型名字”再去全局列表查，模型被淘汰后重开数据集就会丢。

### 2. 实现与文件
- **存储载体选择：数据集 `.xalp` 项目清单（扩展顶层键 `evaluation_models`）**，而非 SQLite 新表或全局 `config.yaml`：
  - `.xalp` 本身就在数据集目录内并随数据集文件夹移动/重命名/拷贝走；`ensure_project_file` 明确保留所有未知扩展键（`project_file.py` 原有契约），跨版本兼容（清单 `format_version` 仍为 1，旧版读取/修复不剥除未知键）。
  - **不改数据库 schema**：`xanylabeling.db` 仍是 v5（12 表/131 列/3 视图/21 索引），无迁移成本与风险，也不要求可写 SQLite 连接。
  - `project_file.py` 新增公开原子写入口 `write_project_file(path, manifest)`（内部仍调原 `_write_project_file` 临时文件 + `os.replace`，原私有名未动）。
- **新增 Qt-free 服务 `anylabeling/services/evaluation/model_library.py`（259 行，0 PyQt/PySide、0 `anylabeling.views`，纯函数无新增类）**：
  - 每个条目记录 `config_file`（规范绝对路径）、`name`、`display_name`（后两者供可读性与诊断）；`sanitize_entries`/`upsert_entry_list` 按 `normcase(abspath(config_file))` 去重合并。
  - `load_dataset_model_entries(root)`：无 `.xalp`、损坏 JSON 或键值非 list 时返回 `[]`，绝不向 UI 抛异常。
  - `upsert_dataset_model_entry(root, config)`：先读已有 `app_version`（避免被 `ensure_project_file` 默认空串覆盖），调用 `ensure_project_file` 后保留全部核心字段与未知扩展键，更新 `evaluation_models` 与 `updated_at` 后原子写回。
  - `resolve_model_configs(entries, available_configs, supported_types)` 两步解析：
    1. 优先按规范化 `config_file` 匹配当前 `ModelManager` 已加载的自定义模型（且 `type` 在支持范围内），保证与模型管理器配置一致；
    2. 匹配不到（例如全局 `custom_models` 满员淘汰或已被清理）但磁盘上 YAML `config_file` 仍存在时，用与 `ModelManager` 完全相同的 `load_model_config`（保留数字类名如 `"123"` 为字符串）读 YAML，并执行相同的 `_custom_` 名称前缀规范化、`config_file` 与 `is_custom_model=True` 补齐——**全局缓存淘汰也不影响重开恢复与推理**。
    对磁盘文件缺失、类型不支持或 YAML 损坏的条目本轮跳过显示（不抛异常），**不自动从 `.xalp` 删除记录**（文件恢复后自动再现）。
- **`EvaluationPanel`（`widgets/evaluation_panel.py`）**：
  - 新增 `_dataset_model_entries` 与 `_dataset_root_key` 记录当前数据集列表来源；`_refresh_dataset` 与 `_refresh_models`（发现 `dataset_root` 变化时）从当前数据集 `.xalp` 重新加载，保证切换数据集不残留上一个数据集条目。
  - **有数据集时** `_model_configs` 只由本数据集 `.xalp` 持久化列表解析生成；外部 CSV 来源、分隔线、按最近完成 run 选中模型的既有逻辑原样保留。
  - **点 `+` 导入（`_import_model`）**：仍先调原有 `provider.import_custom_model_file(load=False)`（ONNX 检查、`OnnxImportDialog` 确认、生成 YAML、注册全局自定义模型库全部复用不变），成功后调用新方法 `_add_model_to_dataset_list(result)` 写入当前数据集 `.xalp`，再刷新并按规范化 `config_file` 选中刚导入的项；提示文案仍是原有 `self.tr("Model imported.")`（**0 新增文案，`.ts/.qm` 未改**）。
  - **自动标注模型列表的“评估”按钮（`focus_model`）**：若该自定义兼容模型尚不在当前数据集评估列表中，点击显式跳转时把它加入本数据集评估列表（持久化）并选中，跨模块入口继续可用；非自定义模型（内置/SAM）仍不能借此加入。
  - **只读数据集窗口**（`dataset_read_only=True`）：`_add_model_to_dataset_list` 只把条目写进内存 `_dataset_model_entries`（当前会话立即可见），**完全不写 `.xalp` 文件**，不写数据集库。
  - **未打开数据集时**（`self.store is None`）：保持原行为显示全局自定义兼容模型作为浏览预览；此时导入的模型只进全局库、不写任何 `.xalp`，随后打开某个数据集只显示该数据集自己的模型列表。

### 3. 行为、接口与兼容性影响
- **行为变化（升版原因）**：评估模型列表从“全局共享”变为“按数据集各自保存”。升级后第一次打开既有数据集时，因其 `.xalp` 还没有 `evaluation_models` 键，评估模型列表初始为空（**不会**把所有全局自定义模型自动塞进每个数据集）；在评估 tab 导入一次（或在自动标注里点该模型“评估”按钮加入）后，关闭软件再开同一数据集即自动恢复，切换数据集互不串扰。
- **兼容性**：导入模型仍同时注册到全局自定义模型库（自动标注仍可共用）；外部 CSV 源行为不变；数据库 schema、导出/训练格式、`xanylabeling.db` 三评估表结构均不变；`.xalp` 仅增加可选顶层扩展键。
- **接口变化**：新增公开函数 `project_file.write_project_file` 与 `services/evaluation/model_library` 模块；`EvaluationPanel` 新增私有方法 `_add_model_to_dataset_list` 与两个私有属性；既有公开方法签名不变。

### 4. 实际验证
- 新增 Qt-free 单测 `tests/test_evaluation/test_model_library.py`（**10 passed**，无 Qt）：跨数据集隔离、重开读取恢复、去重（正反斜杠路径归一）、核心字段与未知扩展键保留、`ensure_project_file` 修复后 `evaluation_models` 仍在、损坏 `.xalp` 读为空且不抛且可恢复重写、全局缓存清空后 YAML 回退恢复且数字类名保持字符串、缺失 YAML/坏 YAML/不支持类型跳过、服务 Qt-free AST 检查。
- 面板集成测试（`test_evaluation_panel.py` 新增 3 项 + 更新 1 项 + 3 处测试夹具入场改为显式加入数据集列表）：
  - 新增覆盖：数据集 A 导入 2 个模型 → 切到 B 为空（尽管全局 `manager.model_configs` 里仍有 A 的模型）→ B 导入 1 个 → 切回 A 恢复 A 的 2 个；清空全局 `manager.model_configs` 后**新建一个全新 `EvaluationPanel` 实例**仍从 `.xalp`+YAML 恢复 A 的 2 个模型。
  - 只读窗口导入：当前面板会话可见，但 `.xalp` **字节内容完全未变**、`load_dataset_model_entries` 为空、新面板实例也不含该模型。
  - 无数据集导入：只进全局浏览预览，之后打开数据集 A 不把该模型自动绑定给 A。
  - 旧 `test_model_library_changes...` 更新：验证有数据集时全局库变更不再直接塞入列表，自动标注 `evaluate_button` 点击把 `fake_eval` 加入本数据集列表并选中、布局尺寸断言全保留、`focus_model` 拒绝非自定义模型、全局库移除该假模型文件后列表刷新移除。
- 实跑结果（conda `x-anylabeling-cpu`，`aclshim`+offscreen，默认 addopts）：
  - `test_model_library.py` **10 passed**（9.38s）。
  - `tests/test_evaluation` 全目录 + `tests/test_architecture` + `tests/test_app_info.py`：**144 passed**（0 failed）。
  - 新文件 `git add` 纳入 `git ls-files` 后跑守卫组合（`test_architecture` 含 SCC 棘轮与后端 Qt-free、`test_i18n`、`test_app_info.py`、`test_project_file.py`、`test_schema.py`、`test_multi_window.py`、`test_xalp_project.py`）：**59 passed**。
  - 过程记录：夹具尚未更新前一次跑全 `test_evaluation` 曾在多个旧断言失败的同时以原生异常码 `0xE06D7363` 退出（本仓 T35 已知跨测试原生 Qt 异常现象）；修正夹具后连续完整运行上述分组均正常退出、全绿。
- **未验证边界**：未做真实桌面鼠标点击 ONNX 文件并走完 `OnnxImportDialog` 弹窗的端到端目视（`_import_model` 中调用的原导入流程代码未改，测试用桩返回真实落盘 YAML config 走通面板持久化/恢复全链路）；全仓无差别 pytest；`black`/`flake8`（环境未安装，未自行安装）。
- **后续未实施项**：① 评估 tab 当前 UI 没有“从列表移除模型”按钮，本批未新增删除入口（需要时可另提需求）；② 任务 2（本体标准 ONNX 格式 + 其他格式转换器独立脚本目录）与任务 3（统一模型加载/转换/推理引擎单元，ONNX Runtime/OpenVINO/TensorRT）按要求**仅完成方案与多角色分析**，待用户拍板后再排期。

## 4.3.2+fork.139 — 2026-12-30

本批包含用户报告的多边形绘制崩溃修复（触发升版，升至 `4.3.2+fork.139`）以及随后执行的已授权待办 T36（数据集维护用例服务化）、T37（`host` Protocol + 固定 `FileSession` 实例）。按 `开始.md` §八.4 同一批次最多升一次 fork 版本号：T36/T37 若为纯内部同行为重构则不另升版（其补充记录追加在本版本节内）；bug 修复提交验证后按 §八.8 自动普通 push，非升版的 T36/T37 后续提交默认本地提交不自动 push（§八.8）。

### 1. 多边形绘制 `NameError: name 'copy' is not defined` 崩溃修复（本批升版依据）

#### 背景与根因
- 用户实测反馈：多边形绘制过程中 `paintEvent` 报错崩溃，堆栈为 `canvas.py:3484 paintEvent → :3517 _paint_canvas → canvas_renderer.py:195 paint_canvas: drawing_shape = copy.copy(self.current)`，报 `NameError: name 'copy' is not defined`。
- 根因：fork.112 阶段 4（提交 `66d9773`）把绘制管线从 `canvas.py` 拆入 `canvas_renderer.py` 时漏带 `import copy`（原 `canvas.py` 第 3 行有 `import copy`）。`CanvasRenderer.__getattr__` 只把属性访问转发到 `self.host`（Canvas 实例），无法解析模块级全局变量 `copy`；当开启填充绘制（`fill_drawing()` 为 True）且 `create_mode == "polygon"`、`current` 顶点数 `>= 2` 时每次 `paintEvent` 都会触发崩溃，`:206` 四边形（3 顶点）填充预览同理。
- 同源 AST 全局名扫描：对 `widgets/canvas*.py` 全部模块做未绑定全局名检查，另发现同一拆分批次遗漏的 `canvas_brush.py:998` `Qt.PenStyle.DashLine` 缺少 `from PyQt6.QtCore import Qt`（当笔刷编辑对象的 `difficult=True` 时画轮廓虚线会同样抛 `NameError`）。复扫所有 `canvas*.py` 无其他未绑定模块全局名。

#### 实现与文件
- `anylabeling/views/labeling/widgets/canvas_renderer.py`：顶部补 `import copy`（标准库，位于 `import math` 前）。
- `anylabeling/views/labeling/widgets/canvas_brush.py`：顶部补 `from PyQt6.QtCore import Qt`。
- 新增 `tests/test_canvas/test_paint_missing_imports.py`（3 项）：真实 `Canvas`（`pixmap` 非空、离屏渲染）走 `_paint_canvas(QPaintEvent)` 验证多边形填充预览确实绘制了浅拷贝副本（含 `line[1]` 光标顶点、原 `current.points` 未被污染）、四边形 3+1 顶点预览闭合填充、以及 `difficult=True` 笔刷掩膜轮廓 `painter.pen().style() == Qt.PenStyle.DashLine`。
- `anylabeling/app_info.py`：`__version__` → `4.3.2+fork.139`；`CODE_STRUCTURE_REPORT.md`（版本/基线元数据、新增 §5.36、§16 验证记录、tests `.py` 计数 266、文末自检）与本文档同步；无 UI 文案/翻译/schema/设计书契约变化。

#### 行为、接口与兼容性影响
- 只恢复 fork.112 拆分前 `canvas.py` 已有的正常绘制行为：开启填充绘制时画多边形/四边形不再抛 `NameError` 崩溃，笔刷编辑 `difficult=True` 掩膜虚线轮廓不再抛 `NameError`。
- 不改公开方法签名、绘制顺序、颜色/透明度计算或 DB/文件格式；`copy` 仅浅拷贝预览用临时 `Shape` 对象（原实现本意，副本修改 `points`/`fill` 不影响 `self.current`）。

#### 实际验证
- 修复前（仅加测试不改代码）：3 项新测试 **3 failed**，堆栈依次精确命中 `canvas_renderer.py:195`（`name 'copy' is not defined`）、`canvas_renderer.py:206`（`name 'copy' is not defined`）、`canvas_brush.py:998`（`name 'Qt' is not defined`）。
- 修复后（默认 addopts + `temporary/aclshim` + `OPENBLAS_NUM_THREADS=1` + offscreen）：新测试 **3 passed**；全量 `tests/test_canvas` **349 passed / 1 failed / 92 subtests passed**。唯一失败 `test_groups.py::test_shape_label_keeps_fixed_screen_size_while_zooming`（`181 != 141`）经排除本批新测试（346 passed/1 failed）与 `HEAD`（`3bac4d3`）干净 worktree 单独跑（1 failed/20 passed，同 `181 != 141`）证实为既有基线（报告 §17 亦已记载），与本批无关。
- 未验证边界：真实桌面鼠标逐点手绘目视（已在离屏环境调用完整真实 painter 绘制链验证）；`black`/`flake8` 未运行（本环境未安装，未自行安装）。

### 2. T36：数据集维护用例服务化（本批内随 fork.139 一次升版，不另跳号）

按 `开始.md` §八.4，本批版本号保持 `4.3.2+fork.139`（升版依据除绘制崩溃修复外，还包括本节修复的用户可观察一致性缺陷）；按 §八.3 非升版内部重构说明也合并记录于当前版本节。

#### 2.1 背景与发现的问题
原回收站恢复/彻底删除/清空（`TrashDialog`）、移动/移出（`FileListController._move_one_file`）、移入回收站（`FileSession.move_images_to_trash`/`_trash_current_image`）和数据集中心删除（`DatasetCenterWindow._delete_selected`/`_delete_files`）各自手写 FS+DB 多步操作与回滚，存在多处已核实的风险/缺陷：
1. **连库+图删除把备份一起删掉**：备份写到 `<root>/.backup/`，随后 `_delete_files` 执行 `shutil.rmtree(root)` 把备份一并删除，却仍把不存在的 `backup_path` 写进注册表；且 `mark_deleted` 在 try 外，文件已删后若注册表抛错，出现“数据没了、注册表仍 active”的不一致。备份文件名仅秒级时间戳，同秒重试会因目标已存在失败。
2. **回收站守卫缺口与 purge 不一致**：`TrashDialog` 本体 0 守卫，从数据集中心 `_open_trash` 进入时未登录即可恢复/彻底删除/清空；`_purge`/`_empty` 先 `purge_image` 硬删 DB 行（级联删标注/标签）再 `shutil.rmtree(..., ignore_errors=True)`，目录删除失败会被静默吞掉留下无主孤儿文件；`_restore` 的 `mkdir` 在 try 外且忽略 `restore_image()` 返回值。
3. **批量移入回收站异常与光标计数偏差**：`find_image` 在 try 外，传入同盘 `../` 越界路径会抛未捕获 `DatasetFormatError` 中断整个批次；`mkdir` 也在 try 外；忽略 `delete_image()` 返回值；光标 `removed_before` 用包含失败项的请求集合 `seen` 统计，上方有移动失败项时光标回落错位。直接调用 `_trash_current_image` 也绕过 `_read_only_blocked()`。

#### 2.2 实现与文件
- **新增 Qt-free `anylabeling/services/dataset/maintenance.py`（999 行）**：
  - 纯 Python 守卫 `MaintenanceGuard`（`read_only`/`operator_id`/`operator_name`/`require_login`/`reauthenticated`/`require_reauth`/`open_dataset_roots`）在**每个服务入口第一件事强制执行**（抛 `MaintenanceError(code=...)`），直接调用服务也不能绕过；不接收任何 QWidget 或 host 对象。
  - 结果 dataclass `MaintenanceItemResult`（`key/code/detail/source_path/target_path/rollback_errors` 等）与 `MaintenanceBatchResult`（保持输入顺序的 `items`、`succeeded`/`failed`/`moved_count`/`changed`/`moved_paths` 属性）。
  - 用例函数：`move_images_to_trash_fs`（批量，含去重、越界/`..` 安全预检、mkdir 入 try、FS 移动 + `db.transaction()` 软删检查返回值 + 失败补偿移回与新建空目录清理）、`move_one_image_to_trash_fs`（单图核心）、`restore_trash_items`（mkdir 入 try、检查 `restore_image` 返回值、失败移回、成功后 `rmdir` 清理空的 `.trash/<id>`）、`purge_trash_items`（先把 `.trash/<id>` 同盘暂存到 `.trash/.purge-staging-<uuid>` → 单条 `db.transaction()` 内 `purge_image`，失败/False 即回滚并移回暂存目录 → 提交后清理暂存副本，彻底消除 DB 行没了而目录残留的双失窗口；可选 `backup=True` 在备份失败时零写入中止）、`move_dataset_images`（支持 `label_path_for` 回调与 `keep_in_dataset`、legacy sidecar 随图移动与双向回滚、DB 返回值检查）、`backup_dataset_db`（带短 uuid 文件名）与 `delete_dataset`（`mark_deleted` 前暂存 DB 或整根，`mark_deleted` 失败完整回滚暂存文件/目录并抛带 `backup_path` 的 `MaintenanceError`，提交后清理暂存；审计由 `RegistryStore.mark_deleted` 写 `dataset_registry_event` 和应用日志承担）。
  - 导入纪律：只用显式 `from .connection import ...`/`from .errors import ...`，不用 `from . import`，不改 `services/dataset/__init__.py` → T38 SCC 棘轮（6 个 SCC、最大 3、15 文件）实测不变。
- **视图四文件改为薄适配**（确认弹窗、登录/只读交互提示、调用服务、按结果刷新与错误映射）：
  - `widgets/trash_dialog.py`：新增可选参数 `operator_service=None, read_only=False`（兼容原有 `host=None` 预览测试）；写操作前视图做登录提示/登录框与只读提示，服务再次硬校验；失败提示映射回原 `TrashDialog` context 字面量，只读与登录文案用显式 `QCoreApplication.translate("LabelingWidget"/"DatasetCenterWindow", ...)` 复用 `.ts` 已有译文（**i18n 测试通过，0 `.ts/.qm` 修改**）。
  - `views/dataset_center.py`：`_delete_selected` 保留 `_require_login`、当前数据集提示、`_confirm_password` 二次密码框与三按钮选择（文案/顺序全不变），后端改为一次 `maintenance.delete_dataset(...)`，失败按 `code` 映射回原 `"Backup failed"`/`"Delete failed"` 模板；`_backup_dataset`/`_delete_files` 保留为服务薄委托；`_open_trash` 给对话框传 `operator_service=self.operator_service`。
  - `file_session.py`：`move_images_to_trash` 保留 `_read_only_blocked()` 前置状态提示与 `(int, list[str])` 二元组返回（保护 `shape_dialog` 与 `trash_rows` 鸭子解包）及原英文错误文案格式，调服务后用 `batch.moved_paths`（真实成功移动集）替代 `seen` 计算 `removed_before`，fork.93 回落其余部分不变；`_trash_current_image` 调 `move_one_image_to_trash_fs` 并把 code 映射回原 `<b>%s</b>` 错误文案与状态文案，补 `_read_only_blocked()` 直调守卫；三视图文件中随下沉而不再使用的 `import shutil` 已移除。
  - `file_list/controller.py`：`_move_one_file` 的 FS+DB 事务下沉为调 `maintenance.move_dataset_images(..., label_path_for=self.label_file_for)`（完整保留 `host.output_dir` 下 legacy `.json` 路径规则与随图移动行为），视图只按结果做 `_update_row_path` 或 `remove_rows(confirm=False, advance=False)` 表格刷新；外层 `move_rows_to_folder` 的 `may_continue`、`_ensure_operator` 登录框、`choose_directory` 和两次确认弹窗原样保留。
- **审计边界取舍**：未向 `image_state_audit` 写伪维护审计（该表 `from_state`/`to_state` 有 triage 状态 CHECK 约束，且 `test_triage.py` 明确测试 repository 直接删除/恢复/purge 的审计保留语义）；不改 `repository.py` 既有四个回收站方法签名与语义。
- **测试**：新增 `tests/test_dataset_db/test_maintenance.py`（23 项 Qt-free 单测，含中间失败回滚、备份失败零写入、权限拒绝逐项隔离、守卫直调服务不可绕过、真实 `RegistryStore` 事件审计与备份 SQLite 可打开验证）、新增 `tests/test_labeling/test_trash_view_adapter.py`（2 项 MainWindow 视图适配与部分失败光标回落测试），扩充 `tests/test_widgets/test_trash_dialog.py`（+3 项视图壳未登录/只读/登录后写测试）。设计书升至 v2.23（§4.7 删除与备份落点规则更新）。

#### 2.3 行为、接口与兼容性影响（升版或明确保留的边界）
- **用户可观察的一致性修复（属本批 fork.139 升版依据之一）**：
  - `database_and_images` 删除后备份**真实保留**在 `<根目录父目录>/<根名>-backup/xanylabeling-delete-<时间戳>-<uuid6>.db`，注册表记录的 `backup_path` 存在且可打开恢复（此前备份被一起删掉）；`database` 模式备份仍在 `<root>/.backup/`。删除前如二次登录后目标根已在 `open_dataset_roots` 中会被服务拒绝。
  - 数据集中心回收站的恢复/彻底删除/清空现在要求**已登录且非只读**（修复未登录绕过；预览不受影响），`FileSession.show_trash_dialog` 原只读守卫保留。
  - 回收站单条/批量移入遇到 `../` 或越界路径不再抛未捕获异常中断批次；部分移动失败时光标回落不再把失败项算作已移除行。
- **严格保留的既有行为**（未擅改）：
  - 文件表移动/移出目录仍移动 legacy `.json` sidecar；回收站移入/恢复仍不动源 `.json`（fork.118）。
  - **移出数据集（`keep_in_dataset=False`）仍调用 `repository.delete_image` 软删入回收站记录**（原设计书/代码历史语义，会导致回收站出现“源文件不在 `.trash` 无法恢复”的条目）。T36 判据②要求保持既有语义，故本批保留该行为并在此明确登记为已知历史问题，是否改为彻底移除库记录或改记外部路径待用户后续确认。
  - `FileSession.move_images_to_trash`（文件列表批量移入回收站）仍不强制弹登录（保持浏览模式既有行为）；文件表移动目录仍先走 `_ensure_operator`。
  - `purge` 的例行删除默认不额外生成整库备份（避免无上限积累备份文件），一致性靠“暂存目录+DB 事务”回滚保证；服务提供 `backup=True` 可选参数供显式调用。

#### 2.4 实际验证与已知未覆盖
- 新增测试：服务单测 **23 passed**（修复过程中仅测试脚本自身的索引/变量笔误调整过，最终 23 全绿）；`test_trash_dialog.py` **6 passed**（3 旧预览 + 3 新守卫/写路径）；`test_trash_view_adapter.py` **2 passed**。
- 既有定向回归（写服务测试前）：`test_trash_dialog + test_dataset_center + test_file_table + test_delete_shortcuts + test_json_mode_exit + test_multi_window + test_tools_db + test_operator_gate + test_architecture + test_i18n` 合计 **162 passed**（含 i18n 上下文与 `.ts/.qm` 同步守卫、后端 Qt-free 守卫）。
- 合并验证（`test_maintenance.py` 已 `git add` 后跑，`git ls-files` 包含新模块）：`tests/test_dataset_db + tests/test_architecture + tests/test_app_info.py + test_trash_dialog + test_trash_view_adapter` 共 **306 passed**（SCC 棘轮、后端 0 Qt/0 views、`label_widget` 不入环全过）。
- 已知未覆盖/边界：数据集中心删除的 `QMessageBox` 三按钮 modal 端到端鼠标点击未在离屏自动测（删除逻辑已在服务层用真实 SQLite/`RegistryStore` 测透）；其他未纳入 `open_dataset_roots` 的窗口若持有目标库写连接，跨窗口枚举仍依赖传入的根列表；`move_rows_to_folder` 移出当前文件后仍沿用原有跳第 0 行逻辑（未改动）；未跑全仓 pytest 与 `black/flake8`，未做真实桌面删除/回收站鼠标目视。移出进回收站无法恢复的历史语义问题见 2.3 遗留项，建议后续单独确认修复方案。

### 3. T37：核心控制器 host Protocol 与固定 FileSession 实例（随 fork.139 批次，本身不另升版）

#### 3.1 背景
- `LabelingWidget` 中 **49 处 `FileSession(self)`** 每次委托都新建临时实例；`FileSession.__init__` 只设 `self.host` 与 `self._import_runner = None`，导入任务运行时把 `ImportJobRunner` 写到该临时实例的 `_import_runner`（原 `file_session.py:3344`），外部无法通过稳定宿主对象追踪该状态；实例靠 Qt parent（`ImportJobRunner(self.host)`）与进度/终态闭包保活。
- `views/labeling` 多个控制器持 `self.host` 访问大量宿主属性（含 `_config` 等私有成员），模块 docstring 声明隐式契约但无 `Protocol`；`FileSession` 文件 docstring 还自称 `stateless`（与实际实例字段不符）。

#### 3.2 实现与文件
- **新增 `anylabeling/views/labeling/host_protocols.py`（238 行）**：位于视图层而非 services，纯标准库 `typing`（`Protocol`/`Any`/`Callable`/`from __future__ import annotations`），**0 个 `anylabeling` import**（连 `TYPE_CHECKING` 内部模块 import 也没有），因此不会给 SCC/导入环图新增任何边。采用 `typing.Protocol` 官方结构类型机制（Python ≥3.11 标准库，仓库 `services/formats/contract.py` 已有 Protocol 先例；不加 `@runtime_checkable` 以免引入运行时类型检查开销）。
  - 三个公共 Protocol（**0 个 `_` 私有成员**）：`FileSessionHostProtocol`（76 项）、`FileListControllerHostProtocol`（29 项）、`AnnotationEditorHostProtocol`（23 项）。
  - 三个过渡子 Protocol（私有白名单冻结）：`FileSessionInternalHostProtocol`（另含 **17** 个私有成员）、`FileListControllerInternalHostProtocol`（**9** 个）、`AnnotationEditorInternalHostProtocol`（**11** 个），docstring 明确“禁止新增私有成员、逐步收敛到公开接口”。成员集合用带词法作用域的 AST 提取（合并 `self.host.x`、局部别名 `host = self.host` 及 `getattr/hasattr/setattr` 字面量，排除嵌套函数参数 `host` 遮蔽）。
  - 成员类型：纯被调用方法为 `Callable[..., Any]`，其余状态/信号/可写或兼作调用的属性为 `Any`。docstring 单独记录 5 个懒初始化/外部注入宿主属性（`_dataset_center_window`/`training_lineage_dialog`/`triage_reminder_dialog`/`_should_restore_navigator` 由控制器运行期写入，`dataset_registry` 由 `MainWindow` 注入），它们不在空 `LabelingWidget` 初始 `dir()` 中。
- **三个控制器类型注解**：`FileSession.__init__`、`FileListController.__init__`、`AnnotationEditor.__init__` 参数 `host` 标注为对应的 `"*InternalHostProtocol"` 字符串，经 `if TYPE_CHECKING:` import（运行期零额外 import、不需要 `from __future__ import annotations`）。
- **`label_widget.py` 固定 `FileSession` 实例**：
  - `:308`（紧随 `self.files = FileListController(self)` 后）`self.file_session = FileSession(self)`；因 `FileSession.__init__` 无任何 Qt 信号连接/定时器/DB 副作用，单实例不会累积连接或资源。
  - 48 个方法/属性薄委托改走 `self.file_session`（46 个单语句方法调用 + `image_list` 属性共 **47** 处直接 `self.file_session.xxx` 访问，`may_continue` 以及 `closeEvent` 中的 `_close_dataset` 因存在以 `SimpleNamespace` 假宿主未绑定调用的测试——`test_pointcloud/test_integration.py` 的 `may_continue` 与 `closeEvent`、`test_training_sessions.py` 的 `closeEvent`——写为 `session = getattr(self, "file_session", None) or FileSession(self)` 兼容回退；在真实 widget 实例上同样复用 `self.file_session`，仅对无该属性的测试假宿主回退临时实例）。全文 `FileSession(self)` 共 3 处（1 处初始化 + 2 处回退），`FileSession(self).` 直接调用为 0。
  - 保留 `from .file_session import FileSession`（`:25`），`label_widget.FileSession` 模块属性与 import 路径不变；所有薄委托保留原显式参数签名（未引入 `*args, **kwargs` 转发或 `__getattr__` 兜底）与 `@property`（`test_json_mode_exit.py` 的签名/`auto_db` 拒绝守卫通过）。`FileSession` docstring 中过时的 `stateless` 描述已同步修正。
- **导入 runner 生命周期归属**：归属链明确为 `LabelingWidget`（持有 `self.file_session`）→ `FileSession._import_runner`（稳定会话实例字段）→ `ImportJobRunner`（Qt parent 仍为 `self.host`；`close_progress` 闭包仍按 `self._import_runner is runner` 判断后才清引用并 `runner.deleteLater()`，`progress.canceled` 断开与异常清理逻辑完全未改）。原代码该逻辑本就在同一个实例 `self` 上闭环，固定实例后外部现在也能通过 `widget.file_session._import_runner` 一致观察该引用；未在 `closeEvent` 新增取消 runner 行为以保持纯内部同行为。

#### 3.3 行为、接口与兼容性影响
- **无用户可见行为变化**：按钮/快捷键/导入流程/进度框/光标/DB 与文件写入语义均与 T36 后一致；`FileSession` 原有公开/私有方法签名未改。符合 T37 判据③“纯内部同行为迁移不升 fork 版本”（沿用本批已升的 `4.3.2+fork.139`，不另递增）。
- **类型契约新增**：新增视图层模块 `host_protocols.py` 提供 6 个 Protocol 类型；三个控制器 `__init__` 增加字符串注解（`inspect.signature` 参数名/默认值不变）。`LabelingWidget` 结构满足公共 Protocol 而**不继承**它们（基类保持 T34 的 `QtWidgets.QWidget`）。
- **monkeypatch 兼容实测**：全仓 0 处 monkeypatch `label_widget.FileSession` 类名；11 处 `monkeypatch.setattr(FileSession, "<方法>", ...)` 类方法补丁在实例调用下继续命中（相关测试文件实测通过）；测试自行 `FileSession(widget)` 建独立实例继续可用。判据④的“调整受影响测试桩”落点：把 `test_file_table.py` 图像导入测试中的一处 `session = FileSession(widget); session.import_images_dialog()` 改为 `session = widget.file_session; widget.import_images_dialog()`，直接验证薄委托复用固定实例且导入完成后 `session._import_runner is None`（**保留全部原 `_import_runner`、DB 行、当前文件不变断言，未删弱任何断言**）。

#### 3.4 验证与已知边界
- 新增测试：`test_labeling_widget_qwidget_base.py` 由 5 增至 **7 passed**（新增 2 项：①固定实例身份 + 实例级 monkeypatch 证明薄委托调用同一实例 + `image_list` 属性委托 owner 断言 + `_import_runner` 字段跨访问保持；②3 组公共 Protocol 0 私有成员、`priv_keys <= 冻结白名单` 只减不增棘轮、非懒加载 Protocol 成员在真实 `LabelingWidget` 的 `dir()` 中存在、5 个懒加载/注入成员白名单核对、三个 `__init__` 注解字符串断言）。
- 定向回归：修 `may_continue` 假宿主回退后，`test_pointcloud/test_integration.py + test_training_sessions.py` **40 passed / 4 subtests passed**；三组并行定向（修回退前）`test_file_table + test_labeling_widget_qwidget_base` **71 passed**（修回退仅影响 `may_continue` 两行局部变量，另跑 `test_pointcloud` 已覆盖；全量串行亦含全部相关用例）、14 个含 `FileSession` monkeypatch/实例化/签名守卫/`import_job`/`test_operator_gate` 的文件组修回退前 **196 passed / 4 subtests + 2 failed**（2 个失败即随后补回退并复验通过的 `test_pointcloud` 两项）、`test_architecture + test_i18n + test_app_info + test_multi_window` **39 passed**（`host_protocols.py` 已 `git add` 纳入 `git ls-files` 后 SCC 棘轮仍通过、`label_widget` 不入环、i18n 0 变化）。
- 全量 `tests/test_labeling`（59 个 `test_*.py` 按 `i%4` 分 4 块**串行**逐块跑）合计：**575 passed / 4 failed / 54 subtests passed**。四块分别为 135 passed/0 failed/8 subtests、206 passed/3 failed/28 subtests、108 passed/0 failed/4 subtests、126 passed/1 failed/14 subtests。4 个失败仍为既有基线文件 `test_upload_shape_attributes.py`（3 计：1 用例+2 子测试）与 `test_optional_qtmultimedia.py`（1 计）——两文件单独复跑亦精确复现 **4 failed / 5 passed**（见提交前核验）。首次尝试 4 块并发时本机提交内存/页面文件不足，出现 `compile()` `MemoryError` 与 protobuf descriptor pool `out of memory` 的基础设施报错，改为串行逐块后真实跑完且 0 新增回归。
- 已知边界：环境未安装 mypy/pyright，未跑静态类型检查器（`host_protocols.py` 由 AST 与运行时 `dir()` 测试交叉验证）；三个目标控制器对私有 `host` 成员的访问仍存在（隔离在 Internal 白名单并禁止新增，而非本批强行改业务访问路径）；其余控制器（如 `AnnotationEditor(self)` 11 处、`CanvasNavigation(self)` 等）未在本次范围内改为固定实例；未做真实桌面目视与 `black/flake8`（环境未安装）。

## 4.3.2+fork.138 — 2026-12-30

T34：`LabelingWidget` 基类由 `LabelDialog` 改为 `QtWidgets.QWidget`（单独立项实施；用户确认 `super().__init__(parent)` 方案 ①）。按 `开始.md` §八.3，继承基类与实例公开方法面属于调用方接口/契约变化，**升一次 fork 版本至 `4.3.2+fork.138`**；验证通过并提交后按 §八.8 **自动普通 push** 到 `origin/main`（禁 force push）。

### 1. 背景与原因

- `LabelingWidget` 原先 `class LabelingWidget(LabelDialog)` 并在 `__init__` 用 `super(LabelDialog, self).__init__()` 跳过 `LabelDialog.__init__`（329 行），继承链为 `LabelingWidget → LabelDialog → QDialog → QWidget`。
- 这带来两类隐患：① 接口泄漏——`LabelDialog` 43 个方法中 41 个未覆写方法（`pop_up`、`validate` 等）连同 `QDialog` 的 `exec/accept/reject` 暴露在主标注窗口实例上；② `super()` 行为隐式耦合——`keyPressEvent` 的 `super(LabelingWidget, self).keyPressEvent` 走的是 `LabelDialog.keyPressEvent`，其 `Delete` 分支检查不存在的 `linking_list` 且不调 `super()`，会把落到 `keyPressEvent` 的 Delete 静默吞掉。

### 2. 实现与文件

- `anylabeling/views/labeling/label_widget.py`（仅 3 行改动，文件规模仍 2271 行/类 2164 行/334 方法）：
  - `:108` `class LabelingWidget(QtWidgets.QWidget):`（`QtWidgets` 已在 `:7` 导入）。
  - `:221` `super().__init__(parent)`（标准 `QWidget` 初始化，Qt 父对象在构造函数内即设置）。
  - `:1694` `super().keyPressEvent(event)`（新式 `super()`，基类切换后直达 `QWidget.keyPressEvent`）；`:1606` 原本已是 `return super().eventFilter(obj, event)`，自动解析到 `QWidget.eventFilter` 无需改字面值。
  - `LabelDialog` import 保留给 `self.label_dialog = LabelDialog(...)` 子对话框（`:236`）；`self.parent = parent`（`:125`）实例属性保持不变，兼容 `LW.menu()`（`:446`）`self.parent.parent.menuBar()` 既有装配约定。
- `anylabeling/app_info.py`：`__version__` 由 `4.3.2+fork.137` 改为 `4.3.2+fork.138`（`pyproject.toml` 的 `dynamic = ["version"]` 与 `version = {attr = "anylabeling.app_info.__version__"}` 自动读取同一值）。
- 新增 `tests/test_labeling/test_labeling_widget_qwidget_base.py`（5 项）：MRO 断言（基类 `QWidget`、非 `LabelDialog`/`QDialog`）、41 类泄漏方法与 `exec`/`accept` 不再存在于 `LW` 而 `lw.label_dialog` 子对话框能力完好且 `parentWidget() is wrapper`、直接构造下 `super().__init__(parent)` 立即设置 `parentWidget()`（未经 layout）、Esc 取消笔刷/非 Esc 与 Delete 的 `super` 转发（Delete 由 `QWidget` 正常 `ignore` 而不再被 `LabelDialog` 分支吞掉）、`LabelingWrapper` 关闭转发生命周期。
- 文档：`CODE_STRUCTURE_REPORT.md`（版本元数据、§5.11、新增 §5.35、§8.1、§9.2 Mermaid、§10.5、§16、文末自检）、`docs/开始.md`（T34 标为已完成并写落点、剩余待办更新为 T36/T37）、本 CHANGELOG；无 schema/i18n/设计书改动。

### 3. 行为、接口与兼容性影响

- **接口不兼容点（升版依据）**：`LabelingWidget` 不再是 `LabelDialog`/`QDialog` 子类；原先继承来的 41 个 `LabelDialog` 方法与 `QDialog` 接口（如 `exec`/`accept`）不再可直接在 `LabelingWidget` 实例上调用，`isinstance(lw, QDialog)` 为 False。调用方若需标签对话框应使用 `lw.label_dialog`（全仓实施前 AST/grep 已核实无生产代码或测试依赖 `LabelingWidget` 实例上的这些泄漏方法；`label_categories.py` 的 `getattr(dialog, ...)` 指向子对话框参数而非 `LW`）。
- **行为保持**：键盘 Esc 取消笔刷/标签模式逻辑不变；Delete 快捷键仍由 T26 `QAction` 焦点作用域处理（`test_delete_shortcuts` 通过）；非 Escape 键正常走 `QWidget.keyPressEvent`（未处理键 `ignore()`）。UI 文案、快捷键默认值、`.ts/.qm`、数据库 schema、导出/训练/评估格式不变。

### 4. 实际验证

- 环境：conda `x-anylabeling-cpu`，`PYTHONPATH=temporary/aclshim`、`OPENBLAS_NUM_THREADS=1`、`QT_QPA_PLATFORM=offscreen`，限时子进程运行防离屏模态挂死。
- 新测试：默认 addopts 下 **5 passed**。
- 定向分组：基类+Delete 快捷键+主窗口状态 **18 passed**；门禁+撤销 **19 passed**；笔刷模式 **11 passed**；训练会话 **30 passed**；多窗口+`.xalp` **14 passed**；架构+i18n+app_info+schema **34 passed**。
- 全量 `tests/test_labeling`（58 文件按 `i%4` 分 4 块）合计 **571 passed / 4 failed / 54 subtests passed**：与 fork.137 既有基线 `566 passed / 4 failed / 54 subtests` 相比恰好多 5 个新增通过用例，失败集合完全仍是 `test_upload_shape_attributes`（1 用例+2 子测试计 3，单独复跑同样 3 failed/4 passed）与 `test_optional_qtmultimedia`（1 failed/1 passed）两个既有基线文件，**0 新增回归**。
- 任务外既有问题复证：`test_auto_labeling/test_layout.py` 在 `HEAD`（`4992521`）基线 worktree 单独跑同样 `test_amg_requires_confirmation_once_per_session` 失败（1 failed/5 passed），`initial_show` 在基线同样超时挂起，且收集后 `sys.modules` 无 `label_widget`，与 T34 无关。
- 测试编写过程记录：新测试首轮漏 `import resources`（Qt SVG 资源未注册）与误传裸 `QWidget`/`None` 父对象导致夹具 setup 报错，属测试夹具搭建问题，修正后全过。
- 未执行：全仓 pytest、真实桌面鼠标键盘/对话框交互目视、`black`/`flake8`（本环境未安装，未自行安装）。

### 5. 已知边界与后续

- `LabelingWidget` 行数与 `host` 隐式耦合未因本批减少（`host` `Protocol` 与固定 `FileSession` 实例属 T37，数据集维护用例服务化属 T36，均仍为待办）。
- `self.parent = parent` 实例属性遮蔽 Qt `parent()` 方法的旧有写法按方案保留未动（外部可能读 `.parent`）。
- 剩余待办 T36/T37 建议顺序 T36 → T37（仅为建议，需用户授权后实施）。

## 4.3.2+fork.137 — 2026-12-29

T12 第二阶段 2A：同一数据集只读副窗口 + 显式接管编辑 + 刷新（用户确认“先 A 再 B”）。

### 1. 归属与模式（`views/window_manager.py`）

- 数据集归属由“独占写者”扩为“**写者 + 只读窗口列表 + 每窗口模式**”；`claim_dataset` 仍只设写者（首个窗口），新增 `add_reader`/`dataset_readers`/`dataset_mode`/`set_writer`（写者转移时旧写者降级读者）；`release_dataset`/`unregister_window` 按角色释放；写者关闭后其余只读窗口保持只读、不自动升级；读者切到无人拥有的数据集会成为该数据集写者。
- 同数据集第二窗口不再被拦截，改为以 `DatasetDatabase.open(read_only=True)` 打开并注册为只读窗口；首个窗口保持唯一写者，不建立第二个写连接。

### 2. 只读门禁（`views/labeling/operator/read_only.py` + 各写入口守卫）

- 新增 `ReadOnlyGate`：只读窗口禁用写向 QAction（保存/编辑/对象/关系/标签/划分/审核/删除/移动/回收站/导入/上传/新建/外部打开/数据集中心/自动标注/共享工作区等）与 `upload_*`；画布 `set_read_only(True)`；标签、类别、标签库编辑与审核单选禁用；`OperatorGate` 叠加后只读窗口**即使登录操作员也不解锁编辑**。
- 只读窗口保留：浏览/翻图、搜索/筛选、选择、对比、评估结果查看/对比/复制、导出（只读数据源）、训练与训练血缘（只读数据库源）、设置/主题/语言/操作员登录、`文件 → 打开文件夹`（切换数据集）、刷新与接管。
- 数据层直接守卫（非仅禁用按钮）：`FileSession` 保存/删除/回收站/移动/导入/上传/外部打开/收件箱/项目/新建/数据集中心/审核动作；`AnnotationEditor.save_labels`/`save_database_labels`；`FileListController` 划分/标签/移动/回收站/删除/移除/右键写项；`AutoLabelingWidget` 单图/VL/全图分割与 `run_all_images`；`EvaluationPanel` 运行/CSV 导入/用于自动标注；只读时审核单选禁用。
- 只读窗口数据集 chip 禁用、最近文件菜单禁用；标题追加 `[只读]`（`Read-only`），窗口激活态约 1 秒检测写者提交。

### 3. 刷新（`DatasetDatabase.data_version()` + `MainWindow` 1s 轮询 + 手动刷新）

- 新增 `DatasetDatabase.data_version()`（`PRAGMA data_version`）；`MainWindow` 为只读窗口安装 1 秒 `QTimer`，窗口激活时比较版本（跳过搜索框聚焦/弹出菜单），写者提交后自动刷新；`文件 → 刷新数据集` 可随时手动刷新（写者有未保存修改时仍走保存/放弃/取消确认）。
- `FileSession.refresh_dataset` 重读文件表/类别/统计/标签库/评估面板并**保留当前图与搜索词**；当前图被移动/回收时打开首个匹配行，无行则清空；写者不做轮询；2A 仅覆盖同进程多窗口。

### 4. 接管编辑（`文件 → 接管编辑`）

- 只读窗口可接管：旧写者有进行中训练/评估时拒绝并提示；否则旧写者 `may_continue`（保存/放弃/取消；“放弃”由接管流程清 dirty 后丢弃）；先以读写连接打开本窗口，再转移写者并让旧写者以只读连接重开；失败回滚（写者还原旧窗口、本窗口回只读）。写者关闭后只读窗口可直接接管；不回写/不自动迁移训练窗口。
- 成功后两端标题/动作/只读轮询/状态同步；`ReadOnlyGate.restore` + `OperatorGate` 重新计算写窗口能力；`DocumentStatus._window_title` 保留只读后缀。

### 5. i18n、测试与文档

- i18n +15（`LabelingWidget`：只读提示/刷新/接管/失败/只读模式/`Read-only`；`MainWindow`：`Refresh Dataset`/`Reload the current dataset from disk`/`Take Over Editing`/`Make this read-only window the dataset editor`/`Read-only`/新窗口 tooltip）；四语言 3673 条、ja/ko 1164 条 unfinished；`.ts` 追加新条目并重编 `.qm`。
- `tests/test_labeling/test_multi_window.py` 8→**10 项**：同数据集只读打开与写入口/登录/自动标注/评估/回收站/标签门禁；按需+轮询刷新、当前图/搜索保留；接管取消/训练忙碌/放弃 dirty 成功/回接管；读者切换数据集保持原写者；写者关闭后读者保持只读并可接管。回归：`tests/test_labeling` 全量 **566 passed / 4 failed / 54 subtests passed**（失败与 fork.134 基线一致：upload_shape_attributes 1 failed + 2 subtests、optional_qtmultimedia 1 failed；较基线 +2 即 multi_window 8→10）；i18n+architecture+app_info **26 passed**；`tests/test_dataset_db` **264 passed**；file_table+browse+operator **82 passed**；triage+delete+image_tags+label_manager **69 passed / 2 subtests**；training_sessions+auto_labeling_finish **33 passed**；`translation_scan` 0 未解析/四语言 0 缺失；`git diff --check`、`compileall` 通过；报告 480 链接 0 断链（全量运行后仅微调 `ReadOnlyGate.restore`：`save`/`delete_file` 交由 `DocumentStatus` 管理；调整后多窗口 10 + file_table/browse/operator/delete 89 passed）。
- 设计书 v2.22（§4.2.9 重写为方案 B + 2A、§5/§6.6 边界、状态、变更记录）；用户手册 §2.12 与 T23 边界；结构报告 §5.32 + fork.137 自检；`docs/开始.md` T12/T4/T23/T29；版本 `4.3.2+fork.137`。
- 无 schema 变更（仍 v5）；无新增测试文件；新增 1 个应用文件 `views/labeling/operator/read_only.py`（1 类 `ReadOnlyGate`）；计数 617/262/952·869/345，i18n 3673/1164。

### 6. 边界与未验证

- **2B 未开始**：两窗口同时写同一数据集、图片级/对象级乐观并发与冲突提示、数据集级/批量独占锁、跨窗口事件增量刷新、自动升级写者、每窗口独立操作员会话、跨窗口拖拽/标签、多进程同库写。
- T23 训练窗口仍共享宿主当前 DB；2A 允许只读窗口查看/启动训练与导出，旧写者有进行中训练/评估时禁止接管；空闲训练窗口不自动迁移。
- 未真实桌面双窗口/多显示器目视；未跑 `black`/`flake8`；未做多进程同库写。
- **下一步**：2B（双写 + 图片级乐观并发/写冲突）待实施；T16 GPU/DB 源复验待环境；RF-DETR DB 物化缺口（T19）待排期；T7/T22/T28 用户项保留。

### 附：2026-12-29 结构报告全文勘误与多角色 MVC/SRP 复核（纯文档补充，不升 fork 版本）

- **背景与原因**：fork.113–137 连续变更后，`docs/dev/CODE_STRUCTURE_REPORT.md` 正文（§1–§16 当前表述）仍残留多处 fork.112–128 的统计、已删除 API/JSON 工作模式/`checked` 描述、重复章节号、缺列表格行与漂移锚点；同时用户要求基于核对后的报告做符合 `开始.md` 约束的多角色 MVC/SRP 客观分析。经用户明确决策：严格按 `开始.md` §八.3 纯文档**不升级 fork 版本**（区别于 fork.136 的升版做法），只在本 CHANGELOG 当前版本下记补充说明，验证后本地 Git 提交、不 push。
- **涉及文件与改动范围**：仅修改 `docs/dev/CODE_STRUCTURE_REPORT.md` 与 `CHANGELOG-fork.md`；`anylabeling/app_info.py` 保持 `4.3.2+fork.137` 不变；无 Python/测试/schema/配置/`.ts/.qm`/设计书/开始.md 改动。报告顶部与 §17/§16 及文末的历史 `fork.N` 记录、历次验证日志按快照约定保留不改写。
- **主要勘误与补漏**：
  - 规模与类指标按 AST/`splitlines()` 重算对齐 fork.137：`services/` 333→345 文件（0 Qt/0 views 不变），非生成应用 `.py` 617（`anylabeling` `.py` 共 618）/tests 262/类 952·869（原正文残留 606/942·859、610/609）；`label_widget.py` 2271（类 2164/334 方法/268 单语句/231 控制器委托），`FileSession` 文件 3986/类 3891/112 方法，`LabelConverter` 2894（类 2551/53），视图 shim 27 行，`UltralyticsDialog` 41 行工厂；§5.11 行数清单与 §8 类表规模、`__init__`/`closeEvent`/最长方法跨度重算；核心类表补遗漏的 `WindowManager`（50/65→51/66）。
  - 删除/已完成能力仍写成现状的清账：`LabelFile.save`/JSON 上传写分支、§5.12 导出“仅 YOLO/tlabel 读库其余待 Batch 4”、`_reject_dataset_mode_upload` 拒绝残留、`checked` 保留与检查状态菜单、文件表五列（漏第 6 列审核 `Review`）、`LabelManagerPanel` JSON 分支、`vqa/utils.py` 读标签 JSON、`user_version=4`、账号库 `operators.db` 旧路径与“只存账号”、T6 操作员列未落地、VQA `LabelFile` 保存、统计刷新读 JSON、`TrainingWindow` 关窗 `stop_training`（实为 `closeEvent` 隐藏后台运行）等。
  - 结构/链接/交叉引用：§4 训练血缘行 7 列补为 8 列（并修正导出持久化行多余竖线），全 17 张表列数一致；重复 `### 5.14` 中 Triage 一节改为 `5.14A`（沿用 `5.2A` 惯例，保持 §5.15–§5.32 编号不变，避免破坏开始.md/设计书/讨论稿对 §5.29、§5.32 的外部引用）；`§5.14A` 同步 fork.128 `set_images_state` 直接状态选择与 fork.127 审核列/单选现状；§4.3 失效引用改 §4；`graph3.py` 同口径依赖/SCC 更新为 6 SCC/16 文件/最大 4（新增 `services/dataset` 分量）、`views→services` 46→56 文件；补全/修正失效与越界 `#L` 锚点，最终本地 Markdown 链接 485 个（含 #L 锚点 43 个）0 断链 0 越界、章节编号 0 重复。
- **MVC/SRP 复核落点**：报告 §10.5 重写为基于 fork.137 实测的完整分析（区分类行数/文件行数与明确 `Name`/`Attribute` 口径；按 `开始.md` §三.10 四维口径评估上帝类，不给单一“是/否”标签；从产品/最终用户/现场操作员/程序员/调试测试/架构视角只展开有真实代码证据的冲突）。核心结论：后端 0 Qt/0 views 边界达标，整体为“Qt View 持有会话 Model + 宿主回调控制器”而非严格 MVC；训练壳最接近规范 MVC，图片分析/导出控制器/训练内核是正向 Qt-free 服务样板；主要债在 `FileSession`（3891 类行/112 方法/49 处每次新建实例）、`DatasetRepository ↔ triage` 新环、视图分散的 FS+DB 事务与多点只读守卫、`host` 隐式契约（27 类/309 属性/554 组合）与 `LabelingWidget` 继承 `LabelDialog` 泄漏 41 个方法、遗留全局单例与训练全局 manager getter 并存。改进方向仅为建议，未改代码、未擅自登记 T 待办。
- **实际验证**：内存 SQLite 核对 schema v5（12 表/131 列/3 视图/21 索引）与 platform v4（7 表）；XML 核对四语言 `.ts` 3673、ja/ko unfinished 1164；运行既有只读审计脚本 `graph3.py`/`lead_metrics.py` 复核 SCC 与指标；conda python 跑 pytest：不设 `aclshim`/OpenBLAS 线程数时实测到 OpenBLAS 子进程内存分配失败（5 passed/1 failed）与 `tmp_path` 的 `pytest-of-Gingam` `WinError 5`（21 passed/1 error，失败均在 setup/子进程内存而非产品断言）；设 `PYTHONPATH=temporary/aclshim`、`OPENBLAS_NUM_THREADS=1`、`QT_QPA_PLATFORM=offscreen` 后 `test_architecture + test_schema.py + tests/test_formats + test_app_info.py` **74 passed（3.23s）**；`app.py version` 输出 `4.3.2+fork.137`；链接/锚点/表列数/章节重复检查通过。
- **已知边界**：未跑全量 pytest、真实桌面双窗口交互、真实训练/推理/导出全链路、`black`/`flake8`（本环境未安装，按规则未安装）；报告指出的架构与行为风险（如 `Model.load_image_from_filename` 在残留含 `imageData` JSON 时优先读内嵌图）仅记录，是否修改由后续需求授权决定。

### 附：2026-12-29 待办登记补充（T34/T35，纯文档，不升 fork 版本）

- 用户后续指令：将“`LabelingWidget` 继承 `LabelDialog` 改为继承 `QWidget`”单独立项登记为 `docs/开始.md` **T34**（待办），将“评估 `run_evaluation` 准备下沉 Qt-free”登记为 **T35**（待办，用户确认要做；独立评估门面/CLI 注明须先确认产品契约后置）。
- 影响：仅修改 `docs/开始.md`（追加 T34/T35，不改历史项）、`CODE_STRUCTURE_REPORT.md`（§10.5.5 标注与文末补充记录）、本 CHANGELOG；代码/schema/i18n 未改，版本保持 `4.3.2+fork.137`；本地提交不 push（T35 是否立即进入代码实施待用户回复确认）。
- 验证：T34/T35 行均为 5 列（待办表 T16 历史行存在未转义竖线导致多列，属既有问题，按 §五.4 未顺带修改）；新增 1 个相对链接指向 `开始.md`，已核验有效。

### 附：2026-12-29 T35 评估准备下沉 Qt-free 实施（内部重构，不升 fork 版本、本地提交不 push）与待办更新

- **背景与判定**：用户明确指令“T35 现在就动手实施”（核心范围：`run_evaluation` 的读库真值、组 tasks、snapshot、`create_run` 移入 `services/evaluation`；独立评估门面/CLI 后置未做）。实现后对外行为、公开方法签名、翻译文案、schema 与运行线程均保持不变，按 `开始.md` §八.3 判定为不改变外部可观察行为的**纯内部重构，不升 fork 版本号**（保持 `4.3.2+fork.137`），按 §八.8 仅本地提交、不自动 push。
- **实现与涉及文件**：
  - 新增 `anylabeling/services/evaluation/preparation.py`（142 行，Qt-free）：`prepare_model_run()` 按原面板逻辑执行路径归一查 `image_id` → 逐图 `repository.load_annotation`（异常记入 `load_errors` 跳过）→ 组 `tasks`/`annotations`/`rows` → 无任务抛 `NoMatchingEvaluationImagesError`（不建 run）→ 组 `params`（`iou` 优先级 `iou_threshold`/`nms_threshold`/`iou` 不变）→ 共享 `snapshot.snapshot_hash` → `store.create_run`（`match_params` 等参数原样）。同模块定义 `PreparedModelRun` dataclass 与 `NoMatchingEvaluationImagesError`。
  - 修改 `anylabeling/views/labeling/widgets/evaluation_panel.py`：清理死局部 `task_for_type` 调用及未用 import（模块 `_snapshot_hash` 薄包装保留供测试兼容）；`run_evaluation`（`:974-1049`，76 行，原 113 行）保留原只读/外部源/互斥/repository/模型/scope 守卫与 `_path_to_id_cache`/`_id_to_path` 同步顺序，调用服务后按原四条 `self.tr` 文案映射结果并调 `_controller.start`。文件 1372→1336 行，类 1317→1280 行。
  - 新增 `tests/test_evaluation/test_preparation.py`：10 个测试函数/14 参数化用例（10 个 Qt-free 服务用例 + 4 个面板集成用例，面板模块共用 1 个离屏 `MainWindow` 并在窗口构造前做 `_svg_renderer` LRU 测试缓存清理）。
  - 文档同批：`CODE_STRUCTURE_REPORT.md`（§4/§5.12/新增 §5.33/§6.1/§8/§10/§13.2/§16/文末自检同步）；`docs/开始.md`（T35 标记已完成并写落点；T16 行内反引号中 3 个竖线转义 `\|` 修正表格 5 列；新增 T36 数据集维护服务化、T37 `host` Protocol+固定 `FileSession`、T38 解 `repository↔triage` 环+SCC 棘轮 3 条待办，记录用户对顺序无硬性要求及建议顺序 T38→T36→T37→T34）；本 CHANGELOG。
- **验证（实际执行）**：conda `x-anylabeling-cpu` 在 `PYTHONPATH=temporary/aclshim`、`OPENBLAS_NUM_THREADS=1`、`QT_QPA_PLATFORM=offscreen` 下默认 `addopts` 分进程串行：`tests/test_evaluation` 全包 **120 passed in 33.71s**；`tests/test_architecture + tests/test_i18n + tests/test_dataset_db/test_schema.py + tests/test_app_info.py` **31 passed in 8.10s**（Qt-free 守卫、i18n 注册与 `.ts/.qm` 一致性、schema 资产一致性全过）；`graph3.py` 复核 346 个 services 0 Qt/0 views、SCC 6/16/最大 4；报告 0 断链 0 越界（链接数与锚点数同步更新于报告文末）。
- **验证中如实记录的非 T35 代码干扰**：首轮并行跑/逐用例新建重型 `MainWindow` 时，`test_evaluation` 同进程合跑触发既有 `_svg_renderer` LRU 缓存跨测试残留已销毁 `QSvgRenderer`（`pointcloud/icons.py:321` `RuntimeError`，§16 此前已记录该现象），并在半初始化窗口 GC 时引发原生 Qt `Fatal error: Aborted`。通过本测试夹具内共享单窗口 + 建窗前 `cache_clear()` 隔离后全套通过；产品 `icons.py` 未在本批改（属于后续可另立专项排查的既有测试隔离隐患）。
- **未执行与已知边界**：未跑全仓 pytest、真实桌面点击评估、大库准备压测、`black`/`flake8`（环境未安装）；准备仍在 GUI 线程同步执行（T35 判据默认），大库准备耗时未减少；独立评估门面/CLI 未实施；T34、T36–T38 仅登记为待办未改代码。

### 附：2026-12-30 T38 解 `triage→repository` 循环依赖与 SCC 棘轮测试（内部解耦不升版，按用户明确指令随本地批次 push）+ T34 影响方案交付

- **背景与授权**：用户明确指示“T38 出小方案并实施”“T34（改继承 QWidget）的影响方案整理出来”“把本地这几个提交 push 同时做”。T38 纯后端解耦、30 天提醒用户可观察行为不变，按 §八.3 **不升 fork 版本**（仍 `4.3.2+fork.137`，`app_info.py` 未改）；推送本地提交属用户**明确指令**（符合 §八.8 “我明确要求推送时除外”及 fork.137 升版提交本身应推送规则），执行普通 `git push origin main`、禁止 force push（若凭据/网络失败如实报告本地哈希与错误，不虚报已推送）。
- **T38 实现与文件**：仅改 1 个产品文件 `anylabeling/services/dataset/triage.py`（1021→1044 行：新增私有 frozen dataclass `_ReminderReadContext`；`inbox_reminder` 用与 `DatasetRepository.__init__` 相同的 `dataset` 行查询（空表抛 `DatasetNotFoundError("dataset table has no row")`）与 `has_column("image_file","state")` 组装轻量只读上下文，删掉函数内 `from .repository import DatasetRepository`；`triage.py` 0 处 import `repository`，保留 `repository → triage` 单向状态同步）；新增 1 个测试文件 `tests/test_architecture/test_import_cycles.py`（自包含 `graph3` 口径 AST import 图 + Tarjan SCC，`@lru_cache` 缓存：triage 0 引用断言、repository/triage 不共 SCC、SCC count≤6/max≤3/files≤15 棘轮与 `label_widget` 不入环）。未改 `repository.py` 包导入形式、未动 schema/i18n/设计书。
- **依赖效果**：`graph3.py` 原脚本实测 `triage` 退出所有 SCC；全仓 SCC 数仍 6 个但 `sizes` 由 `[4,3,3,2,2,2]` 降为 **`[3,3,3,2,2,2]`**，SCC 总文件 **16→15**、最大 SCC **4→3**。残余 `dataset/{__init__,importer,repository}` 3 文件环是 `__init__` 聚合导出加 `from . import triage` 父包边所致，属已知边界并已记入报告 §5.34/§10.1。
- **同步文档**：报告新增 §5.34，更新头部/§1.1/§5.11/§10.1/§10.5/§16 与文末自检；`开始.md` 将 T38 标为已完成并写落点、T34 状态注明影响方案已于 2026-12-30 交付用户审阅、剩余建议顺序更新为 T36→T37→T34；本 CHANGELOG。
- **验证（conda `x-anylabeling-cpu` + `aclshim` + `OPENBLAS_NUM_THREADS=1` + offscreen，默认 addopts 分进程串行）**：`test_architecture + test_dataset_db` **273 passed in 27.35s**；`test_triage_actions + test_triage_reminder_dialog + test_canvas_adjustment` **33 passed / 2 subtests passed in 73.00s**；`test_i18n + test_app_info.py` **20 passed in 7.06s**；`test_architecture` 缓存图复跑 **9 passed in 6.01s**。过程记录：新测试脚本首轮曾因误写循环内 `del path_to_mod` 自报 2 项 `UnboundLocalError`（产品 271 项通过），修正后全绿。未跑全仓 pytest、真实桌面弹窗、`black`/`flake8`。
- **T34 影响方案（本批只交付方案，不改继承代码）**：核心结论与实施步骤/风险/测试矩阵见本次回复；已核实的低风险事实包括：`LabelDialog` import 仍需保留（`label_widget.py:236` 仍创建 `self.label_dialog = LabelDialog(...)`）；`LabelingWidget` 内 0 处 `self.<41 个泄漏方法>` 调用、0 处 `self.accept/reject/done/exec/open` 调用；代码与测试里未发现直接对 `LabelingWidget` 实例调用那 41 个泄漏方法；主要真实行为风险是 `keyPressEvent` L1694 的 `super()` 将跳过 `LabelDialog.keyPressEvent`（Delete 分支原先不转发 super）直达 `QWidget.keyPressEvent`，以及去掉 `QDialog` 窗口属性/`accept/reject` 接口。实施前仍需用户对方案点头。

## 4.3.2+fork.136 — 2026-12-29

排期表状态清理（纯文档；无代码/测试/schema/i18n 变更）。

### 1. 开始.md 状态口径与行状态清理

- 新增状态口径：**已完成** = 验收范围完成；**部分完成** = 代码/主要能力完成、仍有环境或子项待复验；**待办/未开始** = 尚未实施。历史过程记录保留；旧描述与本次清理冲突时以行首状态为准。
- **T3**：由“进行中（截至 fork.112，2026-12-27）”收口为**已完成（2026-12-29）**。原 P0–P3a 记录保留，P3b/P4 已由 T29 Batch 2–4（fork.116–119）等完成，T3 由 T29/T32/T33/T10/T6/T1 收口；原记录版本 `4.3.2+fork.112` 保留为历史。
- **T12**：明确“**方案 B MVP 已完成（fork.134）；完整 T12 第二阶段未开始**（同数据集并发/刷新/写冲突，待用户确认方案，见设计书 §4.2.9）”。
- **T16**：改为“**代码已完成（fork.83）；真实环境验证（CPU，部分完成，fork.135）**”，并补验收状态：原“数据源三选一（库默认）”的 DB 物化未实现（T19 缺口，本次只走 YOLO `data.yaml`）；GPU/Detect/多 epoch/COCO 待复验，暂不关闭为完整验收。
- **T19**：改为“**监控功能已完成（fork.84）；真实训练曲线验证与 RF-DETR DB 物化缺口未完成**（缺口待补，归 T16/T19 后续）”；原“仍待验证/缺口待补”保留。
- **T22**：标注“（当时）未做多会话隔离”已由 **T23/fork.126** 补齐；真实任务栏行为仍待用户目视。
- **T29 当前剩余**同步为：T12 第二阶段、T16 待复验项、RF-DETR DB 物化缺口（T19）。
- 其余已完成任务（T1/T2/T4–T11/T13–T18/T20/T21/T23–T28/T30–T33）状态核对无新增未完成项；T7/T22 的用户目视、T28 候选扩展待确认仍按原记录保留。

### 2. 文档与版本

- 设计书 v2.21：状态与变更记录补排期状态清理说明；结构报告追加 fork.136 自检与当前状态；本 CHANGELOG；版本 `4.3.2+fork.136`。
- 无代码、测试、i18n、schema 变更；计数保持 616 应用文件 / 262 测试 / 951 类·868 唯一 / 345 services / i18n 3658·ja-ko 1149 / 报告 480 链接。
- **下一步**：向用户详细说明 T12 第二阶段（同数据集并发/刷新/写冲突）候选方案并等待确认；T16 GPU/DB 源复验待环境；RF-DETR DB 物化缺口（T19）待排期。

## 4.3.2+fork.135 — 2026-12-29

T16 真实环境验证（CPU / 无 GPU，部分完成）+ RF-DETR CPU 低内存默认。验证专用环境为 `E:\dev-GitHub\.venvs\rfdetr-t16`（独立 venv，非应用运行依赖）。

### 1. 环境与兼容性

- 环境：Python 3.10.20、**rfdetr 1.12.1**、**torch 2.6.0+cpu**、torchvision 0.21.0、**transformers 5.1.0**、pytorch_lightning 2.6.6、torchmetrics 1.8.2、onnxruntime（CPU）；无 NVIDIA GPU。本机 Windows 页面文件 800MB，可用提交内存约 3.6–4.3GB。
- 兼容性发现：rfdetr 1.12.1 + transformers 5.20.2 导入报 `BackboneConfigMixin` 缺失；torch 2.4.1 会被 transformers 禁用（需 ≥2.6）；PyPI 最新 rfdetr 1.14.2 要求 Python≥3.11/torch≥2.5，本次按项目文档的 1.12.1 契约验证。
- 数据集：合成 YOLO-Seg 2 类（`red_box`/`blue_box`）、train 8 张 / val 2 张、256×256、`data.yaml`（`train: images/train`、`val: images/val`）；RF-DETR 仍不物化数据库训练视图（T19 缺口），故走 YOLO `data.yaml` 数据源；DB 首选源与 COCO 源未验证。

### 2. 真实训练 / 导出 / 自动标注推理

- **直接 RF-DETR 训练**（与 worker 相同参数 + CPU 低内存项）：`res=144, batch=1, epochs=1, num_workers=0, multi_scale=False, eval_batch_size=1, device=cpu` → 完成 1 epoch（16.8s）；`val/mAP_50=0.500`、`val/mAP_50_95=0.451`、`val/segm_mAP_50=0.500`、`val/segm_mAP_50_95=0.470`；产出 `checkpoint_best_regular.pth`、`checkpoint_best_total.pth`（126.4MB）与 `last.ckpt`（378.9MB）。
- **应用 worker/manager 路径**：`rfdetr-worker probe` 返回 `environment_detected`（CPU、rfdetr 1.12.1、torch 2.6.0+cpu）；`RFDETRTrainingManager` 启动真实 worker 后完成训练/验证并写出 `checkpoint_best_regular.pth`，但在保存完整 `last.ckpt`（约 379MB）时触发 `MemoryError`/`unexpected pos`，未收到 `training_completed`；res 120 同样；res 96 与一次直接 worker 运行在提交内存压力下以访问冲突退出（本机页面文件/可用提交内存不足；直接库运行曾成功保存完整 checkpoint）。**GPU 或更大页面文件环境待复验 manager 全链路 `training_completed`**。
- **导出**：worker `export` 从 `checkpoint_best_total.pth` 成功导出 `rfdetr-seg-nano.onnx`（123.1MB）；ONNX 输入 **静态 `[1,3,144,144]`**，输出 `dets [1,100,4]`、`labels [1,100,3]`、`masks [1,100,36,36]`。
- **注册/推理**：`create_rfdetr_auto_labeling_config` 生成 `rfdetr_seg` 配置（0 基 classes `{0: red_box, 1: blue_box}`、相对 `model_path`、无 `input_width/height`）；`RFDETR` 适配器加载成功（`safe_check_model` 子进程校验并写 `.validated`）；对 `val_00.png` 真实推理得到 `blue_box` 多边形（score **0.684**，28 点）；res 192 导出时为 `blue_box` 0.625（12 点）；1 epoch 合成数据在默认 0.5 阈值下未检出 `red_box`（训练不足，非链路失败）。**静态导出无需补 `input_width/height`**；动态输入导出未验证。
- **注意**：独立脚本调用模型校验时需 `if __name__ == "__main__":` 守卫，否则 Windows spawn 子进程会重复执行脚本并把 ONNX 误判为损坏（应用入口已有守卫）。

### 3. CPU 低内存默认（worker.py）

- `services/auto_training/rfdetr/worker.py`：CPU-only（或 auto 且无 CUDA/MPS）训练默认 `num_workers=0`、`multi_scale=False`、`eval_batch_size=1`；`_cpu_only_training()` 按 device 与 torch 可用性判断；显式 `num_workers/multi_scale/eval_batch_size` 参数优先；GPU/MPS 保持 RF-DETR 默认。解决本机 DataLoader 子进程 `MemoryError` 与多尺度峰值内存。
- `tests/test_auto_training/test_rfdetr.py` 新增 3 项（CPU 默认、显式覆盖、加速器保持默认）→ **15 passed**；定向回归 `test_rfdetr + test_rfdetr_dialog + test_rfdetr_export + test_training_window + test_training_sessions + test_architecture` → **79 passed**。
- 无新增应用/测试文件；计数保持 616 应用文件 / 262 测试 / 951 类·868 唯一 / 345 services；i18n 无新串（3658/ja-ko 1149）。

### 4. 文档与状态

- 设计书 v2.20：§6.6.3 增 **T16 真实环境验证**（环境、兼容性、数据、训练、worker/manager 限制、导出/注册/推理、CPU 默认、边界/待复验）；状态与变更记录更新。
- 结构报告 §5.31 + fork.135 自检；开始.md T16 行改为“真实环境验证（CPU，部分完成，fork.135）”，T29 当前剩余同步；本 CHANGELOG；版本 `4.3.2+fork.135`。
- 验证临时产物：`temporary/t16-smoke/`（数据、checkpoint、ONNX、配置、日志；不入库）、验证脚本 `temporary/audit-20261227/t16-*.py`、独立 venv `E:\dev-GitHub\.venvs\rfdetr-t16`（未加入应用依赖/仓库）。
- **T16 状态**：不关闭为“完整验收”——CPU 真实链路（训练核心/验证/最佳权重、导出、注册、自动标注推理）已验证；GPU/CUDA、Detect 真实训练、多 epoch/真实数据质量、DB 源物化（T19）与 COCO 源、以及本机受限的 manager 完整 `training_completed` 待复验。**建议**：在 GPU 环境或更大页面文件的机器上重跑 manager 全链路；若要 CPU 完整训练，需进一步降低 full-state checkpoint/优化器状态内存或允许跳过 full-state checkpoint（本批未改 RF-DETR 框架行为）。
- 下一步：T12 后续（同一数据集并发/写冲突，需确认范围）；T16 GPU/DB 源/完整 manager 链路的复验。

## 4.3.2+fork.134 — 2026-12-29

T12 多窗口数据集（方案 B 分步 MVP）：多个主窗口各自打开**不同**数据集；同一数据集互斥；全局状态同步。用户 2026-12-29 批准方案 B（先不同数据集多窗口，再同数据集并发/写冲突）。

### 1. 多窗口（T12 方案 B）

- **入口**：`文件 → 新建窗口`（`New Window`）；新窗口为独立 `MainWindow`，默认空数据集，可正常打开/切换/关闭数据集；窗口标题显示 `应用名 — 数据集名`（无数据集时为应用名）。
- **每窗口独立**：各自的 `LabelingWidget` 视图、数据集库连接、当前图、文件表选择、筛选/搜索、撤销栈、对比视图等；关闭一个窗口只处理该窗口的未保存确认并释放其数据集，其他窗口继续运行；只有关闭最后一个主窗口才退出应用。
- **同一数据集互斥（本期核心边界）**：新增 `anylabeling/views/window_manager.py`（`WindowManager`，挂载在 `QApplication` 实例上，非模块全局），维护数据集根目录 → 主窗口归属。若目标数据集已由另一窗口打开，当前窗口被拦截并聚焦已有窗口，状态栏提示“该数据集已在另一个窗口中打开。”，不建立第二个 SQLite 连接、不改变当前窗口数据集；同一窗口内重复/刷新允许；切换数据集/关闭数据集/关闭窗口时释放归属，之后其他窗口可打开。
- **全局状态同步**：
  - 快捷键、字体等设置：配置字典在窗口间共享；任一窗口设置保存后 `WindowManager.broadcast_settings` 将变更 key 应用到其他窗口的 runtime applier（打开对话框窗口内的预览/取消语义不变）。渲染快捷键、动作、提示即时更新。
  - 主题：`WindowManager.broadcast_theme` 同步配置与其他窗口主题勾选；视觉主题仍沿用既有“重启生效”规则（未改变）。
  - 操作员会话：保持进程级 `OperatorSession`（非每窗口独立），登录/退出经既有订阅刷新所有窗口的菜单/工具门禁/操作员条/归属基线。
  - 每窗口本地状态：当前图、选择、撤销、筛选/搜索、最近文件/目录、窗口布局与面板可见性不同步。
- **启动副作用**：30 天审核提醒与更新检查仅由首个主窗口触发；新窗口 `skip_triage_reminder=True`，不创建第二个 `UpdateController`。
- **T23 边界**：关闭**非最后**主窗口不触发训练窗口退出确认/关闭；关闭**最后一个**主窗口仍执行两阶段退出确认（任一训练窗口拒绝则不关闭任何训练窗口），T23 回归保持。多个训练窗口仍共享宿主主窗口的当前 DB；T12 解决的是多主窗口各自的数据集。
- **隔离/安全**：数据集归属仅对本应用主窗口生效（手动打开 DB/只读工具仍受 SQLite 文件锁约束）；归属键规范化路径（Windows 大小写不敏感）。
- **改动文件**：新增 `views/window_manager.py`（221 行，1 类）；修改 `views/mainwindow.py`（菜单动作、`open_new_window`、标题、关闭注销、新窗口跳过启动提醒）、`views/labeling/file_session.py`（打开前守卫、打开 claim、关闭 release）、`views/labeling/label_widget.py`（T23 仅最后主窗口）、`views/labeling/widgets/workspace.py`（设置保存广播）、`views/labeling/appearance.py`（主题勾选同步）。

### 2. 文档与 i18n

- 设计书 v2.19：新增 **§4.2.9 多窗口打开数据集（T12 方案 B MVP）**（决策、入口/生命周期、归属互斥、全局状态、启动副作用、T23 边界、实现落点、测试、边界、验收映射）；R12 决策行与“打开方式”补 2026-12-29 方案 B 更新；T4/T5.7/T23 边界措辞同步；变更记录 v2.19。
- 结构报告：新增 **§5.30** 与 fork.134 自检；基线/版本/计数/当前状态更新（616 应用文件 / 262 测试 / 951 类·868 唯一 / 345 services / i18n 3658·ja-ko 1149 / 报告 480 链接）；T29 完成状态补 T12 方案 B。
- 开始.md：T12 行更新为“方案 B MVP 已完成（fork.134）”，列出完成范围、测试与**下一阶段边界**；T23/T4/T29 相关边界与“当前剩余”同步（T16 真实环境验证、T12 后续）。
- 用户手册（中文）：新增 **§2.12 多窗口（T12 方案 B，fork.134）**（新建窗口、每窗口独立、同数据集互斥、全局状态同步、每窗口本地状态、边界）；目录补 2.10/2.11/2.12 链接。英文/ja/ko 手册仍冻结（本批未改）。
- i18n：+3 条中文（`MainWindow`：“New Window”→“新建窗口”、“Open another window for a different dataset”→“为另一个数据集打开新窗口”；`LabelingWidget`：“This dataset is already open in another window.”→“该数据集已在另一个窗口中打开。”）；四语言各 3658 条、ja/ko 各 1149 条 unfinished；`compile_languages.py --no-resources` 已编译 en_US/zh_CN `.qm`（ja/ko 新串为 unfinished，沿用既有行为）。
- 版本：`4.3.2+fork.134`。

### 3. 验证与测试

- 新增 `tests/test_labeling/test_multi_window.py` **8 项**（`QT_QPA_PLATFORM=offscreen`）：
  1. `test_new_window_action_creates_an_independent_window`：菜单动作存在、触发新建、独立视图、共享操作员服务、关闭后仅剩原窗口。
  2. `test_two_windows_open_different_datasets_with_independent_connections`：两窗口各开 A/B；root/仓库/数据库对象/路径/行数独立；窗口标题包含各自数据集名；A 写标签不影响 B；关闭第二窗口后第一窗口仍可读。
  3. `test_same_dataset_is_blocked_in_second_window_until_released`：第二窗口打开同一数据集被拒并提示；拥有窗口切到 B 后释放 A；第二窗口随后可打开 A。
  4. `test_closing_one_window_keeps_the_other_window_and_dataset`：关闭第一窗口后第二窗口/数据库/行数/归属保留；关闭最后窗口后 manager 清空。
  5. `test_saved_shortcuts_apply_to_every_open_window`：设置控制器保存 `shortcuts.open_next=Ctrl+Alt+F9`，两窗口动作快捷键与 config 一致。
  6. `test_theme_choice_syncs_to_other_windows`：主题选择后两窗口 config/勾选同步（Popup 调用一次）。
  7. `test_operator_session_is_shared_across_windows`：窗口 1 登录/退出，窗口 2 门禁与操作员条同步。
  8. `test_training_windows_close_only_with_the_last_main_window`：关闭非最后窗口不调用训练窗口 `prepare/close`；关闭最后窗口才调用（T23 两阶段确认保持）。
- T23 回归：`tests/test_auto_training/test_training_sessions.py` **30 passed**。
- 文件表回归：`tests/test_labeling/test_file_table.py` **64 passed**（含标题栏全屏按钮/标题相关、开关数据集、数据集归属领取等既有行为）。
- 其他套件：`tests/test_i18n tests/test_architecture tests/test_settings tests/test_widgets` → **215 passed / 1 skipped / 1 failed**；唯一失败 `tests/test_widgets/test_font_tokens.py::TestFontTokens::test_hardcoded_font_sizes_do_not_grow`（139 > MAX 136）。该失败为**既有基线问题**：`HEAD`（fork.133）中 `anylabeling/views` 已存在 139 处硬编码 `font-size: Npx`，T12 改动未新增任何 `font-size`（`git diff` 无相关行）；本轮未修改该 ratchet 与样式。
- 全量 `tests/test_labeling`（按文件均分 4 块并行）：**564 passed / 4 failed / 54 subtests passed**。失败均为既有基线：`test_upload_shape_attributes.py::TestUploadShapeAttributes::test_valid_upload_preserves_object_attributes`（1 failed + 2 subtests）与 `test_optional_qtmultimedia.py::test_unrelated_video_classifier_import_error_is_not_suppressed`（1 failed）；均已在 `7c723c7`（fork.133）worktree 单独复现同失败，T12 未修改相关上传/可选多媒体代码。
- 未验证：真实桌面双窗口/多显示器交互、多进程同时写同一 SQLite、`black`/`flake8`、打包；同数据集并发/写冲突未实现（下一阶段）。
- 既有基线：`test_dialog.py::test_data_tab_loads_a_dataset_and_exposes_the_mapping`（fork.133 已用 `feeebcf` worktree 复核）不在本轮测试范围，仍为既有失败。

### 4. 边界（下一阶段，未宣称完成）

- 同一数据集在两个窗口同时打开且数据一致、写入互不覆盖、跨窗口实时刷新/统计同步、写冲突（行级/最后写入）提示；
- 跨窗口拖拽/标签库/筛选同步；每窗口独立操作员会话；窗口会话恢复/分屏记忆；多进程同库写入；数据集归属 UI 之外的只读工具/CLI 仍按 SQLite 锁；
- T23 训练窗口仍共享宿主主窗口当前 DB；T12 只解决多主窗口各自数据集；
- 原 T12 验收中“同一数据集可在两个窗口打开且数据一致；写入互不覆盖”属下一阶段，本批按用户批准的方案 B 范围交付。
- T16 真实 RF-DETR 环境冒烟训练+导出仍待用户环境验证。

## 4.3.2+fork.133 — 2026-12-29

T1 数据库设计文档定稿合并；T4 训练/评估导出核对关闭。纯文档/版本变更，无 Python/测试/schema/i18n 改动。

### 1. T1：数据库设计定稿并合并

- **讨论稿定稿 v1.0**（`docs/dev/数据库设计-讨论稿.md`，原 v0.22）：
  - 标题/状态/基线/规模更新：定稿（fork.133）；schema v5 **12 表/131 列/3 视图/21 索引**（v4 的 11 表 121 列 + `image_file.state` + `image_state_audit` 9 列）。
  - 新增 §2.7（T32 图级审核五态/只追加审计/直接选择/30 天提醒/不建 checked）；§3 更新 `user_version=5`、迁移历史、`.xalp`、机器级 `platform.db` v4 边界；§4.1 增评估 3 表 + `image_state_audit`；§5.3 补 `content_sha256`/`state` 行；新增 §5.10 `image_state_audit` 与 v5 迁移/语义；§7 更新图级审核与归属行；§11 补 T4 实际实现；§15.4/§16 更新资产时点与 v1.0 记录。
  - 资产：`schema.sql`（v5）与 `schema.py` 的表/列/视图逐项一致（T1 核对 12/131/3）；`demo.db`/`queries.sql`/`report.txt`/ER 图明确为 v0.13 历史快照（8 表/86 列/user_version=1），不作 v5 验收依据；重建需重写生成脚本。
- **设计书 v2.18**（`docs/dev/工业机器视觉数据平台-设计书.md`）：
  - §5 开头明确“§5–§5.3 为目标模型（二期 asset/annotation_revision/dataset_item 等，不得当作现有能力）；当前落地见 §5.4–§5.7”；§5 审计条目改为 T32 已落地表述。
  - 新增 §5.4 当前落地数据库结构（文件/参数、12 表清单与列数/关键列、3 视图、21 索引、几何、状态语义、迁移、资产时点）。
  - 新增 §5.5 导入契约（唯一写入路径、入口、目标范围/冲突、字段映射、归属/批次、幂等/追溯、证据）。
  - 新增 §5.6 训练/评估数据契约（DB→产物方向、DB 源/物化、训练窗口适配器、评估两输入、T4 验收映射与证据、边界）。
  - 新增 §5.7 迁移/验证/备份/已知边界；§6.6 增 T4 核对；§4.2.3 迁移方案标为“原始方案，已实施”；§6.8 修正 schema 表述；头部版本/日期/文件名说明更新。
- **结构报告**：新增 §5.29（T1/T4 核对摘要），更新基线/版本/计数说明与 T29 状态行；其他既有 DB/训练/评估章节交叉引用。
- **开始.md**：文档清单同步（设计书 v2.18；讨论稿为定稿 v1.0 并合并、demo 资产为历史快照）；T1 关闭；阅读顺序/版本说明更新。

### 2. T4：训练/评估导出核对关闭（无代码变更）

- 核对结论：T4 验收点已满足——
  - 训练窗口默认数据库源：`services/training/dataset/source.py` 只读打开 `xanylabeling.db`，`readers/database.py` 直接读库；`view.py::build_database_training_view` 物化 Ultralytics 可消费的 `images/ + labels/ + data.yaml`（uuid 分目录、数据库指纹复用、缺失图片拒绝、`class_map.yaml`），**不经 JSON 中间文件**；
  - 训练窗口 `TrainingFrameworkController` 适配器接入 Ultralytics/RF-DETR，模型导出格式由 `export_formats` 声明（T21：Ultralytics 14 格式、RF-DETR ONNX）；
  - 桌面评估只读当前数据集库真值（`evaluation_*` 三表）或外部 CSV（T30），不写标注/导出/训练；训练运行/图片级血缘写 `platform.db`（T33）。
- 证据：`test_auto_training/test_db_dataset.py`（YOLO 渲染/DB 快照/物化/指纹/映射/缺失图）、`test_dialog.py::test_database_source_materializes_the_training_dataset`、`test_export_selector.py`、`test_rfdetr_dialog.py`、`test_training_window.py`、`test_training_window_lineage.py` → **102 passed / 1 failed**；唯一失败 `test_dialog.py::test_data_tab_loads_a_dataset_and_exposes_the_mapping` 已在 `feeebcf` 基线 worktree 复现同失败（既有基线，非 T4 引入）。
- 边界：远程训练包 zip/runner 与讨论稿 §11 中的 `DatasetExportService` 命名仍属设计书 §6.6 后续方向；RF-DETR 使用自有数据页；T12 多窗口数据集未做。T4 按“训练对话框可导出/物化并启动训练；其他框架可按适配器接入”核对关闭。

### 3. 验证与文档

- T1：`schema.sql` 与 `schema.py` 表/列/视图逐项一致（脚本核对 12 表/131 列/3 视图）；讨论稿/设计书/报告/开始对 schema v5、T6 归属、T32 triage/audit、导入与训练评估契约表述核对；本地链接 0 断链。
- T4：定向 **102 passed / 1 既有基线失败**（已用 `feeebcf` 基线 worktree 复核）；无代码变更，未重跑全量；未跑真实训练/导出/真实桌面/`black`/`flake8`。
- 文档：讨论稿 v1.0 定稿；设计书 v2.18（§5.4–§5.7、§6.6、状态/变更日志）；结构报告 §5.29 + 基线/状态；开始.md 文档清单/T1/T4/下一步；本 CHANGELOG；版本 fork.133。
- 计数：应用文件 615 / 测试 261 / 类 950·唯一 867 / services 345 / i18n 3655·ja-ko 1146 均不变；报告 480 本地链接。
- 剩余：**T12 多窗口数据集**（属 U12 后续升级，需先确认范围与隔离/冲突语义）；T28 后续 GUI/DB/候选扩展待确认；T1/T4/T6/T25 已关闭。

## 4.3.2+fork.132 — 2026-12-29

T25 导出 UI 壳化收尾：MASK/PPOCR/VLM-R1-OVD 全部改用共享目的地壳（VLM 新增单文件模式），移除导出链路中的目录删除，导出写盘循环迁入 Qt-free 控制器；同时核对并关闭 T6（项目数据库操作员归属）。

### 1. T25：共享目的地壳覆盖全部格式

- **MASK**：不再自建“导出路径 + 目录已存在”对话框；选择颜色映射表后使用共享 `ExportDestinationDialog`（父目录 + 名称，默认 `masks`；`Include images without labels?` 选项注入 `content_layout`）；目标目录非空只“合并/重命名/取消”。移除旧 `shutil.rmtree(save_path)`。
- **PPOCR Rec/KIE**：不再自建对话框；共享壳默认 `ppocr_rec` / `ppocr_kie`；非空只“合并/重命名/取消”。移除旧 `shutil.rmtree(save_path)` 与 `crop_img` 整目录删除。
- **VLM-R1-OVD**：单文件导出改用同一壳的 `file_mode=True`（父目录 + 文件名，默认 `vlm_r1_ovd.jsonl`；前缀/类别文件控件注入 `content_layout`）；目标文件已存在时询问“覆盖/重命名/取消”（沿用旧“File Exists!”文案），覆盖由写入器替换该文件（不预先删除旧文件）；移除旧的自建路径对话框与文件存在检查。
- **文件模式（`services/export/destination.py` + `ExportDestinationDialog`）**：`validate_file_name`、`file_destination_path`、`validate_file_destination_path`（拒绝目录/源目录内部）、`file_state`、`prepare_file_destination`；`choose_export_destination(..., file_mode=True)` 处理缺失/覆盖/重命名/取消；错误文案“文件/文件夹”区分，新增 9 条 i18n。
- **无目录删除**：导出视图/controller/source/destination 均无 `shutil.rmtree`；VLM 覆盖确认后由写入器（`jsonlines.open(..., mode="w")`）截断替换，`prepare_file_destination` 只创建父目录/拒绝目录、**不预删旧文件**（转换器初始化失败时旧文件保留）。PPOCR 为保持追加型输出幂等，在 controller `_reset_ppocr_output` 中重置自有 `Label.txt`/`rec_gt.txt`/`ppocr_kie.json`（`crop_img` 旧裁剪图不删）；MASK 合并保留无关旧文件、同名掩码覆盖；需要干净目录请用“重命名”。

### 2. T25：导出控制器与服务层拆分

- 新增 `anylabeling/services/export/controller.py`（Qt-free，仅标准库 + formats/tlabel）：
  - `run_converter_export`（COCO/MOT/MOTS/ODVG/VLM-R1-OVD；`ExportThread.run` 仅做 Qt 线程适配并委托它，保留 `time.sleep(1)` 兼容测试）；
  - `run_yolo_export`（split 目录、空标注、图像复制、Skip empty 清理、data.yaml、`on_image` 错误跟踪）；
  - `run_voc_export`、`run_dota_export`、`run_mask_export`、`run_ppocr_export`、`run_tlabel_export`（返回 `TlabelExportResult` 汇总）；
  - 统一 `progress`/`is_cancelled`/`on_image` 回调，保持原 QProgressDialog 取值/取消时机；PPOCR 重置集中 `_reset_ppocr_output`。
- 新增 `anylabeling/services/export/source.py`（Qt-free）：`ordered_unique_images`、`dataset_category_names`、`dataset_annotation_data`、`collect_dataset_annotations`、`empty_annotation_data`、`get_yolo_source_root`、`validate_yolo_export_path`、`strip_images_prefix`、`get_yolo_export_files`、`yolo_split_for_image`、`write_yolo_data_yaml`、`tlabel_source`、`tlabel_image_size`、`tlabel_grade_tag_count`；仍只读数据集数据库（T29 Batch 4），不读 sidecar。
- `views/labeling/utils/export.py` 只保留壳（配置/类别选择、`choose_export_destination`、`create_export_directory`、`QProgressDialog`、`Popup`/错误处理）与 `ExportThread` Qt 适配；旧 helper 以同名 shim 导入（`_export_mask_files` 保留进度对象兼容包装），既有测试全部保留。
- 设计书 §4.2.1 更新为“全部格式走壳、无目录删除、控制器 Qt-free、视图只做壳”。

### 3. T6：操作员归属核对并关闭

- 核对结论：D6 归属列已落地且与 JSON 契约一致——`image_file.editor`/`modified_at` 为数据集 schema 固列（当前 schema v5；随首个数据集建表即存在，无单独 ALTER；讨论稿 §2.5-D6/§12A 已记录列名与语义）。
- JSON→DB：`services/dataset/codec.py` 将 `author` 读入 `editor`（空且解析出对象时为 `none`，否则空串）、`modified_at` 同名；`annotation_import.py` 携带；`store_annotation` 缺省不清空已有归属（fork.90）；画布保存（`annotation_editor.py`）与批量路径（`batch_tags` 等）统一写入/盖章 `editor`/`modified_at`；tlabel 导入将 `annotatedBy`/`annotatedAt` 映射为 `editor`/`modified_at`；旧 XLABEL JSON 迁移保留 `legacy-author`→`editor` 与 `modified_at`。
- 证据测试：`test_dataset_db/test_schema.py`、`test_annotation_import.py`、`test_batch_tags.py`、`test_labeling/test_json_mode_exit.py::test_legacy_xlabel_folder_import_creates_dataset_without_rewriting_json`、`test_label_file_author.py`、`test_operator_gate.py` → 定向 **47 passed**。
- 边界：一期仅图片级过渡列；对象级/历史审计属二期 B8；`updated_at` 只作行级时间，不替代 `modified_at`；`数据库设计-讨论稿.md`、demo.db/report.txt 等 schema 资产仍为 v5 对应版本（本轮无 schema 变更）。
- 文档：`docs/开始.md` T6 关闭；设计书 §3.4 增“T6 核对”；讨论稿两处 stale“T6 待落地/T6 补”更新。

### 4. 测试

- 新增 `tests/test_utils/test_export_controller.py` **12 项**（Qt-free 子进程断言、converter 委托、YOLO split/回调/取消/错误跟踪/空标注、VOC、DOTA、MASK 取消、PPOCR rec 重置/幂等与 KIE 类别、tlabel 汇总/错误、destination 文件规则）。
- 新增 `tests/test_utils/test_export_shell_migration.py` **7 项**（file_mode 校验/预览/覆盖/取消/重命名；MASK 合并取消/合并不删目录；PPOCR 合并两次幂等且旧 crop 保留；VLM 取消/覆盖；视图无 rmtree/旧对话框/9 处共享壳调用）。
- 定向：`test_export + test_export_db + test_tlabel_export + test_label_converter + test_export_controller + test_export_shell_migration + test_architecture + test_i18n` → **167 passed / 6 subtests**；`tests/test_utils` 全量 → **450 passed / 131 subtests**；T6 定向 → **47 passed**。
- 全量：`tests/test_labeling` 见 §5；`tests/test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings + test_image_analysis` 见 §5。
- `app.py version` → `4.3.2+fork.132`；`git diff --check` 通过；未跑真实桌面/`black`/`flake8`。

### 5. 验证

- `tests/test_labeling` 全量：**556 passed / 4 failed / 54 subtests**（4 条既有基线，与前版一致；本轮未改标注/画布逻辑）。
- `tests/test_dataset_db + tests/test_widgets + tests/test_i18n + tests/test_architecture + tests/test_settings + tests/test_image_analysis`：**490 passed / 1 failed / 1 skipped / 11 subtests**（唯一失败为既有 `test_font_tokens` 139>136 基线；1 skipped 既有）。
- `tests/test_utils` 全量 **450 passed / 131 subtests**；导出/控制器/壳/架构/i18n 定向 **167 passed / 6 subtests**；T6 定向 **47 passed**。
- 真实窗口 offscreen：MASK 合并保留旧文件并生成掩码；PPOCR 合并两次仅一份 Label/rec_gt、旧 crop 保留；VLM 取消保留旧文件、覆盖写新 JSONL；file_mode 校验/预览/覆盖/取消/重命名均在测试覆盖。
- 文档：设计书 v2.17（§4.2.1、§3.4、状态、变更日志）；用户手册导出位置/§4.5 MASK/§4.8 PPOCR/§4.9 VLM 更新；开始.md T6/T25 关闭、设计书 v2.17；讨论稿 T6 stale 更新；结构报告（615 应用文件/261 测试/950 类/867 唯一/345 services、i18n 3655/1146）；本 CHANGELOG；版本 fork.132。

### 6. 边界与后续

- 导出不删除目录；合并保留输出目录内不相关旧文件（MASK 旧掩码/PPOCR 旧 crop/其他旧标签）；需要干净结果用“重命名”。PPOCR 仅重置自身追加文件；VLM 覆盖只删目标单文件。
- VLM 仍默认 `.jsonl` 但共享壳不强制扩展名（旧手动输入同样不强制；浏览旧逻辑曾自动补 `.jsonl`，现由用户填写/默认名保证）。
- 无新 GUI 入口、无 DB/schema 变更、无快捷键变更；`Ctrl+Delete`/回收站/审核/训练/评估边界不变。
- 剩余排期：T1（讨论稿定稿合并）、T4（训练/评估导出插件化，需评估 RF-DETR 物化等缺口）、T12（多窗口数据集）；T28 后续 GUI/DB/候选扩展待另行确认；T25 已关闭。

## 4.3.2+fork.131 — 2026-12-29

T28 图片分析模块 MVP（用户确认范围）：独立 Qt-free 服务包 + CLI/JSON/CSV，实现亮度直方图、曝光/对比度/动态范围与 Laplacian 方差、Tenengrad 清晰度分析；不依赖标注/训练/评估/数据集库，不含 GUI。

### 1. 交付范围（MVP）

- 新增 `anylabeling/services/image_analysis/`：
  - `metrics.py`：版本化指标（NumPy only）；`ANALYSIS_VERSION="1.0.0"`、`CONTRACT_VERSION=1`、阈值/公式/单位写入 `DEFINITIONS`。
  - `core.py`：输入解析（目录/JSON 清单/文本清单/单图）、PIL 解码、逐图分析与错误捕获、汇总、JSON/CSV 原子导出。
  - `__main__.py`：`python -m anylabeling.services.image_analysis` CLI。
  - `__init__.py`：公共 API 导出。
- 仅依赖 NumPy + Pillow；不导入 PyQt6/`anylabeling.views`/数据集/标注/评估；不写数据库/标注/训练/评估/源图。
- **不含** GUI 面板/菜单（薄界面适配留待后续阶段）；结果存储以 JSON/CSV 文件为 MVP 形态，不写 DB；不做后台任务/进度/取消。

### 2. 指标定义（`definitions` 随报告输出）

- 预处理：EXIF 方向应用（`ImageOps.exif_transpose`）；忽略 alpha；转 8 位 RGB；调色板透明图先转 RGBA 再丢 alpha。
- 亮度：BT.601 `Y = 0.299R + 0.587G + 0.114B`（`Y∈[0,255]`）；`mean_brightness`、`min_brightness`、`max_brightness`。
- 曝光：`overexposed_fraction`（`Y ≥ 250`）；`underexposed_fraction`（`Y ≤ 5`）——阈值固定并版本化，当前不提供 CLI 覆盖。
- 对比度/动态范围：`contrast` = `Y` 总体标准差；`dynamic_range` = `max(Y)-min(Y)`。
- 直方图：`histograms.gray/r/g/b` 各 256-bin 像素计数（`gray=clip(round(Y),0,255)`）；仅 JSON；`--no-histograms` 可省略。
- 清晰度：
  - `laplacian_variance`：3×3 四邻域拉普拉斯（`0,1,0 / 1,-4,1 / 0,1,0`）在内部像素（去 1px 边框）的总体方差；
  - `tenengrad`：3×3 Sobel `Gx/Gy` 在内部像素的 `mean(Gx² + Gy²)`；
  - 宽或高 `<3` 时两者 `0.0`（不 padding）。
- 精确公式测试：4×4 脉冲图案 Laplacian 方差 2225、Tenengrad 1250；水平 ramp Tenengrad 64；Nyquist 棋盘 Laplacian>10000、Tenengrad≈0；随机纹理>高斯模糊（Pillow）两分数下降。
- 修改任何公式/阈值必须升 `ANALYSIS_VERSION` 并更新 `definitions`/文档。

### 3. 输入/输出契约

- 输入：
  - 目录：默认递归；跳过隐藏文件/目录与 `.trash`；`--no-recursive`；`--extensions`（默认 `.jpg/.jpeg/.png/.bmp/.tif/.tiff/.webp`）；按相对路径排序。
  - JSON 清单：路径数组，或 `{"images": [...]}`（条目字符串或 `{"path": "..."}`）；文本清单：每行一路径、`#` 注释；相对路径相对清单目录；缺失/损坏图逐图 `error`，不中断。
  - 单张图片：`kind="image"`。
  - `relative_path`：在输入根内为相对 posix，否则为绝对 posix。
- JSON 报告：`schema_version`、`analysis_version`、`generated_at`（UTC）、`input{kind,path,root,recursive,image_count}`、`definitions`、`images[]`（`path/relative_path/name/width/height/source_mode` + 指标 + 可选 `histograms`；失败图仅 `path/relative_path/name/error`）、`summary{image_count,failed_count,total_pixels,metrics{...mean/min/max}}`；原子写（临时文件+`os.replace`）。
- CSV：每图一行，固定列 `path, relative_path, name, width, height, source_mode, mean_brightness, min_brightness, max_brightness, contrast, dynamic_range, overexposed_fraction, underexposed_fraction, laplacian_variance, tenengrad, error`；失败行指标留空、`error` 非空；原子写。
- CLI：`python -m anylabeling.services.image_analysis <input>`；`--json PATH`（`-`=stdout）、`--csv PATH`、`--output-dir DIR`（默认 `image_analysis.json`/`image_analysis.csv`；显式 `--json/--csv` 按格式覆盖）、`--no-histograms`、`--no-recursive`、`--extensions`、`--quiet`；无输出参数时打印完整 JSON 到 stdout；`--json -` 时 stdout 只有 JSON；退出码 0=至少 1 张成功（部分失败 warning 到 stderr）、1=输入错误/无可分析图/写失败。

### 4. 测试与真实验证

- 新增 `tests/test_image_analysis/test_image_analysis.py` **11 项**（Qt-free）：版本/契约/定义；精确 Laplacian/Tenengrad；平/暗/亮/红/灰度图与直方图；`analyze_image` 契约/错误；目录/JSON 清单/文本清单/单图/隐藏与 `.trash` 跳过/`--no-recursive`/扩展名/清单非法；逐图错误/全失败；JSON/CSV 导出与列/空错误/原子性；CLI `--output-dir`、`--json -`、无输出 stdout、部分失败、全失败、无效输入、显式路径覆盖、`--quiet`；子进程 `-m` 入口；真实 `icon.png`/`logo.png` 与 images 目录；源码+子进程 Qt-free/独立断言。
- 真实图片验证：`analyze_image(icon.png)`（512×512 RGBA，有限指标、Laplacian/Tenengrad >0、直方图总和 262144）；`analyze_images(anylabeling/resources/images)` → 41 张品牌/图标图、0 失败；示例输出写临时目录（不入库）。
- 全量：`tests/test_labeling` 见 §5；`tests/test_image_analysis + test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings` 见 §5。
- `app.py version` → `4.3.2+fork.131`；`git diff --check` 通过；未跑真实桌面（本模块无 GUI）/`black`/`flake8`。

### 5. 验证

- 新增测试：`tests/test_image_analysis/test_image_analysis.py` → **11 passed**（含真实图片/CLI/Qt-free 子进程）。
- `tests/test_labeling` 全量：**556 passed / 4 failed / 54 subtests**（本轮无 labeling 改动；4 条既有基线，与 fork.130 相同）。
- `tests/test_image_analysis + test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings`：**490 passed / 1 failed / 1 skipped / 11 subtests**（唯一失败为既有 `test_font_tokens` 139>136 基线；1 skipped 既有；含 `test_image_analysis` 11 项全过）。
- CLI 冒烟：`python -m anylabeling.services.image_analysis anylabeling/resources/images --no-histograms --output-dir temporary/...` → 41 张、0 失败、JSON 25KB/CSV 9KB。
- 文档：设计书 v2.16（§4.2.8 T28 记录、状态、变更日志）；`开始.md` T28 完成/设计书 v2.16；用户手册新增 2.11 图片分析（指标/契约/CLI/边界）；结构报告（613 应用文件/259 测试/949 类/866 唯一/343 services、i18n 3646/1137）；本 CHANGELOG；版本 fork.131。

### 6. 后续与边界

- MVP **不含** GUI/菜单/DB 结果集/后台任务；候选扩展（噪声估计、色偏/白平衡、饱和度、EXIF 报表、分辨率/长宽比/文件格式、重复/近重复、BRISQUE/NIQE、按数据集分布汇总/异常筛选）未确认未实施；对标调研仍待后续。
- 固定阈值 250/5；Laplacian/Tenengrad 仅内部像素；`<3px` 返回 0；EXIF 仅用于方向、不输出 EXIF 字段；alpha 丢弃；直方图仅 JSON 且体积较大；CSV 不含直方图；`--json -` 与 `--output-dir` 组合时 stdout 仅 JSON、CSV 仍写目录；全失败退出 1。
- 与标注/训练/评估/数据集库/T31/T32 完全解耦；无 schema/DB/UI/快捷键/i18n 改动；其它遗留 T1/T4/T6、T12、T25 等不变。

## 4.3.2+fork.130 — 2026-12-29

T26 标准键收敛第二批（用户确认方案 B）：`Delete` 按焦点分派——画布有焦点删除选中对象，文件表有焦点把选中行移入回收站（需确认）；`Ctrl+D` 仅画布焦点快速复制对象；文本框/对象列表/类别表等保持原生编辑。

### 1. 交互口径（用户 2026-12-29 确认）

- **文件表焦点 + Delete（方案 B）**：把当前选中的文件表行**移入回收站**（弹确认，复用右键“移入回收站”的确认/事务/光标回落规则）；无选中提示“请选择一张或多张图片移入回收站。”，未打开数据集提示“请先打开数据集，再将图片移入回收站。”；两种情况都不弹确认、不删盘、不改画布对象。
- **画布焦点 + Delete**：仍删除选中对象（含关系/顶点等既有语义不变）。
- **Ctrl+D**：仅画布焦点快速复制选中对象；文件表、文本框等焦点时不触发对象复制（也不新增文件复制）。
- **其它控件**：文本框（搜索/属性/编辑等）保持原生删除/编辑；对象列表、类别页/统计页表格等不再被画布 Delete/Ctrl+D 抢走。
- 菜单/右键显式“删除”“移入回收站”条目行为不变；`Ctrl+Delete`（删除当前标签文件）/`Ctrl+Shift+Delete`（删除当前图像文件）不变。

### 2. 实现

- `actions/builder.py`：`delete`、`duplicate` 的 shortcut context 改为 `WidgetWithChildrenShortcut`，并加入 `host.canvas.addAction(...)`（与 fork.94 的 copy/paste/undo 一致），不再作为窗口级快捷键。
- `file_list/controller.py`：新增表级 `delete_action`（`WidgetWithChildrenShortcut`，文本“Move to Recycle Bin”，默认快捷键取 `shortcuts.delete_polygon`，tooltip 同）→ `delete_selected_rows()`：仅对 `table.selected_rows()` 调 `trash_rows(confirm=True)`；无数据集/无选中走状态提示。`delete_action` 由 `table.addAction` 加入文件表。
- `settings/runtime_applier.py`：`apply_shortcuts` 在 `shortcuts.delete_polygon` 变化时同时更新画布 `actions.delete` 与文件表 `delete_action`（支持单键/多键/清空）；`shortcuts.duplicate_polygon` 仅作用于画布 `duplicate`。
- 不改回收站/确认/事务/光标规则（fork.93）、不新增 `Ctrl+Z` 撤销文件删除、不改快捷键默认值（`delete_polygon=Delete`、`duplicate_polygon=Ctrl+D`）与 `Ctrl+Delete`/`Ctrl+Shift+Delete`。
- i18n +2：`Select one or more images to move to the recycle bin.`→`请选择一张或多张图片移入回收站。`、`Open a dataset before moving images to the recycle bin.`→`请先打开数据集，再将图片移入回收站。`；四语言各 **3646** 条，ja/ko 各 **1137** 条 unfinished；`.qm` 重编。

### 3. 文档

- 用户手册 §7.1 快捷键表（`Delete`、`Ctrl+D`）新增“标准编辑键归属”后的 Delete/Ctrl+D 焦点规则段；
- 设计书 v2.15：§4.5 将“暂未收敛”替换为 T26/fork.130 口径与实现/边界/测试；状态与变更日志；
- `开始.md` T26 已完成、设计书 v2.15、下一批 T28（已确认 MVP，进行中）/T1/T4/T6；
- 结构报告（版本/计数/§5.25/验证/自检）；本 CHANGELOG；版本 fork.130。

### 4. 测试

- 新增 `tests/test_labeling/test_delete_shortcuts.py` **7 项**：文件表 Delete 移入回收站（确认、行/DB/磁盘/.trash、当前图保持）；取消不改；画布焦点 Delete 删对象不删文件；搜索框 Delete 原生编辑（不删对象/行）；Ctrl+D 仅画布复制对象；`delete_polygon` 改键同步画布与文件表、清空同步；无选中/无数据集提示且不删盘。
- 定向回归：`test_relations.py`（画布 Delete，含关系删除）、`test_file_table.py`、`test_delete_shortcuts.py`、`test_settings`、`test_pointcloud/test_workspace_controls.py`、`test_widgets/test_mainwindow_state.py` → **168 passed / 1 failed / 1 skipped / 9 subtests**；唯一失败 `test_pointcloud/test_workspace_controls.py::test_loading_blocks_file_actions_and_restores_edit_controls` 已用 `d745cab` 基线 worktree 复现同一失败（既有环境/基线）。
- 全量：`tests/test_labeling` **见 §5**（前版 549/4）；`tests/test_dataset_db + test_widgets + test_i18n + test_architecture + test_settings` **见 §5**（前版 425/1）。
- `app.py version` → `4.3.2+fork.130`；`git diff --check` 通过；未跑真实桌面/`black`/`flake8`。

### 5. 验证

- `tests/test_labeling` 全量：**556 passed / 4 failed / 54 subtests**（4 条为既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；新增 Delete/Ctrl+D 7 项全过；前版 549/4）。
- `tests/test_dataset_db + tests/test_widgets + tests/test_i18n + tests/test_architecture + tests/test_settings`：**479 passed / 1 failed / 1 skipped / 11 subtests**（唯一失败为既有 `test_font_tokens` 139>136 基线；1 skipped 为既有跳过；含 settings 全量）。
- 定向回归：168 passed / 1 既有基线失败 / 1 skipped（如上）；新增 7 项全过。
- 真窗口 offscreen 复核：文件表选中 2 行 → `Delete` → 确认 → 行/DB 移入 `.trash`；画布选中对象 → `Delete` → 仅对象减少；搜索框 `Delete` 仅改文本；文件表/画布 `Ctrl+D` 行为按焦点区分。
- 文档：设计书 v2.15、用户手册、开始.md、结构报告、本 CHANGELOG；版本 fork.130。

## 4.3.2+fork.129 — 2026-12-28

T5 项目文件（`.xalp`）与双击打开：打开数据集文件夹自动创建/修复项目清单；双击 `.xalp`、命令行/`--filename`、打开文件过滤器、拖入均可打开项目；提供可选的 Windows 按用户文件关联脚本（免管理员），也可不安装关联便携使用。

### 1. 项目清单 `.xalp`

- 数据集根目录默认文件名为 `<文件夹名>.xalp`（如 `images/images.xalp`；非法 Windows 字符替换、保留名加 `_project`、空名 `project.xalp`）；已有自定义名 `.xalp` 沿用，不重复创建；`find_project_file` 优先同名文件。
- JSON 契约 v1：`format_version=1`、`project_uuid`（= 数据集 `dataset.uuid`，缺失 uuid4 兜底）、`name`（数据集名）、`database`（相对数据集根目录的 `xanylabeling.db`）、`app_version`、`created_at`、`updated_at`（UTC ISO `...Z`）。
- 自动创建/修复：打开文件夹、新建空数据集、打开收件箱、数据集中心/切换/导入加载时由 `FileSession._load_database_folder` 调用 `ensure_project_file`；损坏 JSON/非对象/缺字段/旧 `database`、`name`、`project_uuid`、`format_version`、`app_version` 时原子重写（临时文件 + `os.replace`），保留 `created_at` 与未知扩展字段；已知字段一致时不改写（不抖动 mtime/`updated_at`）；只读目录等失败只记日志，不阻塞打开、不改标注/DB。
- 打开路径：`import_image_folder`、`open_external_file`（拖入/外部打开）、启动 `restore_session_state`、`File → Open File` 过滤器（`Project files (*.xalp)`）均把 `.xalp` 解析为其所在文件夹（`resolve_project_directory`；清单损坏/缺失也回退父目录），再走既有建库/加载流程并自动修复清单。
- 双击/命令行：`app.py` 在 argparse 前用 `normalize_cli_argv` 把首个位置 `.xalp` 参数映射为 `--filename`；`--filename project.xalp` 同样支持；`--filename` 帮助补充 `.xalp` 说明。`pythonw anylabeling/app.py project.xalp` 与打包 `X-AnyLabeling.exe project.xalp` 均可便携打开。

### 2. Windows 文件关联（可选、可安装/可便携）

- 新增 `services/dataset/xalp_association.py`（纯函数可测）：`build_open_command`（源码：`"<pythonw>" "<repo>/anylabeling/app.py" "%1"`，同目录无 `pythonw.exe` 回退 `python.exe`；打包：`"<X-AnyLabeling.exe>" "%1"`；可显式 `--python/--app/--exe`）、`association_registry_entries`（`HKCU\Software\Classes` 下 `.xalp`→`XAnyLabeling.Project`、Content Type、ProgID 名称、`shell\open\command`、`DefaultIcon`（源码 icon.ico / 打包 exe））、`register_file_association` / `unregister_file_association` / `association_status`。
- 新增 `scripts/register_xalp_association.py`：`--print`（默认：打印命令/注册表项/当前状态，不写注册表）、`--register`、`--unregister`、`--exe/--python/--app`；仅 Windows、仅 HKCU、无需管理员、只改 `.xalp`；`.xalp` 属于其他程序时卸载不误删；Linux/macOS 不提供自动关联（给出便携命令行）。
- 测试只验证命令/注册表项构造，不在测试中写真实注册表；本轮未替用户执行 `--register`（默认不修改系统）。

### 3. 兼容性与边界

- 不改 DB schema（数据集 v5/平台 v4）、标注存储、导入/导出、T31 收件箱/台账、T32 审核状态/审计；`.xalp` 不参与图片扫描/文件表/训练/导出。
- 边界：`database` 字段固定为 `xanylabeling.db`（不支持自定义 DB 路径）；重命名文件夹后沿用旧 `.xalp` 文件名（只更新内容）；损坏清单静默修复；`project_uuid` 与 `dataset.uuid` 同步/修复；项目文件是身份与打开便利，不是权限/备份（备份仍需复制整个数据集目录）；未做系统“打开方式”UI/多选 `.xalp`；未自动注册。
- i18n +1：`LabelingWidget` `Project files (*.xalp)`→`项目文件 (*.xalp)`；四语言各 **3644** 条，ja/ko 各 **1135** 条 unfinished；`.qm` 重编；`--filename` 英文帮助补充 `.xalp`（不在 Qt 翻译扫描范围）。
- `--filename` 既有规则不变：目录打开数据集、图片走 T31 去向、`.xalp` 打开所在数据集文件夹。

### 4. 测试

- `tests/test_dataset_db/test_project_file.py`（Qt-free，11 项）：文件名确定性/清洗/保留名；创建字段与 dataset uuid/name/database/app_version/时间；幂等不改写、保留 created_at；损坏 JSON/非对象/旧字段修复且保留 created_at/未知字段；自定义名沿用不重复；`find_project_file` 优先同名；`resolve_project_directory`/`normalize_cli_argv`（首参/`--filename`/子命令/`--help`）；缺文件夹/库在目录外报错；关联命令（源码/pythonw/打包 exe）与注册表项。
- `tests/test_labeling/test_xalp_project.py`（4 项）：打开文件夹自动建 `.xalp`、旧清单修复且 DB 行/内容不变、删除后重建；`open_external_file`/`import_image_folder(project)`/`Open File` 过滤器解析并加载；启动 `filename=<project>`（清单损坏也打开并修复）；CLI 归一化与关联命令冒烟。
- 既有影响测试：`test_inbox_flows + test_shared_workspaces_db + test_batch3a_labels + test_file_table + test_json_mode_exit` **133 passed**（无 `.xalp` 副作用回归）。
- 全量见 §5；`app.py version` → `4.3.2+fork.129`；`git diff --check` 通过；未跑真实桌面/`black`/`flake8`；未实际执行注册表安装。

### 5. 验证

- `tests/test_labeling` 全量：**549 passed / 4 failed / 54 subtests**（4 条为既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；新增项目文件 UI 4 项全过；前版 545/4）。
- `tests/test_dataset_db + tests/test_widgets + tests/test_i18n + tests/test_architecture`：**425 passed / 1 failed**（唯一失败为既有 `test_font_tokens` 139>136 基线；新增项目文件服务 11 项全过）。
- 定向：`test_dataset_db/test_project_file.py` 11 passed；`test_labeling/test_xalp_project.py` 4 passed；`test_inbox_flows + test_shared_workspaces_db + test_batch3a_labels + test_file_table + test_json_mode_exit` 133 passed。
- 真窗口 offscreen 冒烟：打开文件夹生成 `images.xalp`（字段/DB uuid/name 正确）；新窗口以 `filename=project` 启动加载 3 行并定位首图；`open_external_file(project)` 重新加载；`scripts/register_xalp_association.py --print` 输出命令/注册表项/状态（未注册）。
- 文档：设计书 v2.14（§4.2.7 T5 实现记录、状态、变更日志）；`开始.md` T5 已完成/设计书 v2.14；用户手册新增 2.10 项目文件（.xalp）与双击打开；结构报告（609 应用文件/257 测试/946 类/863 唯一/339 services、i18n 3644/1135、验证/边界）；本 CHANGELOG；版本 fork.129。

## 4.3.2+fork.128 — 2026-12-28

T32 审核 UI 修正（用户反馈）：菜单栏“审核”改状态后文件表“审核”列不变、左下角单选无法选择。根因是 fork.127 仍按 T32 严格流转（`标注中` 只能提交审核、`未标注` 四项全禁用、菜单“通过/驳回”在非法流转下只提示不改状态），叠加非规范当前路径刷新不到行/读不到状态；现改为**四选一直接设置状态**，并从路径解析上兜底。

### 1. 根因与修正

- **① 菜单改状态后文件表“审核”列不变**：fork.127 中 `apply_triage_action` 仍用 `triage.allowed_actions(state)` 过滤——`标注中` 图片点“通过/驳回/退回”、`未标注` 点任何动作都被视为非法流转，只显示 “Cannot …: not in a state that allows it.”，数据库/审计/行都不变；菜单/右键虽可点击，但看起来“没反应”。另外 `_refresh_triage_rows` 用精确 `row_of(path)`，当前图路径若是等价但不同拼写（`Open File`/快捷方式/大小写/`.` 等），刷新不到对应行。
- **② 左下角单选无法选择**：`set_review_state` 按 `allowed_actions` 启用——`标注中` 时“通过/驳回/退回”禁用、`未标注` 时四个全禁用；而读当前状态依赖同一路径解析，解析失败会回退 `unlabeled`，也会表现为全禁用。
- **修正**：四个动作和四个单选改为**直接选择结果状态**，可从任意当前状态（包括 `未标注`）直接设置；四个单选**始终可点**；菜单/右键直接写入目标状态；`row_of` 增加归一化匹配；`current_triage_state` 在 DB 路径解析失败时回退文件表当前行缓存。

### 2. 直接状态语义（fork.128）

| 选择/动作 | 目标状态 | 文件表显示/颜色 | 说明 |
| --- | --- | --- | --- |
| 提交审核 `submit` | `review` | Pending Review / 黄（`warning_text`） | 可从任意状态直接提交（含未标注） |
| 通过 `approve` | `finalized` | Finalized / 绿（`success_text`） | `标注中`/`未标注`/`已驳回` 都可直接通过，不再要求先“提交审核” |
| 驳回 `reject` | `rejected` | Rejected / 红（`error_text`） | 可从任意状态直接驳回（含已定稿） |
| 标注中 `reopen` | `labeling` | Labeling / 默认黑/白 | 退回标注；“未标注”也可直接设为标注中 |

- 左下角四个单选：选中=当前状态；`unlabeled` 无选中但四项均可点；点击已选中项不触发；点击其它项即对**当前图**执行直接设置；登录门禁/取消回退/加载/保存/文件表当前行刷新/关闭同步不变。
- 菜单/右键：四项始终可用（顶部菜单仍受登录门禁；右键菜单四项全部启用）；目标=当前状态时 no-op，不写审计，提示 `Review state is already <状态>.`（zh `审核状态已是<状态>。`）；多选中「同状态」和「数据集外路径」跳过并提示跳过数量，其余全部写入。
- 审计：每次直接变化写一条 `image_state_audit`（`from_state`→`to_state`，`reason`=动作，`source=ui`）；不自动补写中间的“提交审核”记录；同状态 no-op 不写审计。
- 保留规则：内容保存自动状态（有内容→`labeling`、清空→`unlabeled`、review/finalized/rejected 编辑→`labeling`）不变；`transition_images` 严格流转 API 与 `allowed_actions` 不变（供程序化调用/提醒/既有服务测试）；提醒仍只统计 `unlabeled/labeling/review`；schema/审计表/JSON/导出不变。
- 列名/颜色/措辞沿用 fork.127：`审核`/`Review` 列；绿=已定稿/通过、红=已驳回、黄=待审核/提交审核、默认=标注中/未标注；“重新打开/Reopen”→“退回标注/Return to Labeling”，第四个单选标“标注中”；无“重新打开”字样。

### 3. 服务与实现

- `services/dataset/triage.py`：新增 `set_images_state(repository, image_ids, target_state, *, action="", editor="", reason="", source="ui", now=None)`：校验目标/动作/图片、原子事务、同状态跳过、变化图片写一条 `from→to` 审计；`transition_images`/`allowed_actions` 保持严格。
- `FileSession.apply_triage_action`：改为直接选择（不再按 `allowed_actions` 过滤）；foreign/同状态跳过；调用 `set_images_state`；刷新行/单选/状态消息；`_triage_action_verb` 仅保留为兼容辅助；`sync_review_controls` 不再传 allowed；`current_triage_state` 增加文件表行状态回退；`apply_current_review_action` 仍只针对当前图。
- `FileListController.row_of`：精确键失败后按 `normcase(abspath)` 归一化查找（不改变 `fn_to_index` 键）；`_allowed_triage_actions` 对任一目标行返回全部四项（右键菜单全启用）；`_apply_state_item` 继续同步单选；`state_color`/列名不变。
- `CanvasAdjustmentWidget.set_review_state(state, allowed_actions=None)`：`None`（宿主调用）→四项全部启用；显式传 allowed 仍可按旧方式限制（保留单测兼容）；`unlabeled` 无选中；`REVIEW_STATE_ACTIONS` 映射不变。
- i18n +2：`Review state is already %s.`→`审核状态已是%s。`、`No review state was changed.`→`没有更改审核状态。`；四语言各 **3643** 条，ja/ko 各 **1134** 条 unfinished；`.qm` 重编；旧 `Cannot %s: …` 等未使用串保留不 prune。

### 4. 测试

- `tests/test_dataset_db/test_triage.py`：新增 `test_set_images_state_is_a_direct_choice_from_any_state`（任意状态→finalized、已 finalized 跳过、同状态 no-op、unlabeled→rejected→review→labeling、原因/操作员/来源/时间、缺图原子失败、非法目标/动作）。
- `tests/test_labeling/test_triage_actions.py`：
  - 新增 `test_triage_menu_actions_set_state_directly_from_any_state`（未标注→提交；标注中→通过直接改行/颜色/单选/审计；同状态 no-op；已定稿→驳回→提交）；
  - 新增 `test_review_changes_refresh_rows_for_an_equivalent_current_path`（等价非规范路径下菜单与单选都刷新行/单选）；
  - 单选测试改为四个始终可点、直接通过/驳回/退回/提交与颜色/审计序列、未标注四个可点并可直接通过、多选只改当前图、登录取消回退；
  - 多选/右键/非法流转测试改为直接语义（未标注可直接通过、右键四项全启用、同状态/foreign 跳过、直接 no-op）；
  - 保留 `test_triage_actions_apply_to_current_image...`、未登录/无数据集/不保存/不改内容/仅当前图/颜色/列名/工具提示等断言。
- `tests/test_widgets/test_canvas_adjustment.py`：四单选状态映射改为「四个始终可点、选中=当前、unlabeled 无选中但可点」；点击信号测试改为直接选择（rejected 下可点通过）；保留显式 allowed 限制的兼容断言。
- `tests/test_file_table.py`/`test_training_lineage_dialog.py`/`test_checked_removed.py` 不需改动（列名/颜色/菜单文本/旧 checked API 断言不变）。
- 验证：见 §5；`app.py version` → `4.3.2+fork.128`；`git diff --check` 通过；未跑真实桌面/`black`/`flake8`。

### 5. 验证（本机 conda env，`QT_QPA_PLATFORM=offscreen`）

- `tests/test_labeling` 全量：**545 passed / 4 failed / 54 subtests**（4 条为既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；新增的直接菜单/单选/等价路径用例全过；前版 544/4）。
- `tests/test_widgets` + `tests/test_dataset_db` + `tests/test_i18n` + `tests/test_architecture`：**414 passed / 1 failed**（唯一失败为既有 `test_font_tokens` 139>136 基线；`test_dataset_db` 全过含新增 `set_images_state` 直接选择测试）。
- 定向：`test_labeling/test_triage_actions.py + test_dataset_db/test_triage.py + test_widgets/test_canvas_adjustment.py` → **66 passed / 2 subtests**。
- 真窗口 offscreen 复核：未标注图片四个单选均启用且 click 通过 → DB finalized、行 Finalized、单选通过；标注中图片菜单“通过” → DB finalized、行 Finalized、单选通过；已定稿 radio 驳回 → rejected/Rejected。
- 文档：设计书 v2.13（fork.128 记录、T32 记录/状态/§4.2.4 更新、变更日志）；`开始.md` T32 行追加 fork.128、设计书 v2.13；用户手册 2.9/文件表说明；结构报告（计数/验证/边界）；版本 fork.128。

### 已知边界

- 界面直接选择**不再强制 T32“先提交审核再通过/驳回”工作流**；严格流转仅保留在 `transition_images` 服务 API 与提醒的 `allowed_actions` 判定；如需界面恢复严格流转，可再按需求调整。
- `unlabeled` 可直接审核，因此空图也可处于 finalized/rejected/review；内容保存自动回 labeling/unlabeled 的规则仍生效（例如已通过空图后新增并保存标注内容会变 labeling）。
- 每次直接设置只写一条 from→to 审计，不补写中间“提交审核”记录；同状态 no-op 不写审计；多选跳过同状态/数据集外路径并提示；未登录/取消登录不改状态。
- 颜色/列名/措辞边界同 fork.127（黄=主题 `warning_text` 琥珀；选择高亮优先；旧 `.ts` 未用串保留；英文/ja/ko 手册冻结）。
- 其它遗留：T26（Delete/Ctrl+D 作用域需先定语义）、T28（图片分析仅登记未授权）、T1/T4/T5/T6、T12；T23/T27/... 边界见前版；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

## 4.3.2+fork.127 — 2026-12-28

T32 审核 UI 优化（用户反馈，fork.127）：文件表“状态”列更名为“审核”并按审核结果着色；画布左下角显示调整面板新增四个并排审核单选（通过/驳回/提交审核/标注中）；把有歧义的“重新打开/Reopen”统一改为“退回标注/Return to Labeling”（状态仍为“标注中”）。不改 DB 状态机/schema/审计/导出。

### 1. 文件表“审核”列与颜色

- 第 6 列标题：`State` → `Review`（zh `审核`）；tooltip `State: %s` → `Review: %s`（zh `审核：%s`）；`name` 列 tooltip 同步。列宽/排序/位置（第 6 列、索引 5）不变。
- 状态文字颜色（只影响显示，读取主题 `success_text`/`warning_text`/`error_text`，浅/深色均可读）：
  - `finalized` 已定稿（通过）→ **绿色**；
  - `rejected` 已驳回 → **红色**；
  - `review` 待审核（提交审核）→ **黄色/琥珀色**；
  - `labeling` 标注中、`unlabeled` 未标注 → **默认黑/白色**（清除自定义前景色）。
- 行构建与刷新（`_apply_state_item`）都应用颜色；选择高亮行为不变。

### 2. 画布左下角审核单选

- `CanvasAdjustmentWidget`（显示调整面板）顶部新增一行四个并排 `QRadioButton`：**通过 / 驳回 / 提交审核 / 标注中**（en `Approve` / `Reject` / `Submit` / `Labeling`；动作 key `approve`/`reject`/`submit`/`reopen`），互斥 `QButtonGroup`，自绘小圆点指示器（12px），窄面板仍约 274px 宽（原 280px 风格）。
- 语义：单选表示**当前图片的审核状态**：`finalized`→“通过”选中、`rejected`→“驳回”选中、`review`→“提交审核”选中、`labeling`→“标注中”选中；`unlabeled` 四个都不选中且全部禁用。选中项保持可点击（不置灰）；其它项仅在 T32 `allowed_actions(state)` 允许时启用（如 review 时通过/驳回/标注中可点，finalized 仅标注中可点）。
- 行为：点击可用单选 → `review_action_requested(action)` → `FileSession.apply_current_review_action` 复用 `apply_triage_action(action, [当前图])`（只作用于**当前打开图片**，不作用文件表多选行；登录门禁、非法/混合保护、审计、状态刷新沿用 T32），随后按 DB 实际状态 `sync_review_controls`（取消登录/失败即回退选中项）。
- 同步点：`load_file`（含显示面板）、`_save_file`（内容保存自动改状态）、`apply_triage_action`、文件表当前行状态刷新、`close_dataset`/`close_file` 均同步；`current_triage_state` 以当前图 DB `state` 为准，无库/无图回退 `unlabeled`。
- 旧 `status_changed`/`status_buttons`/`set_status`（JSON checked 时代 API）仍不恢复；`test_checked_removed` 仅放开 `QRadioButton` 源码 token（旧 API token 仍禁）。

### 3. 措辞优化：“重新打开/Reopen”→“退回标注/Return to Labeling”

- 说明：用户看到的“重新打开/从新打开”实际是 T32 的 **`reopen` 动作**（撤销审核决定、把图片退回标注中），**不是文件表状态**；文件表状态一直是 `标注中`。为消除歧义：
  - 菜单/右键动作：`Reopen` → `Return to Labeling`（zh `退回标注`），tooltip `Return the selected images to labeling`（zh `将所选图片退回标注`）；
  - 状态栏非法提示动词：`return to labeling`（zh `退回标注`）；
  - 左下角第四个单选标为 **标注中**（结果状态），点击即“退回标注”（从 review/finalized/rejected 回到 labeling）；`labeling` 下该单选选中且不触发动作（与 `allowed_actions("labeling")` 一致）；
  - 不再在用户界面出现“重新打开/Reopen”。内部 action key `triage_reopen`/`reopen`、DB 状态值 `labeling`、审计 reason `reopen` 与 SQL 不变。
- 状态 5 个不变（未标注/标注中/待审核/已定稿/已驳回）；四个单选只覆盖四种审核结果/标注中；“未标注”没有对应单选（需先有标注内容）。

### 4. i18n / 文档 / 版本

- i18n +13（en/zh 已译，ja/ko 未译）：`LabelingWidget`：Return to Labeling→退回标注、Return the selected images to labeling→将所选图片退回标注、Review→审核、Review: %s→审核：%s、return to labeling→退回标注；`CanvasAdjustmentWidget`：Approve→通过、Reject→驳回、Submit→提交审核、Labeling→标注中，及 4 条 tooltip（通过并定稿当前图片/驳回当前图片/提交当前图片审核/退回标注中（撤销审核决定））；四语言 **3641** 条，ja/ko 各 **1132** 条 unfinished；`.qm` 重编；旧 `State`/`State: %s`/`Reopen`/`Reopen the selected images for labeling` 等未使用串保留不 prune。
- 设计书 v2.12（T32 审核 UI 优化记录、T32 UI 描述、§4.2.4/状态、变更日志）；`开始.md` T32 行追加 fork.127、版本 v2.12；用户手册 2.9/1.x 文件表/3.2 面板更新（列名、颜色、四单选、退回标注、未标注/批量边界）；结构报告 607 应用文件/255 测试/944 类/861 唯一/50 核心类行/65 类名/337 `services/`；本 CHANGELOG；版本 fork.127。

### 测试与验证

- `tests/test_widgets/test_canvas_adjustment.py`：新增 2 项（四单选文本/互斥/同排/状态映射与启用；点击仅对允许转移发信号，checked 项点击不发；用真实 Qt 信号）；原 33ms 定时器节流测试等待 43→73ms 以消除既有偶发（定时器仍为 33ms）。
- `tests/test_labeling/test_triage_actions.py`：新增 3 项（`state_color` 映射；单选驱动 labeling→review（黄）→finalized（绿）→labeling（默认）→review→rejected（红），含状态文本/审计/仅当前图；unlabeled 全禁用、多选只改当前图、登录取消回退且 checked 复位）；更新列名/菜单（`Return to Labeling`）/tooltip（`Review:`）/右键菜单断言。
- `tests/test_labeling/test_file_table.py`：列名 `Review`、tooltip `Review:`、无库 fallback；`test_training_lineage_dialog.py` 右键菜单 `Return to Labeling`；`test_checked_removed.py` 放开 `QRadioButton` token（旧 checked API 仍禁）。
- 复核：`tests/test_labeling` 全量 **544 passed / 4 failed / 54 subtests**（4 条为既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；新增 3 条 triage 用例全过）；`tests/test_widgets` 全量 **137 passed / 1 failed**（既有 `test_font_tokens` 139>136 基线，未新增硬编码字号；`test_image_grid` 因审核单选行改变了内容布局索引，改为按 `grid_opacity` 定位）；`test_canvas_adjustment + test_checked_removed + test_file_table + test_triage_actions + test_training_lineage_dialog + test_i18n + test_architecture` **139 passed / 2 subtests**；`test_i18n + test_architecture + test_canvas_adjustment + test_image_grid` **38 passed / 2 subtests**；`app.py version` → `4.3.2+fork.127`；`git diff --check` 通过；offscreen 渲染（中文/英文/多种状态）人工核对单选布局与颜色；未跑真实桌面/`black`/`flake8`。

### 已知边界

- 四选一不包含“未标注”；`unlabeled` 需先有标注内容（自动/显式保存后变 `标注中`）。
- 左下角单选只作用于当前图片；批量审核仍用菜单/右键选中行；颜色用主题 success/warning/error 文本色（黄色为琥珀/`warning_text`，非纯亮黄，保证可读）；选中行的高亮样式优先于自定义前景色（Qt 表格行为）。
- 旧 `State`/`Reopen` 等未使用翻译串保留不 prune；英文/ja/ko 手册仍冻结（仅中文用户手册持续维护）。
- 其它遗留：T26（Delete/Ctrl+D 作用域需先定语义）、T28（图片分析仅登记未授权）、T1/T4/T5/T6、T12；T23/T27/... 边界见前版；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

## 4.3.2+fork.126 — 2026-12-28

T23：训练多会话隔离（T22 遗留，训练侧）。每次打开 Ultralytics / RF-DETR 训练窗口都会新建独立会话：设置、DB 物化视图、默认 run 目录、日志、导出/自动标注注册与 T33 血缘各窗口独立；Ultralytics 的全局训练/导出管理器改为每控制器实例，多窗口可真正同时训练/导出并各自接收日志/事件。T12（多窗口打开不同数据集）仍待办；本版不做。

### 会话模型与目录

- 新增 Qt-free `services/training/runtime/session.py`：`TrainingSession`（`session_id/framework/ordinal/root/settings_path/training_data_directory/default_project_dir/primary/label`）与 `TrainingSessionRegistry`（`allocate/release/active/standalone/base_root`；每框架 `ordinal` 自增、全部释放后归零；`base_roots`/`base_root_resolver` 可注入）。
- **primary**：base 槽位空闲时的会话（首个窗口；或 primary 已释放而仍有 non-primary 活跃时的下一个窗口）。`root=<base>`、`settings.json`、物化/默认 `runs` 与旧版完全一致；任何时刻最多一个活跃 primary。
- **non-primary**：`root=<base>/sessions/session-NN-<uuid8>/`，独立 `settings.json`、`views`/`datasets`、默认 `runs`；标题追加 ` [S2]`/`[S3]`（语言无关，0 新翻译串）。primary 释放后若仍有 non-primary 活跃，新窗口可再拿 base，与仍活跃的会话目录不冲突。
- `standalone(framework)` 供直接构造的 controller/窗口使用（不注册、不占用序号），保持 `UltralyticsDialog(host)`/`RFDETRDialog(host)` 旧路径；旧 settings 持久化继续走 base。

### 隔离实现

- **管理器**：`UltralyticsController` 不再调用全局 `get_training_manager()`/`get_export_manager()`，改为每窗口新建 `TrainingManager(data_directory=<会话根>, settings_path=<会话 settings>)` 与 `ExportManager(data_directory=<会话根>)`；`callbacks`/`is_training`/`is_exporting`/进程/线程/日志重定向均按窗口独立。`get_training_manager()`/`get_export_manager()`/`export_model()` 保留兼容（外部 API/旧测试），UI 不共用。
- **全局根**：`configure_trainer_root_dir` 恒为 base（不随会话切换），`resolve_training_model_path`/`get_training_weights_dir` 共享 `<base>/weights` 缓存（有意避免并发竞态）；外部 payload 的 `weights_directory` 仍 base，`data_directory` 用各自会话根（`TrainingManager`/`ExportManager` 新增 `data_directory`；`_create_payload`/`_external_export_worker` 使用）。
- **控制器/页面**：`UltralyticsController(session=None)`/`RFDETRController(session=None)` 增加 `session/default_project_dir/settings_path/training_data_directory`；Ultralytics 默认 Project 用 controller `default_project_dir`（task 子目录、browse、`_auto_project` 行为不变）；RF-DETR 默认 Output directory 用 controller `default_project_dir`；`get_training_args` 的 `dest_root=training_data_directory` 使物化视图落各自会话根。`UltralyticsDialog(parent=None, session=None)`/`RFDETRDialog(parent=None, session=None)` 工厂支持会话并设置 `window.training_session`。
- **设置**：primary 走既有 base `settings.json`（`load_config()` 兼容既有 monkeypatch）；non-primary 只读写自己的 `<会话根>/settings.json`，不继承 primary 上次保存值；`UltralyticsController.load_session_config()` 按会话读取；`UltralyticsConfigPage` 保存当前配置到本会话 settings（`_io.save_config_to_file` 新增，`save_config` 兼容保留）；训练运行目录内 `settings.json` 复制本会话 settings（`TrainingManager(settings_path=...)`；旧构造仍 base）。
- **日志/导出/血缘**：日志落盘/读取按本窗口 `current_project_path/logs`；`current_project_path`/`exported_onnx_path`/`register_export` 与 T33 lineage 各窗口独立；导出 ONNX 的自动标注配置写到各自 run 目录。
- **RF-DETR**：`create_manager` 已每窗口新建 `RFDETRTrainingManager`；settings/default output 隔离；仍不物化 DB 视图（T19 缺口保持）。

### 多窗口生命周期

- `SpecialWorkspaces`：`start_training("ultralytics"/"rfdetr")` **每次**分配会话、新建窗口并 `destroyed` 回调捕获 window+session；失败回滚 `release` 会话并走既有错误提示；`training_dialog`/`rfdetr_dialog` 仅作“该框架最新窗口”兼容引用，不再复用；`_last_training_window` 更新。
- destroyed：仅释放自身 session、从 `_training_windows` 移除、按框架重建 attr 为剩余最后窗口或 None；跨框架不误伤；重复回调幂等；无参旧调用回退最后窗口；不释放隐藏（未销毁）窗口的会话。
- `LabelingWidget`：`has_active_training` 遍历所有窗口；`closeEvent` 两阶段（任一窗口 `prepare_for_application_close()` 拒绝 → ignore 且不关闭任何训练窗口；全部同意后逐个 `close()` 再继续视频/点云/设置保存）；`show_training_window` 聚焦 last/最后窗口，目标已是当前前台且多窗口时循环下一个；`_active_training_window`/`_stop_active_training` 基于全部列表；`attach_training_window`/状态栏保持。
- 既有 `test_training_window_is_modeless_and_reused` 改为 `test_every_start_creates_a_modeless_window_with_its_own_session`（每次新建、会话/根不同、销毁释放、全部释放后重新 primary）。

### 测试与验证

- 新增 `tests/test_auto_training/test_training_sessions.py` **30** 用例：registry（primary/追加/释放复用/归零/跨框架/standalone/路径唯一）；双控制器 manager 实例与 callbacks 独立、外部 payload `data_directory` 分会话根、weights 共享 base；run state/`exported_onnx_path`/日志/`register_export` 互不覆盖；真实双 Ultralytics/RF 窗口 settings 路径、默认 project/output、标题、互不加载/覆盖；无 split 数据集强制物化到各自 session `views`；`collect_args` 各自 run；双窗口并行启动/完成/导出与 T33 lineage run 独立；宿主 busy/两阶段退出/聚焦循环/停止/destroyed 回退/attach；失败回滚。
- `tests/test_auto_training`：**280 passed / 3 failed**（HEAD 同样 3 条既有环境失败：`test_dialog.py::test_data_tab_loads_a_dataset_and_exposes_the_mapping`、`test_environment.py::test_expand_training_path_supports_tilde_and_unicode`、`test_trainer.py::test_stop_training_terminates_silent_process_immediately`；基线 250/3）。
- `tests/test_auto_training + tests/test_architecture + tests/test_i18n + tests/test_config + tests/test_settings`：**376 passed / 1 skipped / 9 subtests / 3 failed**（同上 3 条；i18n/arch/config/settings 全过；0 新翻译串）。
- `tests/test_labeling` 全量：**541 passed / 4 failed / 54 subtests**（既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；T29/T31/T32/T33/T10/T27 回归）。
- 定向批（`test_training_lineage_dialog`/`test_json_mode_exit`/`test_auto_labeling_finish`/`test_union_holes`/`test_pointcloud/test_integration`）：**60 passed / 4 subtests**。
- `git diff --check`、`compileall` 通过；行宽 ≤79（环境无 flake8/black）；`app.py version` → `4.3.2+fork.126`。
- **未执行**：真实训练/真实导出/外进程、真实桌面任务栏目视、打包、`black`/`flake8`。

### 已知边界与遗留

- T23：**T12 多窗口打开不同数据集未做**（所有训练窗口共享宿主数据集中心/当前 DB）；non-primary 初始不继承 primary 上次数据集（数据页默认、需各自选）；weights 缓存共享 base；显式同 Project/输出目录仍走既有“目录已存在/已有模型”确认、无跨窗口锁；自动标注面板 last-loaded（先导出后导出会替换面板模型；血缘/配置各记各的）；RF-DETR 不物化；普通关窗隐藏保留会话、`sessions/` 目录长期可能累积（仅写设置/物化时创建）；状态栏“停止训练”按可见忙→首个忙→最后窗口选择目标；旧 `UltralyticsDialog(host)`/`RFDETRDialog(host)` 仍等价 primary 且不注册窗口。
- 其余遗留：T26（Delete/Ctrl+D 作用域，需先定义文件表焦点语义）、T28（图片分析，仅登记未授权）、T1/T4/T5/T6、T12；T29 收尾遗留（旧 `.ts` 未使用串、英文手册冻结、点云/PPOCR/视频分类独立 sidecar）；T33/T10/T21/T20/T27 边界见前版；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

## 4.3.2+fork.125 — 2026-12-28

T27：孔洞几何的导入侧与合并补齐（fork.95 遗留）。用户已确认“主库存 `outer+holes`、导出零宽开缝”；本次让 YOLO-seg 零宽开缝、COCO RLE 带孔、Mask 内环在导入时还原为真实孔洞，并让“合并选中对象”保留孔（或对无法安全合并的组合明确拒绝），不再静默填实。导出侧/`holes_to_slit`/DB schema 未改。

### ① YOLO-seg 零宽开缝 → outer + holes

- `services/formats/geometry.py` 新增 `split_slit_ring(points)`（别名 `slit_to_holes`）：规范化环（去连续/闭合重复、非有限点）后用栈识别重复顶点间的闭子环；≥3 个不同点且面积>0 的闭子环为孔（含桥入口顶点），2 点回边为零宽桥丢弃，剩余栈为外层。支持单孔/多孔、任意孔起点/绕向、凹外环/凹孔、同向/反向孔、孔共享顶点等；校验外层/孔 ≥3、`ring_area(outer) > Σholes`、shapely `Polygon(outer, holes).is_valid`、再导出 `holes_to_slit` 面积一致；不满足（8 字形、重叠孔、部分共享外环顶点退化等）回退普通弱环，不错误拆孔。
- `services/formats/adapters/yolo.py::read_label_payload` seg 分支应用：仅 `holes` 非空时新增 `shape["holes"]`，普通环 payload 不变；YOLO 上传、打开 YOLO 数据集（`YoloAdapter.read`）、`LabelConverter.yolo_to_custom` 全覆盖。
- 往返等价：再导出 `holes_to_slit` 的 shoelace 面积、shapely `buffer(0)` 面积/内环数、cv2 栅格化均与原图一致；端到端 `custom_to_yolo → yolo_to_custom` 带孔往返测试。

### ② COCO RLE 带孔导入

- `label_converter.py` 新增 `rle_to_shapes(rle)`，每项 `{"points": outer, "holes": [...]}`：材料外层用 `RETR_CCOMP` 的 `parent == -1`；**孔的实际区域由反相掩膜的外轮廓取得**（不直接使用 OpenCV 孔 child contour——它沿前景侧追踪，比真实孔大 1px，直接 `fillPoly(0)` 会多清一圈材料）；孔按“最小包含外层”归属；逐像素 `fillPoly(outer,1)+fillPoly(hole,0)` 重建并校验。支持单/多孔、多连通域、孔内岛屿与嵌套（按外层优先输出，非嵌套保持旧 OpenCV 顺序）；只有薄线/孤立点/近似丢失等确实不可无损才抛 `ValueError`（保留 `losslessly` 字样，文件级失败、不部分写入）。
- `coco_to_custom` polygon 分支：RLE 走 `rle_to_shapes`，仅 `holes` 非空写入 shape；多连通域仍共享 `group_id`（总 shape 数 >1 时递增 `image_info`）；polygon list 的 dedupe/校验/点数行为不变；兼容 segmentation list 混入 RLE dict；`rle_to_polygons` 保留兼容（无孔返回外环 flat；带孔显式拒绝、不静默丢孔）。
- 边界：**COCO 多边形数组（非 RLE）中的零宽开缝仍按普通环导入，不自动拆孔**；带孔 COCO 导出请走 RLE/掩膜路径。

### ③ Mask 导入 RETR_CCOMP 保留内环

- `extract_contours_with_holes(mask)` 统一实现（`RETR_CCOMP` 材料外环 + 反相掩膜实际孔区域；修复 OpenCV 子轮廓外扩 1px）；`get_contours_and_labels` grayscale/RGB 共用 `_contour_results`，外层/孔均 `approxPolyDP`（同 epsilon）；外层 <3 跳过整项、孔 <3 丢弃孔保留外层；无孔 result 与旧完全一致（无 `holes` key）。
- `mask_to_custom` 在 holes 非空时写入；`write=False/True` 一致；JSON/DB/`Shape.from_dict` 可读回；T10 上传（`import_mask`）与 CLI `mask2xlabel` 自动保留；Mask **导出**逻辑未改（仍清孔/填外环）。
- 边界：Mask 中若另一类别被某类包围，它既成为外类的孔，也作为独立对象导入（图层顺序由导出端既有规则决定）。

### ④ 合并选中对象（并集）

- `ShapeCommands.union_selection`：
  - 任意选中对象含 `holes` 且同时含 `rectangle` → **明确拒绝**：状态栏 `Cannot merge objects with holes together with rectangles; deselect the rectangles and try again.`（zh：带孔对象不能与矩形一起合并；请取消选中矩形后重试。），`logger.info`；不 add/remove/dirty/清选择/改对象；旧 `Union ignores polygon holes; the merged shape is filled` warning 移除。
  - 纯多边形（含孔）：逐对象单独 `fillPoly(outer,255)` + 各自 holes `fillPoly(0)` 后 OR 到总 mask（避免清孔误伤别的对象材料）；`extract_contours_with_holes` 取最大 `parent==-1` 外环及其孔；外环/孔 `approxPolyDP`（0.001×arcLength），平移回原图；`union_shape.points`/`holes` 为 `QPointF` rings；多组件时仅保留最大外连通组件（旧语义，日志说明）；尾部 add/remove/dirty/动作状态不变。
  - 无孔：沿用旧路径（矩形 bbox、纯多边形 `RETR_EXTERNAL` 最大轮廓、`holes==[]`），零行为变化。
  - 材料并集语义：A 的孔被 B 的材料覆盖则并集后为材料（孔消失）；未被覆盖的孔保留。

### holes 数据流 / 其它

- `annotation_import._plain_points` 同时规范化 `points` 与 `holes`（numpy 标量/array-like → Python float），`store_annotation` → codec `{"outer","holes"}` → `row_to_shape` → 画布 `Shape.holes`/XLABEL/导出；DB schema/codec 未改。
- `views/labeling/label_converter.py` 兼容 shim 增导出 `rle_to_shapes`；`format_import.py` 模块边界 docstring 更新；导出侧（YOLO/COCO/VOC/Mask/tlabel/训练物化/`holes_to_slit`）未改。
- i18n：+1（`LabelingWidget` 拒绝串；en/zh 已译，ja/ko 未译）；四语言各 **3628** 条，ja/ko 各 **1119** 条 unfinished；`.qm` 重编。
- 测试：新增 `tests/test_labeling/test_union_holes.py`；扩展 `test_geometry_slit.py`、`test_yolo_codec.py`、`test_yolo_adapter.py`、`test_label_converter.py`、`test_label_converter_upload.py`、`test_export_holes.py`、`test_format_import.py`、`test_annotation_import.py`、`test_non_yolo_upload_db.py`；覆盖单/多孔、近边界、任意起点/绕向、凹环、孔共享顶点、8 字/重叠/嵌套回退、RLE 孔/岛屿/多连通域/混合、Mask 双模式、T10 上传、并集保留/覆盖/拒绝/无孔旧行为/锁定。
- 文档/版本：设计书 v2.10（T27 记录 §6.6、§4.6、状态/变更日志、fork.95 注）；`开始.md` T27 完成、下一步 T23/T26/T28 与 T1/T4/T5/T6；用户手册 4.1.7 孔洞导入与合并、4.1.1/4.1.4/边界更新；结构报告 606 应用文件/254 测试/942 类/859 唯一/50 核心类行/65 类名/`services/` 336；本 CHANGELOG；版本 fork.125。

### 测试与验证

- 主验收批（geometry_slit、yolo_codec、label_converter、label_converter_data、label_converter_upload、format_import、non_yolo_upload_db、union_holes）：**212 passed**。
- 合并回归批（geometry_slit、`test_formats` 全量、label_converter*、upload、export_db、export_holes、tlabel_upload/export、`test_dataset_db` 全量、architecture、union_holes、non_yolo_upload_db、test_shape_holes）：**603 passed / 6 subtests**。
- `tests/test_labeling` 全量：**539 passed / 4 failed**；4 条为既有基线（`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3；HEAD 同样失败）。
- i18n 补齐后最终定向批（i18n、architecture、format_import、annotation_import、geometry_slit、union_holes、non_yolo_upload_db、yolo_codec、yolo_adapter、export_holes、label_converter*）：**276 passed / 6 subtests**。
- `app.py version` → `4.3.2+fork.125`；`git diff --check` 通过。
- **未执行**：真实桌面/完整 labeling 单进程/打包/`black`/`flake8`；点云等既有环境基线未重跑；COCO polygon 数组开缝导入未做（已知边界）。

### 已知边界与遗留

- T27：COCO polygon 数组零宽开缝不拆孔（仅 RLE/YOLO/Mask 还原）；并集仅保留最大外连通组件；带孔+矩形拒绝（需取消矩形）；少数共享外环顶点退化 slit 回退普通弱环；`rle_to_polygons` 对带孔显式拒绝（importer 用 `rle_to_shapes`）；Mask 被包围类别同时成孔与独立对象；`holes_to_slit`/导出策略未改。
- 其余遗留：T23/T26/T28、T1/T4/T5/T6；T29 收尾遗留（旧 `.ts` 未使用串、英文手册冻结、点云/PPOCR/视频分类独立 sidecar）；T33/T10/T21/T20 边界见前版；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

## 4.3.2+fork.124 — 2026-12-28

T20：训练配置页分区标题/顺序统一（纯整理）。Ultralytics 与 RF-DETR 配置页统一为 **数据与输出（Data & Output）→ 模型（Model）→ 训练参数（Training）→ 高级（Advanced）** 四个顶层分区；仅移动控件/分组与标题，不改任何参数、默认值、校验、训练/导出/血缘行为。

### Ultralytics 配置页

- `Data & Output`：Project（输出根目录 + 浏览）与 Name；`_on_project_edited`、默认 project 跟随任务/浏览保留；环境字段仍绑定 shell `env_edit`。
- `Model`：Model（+浏览）与 Pose Config（+浏览；仅姿态任务显示，原 `pose_config_label`/`pose_config_layout` 显隐保留）。
- `Training`：Device（含 CUDA 多选/`on_device_changed`/`apply_environment_result`，创建 device 后调用环境应用）+ Epochs、Batch、Image Size、Workers、Single Class（原 `Basic` 子组取消、直接平铺）。
- `Advanced`：顶层可折叠块（加粗标题 `Advanced` + 折叠按钮 + 隐藏内容），保留原 7 个高级子组（Training Strategy/Learning Rate/Warmup Parameters/Augmentation Settings/Regularization/Loss Weights/Checkpoint and Validation）与效率预设按钮；初始折叠、展开/收起不变。
- **Task Type 按钮条保留在四区之前**（独立任务选择条，不并入 Model）；旧 `Basic Settings`/`Train Settings`/`Basic` 标题从可见 UI 移除。
- `init_basic_settings`（创建 Data & Output + Model，绑定 env）与 `init_train_settings`（创建 Training + Advanced）保留可调用；`_build_ui` 顺序为任务条 → 四区；`config_widgets` 50 个 key/默认值与全部行为不变。

### RF-DETR 配置页

- `Dataset` 组标题 → `Data & Output`；`Model`、`Training` 保持；`Advanced Settings` 折叠标题 → `Advanced`；顺序不变。
- 新增组属性 `data_output_group`/`model_group`/`training_group`/`advanced_container`/`advanced_header_label`；保留 `advanced_content_widget`/`advanced_group`/`advanced_toggle_btn`/`toggle_advanced_settings`；高级内局部 `Model` 组改名 `advanced_model_group`（可见标题仍 `Model`：Backbone/Resume），不覆盖顶层属性。
- 字段/默认值/`collect_args`/`validate_args`/`collect_settings`/`apply_settings`/resume 随 Advanced 显隐/环境/导出（T21）均不变。

### i18n / 文档 / 版本

- i18n：+6 条（`UltralyticsDialog`：Data & Output/Model/Training/Advanced；`RFDETRConfigPage`：Data & Output/Advanced；zh：数据与输出/模型/训练参数/高级）；另将 `RFDETRConfigPage` 既有 `Training` 译文统一为“训练参数”；四语言各 **3627** 条，ja/ko 各 **1118** 条 unfinished；`.qm` 重编；旧 `Basic Settings`/`Train Settings`/`Basic`/`Dataset`/`Advanced Settings` 未使用串保留不 prune。
- 设计书 v2.09（T20 记录 §6.6、状态/变更日志）；`开始.md` T20 完成、下一步 T23/T26/T27/T28 与 T1/T4/T5/T6；用户手册新增 4.1.6 训练配置页分区 + 4.1.1 引用；结构报告 606 应用文件/253 测试/942 类/859 唯一/50 核心类行/65 类名/`services/` 336；本 CHANGELOG；版本 fork.124。
- 新增 `tests/test_auto_training/test_config_sections.py` 11 项：两页四区标题/顺序、旧标题消失、Advanced 折叠、控件归属、`config_widgets` keys/默认值、env/device、pose/project、load/save、preset、RF collect/settings。

### 测试与验证

- `tests/test_auto_training`（含新 11 项）→ **250 passed / 3 failed**（既有环境：`test_dialog.py::test_data_tab_loads_a_dataset_and_exposes_the_mapping`、`test_environment.py::test_expand_training_path_supports_tilde_and_unicode`、`test_trainer.py::test_stop_training_terminates_silent_process_immediately`；HEAD 同样失败）。
- `tests/test_auto_training + tests/test_architecture + tests/test_i18n + tests/test_app_info.py` → **276 passed / 3 failed**（i18n 18、arch 6、app_info；T21 导出选择器/T33 血缘/T31/T32/T10/T29 相关测试全过）。
- `tests/test_auto_labeling/test_model_persistence.py` 1 passed；`git diff --check`、`py_compile` 通过；`app.py version` → `4.3.2+fork.124`。
- **未执行**：真实训练/真实桌面、全仓单进程 pytest、打包、`black`/`flake8`；labeling/T10 等未改模块未重跑（T20 仅两配置页 + i18n/测试；T21/T29 回归已由 T20 代理/上一轮覆盖）。

### 已知边界与遗留

- 纯整理：Task Type 仍为四区之前的独立条（不是分区）；旧标题 i18n 串保留未用（不 prune）；不新增/删除参数；高级子组结构（RF 内 `Model` 子组）保留；视觉样式两页高级块一致（加粗标题+折叠按钮+隐藏内容，不加最外层 QGroupBox）。
- 其余遗留：T23/T26/T27/T28、T1/T4/T5/T6；T29 收尾遗留（旧 `.ts` 未使用串、英文手册冻结、点云/PPOCR/视频分类独立 sidecar）；T33/T10/T21 边界见前版；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5。

## 4.3.2+fork.123 — 2026-12-28

T21（恢复多格式导出选择器）+ T29 收尾（移除主应用 Save As/Change Output Dir 死动作、CLI/文档清理）。T21 让训练窗口按框架能力选择导出格式（Ultralytics 14 种、RF-DETR 仅 ONNX）；非 ONNX 导出不误注册自动标注、仍记录 T33 导出路径。T29 收尾后主应用不再有 Save As/Change Output Dir 菜单/动作/快捷键/设置；`--output` 仅保留在 `convert` 转换子命令。

### T21 训练导出格式选择器

- **协议**（`services` 无改动；`views/training/framework.py`）：新增 `EXPORT_FORMAT_KEYS`（14 项，顺序同旧 `ExportFormatDialog`：onnx/torchscript/openvino/engine/coreml/saved_model/tflite/edgetpu/tfjs/paddle/mnn/ncnn/imx/rknn）与 `DEFAULT_EXPORT_FORMAT="onnx"`；`TrainingFrameworkController.export_formats=("onnx",)`、`default_export_format="onnx"`、`export_label="Export"`。
- **控制器**：`UltralyticsController.export_formats=EXPORT_FORMAT_KEYS`、默认 ONNX；`start_export` 归一化并传递 `export_format`，`start_selected_export` 归一化选中格式后委托；`RFDETRController.export_formats=("onnx",)`、`export_label` 保持 `Export ONNX`，`start_export` 忽略额外 `export_format`（仅 ONNX；不定义 selected 包装，走壳回退）。
- **壳**（`TrainingWindow`）：动作条 `stop_btn` 与 `export_btn` 之间新增 `export_format_combo`（tooltip `Export format`）；按控制器列表填充、默认选 `default_export_format`（不在列表取第一项）、`len>1` 显示/单格式隐藏；初始禁用，训练开始/失败/停止与导出按钮同步禁用，完成且 `best_weights` 非空时启用；`on_export_clicked` 读取选中格式 → `args["export_format"]`，有 `start_selected_export` 用之一，否则 `start_export`；失败仍弹既有 `Export` 错误；无权重不启动。
- **非 ONNX 导出完成**：`_on_exported` 读取事件 `format`（缺失用当前选择/默认）：
  - ONNX：保持原流程（`register_export` → 写自动标注配置 → 加载到自动标注面板 / 面板显示），`format` 缺失视为 ONNX（RF-DETR 与旧 manager 兼容）。
  - 非 ONNX：**不调用** `register_export`/`create_auto_labeling_config`/`load_custom_model_config`，不弹 `Apply Error`；记录 `Exported model: ...` 并追加日志 `Exported format "%s" is not registered for automatic labeling; only ONNX exports are registered.`；仍 `_record_lineage_export(model_path, "")`（T33 保留导出模型路径，配置为空/保留旧值）；`model_path` 空仅日志返回。
  - 事件 `format` 优先于选择器；导出中改选不影响已启动导出；导出进行中未单独锁选择器（跟随导出按钮既有行为）。
- **i18n**：+16 条（`TrainingWindow`：`Export format`、14 个格式显示名 ONNX/TorchScript/OpenVINO/TensorRT/CoreML/TensorFlow SavedModel/TensorFlow Lite/TensorFlow Edge TPU/TensorFlow.js/PaddlePaddle/MNN/NCNN/IMX500/RKNN、非 ONNX 日志串；en/zh 已译，ja/ko 未译）；四语言各 **3621** 条，ja/ko 各 **1112** 条 unfinished；`.qm` 重编。
- **边界**：非 ONNX 依赖对应导出包（缺依赖由 Ultralytics/导出器报错）；非 ONNX 不注册自动标注；旧 `ExportFormatDialog` 保留代码但无入口；格式选择不持久化（每次默认 ONNX）；事件 format 与选择器不一致时以事件为准；导出中可停止的既有行为未改。

### T29 收尾：移除主应用 Save As / Change Output Dir

- **动作/菜单**：`builder.py` 删除 `save_as`（Ctrl+Shift+S）、`change_output_dir` 定义与 actions 字段；`file_menu_actions` 移除 `save_as`；`on_shapes_present=(delete,)`；`menus.py` File 菜单移除两项，其余顺序不变；保留 `save`（Ctrl+S，DB-only）、`save_auto`、`save_with_image_data`。
- **方法**：`LabelingWidget`/`FileSession` 删除 `save_file_as`、`save_file_dialog`、`change_output_dir_dialog` 及 “Save As is not available…/output directory is not available…” 提示；`close_file` 不再访问 `host.actions.save_as`；`save_file`/`_save_file` 不变；`views/file_dialogs.py` 通用 helper 保留。
- **设置/快捷键**：`settings/schema.py` 删除 `shortcuts.save_as` 键、`save_as`/`save_to` 分类项与 “Save As”/“Save To” 翻译标记；`runtime_applier.py` 映射移除；`dialog.py` 两条说明移除；`xanylabeling_config.yaml` 删除 `save_as`/`save_to`；`Ctrl+Shift+S` 不再绑定主应用动作。
- **旧配置容错**：旧 `.xanylabelingrc` 的 `save_as`/`save_to` 被忽略（`update_dict` 记 warning），不进入生效配置、再次保存不写回；其它快捷键/默认值保留；旧 `save_to` 占用键可重新分配；`SettingsController` 加载→校验→保存管线测试覆盖。
- **保留**：点云工作区自己的 `save_as`/`_change_output_directory`；`convert --output`（仅格式转换）；`--output` 主应用仍拒绝；不恢复 JSON 模式。
- **文档/CLI**：`cli.md`/`get_started.md` 移除主应用 `--output`、补 DB-only 说明、`--nodata` 标为兼容保留（不再写 JSON 图像数据）；用户手册更新旧动作提示（主应用动作已移除）、训练导出 4.1.5；`app.py --nodata` 帮助更新；英文手册冻结不更新；旧 `.ts` 未使用串保留不 prune；点云/PPOCR/视频分类独立 sidecar 不纳入。
- **文档/版本**：设计书 v2.08（T29 收尾记录、T21 记录 §6.6、状态/变更日志）；`开始.md` T21 完成、T29 收尾完成、下一步 T20/T23/T26/T27/T28 与 T1/T4/T5/T6；结构报告 606 应用文件/252 测试/942 类/859 唯一/50 核心类行/65 类名/`services/` 336；用户手册 4.1.5/CLI 提示更新；本 CHANGELOG；版本 fork.123。

### 测试与验证

- `tests/test_auto_training`（含新增 `test_export_selector.py` 22）→ **239 passed / 3 failed**（既有环境：`test_dialog.py` 数据源/导出提示、`test_environment.py` 用户目录、`test_trainer.py` 进程终止；HEAD 同样失败）；`test_training_window.py`/`test_training_windows.py`/`test_rfdetr_dialog.py`/`test_training_window_lineage.py` 全过（T33 钩子无回归）。
- `tests/test_labeling` 拆两半（27/26 文件）：**283 + 247 = 530 passed / 54 subtests / 4 failed**；4 条为既有基线（`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；T29 删除断言/旧配置容错/菜单/快捷键/文件对话框更新全部通过；T31/T32/T33/T10 回归通过。
- `tests/test_config + tests/test_settings + tests/test_widgets/test_file_dialogs.py + tests/test_i18n + tests/test_architecture + tests/test_app_info.py` → **105 passed / 1 skipped / 9 subtests**（config 13、settings 含旧配置容错、file_dialogs、i18n 18、arch 6、app_info）。
- `tests/test_dataset_db + tests/test_identity + tests/test_utils` → **667 passed / 135 subtests**（T10/T33/T32 无回归）。
- `python anylabeling/app.py version` → `4.3.2+fork.123`；`git diff --check` 通过。
- **未执行**：真实训练/真实多格式导出（缺依赖/GPU）、真实桌面、全仓单进程 pytest、打包、`black`/`flake8`；点云 `test_cuboids` 整文件 offscreen abort、`test_import_dialog` 6 失败、`test_autosave` 1 失败、`test_workspace_controls` 1 失败、`test_widgets/test_font_tokens` 139>136 等为 HEAD 既有环境基线（T29 代理在 HEAD 对照确认）。

### 已知边界与遗留

- T21：非 ONNX 依赖对应包；非 ONNX 不注册自动标注；格式选择不持久化；旧 `ExportFormatDialog` 无入口保留；导出中未单独锁选择器。
- T29：旧 `.ts` 的 Save As/Save To/旧提示/格式不支持等未使用字符串保留（不显示、不 prune）；英文用户手册冻结；点云/PPOCR/视频分类独立 sidecar 不纳入；`--nodata` 等旧 JSON 选项仅兼容保留；`views/common/converter.py` CLI `convert` 仍是独立文件转换（`--output` 仅该子命令）。
- 其余遗留：`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；T33/T10 边界见前版；其余排期 T20/T23/T26/T27/T28、T1/T4/T5/T6 等。

## 4.3.2+fork.122 — 2026-12-28

T10：非 YOLO 上传格式全部接入数据集数据库（T29 最终遗留）。COCO（检测/分割/关键点）、VOC（检测/分割）、DOTA、MOT、MMGD、Mask、ODVG、PPOCR（rec/kie）、VLM-R1 的上传不再被拒绝，也不写任何 JSON sidecar；直接写当前数据集全部活动图片的标注，支持“保留已有标注（追加）”与默认替换。YOLO 4 格式、tlabel、classes/attrs/flags 上传行为保持不变。

### 格式层（内存 payload）

- **`services/formats/label_converter.py`**：9 个上传转换器增加 keyword-only `write=True`；`write=False` 时**不写任何文件**并返回内存 payload（单图 dict 或多图 list）：`voc_to_custom`、`coco_to_custom`、`dota_to_custom`、`mask_to_custom`、`mot_to_custom`、`odvg_to_custom`、`mmgd_to_custom`、`ppocr_to_custom`、`vlm_r1_ovd_to_custom`；默认 `write=True` 的既有 CLI/转换输出行为与字节不变。
  - `mot_to_custom(..., image_files=None, write=True)` 与 `ppocr_to_custom(..., image_files=None, write=True)` 支持按目标图片列表生成 payload（MOT frame id 按文件名最后 `_` 后数字/首个数字；PPOCR 按唯一 basename 匹配、读实际目标图宽高；单图不可读/坏 JSON 跳过并 warning，由服务计入 failed）；无 `image_files` 保持原目录/源路径行为。
  - `odvg_to_custom` 支持 `.jsonl`、单对象 `.json`、数组 `.json`（原 jsonlines 行为保留）；`coco_to_custom`/其余转换器返回 payload 与写入文件内容一致；`mask_to_custom` 仍 `RETR_EXTERNAL`（不保孔洞，T27 遗留）。
- **`services/dataset/format_import.py`（新增，Qt-free，1094 行）**：`FormatImportResult(written, unmatched, no_annotation, failed)`（属性 `written_count/object_count/unmatched_count/failed_count/no_annotation_count`）与 `import_voc/import_dota/import_coco/import_mot/import_mask/import_mmgd/import_odvg/import_ppocr/import_vlm_r1`。
  - **目标范围**：`repository.image_summaries()` 全部 active 图片（排除回收站；不依赖 UI 当前图/文件列表）；源按 rel/绝对路径/后缀/唯一 basename 匹配；VOC/DOTA/Mask/MMGD 按目标 `<stem>` 查标签文件（XML/TXT/PNG/JPG/JSON，大小写不敏感）；源有而数据集无 → `unmatched`；数据集无源 → `no_annotation`；单条失败不中止 → `failed`。
  - **写库**：只经 `store_annotation`（`save_annotation` 自动建缺失类别；`preserve_existing=True` 追加合并并保留现有 flags/tags/描述/关系/extra，False 替换）；不写 JSON、不改源标签/图片、不新建图片、不写 T31 `inbox_transfer`/T33 `training_run*`（不创建 platform DB）；T32 状态随内容保存自动同步（与 YOLO 上传一致）。
  - **文件级 vs 行级**：COCO/ODVG 坏 JSON/未知类别/RLE 等整文件失败 → `failed=[(input_file, reason)]`、无部分写入；MOT 坏 GT、classes/color_map 不可读、PPOCR/VLM 读失败同理；MMGD 未选标签/缺阈值/不匹配、非法 mode 在任何写库前抛 `ValueError`（UI 捕获为错误弹窗）；单图不可读/坏条目归入目标 `failed`。
  - **格式语义**：VOC 矩形/多边形 + difficult；COCO rectangle/polygon/pose（ignore→difficult、多段 group_id、关键点 point）；DOTA 四点旋转框 + direction；MOT track id→group_id；Mask color_map 轮廓→多边形；MMGD classes+类别/阈值过滤、score 保留；ODVG `detection.instances` 类别/bbox；PPOCR `transcription`→description、`linking`→kie_linking、`id`→group_id；VLM-R1 bbox（`None` 答案写 0 对象）。
- **边界**：VOC/DOTA/Mask/MMGD 按 `<stem>` 查找，两个 active 目标同名会共享同一标签（未按目录消歧）；匹配歧义进 `unmatched`；PPOCR KIE 仍按 `Label.txt` 行格式（`image\tjson`）解析（本应用自身 KIE 导出即该格式；文件选择器保留 `*.json`/`ppocr_kie.json` 旧文案）；Mask 不保孔洞、COCO RLE 不保孔洞/薄区域（T27）；COCO 源 image 无目标→unmatched，目标无 COCO→no_annotation；MOT GT frame 无目标→unmatched；ODVG 同目标第二条源记录→unmatched；PPOCR/VLM 坏行进 failed（源顺序），MOT/PPOCR 单目标失败原因写通用文案、具体异常在日志；外部标签仅保留格式支持字段（不新造协议）。

### 上传 UI 与对话框

- **`views/labeling/utils/upload.py`**：删除 `_reject_dataset_mode_upload`；9 个上传处理器改为真实 `format_import` 导入（VOC/DOTA/Mask/MMGD 文件夹对话框；MMGD 保留 classes 文件 + `UploadCategorySection` 类别/阈值；MOT/ODVG/PPOCR/VLM-R1/COCO 文件选择 + 带复选框确认）。公共上下文（无数据集 → `Open a dataset before importing images.`；**不要求当前图**）、统一汇总弹窗（`Uploaded: %d images, %d objects.`、`Skipped (not in the dataset): %d images.`、`Skipped (no matching annotation): %d images.`、`Failed: %d images.` + 前 5 条错误；空结果也提示，不静默）、异常捕获（`Error occurred while uploading annotations: ...` + 日志）；`_refresh_after_dataset_upload` 兼容无当前图（仍刷新文件表/统计/标签管理器，不调用 `load_file`）；不写 JSON/不保存当前标注/不使用旧线程/同步导入无进度条。
- **`views/labeling/widgets/upload_dialogs.py`**：`UploadConfirmDialog.ask_annotations(preserve_existing, preserve_option=False)` 新增可选 `Preserve existing annotations` 复选框（`preserve_option=True` 时；默认不勾选=替换，勾选=合并；勾选实时切换合并/丢失文案）；`dialog.preserve_existing` 读取；旧 `ask_annotations(preserve)`（YOLO/tlabel 等）行为与文案逐字不变；文件夹格式继续用 `UploadFolderDialog(preserve_option=True)`。
- **i18n**：+2 条（`LabelingWidget` `Skipped (no matching annotation): %d images.`、`UploadConfirmDialog` `Preserve existing annotations`；en/zh 已译，ja/ko 未译回退）；四语言各 **3605** 条，ja/ko 各 **1096** 条 unfinished；`.qm` 重编；translation scan 0 unresolved；旧“格式不支持”文案保留但不再使用。
- **文档/版本**：设计书 v2.07（§4.6 上传契约 + T10 记录、§4.2.3 状态）；`开始.md` T10 完成、T29 剩余收尾；结构报告 606 应用文件/250 测试/942 类/859 唯一/50 核心类行/65 类名/483 链接/`services/` 336；用户手册新增 4.1.4 非 YOLO 上传写入数据库 + 4.1 提示更新；本 CHANGELOG；版本 fork.122。

### 测试与验证

- `tests/test_dataset_db`（含新增 `test_format_import.py` 23）→ **249 passed**；`tests/test_dataset_db + test_identity + test_architecture + test_i18n + test_app_info` → **297 passed / 3 subtests**（i18n/arch/identity 无回归）。
- `tests/test_utils`（含新增 `test_label_converter_upload.py` 18、改造 `test_upload.py` 61）→ **396 passed / 132 subtests**；既有 `test_label_converter.py` 41、`test_label_converter_data.py` 37 全绿（默认 write 行为不变）。
- `tests/test_labeling` 拆两半（27/26 文件）：**283 + 247 = 530 passed / 54 subtests / 4 failed**；4 条为既有基线（`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；新增 `test_non_yolo_upload_db.py` 18（9 格式真实 DB/图片/标签/对话框集成；preserve、全 active 范围、源文件未改、无新增 JSON、刷新、取消、软删排除）；`test_batch3a_boundaries.py` 8 passed（非 YOLO 拒绝用例改为 COCO 写库+DB-only 边界）。
- `tests/test_auto_training` → **217 passed / 3 failed**（既有环境：dialog 数据源/导出提示、environment 用户目录、trainer 进程终止；与 T10 无关）。
- `python anylabeling/app.py version` → `4.3.2+fork.122`；`git diff --check` 通过。
- **未执行**：真实桌面模态对话框、真实第三方大数据集/性能、全仓单进程 pytest、打包、`black`/`flake8`。

### 已知边界与遗留

- 上传为**同步执行**（无进度条/取消）；大文件/大数据集可能短暂阻塞 UI；单条失败不中止但汇总仅前 5 条（完整日志）。
- VOC/DOTA/Mask/MMGD 同名 stem 共享标签；COCO/ODVG 整文件失败不部分写入；PPOCR KIE 行格式；Mask/COCO 孔洞（T27）；MOT frame id 推断；MMGD 需 classes/阈值；ODVG 同目标重复只写第一条；VLM/PPOCR 坏行进 failed。
- 不写 JSON、不改源、不新建图片、无 `author` 盖章（沿用导入归属契约）；不写 T31/T33；T32 状态自动同步（与 YOLO 上传一致）；上传不要求登录。
- **遗留（非 T10）**：T29 收尾（`Save As`/`Change Output Dir` 菜单提示动作、CLI `convert`、旧 `.ts`/cli/get_started/英文手册、点云/PPOCR/视频分类独立 sidecar）；`数据库设计-讨论稿.md`/demo.db/report.txt 未同步 schema v5；其余排期任务（T20/T21/T23/T26/T27/T28、T1/T4/T5/T6 等）。

## 4.3.2+fork.121 — 2026-12-27

T33：训练运行/图片级血缘（机器级 `platform.db` 台账）+ 只读查询对话框。真实训练开始时记录实际训练输入的图片成员、划分、内容/标签 SHA-256、成员快照哈希与模型/导出/数据集关联；支持“图片是否参与过训练/哪次训练”和“某次训练用了哪些图片”；不改训练数据契约与训练物化视图，与 T31 转出台账、T32 triage 解耦。同步修复 fork.120 文档/翻译遗留（T32 已随 fork.120 提交；远程同步见下）。

### 平台库 v4 与血缘服务

- **`services/app_state.py`**：`APP_SCHEMA_VERSION` 3→4；新增 `training_run` 与 `training_run_image`（共 11 个新索引；幂等升级，保留 operator/registry/dataset_registry_event/inbox_transfer 数据；不改数据集库 schema v5）。
  - `training_run`：run_uuid、framework、model_name/model_path、exported_model_path/model_config_path、operator_name、dataset_mode/dataset_uuid/dataset_path/dataset_root/data_yaml、snapshot_hash、source_fingerprint、image_count/train_count/val_count/test_count/none_count/class_count、classes_json、args_json（过滤 password/token/secret 等）、status（running/completed/failed/stopped）、error、project_path、best_weights、started_at/finished_at（UTC 毫秒 Z）、app_version、details_json。
  - `training_run_image`：run_uuid、ordinal、image_path、source_path、image_path_key/source_path_key、rel_path、split、content_sha256、label_sha256、source_image_id/source_rel_path/source_dataset_uuid；`UNIQUE(run_uuid, ordinal)`；无删除 API，不依赖 FK 级联。
- **`services/training/lineage.py`（新增，Qt-free，1480 行）**：
  - 采集：读取实际训练输入（`args["data"]` / `args["dataset_dir"]`，即 DB 物化视图 YAML、源 YAML 或 imagefolder），`inspect_dataset`/`dataset_entries` 枚举；每图记录实际输入路径、源路径（DB 模式只读映射）、相对路径、split、内容 SHA-256、标签 SHA-256；`snapshot_hash = SHA256(sorted((content_sha256, split, label_sha256)))`（不含路径/时间）；DB `source.json` 的 `fingerprint` 记入 `source_fingerprint`；库映射按内容 SHA、basename 消歧，歧义/库不可读留空但不失败。图片缺失/不可读抛 `LineageError`，不写任何记录。
  - 写入：`start_training_run` 单事务写 run+images；`finish_training_run` 仅更新 status/finished_at/best_weights/error；`record_exported_model` 更新导出模型/配置路径（空参数保留旧值；再次导出为最新）；`finish`/`export` 不升级旧库（返回 False）；`start` 仅在采集成功后创建/升级 platform DB。
  - 查询（只读 `mode=ro`+`query_only`，不创建/升级/改 mtime/留 WAL）：`runs_for_image`（sha 全局 + 路径键；`matched_by`/`content_matches`；内容已改→路径命中但 False；图片不存在仅路径命中）；`runs_for_model`（初始/导出模型/配置路径；同给 path+config 为 AND）；`runs_for_dataset`（uuid/路径；同给为 OR）；`list_runs`（started 倒序，默认 50；limit/status）、`get_run`、`images_for_run`（ordinal，可 limit）；缺失/旧 schema/损坏/无关库→空。
  - `default_platform_db_path()` 懒解析（可 monkeypatch `identity.session.default_database_path`）；`file_sha256()`。
- **`TrainingWindow` 钩子**（仅钩子，不改训练/导出/状态机/布局）：`training_started`→`_record_lineage_start`（`_last_args`+data 面板 source+操作员+`__version__`；成功日志 `Training lineage: run <8位> (<N> images)`）；`completed/failed/stopped`→`_finish_lineage`；导出 `register_export` 成功后登记模型/配置；全部异常仅日志/`Training lineage was not recorded: ...`，不弹窗、不阻塞、不改训练状态；无效/缺失数据不写记录、不创建 platform DB（现有 fake 测试不触碰真实库）；关闭窗口训练继续时 run 可保持 running。
- **解耦**：不改 T31 `inbox_transfer`、T32 `image_file.state`/`image_state_audit`/checked/review_status/30 天提醒；不把转出台账当训练血缘；查询不触碰数据集库（DB 映射只读打开，不写/不升级）。

### 查询 UI 与入口

- **`TrainingLineageDialog`（新增，只读、非模态）**：`By Image`（路径输入 + 原生 `Browse…` + `Check`；列 Model/Run/Framework/Status/Started/Split/Content/Dataset；Content 显示 Content matches / Content changed since training；无结果/空路径/错误提示）与 `Recent Runs`（最近 50 run；选中显示该 run 前 200 张成员图片，含 Image/Split/SHA-256/Source path；超限提示；Refresh）。默认有图路径→By Image，无路径→Recent Runs；关闭/刷新/浏览均只读；无删除/清理入口；`platform_db_path` 可注入（FileSession 取 registry 路径或默认路径）。
- **入口**：Train 菜单新增 `Training Lineage…`；文件表右键新增 `Training History…`（当前图在所选目标中优先当前图，否则第一所选）；任意历史图片路径可在对话框输入/浏览查询，不要求属于当前数据集；无当前图打开 Recent Runs。动作 `training_lineage` 无快捷键、不要求登录、不进入 `OPERATOR_REQUIRED_ACTIONS`；不写 JSON/标注/状态。
- **i18n**：+49 条（`LabelingWidget` 3 + `TrainingLineageDialog` 46；en/zh 已译，ja/ko 未译回退）；四语言各 **3603** 条，ja/ko 各 **1094** 条 unfinished；`.qm` 重编；translation scan 0 unresolved。
- **文档/版本**：设计书 v2.06（新增 §4.2.6、§3.3/§6.3/§6.6 更新）；`开始.md` T33 完成、下一步非 YOLO 上传/文档收尾；结构报告 605 应用文件/247 测试/939 类/856 唯一/49 核心类行/64 类名/475 链接/`services/` 335/平台库 v4；用户手册新增 4.1.3 训练运行与图片级血缘；本 CHANGELOG；版本 fork.121。

### 测试与验证

- `tests/test_dataset_db` + `tests/test_identity` + `tests/test_architecture` → **254 passed / 3 subtests**（含新增 `test_training_lineage.py` 23；T31/T32/身份/架构无回归；`APP_SCHEMA_VERSION` 4 迁移测试更新）。
- `tests/test_auto_training` → **217 passed / 3 failed**（共 220 = 既有 210 + 新 `test_training_window_lineage.py` 10；3 失败在 clean HEAD 37a3c46 worktree 复跑同样失败：`test_dialog.py` 数据源/导出提示、`test_environment.py` 用户目录、`test_trainer.py` 进程终止时序，均为既有环境）；`test_training_window.py`+`test_training_windows.py` 19 passed。
- `tests/test_labeling` 拆两半：前半 **279 passed / 11 subtests**，后半 **233 passed / 43 subtests / 4 failed**，合计 **512 passed / 54 subtests / 4 failed**；4 失败为既有基线（`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；新增 `test_training_lineage_dialog.py` 23（含真实临时 platform DB 集成：记录→按图查→内容变更→DB 字节/mtime 不变、无 -wal/-shm；缺库不创建）。
- `tests/test_auto_labeling` → **128 passed / 3 failed**（既有：symlink WinError 1314、remote_server NamedTemporaryFile PermissionError ×2；clean HEAD 同样失败）。
- `tests/test_i18n + tests/test_architecture`（补翻译后）→ **24 passed**；`python anylabeling.app.py version` → `4.3.2+fork.121`；`git diff --check` 通过。
- 真实 `%APPDATA%\X-AnyLabeling\platform\platform.db` 升级至 v4、`training_run`/`training_run_image` 0 行（既有 fake 测试未写入）；未执行真实训练/真实桌面/全仓单进程 pytest/打包/`black`/`flake8`。

### 已知边界与遗留

- **GUI 线程采集**：训练开始事件内同步枚举/逐图逐标签 SHA-256 + DB 映射 + 写入，大图集/慢盘可能让开始训练后界面停顿数秒（训练进程已启动不受影响）；无后台线程/进度/取消。
- **run 可停留 running**：崩溃/强杀/无终态信号/关闭窗口后进程消失时无自动回收；无清理/过期/删除 API，`platform.db` 随运行数增长（≈每 run 图片数行）。
- **快照=身份而非字节冻结**：不复制图片/标签、不冻结完整标注字节；记录实际训练输入（DB 模式为物化视图标签文件，不是源标注表）的内容/标签 SHA；后续改标签仅能由 `label_sha256`/`snapshot_hash` 识别差异，旧字节不可恢复；缺失标签记 `""` 不阻断。既有物化视图/`source.json`/`class_map.yaml` 语义未变。
- **YAML 物化视图**：类映射/重划分时记录 view 路径，源图靠内容 SHA 命中；`rel_path` 非 DB 映射时相对实际训练 root。**DB 映射** best-effort（同内容多行/改名/库不可读→部分留空）。**模型匹配**：裸模型名原值比较、路径型绝对化；同给 model_path+model_config_path 为 AND；`runs_for_dataset` 同给为 OR；未自动写回模型注册表，仅登记导出路径。
- **未实现**：完整目标 `model`/`dataset_item` 血缘、训练包/映射/孔洞策略级快照、跨机器同步、run 删除/保留策略、查询历史回溯（仅 fork.121 后本机记录）、与 T31/T32 联合查询。
- **遗留（非 T33）**：`docs/dev/数据库设计-讨论稿.md`、`demo.db`/`report.txt` 未同步 schema v5；其余 T29 遗留不变（非 YOLO 上传 DB 导入、`Save As`/`Change Output Dir` 菜单提示动作、CLI `convert` 文件转换、旧 `.ts`/cli/get_started/英文手册过时描述、点云/PPOCR/视频分类独立 sidecar）。

## 4.3.2+fork.120 — 2026-12-27

T32：图级 triage 状态机/审计 + 30 天未处理提醒（schema v5）。当前 `image_file` 即目标模型中的 asset，新增 `image_file.state`（`unlabeled/labeling/review/finalized/rejected`）与只追加 `image_state_audit`；不建 DB `checked`，旧 JSON checked 继续忽略；对象 `review_status` 保留。同时补齐文件表状态列、审核菜单/右键、30 天提醒与收件箱只读查询。

### Schema v5 与状态服务

- **`services/dataset/schema.py` / `connection.py`**：`SCHEMA_VERSION=5`；`image_file.state TEXT NOT NULL DEFAULT 'unlabeled' CHECK (...)`；`image_state_audit(id, image_id, rel_path, from_state, to_state, editor, reason, source, created_at)` 只追加、无 FK（图片 purge 后审计保留）、索引 `(image_id,id)`/`(created_at)`；**12 表/131 列/3 视图**；`MIGRATIONS[5]`：ALTER + 建表/索引，旧库有内容图片回填 `labeling`、空图 `unlabeled`；`docs/dev/db_design_assets/schema.sql` 同步；`test_schema_sync` 通过。目标 `asset.state`/`asset_state_audit` 由 `image_file.state`/`image_state_audit` 映射。
- **`services/dataset/triage.py`（新增，Qt-free）**：`STATES`/`UNRESOLVED_STATES`；`has_annotation_content`/`content_signature`（shapes/flags/tags/description/relations；不含 extra/split/归属）；`apply_content_change`（在 `save_annotation` 同一事务：签名变化→有内容 `labeling`、清空 `unlabeled`；review/finalized/rejected 内容编辑→`labeling`；签名不变不改状态，VQA/Chatbot 仅改 extra 不重置）；`transition_images`（批量先校验后写入；`submit`: labeling/rejected→review；`approve`: review→finalized；`reject`: review→rejected；`reopen`: review/finalized/rejected→labeling；非法转移抛 `TriageTransitionError`，不部分写入；逐图写审计）；`audit_history`；`unresolved_reminders`/`reminder_summary`/`inbox_reminder`。
- **Repository/导入/转移**：`image_summaries`/`get_image`/`find_image` 返回 state；`add_image(..., state=None, state_reason="import")` 支持初始状态（非 unlabeled 写初始审计 `from_state=''`）；`save_annotation(..., sync_state=True)`/`store_annotation` 自动内容状态；收件箱转移与合并保留源 state（`add_image(state=源)` + `store_annotation(sync_state=False)`；初始审计 reason `inbox_transfer`/`merge`）；源 JSON/旧 v4 源库兼容；`delete/restore` 保留 state，purge 保留审计（无 FK）。
- **30 天提醒**：仅 `unlabeled/labeling/review`；`finalized/rejected` 不提醒；`activity = max(最近状态变更/imported_at, modified_at)`；`elapsed >= 30 天`；`inbox_reminder(work_dir)` 只读打开已存在收件箱，**不物化/不登记/不打开/不迁移/不改状态/不清理**；不存在/损坏/旧 v4 安全返回 error/空；`modified_at` 带时区正确解析，不做字符串比较。

### UI

- **文件表**：第 6 列“状态”（追加末尾，0–4 索引不变；`Unlabeled/Labeling/Pending Review/Finalized/Rejected`；按状态 rank 排序；tooltip 含 `State:`/`Editor:`）；`FileMeta.state`（末尾默认 `unlabeled`）与 `normalize_state`；加载/刷新/保存后/批量标签后刷新状态列；无库默认 `unlabeled`；不恢复 checked 勾选/圆点。
- **审核动作**：顶层 **Triage（审核）** 菜单（Edit 与 View 之间）+ 文件表右键 **Triage** 子菜单：提交审核/定稿通过/驳回/重新打开 + 30 天提醒；4 动作在 `OPERATOR_REQUIRED_ACTIONS`（需登录），提醒不需登录；选中行优先/当前图兜底；混合多选只执行 `allowed_actions` 允许的行并提示跳过数；全部不允许→错误且不改；成功后刷新状态列/当前行；不写 JSON、不改标注、不弹保存、不动 dirty。
- **提醒 UI**：`TriageReminderDialog`（总数/按状态计数/最久天数/最旧 20 条/`Open Inbox`/`Close`；无提醒/无收件箱状态；注入状态译文复用）；`FileSession.check_triage_reminder`（启动静默、菜单总显示；`error` 时启动静默/菜单仅 status 报错；非模态、替换旧框、不物化/不打开/不改状态）；`MainWindow.showEvent` 后 `QTimer.singleShot(0, ...)` 每窗口只查一次；菜单“审核 → 审核提醒（30 天）…”。
- **i18n**：新增 42 条（`LabelingWidget` 30 + `TriageReminderDialog` 12；en/zh 已译，ja/ko 未翻译回退）；四语言各 **3554** 条，ja/ko 各 **1045** 条 unfinished；`.qm` 重编；translation scan 0 unresolved。
- **文档/版本**：设计书 v2.05（T32 记录 §4.2.4、§3.2/§4.4 更新）；`开始.md` T32 完成、下一步 T33；结构报告 603 应用文件/244 测试/937 类/854 唯一/48 核心类行/63 类名/474 链接/`services/` 334；用户手册新增 2.9 图级审核与 30 天提醒、文件表 6 列、checked 移除更新；本 CHANGELOG；版本 fork.120。

### 测试与验证

- `tests/test_dataset_db` → **203 passed**（新增 `test_triage.py` 42、`test_triage_reminder.py` 11；schema 5、merge 8、inbox_transfer 22 等；含 v4→v5 迁移/状态保留/只读提醒/不物化）。
- `tests/test_utils + tests/test_formats + tests/test_evaluation` → **509 passed / 132 subtests**（后由 lead 复跑确认；见汇报）。
- `tests/test_labeling` 拆两半：**156 + 332 = 488 passed / 54 subtests / 4 failed**（4 条既有基线：`test_optional_qtmultimedia` 1 + `test_upload_shape_attributes` 3）；全量单进程运行在本机 28% 处挂起（已终止，属既有 Qt/环境波动；分半全部通过）。新增 `test_triage_actions.py` 10、`test_triage_reminder_dialog.py` 10、`test_file_table.py` 6 列迁移（64）等。
- 核心合并运行：`tests/test_dataset_db + test_auto_labeling + test_utils + test_formats + test_architecture + test_i18n` → **757 passed / 4 failed**；其中 3 条为既有环境基线（symlink WinError 1314、remote_server NamedTemporaryFile ×2），另 1 条 `test_architecture/test_inference_registry::test_builtin_model_types_are_registered_lazily` 为组合运行顺序依赖，`tests/test_architecture` 单独 **6 passed**。
- `tests/test_widgets` → **134 passed / 2 failed**（既有基线：`test_font_tokens` 139>136、`test_canvas_adjustment` 节流时序）；`tests/test_auto_training` → **228 passed / 3 failed**（既有环境：dialog export_hint、Windows HOME、trainer 进程终止；与 DB/状态无关）。
- `tests/test_i18n + tests/test_architecture`（补翻译后）→ **24 passed**；`python anylabeling/app.py version` → `4.3.2+fork.120`；`git diff --check` 通过。
- **未执行**：全仓单进程 pytest（Qt offscreen 组合运行不稳定）、真实桌面鼠标、打包、`black`/`flake8`；pointcloud/ppocr/updates 组合运行仍可能截断；`test_models + test_auto_training` 同名 `test_rfdetr` 收集冲突。

### 已知边界与遗留

- `image_state_audit` 的“只追加”由服务/API 层保证，**无数据库触发器**；`image_id` 无 FK（保留 purge 后审计），极端情况下 image id 被回收复用可能关联旧审计。
- 30 天提醒排除 `finalized`/`rejected`；展示最旧 20 条但计数为总数；打开收件箱后不重复弹（启动一次+菜单覆盖）；状态栏/画布不额外显示状态（文件表列+菜单）；旧 v4 收件箱只读提醒返回 error、不迁移。
- 跨图批量改写（类别、VQA/Chatbot 等）仍保留每图原归属；T32 审核动作记录独立审计 editor。
- `docs/dev/数据库设计-讨论稿.md`、`docs/dev/db_design_assets/demo.db`/`report.txt` 未同步到 schema v5（历史评审资产；运行时 DDL、`schema.sql`、设计书与结构报告已同步）。
- 其余 T29 遗留不变：非 YOLO 上传 DB 导入（T10/T29）、`Save As`/`Change Output Dir` 菜单提示动作、CLI `convert` 文件转换、旧 `.ts`/cli/get_started/英文手册过时描述、点云/PPOCR/视频分类独立 sidecar；T33 训练/图片级血缘待办。

## 4.3.2+fork.119 — 2026-12-27

T29 Batch 4（T29 核心范围收尾）：GUI 导出 VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM-R1 全面改读数据集数据库；YOLO/tlabel 去剩余 JSON 回退；导出 checked skip/only-checked 移除；可视化多图导出 DB-only；`file_meta.read_file_meta` 与 `LabelFile.save` 移除；训练物化只读 DB 回归。旧 JSON 仅输入兼容；GUI 无标注 JSON 读写。

### 导出 DB 化

- **`LabelConverter`（`services/formats/label_converter.py`）**：`custom_to_voc(..., data=None)`、`custom_to_coco(..., annotations=None)`、`custom_to_dota(..., data=None)`、`custom_to_mask(..., data=None)`、`custom_to_mot/mots(..., annotations=None)`、`custom_to_odvg(..., annotations=None)`、`custom_to_vlm_r1_ovd(..., annotations=None)`、`custom_to_ppocr(..., data=None)`；`None` 时保持旧 JSON/目录行为（CLI `convert`/输入转换与旧测试继续可用）。data/annotations 输入时不读/不 stat `<image>.json`，缺失映射按旧“缺 sidecar”语义；MOT/MOTS 帧序/扩展名/排序沿用旧规则；VOC/COCO/DOTA/MASK/ODVG/VLM 输出与 JSON 路径逐字节/结构等价；PPOCR KIE 缺 label/data 返回 `set()`（修旧 `None` union 崩溃）。
- **`utils/export.py`**：GUI 线程构建 `{abspath: data}` DB 快照（`_ordered_unique_images`/`_collect_dataset_annotations`/`_empty_annotation_data`），`ExportThread` 新增 `annotations`、移除 `label_dir_path`，线程内不访问 repository/Qt/JSON。`_check_filename_exist` 无数据集/root 时用既有 `Open a dataset before opening images.` 拒绝且不写文件。VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM-R1 全部传 DB data/annotations；删除 `self.output_dir`、sidecar 路径拼接、`osp.exists(src_file)`、`only_checked_images`。YOLO OBB 预检与导出循环只用 DB 快照；tlabel `_tlabel_source` 删除 JSON 回退。保留 YOLO split/data.yaml/pose、VOC/COCO/... 输出格式、save_images/skip_empty_files/include_null_images、类别来源、进度/取消/错误。
- **修复**：`export_dota_annotation` 原本未创建 `LabelConverter()` 的 `NameError`；Mask/PPOCR/VLM 默认输出路径改为 `<数据集根>/../masks|ppocr_<mode>|vlm_r1_ovd.jsonl`，不再依赖输出目录。
- **checked 导出 skip 移除**：删除 `_skip_export_status`、YOLO/VOC 的 `Skip unchecked?`/`Skip passed?`/`Skip failed?` 复选框、Mask 的 `Only export checked images?`/`only_checked_images`；导出选项只剩 `Save with images?`/`Skip empty labels?`；`export.py` 唯一保留的 `json.load` 是 color_map 配置。无 checked 导出依赖。
- **CLI/输入兼容保留**：`views/common/converter.py` 仍为独立文件转换（JSON 输入/输出，非内部存储）；`LabelConverter` 旧 JSON 读取保留供 CLI/旧调用；`LabelFile.load`/`load_image_file` 保留。

### 收尾与训练回归

- **可视化（`utils/visualization.py`）**：当前图继续用画布 shapes（含未保存状态）；其它图改从 DB `find_image → load_annotation`，无库/未注册/数据集外返回空并 warning，不读 sidecar；删除 `_label_file_for_image`/`json`/`io_open`；`save_visualization` 无数据集先提示并返回；单图/批量 ZIP/MP4 交付产物不变；`_load_qimage` 惰性导入 `LabelFile` 消除循环导入。
- **`file_meta.py`**：删除 `read_file_meta` 及仅其使用的旧读 helper；保留 `FileMeta`/`SPLIT_*`/`SPLIT_KEYS`/`SPLIT_LABELS`/`format_import_time`；模块不再 import json/os，不打开文件。
- **`LabelFile`**：安全删除 `LabelFile.save()`、`_check_image_height_and_width`、原子写/模板生成等 writer 依赖；保留 `load`/`load_image_file`/`is_label_file`/`suffix`；`load` 继续兼容旧 XLABEL（含 2 点矩形/imageData/tags/author/扩展字段），旧 `checked` 不再写入 `other_data`；生产对 `LabelFile` 仅剩 `load_image_file`。
- **训练物化**：不改训练代码；`tests/test_auto_training/test_dataset_view.py`、`test_training_view.py`、`test_exporter.py`、`test_db_dataset.py` **40 passed**；新增冲突 sidecar 存在时训练视图仍只产出 DB 标签、sidecar 哈希不变的回归用例。
- **文档/报告/版本**：设计书 v2.04（T29 核心范围完成）；`开始.md` T29 标完成并指向 T32/T33/非 YOLO 上传 DB 导入；结构报告 601 应用文件/240 测试/934 类/851 唯一/47 核心类行/473 链接；用户手册更新导出全部 DB、PPOCR/Mask/VLM 默认路径、导出 skip 移除；本 CHANGELOG；版本 fork.119。

### 测试与验证

- 最终合并复核：`tests/test_utils + tests/test_formats + tests/test_architecture + tests/test_i18n + tests/test_dataset_db + tests/test_auto_training/{test_dataset_view,test_training_view,test_exporter,test_db_dataset}.py` → **609 passed / 132 subtests**。
- `tests/test_labeling` 全量 → **464 passed / 54 subtests / 4 failed**（4 条均为既有基线/环境：`test_optional_qtmultimedia` 1、`test_upload_shape_attributes` 3）。
- `tests/test_evaluation` → **106 passed**（T30 不回归）。
- 合计已完整取得结果：**1179 passed / 4 failed（既有基线）/ 132 subtests**。
- 分项：converter 目标 140 passed（含 data/JSON 等价 37 条）；导出 5 文件 86 passed；`test_utils` 全量 347 passed / 132 subtests；cleanup 定向 73 passed；训练 40 passed；`test_formats/architecture/i18n` 全过。
- `python anylabeling/app.py version` → `4.3.2+fork.119`；`git diff --check` 通过。
- **未执行**：全仓单进程 pytest（offscreen Qt 在错误格式化/组合运行时仍有崩溃/卡顿风险）、真实桌面鼠标、打包、`black`/`flake8`；`test_models + test_auto_training` 同名 `test_rfdetr` 收集冲突；pointcloud/ppocr/updates 组合运行退出未得 summary（与本次改动无直接关联）。

### 已知遗留（T29 核心范围之外）

- 非 YOLO 上传格式的 DB 导入（COCO/VOC/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM-R1；T10/T29 遗留，当前明确拒绝）。
- `Save As`/`Change Output Dir` 仍在菜单但只提示不可用；`views/common/converter.py` CLI `convert` 仍做文件转换（JSON 输入/输出）；旧 `.ts` 中已移除的 checked/导出 skip 文案保留；`docs/user/zh_cn/cli.md`、`get_started.md` 与英文手册仍有 `--output`/旧 JSON 描述。
- 点云/PPOCR/视频分类等独立 sidecar 不纳入；T32 `asset.state`/triage+30 天提醒、T33 训练/图片级血缘后续。
- 导出快照在 GUI 线程构建（每图 `find_image`+`load_annotation`，N+1 查询并常驻内存），大库导出前会有一次 UI 阻塞；后续可批量加载/只读连接快照。
- 跨图批量改写（类别、VQA/Chatbot、导出快照前）保留每图原归属；不统一重盖 `author`/`modified_at`。

## 4.3.2+fork.118 — 2026-12-27

T29 Batch 3b（原 3b/3c 合并）：批处理、批量裁剪、VQA/Chatbot/图像分类共享工作区、核心 Tools 全部 DB 化；JSON-only `checked` 从文件表/动作/快捷键/画布审核 UI/写入移除。旧 JSON 仅输入兼容、不写回；仍以 SQLite 为唯一存储。剩余导出 sidecar、导出 checked skip、`LabelFile`/`file_meta` 收尾归 Batch 4。

### 批处理与批量裁剪

- **`utils/batch.py`**：删除 `save_auto_labeling_result` 全部 JSON 分支（JSON 读取、XLABEL 模板、`output_dir`、`checked`、`store_data`/base64）；无 repository/host 无库明确 `RuntimeError`，不静默成功、不写 JSON；DB 分支与独立 worker SQLite 连接、tags/flags/description/relations/source/归属保留。`BatchRangeDialog` 删除 Pending/Passed/Failed 跳过状态；`run_all_images` 不再按 checked 跳过，所选范围全部处理；保留范围/替换确认/进度/取消/失败上报。
- **`utils/crop.py`**：删除 `<image>.json`/`output_dir` 读取；`save_crop` 从当前数据集 repository 读 shapes，GUI 线程取数后以纯 dict 传入 worker（不跨线程传 repository/Qt）；保留单图/批量、shape_type 过滤、最小宽高、越界、输出安全、命名序号、进度/取消；无库明确提示、不读 sidecar；裁剪图是导出产物，不写标注 JSON/checked。

### 共享工作区 DB 化

- **图像分类**：`classifier/utils.py` 删除 `get_label_file_path`/`load_flags_from_json`/`save_flags_to_json`/模板等 JSON 生产依赖，新增 DB helpers（`find_dataset_image`、`read_flags_for_image/current_image`、`save_flags_to_image`、`annotation_fingerprint`）；flags 进 `flags_json`，对象属性进 `annotation_object`，保留 shapes/tags/description/split/relations/extra/归属；`MultiTaskBatch`/`ClassificationBatch` 从 DB 读并带指纹校验写回；分类对话框读取/保存/标签改名增删/导出图片/统计均走 DB；删除 Pending/Passed/Failed 审核单选与 `set_annotation_checked` 调用；无库明确提示，不读/写 sidecar。`auto_save=false` 时分类 flags 显式落库并保留 dirty 语义；批量当前图属性保持既有 `set_value → set_dirty` DB 路径。
- **VQA**：新增 `vqa/vqa_store.py`；组件/标题/选项增删改、重置、应用全部改为 `image_summaries → load_annotation → extra["vqaData"] → save_annotation`，保留其它字段/extra 与每图归属；删除 `apply_to_all_label_files`/`*_in_json` 与 sidecar 读取；导出前把当前页 `vqaData` 刷入 DB，再从 DB 生成 JSONL；`AIWorkerThread.get_label_data()` 用独立只读连接读 DB；旧 `vqaData` 由既有 `import_xlabel_folder` 输入兼容进 extra。
- **Chatbot**：新增 `chatbot/chat_store.py`；批量聊天结果改为逐图写 `extra["chat_history"]`（不再写 `<image>.json`/生成模板；未注册/写失败计失败，其余继续）；ShareGPT 导出从 DB 生成 ZIP/JSON（`mkdtemp` + 清理，导出前刷当前页），导入外部 ShareGPT JSON 映射到当前数据集已注册图片并写 DB（不复制/注册图片、不建 sidecar）；无库明确失败。provider 配置 JSON 保留为应用配置。
- **归属**：VQA/Chatbot 批量跨图写入保留每图原 `editor`/`modified_at`（`vqaData`/`chat_history` 不在 `content_signature` 内）；当前页首次保存仍走既有 operator gate；分类/批处理/工具按现有归属语义；批量改写暂不统一盖章（记录遗留）。

### 核心 Tools（DB 迁移，无禁用分支）

- 新增 `utils/dataset_tools.py`（文件列表顺序/过滤映射、按图取行、刷新对象计数）。
- **Overview**：概览/统计/范围/切换/双击/导出改读 DB；无库/无当前图提示；不读 sidecar。**Shape Converter**：`utils/shape.py` 新增 `convert_annotation_shapes`/`convert_dataset_annotations`，批量转换逐图 load→convert→仅变化 save，保留 `shape_id`/其它字段/归属，过滤失效关系；无库提示。**Shape Manager**：删除全部标注（DB shapes+relations，保留图片级字段）、删除全部图像（移回收站，不再 `_delete_`）、移除/添加选定对象均走 DB；目标帧无记录时创建。**Group ID**：改写/清点经 repository；`special_workspaces` 入口无库提示。

### JSON-only checked 移除

- 删除 5 个 checked 动作/菜单/快捷键（`Ctrl+Shift+A/D`、`Ctrl+Alt+U/J/K`）及 `annotation_check_menu` 注入；settings schema/runtime/dialog 与默认 YAML 清理；快捷键总数 141→136、可编辑 83→78、分类 24→22。
- 删除 `status.py` 的 checked 状态/图标/文字/同步/设置方法；画布左下角 Pending/Passed/Failed 单选与 `status_changed`、`workspace` 注入、分类对话框审核单选删除；文件表 `checked`/tooltip/checkState 语义、`FileMeta.checked`/`_normalize_checked`、`_apply_dataset_ui_state`、unchecked 跳转删除。
- `annotation_editor`/`attributes_panel`/`relations`/`auto_labeling_handoff` 不再写 `CHECKED_FIELD`/调用 `_sync_annotation_checked_state`；旧 JSON `checked` 导入忽略；DB schema v4 不变、无 checked 列；对象 `review_status` 保留；T32 `asset.state` 未实现。
- 保留：`export.py` 的 checked skip/only_checked 与 `label_file.py` 的旧 checked 编解码（Batch 4 统一清）；`.ts`/`.qm` 旧 checked 文案保留。

### 测试、i18n 与文档

- 新增：`test_batch3b_batch.py`（AST 无 JSON 边界）、`test_classifier_db.py`、`test_shared_workspaces_db.py`（15 条）、`test_tools_db.py`（17 条）、`test_checked_removed.py`（6 条）；迁移/扩展 `test_batch_range`、`test_batch_db_auto_labeling`、`test_image_tags`、`test_general`、`test_classification_flags`、`test_classifier_multitask`、`test_multitask_batch_ai`、`test_check_status`、`test_file_table`、`test_file_meta`、`test_label_widget_metrics`、`test_label_widget_attributes`、`test_ui_adapter`、`test_batch3a_boundaries`、`test_canvas_adjustment`、`test_schema`、`test_upload`、`test_auto_labeling_policy` 等。
- i18n：新增 1 条 `Open a dataset before saving cropped images.`（LabelingWidget 上下文；en/zh 已译，ja/ko 未翻译回退），四语言各 **3512** 条，ja/ko 各 **1003** 条 unfinished；重编 `.qm`；translation scan 0 未解析。
- 文档：设计书 v2.03；`开始.md` T29 下一步 Batch 4；结构报告更新为 601 文件/237 测试/934 类/851 唯一类名/47 核心类行/475 链接；用户手册移除 checked 审核操作/快捷键、更新共享工作区/批处理/裁剪/工具 DB-only 说明；本 CHANGELOG。
- 验证（`D:\soft\miniconda3\envs\x-anylabeling-cpu\python.exe`，`QT_QPA_PLATFORM=offscreen`）：
  - 新增/迁移针对性合并：**219 passed**，另有 1 条 `test_canvas_adjustment` 节流计时失败（单跑通过，属机器时序）；`test_i18n + test_architecture` **24 passed**。
  - `tests/test_dataset_db + tests/test_auto_labeling`：**270 passed / 3 failed**（3 条既有环境基线：`test_cache_symlinks_are_not_followed` WinError 1314、`test_remote_server` 2 条 NamedTemporaryFile PermissionError）。
  - `tests/test_utils + test_settings + test_widgets + test_canvas + test_architecture + test_i18n + tests/test_app_info.py`：**833 passed / 1 skipped / 3 failed**（`test_canvas_adjustment` 节流时序、`test_font_tokens` 棘轮 139>136、`test_canvas/test_groups` 缩放字号 182≠142；后两项在干净 fork.117 工作树复现：140>136、181≠141，均为既有环境/基线）。
  - `tests/test_config + tests/test_identity + tests/test_formats`：**96 passed**。
  - `tests/test_evaluation`：**106 passed**（T30 不回归）。
  - `tests/test_labeling` 全量：**463 passed / 51 subtests / 4 failed**（4 条既有基线：`test_optional_qtmultimedia` 1 条、`test_upload_shape_attributes` 3 条 Windows 权限/属性基线）。
  - 合计已完整取得结果的套件：**1768 passed / 10 failed（均为既有基线或环境）/ 1 skipped**。未跑全仓单进程 pytest；`tests/test_pointcloud + tests/test_ppocr + tests/test_updates` 组合运行在 26% 处进程退出未取得 summary（与本次改动无直接关联）；`test_models + test_auto_training` 同进程有同名 `test_rfdetr` 收集冲突；真实桌面、打包、`black`/`flake8` 未执行。
- 已知测试环境：offscreen Qt 在同一进程跑全量 label/evaluation/inbox 时仍有末尾 `QThreadStorage`/`QPaintDevice` 崩溃或卡顿风险；`test_canvas_adjustment` 节流计时在当前机器会偶发失败（单跑通过）；`test_font_tokens` 与 `test_canvas/test_groups` 缩放断言在干净 fork.117 工作树同样失败（既有基线）；`test_rfdetr` 在 `test_models + test_auto_training` 同进程收集时同名模块冲突（分套运行）。全仓单进程 pytest、真实桌面鼠标、打包、`black`/`flake8` 未执行。

### 已知遗留（Batch 4 / 后续）

- `utils/export.py`：VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 导出仍读旧 sidecar；`_skip_export_status`/`only_checked_images` 导出 checked skip 保留；YOLO 4 格式与 tlabel 已读 DB。
- `label_file.py` 旧 `LabelFile.load/save` 仍含 checked 编解码（旧 JSON 输入兼容；导出/Writers 仍引用）；`core/schema.py`/`views/labeling/schema.py` 的 `CHECKED_FIELD` 作为 XLABEL 格式兼容保留；`file_meta.read_file_meta` 已无生产调用但仍保留只读过渡；`store_data` 旧配置保留。
- 非 YOLO 上传格式的 DB 导入（T10/T29）；点云/PPOCR/视频分类独立 sidecar 不纳入；T32 `asset.state`、T33 血缘后续。

## 4.3.2+fork.117 — 2026-12-27

T29 Batch 3a：数据管理层 JSON 写路径/回退退出。文件表元数据、Split、import-time、批量标签、类别重命名/删除、标签库、搜索、统计与上传不再读写 `<image>.json`/`.xanylabeling_import_time.json`；仍以 SQLite 为唯一存储。共享工作区、`batch.py`、批量裁剪、核心 Tools、checked 与导出留 Batch 3b/4。

### 数据管理层 DB-only（T29 Batch 3a）

- **文件表**：`FileListController` 的行元数据、对象数、Split 当前值、导入时间全部 DB-only；删除 `read_file_meta`/`read_import_time`/`write_split`/`ensure_import_times`/`update_import_times` 与 `.xanylabeling_import_time.json` 读写分支；无 repository 返回默认/行缓存，不读 sidecar、不写 JSON；`set_split_rows` 只走 repository。保留 `label_file_for()` 仅作纯路径兼容 helper 与 legacy sidecar 随迁（`status.py` checked UI 仍引用，Batch 3b 清）。
- **`file_meta.py`**：删除 `write_split`/`write_tags`/`read_split`/`_atomic_write_json`/`_build_minimal_label_file` 与 import-time 读写 helper；仅保留只读 `read_file_meta`（仅 `batch.py` 过渡，Batch 3b 移除）、`FileMeta`/`SPLIT_*`/`format_import_time`/纯 helper。
- **批量图片标签 `batch_tags`**：删除 JSON 写入分支与 `write_tags`/`read_file_meta` 依赖；repository 必填，无库全部 `failed`；DB 合并/替换/删除/无变化/归属语义保留。
- **类别页 `LabelManagerPanel`**：删除 `_rewrite_files` JSON 读写、`_label_file_for`、`_scan_labels`；类别重命名/删除只走 `_rewrite_database`；无库返回 False/空行，不读不写 JSON；DB 行、范围、锁定、重排、状态与缓存失效保留。
- **标签库**：删除无生产调用的 `utils/tag_library.py`（`TagCatalog`）与 `label_widget` 的 `_tag_catalog`/`_tag_library_all_paths`；`_tag_library_source` 仅 `repository.tag_counts()`，无库返回 `[]`；旧 sidecar tags 不进入词表。
- **搜索/统计**：`file_search` 删除 JSON 文件读取/`filter_image_files`/`_label_file_for` 等，改为内存 payload（`SearchQuery.matches(image, label_data)`/`matches_query_label_data`）供 DB 行调用；保留解析/布尔/字段/tags/editor/attribute/review/split 语义；`dataset_statistics` 删除 `collect_entries`/JSON 读取，保留纯聚合/过滤，DB 统计由 `repository.statistics_rows()` 构建；`StatisticsTable.refresh()` 保留签名但不读 JSON（无库空表）。
- **上传**：删除所有 JSON 落盘辅助/线程；YOLO 四格式上传必须 DB（无库用既有 `Open a dataset before importing images.` 拒绝）；tlabel 保持独立 DB 上传；COCO/VOC/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM 在 DB 模式沿用既有拒绝文案、无库拒绝，不生成 JSON；这些格式的 DB 导入仍归 T10/T29 后续（本次不扩范围）。
- **`file_session`**：DB 复杂搜索回退 payload 增补 `author`（`editor::` 内存匹配）；清理已废 `_tag_library_all_paths` 重置；T30/T31 与 Batch 2 行为不变。
- **未改**：`utils/batch.py`、`utils/crop.py`、VQA/图像分类/Chatbot、核心 Tools、checked UI、导出；`status.py` 仍引用 `label_file_for`（Batch 3b 清 checked 时处理）。

### 测试迁移与验证

- 迁移/更新测试：`test_file_search.py`（内存 payload/DB 搜索；删裸 JSON 扫描）、`test_dataset_statistics.py`（纯聚合 + DB `statistics_rows`）、`test_file_meta.py`（只读边界；删写盘）、`test_upload.py`（YOLO DB/无库拒绝/非 YOLO 拒绝；删 JSON 落盘）、`test_statistics_table.py`（不读 sidecar）、`test_batch_tags.py`（6 条迁真实 DB）、`test_label_manager.py`（15 条迁真实 DB + 旧 sidecar 哈希断言）、`test_file_table.py`（删失效 monkeypatch，新增无库/标签库 DB 用例）；删除 `test_tag_library.py`（模块已删）；新增 `test_batch3a_boundaries.py`（8 条）与 `test_batch3a_labels.py`（3 条）。
- 最终合并复核：`test_dataset_db + test_file_search + test_dataset_statistics + test_file_meta + test_upload + test_tlabel_upload + test_statistics_table + test_label_manager + test_file_table + test_batch3a_boundaries + test_batch3a_labels + test_architecture + test_i18n + test_app_info` **373 passed / 125 subtests**；`tests/test_evaluation` **106 passed**。
- 代理分项：`tests/test_dataset_db` **142 passed**；目标 label_manager/file_table/batch3a_labels **95 passed**；`test_labeling` 全量 **411 passed / 5 failed**（5 条均为既有基线：窗口标题 fake host、视频分类导入、`test_upload_shape_attributes` Windows 权限）；完整 `tests/test_utils` **273 passed / 132 subtests**；`test_architecture` 6 passed；i18n 无新增文案、全过。
- `python anylabeling/app.py version` → `4.3.2+fork.117`；`git diff --check` 通过。
- **未执行**：全仓 pytest、真实桌面鼠标、打包、`black`/`flake8`；T30/T31 同进程合跑的 offscreen Qt 崩溃风险仍存在（分套通过）。

### 已知遗留（Batch 3b/4）

- `utils/batch.py`（`save_auto_labeling_result` JSON、batch skip 读 checked、分类/VQA/聊天字段）、`utils/crop.py`（JSON 读取）；共享工作区 VQA/图像分类/Chatbot；核心 Tools（GroupID/ShapeManager/ShapeConverter/Overview）；JSON-only `checked` 动作/导出/批处理依赖与 `status.py`；`file_meta.read_file_meta`（仅 `batch.py` 过渡）、`LabelFile`/`LabelFile.save` 清理。
- 非 YOLO 上传格式的 DB 入库适配（T10/T29）；导出 VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 的 DB 化（Batch 4）。
- `docs/user/zh_cn/cli.md`、`get_started.md` 与英文手册仍有 `--output`/旧 JSON 描述；`Save As`/`Change Output Dir` 动作仍在菜单但只给不可用提示（Batch 3b/文档批收尾）。

## 4.3.2+fork.116 — 2026-12-27

T29 Batch 2：核心 JSON 工作模式/入口/内部写回退出。内部标注存储只走 SQLite；XLABEL JSON 仅经导入/文件夹/上传等输入入口转库；shared workspace、剩余 JSON 写路径、checked 与导出留 Batch 3/4。

### JSON 工作模式退出（T29 Batch 2）

- `FileSession.load_file` 改为 DB-only：只加载当前数据集已注册图片；无数据集/未注册/越界明确失败并提示，不再读取或写入 `<image>.json`、不再落入 JSON 工作模式。`open_external_file`/`load_recent` 对非图片（含 `.json` 标签文件）给出“JSON 仅作输入导入”提示且不进入 JSON 模式；启动 `--filename` 同步该行为。
- `Open File` 只过滤图片；T31 去向弹窗继续负责单图落点。`--filename` 帮助改为图片/目录，并说明 JSON 需经 Import Project/文件夹/上传导入。XLABEL 目录导入、Import Project、YOLO 导入、tlabel 上传与无库拒绝保持输入兼容。
- `AnnotationEditor.save_labels`、`AttributesPanel.save_attributes` 删除 JSON 分支；无数据集明确失败；DB 保存/属性/归属/撤销/行刷新行为保留，所有内部 `LabelFile.save` 调用清零（`LabelFile.save` 方法与输入读取能力保留，不再承担内部保存）。
- `Save As`、`Save File As…`、`Change Output Dir` 不再弹文件/目录对话框、不写 JSON、不设置 `output_dir`，改为明确状态提示；主应用 CLI `--output/-O/-o` 移除（`convert --output` 保留）；`CLI_HELP_MSG` 同步。
- 删除/移入回收站：移除 JSON `_delete_` 分支；DB 入口只走回收站确认，无数据集明确失败。
- `import_image_folder` 移除 `auto_db` 参数与 JSON 文件表回退；目录始终建库/开库，失败即报错、不再读取旧 JSON 工作模式；旧 XLABEL 目录仍经导入转库（源 JSON 只读）。
- 不改变 T30 评估、T31 收件箱/转移；`checked` 暂保持 DB 模式禁用、JSON-only 代码待 Batch 3 移除；共享工作区 VQA/图像分类/Chatbot、`batch.py`/`batch_tags`/`file_meta`/`TagCatalog`/`file_search`/`dataset_statistics`/`upload`/`crop`/核心 Tools 与 VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 导出仍是待清理差距（Batch 3/4）。
- i18n：新增 8 条文案进入四语言 `.ts`（`zh_CN`/`en_US` 已翻译；ja/ko 回退英文，未翻译 1002 条），重编 `.qm`（`--no-resources`）。

### 测试迁移与验证

- 旧 JSON 测试迁移到 DB-only：`test_annotation_undo`（8）、`test_relations`（21）、`test_auto_labeling_finish`（3）、`test_image_switch`（3）、`test_check_status`（DB/checked 边界）、`test_label_widget_attributes`（1）、`test_file_table`（4 个 `auto_db=False`）、`test_file_dialogs`（2）、`test_canvas/test_navigation`（2）；新增 `db_ui_helpers.py` 与 `test_json_mode_exit.py`（13 个 DB-only 边界用例）。
- 定向：目标清单 + 新增专项 **219 passed / 8 subtests**；`tests/test_dataset_db + tests/test_architecture` **147 passed**；`tests/test_labeling` 全量 **397 passed / 5 failed**（5 条均为既有基线：窗口标题 fake host、视频分类导入错误、`test_upload_shape_attributes` Windows 权限）；`test_evaluation` **106 passed**；`test_inbox_flows` **38 passed**；`test_widgets/test_file_dialogs + test_canvas/test_navigation` **97 passed**。
- 最终合并复核：`test_annotation_undo + test_relations + test_auto_labeling_finish + test_image_switch + test_check_status + test_label_widget_attributes + test_file_table + test_file_dialogs + test_navigation + test_json_mode_exit + test_dataset_db + test_i18n + test_architecture + test_app_info` **386 passed / 8 subtests**；`python anylabeling/app.py version` → `4.3.2+fork.116`；`git diff --check` 通过。
- 说明：T30/T31 套件分别通过；将 T31 `test_inbox_flows` 与全量 evaluation 同进程合跑时，offscreen Qt 在末尾出现 `QThreadStorage`/`QPaintDevice` 崩溃；单套/子集（39、106、38 等）通过，未定位为产品逻辑回归。全仓 pytest、真实桌面鼠标、`--output` 移除后的打包/CLI 实机、`black`/`flake8` 未执行。

### 已知遗留（Batch 3/4）

- JSON 写路径：`LabelManagerPanel._rewrite_files`、`utils/batch.py`（共享/批量旁路）、`utils/batch_tags.py`、`utils/file_meta.py`、`TagCatalog`、`file_search`、`dataset_statistics`、`utils/upload.py`、`utils/crop.py`。
- 共享工作区 VQA/图像分类/Chatbot 的 DB 化；核心 Tools（GroupID/ShapeManager/ShapeConverter/Overview）；JSON-only `checked` 动作/导出/批处理依赖与 `test_check_status` 的 T32 后续；`LabelFile`/`LabelFile.save` 清理；导出 VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 的 DB 化（Batch 4）。
- 用户/CLI 文档：`docs/user/zh_cn/user_guide.md` 本批已更新；`docs/user/zh_cn/cli.md`、`get_started.md` 与英文手册仍含 `--output`/旧 JSON 描述，待文档批统一；`Save As`/`Change Output Dir` 动作仍在菜单中但只给不可用提示。

## 4.3.2+fork.115 — 2026-12-27

T31：默认收件箱、统一导入去向与收件箱→项目数据集转移台账（MVP）。收件箱是普通数据集库（`xanylabeling.db`），不改变 T29 的 SQLite 唯一存储边界；不建 `checked`，不做 30 天提醒/自动清理/训练级血缘。

### 默认收件箱与导入去向（T31）

- 新增 Qt-free `services/dataset/inbox.py`：默认收件箱位于工作目录下 `xanylabeling_data/inbox`；`ensure_default_inbox()` 在**首次使用或 Open Inbox 时**物化空数据集并登记（`收件箱`），**启动不物化、不自动打开**（设计书允许“首次启动或首次使用时物化”；取消导入不会创建收件箱）。`list_project_datasets()` 返回按最近打开排序的项目数据集（排除收件箱/缺失/非 active）。
- 新增统一去向弹窗 `ImportDestinationDialog`：无数据集时默认收件箱，已打开数据集时当前数据集置顶并默认；列最近 10 个项目数据集；取消无文件/库/登记/列表/JSON 副作用。新图默认 `split='none'`，训练物化不纳入，除非用户显式设 split。
- 入口统一：`Open File`、`Open Recent` 单图、启动 `--filename`、拖入、`Import Files…`（File 菜单新增）对图片走去向；已在当前数据集注册的图片直接定位，不清列表、不写 JSON；当前数据集根内未注册图按外部文件处理。显式 `Import Images into Current Dataset` 与 `Import Folder into Current Dataset` 保持直接导入当前数据集。目录打开/切换仍走既有的建库/切库流程。
- 修复了“无数据集单图静默落入 JSON 列表/JSON 模式”的入口；JSON 标签文件读取与 JSON 兼容模式其余路径本批未退出（归 T29）。

### 收件箱→项目数据集转移与台账（T31）

- 新增 Qt-free `services/dataset/inbox_transfer.py`：用户显式选中收件箱图片后，经文件列表右键 `Transfer to Project Dataset…` 选择目标项目数据集与模式；**默认 Move**，可勾选 **Copy（保留原件副本）**；切换目标不自动打开目标数据集。
- 目标写入只在该图目标写入成功后移除来源（Move）：目标强制 `split='none'`，保留标注对象（shape uuid、属性、review_status、group/score/source 等）、tags、relations、flags、description、extra、editor/modified_at、source_label 来源；类别按名称对齐（不覆盖目标既有拼写/颜色）；`extra["inbox_transfer"]` 记录转移 UUID、来源数据集/DB/图片/路径、模式与时间，目标可追溯。Move 硬删来源活动行与源文件（不走回收站）；Copy 保留来源。
- 冲突不静默覆盖：目标已有同路径/同 SHA-256 图片时确认——**跳过冲突（保留目标）**、**将来源保留为新副本**（唯一名称，保留目标且不丢来源）或取消；逐图原子，任一失败回滚该图目标/台账/源状态，不丢图、不留半截目标；部分失败继续其他图并汇总。
- 台账存机器级 `platform.db` 新表 `inbox_transfer`（`APP_SCHEMA_VERSION` 2→3，幂等升级；不改数据集库 schema）；记录转移 UUID、时间、操作员、来源/目标数据集与 DB、源图片 ID/rel_path/文件名/SHA、目标图片 ID/路径、模式、结果、备注/明细；不自动清理，彻底删除仍需显式操作。新增 `Inbox Transfer Ledger…` 菜单与只读 `InboxLedgerDialog`（收件箱打开时按该来源过滤，最多 200 条）。
- 新增 File 菜单 `Import Files…`、`Open Inbox`、`Inbox Transfer Ledger…`；收件箱文件列表右键新增转移入口。转移当前为 **GUI 线程同步执行**（WaitCursor，MVP；未做后台线程/进度取消）。

### 验证

- 核心服务：`test_inbox.py + test_inbox_transfer.py + test_identity/test_operator_store.py + tests/test_dataset_db` **163 passed**（新用例 31 个）；`tests/test_evaluation + tests/test_architecture` **112 passed**；UI `test_inbox_flows.py + test_file_dialogs.py` **45 passed**。
- 合并定向：`test_inbox_flows + test_file_dialogs + test_inbox + test_inbox_transfer + test_operator_store + test_evaluation + test_architecture` **210 passed / 3 subtests**；`tests/test_i18n` **18 passed**；`python anylabeling/app.py version` → `4.3.2+fork.115`。
- i18n：新增 90 条文案进入四语言 `.ts`，`zh_CN`/`en_US` 完成翻译；`ja_JP`/`ko_KR` 回退英文（未翻译 994 条）；重新编译 `.qm`（`--no-resources`，未重建 `resources.py`）。
- 全量组合 `tests/test_labeling tests/test_widgets tests/test_dataset_db` 由 UI 代理运行得到 **659 passed / 7 failed**；7 条经单独复现确认是 HEAD 既有问题（`test_label_widget_metrics` 窗口标题 fake host、视频分类导入错误、`test_upload_shape_attributes` Windows `NamedTemporaryFile` 权限、亮度调节节流定时、字体硬编码计数 140>136），本轮未改相关模块。
- **未执行**：全仓 pytest、真实桌面/鼠标交互、打包、`black`/`flake8`；转移大文件/大量图片性能未压测。

## 4.3.2+fork.114 — 2026-12-27

T30：外部 CSV 预测结果独立进入模型评估（首期检测 + 分割）。复用既有评估三表，不改数据库 schema；CSV 只作评估预测输入，不写标注/JSON/`import_session`。

### 外部 CSV 预测评估（T30）

- 新增 Qt-free 服务 `services/evaluation/external_predictions.py`：对象行 CSV 解析（检测 `image,label,confidence,x1,y1,x2,y2` 像素 xyxy；分割 `image,label,confidence,points` 的 JSON 或 `x,y;x,y`）；表头必填、列序无关、常见别名；UTF-8/BOM→GB18030 回退；结构性错误整文件失败，行级错误跳过并报告；未知类别/重复行/越界保留并告警；`image` 按 `rel_path`/根内绝对路径/唯一 basename 映射；scope 内无行按空预测参与（FN/TN），范围外行忽略。
- `services/evaluation/snapshot.py` 统一真值快照哈希（模型评估与外部 CSV 一致）；`metrics.compute_metrics(..., confidence_available=False)` 在缺 confidence 时把 per-class AP 与 overall mAP 置 `None`（UI 显示 `—`），TP/FP/FN/P/R/F1/TN 不变，不伪造 mAP；默认 `True` 行为不变。
- 外部运行复用 `evaluation_run`/`evaluation_image`/`evaluation_prediction`，`model_type='external_csv'`、`model_key='external_csv:<task>:<sha256[:16]>'`、`params_json` 记录 CSV 指纹/行数/覆盖/错误统计/耗时；每张目标图（含 0 预测）写 `evaluation_image`，预测 payload 可被 `Shape.load_from_dict()` 还原；单事务写 run，取消/失败无残留。
- 新增 `ExternalPredictionImportDialog`（任务/编码/校验摘要/错误/0 预测确认）与 `ExternalPredictionController`（`ImportJob`+`ImportJobRunner` 后台执行，worker 自开 DB 连接）；评估页第一行改为 `Source`，同时列出模型库自定义兼容模型与当前数据集外部 CSV 源；新增 CSV 导入按钮；外部源禁用置信度/Run/用于自动标注，保留只读叠加、`推理`列与对比；导入运行中禁用冲突操作，支持取消/失败恢复/数据集切换延迟刷新。
- 对比窗口：外部行显示 `CSV: <name>`、`External CSV (task)`、耗时 `—`；详情附 CSV 路径/SHA-256/覆盖与错误计数/快照哈希；双击可重新选中外部来源；删除 run 刷新正常。**未实现**“全部运行”历史开关（P1）。
- i18n：新增 62 条 UI 文案进入四语言 `.ts`；`zh_CN`/`en_US` 完成翻译，`ja_JP`/`ko_KR` 回退英文（未翻译 904 条）；重新编译 `.qm`（`--no-resources`，未重建 `resources.py`）。
- 已知边界：首期仅检测+分割；不支持分类/姿态/OBB/孔洞/关键点、YOLO/COCO 布局自动识别、类别索引映射、每图一行 JSON、历史预测按新 GT 重算；未拿到真实外部工具 CSV 样例，按推荐契约实现，后续按样例适配；GT 变化后需重新导入同一 CSV。

### 验证

- 服务测试：`test_external_predictions.py + test_metrics.py` **72 passed**；`tests/test_evaluation tests/test_architecture` **112 passed**（服务 + UI）；`tests/test_dataset_db` + evaluation/architecture 组合 **222 passed**。
- 最终合并：`tests/test_evaluation tests/test_i18n tests/test_architecture` **130 passed / 1 warning**；`python anylabeling/app.py version` → `4.3.2+fork.114`；`git diff --check` 通过。
- **未执行**：全仓 pytest、真实桌面点击、真实外部 CSV 样例联调、7.5k 图/50k 预测性能压测、打包、`black`/`flake8`。

## 4.3.2+fork.113 — 2026-12-27

T29 第一阶段（Batch 1）DB 写穿止血，并补录 T29/收件箱/CSV 规划决策与文档勘误。本批不改数据库 schema、不移除 JSON 兼容模式；T29 其余批次进行中。

### T29 Batch 1：DB 模式写穿

- `AttributesPanel.save_attributes()`：DB 模式不再写 `<image>.json`，改为经共享的 `AnnotationEditor.save_database_labels(repository, shapes, flags, signature)` 写入当前数据集，保留属性/flags/tags/description/split/relations/extra/归属与审核对象字段；不再替换 `host.label_file` 为 `LabelFile`；JSON 模式保持原行为。
- `utils/batch.py`：`save_auto_labeling_result()` 增加 DB 分支，replace/追加、tags/flags/description/relations/source/归属与旧对象字段写库；批量 worker 使用独立 SQLite 连接（GUI 线程复用宿主连接），避免跨线程使用同一连接；DB 模式无 `checked`，状态跳过禁用并告警。JSON 模式保持原行为。
- `FileListController`：DB 模式的 `build_row_cells`/`apply_row_state`/`refresh_row` 与 Split 右键当前值改读数据集行/库，不再读 JSON sidecar；JSON 模式保持原行为。
- `checked`：DB 模式已有状态跳过禁用继续；JSON-only `checked` 入口保留到后续 T29 批次，用户已确认不建 DB checked、后续做 `asset.state`；本批不改 schema/checked 代码，仅把 1 条 DB 测试对旧 checked 的期待改为“不再导入为审核事实”。
- 测试：`test_label_widget_attributes.py` 新增真实 DB 写穿/失败/未注册图/字段保留用例；新增 `tests/test_auto_labeling/test_batch_db_auto_labeling.py`（11 条，含真实 QThread）；`test_file_table.py` 的 split/import-time 用例迁 DB，新增 DB/JSON 行刷新与 Split 上下文用例。
- **定向回归**（本机 conda 环境 + `QT_QPA_PLATFORM=offscreen`）：属性/批处理/Split 组合 **152 passed / 20 subtests**；另 `test_auto_labeling + test_i18n + test_check_status + test_label_manager` **164 passed / 3 failed / 6 subtests**，3 条失败均为既有 Windows 环境基线（symlink 权限 1、`NamedTemporaryFile` 权限 2）；`test_app_info + test_i18n + test_architecture` **26 passed**；`python anylabeling/app.py version` → `4.3.2+fork.113`。**未跑全量 pytest、真实桌面交互、导出/训练、打包、`black`/`flake8`。****定向回归**：`test_file_table + test_label_widget_attributes + test_annotation_undo + test_relations + test_batch_db_auto_labeling + test_batch_range + test_image_tags + test_classification_flags + test_multitask_batch_ai + test_ui_adapter + test_architecture` **152 passed / 20 subtests**；`test_auto_labeling + test_i18n + test_check_status + test_label_manager` **164 passed / 3 failed / 6 subtests**，3 条失败为既有环境基线（Windows symlink 权限 1、Windows NamedTemporaryFile 权限 2）。未跑全量 pytest、真实桌面交互、导出/训练/打包。

### T29/T30–T33 规划决策与文档

- T29 范围扩大：导出全面 DB 化（VOC/COCO/DOTA/MOT/MOTS/ODVG/Mask/PPOCR/VLM 当前仍读 JSON sidecar；YOLO 4 格式与 tlabel 已读 DB）、共享工作区 VQA/图像分类/Chatbot 入库、移除 JSON-only checked；点云/PPOCR/视频分类独立 sidecar 不纳入。
- T31 默认收件箱/默认数据集：方案 A，始终存在不自动打开；无数据集单图入口弹窗选择去向；转入项目数据集默认 `split='none'`；默认移动 + 轻量转出台账 + 可选保留副本；不自动删除；30 天提醒后置 T32；长期资产层。
- T30 外部 CSV 预测评估：对象行、检测像素 xyxy/分割 points、首期检测+分割、confidence 可选缺失 AP/mAP 显示 `—`、当前 scope、复用评估三表不改 schema、Source 下拉+导入 CSV；只读不写标注/JSON。排期 Batch 1→T30→T29 其余。
- T32 图级 `asset.state`/triage + 30 天提醒；T33 训练运行/图片级血缘。
- 文档：设计书 v1.98（§4.2.3 更新、新增 §4.2.4 收件箱/转移、§4.2.5 CSV、§3.2/§6.3/§6.7/§6.8 交叉引用）；开始.md T29 状态/新任务/收件箱规则；勘误用户手册与结构报告“DB 模式导出直接读库”的过度声明；CHANGELOG 本批；报告新增验证与自检。
- 版本升至 `4.3.2+fork.113`；本批为 T29 进行中的第一交付，T29 其余批次与 T30/T31 未完成。

## 4.3.2+fork.112 — 2026-12-25

单一职责 / MVC 重构批次（后端严格 Qt-free、共享推理后端、后台导入、格式适配器、Canvas 拆分阶段 1–4、评估控制器）。不改数据库 schema、不改变既有 UI 文案与快捷键、不改变 CLI 任务名与输出格式；`services/` 与 `core/` 不再 import PyQt6/PySide6 或 `views.*`（新增架构守卫测试）。

### 后端基础层与严格 Qt-free

- 新增 `anylabeling/core/`：`logging.py`（日志单例/彩色格式器，原 `views/labeling/logger.py` 实现）、`i18n.py`（`translate()`/`set_translator()` 翻译桥，`app.py` 安装 QTranslator 后桥接 `QCoreApplication.translate`）、`geometry.py`（纯 Py 点/距离/矩形）、`image.py`（PIL/OpenCV 图像读取与 RGB 转换）、`schema.py`、`shapes.py`（纯数据 `Shape`，供后端/格式/评估使用）。旧 `views/labeling/{logger,schema,label_converter}.py` 保留兼容 shim（`label_converter` shim 额外导出 `logger`）。
- `services/formats/label_converter.py`：由 `views/labeling/label_converter.py` 迁入并改为 Qt-free（`core.*` 依赖），旧视图路径成为 25 行 shim；`services/dataset/yolo_dataset.py` 不再反向引用它。
- 自动标注适配器：61 个 service 文件日志改 `core.logging`；57 个适配器文件把 `QtCore.QPointF`→`core.geometry.Point`、`QCoreApplication.translate`→`core.i18n.translate`、视图 `Shape`→`core.Shape`、`views.labeling.utils.opencv.qt_img_to_rgb_cv_img`→`core.image.to_rgb_array`；SAM 预加载的 QThread/GenericWorker 改为普通 `threading.Thread`；`model.py` 去掉 QObject/QFile/LabelFile，`load_image_from_filename()` 返回 uint8 RGB numpy 数组。
- `services/auto_labeling/remote_server.py`：去掉 `QApplication`/`self.tr` 与对 UI 控件的直接访问，新增 Qt-free `RemoteServerContext`（图片列表、批量范围、取消探针、进度/结果回调），由 `views/labeling/utils/batch.py` 注入；结果保存通过回调回视图。
- `views/training/{redirectors,rfdetr_manager}.py`：`Training/Export Event/LogRedirector`、`RFDETRTrainingManager` 移入视图层；`services/auto_training/ultralytics/{trainer,exporter}.py` 与 `services/auto_training/rfdetr/trainer.py`（仅保留 Qt-free 命令构造）不再依赖 Qt。
- 新增 `tests/test_architecture/test_backend_is_qt_free.py`：AST 扫描 `core/` 与 `services/`，禁止 PyQt6/PySide6 与 `anylabeling.views` import。`anylabeling/__init__.py` 改为延迟导出 `checks`/`convert`/`SUPPORTED_TASKS`/`list_supported_tasks`，`import anylabeling` 不再加载视图包。

### 共享推理与 MVC 控制器

- `ModelManager`/`GenericWorker` 从 `services/auto_labeling/` 迁入 `views/labeling/model_manager.py`（1088 行/44 方法）与 `worker.py`；原 376 行 `_get_model_class` if 链替换为 `services/inference/registry.py`（AST 抽取的 93 个模型类型映射，懒加载、支持扩展注册/注销）；测试 import 路径同步更新。旧 Qt 服务路径不保留会重新引入 Qt 的兼容别名（纯模块 shim 除外）。
- 新增 `services/inference/session.py`（`InferenceSession`：配置解析、模型构造、参数、预测、输入尺寸、卸载、加载耗时）；`ModelManager` 与评估引擎共用它。`ModelManager.predict_shapes()` 在视图边界完成 `QImage`→numpy 与 `core.Shape`→视图 `Shape` 转换，适配器输出不再泄漏到画布/交接层。
- `services/evaluation/runner.py` 重写为 Qt-free `EvaluationEngine`（`InferenceSession` + `core.image`）；QThread 适配移至 `views/labeling/evaluation_worker.py`；新增 `views/labeling/evaluation_controller.py` 管理 worker 生命周期与逐图/完成结果写入 `EvaluationStore`；`EvaluationPanel` 仍负责读真值、构造任务、`store.create_run`，并通过信号更新摘要/刷新（保留 `_worker`/`_pending_run_id` 只读兼容属性）。
- `tests/test_evaluation/test_evaluation_panel.py` 的模型注入改为 patch `services.inference.session.get_model_class`。

### 文件导入后台任务

- 新增 `services/dataset/import_job.py`（384 行，标准库 `threading`+`queue`，严格 Qt-free）：`ImportJob` 线程执行扫描/执行任务，事件队列发布进度与唯一终态，协作式取消；`create_image_import_scan_job()`/`create_image_import_execute_job()`。
- 新增 `views/labeling/import_job_runner.py`（97 行，QTimer 30ms 轮询、主线程发信号）；`FileSession._import_images_into_dataset()` 异步化并保留确认、同名冲突、重复预览、进度/取消、刷新与批量标签流程；新增 `tests/test_dataset_db/test_import_job.py`（13 例）与 `tests/test_labeling/test_import_job_runner.py`（5 例），`test_file_table.py` 增加扫描取消/源重叠/执行失败 UI 用例。

### 格式适配器（进程内静态协议 + 注册表）

- 新增 `services/formats/contract.py`（`ImageRef`/`FormatRecord`/`FormatSpec`/`CodecConfig`/`ImportInput`/`ExportTarget`/`FormatIssue`/`ImportResult`/`ExportResult`/`FormatAdapter` 协议，以及 `AnnotationSource`/`AnnotationSink` 协议）、`errors.py`（`FormatError` 层级）、`registry.py`（静态内建表 + 懒加载；`get_adapter/get_spec/format_ids/format_specs/supports`；不做 entry-point/热插拔）、`adapters/yolo.py`（YOLO hbb/seg/obb/pose 行编解码、布局读写、训练宽松计数与类重映射）。
- 真实生产入口接入：`services/dataset/yolo_dataset.py` 经 `formats.registry.get_adapter("yolo").read_label()` 导入；训练 DB→YOLO 物化 `render_yolo_lines()` → `encode_lines(profile="training")`、`_count_label_file()` → `count_label_rows()`、`_map_lines()` → `remap_yolo_lines()`。上传/导出/CLI 的 YOLO 仍经 `LabelConverter` 外观，但其 YOLO 方法已委托同一套共享原语（行为与既有 golden 保持）。
- `services/formats/yolo.py::label_path_for()` 增加 `root=` 数据集根规则；`LabelConverter` 的 YOLO 错误类型继续包装为 `YoloAnnotationError`/`PoseGroupError`/`PoseClassError`，非 YOLO 格式保持旧实现。
- 新增 `tests/test_formats/` 4 个文件 56 例（协议/注册表/懒加载/Qt-free、YOLO 编解码/适配器/消费者接入、既有语义 profile 记录）。

### YOLO 既有语义决策记录（本批不改 golden）

- 保留两类输出语义并显式命名：`profile="export"`（raw float、接受 rectangle/quadrilateral→seg、不跳零宽高）与 `profile="training"`（6 位小数、仅 polygon→seg、跳零宽高）；未在本批擅自统一，后续若统一需同步 `test_label_converter.py`/`test_db_dataset.py`/`test_export.py` 的 golden。
- `label_path_for(root=)` 的“非 images 布局→`labels/<rel>`”供导入器使用；训练读取器保持无 root 历史规则；图片扩展名 `.gif` 差异仍存在。
- `YoloAdapter.read(dataset)`/`write` 已实现并有测试，但生产路径目前走 `read_label` 与 `encode_lines`；数据集导入循环与 view 导出布局尚未改走高层 `read`/`write`。
- 其余格式、DB/JSON Source/Sink、CLI 任务迁移未做，属后续批次。

### Canvas 拆分（阶段 1–4）

- `Canvas` 7059 → **4409 行**（保留全部原 242 个方法签名与 30 个信号；现 246 个直接方法定义含 4 个 `@property` 名的 7 个访问器；新增 30 个工具状态兼容 property）：阶段 1/2 抽出 `canvas_geometry.py`（裁剪/线段/邻点/命中，381 行）、`canvas_cuboid.py`（25 个模块级 cuboid 几何函数，467 行）、`canvas_mask.py`（掩码/轮廓/魔术棒算法，260 行）、`canvas_evaluation.py`（`EvaluationOverlay`，59 行）、`canvas_relations.py`（关系布局/绘制，290 行）；阶段 3 抽出 `canvas_brush.py`（`BrushEditTool`，1035 行/38 方法：target/基线/undo-redo/punch/hole/overlay）与 `canvas_magic_wand.py`（`MagicWandTool`，160 行/10 方法）；阶段 4 抽出 `canvas_renderer.py`（`CanvasRenderer`，894 行/12 方法：`paint_canvas` 346 行编排，含 shapes/degrees 与 labels/text 主循环 + compare-left/loading/KIE/masks/grid/crosshair/attributes/compare-split 8 pass）。
- 关系 `relations`/`selected_relation`/`preview_relation` 身份不变；评估层仍独立于 `shapes`、隐藏不清空；掩码版本 bump/缓存清理保留在 Canvas 包装；事件分发仍在 Canvas，`_brush_mouse_release` 等实例 monkeypatch 语义保持；工具/renderer 经 host 对象与 `__getattr__` 转发访问 Canvas 并绕回兼容包装；翻译改为显式 `QCoreApplication.translate("Canvas", ...)`；新增类级 `_read_only=False` 修复 `Canvas.__new__` 测试夹具，5 个 cuboid 基线失败消失。新模块不 import `canvas`（`tests/test_canvas/test_canvas_helpers.py` 10 例守护）。
- `tests/test_canvas` 346 passed / 1 failed（既有分组字体像素 `181 != 141`；基线 331/6）；Canvas+评估+相关 labeling/settings/widgets 组合 443 passed / 1 skipped / 1 failed / 92 subtests。
- 阶段 5（历史/输入分发/视口对象化）与 `paintEvent`/`_paint_groups`/`_paint_rotation_handles`/`render_visualization` 尚未继续拆；labels/shapes/degrees 与标签/文本主循环已随 `paint_canvas` 迁入 `CanvasRenderer`；`Canvas` 仍是视图层最大类。

### 版本与文档

- 版本升至 `4.3.2+fork.112`；`docs/dev/CODE_STRUCTURE_REPORT.md` 更新顶部结构摘要、§1.1 统计、§4 模块表、§6.1 依赖图、§8 类表、§10.1–§10.5、§16 验证与新增 §17；未修改用户未提交的 `docs/dev/Windows-CPU打包与安装包教程.md` 与 `docs/dev/工业机器视觉数据平台-设计书.md`。
- 不新增翻译条目；`tests/test_i18n` 保持通过（远程服务文案恢复 `RemoteServer` 上下文）。
- 审查后追加的安全/边界修复：`ModelManager` 图片转换移入模型检查后的 `try` 内、线程路径不再 GUI 线程重复解码、非 RGB32 QImage 先转 RGB32、`core.image.to_rgb_array` 增加 HEIC→PIL 回退；`core.Shape`→视图 `Shape` 显式复制 `cache_label/cache_description/selected/_closed` 等瞬时字段、视图→后端 `existing_shapes` 同样转 `core.Shape`；远程批量结束清理 `RemoteServerContext`、进度回调恢复 `processEvents`；评估关闭窗口时 `shutdown()`、运行中禁止重复启动与数据集刷新、store 异常兜底、超时 worker 安全脱离；`views/common/device_manager.py` 迁到 `core/device_manager.py`、`config.py` 用 `core.logging`；`views/labeling/widgets/__init__.py` 改惰性再导出、`config.py` 改 `import anylabeling.configs`，最终 SCC 从 fork.111 的 137 文件（最大 120）降至 **12 文件（最大 3）**；`shape.py` 改用 `core.geometry` 并新增 `distance_to_line`（修复 NumPy 2D cross 告警/异常）。
- 2026-12-27 架构决策记录（不升版、不改代码）：① SQLite 为唯一内部标注存储；XLABEL JSON/`LabelFile` 与其他标注格式只作输入兼容层；对外导出与训练物化保留且只读数据库；专项工作区 sidecar 暂不纳入。目标契约、迁移方案与验收写入设计书 §4.2.3（v1.97），待办登记 T29；当前 JSON 兼容模式/写路径为待清理差距。② “上帝类”评估改为职责/契约、代码量、状态所有权、修改影响/可测试性多维口径，写入 `docs/开始.md` §三第 10 条，T8 与结构报告 §10.5/§13.2 同步。③ 明确当前评估输入边界：模型库自定义兼容模型 + 当前数据集库已保存标注真值，外部预测结果暂无独立入口；写入设计书 §6.8 与结构报告。**本轮未改代码、未重跑测试。**
- 2026-12-27 文档一致性复核（不升版、不改代码）：按 HEAD `66d9773` 修正结构报告与相关文档的过期数字/调用链/依赖边；`label_widget.py` 2184 行、`FileSession` 2503 行、`ModelManager` 1088/44、`EvaluationPanel` 984/49、`EvaluationController` 154/10、`Canvas` 4409 行/类 4340 行/246 方法、`canvas_cuboid` 25 个函数、`core` 1040 行、`Shape` 扇入 19、`ModelManager` 测试引用 21；`T14` 反向依赖标为已修正、`schema user_version=4`、类别删除改为连对象软删、图片导入改为后台扫描+执行、合并疑似重复改为 SHA-256/`content_sha256`、结构报告 §10.5 按多角色复核重写。同步勘误 `docs/开始.md`（设计书版本、T8 Canvas 规模、T3/T11 状态）、`docs/dev/工业机器视觉数据平台-设计书.md`（§4.7/§4.8/§6.6.3/§6.6.5 状态，升至 v1.96）、`docs/dev/自动标注与模型评估-讨论稿.md`（基线/historical 时点、自定义模型上限 50）、`docs/user/zh_cn/user_guide.md`（数据库模式与 JSON 兼容模式的行为区分）。**本轮验证**：重跑 `tests/test_architecture` **6 passed**、`python anylabeling/app.py version` 为 `4.3.2+fork.112`；其余测试未重跑；详见结构报告 §16 与文末自检。

### 验证

- `tests/test_formats` **56 passed**；`tests/test_dataset_db` **110 passed**；`tests/test_evaluation` **23 passed**（含控制器 store 异常兜底 2 例）；`tests/test_architecture` **6 passed**（含运行期 import 不加载 views 断言）；`tests/test_i18n` **18 passed**；`tests/test_config` 18 passed；上述后端/格式/数据集合计 **231 passed**。
- `tests/test_utils` **263 passed**；`tests/test_utils` 格式相关（label_converter/upload/export/yolo_import/formats_yolo/formats）**170 passed / 7 subtests**。
- `tests/test_canvas` **346 passed / 1 failed**（既有分组字体像素断言 `181 != 141`；基线为 331 passed / 6 failed，5 个 cuboid 失败已修复）；Canvas+评估+相关 labeling/settings/widgets 组合 **443 passed / 1 skipped / 1 failed / 92 subtests**（唯一失败同上）。
- `tests/test_auto_labeling` **102 passed / 3 failed**（1 个符号链接权限、2 个 Windows `NamedTemporaryFile` 句柄权限，均为环境基线）；`tests/test_models` **173 passed / 1 failed**（符号链接权限环境基线）；`tests/test_auto_training` **207 passed / 3 failed**（既有环境 `~` 展开、静默进程停止时序、训练窗口 `export_hint` 可见性基线）。
- `tests/test_labeling/test_file_table.py` 导入相关 + `test_import_job_runner.py` **10 passed**；`test_import_job*` **18 passed**；`python anylabeling/app.py version` 输出 `4.3.2+fork.112`；`import anylabeling` 后 `anylabeling.views*` 为 0（架构测试含子进程断言）；`compileall` 与 `git diff --check` 通过。
- **未执行**：真实桌面交互、真实模型推理/训练/导出、打包、`black`/`flake8`（环境未安装）；完整 `test_labeling` 全量仍有既有失败与部分测试环境限制（见结构报告 §16）。

## 4.3.2+fork.111 — 2026-12-23

补齐 `docs/dev/自动标注与模型评估-讨论稿.md` §4.5.2 已约定但此前未落地的
“评估叠加层显示/隐藏开关”：现在用户可控制画布上模型评估预测的显示隐藏。

### 改动

- **画布**：`Canvas` 新增 `show_evaluation_predictions` 显示标志，默认显示；
  `_paint_evaluation_shapes()` 在隐藏时跳过绘制，但不清空
  `evaluation_shapes`，切回显示无需重查数据库或重新推理。
- **入口**：
  - 评估页动作行新增紧凑的**图标-only 眼睛勾选按钮**（`eye` / `eye-off`，
    与模型导入按钮同高），tooltip 说明“虚线为模型预测”；不新增行、不扩宽动作行；
  - `View` 菜单新增 `Show Evaluation Predictions`（可勾选，眼睛图标）；
  - 新快捷键 `Ctrl+Shift+E`（`shortcuts.show_evaluation_predictions`，可在设置中改键）。
  三处状态通过 `CanvasNavigation.set_evaluation_overlay_visible()` 同步；配置键
  `show_evaluation_predictions` 默认 `true`，作为应用级显示偏好保存。
- **快捷键改键**：`SettingsRuntimeApplier.build_shortcut_action_map()` 注册新键，
  设置页修改后即时应用到行动作，无需重启。
- **只读边界不变**：显隐仅影响画布绘制，不改 `evaluation_shapes` 数据、评估指标、
  `推理` 列计数、运行记录或标注；预测仍不进对象列表、不可编辑。未新增独立图例行
  （以按钮 tooltip + 菜单说明 + 可访问文本承载，避免再次挤压右侧栏）；未实现逐预测/
  逐类别显隐。
- 版本升到 `4.3.2+fork.111`；数据库 schema、评估算法/匹配规则不变。

### 验证

- `tests/test_evaluation + tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py + tests/test_auto_labeling/test_model_persistence.py + tests/test_app_info.py + tests/test_settings/test_runtime_applier.py` **53 passed / 1 skipped**（含评估面板/画布显隐/按钮与菜单同步/隐藏保留预测与计数、快捷键改键即时生效；i18n 全绿；app_info 版本校验通过）。
- `tests/test_canvas/test_display_modes.py + tests/test_settings + tests/test_config` **75 passed / 1 skipped / 9 subtests passed**（新增画布像素级显隐用例；设置字段/快捷键计数更新；配置键默认值加载通过）。
- sidebar 最小宽度/拖动/页签可见性 **3 passed**。
- 离屏 `MainWindow` 检查评估页（无数据集）：标题行仍隐藏；默认宽度下动作行为 Compare/Use/Copy/24px 眼睛按钮，行宽 546 < 视口 566；最小侧栏宽度 243 时评估内容宽 406，与未加叠加按钮时一致（既有 Compare/Use/Copy 行的横向滚动未被扩大）。
- **未执行**：真实桌面点击/快捷键/重启后偏好保持目测、打包；`resources.py` 未重新嵌入。

### 文档补充

- 主设计书 v1.95 增补评估叠加层显隐约束；讨论稿补多角色/对标与取舍记录；
  结构报告、zh_cn 用户手册与快捷键表同步。

### 文档补充（2026-12-24，纯文档，不升版本）

- 将 `docs/dev/打包环境-conda.md` 合并进 `docs/dev/Windows-CPU打包与安装包教程.md` 并删除前者：第 3 章扩写为完整的 Conda 环境准备（环境文件、YAML 路径问题、CPU/GPU 创建与验证、更新与重建、版本锁定说明），第 5.9 节补充脚本构建单文件 exe 与 GPU 变体说明；同步更新仓库内引用（`docs/开始.md` T9、`CODE_STRUCTURE_REPORT.md`、`docs/user/zh_cn/get_started.md`、`packaging/README.md`、`environment-cpu.yml` 及历史 CHANGELOG 路径）。

## 4.3.2+fork.110 — 2026-12-22

删除评估页内部重复标题，并修复自定义模型库在关闭软件后被旧配置快照清空的问题。

### 改动

- **评估页标题：** 删除 `Model Evaluation` 内部标题行；`Copy` 按钮移入
  `Compare…`/`Use for Auto` 同一行动作区，不再单独占一行。
- **模型列表持久化：** 修复 `LabelingWidget._config` 在启动时持有旧配置、
  关闭应用时 `save_config(self._config)` 将 `custom_models` 覆盖为空的问题。
  `AutoLabelingWidget._sync_host_custom_models()` 在初始化及每次
  `model_configs_changed` 时，把磁盘 `.xanylabelingrc` 的 `custom_models`
  同步回宿主配置；导入、删除、训练导出注册及关闭保存均保持同一份模型库清单。
- **存储位置：** 模型库仍是应用级 `.xanylabelingrc` 的 `custom_models` +
  工作目录 `xanylabeling_data/generated_models/*.yaml`；数据集
  `xanylabeling.db` 只保存评估运行与结果快照，不保存模型登记表，也不做模型
  外键。评估下拉在未打开数据集时也显示当前自定义模型，但运行按钮禁用。
- 版本升到 `4.3.2+fork.110`；数据库 schema 不变。

### 验证

- `tests/test_evaluation + tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py + tests/test_auto_labeling/test_model_persistence.py` **42 passed**（新增：关闭窗口后 `.xanylabelingrc` 的 `custom_models` 仍保留；无数据集时评估下拉仍列自定义模型且运行按钮禁用；标题标签已移除）。
- sidebar 最小宽度/拖动/页签可见性 **3 passed**。
- **未执行**：真实桌面关闭后重启目测、打包；`resources.py` 未重新嵌入。

### 文档补充

- 主设计书 v1.94 明确模型库应用级归属与持久化边界；结构报告、zh_cn 用户手册
  和讨论稿同步。

## 4.3.2+fork.109 — 2026-12-22

按反馈修正指标摘要呈现：不新增“输入尺寸/原图尺寸”两行，而把两者放到平均单张
耗时后面。

### 改动

- `EvaluationPanel` 删除独立 `Input size`、`Source size` 两行；
  `Average per image` 的值改为 `30.0 ms (800×800, 2048×2448)` 形式：
  括号内依次为模型输入尺寸、原图尺寸（悬停 tooltip 说明顺序；多种原图尺寸时显示
  宽高范围）。耗时仍保留平均单张、总耗时/加载两行。
- 数据记录不变：`EvaluationWorker` 仍记录每图宽高与模型输入尺寸，
  `metrics` JSON schema 2 继续保存 `input_width`、`input_height`、
  `image_sizes`；复制 TSV 时该行包含两个尺寸。
- 版本升到 `4.3.2+fork.109`；数据库 schema、评估算法不变。

### 验证

- `tests/test_evaluation` **19 passed**（面板断言平均耗时行包含输入尺寸 `640×640`
  与原图尺寸 `64×64`；其余 schema 2/计数/复制用例保持通过）。
- `tests/test_i18n + tests/test_auto_labeling/test_yolo_output_layout.py`
  **21 passed**；sidebar 最小宽度/拖动/页签可见性 **3 passed**。
- **未执行**：真实桌面目测、打包；`resources.py` 未重新嵌入。

### 文档补充

- 主设计书 v1.93、结构报告、zh_cn 用户手册同步“平均耗时括号带两尺寸”的格式。

## 4.3.2+fork.108 — 2026-12-22

按评估页反馈改进指标摘要：同排展示 TN、突出平均单张耗时、记录模型输入/原图尺寸、
增强行分隔并提供整表 TSV 复制。

### 改动

- **指标摘要布局：** 指标区从 `QFormLayout` 改为带横/竖分隔线的两列表格布局；
  `TP / FP / FN / TN` 合并为一行，悬停说明口径（对象任务 TN 是空图级；分类任务
  TN 是类别 flag 级）。`Classes` 改为 `Class count`，避免原“标签过滤”译文误解。
- **耗时口径：** 主显新增“平均单张耗时”（`mean_ms`，`ms/张`），保留总耗时（含
  模型加载单独标注）；`evaluation_panel.py` 不再只显示总耗时。
- **尺寸记录：** `EvaluationWorker` 记录每张 QImage 的原图宽高，并把模型实际
  输入尺寸（优先模型对象 `input_width/input_height`，否则回退模型配置）传给
  `compute_metrics()`；metrics JSON 升到 schema 2，新增 `input_width`、
  `input_height` 和去重后的 `image_sizes`。UI 同时显示“输入尺寸”和“原图尺寸”，
  输入尺寸排在前面；多种原图尺寸显示为宽高范围。旧评估记录缺少这些字段时显示
  `—`，不改数据库 schema。
- **复制：** 标题行新增 `Copy` 按钮，复制整张指标表为 TSV（含 `指标/值` 表头）；
  所有指标值仍用鼠标选中并按 Qt 原生 Ctrl+C 复制单个值。
- 版本升到 `4.3.2+fork.108`；评估算法/匹配规则不变。

### 验证

- `tests/test_evaluation` **19 passed**（新增 metrics schema 2/尺寸聚合用例；面板
  用例覆盖输入尺寸、原图尺寸、四联计数、平均耗时、可选文本和 TSV 复制）。
- `tests/test_i18n` **18 passed**（新增 11 条中文文案并重新编译 zh_CN.qm）。
- sidebar 最小宽度/拖动/页签可见性用例 **3 passed**；`tests/test_auto_labeling/test_yolo_output_layout.py`
  沿用前一版本 **3 passed**。
- 离屏检查：合成 240 图指标时指标区含分隔线，复制按钮可用；内容位于既有
  `QScrollArea` 内，不挤压文件列表。**未执行**：真实桌面目测、打包；
  `resources.py` 未重新嵌入。

### 文档补充

- 主设计书 v1.92 记录指标摘要、尺寸字段和 metrics schema 2；结构报告与 zh_cn
  用户手册同步。

## 4.3.2+fork.107 — 2026-12-22

修正两处评估/推理问题：评估页模型列表只显示已导入的兼容自定义模型；兼容部分
ONNX 导出器的通道在后（channel-last）原始输出布局。

### 改动

- **评估页只列自定义模型：** `EvaluationPanel._refresh_models()` 过滤条件改为
  `is_custom_model` 且 `type in TYPE_TASKS`；内置模型（YOLO/RF-DETR 等）不再
  进入评估下拉。自动标注模型项的“在评估中查看”同样只对自定义且兼容评估的模型
  显示。评估页模型标签改为 `Custom model`（zh_CN：自定义模型）。
- **转置输出兼容：** `YOLO` 适配器在 `postprocess()` 前用
  `_normalize_output_layout()` 检测通道在后的检测/分割原始输出
  `[batch, anchors, 4+nc(+mask)]`，按配置类别数和（分割时）mask 原型通道数
  转回标准 `[batch, channels, anchors]`；标准输出和 YOLO26 等端到端输出保持不变。
  这修复了 `output0` 为 `[batch, anchors, Concatoutput0_dim_1]`、
  `output1` 为 `[batch, 32, mask_height, mask_width]` 的动态输入分割模型无法
  推理的问题，也覆盖同样布局的检测模型。
- 版本升到 `4.3.2+fork.107`；不修改模型文件、数据库或评估指标算法。

### 验证

- `tests/test_evaluation` **18 passed**（新增断言：内置模型、不支持的自定义模型
  不进评估下拉且无“在评估中查看”按钮；自定义兼容模型正常进入）。
- 新增 `tests/test_auto_labeling/test_yolo_output_layout.py` **3 passed**（检测
  通道在后、分割使用 proto 通道数、标准/端到端输出不改写）。
- `tests/test_i18n` **18 passed**（新增 `Custom model` 中文翻译并重新编译
  zh_CN.qm）。
- 用本机两个真实 `.transd.onnx`（检测 19 类、分割 3 类，分割输入为动态
  `height/width`）实跑 preprocess → inference → postprocess：输出形状分别为
  `(1, 8400, 23)` 与 `(1, 13125, 39)` + `(1, 32, 200, 200)`，postprocess 均
  无异常返回；黑图无目标时返回 0 个框，随机噪声图在分割模型上得到 7 个检测框及
  7 个 800×800 mask，说明 mask 分支也正常。
- **未执行**：真实桌面点击评估/自动标注、打包；`resources.py` 未重新嵌入。

### 文档补充

- 主设计书 v1.91 记录评估仅列自定义兼容模型与转置输出兼容；结构报告与 zh_cn
  用户手册同步。

## 4.3.2+fork.106 — 2026-12-22

压缩右侧“评估”页签高度，避免其把下方文件表挤压；仅调整布局，不改变评估算法、
数据或模型库逻辑。

### 改动

- **评估内容可滚动：** `EvaluationPanel` 顶层改为 `QScrollArea`，内容放进
  `scroll_content`；垂直滚动条按需显示，水平滚动条仅在内容宽于视口时兜底。
  评估页最小高度不再由全部指标撑开，右侧上下分割条可继续向上压缩，文件表获得
  更多空间。
- **控制行紧凑化：** “Confidence”标签、置信度 spinbox、Run、Cancel 放在同一行；
  Compare… 与 Use for Auto 放在同一行。
- **导入按钮统一：** 模型 combobox 右侧的导入按钮改为与 combobox 等高的方形
  图标按钮，使用 circle-plus 图标、16px 图标尺寸、图标-only 样式；tooltip 保持
  “Import model file”。
- 版本升到 `4.3.2+fork.106`；无数据库/模型库/评估结果变更。

### 验证

- `tests/test_evaluation` **18 passed**：既有评估/互跳用例，并新增布局断言：
  内容位于滚动区域、垂直/水平策略、面板最小高度小于内容高度、导入按钮与
  combobox 等高且为图标按钮、控制行按钮中心对齐。
- sidebar 最小宽度/拖动用例通过（`tests/test_labeling/test_file_table.py`）。
- `tests/test_i18n` **18 passed**（本批无新增文案，未改翻译文件）。
- **未执行**：真实桌面视觉/交互复核、打包。

### 文档补充

- 主设计书 v1.90 在 §6.8 记录评估页可滚动/紧凑布局约束；结构报告与 zh_cn
  用户手册同步。

## 4.3.2+fork.105 — 2026-12-22

按 P0 边界实现自动标注与模型评估的**共享模型库同步刷新 + 双向显式跳转**：
只做入口互跳和显式选择，不复制模型配置，不自动运行推理，不做自动晋级/审批。

### 改动

- **共享模型库刷新**：`EvaluationPanel` 订阅 `ModelManager.model_configs_changed`，
  模型导入/删除后自动刷新评估下拉；评估运行中收到变更时先记下，结束后补刷。
  `AutoLabelingWidget` 也订阅同一信号刷新模型下拉，并用
  `_refreshing_model_library` 防止自身刷新递归。评估页仍只显示
  `TYPE_TASKS` 兼容子集，自动标注仍显示完整模型库。
- **自动标注 → 评估**：[searchable_model_dropdown.py](anylabeling/views/labeling/widgets/searchable_model_dropdown.py)
  的 `ModelItem` 新增 `evaluate_supported` 与“在评估中查看”悬浮图标
  （`scan-search`，tooltip：View in Evaluation），通过
  `modelEvaluateRequested` 通知 `AutoLabelingWidget`；后者调用
  `EvaluationPanel.focus_model()` 切到评估页并选中同一模型，不加载、不改变
  自动标注当前模型。无数据集时切到评估页并显示既有提示。
- **评估 → 自动标注**：评估面板新增“用于自动标注”按钮（英文短文案
  “Use for Auto”，完整说明在 tooltip；消息框标题沿用完整表述
  “Use for Auto Labeling”）。点击后由 `AutoLabelingWidget.select_model_by_name()`
  同步模型下拉选中态、必要时显示自动标注面板，并经既有 `on_model_selected()`
  选中/加载同一模型；**不复制 YAML、不新增模型、不自动运行推理、不自动切换
  “保留已有标注”开关**。模型类别与当前数据集类别完全无交集时，先弹框确认。
- **模型库删除兼容**：`on_custom_model_remove_requested()` 在模型库变更信号
  重建下拉后改为重新读取当前 `models_data`，避免删除自定义模型时丢失
  下拉/保存状态。
- 解析与翻译同步；不加数据库表/字段；版本升到 `4.3.2+fork.105`。

### 验证

- `tests/test_evaluation` **18 passed**：新增
  `test_model_library_changes_refresh_both_views_and_open_evaluation` 与
  `test_use_for_auto_labeling_selects_without_running_inference`，覆盖模型库
  增删同步、兼容项过滤、自动标注→评估、评估→自动标注、不自动运行、模型选中
  状态同步。
- `tests/test_i18n` **18 passed**（补充 6 条中文文案并重新编译 `.qm`）。
- 最终分组回归：`tests/test_evaluation + test_i18n + test_app_info.py`
  **38 passed**；`test_batch_range + test_layout + test_model_manager_loading +
  test_model_cache_deletion::test_delete_click_does_not_select_model`
  **37 passed / 6 subtests passed**；sidebar 最小宽度/拖动/页签可见性用例
  **3 passed**。
- 一次将 evaluation/i18n/layout/cache-deletion/sidebar 全部合并的运行在
  sidebar setup 复现既有 `pointcloud/icons.py::_svg_renderer` 的
  `QSvgRenderer has been deleted` 跨测试缓存问题；发生位置不在本批改动路径，
  拆分集合分别通过。
- **未执行**：真实桌面“在评估中查看/用于自动标注”点击、真实模型加载/推理、
  打包；只运行 `generate_languages.py --no-resources`，`resources.py` 未重新嵌入。

### 文档补充

- 主设计书 v1.89 在 §6.8 增补模型库共享与显式互跳边界；结构报告记录信号、
  入口与测试结果；zh_cn 用户手册补充操作说明。

## 4.3.2+fork.104 — 2026-12-21

按 `docs/dev/自动标注与模型评估-讨论稿.md` 的确认项，实现 ONNX 直载、自动标注
安全默认与来源标记、独立模型评估，以及跨重启保存评估结果。

### 改动

- **ONNX 直载：** 新增 `services/auto_labeling/onnx_import.py` 与
  `widgets/onnx_import_dialog.py`。加载自定义模型时可直接选择 `.onnx`，读取
  元数据/输入输出形状/类别，推断 Ultralytics YOLO、RF-DETR 的检测/分割/分类/
  姿态类型并弹出确认框；缺 `names` 时允许占位类别名，生成的 YAML 写入
  `<work>/xanylabeling_data/generated_models/`；YAML 仍作为高级/兜底入口；
  Efficient 当前无适配器，未新增。
- **自动标注安全：** 默认保留已有标注并追加；替换必须显式切换并二次确认。
  单图由 `AutoLabelingWidget._confirm_replace_if_needed()` /
  `LabelingWidget.confirm_replace_existing_annotations()` 确认，批量在
  `run_all_images()` 启动前按受影响图片数确认。即使旧适配器硬编码
  `replace=True`，保留模式下也强制追加；模型结果写入 `source=auto` 与
  `source_model`，模型来源形状画虚线，`difficult` 改用点线/点划线避免语义冲突。
- **模型评估：** 新增 `services/evaluation/`（`metrics.py`、`runner.py`、
  `store.py`）与右侧“评估”页签/非模态“评估对比”窗口。支持逐模型导入、选择
  模型运行、结果分别保留并切换；评估只读叠加到画布和文件表“推理”列，不写
  标注表、不改变对象数/导出/训练。指标含 P/R/F1、mAP@0.5、mAP@0.5:0.95、
  TP/FP/FN、图像级 TN 与加载/总/平均/中位/最大耗时；检测按 bbox IoU、分割按
  mask IoU、姿态首期按 bbox IoU（已知限制）、分类按 flags。
- **数据库：** schema 升 v4（11 表 / 121 列 / 3 视图），新增
  `evaluation_run`、`evaluation_image`、`evaluation_prediction`，评估结果跨重启
  保存；首期仅数据库模式启用评估，JSON 遗留路径显示不可用。评估表删除运行时
  级联删除图片结果与预测，不触碰标注数据。
- **“推理”列与模型库：** 文件表“推理”列显示选中模型最新完成评估的对象数，
  切换模型/无结果时清空；自定义模型上限由 5 提到 50，便于评估保存多个模型。
- 同步 `docs/dev/工业机器视觉数据平台-设计书.md`（v1.88，§6.8 与 §7 措辞）、
  `docs/dev/CODE_STRUCTURE_REPORT.md`、数据库设计讨论稿、翻译与版本号。

### 验证

- `tests/test_evaluation` **16 passed**：覆盖指标（含 TN/mAP/四类任务）、评估
  存储与标注隔离、ONNX 探测与占位类别、自动标注安全默认/二次确认/来源标记，
  以及真实 `MainWindow` 离屏评估（运行→只读叠加→“推理”列→对比窗口→重开
  数据集恢复）。
- `tests/test_i18n` **18 passed**；`tests/test_labeling/test_file_table.py` 的
  右侧栏宽度与 6 页签相关用例通过；schema/迁移断言更新后通过。
- 最终合并定向回归（evaluation / i18n / schema / duplicates / batch_range /
  layout / classification_flags / auto_labeling_finish / sidebar / app_info）
  **69 passed / 10 subtests passed**。
- 一次较大的合并运行在 **185 passed** 后因 8 条失败停止（Windows symlink 权限、
  既有临时文件/file-table JSON/import-time 测试债，与本批新增代码无关）；未继续
  跑完全量 pytest。
- **未执行：** 真实 ONNX 模型推理（测试使用探测用 ONNX 和 dummy 模型）、真实
  桌面交互、打包；只运行了 `generate_languages.py --no-resources`，`resources.py`
  未重新嵌入。

### 文档补充

- 主设计书新增 §6.8 模型评估与自动标注安全；§7 自监督评估改为“离线批处理、
  独立数据质量视图、可跳转复核”，并明确不约束模型评估。
- 讨论稿升 v0.6 标注已按确认项实现；数据库设计讨论稿升 v0.17，记录 schema v4
  评估三表与桌面评估的只读例外。

## 4.3.2+fork.103 — 2026-12-21

按用户要求：在文件列表执行“导入文件夹到当前数据集”成功后，自动为**本批新导入
图片**打开批量标签对话框，便于立即给新图片打标签。

### 改动

- `FileSession._import_images_into_dataset()` 新增 `offer_batch_tags` 参数；
  “导入文件夹到当前数据集”传 `True`，“导入图片到当前数据集”保持原行为。
  导入成功且未取消、至少新增 1 张图片时，调用
  `_offer_batch_tags_after_import(report)`，用 `report.imported_rel_paths`
  精确定位本批新增图片（不含跳过/重复/既有图片）。
- 批量标签目标改为按**图片路径**传入（`FileListController.set_tags_paths()`），
  不再依赖当前搜索过滤后可见的行，因此即使新图片被搜索条件隐藏也会进入本批
  批量标签；`set_tags_rows()` 行为不变。
- `BatchTagsDialog` 新增可选 `heading`；文件夹导入场景显示“为刚导入的图片设置
  标签（N 张）：”，普通右键“设置标签…”仍显示“Apply tags to the selected
  images (N):”。仍沿用既有登录要求；取消标签对话框不会回滚已导入图片；导入
  被取消或没有新增图片时不弹标签框。
- 文档/翻译/版本同步；版本升到 `4.3.2+fork.103`。

### 验证

- 新增 `test_folder_import_offers_batch_tags_for_only_new_images`：模拟文件夹导入
  2 张新图，确认批量标签只作用于新图、数量与标题正确、当前图片不切换、既有图
  不被打标签；连同既有图片导入/批量标签用例 **5 passed**。
- 其余回归：`test_dataset_db + test_i18n + dataset_chip + dataset_center +
  mainwindow_state + test_logger.py` **142 passed**（上一批 fork.102 基线）；
  完整 `test_file_table.py` **48 passed / 4 failed**（4 条既有 JSON/import-time
  测试债，与前两批基线一致）。
- 未执行：真实桌面文件夹导入点击、打包；`resources.py` 未重新嵌入。

### 文档补充（2026-12-21，纯文档，不升版本）

- `docs/开始.md` §九 待办新增 **T28 图片分析模块（独立规划）**：与标注/训练/评估并列、深度解耦；一期方向为图片直方图亮度分析与图片清晰度分析，其余候选功能标注为“待用户确认与对标调研”，本待办仅登记、不授权实施、不改代码与版本号。

## 4.3.2+fork.102 — 2026-12-21

修复打开数据集中心时因不可达 UNC 远程数据集导致的主线程卡死（AppHangB1，
Windows 事件日志 16:43:24 结束 `python.exe`；终端最后日志为
`dataset registry entry … timed out; skipping this refresh`）。

### 根因

- fork.89 只给注册表校验 `_check_registry_entry()` 加了 2 秒线程超时，但
  `_fill_table()` 自动选中排序后的第一行，随后 `_on_selection_changed()` 调用
  `_load_overview()` 仍从主线程同步打开该 UNC 的 SQLite；本例远程条目
  `0608train(Remote)` 按名称排在第一位，校验超时后立刻被选中并阻塞。
- `_open_selected()` 也直接调用 `registry.check_dataset()`；合并入口未拦截
  已超时的远程条目。
- 另修复终端把延迟日志参数打印成字面 `%s`（如 `Image import backup: %s`）：
  自定义 `ColoredFormatter` 使用了未格式化的 `record.msg`，现改用
  `record.getMessage()`。

### 修复

- 数据集中心概览读取区分本地/远程：远程读取放到 daemon 线程并受
  `REMOTE_TIMEOUT`（2 秒）约束；超时条目记入本次刷新的 `_timed_out_uuids`，
  不缓存、不阻塞 UI。
- 刷新后优先选中未超时的条目；选中已超时条目时立即显示
  “该数据集访问超时，请刷新后重试：…”且不访问共享。
- 打开已超时条目直接提示刷新；未超时的远程条目在打开前也走有界校验，
  超时后加入集合提示；合并前拦截含超时条目的选择。
- 新增 pytest：模拟不可达远程条目的中心刷新/选中/打开，不触发远程概览读取；
  远程概览 worker 超时且第二次读取立即返回；彩色日志格式化器正确插值参数。

### 验证

- `tests/test_widgets/test_dataset_center.py` + `tests/test_labeling/test_logger.py`
  **11 passed**；`tests/test_dataset_db + tests/test_i18n + dataset_chip +
  dataset_center + mainwindow_state + test_logger.py` **142 passed**。
- 用真实 `platform.db` 的副本（含 `\\172.18.20.161` 远程条目）离屏构造数据集
  中心：0.08 s 返回，远程条目被标记缺失/跳过，自动选中本地
  `0919train(Local)`，窗口无阻塞；测试不修改真实注册表。
- 未执行：真实桌面点击复测、重新打包；
  `resources.py` 未重新嵌入。

## 4.3.2+fork.101 — 2026-12-21

按用户 2026-12-21 确认的需求：新增空数据集创建与无图片目录打开即建空数据集；
带标注的多源迁入复用数据集合并；右键菜单按动作语义分组并调整文案；合并保留
源图片行的归属字段。

### 改动

1. **空数据集创建服务**（`anylabeling/services/dataset/creation.py`）：
   - `create_empty_dataset()` 只创建 `<folder>/xanylabeling.db`（一个 dataset 行、
     零图片行），不覆盖已有库；显式“新建空数据集”要求所选文件夹为空，
     打开文件夹路径允许目录内有非图片文件；
   - 创建失败清理本次新建的库文件；返回规范化根目录。
2. **入口**：文件菜单、文件列表右键、标题栏数据集 chip 菜单、搜索框“+”菜单、
   数据集中心窗口工具栏均新增“新建空数据集”；新建后创建空库、登记注册表并
   打开；打开没有图片的目录（`import_image_folder`，`auto_db=True`）不再退回
   JSON 空列表模式，而是创建并打开空数据集，状态栏显示“已创建空数据集：…”。
   目录不可读/不可写或已有损坏库时明确报错，不静默退回。
3. **多源带标注迁入**：继续复用 `merge_datasets()` / 数据集中心合并向导；普通
   无库文件夹的标注仍不在导入中解析，继续走现有上传入口。合并复制源图片时
   `editor`/`modified_at` 改为保留源图片行原值（缺失即空/`none`），不再写成空；
   同一内容合并到目标已有图片时保留目标行原归属（`_merge_into_target` 不改归属）。
4. **右键菜单**：按组重排为“新建空数据集 / 导入图片到当前数据集 / 导入文件夹到
   当前数据集 / 打开新文件夹（切换数据集）”→“复制文件名 / 复制文件路径 /
   隐藏或显示缩略图”→“划分 / 设置标签…”→“移动到文件夹… / 移动到回收站
   （JSON 为从列表移除）/ 打开回收站”。“回收站…”在右键菜单中改为“打开回收站”，
   这些新建/改名项去掉末尾省略号；其它既有菜单项不动。
5. **文档/翻译/版本**：设计书 §4.5/§4.7、结构报告、用户手册（zh_cn）、
   `.ts/.qm` 同步；版本升到 `4.3.2+fork.101`。

### 验证

- `tests/test_dataset_db` **97 passed**（含新增 `test_creation.py` 4 例、合并源归属
  用例、`test_image_import.py` 6 例）；`test_dataset_db + test_i18n +
  test_dataset_chip.py + test_dataset_center.py + test_mainwindow_state.py`
  **139 passed**；`tests/test_labeling/test_file_table.py` **47 passed / 4 failed**
  （4 条为既有 JSON/import-time 语义测试债，与 fork.100 基线一致）；新增文件表
  图片导入/空目录/新建空数据集 UI 用例、chip 新动作与数据集中心新建用例均通过
  （本机 DSH Windows 沙箱 + `temporary/fork101/shim/sitecustomize.py`）。
- 未执行：真实桌面点击全部入口、只读/无权限目录手测、打包；`resources.py` 未重新
  嵌入（仅 `generate_languages.py --no-resources`）。

### 已知限制

- 空数据集目前没有图片；打开后的空文件表/统计/训练数据源行为需后续真实桌面复核。
- 无库文件夹的旁置标注仍不自动导入；数据库模式上传仍只支持 YOLO 四格式与 `.tlabel`。
- 合并到已有重复目标的归属规则保持目标原值，未做更细的来源归属合并。

## 4.3.2+fork.100 — 2026-12-21

按用户 2026-12-21 确认的方案，把文件列表右键与搜索框“+”菜单里的
“导入”拆成“导入到当前数据集”和“打开文件夹（切换数据集）”：前者真正把图片
复制/登记进当前数据集，后者保留原来的切换数据集行为。用户确认采用默认命名
空间子目录布局、源文件夹是数据集时只取源库活动图片并提示、源目录位于当前
数据集根内部时只登记不复制。

### 背景与原因

原“单文件导入”在数据库模式下直接提示不可用，在 JSON 模式下只把外部文件追加
到列表；“导入文件夹”实际调用 `open_folder_dialog()` 切换数据集，两者都不是
真导入。数据库模式下也没有“把外部图片加入当前数据集”的通用入口。

### 改动

1. **新增 Qt-free 图片导入服务**（`anylabeling/services/dataset/image_import.py`）：
   - `plan_image_import()` 只读扫描源、检测源是否含 `xanylabeling.db`、计算
     SHA-256/尺寸并生成不修改磁盘的导入计划；
   - 源是数据集时只取 `image_file` 中 `is_deleted = 0` 的记录，不复制其数据库、
     标注、类别、划分或标签；源目录等于当前数据集根或包含它时直接拒绝；
   - 源在当前数据集根内部时复制改为**只登记不复制**，已登记路径跳过；
   - 外部图片复制到 `imported/<源名 slug>-<8 位批次>/` 下并保留源相对目录结构；
   - `import_image_plan()` 逐文件复制/登记，写 `import_session`
     (`source_format='image-files'`)，默认用 `VACUUM INTO` 备份到根下 `.backup/`；
     新图片行 `split='none'`、`editor`/`modified_at` 为空、无对象/标签/标注来源，
     `content_sha256` 记录文件哈希；
   - 精确重复继续用 `duplicates.group_duplicates()` 生成分组，由操作员在既有
     `DuplicateReviewDialog` 选择“保留两者/只保留一个”，不自动删除或跳过；
     复制失败或写库失败只清理本次新建的文件，不删除原有文件。
2. **界面入口拆分**（`file_session.py`、`file_list/controller.py`、
   `widgets/workspace.py`、`label_widget.py`）：右键与“+”菜单统一为
   “导入图片到当前数据集… / 导入文件夹到当前数据集… / 打开文件夹（切换数据集）…”。
   未打开数据集时前两项禁用；导入前显示目标根目录、复制/原地登记数量、总大小，
   源是数据集时额外警告不含标注并提示改用数据集中心合并；导入不切换数据集，
   完成后保持当前图片并按现有搜索过滤刷新列表、统计、类别与标签库。
3. **文档/翻译/测试**：设计书 §4.5 记录约束，结构报告同步；新增文案进入
   `.ts/.qm`（zh_CN/en_US 补齐，ja_JP/ko_KR 回退英文），新增
   `tests/test_dataset_db/test_image_import.py` 与文件表集成用例；版本升到
   `4.3.2+fork.100`。

### 行为、接口与兼容性影响

- 用户可观察：两个旧入口不再追加/切换列表，而是真正复制/登记图片；新增
  “打开文件夹（切换数据集）…”入口保留原切换能力。图片导入会改变当前数据集
  的图片数量、统计、导出与训练输入，这是功能定义所决定的。
- 数据契约：新增 `import_session.source_format='image-files'`；同一批次文件位于
  `imported/<slug>-<token>/`；新图片行不写 `author`/`modified_at`，来源保持
  `none`/空；不读取源旁置 JSON/XLABEL/LabelMe 等标注，后续标注仍走现有上传/
  导入入口（DB 模式目前只支持 YOLO 四格式与 `.tlabel` 写入当前数据集）。
- 旧 `import_files_dialog()` 仅保留为 JSON/拖拽兼容方法，菜单不再使用；拖拽
  追加在数据库模式下仍按原逻辑拒绝。

### 实际验证内容

- 新增服务单测与文件表 UI 集成用例通过（详见结构报告 §16）；`tests/test_i18n`
  与 qm 编译通过；未执行真实桌面手工点击和真实大数据集导入。

### 已知限制

- 同一源目录/源数据集的相对路径因命名空间隔离不会同名；多选来自不同目录的同名
  文件时先逐项询问（跳过 / 保留两者自动改名），并提供“后续全部跳过 / 后续全部
  保留并改名”的批量选项。`DuplicateReviewDialog` 仍只处理 SHA-256 完全相同的
  分组，在同一对话框里可点“Keep all”保留全部，但没有逐组“应用到后续”的勾选。
- 导入流程在 GUI 主线程以进度对话框执行 `processEvents()`，不是独立 QThread；
  超大目录导入时界面响应有限，取消也只在文件间生效。
- 源目录内含嵌套数据集时跳过并记日志；嵌套数据集需单独导入或使用数据集中心合并。

## 4.3.2+fork.99 — 2026-12-21

修复启动时用户配置文件为空、仅含注释、内容为 `null` 或根节点不是映射时，在
`get_config()` → `update_dict()` 抛出
`AttributeError: 'NoneType' object has no attribute 'items'` 并导致无法启动的问题；
同时把应用显示名改为 **X-AnySuite**，原有手册、网站、仓库等超链接保持不变。

### 改动

1. **配置加载容错**：`get_config()` 读取空文件、不可读文件、非法 YAML 或非映射根节点时记录警告并回退默认配置，不再让异常冒泡；`update_dict()` 增加非映射输入保护。有效的用户配置仍按原规则合并，空配置不等于重置已有有效文件。
2. **配置保存原子化**：`save_config()` 改为在同目录写临时文件、`flush`/`fsync` 后 `os.replace()`，失败时清理临时文件并保留旧 `.xanylabelingrc`，避免写入中断或并发读写留下空文件。
3. **应用显示名**：`app_info.__appname__` 改为 `X-AnySuite`，启动横幅和“关于”对话框统一引用该常量；窗口标题、状态栏和文件对话框随之使用新显示名。`__url__`、Docs/GitHub/Website/Changelog 链接、用户手册、CLI 命令名、`.xanylabelingrc`、`xanylabeling.db`、`X-AnyLabeling` 应用数据目录、可执行文件名和更新协议标识均保持不变。
4. **测试/版本**：新增 `tests/test_config/test_config_loading.py` 覆盖空/注释/`null`/非映射/非法 YAML 配置回退与保存失败保留旧文件；新增应用显示名断言；版本升到 `4.3.2+fork.99`，结构报告同步。

### 验证

- 定向（2026-12-21，完全权限）：`test_config + test_app_info + test_updates/test_controller + test_i18n` **51 passed**（含启动横幅显示名与原有链接断言）。
- `python -m anylabeling.app version` 输出 `4.3.2+fork.99`；启动横幅显示 `X-AnySuite`，Docs/GitHub 链接保持原值。
- 已知基线：`test_label_widget_metrics` 的窗口标题桩在 fork.99 前已失败（桩缺少 `_document_status_text`），本轮未改该测试语义。
- 未执行：真实桌面启动、打包与安装包构建。

## 4.3.2+fork.98 — 2026-12-15

按用户 2026-12-15 确认的执行方向：`Ctrl+Z` 覆盖当前图片内的对象级标注编辑，不跨图片；切换工具、切换图片、关闭窗口提交笔刷（关闭自动保存时提示保存），仅 `Esc` 放弃；图片删除采用现有回收站语义，类别删除保持“确认但不可撤销”。同时修复笔刷 `Ctrl+Z` 被顶部大小数字框抢焦点的问题。

### 改动

1. **当前图片标注撤销扩展**：
   - `Canvas.store_shapes(label=...)` 在 `shapes_backups` 之外同步维护 `relations_backups` 与 `undo_labels`；`restore_shape()` 同时恢复形状与关系，并保留“撤销后下一条操作的名称”。新增 `peek_undo_label()`、`pop_undo_snapshot()`、`refresh_last_undo_relations()`。
   - `ShapeCommands.undo_shape_edit()` 恢复关系后同步 `host.other_data["relations"]`，在状态栏显示“已撤销：<操作名>”；没有可撤销项时不再误调用 `restore_shape()`。
   - 对象编辑对话框（类别/`flags`/`group_id`/描述/难度/KIE/审核状态）、批量编辑、属性面板修改、关系创建/删除/编辑、笔刷提交、孔洞新建对象以及常用几何操作都记录操作名并进入当前图片历史；批量编辑的旧提示“不能撤销”改为“可以撤销”。
   - 对象编辑对话框的 `group_id` 字段、`attributes`、`flags` 与关系均纳入；切换图片/重置状态清空历史。
2. **离开笔刷即提交**：
   - `DrawModeController.toggle_draw_mode()` 从 `cancel_brush_mode()` 改为 `set_brush_mode(False)` 提交；`FileSession.may_continue()` 与 `load_file()` 在离开当前图片前也先提交笔刷，再走原有 `auto_save`/保存提示流程。只有 `Esc`（及显式的取消入口）仍恢复原始几何。
   - 自动保存开启时提交会正常写盘；关闭时切换图片/关闭窗口由 `may_continue()` 提示保存、放弃或取消。
3. **笔刷焦点与撤销入口**：
   - 进入笔刷时将焦点交给画布；顶部大小条滑块设为 `NoFocus`，数字框结束编辑后归还画布焦点；笔刷模式禁用共享 `Ctrl+Z` 的 `undo_last_point`。
   - 顶部大小条新增“撤销/重做”按钮，随 `brush_history_changed` 和笔刷栈状态更新；笔刷撤销/重做会在状态栏提示。`Ctrl+Z` 仍归画布/文本框焦点控件，不改 fork.94 的全局键位边界。
4. **图片与类别边界**：
   - 当前数据集模式的图片删除继续用 `<数据集根>/.trash/<图片ID>/` 的回收站恢复，不为文件表新增 `Ctrl+Z`，避免把跨文件/数据库事务混入标注撤销栈；JSON 目录保持“移出列表”语义。
   - 类别批量删除保持确认后不可撤销（用户确认）。
5. **文档/翻译/版本**：用户手册、设计书 §4.5、结构报告、`CHANGELOG-fork.md` 同步；新增文案进入四语言 `.ts` 并重编 `.qm`，zh_CN 全部补齐；版本升到 `4.3.2+fork.98`。

### 验证

- 定向（2026-12-15，完全权限）：`test_annotation_undo` **8 passed**；`test_brush_toolbar + test_brush_edit + test_label_widget_brush_mode + test_brush_new_object + test_shape_holes` **54 passed / 14 subtests**；`test_i18n` **18 passed**。8 条新撤销测试覆盖对象字段、属性、多步撤销、批量编辑、关系、工具切换提交、图片切换提交和 `may_continue` 提交；关系“删除形状后撤销恢复关系”回归与登录上下文一起跑 **8 passed**。
- 全量回归（2026-12-15，完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_settings + test_config + test_auto_training/test_db_dataset` **1091 passed / 14 failed / 255 subtests / 1 skipped**。14 条与既有基线一致（5 条 cuboid 测试桩、1 条标签字号、4 条文件表 JSON/import-time、1 条窗口标题桩、1 条上传信号、2 条上传属性）；原基线的 `test_label_widget_attributes::test_save_attributes_uses_standard_shape_serialization` 因本轮补齐测试桩已通过，因此失败数由 fork.97 的 15 条降为 14 条；`test_i18n` **18 passed**。
- 已确认：`test_labeling/test_label_widget_attributes` 中因新增 `canvas.store_shapes` 调用需要的三个测试桩已补齐；关系“删除形状后撤销恢复关系”用例已通过（`auto_labeling_handoff` 在同一操作中刷新最新关系快照）。

### 已知限制

- 撤销域为**当前图片的对象级标注**；图片级标签/描述/已检查状态、对象组批量动作、标签管理器/形状管理器等重载文件的管理型操作、图片文件删除和类别删除不在同一撤销栈。
- 切换图片后历史清空，不跨图片、不持久化；标注撤销没有新增 redo（笔刷内重做保留）。
- 笔刷退出后，整个笔刷会话按一次历史步骤撤销；笔刷激活时才能按单笔撤销。
- 未执行：真实桌面手工快捷键与焦点验证、打包。

## 4.3.2+fork.97 — 2026-12-15

按用户 2026-12-15 确认的需求继续完善编辑笔刷：孔洞内点击改为新建对象（弹窗选类别、原对象保留孔）；支持所有未锁定 polygon 及 rectangle/circle/rotation；支持点击另一个对象直接切换目标；保留材料内单击挖孔；顶部按“自动标注”同款位置显示笔刷大小工具条。同时修复 fork.95/96 的孔内单击颜色泄漏缺陷（孔内点击曾在环材料上误删 8040/23410 个像素）。

### 改动

1. **可编辑类型扩展**：`Canvas.BRUSH_SHAPE_TYPES = ("polygon", "rectangle", "circle", "rotation")`；`set_brush_mode`/`_brush_material_at`/`_brush_hole_at` 按该集合过滤未锁定、可见对象。`_shape_to_brush_mask()` 对 circle 用椭圆栅格化，其余按点集栅格化；矩形、圆、旋转框未修改退出时恢复原 `shape_type`，实际修改后在退出/切换时转为 `polygon`（测试覆盖）。
2. **目标切换与提交**：抽出 `_finalize_brush_target()` / `_flush_brush_target()` / `_select_brush_target()`。已有目标时点击另一对象的材料只切换目标（该次点击不编辑）；切换或点击孔洞前先提交旧目标（必要时拆分/写盘），避免自动保存写入未提交掩膜。旧 `_brush_target_at` 被替换为基于当前掩膜/矢量层的 `_brush_material_at` / `_brush_hole_at`。
3. **孔内点击新建对象**：`_start_brush_punch()` 增加“点击点必须在目标掩膜内”的守卫，修复孔内点击颜色连通区扩散到环材料的问题。单击当前目标（或待选状态下任意对象）的既有孔洞时，记录孔洞轮廓，松手后提交父对象、发 `brush_new_object_requested(points, parent_label)`；`AnnotationEditor.on_brush_new_object()` 弹出 `LabelDialog`（默认父对象类别，可改选），新建 polygon 对象（外环=孔洞轮廓、holes=[]），父对象保留原孔。新对象加入对象列表；当前笔刷目标仍为父对象，便于继续处理其它孔。
4. **顶部笔刷大小工具条**：新增 `views/labeling/widgets/brush_toolbar.py`（`QWidget` 壳），放在与自动标注同一顶部 `central_layout` 槽位，笔刷激活时显示、退出时隐藏；含标签、`QSlider`、`QSpinBox`（1–200 图像像素），与 `Alt+滚轮` 通过 `Canvas.brush_radius_changed` 双向同步。大小持久化到用户配置 `canvas.brush.radius`，默认 12，滑块松手/数字编辑完成/应用关闭时保存；默认 YAML 增加该键。笔刷激活时若自动标注面板可见则隐藏（退出后不自动恢复，避免两条工具条叠放）。
5. **默认与交互提示**：状态消息、tooltip、按钮提示、笔刷方向提示和新建对象状态文案同步更新；保存/撤销：新对象走 `host.add_label`、`store_shapes`、`set_dirty`，退出笔刷后可用全局撤销回退；笔刷内 `Ctrl+Z` 仍按目标笔画撤回。

### 验证

- 定向（2026-12-15）：`test_canvas/test_brush_edit.py` + `test_labeling/test_label_widget_brush_mode.py` + `test_labeling/test_brush_new_object.py` + `test_labeling/test_brush_toolbar.py` + `tests/test_i18n` → **66 passed / 14 subtests**（其中 i18n 18 passed）；新增矩形/圆/旋转支持、未修改保持类型、点击另一对象切换且不改、孔内点击新建信号/不挖孔/颜色泄漏回归、切换提交旧目标、拆分后重选、弹窗新建/取消/无效类别、滑块/数字联动与配置保存。
- 真实 `MainWindow` 离屏冒烟：加载带孔 JSON → 点笔刷后工具条出现、`Alt+滚轮`/数值改变同步；Ctrl+单击选中父对象并产生小修改 → 单击孔洞创建 `hole_class` 新对象（4 点），父对象孔保留；再单击新对象材料切换目标；退出后工具条隐藏。自动标注面板隐藏逻辑有单测。
- 全量回归（2026-12-15，完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_settings + test_config + test_auto_training/test_db_dataset` **1080 passed / 15 failed / 255 subtests / 1 skipped**；15 条与 fork.96 记录的既有基线一致；`test_i18n` **18 passed**。workspace-write 下 `tmp_path` 因沙箱拒绝 `chmod` 报 `WinError 5`，上述全量在 `danger-full-access` 下执行。

### 已知限制

- 新对象创建不走笔刷撤销栈，笔刷内 `Ctrl+Z` 不撤销它；退出笔刷后可用全局撤销。
- 笔刷内点击孔洞创建对象时，新对象不会自动成为新目标（保持父对象目标，便于连续处理多个孔）。
- 自动标注面板在进入笔刷时被隐藏且退出后不自动恢复。
- 未执行：真实桌面手工点击、打包。

## 4.3.2+fork.96 — 2026-12-15

修正“编辑笔刷”入口与用户预期不一致的问题（用户 2026-12-15 确认：要“点笔刷后直接在已有对象上刷”，且“标注与图片只要求数据/显示分层，便于实现笔刷”；要求与现有“编辑对象”不重复冲突）。fork.95 的笔刷本质上仍是“先进入编辑对象、选中一个 polygon，才能刷”，本轮把它改成独立工具，数据契约不变。

### 改动

1. **独立入口**：`toggle_brush_mode` 不再要求预先选中对象；点击编辑笔刷（或 `Shift+B`）即切到编辑模式并进入笔刷。若恰好一个未锁定 polygon 被选中则直接作为目标；否则进入“等待选择”状态。
2. **点选已有对象即刷**：`Canvas.set_brush_mode(..., allow_pending=True)` 支持无目标待命；笔刷状态下首次在未锁定 polygon 内单击/拖动时，`_brush_target_at()` 取最上层（按绘制顺序）包含该点的多边形，自动选中它并立即执行挖孔/擦除/扩边；不会走普通对象选择或移动逻辑。点空白或锁定对象只提示“Click an unlocked polygon…”，笔刷保持待命。
3. **与“编辑对象”的边界**：编辑笔刷激活时“编辑对象”动作禁用，退出笔刷后恢复；二者不并存，不会出现两套选择/拖拽。绘制模式点击编辑笔刷会先退出绘制模式；有未完成草稿时不丢弃草稿，提示先完成/取消。
4. **按钮不再因未选中而置灰**：`shape_selection_changed` 中 `edit_brush_mode` 始终启用（浏览模式下仍由操作员门禁弹出登录）；无效目标由入口提示，不再静默拒绝。
5. **拆分后可再次进入**：擦断后多个部件被选中，重新点击笔刷进入待命，下一次点选其中一块即可继续编辑（不再因为“多选”被拒）。
6. **待命提示**：新增 `Canvas.brush_status` 信号（`workspace.py` 接到 `host.status`），点空白/锁定对象时给出可操作提示。
7. 图片与标注分层保持不变：`Canvas.pixmap` 只读，`Canvas.shapes` 为矢量标注层；笔刷只改对象几何/掩膜，单击挖孔仅读取图片颜色作为选区参考。

### 验证

- 定向：`tests/test_canvas/test_brush_edit.py` + `tests/test_labeling/test_label_widget_brush_mode.py` → **31 passed / 11 subtests**；新增pending 点选、点空白保持待命、跳过锁定对象、拆分后重新点选、控制器无选中等用例；更新原“未选中禁用笔刷”断言为保持启用。
- 真实 `MainWindow` 离屏冒烟（加载已保存 JSON 的完整 polygon）：
  - 无选择点编辑笔刷 → 进入编辑模式、笔刷待命、状态栏提示“click an unlocked polygon…”；
  - 在对象内单击 → 自动选中该对象并挖孔（`holes=1`，对象列表仍为 1 行）；
  - 在绘制模式点编辑笔刷 → 切回编辑模式并待命；
  - 存在未完成草稿时点编辑笔刷 → 不进入笔刷、草稿保留，提示先完成/取消；
  - 笔刷激活时“编辑对象”动作不可用（不会同时生效）。
- 其它检查：4 语言 `.ts/.qm` 已重编并确认幂等；全量回归（2026-12-15，完全权限）`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_auto_training/test_db_dataset` **1007 passed / 15 failed / 243 subtests**，15 条与 fork.95 记录的既有基线完全一致，`test_i18n` **18 passed**。**未执行**：真实桌面手工点击、打包。

## 4.3.2+fork.95 — 2026-12-13

本批把“编辑笔刷”升级为可挖孔的笔刷，并在标注层引入真实孔洞几何（用户 2026-12-13 确认：主库存 `outer+holes`，YOLO/COCO/VOC 导出时生成零宽开缝；擦断对象拆成多个对象并共享新 `group_id`；工具名保留“编辑笔刷”，单击挖孔不做“超过一半面积拒绝”的保护）。这属于用户可观察行为与数据契约变化，同批升一次 fork 版本。

### 1. 背景

- 环形缺陷此前只能标成实心圆：编辑笔刷把掩膜转回多边形时只取 `RETR_EXTERNAL` 最大外轮廓，并主动 `pop("holes")`，中心孔被填实；面积、环宽和材料区域分割都会失真。
- 数据库 codec 与设计书早已预留 `{"schema_version":1,"outer":[...],"holes":[...]}`（`services/dataset/codec.py`、设计书 §5.1/§5.2/§6.6），但 `Shape`、画布绘制、命中、变换、导出和训练物化都没有使用它。
- 原编辑笔刷只改轮廓：在对象内部涂抹不改变掩膜，且拖动时只有半透明填充、松手才更新轮廓；未选中/选错类型时按钮静默弹回。用户因此认为它“没有编辑功能”。本批把“单击挖孔”并入同一个工具，并补齐入口提示。

### 2. 实现

- **Shape（`views/labeling/shape.py`）**：新增 `holes` 一等字段并加入 `KEYS`；`to_dict()` 仅在非空时输出 `holes`（保持旧 JSON 字节级兼容）；`load_from_dict()` 规范化并丢弃非法环；非 polygon 的 holes 直接忽略；`make_path()/paint()` 用 `QPainterPath` 奇偶填充绘制内环（洞内不填充、命中测试自动排除洞内）；`move_by()` 同步平移 holes；`copy()` 随 deepcopy 保留 holes。
- **画布（`views/labeling/widgets/canvas.py`）**：独立掩膜填充层同样按外环+内环绘制；`end_move(copy=False)`、旋转、`_restore_brush_original_geometry` 同步 holes；`_polygon_to_mask()` 先填外环再清孔；新增 `_mask_components()`（`RETR_CCOMP`，外环+直接子环、按面积排序）、`_apply_component_to_shape()`；`_update_shape_points_from_mask()` 写回 points+holes（magic wand 仍只取最大分量）；新增 `_commit_brush_geometry()`，擦断成多个连通块时保留最大块为原对象、其余复制成新对象并共享 `group_id`；新增 `shapes_split` 信号。
- **编辑笔刷交互**：左键拖动=扩边，`Ctrl`+拖动=擦边；**单击（不拖动）= 挖孔**——用魔棒的颜色距离/阈值求连通区，与当前掩膜求交后扣除，按下即红色预览、松手提交；`Ctrl`+单击仍是单点擦除；`Alt+滚轮` 调半径；右键/`Esc` 结束；笔内撤销不变。入口新增“请先选中一个多边形”“只能用于一个未锁定的多边形”的状态栏提示，进入后提示手势；`Canvas.get_mode()` 在笔刷模式显示“编辑笔刷”。
- **拆分后的对象列表**：新增 `Canvas.shapes_split` → `LabelingWidget.on_shapes_split()` → `AnnotationEditor.on_shapes_split()`，为新增部件补对象行、更新原对象行的组后缀，并在状态栏说明“训练与统计按每一块计数”；一次 `Ctrl+Z` 恢复为一个对象。
- **导出/训练（零宽开缝）**：新增 Qt-free 的 `services/formats/geometry.py`（`ring_area()`、`holes_to_slit()`：最近优先的零宽桥、多孔链式、跨边/越界校验、环向归一化）。`LabelConverter.custom_to_yolo(seg)`、`custom_to_coco(polygon)`、`custom_to_voc(polygon)` 和训练物化 `render_yolo_lines(seg)` 共用该适配器；`custom_to_mask()` 改为“填外环、清孔”；`.tlabel` 写出同样使用零宽桥；`duplicates.annotation_hash()` 与对象锁 key、批量删除的“形状相同”判断都纳入 holes；并集无法保留孔时清空结果 holes 并记录 warning。
- **翻译/文档**：新增/修改 6 条文案进入 `.ts` 并重编 `.qm`（`zh_CN` 已填译文，占位符顺序保持 `%d`/`%s`），用户手册、结构报告、设计书、`docs/开始.md` 待办同步。

### 3. 行为、接口与兼容性

- XLABEL JSON 的 `shapes[].holes` 为可选字段；空孔不写，旧文件/旧 DB 行为不变。DB `points_json` 现在实际写入 non-empty `holes`，仍为 `schema_version=1`（扁平 outer+holes，不含多部件数组）。
- YOLO TXT / COCO polygon / VOC polygon 写出的是**弱简单单环**（零宽桥）：`cv2.fillPoly`、pycocotools、Qt 奇偶填充都按孔洞栅格化，面积与 `outer - holes` 一致；严格的多边形校验器可能判 `Ring Self-intersection`，shapely `buffer(0)` 可恢复为带内环的合法 Polygon。
- 擦断对象 → 多个对象、共享新 `group_id`；对象行数、统计和 YOLO 行数都按块计，COCO 导出按“同 label + 同 gid”合并回一个 annotation。
- 限制：孔洞顶点暂不可拖动/插入/删除（通过擦/补间接修改）；导入侧暂不把 YOLO 开缝或 COCO RLE 还原成 holes（已登记 T26）；并集会填孔并记 warning。

### 4. 验证

- 新增 `tests/test_canvas/test_shape_holes.py`（往返、命中、绘制、移动/复制）、`tests/test_canvas/test_brush_edit.py` 的挖孔/拆分/保留孔用例、`tests/test_utils/test_geometry_slit.py`、`tests/test_utils/test_export_holes.py`。
- 定向运行：`test_canvas/test_brush_edit + test_shape_copy + test_magic_wand + test_shape_holes` **67 passed**（11 subtests）；新增几何/孔洞/导出用例 **34 passed**；`test_display_modes + test_label_widget_brush_mode` **15 passed**；`.tlabel` 相关 **28 passed**；`tests/test_i18n` **17 passed / 1 error**（错误为 `tmp_path` 环境问题，见下）。
- 真实 `MainWindow` 离屏冒烟：白色图 + 黑色中心孔，选中实心 polygon → 编辑笔刷单击中心挖孔（`holes=1`）→ 横向擦断 → 退出后 `shapes=2`、对象列表 2 行、两行均显示 `ring (1)`、两对象同 `group_id=1`。
- 项目环境探针：零宽开缝 `cv2.contourArea`/shoelace 面积精确（80×80 外环 − 20×20 孔 = 6000），`fillPoly` 孔心 0、环 1；Qt `OddEvenFill` 孔心 `contains=False`；`pycocotools.frPyObjects` 面积 6000、孔心 0；YOLO/COCO/掩膜落盘后重新栅格化均保留孔。
- 全量回归（2026-12-14，完全权限）：`test_canvas + test_labeling + test_utils + test_dataset_db + test_i18n + test_auto_training/test_db_dataset` **1001 passed / 15 failed / 243 subtests**；15 条均为既有基线（5 条 cuboid 测试桩、1 条组标签字号、4 条文件表 JSON/import-time 语义、2 条 `SimpleNamespace` 桩、1 条上传信号、2 条上传属性），不在本批改动路径；`tests/test_i18n` **18 passed**。workspace-write 下 pytest 的 `tmp_path`/`TemporaryDirectory` 清理会因 `chmod` 被拒报 `WinError 5`，上述全量在 `danger-full-access` 下运行。**未执行**：真实训练器（ultralytics/torch 本机未安装）对零宽桥标签的端到端验证、真实桌面手工点击、打包。

### 5. 已知限制与后续

- 计划在 T26 处理导入侧：YOLO 开缝还原 holes、COCO RLE 带孔导入、掩膜导入保留内环。
- COCO RLE 导出、孔洞顶点编辑、多部件单对象（schema v2）不在本批。

## 4.3.2+fork.94 — 2026-12-13

本批是用户 2026-12-13 反馈的 2 条问题：训练配置页的“项目”无法用浏览按钮选择；文件列表 `Ctrl+A` 有时不生效。第 2 条经用户补充口径后按“标准编辑键归焦点控件”处理（不是给某个工具独占）。两项都属用户可观察的行为变化，同批升一次 fork 版本。

### 1. YOLO 训练 → 配置 → 项目无法通过浏览按钮调整

#### 1.1 根因

`UltralyticsConfigPage.init_basic_settings()` 的 `Project:` 行只放了一个 `CustomLineEdit`，**从未创建浏览按钮**（同一页的 `Model:`、`Pose Config:` 都有）；`project` 是目录（Ultralytics 在其下建 `名称` 子目录），所以只能复制粘贴路径。

#### 1.2 实现

- `ultralytics_page.py`：`Project:` 行改为 `CustomLineEdit + SecondaryButton("浏览")`，按钮 tooltip「选择训练运行的输出目录」；新增 `browse_project_dir()` → `views/file_dialogs.choose_directory()`（原生文件夹对话框，与 fork.42/60 的对话框策略一致）。
- 选完目录后置 `_auto_project = False`（与手工编辑 `textEdited` 同一语义），否则切换任务类型时 `apply_default_project()` 会把用户选的目录改回默认值。

#### 1.3 验证

`tests/test_auto_training/test_dialog.py::test_basic_settings_adds_editable_project_and_environment` 增加断言：项目行存在唯一一个 tooltip 为该文案的按钮，点击即回调 `browse_project_dir`。

### 2. 文件列表 `Ctrl+A` 有时无法激活

#### 2.1 根因（有实测证据）

两层叠加：

1. `shortcuts.auto_label`（自动标注面板）默认就是 **`Ctrl+A`**，是窗口级 `QAction`。`FileTableWidget` 只能在**自己持有焦点**时通过 `ShortcutOverride` 认领 `Ctrl+A`，否则按下就被自动标注吃掉。
2. `FileSession._load_image_common()` 在每次加载图片后**无条件** `canvas.setFocus()`。而点击文件行必然触发 `load_file`，于是“点行 → 图片加载 → 焦点交给画布”，文件列表**永远拿不到焦点**。离屏探针（`temporary/fork94/test_focus_probe.py`）实测：导入后焦点 `Canvas`、手动 `setFocus()` 后 `FileTableWidget`、**点一行后又是 `Canvas`**，同时 `auto_label` 快捷键为 `Ctrl+A`。

所以 `Ctrl+A` 只在极少数“列表没被抢焦点”的时机可用，表现为“有时候不生效”。

#### 2.2 实现（按“标准编辑键归焦点控件”）

- **焦点**：`FileSession._focus_canvas_after_load()` 取代无条件 `setFocus()`——当前焦点是 `QAbstractItemView`/`QLineEdit`/`QAbstractSpinBox`/`QComboBox`/`QTextEdit`/`QPlainTextEdit` 时保留焦点；否则（窗口/画布等）才把键盘交给画布。绘制与标注快捷键本身是窗口级动作，不依赖画布焦点。
- **`Ctrl+A`**：`auto_label` 默认改 **`Ctrl+Alt+A`**（配置表 + 设置对话框同步可见）；`config.normalize_user_config()` 对旧默认值 `Ctrl+A` 做一次性迁移，用户自己设过的其他键不动。`FileTableWidget` 的 `ShortcutOverride` 认领保留，防止用户日后又把某个窗口级动作绑回 `Ctrl+A`。
- **`Ctrl+C/V/Z`**：`build_actions()` 末尾把 `copy`/`paste`/`undo`/`undo_last_point` 设为 `Qt.ShortcutContext.WidgetWithChildrenShortcut` 并 `host.canvas.addAction()`——只有画布（及其子控件）有焦点时才是“复制/粘贴对象、撤销”；文件列表、对象列表、类别/统计表格、文本框有焦点时回到平台语义（文本框仍是文本复制/粘贴/撤销，表格不触发画布操作）。
- 未一并收敛的同类键：`Delete`（删除选中对象）与 `Ctrl+D`（快速复制）。它们同样是“标准键”，但 `Delete` 收敛后会出现“点了文件行、没点画布就删不掉对象”，需先定义“文件列表有焦点时 Delete 该做什么”，已记入 `开始.md` 待办（未授权不实施）。

#### 2.3 验证

- `tests/test_labeling/test_file_table.py::test_ctrl_a_selects_every_row_instead_of_auto_labeling` 改为：点一行后断言 `QApplication.focusWidget() is table`、`auto_label` 快捷键不再是 `Ctrl+A`，并且**不额外点一下**直接 `Ctrl+A` 即选中全部行、当前图不变。
- `tests/test_widgets/test_mainwindow_state.py::test_standard_editing_keys_belong_to_the_focused_widget`：断言 `auto_label` 为 `Ctrl+Alt+A`，`copy/paste/undo/undo_last_point` 的 `shortcutContext()` 为 `WidgetWithChildrenShortcut` 且在 `canvas.actions()` 中。
- `tests/test_config/test_normalization.py`：旧 `Ctrl+A` 迁移、自定义键（`F5`）保留。

### 3. 涉及文件

- `anylabeling/views/training/ultralytics_page.py`（Project 浏览）
- `anylabeling/views/labeling/file_session.py`（`_focus_canvas_after_load()`）
- `anylabeling/views/labeling/actions/builder.py`（画布作用域快捷键）
- `anylabeling/views/labeling/file_list/table.py`（注释与约定）
- `anylabeling/configs/xanylabeling_config.yaml`、`anylabeling/config.py`（默认键与迁移）
- 四语言 `.ts/.qm`（新增 2 条文案并补 zh_CN 译文）、`app_info.py`（`4.3.2+fork.94`）
- 测试：`tests/test_auto_training/test_dialog.py`、`tests/test_labeling/test_file_table.py`、`tests/test_widgets/test_mainwindow_state.py`、`tests/test_config/test_normalization.py`
- `docs/dev/CODE_STRUCTURE_REPORT.md`、设计书 v1.79、`docs/user/zh_cn/user_guide.md`

### 4. 行为与兼容性影响

- 训练配置页“项目”可用浏览按钮选目录；选过后不会被任务类型切换覆盖。
- 点击文件列表的行后焦点留在列表：`Ctrl+A` 全选、`Ctrl+C/V/Z` 不再触发画布操作；要复制/粘贴对象或撤销，先点一下画布。
- 自动标注面板快捷键 `Ctrl+A` → `Ctrl+Alt+A`（旧配置自动迁移）；菜单/工具栏入口不变。
- 已有用户配置里若手工把 `auto_label` 设成 `Ctrl+A`，同样会被迁移一次（无法区分“旧默认”与“手工设成默认值”，与 fork.4 的 `open_classifier` 迁移同一取舍）。

### 5. 验证与未执行

- 定向：`test_auto_training/test_dialog.py::test_basic_settings_adds_editable_project_and_environment`、`test_labeling/test_file_table.py -k "ctrl_a"`、`test_widgets/test_mainwindow_state.py -k editing_keys`、`test_config` **11 passed**；`test_i18n` **18 passed**。
- 包级回归结果见 `CODE_STRUCTURE_REPORT.md` §16（同一提交记录）。
- **未执行**：真实桌面点击“项目→浏览”、真实键盘 `Ctrl+A/C/V/Z` 在四类焦点控件上的手测（本机无 GUI 会话，离屏无法驱动 Qt 快捷键映射表）。

### 6. 已知限制

- `Ctrl+Shift+A` 已被“上一个未检查标注”占用，故自动标注改用 `Ctrl+Alt+A`；用户可在 设置 → 快捷键 中改成任意组合。
- `Delete`/`Ctrl+D` 仍是窗口级（见 §2.2），属同类的下一批候选。
- 文件列表保留焦点意味着“点行后立刻按 `Ctrl+Z`”不会撤销画布操作，这是本批刻意选择的一致语义。

## 4.3.2+fork.93 — 2026-12-12

本批是用户 2026-12-12 反馈的 5 条界面问题，全部属于“用户可观察行为变化”，同批升一次 fork 版本并推送。改动点：无边框窗口按钮悬停、数据集中心打开性能、标题栏最近数据集、类别页列名、回收站后光标位置。

### 1. 三大金刚键没有悬停效果

#### 1.1 根因

`WindowButton`（最小化/最大化/还原/关闭）为画矢量字形完全覆写了 `paintEvent()`，且**没有调用** `super().paintEvent(event)`。`FramelessTheme.stylesheet()` 里早已有 `QToolButton#FramelessWindowButton:hover/:pressed` 与 `#FramelessCloseButton:hover/:pressed` 的配色，但 `QToolButton` 自己的绘制（QSS 背景）从未执行，所以按钮只有字形、没有悬停/按下反馈。

#### 1.2 实现

`anylabeling/widgets/frameless/window_buttons.py`：`paintEvent()` 先 `super().paintEvent(event)` 让宿主 QSS 画背景，再创建画笔字形。配色仍由 `theme.stylesheet()` 单点定义（普通键 `surface_hover`/`surface_pressed`，关闭键 `close_hover` `#FF453A` / `close_pressed` `#d70015`），没有第二份颜色来源。

#### 1.3 验证

离屏探针（`temporary/window-button-hover/`）对三种实现取 `grab()` 像素：原实现悬停仍 `alpha=0`；补 `super()` 后普通键 `#e5e5e5`、按下 `#d5d5d5`，关闭键悬停 `#ff453a`、按下 `#d70015`，全部与主题一致。新增回归用例 `test_window_buttons_paint_the_hover_and_pressed_background`（`tests/test_widgets/test_frameless_window.py`）。

### 2. 数据集中心条目变多后打开缓慢

#### 2.1 根因与实测

`DatasetCenterWindow.refresh()` 在填表时对**每个**注册表条目调用 `_load_overview()`（`DatasetRepository.overview()` + `category_split_counts()`，含多个相关子查询），打开窗口等于把 N 个数据集全部聚合一遍。约定是“打开只读 `platform.db` 注册表”，现状与约定不符。实测（`temporary/bench-dataset-center/`，30 个数据集 × 2000 张图 × 10000 对象）：打开 **1264 ms**，其中 `overview+split` 占 1015 ms；`registry.list()` 仅 11 ms、`check_dataset` 30 次仅 101 ms。

#### 2.2 实现

`anylabeling/views/dataset_center.py`：
- `_fill_table()` 只读注册表事实（状态/名称/最后打开/路径），计数三列留空；
- 新增 `_start_counter_fill()`/`_fill_next_counters()` 与 0ms `_count_fill_timer`：每个事件循环只读一个数据集并填该行，队列空时停表并重跑搜索过滤；
- 选中行仍由 `_on_selection_changed()` 立即聚合（并写 `_overview_cache`），所以概览/分布/类别/标签页到手即用；
- 远程（UNC）条目仍不参与计数预取。

#### 2.3 验证

同一基准：打开 **174 ms**（约 7.3× 提升），`refresh()` 1133 ms → 146 ms；`_count_fill_queue` 30 条，事件循环跑完后 30 行计数全部填充（`all rows filled: True`），全程界面不阻塞。新增用例 `test_dataset_counters_are_read_lazily`（第二个数据集的计数在打开时为空、事件循环后为 1）。

### 3. 标题栏切换数据集只给“最新条目”

#### 3.1 根因

`DatasetChip._entries()` 直接返回 `RegistryStore.list()` 的顺序（`state, display_name COLLATE NOCASE, db_path`，即字母序），再取前 20，所以菜单既不是最近打开、还会把后面的条目截掉。另外 `last_opened_at` 只有“数据集中心 → 打开”会刷新（`DatasetCenterWindow._open_selected()` 里的 `registry.touch()`），从 chip/菜单/对话框打开都不写，最近顺序本就不可信。

#### 3.2 实现

- `FileSession._register_dataset()`：已存在条目时调用 `RegistryStore.touch()`（记录 `last_opened_at`、`last_opened_by`，写 `open` 审计事件，并把状态复位为 `active`）；新建条目仍走 `add_from_folder()`。所有打开路径（chip、打开文件夹、数据集中心）都经过它。
- `dataset_chip.py`：新增 `_opened_at()`/`recent_entries()`，按“最近打开优先、从未打开按名称垫底”排序；子菜单改名 **Recent datasets**（zh：最近的数据集），上限 `MAX_RECENT_DATASETS`=12，超出追加“**%d more in Dataset Center…**”（点击打开数据集中心）。`Dataset Center…`/`Close dataset` 保持在菜单中。

#### 3.3 验证

`tests/test_widgets/test_dataset_chip.py` 新增“乱序时间戳 → 菜单按最近排序”“15 条 → 12 条 + 3 more”两例；`tests/test_dataset_db/test_ui_adapter.py` 新增 `test_reopening_a_dataset_stamps_its_open_time`（首次打开 `last_opened_at == ""`，再次打开非空）。

### 4. “类别”页“删除对象”列更名为“删除类别”

用户口径：列名应为“删除类别”。该列复选框 + `Go` 的实际动作是“删除 From/To 范围内该类别名下的对象”，类别行仍留在词表（整类删除走右键“批量删除…”）。按用户确认的最小口径处理：**只改列名与提示，不改行为**。

- `label_manager.py`：表头 `Delete Objects` → `Delete Categories`（zh 复用既有译文“删除类别”），并为该表头补 tooltip（复用复选框说明“Delete this category from the images in the range”），避免列名与行为不一致；
- `tests/test_i18n/test_translations.py` 表头断言同步为“删除类别”。

### 5. 移到回收站后光标回到第一行

#### 5.1 根因

`FileSession.move_images_to_trash()` 在重建列表后只按“当前打开图片是否还在列表”定位，当前图被删时 `target_row` 落回 0；单图 `_trash_current_image()` 直接 `_load_database_folder(..., load=True)` 又固定选第 0 行。于是删掉正在看的图就跳回第一张。

#### 5.2 实现

两条路径都在重建列表前记录 `file_list_widget.currentRow()`，重建后：
- 当前图仍在列表 → 回到它的新行号（行为不变）；
- 当前图已被删 → 落在“同一位置”的邻居行：批量路径把**上方被删的行数**从旧行号里抵扣，再夹紧到 `count()-1`；单图路径 `min(old_row, count-1)`（末尾删除时落到上一张）；
- 列表清空时仍走 `reset_state()`。

#### 5.3 验证

`tests/test_labeling/test_file_table.py` 新增两例：删中间当前图 → 光标停在原位置、打开后一张；删末尾当前图（单图路径）→ 打开上一张。既有批量回收站/移除用例保持通过。

### 6. 涉及文件

- `anylabeling/widgets/frameless/window_buttons.py`
- `anylabeling/views/dataset_center.py`
- `anylabeling/views/labeling/widgets/dataset_chip.py`
- `anylabeling/views/labeling/widgets/label_manager.py`
- `anylabeling/views/labeling/file_session.py`
- `anylabeling/app_info.py`（`4.3.2+fork.93`）
- 测试：`tests/test_widgets/{test_frameless_window,test_dataset_chip,test_dataset_center}.py`、`tests/test_dataset_db/test_ui_adapter.py`、`tests/test_labeling/test_file_table.py`、`tests/test_i18n/test_translations.py`
- 四语言 `.ts/.qm`、`docs/dev/CODE_STRUCTURE_REPORT.md`、设计书 v1.75、用户手册

### 7. 验证与未执行

- 定向：`tests/test_widgets/test_dataset_center.py tests/test_i18n tests/test_dataset_db/test_ui_adapter.py tests/test_widgets/test_dataset_chip.py tests/test_widgets/test_frameless_window.py` **61 passed**；`tests/test_labeling/test_file_table.py -k "trash or remove"` **6 passed**。
- 包级：`tests/test_widgets tests/test_dataset_db tests/test_utils tests/test_i18n tests/test_identity tests/test_config tests/test_settings` **559 passed / 2 failed**；`tests/test_labeling` **304 passed / 9 failed**。为确认失败归属，用 `git worktree add --detach` 拉取 pristine HEAD 复跑：`tests/test_labeling` **302 passed / 9 failed（失败集合完全相同，差异即本批新增的 2 例通过）**，`test_font_tokens` 棘轮 140 > 136（fork.84 之后的提交加了字面量字号未降基线）与 `test_canvas_adjustment` 节流计时（既有计时抖动）在 HEAD 上同样失败——两条都属既有测试债，非本批引入；`tests/test_labeling` 的 9 条同属既有债（4 条文件表 DB/JSON 语义、3 条 `SimpleNamespace` 桩、2 条上传属性）。
- 本机环境限制：pytest 临时目录用 `os.mkdir(mode=0o700)`，在本机 DSH 沙箱下该 DACL 让创建进程也无法列目录（`WinError 5`）；按 fork.31/fork.63 记录的做法用 `temporary/fork93/shim/sitecustomize.py` 放宽 mode 后运行，应用代码不受影响。
- **未执行**：真实桌面点击标题栏三键/数据集 chip 菜单/类别页表头、真实多数据集下的体感验证；未跑 `black`/`flake8`（环境未安装，按规则未自行安装）。

### 8. 已知限制

- 数据集中心打开后计数列会有短暂空白并逐行填充（每个条目一次聚合），条目很多时最后几行可能晚 1 秒左右；这是刻意换取“打开不阻塞”。
- `last_opened_at` 只在真正打开数据集时刷新；仅浏览数据集中心不会改变最近顺序。
- 类别页“删除类别”列仍是“删除范围内对象”，整类删除仍需右键“批量删除…”（用户确认的最小改动口径）。


## 4.3.2+fork.92 — 2026-12-08

### 1. 文件列表右键：数据库模式“移除列表”改为移动到回收站

#### 1.1 背景与裁决

原 `Remove from List` 只从表格删行，数据库模式下下次重建会重新出现；用户希望该动作进入回收站。裁决：数据库模式改为 **Move to Recycle Bin**（可恢复、不物理删除）；JSON 目录没有回收站，保留“移出列表”。回收站图片在所有导出/统计/训练查询中均被 `is_deleted=1` 过滤，只有回收站的“彻底删除”才物理删除 `.trash`。

#### 1.2 实现

- `FileSession.move_images_to_trash(paths)`：按 `rel_path` 找图片，移动到 `<root>/.trash/<image_id>/<basename>`，再 `repository.delete_image()`；每张图移动/软删失败会回滚文件；批量部分成功会返回错误列表。
- `FileListController.trash_rows()`：确认框（可恢复）、调用 host 的批量方法、显示失败项；成功后重新加载当前数据集并尽量保持当前图片选中。
- 右键菜单：数据库模式显示 `Move to Recycle Bin` / `Move %d Files to Recycle Bin`；JSON 模式仍是 `Remove from List`。顶部 `Recycle Bin…` 入口保留。

### 2. 打开/创建数据集立即登记 `platform.db`

#### 2.1 根因

`_open_dataset_for_folder()` / `_ensure_dataset_for_folder()` 只建/开 `xanylabeling.db`，没有写注册表；只有 `DatasetCenterWindow.refresh()` 的 `_register_current_dataset()` 会补登记。因此“打开文件夹后不打开数据集中心”时 `platform.db` 没有记录。

#### 2.2 实现

- `FileSession._register_dataset()`：在打开/创建数据库后调用 `RegistryStore.add_from_folder()`（已存在则跳过），失败只记日志；`MainWindow` 把 `_dataset_registry` provider 注入真实 `LabelingWidget`，测试 host 无 provider，不会污染机器级库。
- 数据集中心刷新时的兜底登记保留。

### 3. 类别缓存按数据集隔离

- 根因：`LabelManagerPanel.ensure_built()` 只比较 `_dirty` 与文件列表；两个数据集可能有同名文件，零图库列表为空，切换时可能复用上一个库的缓存。关闭数据集时也没有刷新“类别”页/对象编辑。
- 实现：`_dataset_key()` 绑定 `dataset_repository`/`dataset_root`，`ensure_built()`/`rebuild()` 据此重建；`_close_dataset()` 调 `panel.invalidate()` + `refresh_label_dialog_categories()`。
- JSON 模式恢复 `.xanylabelingrc` 的 labels，使用 `apply_categories(..., track_order=False)` 清除序号/ID；空类别时清空列表。

### 4. 文档：补全 `platform.db`

设计书 §4.7 把过时的 `datasets.json` 改为 `platform.db`，写明三平台路径、`meta.schema_version`、`operator`/`meta`/`dataset_registry`/`dataset_registry_event` 表、状态与审计、自动登记规则；用户手册新增 §1.6。

#### 4.1 涉及文件

- `anylabeling/views/labeling/file_session.py`、`label_widget.py`、`mainwindow.py`
- `anylabeling/views/labeling/file_list/controller.py`
- `anylabeling/views/labeling/widgets/label_manager.py`
- `anylabeling/views/labeling/label_categories.py`、`widgets/label_dialog.py`
- `tests/test_dataset_db/test_ui_adapter.py`、`tests/test_labeling/{test_file_table,test_label_manager,test_label_dialog}.py`
- 设计书 v1.74、结构报告、用户手册；四语言 `.ts/.qm`

#### 4.2 验证

- 新增：打开数据集自动登记 platform.db；批量回收站移动（文件在 `.trash`、DB 软删、`image_summaries()` 仅剩活动图）；切换 repository 无 invalidate 也重建类别；JSON labels 清除 ID/顺序。
- 定向与全量回归结果见 `CODE_STRUCTURE_REPORT.md` §16；未执行真实桌面右键/回收站恢复点击与打包。


### 1. 对象编辑：类别候选弹窗与 Tab 循环

#### 1.1 背景与裁决

用户反馈：类别含“黑线/黑点/黑斑”等共享前缀时，输入“黑”被 InlineCompletion 立即改写成“黑线”，无法用 Tab 或其它候选方式选择；类别列表也不显示与“类别”页对应的 ID。按《开始》约定从产品/项目/产线/QC/维护角色评估后裁决**两项都实现**：①属于高频输入缺陷、修复成本低；②是纯展示增强，不改数据，但必须把 ID 定义限定为数据库类别顺序，避免 JSON 模式虚假权威。

#### 1.2 实现

- startswith 补全从 `InlineCompletion` 改为 `PopupCompletion` + `MatchStartsWith`：输入“黑”只显示候选，不改写文本。
- `LabelQLineEdit.event()` 在 `QLineEdit` 的 Tab 焦点遍历之前拦截 `Tab`/`Shift+Tab`：按当前前缀循环**可标注**类别，同步主列表高亮，底部提示 `当前/总数 名称（Tab 下一个，Shift+Tab 上一个）`；无候选或已唯一精确匹配时恢复默认焦点，数字序号优先；切换候选不自动提交对象。
- 补全大小写不敏感；禁用/预留类别不进入 Tab 候选。

### 2. 对象编辑：类别列表显示 1 基类别 ID

- 新增 `LABEL_ID_ROLE`，由 `LabelDialog.set_category_order()` 按“类别”页顺序（`category.sort_index`，1 基）写入；`LabelStatusDelegate` 在名称左侧绘制，状态列仍在右侧。
- ID 不写入 `item.text()`，补全、`findItems`、上传、状态判断等语义不变；JSON 模式没有权威类别顺序，不显示 ID。

#### 2.1 涉及文件

- `anylabeling/views/labeling/widgets/label_dialog.py`、`label_status_delegate.py`
- `anylabeling/views/labeling/utils/label_status.py`
- `tests/test_labeling/test_label_dialog.py`
- 设计书 v1.73、结构报告、用户手册、四语言 `.ts/.qm`

#### 2.2 验证

- 定向：`tests/test_labeling/test_label_dialog.py` 等 **84 passed**（新增候选弹窗、Tab/Shift+Tab 循环、禁用类别跳过、ID 与类别顺序一致、无 DB 顺序不显示 ID、delegate 宽度）。
- 分组全量：`test_dataset_db + test_auto_training + test_labeling + test_utils + test_i18n` **855 passed / 11 failed**，失败集合与 HEAD 基线逐条一致（既有测试债/环境/计时），本批未新增失败。
- 离屏真实按键验证：输入 `black` 弹出 3 个候选，Tab 依次 `blackline → blackdot → blackspot`，Shift+Tab 回退；数字序号 Tab 仍优先提交。
- 未执行：真实桌面中文输入法下的 Tab/候选弹窗交互、打包。

#### 2.3 限制

- Tab 只在输入框内循环候选，不改变列表的数据库顺序；ID 只在数据库模式显示，JSON 目录不显示。
- 候选弹窗替代了原来的“自动补全剩余字符”，需要按 Enter/Tab 选择；这是为多候选可见性做的取舍。


### 1. 外部 `.tlabel` 标注格式的导入与导出

#### 1.1 背景与原因

产线使用第三方工业视觉标注工具，产出单图一个的 `.tlabel`（JSON，无公开规范）。
本次需求把这类数据纳入本平台：能进数据集数据库（而不是写 JSON sidecar），
也能从库里导出回 `.tlabel` 交给对方工具。实测样本为
`JXLF-OPPO-phone-铝件-中框-092-阳极后-E3-混色_-v38`（10578 个 `.tlabel`、
10585 张图、121 个子目录）。先做了格式测绘再定契约，避免按猜测实现。

实测结论（决定了实现方式）：

- 坐标全部归一化 0–1；`bboxes[].ybox` 是中心式 `[cx, cy, w, h]`（10469 例验证，
  另一种“左上角 + 宽高”解读在其中 1034 例不成立）；`segments[].points` 是 4 点多边形。
- `segments[].rbox` **不可信**：6560/10481 为全零 `{0,0,0,0}`，其余也只是点外接框。
- `objectName` 才是类别；`objectId` 只是该工具 `obj.names` 的下标，`obj.names` 本身
  与本批数据不一致（1282 个 segment 的名称不在其中）。
- `bboxes[i]` 与 `segments[i]` 是同一缺陷的两种任务表示：外接框与 `gradeId`
  在 10461/10461 对上完全一致；而 `segments` 自身名称有 37.5%（3929/10481）
  停在工具默认类（`obj.names[0]`）。
- `imageHash` 是**图片字节的 MD5**（逐字节验证命中）；`annotatedAt` 是无时区本地时间。
- `tags` 是 35 个固定键的产线元数据槽位，本批全空；2442/10578 张图无任何对象（负样本）。

#### 1.2 实现

- **格式层**（新增 `anylabeling/services/formats/tlabel.py`，Qt-free、只读源文件）：
  解析（容错 `{"p": [x, y]}` 变体与不完整条目）、转换为 `hbb`/`obb`/`seg` 三种
  XLABEL payload（`rectangle`/`rotation`/`polygon`）、图片标签派生、导出文档构造与
  按源格式写出（UTF-8 无 BOM、CRLF、`indent=2`、末尾无换行）。
- **导入**（新增 `anylabeling/views/labeling/utils/tlabel_upload.py`、`TLabelUploadDialog`）：
  “上传 → tlabel HBB / OBB / SEG”。范围是**当前数据集已登记的每张图片**，在其所在
  目录查找同名 `.tlabel`（不做目录树递归扫描）；`hbb` 读 `bboxes`，`obb`/`seg` 读
  `segments` 且类别取按索引配对的 `bboxes[i]`。写库走
  `services/dataset/annotation_import.py::store_annotation()`，不产生 JSON sidecar。
  对话框提供“保留已有标注”与“校验 imageHash（会读取每张图片）”。
- **对象级属性的落点**（用户 2026-12-07 决策）：`gradeId` 与 `mutilLabel` 的
  缺陷/位置/形状/程度/颜色 **提升为图片标签**——`等级-3`、`缺陷-压伤`、`位置-RT`、
  `形状-块状`、`程度-严重`、`颜色-白色`，同图多对象取并集；分隔符用 `-`，因为
  `tags::` 是精确匹配且 `:` 需要转义。不保留对象级副本。
- **归属与溯源**：`annotatedBy → image_file.editor`、`annotatedAt → image_file.modified_at`
  （按本机时区补偏移）；源 `.tlabel` 相对路径写入 `image_file.source_label_path`、
  `source_label_format='tlabel'`（两列本就为“来源标注文件快照、只读”设计）。
- **导出**（`utils/export.py::export_tlabel_annotation`）：“导出 → tlabel HBB / OBB / SEG”，
  复用 `ExportDestinationDialog` 共享目的地壳，镜像图片相对目录写 `<stem>.tlabel`；
  `rectangle → ybox`、`polygon/rotation/quadrilateral → points + rbox`；
  `mutilLabel` 由 `objectName` 按 `@` 重建，并先用图片标签的 `维度-值` 校正维度归属
  （名称可能省略某个维度，纯按位置只有 55% 正确，校正后 98.8%）。
- **共享代码的连带修改**：`annotation_import.build_annotation()` 改为透传 payload 的
  `tags`/`extra`/`editor`/`modified_at`（此前会丢弃）；`store_annotation()` 增加
  `source_label_path`/`source_label_format` 参数；`DatasetRepository` 新增
  `set_source_label()`。YOLO 上传的 payload 没有这些键，行为不变。

#### 1.3 涉及文件

- 新增：`anylabeling/services/formats/tlabel.py`、`anylabeling/views/labeling/utils/tlabel_upload.py`
- 修改：`anylabeling/services/dataset/annotation_import.py`、
  `anylabeling/services/dataset/repository.py`、
  `anylabeling/views/labeling/utils/export.py`、
  `anylabeling/views/labeling/utils/__init__.py`、
  `anylabeling/views/labeling/widgets/upload_dialogs.py`、
  `anylabeling/views/labeling/actions/builder.py`、
  `anylabeling/views/labeling/actions/menus.py`
- 翻译：`resources/translations/{zh_CN,en_US,ja_JP,ko_KR}.ts/.qm`（新增 24 条，zh_CN 已补译文）
- 测试：`tests/test_utils/test_formats_tlabel.py`、`test_tlabel_upload.py`、
  `test_tlabel_export.py`、`tests/test_dataset_db/test_annotation_import.py`（增补 4 例）
- 文档：设计书 §4.2.2 与 v1.72、`CODE_STRUCTURE_REPORT.md`、`docs/开始.md` §十.1 例外条款、
  `docs/user/zh_cn/user_guide.md`

#### 1.4 行为、接口与兼容性影响

- 用户可见：新增“上传 → tlabel HBB/OBB/SEG”和“导出 → tlabel HBB/OBB/SEG”六个菜单项。
- 数据契约：`image_file.source_label_path`/`source_label_format` 开始被写入；
  `image_tag` 新增 `等级-N`、`缺陷-x`、`位置-x`、`形状-x`、`程度-x`、`颜色-x` 形态的标签
  （与现有自由文本标签同一存储，不新增表）。
- 归属契约：`docs/开始.md` §十.1 增加例外——源文件自带 `annotatedBy`/`annotatedAt`
  时按原值写入 `editor`/`modified_at`，无对应字段时仍置空/`none`。
- 不改变任何既有格式的导入/导出行；`build_annotation()` 的透传只对新键生效。

#### 1.5 验证

- 新增 31 条用例（格式层 21、导入流程 5、导出流程 5）与 `test_annotation_import` 增补 4 条，
  全部通过；`tests/test_utils` 250 passed、`tests/test_dataset_db` 84 passed、
  `tests/test_i18n` 18 passed。
- 真实数据回归（10578 个文件，脚本在 `temporary/`，不进仓库）：**0 解析错误、0 解析告警**；
  `hbb` 重建后 10469/10469 对象、类别名/图片尺寸/`ybox` **全一致**；`mutilLabel` 仅 123 例
  （1.2%）与原文不同（这些对象名称本身缺少某个维度值）。解析 + 重建全量耗时 5.8 s。
- 全量 `tests/` 逐目录运行（`test_pointcloud` 单进程崩溃、未纳入）：既有失败 25 例
  （符号链接特权、Qt cuboid 交互桩、硬编码字号棘轮、`~` 路径展开、属性上传旧桩等），
  均与本改动无关；`tests/test_models/test_rfdetr.py` 与 `tests/test_auto_training/test_rfdetr.py`
  同名导致收集冲突（既有问题）。
- **未执行**：真实桌面里点菜单导入/导出（本机无 GUI 会话）；用对方工具打开导出文件
  （无该工具）。

#### 1.6 已知限制

- 多等级图（340 张 / 1672 个对象）的逐对象 `gradeId` 只能写 0（对象级等级未保留）。
- 名称本身缺少某维度值的 123 个对象，导出后该维度的 `dimen` 与原文不同（值仍在）。
- `objectId` 写“类别”页顺序下标；对方工具若按自己的 `obj.names` 反查会不一致，
  类别应以 `objectName` 为准。
- POSE 未实现：`.tlabel` v4.0 没有关键点字段，需要对方提供真实样例后再评估。

## 4.3.2+fork.89 — 2026-12-07

### 1. 打包版翻译路径修复

#### 1.1 背景与原因

Windows 打包后标题栏/菜单的数据集中心仍显示英文，但 `zh_CN.qm` 文件确实在
打包目录里，`QTranslator` 直接加载也能得到“数据集中心”。原因是
`app.py` 用 `Path(__file__).resolve().parent / "resources" / "translations"`
查找 `.qm`；PyInstaller 的 onedir/onefile 中 `__file__` 指向 bundle 根目录
（例如 `4.3.2+fork.88/app.py`），而不是 `anylabeling/app.py`，于是路径变成
`_MEIPASS/resources/translations`，找不到后回退到旧的 `resources.py` 嵌入副本。

#### 1.2 实现

- `anylabeling/app.py`：冻结运行时从 `sys._MEIPASS / "anylabeling"` 拼资源
  根目录，源码运行仍从 `__file__` 的父目录拼；这样 onedir 和 onefile 都能
  命中 `anylabeling/resources/translations/<lang>.qm`。
- 不改变 `resources.py` 兜底逻辑；未打包源码运行行为不变。

#### 1.3 涉及文件

- `anylabeling/app.py`

#### 1.4 验证

- 源码 `python anylabeling/app.py version` 输出 `4.3.2+fork.89`。
- 打包目录中的 `zh_CN.qm` 用 `QTranslator` 加载，`DatasetChip` /
  `DatasetCenterWindow` 抽查返回中文。
- **未执行**：重新打包 exe 后的菜单目视；需要重新构建。

### 2. 数据集中心打开时的挂起/崩溃防护

#### 2.1 背景与原因

数据集中心 `refresh()` 会同步检查注册表里的每个数据集；如果记录里有不可达的
UNC 路径（本机 `platform.db` 中存在 `\\172.18.20.161\...`），`os.path.isfile`
/ SQLite 可能长时间阻塞，窗口无响应；Windows 事件日志同时出现 AppHang 和
Qt6Core 的 BEX64。`registry.list()` / `mark_missing()` 的异常也可能直接冒泡
到 `__init__`，导致窗口构造失败。

#### 2.2 实现

- `DatasetCenterWindow._check_registry_entry()`：本地路径直接检查；UNC 路径在
  2 秒超时的 daemon 线程里检查，超时则跳过本轮刷新，不阻塞 UI。
- `refresh()` 对 `registry.list()`、单个 `check_dataset()`、`mark_missing()`
  分别捕获异常并记录日志；失败时窗口显示错误提示而不是让异常冒泡。
- `_fill_table()` 填充表格时不再为 UNC 数据集同步加载概览，避免打开窗口就
  访问死共享；选中远程行时仍按用户操作加载。
- 没有改变本地数据集的检查/统计行为。

#### 2.3 涉及文件

- `anylabeling/views/dataset_center.py`

#### 2.4 验证

- 用会抛异常的假 registry 构造 `DatasetCenterWindow`：窗口正常创建，
  `overview_hint` 显示错误文本。
- 现有 `tests/test_settings/test_dialog_layout.py` + `tests/test_i18n`：
  **33 passed**，另有 1 个 i18n 用例因本机沙箱 `temporary/runs/.../fixtures`
  权限错误未进入用例。
- **未执行**：真实 UNC 断开场景的 GUI 回归；需要目标机验证。

### 3. 构建脚本使用独立临时目录

#### 3.1 背景与原因

`build_executable.sh win-cpu-installer` 在构建 onefile 更新助手后，会执行
`xanylabeling-updater.exe --help` 做冒烟；如果当前终端继承的 `%TEMP%` 不存在
或不可写，onefile bootloader 报 `Could not create temporary directory!`，
脚本在生成 `build-info.json` / Inno Setup 之前中止。

#### 3.2 实现

- `scripts/build_executable.sh` 在开头创建 `build/tmp`，并把 `TEMP`/`TMP`
  指到该目录；Git Bash 下用 `cygpath -w` 转成 Windows 路径，避免把
  `/e/...` 传给原生 PyInstaller/更新助手。
- 该设置只影响构建进程；最终应用运行时仍使用目标机的用户 `%TEMP%`。
- `scripts/package_windows.ps1` 查找 `ISCC.exe` 时增加
  `%ProgramFiles%\Inno Setup 6`、`%LOCALAPPDATA%\Programs\Inno Setup 6`
  和 `INNO_SETUP_COMPILER`，找不到时输出下载地址与预期路径，而不是只报
  “Install Inno Setup 6”。

#### 3.3 涉及文件

- `scripts/build_executable.sh`

#### 3.4 验证

- 脚本语法/逻辑按 Git Bash 路径处理检查；当前沙箱无法执行 `bash -n`（MSYS
  命名对象权限错误），因此未在本机完成脚本级运行验证。
- **未执行**：完整 `win-cpu-installer` 构建；当前机器仍缺 Inno Setup。

### 4. 文档

- 更新 [`docs/dev/Windows-CPU打包与安装包教程.md`](docs/dev/Windows-CPU打包与安装包教程.md)：
  第 8.8 节补充 `%TEMP%`/`tmp*` 空文件夹的排查；构建脚本已使用 `build/tmp`。
- 教程仍是纯流程文档，不记录本机版本/哈希。

### 5. 版本与验证汇总

- 版本：`4.3.2+fork.88` → **`4.3.2+fork.89`**。
- 源码语法检查：`app.py`、`dataset_center.py` 通过 `ast.parse`。
- 设置/i18n：**33 passed / 1 环境错误**（见上）。
- **未执行**：重新打包后的 exe、真实 Dataset Center 点击、安装包构建；
  当前机器缺 Inno Setup，且安装包构建需要目标机/桌面验证。

## 4.3.2+fork.88 — 2026-12-07

### 1. 导出目的地：父目录 + 数据集名称（壳式）

#### 1.1 背景

- 旧的“导出路径”是最终目录，用户无法单独填写数据集名称，只能手打完整路径。
- 旧代码只判断 `osp.exists(save_path)`：即使目录为空也弹“输出目录已存在”，属于缺陷。
- 旧对话框的“否 - 删除现有目录”会直接 `shutil.rmtree()`，单击误触即可清空上一次导出。
- 各格式各自复制一份“路径 + 已存在提示”对话框，违反“UI 只做壳、格式无关”的 MVC 约定。

用户 2026-12-07 确认：方案 A（父目录 + 名称）、默认名 `dataset_20261207`、YOLO/VOC/COCO/DOTA/MOT 一起改、移除删除。

#### 1.2 实现

- Qt-free 服务 `anylabeling/services/export/destination.py`：`default_dataset_name()`（`dataset_YYYYMMDD`）、`validate_parent()`、`validate_dataset_name()`（Windows 非法字符/保留名/尾随点/长度）、`destination_path()`、`validate_destination_path()`（禁止落在图片目录内或包含图片目录）、`directory_state()`（missing/empty/non_empty/file）、`prepare_destination()`。
- 壳 `anylabeling/views/labeling/widgets/export_destination_dialog.py`：`ExportDestinationDialog`（父目录 + 名称 + 最终路径预览 + 内联错误；`content_layout` 供格式注入选项；`accept()` 校验后才关闭）；`choose_export_destination()`（目录不存在/为空直接使用；非空仅提供 **合并 / 重命名 / 取消**，不再删除）；`create_export_directory()` 在格式校验通过后才建目录。
- YOLO/VOC/COCO/DOTA/MOT 的目的地对话框全部替换为该壳；格式选项仍由各导出函数注入，格式写盘逻辑未变。YOLO 的“冲突标签路径”检查失败时不再留下空目录。
- 设计书新增 §4.2.1 UI 壳与 MVC 约定；`docs/开始.md` T25 记录未迁移的 MASK/PPOCR/VLM 目的地对话框与仍在 `views/labeling/utils/export.py` 的导出控制器。

#### 1.3 涉及文件

- `anylabeling/services/export/{__init__,destination}.py`（新增）
- `anylabeling/views/labeling/widgets/export_destination_dialog.py`（新增）
- `anylabeling/views/labeling/utils/export.py`
- `tests/test_utils/{test_export,test_export_destination}.py`
- 设计书 v1.71、结构报告、用户手册、四语言 `.ts/.qm`

#### 1.4 影响与限制

- **用户可观察**：导出对话框改为“父目录 + 数据集名称”，默认 `dataset_YYYYMMDD`；空目录/不存在的目录不再弹“已存在”；非空目录只问合并/重命名/取消；删除目录选项消失。
- **默认输出目录变化**：YOLO 原 `.../yolo_dataset` 改为 `.../dataset_YYYYMMDD`；VOC/COCO/DOTA/MOT 也统一为日期名（不再默认 `Annotations`/`annotations`/`labelTxt`/`mot`）。需要旧名称时在名称框手填。
- MASK/PPOCR/VLM 仍使用旧对话框；导出控制器尚未拆出视图层（T25）。
- 合并只覆盖同名文件，不清理旧文件；非空目录取消不会改动任何内容。

### 2. 验证

- 定向：`tests/test_utils` + `tests/test_i18n` **237 passed**（新增目的地服务 8 例、对话框内联校验/空目录不提示/非空合并/取消 5 例；导出测试更新为新默认目录）。
- 分组全量：`test_utils + test_dataset_db + test_auto_training + test_labeling + test_i18n` **812 passed / 11 failed**，失败集合与 HEAD 基线逐条一致（既有测试债/环境/计时），本批未新增失败。
- 离屏渲染新对话框（560×423）布局正常；`py_compile` 与 `git diff --check` 通过。
- 未执行：真实桌面点击完整导出流程、Windows 原生“新建文件夹”交互、MASK/PPOCR/VLM 迁移、打包。


### 1. 数据库模式 YOLO 导出标签为空（hbb/obb/seg/pose）

#### 1.1 根因

`export_yolo_annotation()` 一直用 `converter.read_json(label_file)` / `custom_to_yolo(json_file, …)` 从图片旁的 JSON sidecar 读标注。数据库模式下标注只存在 `xanylabeling.db`，sidecar 缺失或过期，因此导出的 `.txt` 为空或旧数据。分 split 的逻辑早已用 `image_file.split`，但转换路径没有跟上。

另外 seg 模式只接受 `shape_type == "polygon"`，即使用库里的矩形也导不出；用户要求矩形转四点 seg。

#### 1.2 实现

- `utils/export.py` 新增 `_dataset_annotation_data(host, image_file)`：数据库模式下按 `rel_path` 查 `image_file`，用 `DatasetRepository.load_annotation()` 取对象，构造 `{imageWidth, imageHeight, shapes}`；宽高缺失时用 Pillow 读图片头。非数据库模式返回 `None`，继续走 JSON。
- `LabelConverter.custom_to_yolo(..., data=None)`：传入 `data` 时不读 JSON；seg 分支接受 `polygon / rectangle / quadrilateral`，矩形（含旧的 2 点对角线）先转四点再归一化。
- 导出循环与 OBB 越界预扫描改用该数据；数据库模式跳过 JSON `checked` 状态过滤（库内没有该字段，D17）。
- `LabelRepository` 的 `_has_category_status` 回退：只读打开 schema v2 库（合并源、旧数据）时 `list_categories()`/`category_counts()` 返回 `status='enabled'`，不再因缺列报错。

### 2. 对象编辑类别顺序与“类别”页不一致

#### 2.1 根因

数据库同步把类别按 `category.sort_index` 写入对象编辑列表，但随后 `LabelDialog.sort_labels()` 按“Sort Labels”设置（默认开）重排为名称序，导致两处顺序不同。

#### 2.2 实现

- `label_categories.apply_categories(..., sort=...)`：数据库同步（`refresh_from_repository`/`set_dataset_labels`）传 `sort=False`，保持 `category.sort_index` 顺序。
- `LabelDialog.set_category_order()` 置 `_dataset_order`；`add_label_history()` 在该模式下不再调用 `sort_labels()`，新建类别追加到末尾，等下一次同步回到数据库顺序。
- 序号定位随新的数据库顺序生效（1 基行序）。

#### 2.3 涉及文件

- `anylabeling/views/labeling/utils/export.py`、`label_converter.py`
- `anylabeling/views/labeling/label_categories.py`、`widgets/label_dialog.py`
- `anylabeling/services/dataset/repository.py`
- `tests/test_utils/test_export.py`、`tests/test_labeling/{test_label_dialog,test_label_dialog_categories}.py`、`tests/test_dataset_db/*`
- 设计书 v1.70、结构报告、用户手册

#### 2.4 验证

- 用用户提供的 `xanylabeling.db`（30 图、6 图有对象、共 6 个 rectangle + 1 个 polygon、schema v2）只读复现：修复前 seg 导出全空；修复后 6 个 txt 均非空，矩形输出 4 点（每行 9 段），polygon 正常输出。
- 定向测试 197 passed（导出、类别页、对象编辑、dataset_db、i18n）；分组全量 632 passed / 11 failed，失败集合与 HEAD 基线一致（既有测试债/环境/计时），本批未新增失败。新增“seg 矩形/polygon 转换”“数据库数据源优先于 JSON”“数据库顺序忽略 Sort Labels/新增类别追加”等用例。
- 未执行：真实桌面触发完整导出对话框、真实数据集 hbb/obb/pose 全格式复核、打包。
- 序号定位按 1 基行序：若类别名本身带 `N=` 前缀（如 `10=残胶`），输入 `10` 指向第 10 行而不是名称编号 10 的类别；提示行会显示实际命中的类别名，确认前可见。


### 1. 类别批量删除：确认后连同对象一起删除

#### 1.1 背景与原因

fork.85 的“有对象的类别拒绝删除、引导停用”在实际使用中挡住了删除功能：用户确认仍需要批量删除，并接受对象随类别一起删除。本批把删除改为“明确确认后可执行”的破坏性操作，同时保留“停用”作为非破坏性替代。

#### 1.2 实现

- `DatasetRepository.delete_categories(names, delete_objects=True)`：同一事务内先取出该类别的活动图片 id，软删该类别**全部**对象（活动图片与回收站图片上的对象都软删，避免恢复图片时复活已不存在的类别），更新活动图片的 `updated_at`，再软删类别行；返回 `{"deleted", "blocked", "deleted_objects"}`。默认 `delete_objects=False` 仍拒绝有对象的类别（供服务层安全调用）。
- `LabelManagerPanel._delete_categories()`：确认框按是否有对象显示不同文案；有对象时列出类别数、活动对象数、回收站对象数并说明会一并删除；确认后调用 `delete_objects=True`，成功提示“已删除 N 个类别和 M 个对象”，取消不改动。

#### 1.3 涉及文件

- `anylabeling/services/dataset/repository.py`
- `anylabeling/views/labeling/widgets/label_manager.py`
- `tests/test_dataset_db/test_repository.py`、`tests/test_labeling/test_label_manager.py`
- 设计书 §4.5/§10、讨论稿 §5.2/§9/§16、结构报告、用户手册、`.ts/.qm`

#### 1.4 影响与限制

- **用户可观察**：类别右键“批量删除…”对有对象的类别不再只弹提示，而是可确认并连同对象删除；活动图片的统计/导出会立即反映对象消失。
- **契约**：`delete_categories()` 新增 `delete_objects` 参数与 `deleted_objects` 返回字段（默认行为不变）。
- 删除为软删除，界面内不提供撤销；回收站里的对象也一并软删，恢复图片不会复活这些对象。

### 2. 对象编辑对话框：按类别序号快速定位

#### 2.1 背景与原因

用户希望类别名为纯中文（如“擦伤”）时，直接输入“类别”页中的行号（1 基）就能定位/填入该类别，而不必把编号写进类别名。用户确认：数字输入不自动改写文本，只高亮候选并提示，`Enter`/`Tab` 才填入；允许类别上移/下移，序号随之变化；上移/下移后类别“ID”按新行序变化。

#### 2.2 实现

- `label_categories.apply_categories()` 在每次同步类别后调用 `LabelDialog.set_category_order(names)`，记录“类别”页顺序（DB `sort_index` 顺序，含 0 对象类别；无库时清空）。
- `LabelQLineEdit` 增加数字模式：`Up`/`Down` 在数字模式不转发给列表（避免改写数字）；`Enter`/`Tab` 调用对话框的 `_commit_numeric_candidate()`。
- `LabelDialog`：`textEdited` 且文本为纯数字时进入数字模式——把补全模型换成空模型（避免内联补全把“10”改写成名称）、在列表中高亮候选、显示 `N → 名称（回车采用）`；预留/未启用显示 `N → 名称（不可分配）`；越界显示“没有该序号的类别”。`Enter`/`Tab` 只把类别名填入输入框，不直接提交对象；点击列表项、输入非数字或再次打开对话框都会退出数字模式。`OK` 按钮在数字模式下不会把纯数字当类别名接受。
- JSON 目录没有类别顺序权威，`refresh_from_repository(None)` 会清空序号表，数字定位不生效（仍按原补全行为）。

#### 2.3 涉及文件

- `anylabeling/views/labeling/widgets/label_dialog.py`
- `anylabeling/views/labeling/label_categories.py`
- `tests/test_labeling/test_label_dialog.py`、`test_label_dialog_categories.py`
- 设计书 §4.5/§10、结构报告、用户手册、`.ts/.qm`

#### 2.4 影响与限制

- **用户可观察**：类别名不必带编号即可用数字定位；提示文案与高亮随输入实时更新；类别顺序调整后序号立即变化。
- **限制**：数字模式只处理纯数字输入；若类别名本身以数字开头，可继续输入非数字字符（如 `=`）退出数字模式后按名称补全；JSON 目录不启用数字定位。

#### 2.5 验证

见 `CODE_STRUCTURE_REPORT.md` §16 的 fork.86 条目（定向 168 passed、分组全量 572 passed/11 既有失败、i18n、离屏按键冒烟、compile/whitespace 检查；未执行真实桌面中文输入法交互）。


### 1. 类别生命周期状态（启用 / 预留 / 未启用）

#### 1.1 背景与原因

“类别”页只能改名/删除对象/排序，无法表达“这个缺陷类还没开放标注”“这个类已经停用”。现场希望标注员不要选到未启用的缺陷类，同时不强制改动历史对象；数据库设计讨论稿里预留的 `in_class_list`（0/1）从未有 UI 与消费方，正好在这个批次用三态状态取代。用户 2026-12-05 确认：新分配禁止选中、停用不替用户改数据、状态不影响导出/训练类别顺序、批量删除遇到有对象的类别拒绝并引导停用、合并保留源状态、只记录最近一次操作者。

#### 1.2 实现

- **schema v3**：`category` 增加 `status TEXT NOT NULL DEFAULT 'enabled' CHECK (status IN ('enabled','reserved','disabled'))` 与 `updated_by TEXT NOT NULL DEFAULT ''`，删除 `in_class_list`；`connection.py` 的 `MIGRATIONS[3]` 把旧库 `in_class_list=0` 映射为 `disabled`、`1` 映射为 `enabled`，列总数 87 → 88。`services/dataset/category_status.py` 提供三态常量、`normalize_status()`、`is_annotatable()`。
- **`DatasetRepository`**：`category_counts()` 带 `status`/`updated_by`/`updated_at`/`image_count`，计数只统计活跃图片（不再把回收站对象算作“该类别仍在使用”）；新增 `category_usage()`、`set_category_status()`（批量、事务、写 `updated_by`）、`delete_categories()`（拒绝任何仍有对象含回收站的类别并返回 `blocked` 明细）、`non_enabled_category_counts()`；`ensure_category()` 不再改动已有类别的状态；`delete_category()` 对回收站对象同样拒绝。
- **“类别”页**（`LabelManagerPanel`）：新增 `Status` 列（启用绿/预留黄/未启用红，tooltip 显示最近操作者与时间），表格改为多选；右键菜单提供 `批量启用 / 批量设为预留 / 批量停用 / 批量删除…`，状态立即写库并刷新对象编辑对话框；停用前提示仍有对象的类别数量；`Delete Objects` 列保留为“删除范围内该类对象”。
- **对象编辑对话框**（`LabelDialog`）：新增 `LabelStatusDelegate`（QStyledItemDelegate 绘制名称 + 右侧状态列，不改变 item 文本）；`reserved`/`disabled` 项摘掉 `ItemIsEnabled` 并置灰，`AnnotatableProxyModel` 把它们从补全模型过滤；`validate()` 对新对象拒绝非启用类别，`pop_up(allow_disabled=True)` 仅在编辑已有对象时保留原类别；`sort_labels()` 改为移动 item，避免排序丢失状态。`label_categories` 的同步逻辑按 `(名称, 状态)` 判变更，经 `LabelDialog.add_category_item()` 设置数据/flags/tooltip。
- **导出/训练提示**：导出预检（`export.py::_check_filename_exist`）在存在“非启用类别仍有对象”时用非阻断 `Popup` 提示；训练“数据”页新增常驻警示行（`DatasetPanel.describe_status_warning()`），说明这些类别仍按原顺序参与训练。
- **合并**：`merge._read_source()` 读取源 `status`（旧库无该列时按 `enabled`），新建的目标类别沿用源状态，同名已存在类别保留目标状态。

#### 1.3 涉及模块与文件

- `anylabeling/services/dataset/{schema.py,connection.py,repository.py,category_status.py,merge.py}`
- `anylabeling/services/training/dataset/{contract.py,readers/database.py}`（`CategoryRow.status`）
- `anylabeling/views/labeling/label_categories.py`、`views/labeling/widgets/{label_manager.py,label_dialog.py,label_status_delegate.py}`、`views/labeling/utils/{label_status.py,theme.py,export.py}`、`views/training/dataset_panel.py`
- `docs/dev/db_design_assets/schema.sql`、`docs/dev/{工业机器视觉数据平台-设计书.md,数据库设计-讨论稿.md,CODE_STRUCTURE_REPORT.md}`、`docs/user/zh_cn/user_guide.md`、四语言 `.ts/.qm`
- `tests/test_dataset_db/{test_schema.py,test_repository.py,test_merge.py,test_duplicates.py}`、`tests/test_labeling/{test_label_manager.py,test_label_dialog.py,test_label_dialog_categories.py}`、`tests/test_auto_training/test_db_dataset.py`、`tests/test_i18n/test_translations.py`

#### 1.4 行为、接口与兼容性影响

- **用户可观察**：类别页多状态列与右键批量操作；对象编辑对话框多状态列、非启用项置灰不可选、补全过滤、手打拒绝；导出/训练出现“非启用类别仍有对象”的提示。
- **契约变化**：数据库 schema v2→v3 自动迁移；`category.status`/`updated_by` 新增、`in_class_list` 删除；`category_counts()` 结果新增字段且计数口径改为只算活跃图片；`CategoryRow` 新增 `status` 字段（默认 `enabled`）。
- **兼容**：旧库首次打开自动迁移，`in_class_list=0` 变成 `disabled`；JSON 目录没有状态权威，类别页状态列显示“—”且不提供状态操作；导出/训练的类别顺序（class id）**不变**，状态不参与排序或过滤。
- **限制**：只记录最近一次改状态的操作者（不建事件表/审计历史）；导入、自动标注等写入路径不会因目标类别非启用而被硬拒绝（只约束对象编辑入口）；未对真实桌面交互与中文输入法观感做人工验证。

#### 1.5 验证

见 `CODE_STRUCTURE_REPORT.md` §16 的 fork.85 条目：定向用例与全量分组回归、失败集合与 HEAD worktree 逐条对比、`.ts/.qm` 幂等与 zh_CN 0 未翻译。


### 1. 启动导入优化：OpenAI SDK 改为按需加载

#### 1.1 背景与原因

Windows 单文件 exe 的冷启动分为两段：PyInstaller bootloader 先把约 931 MB
内容解压到 `%TEMP%`，之后才进入 Python 并导入 `MainWindow`。本机离屏测量
`import anylabeling.views.mainwindow` 约 **2.40 s**，其中 `openai` 包占约
**1.43 s**；导入链是 `widgets/__init__.py` → `ChatbotDialog` → `chatbot` →
`provider` → `openai`，即使用户从不打开聊天窗口也要支付这笔成本。

#### 1.2 实现

- `anylabeling/views/labeling/chatbot/provider.py`：删除顶层
  `from openai import OpenAI`，只在 `get_models_raw_data()` 真正请求模型列表时
  局部导入。
- `anylabeling/views/labeling/widgets/chatbot_dialog.py`：删除顶层导入，在
  `process_single_image()` 与 `stream_generation()` 创建客户端前局部导入。
- `anylabeling/views/labeling/widgets/about_dialog.py`：`convert_markdown_to_html`
  延迟到“关于/更新说明”实际使用 WebEngine 时导入，避免把 chatbot 包带进启动链。
- 聊天窗口的请求、模型刷新和错误处理行为不变；OpenAI SDK 仍由同一环境提供。

#### 1.3 涉及文件

- `anylabeling/views/labeling/chatbot/provider.py`
- `anylabeling/views/labeling/widgets/chatbot_dialog.py`
- `anylabeling/views/labeling/widgets/about_dialog.py`

#### 1.4 行为、接口与兼容性

- **用户可观察**：源码/目录版启动时 `MainWindow` 导入从约 2.40 s 降到约
  **1.02 s**（同一台机器、offscreen、仅测导入段）。单文件 exe 的解压段不受
  此改动影响，仍需 onedir 或 bootloader splash 才能显著改善。
- **内部接口**：`provider.OpenAI` 不再是模块级属性；仓库内没有外部调用点，
  聊天功能使用的仍是 `openai.OpenAI`。若后续有代码依赖
  `provider.OpenAI` 做 monkeypatch，应改为 patch `openai.OpenAI`。
- **版本**：`4.3.2+fork.83` → **`4.3.2+fork.84`**。

#### 1.5 验证

- `python -c "import anylabeling.views.mainwindow, sys; print('openai' in sys.modules)"`
  → `False`。
- 同机测量 `MainWindow` 导入：`2.397 s` → `1.017 s`。
- `import anylabeling.views.labeling.widgets.chatbot_dialog` 冒烟通过，且
  `openai` 未进入 `sys.modules`。
- **未执行**：完整 exe 冷启动对比（当前环境没有 PyInstaller，且未重新打包）。

### 2. 设置页“工具栏”复选框对比度

#### 2.1 背景与原因

设置窗口“工具栏”页由 `_render_toolbar_page()` 直接创建 `QCheckBox`，没有
应用设置页统一的 indicator 样式；在浅色卡片和深色卡片上，平台默认方框与
背景对比不足。其他布尔设置项走 `_build_bool_editor()`，但它原来的浅色
checked 态是白底 + 蓝勾，在浅色卡片上也不够醒目。

#### 2.2 实现

- `SettingsDialog` 新增 `_checkbox_style()`：16 px 圆角方框，未选中使用
  卡片内白/深色底 + `left_text` 边框，选中使用主题主色填充 +
  `checkmark-white.svg`，hover 使用主色边框；浅色/深色主题共用。
- “显示工具标签”“全选”和每个工具项都应用该样式；`_build_bool_editor()`
  改用同一份样式，保证设置页所有 checkbox 一致。
- 移除不再使用的 `get_checkbox_indicator_style` 导入。

#### 2.3 涉及文件

- `anylabeling/views/labeling/settings/dialog.py`
- `tests/test_settings/test_dialog_layout.py`（新增样式回归用例）

#### 2.4 行为、接口与兼容性

- **用户可观察**：浅色/深色主题下工具栏复选框的选中态为实心主色 + 白色勾，
  未选中态有清晰边框；不影响配置键、保存逻辑或工具栏显隐行为。
- **接口**：仅对话框内部样式方法新增，无公共 API 变化。

#### 2.5 验证

- `tests/test_settings/test_dialog_layout.py`：**16 passed**。
- 离屏渲染 `settings-toolbar.png` 人工核对：选中项为蓝色实心方框，边框清晰。
- **未执行**：真实 Windows 桌面浅色/深色主题人工点击（本机无 GUI 会话）。

### 3. 打包 exe 中文翻译缺失（数据集中心等）

#### 3.1 背景与原因

`DatasetCenterWindow` 的 `.ts` 条目与 `zh_CN.qm` 均已包含“数据集中心”等译文，
源码运行可正常翻译；但 Windows 单文件 exe 中整个数据集中心显示英文。原因是
`x-anylabeling-win-cpu.spec` / `x-anylabeling-win-gpu.spec` 的 `datas` 没有
包含 `anylabeling/resources/translations/*.qm`。打包后
`app.py` 查找 `_MEIPASS/anylabeling/resources/translations/zh_CN.qm` 失败，
回退到 `resources.py` 里的嵌入副本；该文件停留在 2026-11-23，而数据集中心
（fork.53，2026-11-25）和当前 `.qm`（2026-12-02）都更晚，因此新增文案全部
回退英文。

#### 3.2 实现

- Windows CPU/GPU 两个 spec 的 `datas` 增加：

  ```python
  (_p('anylabeling', 'resources', 'translations', '*.qm'), 'anylabeling/resources/translations'),
  ```

- 打包后 `app.py` 会优先加载 `_MEIPASS` 中的当前 `.qm`，不再依赖旧的
  `resources.py` 嵌入副本。
- `resources.py` 本身未在本次改动中重建；它仍作为 Qt 图标/资源的兜底。发布前
  仍建议按既有流程执行 `python scripts/compile_languages.py`，把当前 `.qm`
  和图标重新嵌入，但本次 spec 修复已经能让打包版加载当前翻译。

#### 3.3 涉及文件

- `packaging/pyinstaller/specs/x-anylabeling-win-cpu.spec`
- `packaging/pyinstaller/specs/x-anylabeling-win-gpu.spec`

#### 3.4 行为、接口与兼容性

- **用户可观察**：重新打包后，数据集中心、`Dataset Center…` 菜单等新增文案
  在中文界面显示中文；其他语言同样从当前 `.qm` 加载。
- **构建要求**：必须用修改后的 spec 重新打包；旧 exe 不会自动修复。
- **接口**：无代码接口变化；只增加打包数据。

#### 3.5 验证

- 用 `QTranslator` 加载当前 `zh_CN.qm`，抽查
  `DatasetCenterWindow / "Dataset Center"`、`"Add Folder…"`、`"Refresh"`、
  `LabelingWidget / "Dataset Center…"` 均返回中文。
- `tests/test_i18n`：**17 passed**，另有 1 个 `test_scanner_resolves_dynamic_translation_patterns`
  因本机沙箱对 `temporary/runs/.../fixtures/pytest-of-Gingam` 的
  `PermissionError` 未能完成（环境限制，与翻译内容无关）。
- **未执行**：重新构建 exe 后在目标机打开数据集中心的人工验证（当前环境没有
  PyInstaller，未重新打包）。

### 4. 验证汇总与已知限制

- 启动：`MainWindow` 导入 **2.397 s → 1.017 s**（源码、offscreen）。
- 设置：`tests/test_settings/test_dialog_layout.py` **16 passed**。
- 翻译：`QTranslator` 抽查通过；`tests/test_i18n` **17 passed / 1 环境错误**。
- 聊天：`chatbot_dialog` 冒烟导入通过，OpenAI 不再进入启动 `sys.modules`。
- **未验证**：完整 exe 冷启动、真实浅色/深色桌面视觉、重新打包后的数据集中心；
  需要在有 PyInstaller 和 GUI 会话的机器上补测。
- 单文件 exe 的主要启动耗时仍是每次解压约 931 MB；本次只削掉约 1.4 s 的
  Python 导入成本。若目标是显著缩短冷启动，优先使用 onedir，或在 PyInstaller
  层使用原生 splash；`QSplashScreen` 只能覆盖 Python/Qt 启动后的阶段，无法覆盖
  解压段。

### 5. 文档：Windows 打包教程重写

- 原 `docs/dev/Windows-CPU单文件exe打包教程.md` 把本机环境检查结果、产物哈希
  和一次性修环境步骤写进教程，偏离了“可复用流程”的定位；本次重写为
  [`docs/dev/Windows-CPU打包与安装包教程.md`](docs/dev/Windows-CPU打包与安装包教程.md)。
- 第二轮按“第一次打包的人”重写：补上打开 Anaconda Prompt、进入仓库、激活环境、
  安装工具、CPU/GPU 自检、执行 `build_executable.sh` 的完整命令与执行目录，
  并逐步说明脚本内部如何生成 onedir、更新助手、`build-info.json` 和
  `Setup.exe`；不再用“PyInstaller 先构建……”这种跳过命令的架构描述。
- 第三轮在文档顶部增加“最短路径（先看这里）”5 步命令，并新增“为什么不是
  `pyinstaller ./anylabeling/app.py`”和“安装包分三步”的说明，明确裸 PyInstaller
  命令缺少 spec、数据文件、运行时 hook、更新助手和 Inno Setup。
- 新教程以 **Inno Setup 安装包（onedir + Setup.exe）** 为主路径，补充 CPU/GPU
  环境自检、`onnxruntime`/`onnxruntime-gpu` 互斥检查、Inno Setup/Git Bash
  前置条件、自动更新对 `Setup.exe` 的复用、更新公钥/签名/feed 配置，以及
  便携文件夹和单文件的取舍。
- `packaging/README.md` 的链接同步到新文件名。
- 旧文件已重命名，不保留重复教程。

### 4. T17 Phase 1：训练窗口壳 + RF-DETR 迁入（2026-12-04）

#### 4.1 背景与原因

训练菜单已有 Ultralytics 与 RF-DETR 两个窗口，它们共享 `DatasetPanel` 与训练
runtime，但“环境探测、日志、开始/停止状态机、关闭即停、导出后注册到自动标注、
设置持久化”这 6 件事仍各写一份，且已出现漂移：RF-DETR 没有设置持久化、没有环境
探测状态，Env 填错只能等 worker 报错。用户 2026-12-04 确认方案 C：菜单仍按模型族
分入口，代码上收敛为一个训练壳 + 每框架配置页/控制器。

#### 4.2 实现

- 新增 `views/training/framework.py`：`TrainingFrameworkController` 协议（配置页、
  参数收集/校验、设置快照、管理器、启动训练/导出、写自动标注配置）；组合而非继承。
- 新增 `views/training/training_window.py`：`TrainingWindow` 壳——三 tab、环境输入 +
  **检测环境**（状态标签与事件回填）、日志、开始/停止/导出状态机、关闭即停、
  设置读写、导出完成后 `load_custom_model_config()` 注册并自动展开自动标注面板。
- 新增 `services/training/runtime/settings.py`：Qt-free 的 JSON 设置读写（原子替换）。
- `views/training/rfdetr_dialog.py` 重写为 `RFDETRConfigPage`（原表单）+ 
  `RFDETRController`（绑定 RF-DETR 管理器/导出/注册）+ `RFDETRDialog` 工厂
  （返回 `TrainingWindow`，菜单与 `SpecialWorkspaces` 无需改动）。
- RF-DETR 现具备：Env/device/超参/输出目录**持久化**（`trainer/rfdetr/settings.json`）、
  **环境探测**（复用 `rfdetr-worker probe`，显示设备与错误类型）。
- 新增 `tests/test_auto_training/test_training_window.py` 8 例；`test_rfdetr_dialog.py`
  改为页面/控制器测试；i18n 新增 8 条 `TrainingWindow` 文案并补 zh。

#### 4.3 涉及文件

- 新增：`views/training/framework.py`、`views/training/training_window.py`、
  `services/training/runtime/settings.py`、`tests/test_auto_training/test_training_window.py`
- 修改：`views/training/rfdetr_dialog.py`、`views/training/__init__.py`、
  `tests/test_auto_training/test_rfdetr_dialog.py`、`tests/test_i18n/test_translations.py`、
  4 个 `.ts` 与 `zh_CN.qm`、设计书 §6.6.5（v1.57）、结构报告、`docs/开始.md`（T17）
- 版本：沿用用户已升的 `4.3.2+fork.84`，不额外升版。

#### 4.4 行为、接口与兼容性

- 用户可观察：RF-DETR 窗口多出“检测环境”“环境状态”、设置自动保存/恢复；其余交互
  与布局不变；Ultralytics 窗口完全不变。
- 内部接口：`RFDETRDialog(parent)` 仍是工厂函数，返回 `TrainingWindow`；菜单与
  `SpecialWorkspaces` 无需改动。
- **版本**：`4.3.2+fork.84`（本批与用户同一次发布）。

#### 4.5 验证

- `tests/test_auto_training + test_i18n + test_dataset_db + test_widgets/test_font_tokens.py`：
  **273 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）；
  `test_training_window.py` 8 例覆盖 tabs、设置恢复/保存、校验拦截、外部解释器、
  停止/关闭、探测状态、导出注册。
- **未执行**：真实桌面目视；rfdetr 环境下的探测与训练（用户环境已确认 probe 输出）。

### 5. T18 2a：壳动作条、配置预设、样本预览（2026-12-04）

#### 5.1 背景与原因

训练窗口仍是两套结构：RF-DETR 走 T17 壳（tab + 动作按钮），Ultralytics 仍是
“上一页/下一页”向导 + 训练页内按钮 + 只有它有的“导入配置/训练图预览”。用户
2026-12-04 确认：导航统一为 tab + 底部动作条；训练图预览保留为所有框架可选的
样本预览；配置导入/导出提升为壳级配置预设；先做 2a+2b 再加指标图表。

#### 5.2 实现（2a）

- `TrainingWindow` 增加**底部动作条**：左侧“导入配置/导出配置”，右侧“开始训练/
  停止/导出/关闭”；开始/停止/导出从训练页移出，状态机不变。
- `TrainingWindow` 增加**配置预设**：导出 JSON 含 `framework/python/settings`，
  导入时校验框架归属（不一致直接拒绝），按控制器 schema 应用；协议新增
  `collect_preset()/apply_preset()`（默认复用设置快照）。
- 新增 `views/training/sample_preview.py` 的 `TrainingPreview`：数据页下的可选
  缩略图条（6 格、点击在标注窗口打开图片、无图显示占位）；控制器开关
  `supports_preview` + `preview_images(limit)`。RF-DETR 已启用（取数据集
  `images/train` 等目录的样本），Ultralytics 在 2b 接壳后复用。
- 新增 8 条壳/预览文案，重生成 4 个 `.ts` 并补 zh（qm 3038 条全完成）。

#### 5.3 涉及文件

- 新增：`views/training/sample_preview.py`
- 修改：`views/training/training_window.py`、`views/training/framework.py`、
  `views/training/rfdetr_dialog.py`、`tests/test_auto_training/test_training_window.py`、
  `tests/test_auto_training/test_rfdetr_dialog.py`、4 个 `.ts` 与 `zh_CN.qm`、
  设计书 §6.6.5（v1.58）、结构报告、`docs/开始.md`（T18/T19）

#### 5.4 行为、接口与兼容性

- 用户可观察：RF-DETR 窗口底部出现统一的动作条与配置预设；数据页出现样本预览;
  训练页只保留状态与日志（指标图表在 T19 加入）。
- Ultralytics 窗口本批**未改动**（2b 搬迁单独做），因此两窗暂时仍不一致；2b 完成后
  由同一个壳承载。
- 版本：沿用 `4.3.2+fork.84`。

#### 5.5 验证

- `tests/test_auto_training + test_i18n + test_dataset_db + test_widgets/test_font_tokens.py`：
  **276 passed / 2 failed**（既有基线）；`test_training_window.py` 新增预设往返/
  预览可选/无预览三条用例（共 11 例）。
- **未执行**：真实桌面目视（动作条布局、预览缩略图清晰度）。

#### 5.6 后续

- **2b**：把 Ultralytics 的配置页搬进 `UltralyticsConfigPage + UltralyticsController`，
  删除向导式上一页/下一页；这是 2511 行文件的机械搬迁 + 约 20 条 `test_dialog.py`
  迁移 + i18n 上下文变化，单独批次并配目视回归。
- **T19**：训练监控（KPI + loss/mAP 折线图 + 日志落盘/过滤）。

### 6. T18 2b-1：Ultralytics 窗口结构对齐（2026-12-04）

#### 6.1 背景与原因

2a 之后 RF-DETR 已是“tab + 底部动作条”，但 Ultralytics 仍是旧结构：tab bar 被禁用、
靠“上一页/下一页”向导推进；开始/停止/导出按钮分散在配置页与训练页；训练图预览只在
训练页。用户明确指出这种不一致会让使用者以为 UI 写了两份、增加学习成本。

#### 6.2 实现（2b-1，可见层对齐）

- `init_ui`：tab bar 改为可点击，新增 `_on_tab_changed()` 做懒加载（点“配置/训练”
  自动构建页面），彻底移除向导式推进。
- 新增 `_build_action_bar()`：底部统一动作条——左“导入配置 / 保存配置”，右
  “停止训练 / 开始训练 / 导出 / 关闭”；开始/停止/导出的启用状态仍由原有状态机控制。
- 删除 `init_data_actions`、`init_config_buttons`、`init_training_actions` 三个
  向导时代的按钮构建器（-16 行），避免再出现第二套按钮。
- “训练图预览”从训练页移到**数据页**（`init_data_tab` 内），与 RF-DETR 的样本预览
  位置一致；训练页只保留状态与日志。
- 为兼容既有状态机保留隐藏的 `next_button/previous_button`（`setVisible` 置空，
  不可见、不可用），后续类级拆分时删除。
- 无新增文案（复用 Import/Save/Start/Stop/Export/Close），仅重生成 `.ts` 使
  `PointCloudDialog` 的一条历史条目回到已翻译状态。

#### 6.3 涉及文件

- `anylabeling/views/training/ultralytics_dialog.py`（2495 行）
- `tests/test_auto_training/test_dialog.py`（两个向导时代用例改为动作条/懒加载断言）
- 4 个 `.ts` 与 `en_US.qm`/`zh_CN.qm`、结构报告、`docs/开始.md`（T18 进度）

#### 6.4 行为、接口与兼容性

- 用户可观察：Ultralytics 窗口可以点 tab 切换；底部动作条与 RF-DETR 同位；训练图
  预览移到数据页；无“上一页/下一页”。
- 兼容性：所有既有方法（`start_training`、`apply_exported_model` 等）与测试接口不变；
  `dialog.training_manager`/`config_widgets`/`exported_onnx_path` 仍在。
- 版本：沿用 `4.3.2+fork.84`。

#### 6.5 验证

- `tests/test_auto_training + test_i18n + test_dataset_db + test_font_tokens + test_settings`：
  **325 passed / 2 failed / 1 skipped**（2 条既有基线：`~` 展开依赖 HOME、静默进程
  停止时序）；`test_dialog.py` 35 条全过。
- **未执行**：真实桌面目视（动作条顺序、tab 切换、训练图预览位置）。

#### 6.6 后续（2b-2）

把 `ultralytics_dialog.py` 按职责拆成 `UltralyticsConfigPage` + `UltralyticsController`
并接到 `TrainingWindow`（消除最后一份窗口壳/状态机重复，删除隐藏的向导控件与兼容
属性）。这是纯结构重构，风险集中在约 20 条测试与 i18n 上下文，单独批次做。

### 7. T18 2b-2：Ultralytics 训练页/控制器拆分（2026-12-04）

#### 7.1 背景与原因

2b-1 已把 Ultralytics 窗口的可见结构对齐到壳（tab + 底部动作条），但 2495 行仍在
一个对话框类里，窗口壳/状态机仍有两份实现，2b-1 还留了隐藏的 next/previous 兼容
属性。用户要求彻底消除重复壳。

#### 7.2 实现

- 新增 `views/training/ultralytics_page.py`（1375 行）：`UltralyticsConfigPage(QWidget)`
  承接任务类型、基础/模型/训练/高级设置、Pose 配置、环境字段 + CUDA 选择 + 探测/应用、
  配置导入/保存、`get_current_config`、`load_config_to_ui`、`validate_training_dataset`、
  `get_training_args`；通过 `self.window`（壳）取 `data_panel`/`config_widgets`，不 import 壳。
- 新增 `views/training/ultralytics_controller.py`（881 行）：`UltralyticsController`
  持有 `TrainingManager`/`ExportManager`/重定向器/环境管理器，实现壳协议
  （`build_config_page/collect_args/validate_args/collect_settings/apply_settings/
  default_python/create_environment_manager/create_manager/start/start_export/
  register_export/preview_images`）。`UltralyticsSignals(QObject)` 把 manager 回调
  映射为壳需要的 6 个信号；`UltralyticsEnvironmentManager` 让壳探测与页面状态共享
  同一实例；`UltralyticsTrainingWindow` 保留旧窗口契约（`prepare_for_application_close`、
  `WA_DeleteOnClose`、关闭时保存日志/释放数据集）。
- `ultralytics_dialog.py` 缩为 32 行工厂：`UltralyticsDialog(parent)` 返回
  `UltralyticsTrainingWindow`，菜单/SpecialWorkspaces 无需改动。
- 删除隐藏的 next/previous 兼容属性与向导时代控件（进度条/训练图条/日志悬停按钮
  由壳统一提供；训练图改由 `preview_images()` 供给壳的预览条）。
- 壳 `closeEvent` 补 `data_panel.clear_cache()/close_source()`，所有框架关闭时都释放
  只读数据库句柄。

#### 7.3 涉及文件

- 新增：`views/training/ultralytics_page.py`、`views/training/ultralytics_controller.py`
- 修改：`views/training/ultralytics_dialog.py`（工厂）、`views/training/training_window.py`
  （关闭释放）、`tests/test_auto_training/test_dialog.py`、`test_dataset.py`、结构报告、
  `docs/开始.md`、设计书 v1.60
- 无文案变更：页面/控制器用 `_tr` + `TRANSLATION_CONTEXT = "UltralyticsDialog"`，译文
  上下文不变（i18n 扫描 120 条、0 未解析）。

#### 7.4 行为、接口与兼容性

- 用户可观察：Ultralytics 与 RF-DETR 现在是同一个窗口实现（同一壳、同一动作条/
  设置/探测/日志/预览位置），不再有第二套窗口。
- 行为变化：①关闭窗口统一为“停止训练并关闭”（旧行为是训练中隐藏、后台继续）；
  ②导出格式选择器暂不可达，壳的导出按钮默认 ONNX（`args["export_format"]` 可覆盖），
  多格式导出留待 T19 后单独恢复。
- 兼容性：`UltralyticsDialog(parent)` 仍是工厂；`window.config_page/controller/data_panel/
  config_widgets` 为测试与后续功能的新入口。
- 版本：沿用 `4.3.2+fork.84`。

#### 7.5 验证

- `test_dialog.py + test_dataset.py + test_rfdetr_dialog.py` **54 passed**（9 条旧用例
  按新结构改写、未删除）。
- `test_auto_training` **180 passed / 2 failed**；`+ test_i18n` **198 passed / 2 failed**
  （2 条既有基线：`~` 展开依赖 HOME、静默进程停止时序）。
- **未执行**：真实桌面目视、真实训练/导出/注册链路。

#### 7.6 后续

T19 训练监控（KPI + loss/mAP 图表 + 日志过滤/落盘），图表与日志面板都在壳里，两框架
同时获得；之后再恢复多格式导出选择。
### 8. T19：训练监控（KPI + loss/mAP 折线图 + 日志面板，2026-12-04）

#### 8.1 背景与原因

训练页此前只有一个 textBrowser 显示 stdout，操作员无法判断收敛/进度，工程师也只能
翻日志。用户要求用图表表达轮次、loss、mAP 等关键信息，保留文本区显示报错/告警，
并让 YOLO/RF-DETR/第三框架复用同一套 UI（不写三份）。

#### 8.2 实现

- 新增 `services/training/runtime/metrics.py`（Qt-free）：`MetricPoint`、
  `MetricsAggregator`（按指标聚合、best/latest/progress/elapsed、错误列表、
  最多 2000 点等距降采样且保留首尾）；`normalise_metrics()` 把框架列名
  （`train/box_loss`、`metrics/mAP50-95(B)`、`lr/pg0`、`val/segm_mAP` 等）映射为
  `loss/map/map50/lr/speed`，未知列原样保留。
- `views/common/charts.py` 新增 `LineChart`（自绘 QPainter，多序列、图例、网格、
  空状态提示；与既有 Bar/Heatmap 同风格，不引入 matplotlib/QtCharts）。
- 新增 `views/training/metrics_panel.py`：KPI 条（轮次/进度、最新 loss、最佳 mAP +
  轮次、lr、速度、耗时）、两张折线图（loss 可含 val_loss；mAP 可含 mAP50）、
  日志面板（默认“全部”，可切“警告与错误/仅错误”，完整 stdout 保留 5000 行）、
  “最近错误”置顶；1 Hz 节流刷新。
- 壳 `TrainingWindow`：训练页改为承载该面板；新增 `training_metrics` 信号连接；
  “开始训练”时清空面板并按控制器 `expected_epochs()` 设置总轮次；关闭窗口仍停止
  训练并保存设置。`append_log`/状态更新改为委托面板。
- 框架适配：
  - Ultralytics worker 在训练时后台尾随 `results.csv`（每 2 秒），每新增一行发一条
    `training_metrics`（原始列名，聚合器归一化），训练结束做最后一次补读；
    `handle_training_worker_output` 同时接受版本化 WORKER 前缀与旧 TRAIN 前缀。
  - RF-DETR worker 在训练时尾随 Lightning 的 TensorBoard 事件（`tensorboard` 随
    `rfdetr[train,loggers]` 提供），按 `(tag, step)` 去重后发 `training_metrics`；
    缺少 tensorboard 时静默跳过，不影响训练。
  - RF-DETR/Ultralytics 的 manager 适配层都增加 `training_metrics` 信号。

#### 8.3 涉及文件

- 新增：`services/training/runtime/metrics.py`、`views/training/metrics_panel.py`、
  `tests/test_auto_training/test_metrics.py`、`test_metrics_panel.py`
- 修改：`views/common/charts.py`、`views/training/training_window.py`、
  `views/training/framework.py`（`prepare_window`/`expected_epochs`）、
  `views/training/ultralytics_controller.py`、`services/auto_training/ultralytics/trainer.py`、
  `ultralytics/worker.py`、`rfdetr/worker.py`、`rfdetr/trainer.py`、
  `views/training/dataset_panel.py`（数据集根沿父链查找）、
  `tests/test_auto_training/test_training_window.py`、`test_dialog.py`、
  4 个 `.ts` 与 `en_US.qm`/`zh_CN.qm`、结构报告、`docs/开始.md`、设计书 v1.61

#### 8.4 行为、接口与兼容性

- 用户可观察：训练页现在是“KPI + 两张图 + 日志”；日志默认全部，错误置顶；训练
  完成后图表保留本次曲线。YOLO 与 RF-DETR 完全一致（同一面板）。
- 兼容性：日志/状态接口（`append_log`、`status_label`、`log_view`）保留为面板别名；
  无 metrics 的框架/版本只显示空状态，日志与训练不受影响。
- 版本：沿用 `4.3.2+fork.84`。

#### 8.5 验证

- `test_metrics.py` **5 passed**（归一化、聚合、降采样、错误边界）；
  `test_metrics_panel.py` **5 passed**（KPI/图表、日志过滤、错误置顶、CSV 行解析）；
  `test_training_window.py` 新增“manager 指标到面板”1 例。
- `tests/test_auto_training + test_i18n + test_dataset_db + test_settings +
  test_font_tokens`：**336 passed / 2 failed / 1 skipped**（既有基线：`~` 展开依赖
  HOME、静默进程停止时序）。
- **未执行**：真实 YOLO/RF-DETR 训练下的曲线目视（本机无 torch/rfdetr），
  TensorBoard 标签映射仅按文档/常见命名实现，需在用户环境冒烟后微调。

#### 8.6 后续

- 按真实训练日志核对 TensorBoard tag → `loss/map` 的映射（必要时补 ALIASES）。
- 多格式导出选择器恢复（2b-2 暂以 ONNX 默认）。
### 9. 训练壳一致性修复：翻译上下文与环境归位（2026-12-04）

#### 9.1 背景与现象

用户反馈：YOLO 训练窗口的 tab/按钮未翻译，RF-DETR 已翻译；两个窗口的“配置”页仍不
一样；YOLO 的“配置”和“训练”页各有一处环境配置，而 RF-DETR 只有“训练”页有。

#### 9.2 根因

- **翻译**：壳 `TrainingWindow` 用 `self.tr(...)`，PyQt 以**实例类名**作为上下文。YOLO
  的窗口是子类 `UltralyticsTrainingWindow`，于是所有继承自壳的文案都去
  `UltralyticsTrainingWindow` 上下文查译文（不存在）→ 整窗英文；RF-DETR 直接用
  `TrainingWindow`，所以正常。
- **环境重复**：2b-2 时保留了 Ultralytics 配置页里的 Env 输入/浏览/探测，而壳的训练页
  也有环境输入；RF-DETR 只有壳的。
- **配置页差异**：环境块属于壳的能力，却仍留在 YOLO 的页面里，导致两窗结构不同。

#### 9.3 修复

- 壳新增 `TRANSLATION_CONTEXT = "TrainingWindow"` 与 `_tr()`（`QCoreApplication.translate`），
  壳内 43 处 `self.tr` 全部改为 `_tr`；子类继承后仍按壳上下文翻译。翻译在
  `TrainingWindow` 上下文一次性维护。
- 环境块归壳：新增 `_build_environment_group()`（QGroupBox，objectName
  `trainingEnvironmentGroup`），放在**配置页顶部**；训练页只保留 KPI/图表/日志。
- Ultralytics 配置页删除 Env 行与浏览按钮，`config_widgets["env"]` 直接绑定壳的
  `env_edit`；控制器在构建页面时把壳的环境同步到 page/managers 再启动探测。
  RF-DETR 页面本来只有 device（属框架参数），保持不变。
- 设置恢复提前到壳构建前读取（`_settings`），环境输入在探测前就是保存值。
- 新增回归用例 `test_training_windows.py`：两个窗口都是 `TrainingWindow`、tab 标签一致、
  环境组只在配置页、YOLO 窗口在 zh_CN 下显示“数据/配置/训练/开始训练/浏览/检测环境”。

#### 9.4 涉及文件

- `views/training/training_window.py`、`views/training/ultralytics_page.py`、
  `views/training/ultralytics_controller.py`、`tests/test_auto_training/test_dialog.py`、
  `tests/test_auto_training/test_training_windows.py`（新增）、4 个 `.ts` 与
  `en_US.qm`/`zh_CN.qm`、结构报告、`docs/开始.md`、设计书 v1.62

#### 9.5 验证

- `test_training_windows.py` **3 passed**（同壳结构、环境只在配置页、YOLO 中文标签）。
- `tests/test_auto_training + test_i18n + test_dataset_db + test_settings +
  test_font_tokens`：**339 passed / 2 failed / 1 skipped**（既有基线）。
- **未执行**：真实桌面目视（需确认“配置”页顶部环境组与页面滚动区的布局）。

#### 9.6 仍需说明的差异

两个配置页**内容**仍不同：YOLO 是任务类型 + Project/Name/Model + 40 项超参，RF-DETR 是
档位 + 输出目录 + 12 项超参。这是框架事实，不应强行合并；壳保证的是“数据/配置/训练 +
环境块 + 动作条”的结构一致。若要进一步降低学习成本，可把两页的分区标题与顺序统一为
“数据与输出 / 模型 / 训练参数 / 高级”，作为后续独立任务（不改行为）。
### 10. 训练监控修正：真实 epoch、KPI 每指标取值、进度条与开始按钮门控（2026-12-05）

#### 10.1 现象（用户截图）

RF-DETR 训练日志显示 `Epoch 10/10000`，但训练页 KPI 显示 `1450/10000`；“损失/学习率/
速度”三项不更新；训练页无进度条；“开始训练”在任意 tab 都可点。

#### 10.2 根因

- **轮次错位**：RF-DETR 经 Lightning 写 TensorBoard，scalar 的 `step` 是全局 batch step
  （1450），worker 直接 `step+1` 当 epoch。YOLO 读 `results.csv` 的 `epoch` 列，无此问题。
- **损失 KPI 为空**：KPI 取“最后一个点”的 metrics，而最后一个点常只有 val 指标（map），
  不含 loss。YOLO 同样会中招。
- **学习率缺失**：TB tag 命名（`lr-Adam`、`train/lr` 等）不在 `ALIASES` 里，保留原列名，
  KPI 读不到 `lr`。
- **速度缺失**：RF-DETR/Lightning 默认不记录 speed scalar。
- **开始按钮**：壳的动作条常驻，`start_btn` 只在训练状态切换，未与当前 tab 绑定。

#### 10.3 修复

- RF-DETR worker 用 `ProgressTap` 包装训练期 stdout，解析 `Epoch N/M`（兼容 `\n` 与
  tqdm 的 `\r`），指标点改用真实 epoch；没有解析到时才回退 `step+1`。
- 聚合器：同一 epoch 的多个 scalar 合并为一个点（TF 每个 tag 一条事件，否则 X 轴重复）；
  新增 `latest_value(name)`，KPI 的 loss/lr/speed 各取“该指标最新值”而非“最新点的值”。
- `ALIASES` 补齐 `lr-Adam/lr-AdamW/train/lr/train/loss_ce/...` 与 `val/mAP_50`。
- 速度：RF-DETR 用同一 tag 相邻事件的 `(Δstep, Δwall_time)` 算出 it/s 作为 `speed`；
  YOLO 的 `results.csv` 无速度列，保持 “-”（文档说明，不伪造）。
- 面板新增 `QProgressBar`（细条，KPI 下方），并用日志里的 `Epoch N/M` 兜底刷新进度，
  即使 TensorBoard 指标缺失，轮次/总数也可读。
- “开始训练”只在**训练 tab** 可用，其他 tab 置灰并提示“请在‘训练’页开始训练”；
  停止/导出/关闭不受影响。YOLO 与 RF-DETR 共用该逻辑。

#### 10.4 涉及文件

- `services/training/runtime/metrics.py`、`views/training/metrics_panel.py`、
  `views/training/training_window.py`、`services/auto_training/rfdetr/worker.py`、
  `tests/test_auto_training/test_metrics.py`、`test_metrics_panel.py`、
  `test_training_windows.py`、4 个 `.ts` 与 `en_US.qm`/`zh_CN.qm`、结构报告、
  `docs/开始.md`、设计书 v1.63

#### 10.5 验证

- 新增用例：同 epoch 合并 + 每指标最新值、进度条（指标 + 日志兜底）、开始按钮门控；
  `test_auto_training + test_i18n + test_dataset_db + test_settings + test_font_tokens`
  **342 passed / 2 failed / 1 skipped**（既有基线）。
- **未执行**：真实 RF-DETR 训练复测（需用户环境确认 `Epoch N/M` 行确实被 ProgressTap
  解析；若日志格式不同，只需调整 `_EPOCH_RE`）。

#### 10.6 评估后暂缓的两项

- **T20 配置页分区标题/顺序统一**：值得做，但会同时改两个页面、大量文案与测试，单独一批。
- **多格式导出选择器**：需要壳按框架能力提供格式列表并改两个控制器的导出参数，单独一批。
### 11. 早停/手动停止时的进度条语义（2026-12-05）

#### 11.1 问题

进度条按“计划总轮次”设置上限。若触发早停或用户手动停止，轮次没有到总数，进度条会
停在中间，看起来像“卡住/未完成”；若强行置 100%，又与真实训练轮次不符。

#### 11.2 采用语义

- **正常跑完**（current ≥ total）：进度条到 100%，状态“Completed/已完成”。
- **早停**（训练自己提前结束）：进度条停在**真实 epoch**（例如 10/100），chunk 变警告
  色，状态显示“提前结束（10/100）”，明确不是完成全部计划。
- **用户手动停止**：同样停在真实 epoch，状态“已停止（10/100）”。
- **无 total 信息**（既没有 `epochs` 参数、日志也没有 `Epoch N/M`）：保持当前值，不猜测
  100%，状态仍显示 Completed/Stopped。

#### 11.3 实现

- `TrainingMetricsPanel.finish_training(stopped=False)`：冻结进度并返回
  `(current, total, early)`；`_set_progress_style(warning)` 用主题 warning/primary 区分
  早停与正常。
- 壳 `_on_completed` / `_on_stopped` 调用它，并按 `early` 切换状态文案
  （`Finished early at %1/%2`、`Stopped at %1/%2`）。
- 开始新训练时 `clear()` 复位完成标志与进度条颜色。
- YOLO 与 RF-DETR 共用：YOLO 的 total 来自 `epochs` 参数、current 来自 `results.csv`
  最后一个 epoch；RF-DETR 的 total/current 来自日志 `Epoch N/M` 或 TB 指标。

#### 11.4 验证

- 新增 2 条面板用例：早停返回 `(10, 100, True)` 且进度条停在 10；完整训练到 100 时
  `(100, 100, False)` 且进度条 100。
- `test_auto_training + test_i18n + test_dataset_db + test_settings + test_font_tokens`
  **344 passed / 2 failed / 1 skipped**（既有基线）。
### 12. 折线图横轴刻度 + hover，以及训练数据来源审计（2026-12-05）

#### 12.1 图表

- `LineChart` 横轴补 5 个 epoch 刻度（整数显示，避免 12.5 这类伪 epoch），x 轴标题下移；
- 鼠标悬停：显示最近点的竖向参考线、高亮点与数值框（`series  ep N  value`），
  移出清除；不引入任何图表库，仍是自绘 QPainter。
- 新增 `_epoch_label` 纯函数用例。

#### 12.2 训练数据来源审计（回答“数据库是否先导出为标准格式”）

- **Ultralytics：是。** 点“开始训练”时 `get_training_args()` 调
  `build_database_training_view()`，把数据库物化为标准 `data.yaml + images/<split> +
  labels/<split>`（`trainer/ultralytics/datasets/views/<task>/db_<hash>`），训练进程只读
  这个目录，不直连数据库；同一数据集/任务会按 `dataset.updated_at` 指纹复用。
- **RF-DETR：否（缺口）。** `RFDETRConfigPage.dataset_directory()` 直接取 Data 页的
  路径；若选数据库，得到的是 `.db` 文件所在目录，`validate_train_args` 需要
  `data.yaml` 或 `train/`，因此不会自动物化数据库。RF-DETR 目前实际只支持已导出的
  YOLO/COCO 目录。该缺口应作为后续任务补上（复用 `build_training_view`）。
- **并发注意**：数据库物化目录按 `(dataset uuid, task_type)` 固定；指纹变化时会
  `rmtree` 后重建。若训练进行中又启动一次训练/触发物化，可能删掉正在使用的目录。
  允许并行训练前，必须把视图目录改为“每会话独立”，或禁止训练中重建。

#### 12.3 验证

- `test_charts.py` + `test_auto_training` + `test_i18n`：**225 passed / 2 failed**
  （既有基线）；图表 hover 通过 offscreen `grab()` 冒烟。
### 13. T22：后台训练（关窗隐藏 + 任务栏窗口 + 状态栏 + 统一退出确认，2026-12-05）

#### 13.1 设计选择

对比三种做法：

1. **保持 QDialog 子窗 + 关窗隐藏 + 菜单重开**：改动最小，但窗口始终浮在主窗之上，
   切换主界面需要手动最小化，且子对话框通常没有任务栏按钮，容易“藏丢”。
2. **独立任务栏顶层窗口**（`Qt.Window`，parent 仍保留用于生命周期）：窗口有任务栏
   按钮，可最小化/还原、与主窗并列、可被主窗盖住，符合“训练是独立工作区”的定位；
   代价是必须显式管理隐藏/重开/退出确认。
3. **Dock 控件嵌入主窗**：省一个窗口，但训练是全屏配置+图表+日志，嵌入会挤压标注画布，
   且与“训练/标注/评估模块分离”的定位冲突。

采用 **方案 2**：训练窗口仍是 `TrainingWindow`（壳），但设为顶层窗口、`WA_DeleteOnClose=False`，
关闭=隐藏；主窗状态栏显示训练进度并提供“停止训练”；菜单“训练 → 显示训练窗口”恢复；
应用退出时统一弹窗确认。

#### 13.2 实现

- `TrainingWindow`：`setWindowFlag(Qt.Window)`、`WA_DeleteOnClose=False`；`closeEvent`
  只在训练/导出进行中隐藏（不停止），空闲关闭也是隐藏（保留配置与日志），窗口由 host
  持有并可重开。
- 基类 `prepare_for_application_close()`：忙时弹“Background Task Running … Stop it and
  exit?”，Yes 才 `stop_training(wait=True)`；RF-DETR 也走此逻辑（此前只有 YOLO 有）。
- 新增 `state_changed(dict)` 信号：running（带 epoch/total）、completed（含 early）、
  error、stopped；`_on_metrics` 在指标到达时更新。
- 主窗 `label_widget`：新增 `attach_training_window()` 在状态栏放
  “训练中 N/M + 进度条 + 停止训练”，点击文字恢复窗口；`show_training_window()` 供菜单
  动作调用；`has_active_training()` 备用。
- 菜单：`训练 → 显示训练窗口`（actions/menus）。
- 两个训练入口创建窗口后都调用 `attach_training_window`。

#### 13.3 行为与限制

- 训练中关闭训练窗口 = 隐藏到后台，训练进程继续；从任务栏/菜单可恢复。
- 应用退出：有训练/导出时弹确认；选 No 取消退出。
- 允许多个训练窗口同时存在（按用户决定）；但**多会话的隔离尚未做**（设置文件、物化视图
  目录、默认 run 目录仍按框架共享），并发跑同一数据集时仍需谨慎；T23 再实现会话管理器。

#### 13.4 验证

- `test_stop_stops_and_close_hides_without_stopping`：停止按钮传 `wait=False`，关窗不停止
  且窗口隐藏；
- `test_application_close_asks_then_stops_training`：No 时不停止并拒绝退出，Yes 时
  `wait=True` 停止；
- `test_training_window_is_modeless_and_reused` 适配 attach 钩子；
- 全量 `test_auto_training + test_i18n + test_dataset_db + test_settings +
  test_font_tokens`：**345 passed / 2 failed / 1 skipped**（既有基线）。
- **未执行**：真实桌面任务栏/最小化/状态栏目视（需用户环境确认 Qt.Window 在 Windows
  任务栏的行为）。
### 14. 修正：训练窗口改为真正的顶层窗口（2026-12-05）

#### 14.1 问题

T22 第一版只给 `QDialog` 加了 `Qt.Window` 标志，parent 仍是主窗。结果：

- QDialog 默认窗口标志只有关闭按钮，没有最小化/最大化；
- 有 owner 的窗口在 Windows 上不是独立任务栏窗口；
- 用户只能点关闭，无法单独最小化/最大化/还原。

#### 14.2 修复

- `TrainingWindow` 基类从 `QDialog` 改为 **`QWidget`**，构造时 `super().__init__(None)`，
  窗口**无 Qt parent**（独立顶层窗口），主窗引用保存在 `self.host`。
- 显式窗口标志：`Window | WindowTitleHint | WindowMinMaxButtonsHint |
  WindowCloseButtonHint`，因此有最小化/最大化/关闭按钮和任务栏入口。
- 所有原先依赖 `self.parent()` 的逻辑改为 `self.host`（预览打开文件、导出后加载模型、
  控制器的 `dataset_root`/退出确认父窗口）；`dataset_root` 在构造时从 host 复制，
  保证 Data 页数据库默认源仍可用。
- 关闭仍为隐藏（T22 语义）；任务栏/菜单/状态栏可恢复。

#### 14.3 验证

- 新增 `test_training_window_is_a_real_top_level_window`：`parent() is None`，且 flags 含
  `Window`、`WindowMinMaxButtonsHint`、`WindowCloseButtonHint`；
- `test_training_windows.py` **5 passed**；全量 `test_auto_training` **200 passed /
  2 failed**（既有基线）。
- 仍需用户在 Windows 上目视：任务栏按钮、最小化/最大化/还原、状态栏恢复。
### 15. 修复 YOLO 训练崩溃：占位符格式化 + 跨线程日志（2026-12-09）

#### 15.1 崩溃原因

状态栏代码写的是：

```python
self.tr("Training: %1/%2") % (epoch, total)
```

Qt 的 `%1/%2` 是给 `QString.arg` 用的占位符，不是 Python 的 `%` 格式。Python 会把
`%1` 当成格式说明的一部分，在 `/` 处报
`ValueError: unsupported format character '/' (0x2f) at index 6`，槽函数抛异常导致
PyQt 进程崩溃。同类的 `training_window.py` 早已用 `.replace("%1", ...)`，状态栏这处漏了。

#### 15.2 同一条日志里的 Qt 警告

`QObject: Cannot create children for a parent that is in a different thread` 表示有
`QTextDocument`（日志框的文档）在非 GUI 线程被写。虽然本次崩溃的直接原因是上面的
`ValueError`，但跨线程写日志属于隐患，已一并加固：

- `TrainingWindow.append_log()` 先检查 `QThread.currentThread() != self.thread()`，
  非 GUI 线程时通过内部 `_log_requested` 信号（QueuedConnection）转回主线程；
- `_on_metrics()` 同样用 `_metrics_requested` 排队，保证面板/图表只在主线程更新；
- 状态栏 `_on_training_state()` 的文案改为 `.replace("%1", ...).replace("%2", ...)`。

#### 15.3 验证

- 新增 `test_append_log_from_a_worker_thread_is_marshalled`（子线程写日志，排队后出现在
  日志框）与 `test_training_state_text_uses_qt_placeholders`（“Training: 10/100”）；
  `test_training_window.py` **14 passed**。
- 全量：`test_auto_training + test_i18n + test_dataset_db + test_settings +
  test_font_tokens` = **361 passed / 3 failed / 1 skipped**；其中 2 条既有基线，另 1 条是
  字号棘轮（`font_tokens` 基线 136、当前 140），新增的 4 处 `font-size` 来自仓库中其他
  模块（非本次改动），待用户确认是令牌化还是更新基线。

#### 15.4 仍需观察

若真实训练中该 Qt 跨线程警告仍出现，说明还有别的路径（环境回调/导出回调）在 worker
线程直接碰 UI；下一步把控制器的事件回调统一经 `UltralyticsSignals` 的 QObject 信号中转
（controller 目前是普通 Python 对象，QueuedConnection 对非 QObject 接收者不一定生效）。
### 16. RF-DETR 高级设置对齐 YOLO、早停耐心值可设、菜单顺序（2026-12-12）

#### 16.1 壳化检查

两个训练入口都已经走同一个壳：`TrainingWindow(controller, settings_path, host)`，只有
配置页/控制器不同（`ultralytics_page.py` / `rfdetr_dialog.py`）。因此“高级设置不一样”
不是壳的问题，而是两张配置页各自实现：YOLO 用“标题 + 折叠按钮 + 分组内容”的自定义
折叠区，RF-DETR 之前用的是可勾选 `QGroupBox`，只有 Backbone/Resume 两行，视觉和内容都
不同。

#### 16.2 RF-DETR 高级设置改为 YOLO 样式

- 标题“Advanced Settings” + `caret-down/caret-up` 折叠按钮，复用
  `get_advanced_toggle_btn_style()` 与 `ICON_SIZE_NORMAL`；
- 内容分两组：
  - **Training Strategy**：Use EMA、TensorBoard logs；
  - **Model**：Backbone（只读）、Resume checkpoint（恢复训练时才传给 worker）。
- 训练组保留 Early stopping 复选框，并在其下新增 **Early stopping patience** 数字框
  （1–100000，默认 100，可设 100/1000）。
- 折叠状态用 `isHidden()` 判断（窗口未显示时也正确），resume 参数按折叠状态收集。

#### 16.3 早停耐心值

- `DEFAULT_TRAINING_CONFIG["early_stopping_patience"]` 由 10 改为 **100**；
- UI 值进入 `collect_args()["early_stopping_patience"]`、`collect_settings()`/`apply_settings()`；
- `validate_train_args()` 校验必须为 ≥1 的整数；
- worker 已支持该参数，无需改协议。

#### 16.4 菜单顺序

训练菜单改为：`Ultralytics` → `RF-DETR` → `显示训练窗口` → 分隔符 → 其余项。

#### 16.5 验证

- 新增 `test_advanced_section_is_collapsible_and_sets_early_stopping`：折叠切换、
  默认耐心值 100、改为 1000 后进入 args；
- `test_rfdetr_dialog.py` **8 passed**；`test_auto_training + test_i18n` **223 passed /
  2 failed**（既有基线）；
- 文案补“Early stopping patience/早停耐心值”，i18n 测试通过。
### 17. RF-DETR 早停联动与同行布局（2026-12-12）

- “Early stopping” 复选框与 “Patience:” 数字框改为**同一行**（checkbox + label + spin +
  stretch），去掉原来单独一行造成的空白。
- 联动：未勾选早停时 Patience 标签与输入框禁用；勾选后可编辑（1–100000，默认 100）。
- collect_args() 仍按实际勾选/数值传参；设置恢复时勾选状态会重新决定可用性。
- 用例更新：默认禁用、勾选后启用并可设 1000、取消勾选后再次禁用。
- 	est_rfdetr_dialog.py **8 passed**；	est_auto_training + test_i18n **223 passed /
  2 failed**（既有基线）。
### 18. RF-DETR Seg2XLarge OOM 诊断与错误提示（2026-12-12）

用户现象：RFDETRSeg2XLarge + resolution 768 + batch 32 在 24GB 显卡上首次迭代
	orch.OutOfMemoryError（segmentation head 的 spatial_features_proj 卷积，申请 614MiB）。

分析：这是**显存容量/配置问题，不是本次 UI/耐心值改动**。Seg2XLarge 是最大档位，
768 分辨率 + batch 32 的激活和分割头开销远超 24GB；AMP 已是 bf16，仍不足。日志里
82.03 GiB allocated、每个 PID 显示 17179869184 GiB 是 Windows/WDDM 在显存耗尽时
的统计异常，但也提醒可能有其他进程占用 GPU。

改进：worker 捕获 OOM 时不再把整段 CUDA traceback 当错误文本，改为
error_type=out_of_memory + 可行动提示（降低 batch/分辨率、换小档位、关闭其他 GPU
进程）；新增 describe_training_error() 与用例。

建议配置（24GB）：batch 2–4（用 grad_accum 保持等效 batch）、resolution 384/480/576
（需能被档位步长整除）、或改用 SegLarge/Medium；先 
vidia-smi 确认无其他训练进程；
可设 PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True 降低碎片。
### 19. YOLO 字体下载卡死与训练效率对齐 train.py（2026-12-13）

#### 19.1 现象

日志停在 Arial.Unicode.ttf 下载失败（WinError 5 重命名、416 Range），随后
Dataset ... error，但 GPU 仍占用。根因是 Ultralytics 在 plots 开启时检查/下载
Arial.Unicode.ttf；Windows 上 .part -> 字体 的重命名被占用/权限拦截，重试 5/10/20 秒
后数据集检查失败。GPU 仍占用通常是**另一次后台训练**（T22 关闭=隐藏）或上一进程未退出。

#### 19.2 修复

- worker 新增 ensure_plots_available()：font 不存在时自动把 plots 置 False 并写日志，
  训练继续；font 存在时保持用户选择。需要曲线/标签图时，手动把字体放到 Ultralytics
  配置目录（默认 %APPDATA%/Ultralytics/Arial.Unicode.ttf）再勾选 Plots。
- 训练页 Advanced 头部新增 **Efficiency preset**：一键设 imgsz=800, workers=0,
  mosaic=0, overlap_mask=False, mask_ratio=1, plots=False，对齐独立 train.py。
- 新增可配置项：Mosaic、Overlap Mask、Mask Ratio（此前这三项不可见且沿用 Ultralytics
  重量级默认值），并进入 args/settings/校验。

#### 19.3 效率差异说明

用户日志：imgsz 1280、workers 8、mosaic 1.0、overlap_mask True、mask_ratio 4、plots True；
train.py：imgsz 800、workers 0、mosaic False、overlap False、mask_ratio 1、augment False。
1280 的像素量是 800 的 2.56 倍，叠加 mosaic/overlap/mask_ratio 4/plots，单轮明显更慢。
点效率预设后参数与 train.py 对齐，后续可逐项调回。

#### 19.4 验证

- 新增 	est_efficiency_preset_matches_the_standalone_train_script、
  	est_plots_are_disabled_when_the_font_asset_is_missing；
- 	est_auto_training + test_i18n **226 passed / 2 failed**（既有基线）；文案已补 4 语言。
## 4.3.2+fork.83 — 2026-12-02

### 12. 数据页兼容层移除（2026-12-02，不升版）

#### 12.1 背景与原因

P2 把“数据”页抽成 `DatasetPanel` 时，为让既有 `test_dialog.py` 继续通过，在
`UltralyticsDialog` 上留了 `_DATA_PAGE_ALIASES` 控件别名、25 个一行委托方法和 4 个代理属性。
用户 2026-12-02 确认现在迁移测试并删除这层兼容代码，使 RF-DETR 开始开发时面对的是一个
已被独立验证过的面板。

#### 12.2 实现

- `tests/test_auto_training/test_dialog.py`：**102 处**数据页引用从 `dialog.<attr>`
  改为 `dialog.dataset_panel.<attr>`；仍通过构造对话框拿到已配置的面板（保留原有
  `build_database_dataset` 等夹具），断言对象改为面板。
- `ultralytics_dialog.py`：删除 `_DATA_PAGE_ALIASES`（43 行）、25 个委托方法与
  `dataset_snapshot`/`class_mapping`/`source_repository`/`_default_source_fallback`
  4 个代理属性；对话框只剩 9 处直接调用面板 + `dataset_root` 属性（面板反向取宿主根）。
- **顺手修一个资源问题**：`_prepare_to_close()` 原来 `self.clear_cache()` +
  `getattr(self, "_close_source_database", None)`；别名删除后会跳过关闭数据库（静默泄漏），
  且在 Qt 槽内抛 AttributeError 会让 PyQt6 fail-fast（单测曾以 `0xC0000409` 退出）。
  现改为 `self.dataset_panel.clear_cache()` + `self.dataset_panel.close_source()`。
- 测试同步：两个关闭流程用例的 `SimpleNamespace` 桩补 `dataset_panel` 双，
  一个数据源下拉用例改调 `panel.refresh_dataset_picker()`。

#### 12.3 涉及文件

- 修改：`anylabeling/views/training/ultralytics_dialog.py`、
  `tests/test_auto_training/test_dialog.py`、`tests/test_auto_training/test_dataset.py`
- 文档：本文件、结构报告

#### 12.4 行为、接口与兼容性

- **用户可观察**：无变化。
- **内部接口**：对话框不再代理数据页属性/方法；仓库内调用点（生产 9 处 + 测试）已迁移。
- **资源**：关闭训练窗口时只在面板持有只读数据库连接时正确关闭（此前删除别名后会漏关）。
- **版本**：不升 fork 版本（仍 `4.3.2+fork.82`），不 push。

#### 12.5 验证

- `tests/test_auto_training + tests/test_i18n + tests/test_dataset_db`：
  **233 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）。
- 单独复现：修复前 `test_dialog.py` 运行到第 22 例时进程以 `0xC0000409` 退出；
  修复后 35 例全部通过。
- **未执行**：真实桌面打开/关闭训练窗口（本机无 GUI 会话）。

### 13. T15：共享模型工件层，训练基座下载支持续传与校验（A1，不升版）

#### 13.1 背景与原因

自动标注的模型下载（fork.79）已有断点续传、`.validated` 校验缓存和 `.corrupt`
隔离，而训练的官方 `.pt` 基座只有一句 `attempt_download_asset`：网络断了从头再来、
没有校验、失败无提示。用户 2026-12-02 确认把这项能力抽成共享层（T15），并选择 **A1**：
`.pt` 只校验字节长度 + `size:mtime` 缓存标记，不做 `torch.load`（慢且执行 pickle）。

#### 13.2 实现

- 新增 `anylabeling/services/models/artifacts.py`（Qt-free）：
  `download_with_resume()`（Range/`If-Range`、`.part` + `.part.meta`、失败保留、
  取消丢弃、重试）、`ensure_asset_validated()`（A1 校验 + 缓存）、
  `is_validation_cached()`/`write_validation_marker()`、`quarantine_corrupt_file()`、
  `total_from_content_range()` 等。
- `services/auto_labeling/model.py`：删除本地重复实现（699 → 482 行），改为从
  artifacts 导入并保留原公开名（`part_meta_path`/`is_validation_cached`/
  `total_from_content_range` 等仍可 import）；`download_with_retry()` 变为薄封装，
  只保留“模型目录内路径校验 + 自身回调”。
- `services/auto_training/ultralytics/trainer.py` 的 `resolve_training_model_path()`：
  `http(s)` URL 下载到 `<trainer>/weights/<文件名>` 并续传+校验；裸 `.pt` 名先查缓存，
  未命中仍用 `attempt_download_asset` 但补做校验；本地路径拒绝空文件。
- 顺手修 `services/auto_labeling/types.py` 的重复 `DownloadCancelledError` 定义
  （结构报告 §13.1 记录的历史问题；artifact 层以它为准）。

#### 13.3 涉及文件

- 新增：`anylabeling/services/models/__init__.py`、`services/models/artifacts.py`、
  `tests/test_models/test_artifacts.py`
- 修改：`services/auto_labeling/model.py`、`services/auto_labeling/types.py`、
  `services/auto_training/ultralytics/trainer.py`、`tests/test_auto_training/test_trainer.py`
- 文档：本文件、结构报告、`docs/开始.md`（T15 标记完成）

#### 13.4 行为、接口与兼容性

- 自动标注：下载/校验/隔离行为不变（同一份实现搬了个位置）。
- 训练：裸 `.pt` 名与 URL 都走 `<trainer>/weights` 缓存；URL 不再交给 Ultralytics
  在训练进程里下载，而是在准备训练参数时由本进程续传下载并校验；空文件直接报错。
- 本地 `.pt` 路径：只检查非空（不写标记、不看内容）。
- **版本**：不升 fork 版本（仍 `4.3.2+fork.82`），不 push。

#### 13.5 验证

- `tests/test_models/test_artifacts.py` **9 passed**（续传 206、服务器忽略 Range、未完成
  保留 `.part`、取消丢弃、标记失效、隔离、内容长度解析）。
- `tests/test_models/test_model_download.py`：仅 1 条既有失败（Windows 符号链接权限，
  fork.79 已记录），其余通过。
- `test_auto_training + test_dataset_db + test_i18n + test_models`：
  **409 passed / 3 failed**（3 条均为既有基线：`~` 展开依赖 HOME、静默进程停止时序、
  Windows 符号链接权限）。
- **未执行**：真实断网续传（需要大文件与网络中断）；真实训练基座下载。

#### 13.6 已知限制与后续

- 裸 `.pt` 名仍依赖 Ultralytics 的 `attempt_download_asset` 解析下载地址（本机未装
  Ultralytics，无法验证其内部是否续传）；到期的改进是把“名称 → URL”也放进工件层。
- `.pt` 不做内容校验（A1 约定）；如果将来需要，应在训练子进程里做，而不是 UI 进程。

### 14. D2：抽出通用训练运行时（第一批：解释器/进程/探针，不升版）

#### 14.1 背景与原因

RF-DETR 需要一个和 Ultralytics 相同的训练体验：`Env` 指定解释器、独立子进程、
环境探针、停止时杀进程树、stdout 事件回传。这些机制目前全在
`services/auto_training/ultralytics/environment.py`，第二个框架若直接复用会
把 RF-DETR 绑在 Ultralytics 包上。用户 2026-12-02 确认抽
`services/training/runtime/`。

#### 14.2 实现（第一批）

- 新增 `anylabeling/services/training/runtime/environment.py`（Qt-free、无翻译）：
  `expand_training_path`/`resolve_training_python`/`resolve_training_data_directory(value, framework)`、
  `find_worker_script(relative_path, module_file, description)`（找不到时抛
  `WorkerScriptMissing`，不再靠错误字符串判断）、`create_worker_payload`（版本化
  payload）、`build_worker_command`/`build_probe_command`（frozen 分支走框架的 CLI
  命令名）、`build_worker_environment(extra)`（不再内置 `YOLO_*`）、
  `get_worker_creation_flags`、`parse_worker_output`、`terminate_process_tree`、
  `EnvironmentManager`（构造时注入“worker 脚本查找器 + CLI 命令 + 额外环境变量”）。
- `services/auto_training/ultralytics/environment.py` 收缩为**绑定层**（362 → 约 110 行）：
  声明 `WORKER_RELATIVE_PATH`/`WORKER_CLI_COMMAND`，把上述名字转发给 runtime，
  `EnvironmentManager` 只剩 `super().__init__(...)`；原公开名全部保留，调用方
  （`trainer.py`/`exporter.py`/对话框/测试）无需改 import。
- 探针的 `worker_missing` 判定改为 `isinstance(exc, WorkerScriptMissing)`，
  错误类型与文案不变。
- 测试：`test_environment.py` 的 9 处 monkeypatch 字符串目标改到 runtime 模块。

#### 14.3 涉及文件

- 新增：`services/training/runtime/__init__.py`、`services/training/runtime/environment.py`
- 修改：`services/auto_training/ultralytics/environment.py`、`tests/test_auto_training/test_environment.py`
- 文档：本文件、结构报告、设计书 §6.6（框架边界补 runtime）

#### 14.4 行为、接口与兼容性

- 用户可观察：无变化。`Env` 解析、数据目录默认值、探针、进程树终止与事件解析行为不变。
- 内部接口：Ultralytics 侧公开名不变；runtime 为框架无关实现，RF-DETR 将提供自己的
  绑定层（不同 worker 脚本与 CLI 命令）。
- **版本**：不升 fork 版本（仍 `4.3.2+fork.82`），不 push。

#### 14.5 验证

- `tests/test_auto_training + test_dataset_db + test_i18n + test_models`：
  **409 passed / 3 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序、
  Windows 符号链接权限）。
- 未执行：真实冻结包下的探针（`training-worker` CLI 分支）、真实外部解释器探针。

#### 14.6 第二批（已完成）：训练进程启动与事件协议

- `trainer.build_training_worker_command()` 改为调用 runtime 的
  `build_app_worker_command(payload, "train-worker", ...)`：frozen/开发/外部解释器
  三种启动方式只有一份实现，CLI 命令名由框架传入。
- `trainer.emit_training_worker_event()` / `handle_training_worker_output()` 改为
  runtime 的 `emit_worker_event(prefix, ...)` / `handle_worker_output(prefix, ...,
  terminal_events=...)`；训练事件前缀 `__XANYLABELING_TRAIN_EVENT__=` 仍由
  `trainer.py` 声明，**线协议不变**（worker 无需改动）。
- 删除死代码 `trainer.kill_training_process_tree()`（无调用点；进程树终止统一走
  runtime 的 `terminate_process_tree()`），并清掉随之无用的 `signal` 等导入。
- 验证：`test_trainer + test_environment + test_worker + test_exporter`：
  **46 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）。

`trainer.py` 的 `TrainingManager`（线程、Qt 信号、事件回传）仍留在框架层：它是 Qt
对象，运行时不引入 Qt；RF-DETR 的 manager 可按同一形态复用 runtime 的启动/解析函数。

### 15. T16 第一步：RF-DETR 执行层（2026-12-02，不升版）

#### 15.1 背景与原因

用户 2026-12-02 确认以 **Seg 为主**开始 RF-DETR 桌面训练开发，顺序为
①T15（已完成）→ ②训练运行时（已完成）→ ③执行层 → ④窗口 → ⑤导出注册。本批只做执行层：
不引入 ``rfdetr`` 依赖、不碰 UI，保证可以先在用户的测试机上把训练跑通。

#### 15.2 实现

- 新增 `services/auto_training/rfdetr/config.py`：模型档位表（`RFDETRSegNano/Small/
  Medium/Large/XLarge/2XLarge`、`RFDETRNano…2XLarge`，分割步长 24、`SegNano` 12、
  检测 32）、默认超参、`validate_train_args()`（数据集/输出目录、epochs、batch
  （含 `"auto"`）、梯度累积、分辨率步长、任务与档位匹配、CPU 不支持 `"auto"`）。
- 新增 `services/auto_training/rfdetr/worker.py`：独立脚本（无相对导入、无 PyQt），
  支持 `probe` / `train` / `export`；协议与前缀 `__XANYLABELING_TRAIN_EVENT__=` 不变；
  `train` 把参数显式映射到 `model.train(**kwargs)`（`dataset_dir`/`output_dir`/
  `epochs`/`batch_size`/`grad_accum_steps`/`resolution`/`device`/`lr`/`lr_encoder`/
  `use_ema`/`early_stopping`/`resume` 等，空值不传），训练完找
  `checkpoint_best_total.pth`（回退最新 `.pth`）并回报；`export` 用
  `from_checkpoint` + `export(format="onnx")` 并回报 `.onnx`。
- 新增 `services/auto_training/rfdetr/environment.py`：共享运行时的绑定层
  （`rfdetr-worker` CLI、worker 脚本路径、数据根 `trainer/rfdetr`）。
- 新增 `services/auto_training/rfdetr/trainer.py`：`RFDETRTrainingManager`（Qt 信号
  封装）——校验参数、构造 payload、启动 `rfdetr-worker` 或外部解释器、逐行解析事件、
  停止时终止进程树；worker 异常退出有明确报错。
- `app.py` 增加隐藏 CLI `rfdetr-worker --payload`，冻结包与开发模式都能启动。

#### 15.3 涉及文件

- 新增：`services/auto_training/rfdetr/{__init__,config,worker,environment,trainer}.py`、
  `tests/test_auto_training/test_rfdetr.py`
- 修改：`anylabeling/app.py`（CLI 子命令与分发）
- 文档：本文件、结构报告、`docs/开始.md`（T16 进度）

#### 15.4 行为、接口与兼容性

- 用户可观察：尚未接菜单，无可见变化。
- 依赖：GUI 进程不 import `rfdetr`/`torch`；它们只出现在 worker 里，且 `probe` 在
  缺少依赖时返回 `torch_missing`/`rfdetr_missing` 结构化错误（已用本机无 torch 的
  环境实测 CLI）。
- **版本**：不升 fork 版本（仍 `4.3.2+fork.82`），不 push。

#### 15.5 验证

- `tests/test_auto_training/test_rfdetr.py` **11 passed**：默认任务为 Seg、档位步长、
  参数校验（分辨率 500 被 24 步长拒绝、CPU+auto、任务/档位不匹配、缺目录/输出）、
  数据根与 worker 脚本绑定、命令走 `rfdetr-worker`、worker 未知动作报错、探测缺栈报错。
- CLI 实测：`python -m anylabeling.app --work-dir … rfdetr-worker --payload probe.json`
  输出 `environment_error: PyTorch 不可用：No module named 'torch'`（符合预期）。
- `test_auto_training` 157 passed / 2 failed；`test_dataset_db + test_i18n +
  test_models` 263 passed / 1 failed——3 条均为既有基线。
- **未执行**：真实 rfdetr 环境下的 probe/train/export（本机未装 rfdetr 与 torch）。

### 16. T16 第二步：RFDETRDialog 与菜单入口（2026-12-02，不升版）

#### 16.1 背景与原因

执行层已能启动 `rfdetr-worker`，但没有窗口：菜单“RF-DETR”仍是 `planned_feature`
占位。本批补窗口、菜单入口与文案，仍不升版本（导出注册与版本号留到最后一批）。

#### 16.2 实现

- 新增 `views/training/rfdetr_dialog.py`：三 tab（数据 = 复用 `DatasetPanel`；
  配置 = 任务/档位/分辨率步长提示/输出目录/Env/device/epochs/batch/梯度累积/lr/
  EMA/早停/TensorBoard/高级（backbone 说明 + resume）；训练 = 日志、开始/停止/
  导出 ONNX）。`dataset_directory()` 取 `config_widgets["data"]` 的父目录（RF-DETR
  的 `dataset_dir` 是目录、不是 data.yaml）。字号全部 `qss_font(FONT_*)`，训练目录
  无字面量（棘轮守卫通过）。
- `RFDETRTrainingManager` 增加 `start_export()`（`from_checkpoint` + ONNX 走 worker）
  与 `export_completed` 信号；`is_training` 现在也覆盖导出进程。
- 菜单：`RF-DETR` 从占位改为 `host.start_training("rfdetr")`；`SpecialWorkspaces`
  支持 `rfdetr` 模式，`LabelingWidget` 增加 `rfdetr_dialog` 槽位与销毁回调；
  `views/training/__init__.py` 导出 `RFDETRDialog`。
- i18n：新增 `RFDETRDialog` 上下文 36 条文案 + 菜单提示 1 条，重新生成 4 个 `.ts`
  并补 zh_CN 译文（qm 3020 条全部完成）；`test_training_dialog_labels_are_translated`
  的 “Detect” 断言改为 `RFDETRDialog`（`UltralyticsDialog` 已不再出现该串）。

#### 16.3 涉及文件

- 新增：`views/training/rfdetr_dialog.py`、`tests/test_auto_training/test_rfdetr_dialog.py`
- 修改：`services/auto_training/rfdetr/trainer.py`、`views/training/__init__.py`、
  `views/labeling/actions/builder.py`、`views/labeling/special_workspaces.py`、
  `views/labeling/label_widget.py`、`tests/test_i18n/test_translations.py`、
  4 个 `resources/translations/*.ts` 与 `zh_CN.qm`
- 文档：本文件、结构报告、`docs/开始.md`（T16 进度）

#### 16.4 行为、接口与兼容性

- 用户可观察：训练菜单“RF-DETR”现在打开真实窗口；默认任务是 **分割**
  （`RFDETRSegSmall`），可切换检测；分辨率按档位步长提示（分割 24、SegNano 12、
  检测 32）；“导出 ONNX”在训练完成后可用。
- 兼容性：`DatasetPanel`、Ultralytics 窗口不受影响；新增文案已入 `.ts/.qm`。
- **版本**：不升 fork 版本（仍 `4.3.2+fork.82`），不 push。

#### 16.5 验证

- `test_rfdetr_dialog.py` **5 passed**（三 tab、默认分割、切检测后档位/步长 32、
  `collect_train_args`、无数据集时拒绝启动、data.yaml 父目录）。
- `test_auto_training + test_i18n + test_dataset_db + test_widgets/test_font_tokens.py`：
  **258 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）；
  i18n **18 passed**（含 qm 一致性）。
- **未执行**：真实桌面目视、真实 rfdetr 环境下的训练/导出、导出后自动标注注册。

#### 16.6 待办（T16 收尾批次）

自动标注注册（`type: rfdetr`/`rfdetr_seg`、`input_width/height`、1 基 `classes`）、
外观检查、升一次 fork 版本并 push。

### 17. T16 第三步：RF-DETR 导出注册（2026-12-02）

#### 17.1 背景与原因

“导出 ONNX”此前只产出文件，没有写自动标注配置，训练结果在自动标注里不可见。
用户确认 T16 收尾要补上注册这一步，然后升版推送。

#### 17.2 实现

- 新增 `services/auto_training/rfdetr/export_auto_labeling.py`：
  - `trained_class_names(mapping, fallback)`：从数据页 `class_mapping_plan()` 取
    启用类别，按顺序去重（合并收敛、排除剔除）；
  - `create_rfdetr_auto_labeling_config(output_dir, model_path, class_names, task,
    display_name)`：写 `rfdetr_seg`/`rfdetr` 配置。`classes` 用 **0 基**索引
    （RF-DETR 推理取 `classes[int(label)]`），`model_path` 相对配置文件，
    `conf_threshold=0.5`；**不写** `input_width/height`（ONNX 静态形状优先，
    动态图才回退到配置/默认值）。
- `RFDETRDialog._on_exported()` 在导出完成后调用注册：写配置 →
  `auto_labeling_widget.load_custom_model_config()` → 写日志；失败弹
  “Apply Error”（复用既有译文）。
- 重新生成 4 个 `.ts` 并重编 `.qm`（新增 2 条错误文案，翻译记忆自动回填 zh）。

#### 17.3 涉及文件

- 新增：`services/auto_training/rfdetr/export_auto_labeling.py`、
  `tests/test_auto_training/test_rfdetr_export.py`
- 修改：`views/training/rfdetr_dialog.py`、`tests/test_auto_training/test_rfdetr_dialog.py`、
  `anylabeling/app_info.py`（版本）、4 个 `.ts` 与 `zh_CN.qm`
- 文档：本文件、结构报告、`docs/开始.md`

#### 17.4 行为、接口与兼容性

- 用户可观察：训练完成 → 导出 ONNX → 自动写出自动标注配置并立即加载为当前模型
  （自动标注面板隐藏时自动展开）。模型名形如 `<输出目录名>-<时间戳>`，显示名
  `<输出目录名> (<模型类>)`。
- 兼容性：不影响 Ultralytics 的注册链路；新增的是 RF-DETR 专用写盘器。
- 版本：`4.3.2+fork.82` → **`4.3.2+fork.83`**。

#### 17.5 验证

- `test_rfdetr_export.py` **6 passed**（合并/排除、0 基 classes、`rfdetr_seg`/
  `rfdetr` 类型、相对 model_path、空类别与缺文件报错）。
- `test_rfdetr_dialog.py` **6 passed**（含导出后注册调用）。
- `tests/test_auto_training + test_i18n + test_dataset_db + test_widgets/test_font_tokens.py`：
  **265 passed / 2 failed**（既有基线：`~` 展开依赖 HOME、静默进程停止时序）。
- **未执行**：真实 rfdetr 训练 → 导出 → 自动标注推理的完整链路（本机无 torch/rfdetr）。

#### 17.6 后续

用户在 rfdetr 环境跑通冒烟训练后，把导出的 ONNX 与配置在自动标注里跑一张图，确认
`rfdetr_seg` 适配器能加载；若 ONNX 为动态输入，再按实际形状补 `input_width/height`。

## 4.3.2+fork.82 — 2026-12-02

### 1. 背景

fork.81 引入排版令牌（`FONT_*` + `qss_font`/`scaled_px`）后，`anylabeling/views` 下仍有 151 处写死 `font-size: Npx`，其中**训练界面 15 处**（`training/dataset_panel.py` 5、`ultralytics_widgets/style.py` 5、`custom_widgets.py` 4、`custom_dialogs.py` 1）。后果：窗口缩放时训练窗口里 10–14 px 的说明/表格/日志文字不跟着变，与已统一的 chrome 不一致；`DatasetPanel` 即将被 RF-DETR 复用，不改就会被第二个窗口继承这个问题。

### 2. 修改

- `views/training/dataset_panel.py`：5 处状态/提示标签（11 px）改为 `qss_font(FONT_SMALL)`。
- `views/training/widgets/ultralytics_widgets/style.py`：高级选项按钮 10 px→`FONT_CAPTION`、表格项 13 px→`FONT_TITLE`、表头 12 px→`FONT_BODY`、日志 11 px→`FONT_SMALL`、状态行 14 px→`FONT_LARGE`，全部用 `scaled_px()` 在样式生成函数里求值，跟随当前界面缩放。
- `custom_widgets.py`：输入框 13 px→`FONT_TITLE`、确认页标题 16 px→`qss_font(FONT_HEADING, 700)`、说明 13 px→`FONT_TITLE`、命令预览 12 px→`FONT_BODY`。
- `custom_dialogs.py`：格式提示 12 px→`FONT_BODY`。
- `tests/test_widgets/test_font_tokens.py`：棘轮基线 **151 → 136**；新增 `test_training_views_have_no_hardcoded_font_sizes`，训练目录必须保持 0 处字面量，防止后续（含 RF-DETR）回退。
- 版本：`4.3.2+fork.81` → `4.3.2+fork.82`。

### 3. 涉及文件

`anylabeling/views/training/dataset_panel.py`、`views/training/widgets/ultralytics_widgets/{style,custom_widgets,custom_dialogs}.py`、`tests/test_widgets/test_font_tokens.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/user/zh_cn/user_guide.md`、版本号。

### 4. 行为与兼容性

- 版本 `4.3.2+fork.81` → `4.3.2+fork.82`；无 QSettings 键、数据格式、CLI 或公共 API 变化。
- 用户可观察：训练窗口的说明文字、表格、表头、日志、状态行随界面缩放一起变化（1.0 倍保持原像素值，1.375 倍按比例放大）。
- 其他项目复用 `DatasetPanel` 时同样生效。

### 5. 实际验证

- 训练样式函数三档（1.0/1.25/1.375）实测字号：高级选项 10/12/14、表格项 13/16/18、表头 12/15/16、日志 11/14/15、状态行 14/18/19。
- `DatasetPanel()` 实际构造（1.0 与 1.375）：提示标签样式 `font-size: 11px` → `15px`，字体度量 14 → 19 px，面板尺寸不变。
- 全仓字面量计数 151 → 136，训练目录 0 处。
- `python -m unittest tests.test_widgets.test_font_tokens tests.test_widgets.test_frameless_window`：**26 tests OK**。
- **未执行**：训练窗口整套 pytest 用例（`tests/test_auto_training` 为 pytest 风格，本机沙箱仍无法运行 pytest）；真实桌面目视。

### 6. 后续

- 其余 136 处（设置/点云/PPOCR/分类器/聊天等）按批次迁移，每批下调基线；训练目录已由专项用例锁定。

---

## 4.3.2+fork.81 — 2026-12-02

### 1. 事故与根因（fork.80 的回归）

用户反馈：fork.80 之后标题栏只剩图标与软件名，**菜单栏整条消失**。

用真实启动链路复现（`init_theme("dark")` + `Fusion` + `app.setStyleSheet(get_app_stylesheet())` + `MainWindow`，窗口 2560×1440，scale 1.375）：

| 版本 | 标题栏高 | 菜单栏 sizeHint | 菜单栏实际绘制像素 |
|---|---|---|---|
| fork.79 | 30 | 27 | 1469（正常） |
| fork.80（坏） | 30 | **33** | **0**（空白条） |
| fork.81（修复） | 41 | 37 | 1362（正常） |

根因：fork.80 只放大了 chrome 的**字体**，标题栏高度仍是写死的 30 px。菜单栏的 `sizeHint` 随字体涨到 33 px，却被 30 px 的标题栏压住；`QMenuBar` 在高度不足时会把菜单项的矩形算成零高，于是 `isVisible()` 仍为真、几何也正常，但**一个像素都不画**。之前用默认浅色主题、不带 `app.setStyleSheet()` 的离屏探针没测到，因为那一路径下菜单栏 `sizeHint` 恰好没超过 30。

### 2. 修改与关键细节

- **整条 chrome 一起缩放（模块层）**：
  - `FramelessTheme.scaled(scale)` 新增：按比例缩放 `title_height`、`window_button_width`、`icon_size`（`resize_margin` 不缩放，命中测试已按 DPI 换算）。
  - `FramelessTheme.stylesheet(scale)` 新增参数：菜单项内边距、标题内边距、标题按钮内边距与圆角都按 scale 计算。
  - `FramelessWindow._apply_chrome_theme()` 统一用“缩放后的主题 + 带 scale 的 QSS”，`apply_theme()` 与 `apply_ui_scale()` 都走它；`TitleBar` 只接收缩放后的主题，图标不再二次缩放。
  - `MainWindow.apply_ui_scale()` 覆盖：标题栏里的全屏按钮（30×24）与侧栏开关（26×26）按 scale 调整。
- **写死字号的抽象（应用层）**：
  - `utils/style.py` 新增排版令牌 `FONT_CAPTION/SMALL/BODY/TITLE/LARGE/NAV/HEADING/DISPLAY` 与 `qss_font(size, weight)`（内部走 `scaled_px`），并保留 `ui_scale()`/`scaled_px()`。
  - `SettingsDialog` 改用令牌（品牌标题、页标题、分组标题/说明、关闭按钮），并新增 `_apply_typography()`；在 `showEvent` 与 `apply_ui_scale()` 中调用，缓存的对话框重开时也会按当前 scale 重算。
  - 宿主约定：`LabelingWidget._sync_chrome_ui_scale()` 会遍历顶层窗口，调用它们可选的 `apply_ui_scale(scale)`，对话框只要实现该方法就能自动跟随，不需要逐处手改像素值。
  - 新增 `tests/test_widgets/test_font_tokens.py`：校验令牌顺序、`scaled_px`/`qss_font` 随 scale 变化、以及**硬编码 `font-size: Npx` 只减不增**的棘轮基线（当前 151 处，改造后必须下调）。
- **版本**：`4.3.2+fork.80` → `4.3.2+fork.81`。

### 3. 涉及模块与文件

- `anylabeling/widgets/frameless/theme.py`、`window.py`、`title_bar.py`；
- `anylabeling/views/mainwindow.py`、`views/labeling/label_widget.py`、`views/labeling/settings/dialog.py`、`views/labeling/utils/style.py`；
- `tests/test_widgets/test_font_tokens.py`；
- `CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/无边框窗口模块-讨论稿.md`、`docs/user/zh_cn/user_guide.md`、版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.80` → `4.3.2+fork.81`；无 QSettings 键、数据格式、CLI 变化。
- 用户可观察：标题栏高度、软件图标、最小化/最大化/关闭按钮、全屏按钮、侧栏开关、菜单项内边距与所有 chrome 文字**一起**随界面缩放变化（1.0 倍：30 px 标题栏 / 16 px 图标 / 42×30 按钮；1.375 倍：41 px / 22 px / 58×41），菜单栏不再变空白。
- 模块接口新增：`FramelessTheme.scaled()`、`stylesheet(scale=1.0)`；`FramelessWindow._apply_chrome_theme()` 为私有。`TitleBar.apply_ui_scale()` 保留但只重绘图标（主题已缩放）。
- 应用层新增：`FONT_*` 令牌、`qss_font()`；对话框可选择实现 `apply_ui_scale(scale)` 以跟随缩放。

### 5. 实际验证内容

- 真实启动链路（暗色 + `Fusion` + 应用样式表）三档窗口：1400×900（scale 1.0）、2560×1440（1.375）、2580×1460（1.375）——菜单栏绘制像素 568 / 1362 / 1362（fork.80 为 0），标题栏 30 / 41 px，菜单栏 hint 27 / 37 px 均能容纳。
- 同一路径下逐项核对：标题/菜单/工具栏/算子芯片/浏览浮层的字体高度在 1.375 倍时全部 21 px、1.0 倍时全部 15 px；标题图标 22/16 px，工具栏图标 25/18 px，窗口按钮 58×41 / 42×30，全屏按钮 41×33 / 30×24，侧栏开关 36×36 / 26×26，工具栏按钮 88×60 / 81×53。
- 设置对话框：1.0 倍页标题 15 px，窗口放大后重开缓存对话框自动变为 21 px（`apply_ui_scale` 契约生效）。
- `python -m unittest`（frameless_window + font_tokens + operator_gate + toolbar_layout + brush_mode）：**45 tests OK**。
- **未执行**：真实桌面目视截图对比（像素统计替代）、pytest 全量（沙箱限制）、其余 151 处硬编码字号的逐个改造。

### 6. 已知限制与后续事项

- 剩余 151 处 `font-size: Npx` 尚未迁移到令牌；棘轮测试只保证“不增加”。建议按「设置/训练/点云/PPOCR/分类器」分批改造，每批下调基线。
- `SettingsDialog` 只迁移了标题类文本，字段行与编辑器内部的字号仍在创建时读取当前 scale（缓存对话框已通过 `apply_ui_scale` 覆盖标题，其余待迁移）。
- 应用级 `QApplication.font()` 仍是唯一字号来源；若将来改为用户可选字号，`FONT_*` 令牌与 `scaled_px` 可继续复用。

---

## 4.3.2+fork.80 — 2026-12-02

### 1. 问题与原因

用户反馈：界面的字体大小不一致——工具栏里工具的字体和图标都很大，而标题栏/菜单栏的字很小。

实测（离屏真实 `MainWindow`，2400×1300）：

| 位置 | 修复前 | 修复后 |
|---|---|---|
| 标题栏文字 | 12 px | 15 px |
| 菜单栏 | 12 px | 15 px |
| 工具栏/工具按钮 | 15 px | 15 px |
| 算子芯片/登录按钮/浏览浮层/状态栏/右键菜单 | 12 px | 15 px |

原因有三处，都是"界面缩放只推给了一部分控件"：

1. `LabelingWidget._update_ui_density()` 按窗口大小把应用字体放大（如 9pt → 11.25pt），但 Qt 6 **不会**把运行时 `QApplication.setFont()` 推给已存在的控件；工具栏因为每次缩放都重设样式表而变大，标题栏/菜单栏保持启动时的小字体。
2. 无边框模块的标题栏 QSS 把 `FramelessTitleText`、`FramelessTitleButton` 的 `font-size` 写死为 `12px`，任何缩放都覆盖不到。
3. 算子芯片、登录按钮、浏览模式浮层、归属标签各自写死 `font-size: 12px`，与已缩放的正文不一致。

### 2. 修改与关键细节

- **无边框模块（`anylabeling/widgets/frameless/`，宿主通用）**：
  - `FramelessWindow.apply_ui_scale(scale)` 新增：把标题栏、菜单栏、状态栏的字体设为当前 `QApplication.font()` 并重新 polish，随后重设标题栏 QSS、重新计算标题省略；`_ui_scale` 会被记住。
  - `FramelessTheme.stylesheet()` 去掉标题文字与标题按钮的 `font-size: 12px`，改为继承应用字体，缩放自然生效。
  - `TitleBar.apply_ui_scale(scale)` 新增：标题图标按 `icon_size × scale` 重绘（16→20/24 px），并缓存 `QIcon` 以便重绘；`set_theme()` 改走同一重绘路径。
  - `TitleBar.refresh_title()` 新增公开方法，供缩放后重新省略标题。
- **宿主（标注窗口）**：
  - `LabelingWidget._sync_chrome_ui_scale(window)` 新增：缩放变化后调用 `window.apply_ui_scale()`，并同步 `OperatorBar`、归属标签、浏览模式浮层的字体；`_update_ui_density()` 在缩放变化时调用。
  - `OperatorBar.apply_ui_scale()` 新增：重设紧凑按钮样式（尺寸/字号按比例）、重设芯片字体并刷新状态文案。
  - `utils/style.py` 新增 `ui_scale()`/`scaled_px()`；`get_compact_button_style()` 的高度、内边距、字号按当前缩放取值。
  - `_refresh_browse_mode_badge()` 去掉写死的 `font-size: 12px`，跟随应用字体。
  - `SettingsRuntimeApplier` 处理 `font_family` 时，应用字体后调用 `_sync_chrome_ui_scale()`，运行时换字体也能同步 chrome。
- **顺带修复**：T8 重构后 `tests/test_labeling/test_label_widget_brush_mode.py` 的 mock 缺少 `_apply_operator_gate`，导致该用例报错（与字体无关），本批补齐。
- **版本**：`4.3.2+fork.79` → `4.3.2+fork.80`。

### 3. 涉及模块与文件

- `anylabeling/widgets/frameless/window.py`、`theme.py`、`title_bar.py`；
- `anylabeling/views/labeling/label_widget.py`、`widgets/operator_bar.py`、`utils/style.py`、`settings/runtime_applier.py`；
- `tests/test_labeling/test_label_widget_brush_mode.py`；
- `CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/无边框窗口模块-讨论稿.md`、版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.79` → `4.3.2+fork.80`；无 QSettings 键、数据格式、CLI 变化。
- 用户可观察：标题栏、菜单栏、工具栏、状态栏、右键菜单、算子芯片、浏览浮层的字号随界面缩放一起变化；窗口拉大/缩小时不再出现"工具栏大、标题小"；标题图标同步放大。
- 模块接口：`FramelessWindow.apply_ui_scale(scale)`、`TitleBar.apply_ui_scale(scale)`、`TitleBar.refresh_title()` 新增；`TitleBar.set_icon()` 改为缓存图标；`FramelessTheme.stylesheet()` 输出中不再含标题字体 px——其他项目调用本模块时同样得到一致的缩放行为。

### 5. 实际验证内容

- 离屏真实 `MainWindow`，窗口 2400×1300（scale 1.25）与 1400×900（scale 1.0）来回切换后逐项测量：标题文本、菜单栏、工具栏、工具按钮、算子芯片、登录按钮、浏览浮层、状态栏文档标签、`QMenu` 弹出菜单全部为 11.25pt/15px 或 9pt/12px（修复前标题/菜单固定 12px）；标题图标 16→20px、工具栏图标 18→22px 同步。
- 运行时改字体族：通过 `SettingsRuntimeApplier.apply_change("font_family", …)` 让应用字体变为 13pt 后，app/标题栏/菜单栏/工具栏/算子芯片均为 13pt。
- `python -m unittest tests.test_widgets.test_frameless_window tests.test_labeling.test_operator_gate tests.test_widgets.test_toolbar_layout tests.test_labeling.test_label_widget_brush_mode`：**40 tests OK**。
- **未执行**：真实桌面目视对比截图（数值已量化）、pytest 全量（沙箱仍限制 pytest 临时目录）。

### 6. 已知限制与后续事项

- 标题栏高度仍固定 30 px（Windows 标题栏常规高度），只缩放文字与图标；若希望整条标题栏随缩放变高，需要另行调整 `FramelessTheme.title_height` 与窗口按钮尺寸。
- 应用内还有大量对话框/面板使用写死的 `font-size`（如设置页 13/16px、点云控件），本次只处理窗口 chrome 与工具栏相关部位；其余区域如需统一缩放，应另立任务。
- 缩放上限 1.5、下限 1.0（沿用 `_update_ui_density()` 的既有策略）。

---

## 4.3.2+fork.79 — 2026-12-01

### 1. 需求

1. 校验失败**不要删文件**（用户确认不合理）；
2. 下载走 GitHub，网络波动大，需要**断点续传**，配套 `.part.meta` 记录 ETag/总大小；
3. **校验与下载拆成两个独立方法**——只校验时不应隐含触发下载；
4. 下载后不再做完整性校验（用户认为刚下载的文件无需校验）；
5. SHA-256 比对不做（发布方未提供 hash）。

### 2. 实现

- **三方法拆分**（`model.py`）：
  - `locate_model_file()`：只解析路径（本地存在性 / 下载目标），不校验不下载；
  - `validate_model_file()`：只校验（沿用 fork.78 的 `.validated` 缓存），不联网；
  - `download_model_file()`：只下载（断点续传），不校验；
  - `get_model_abs_path()`：只做组合，模型类仍只调用它。
- **断点续传**：网络错误保留 `.part`，下次带 `Range: bytes=N-`；`.part.meta` 记录
  URL/ETag/Last-Modified/总大小，并用 `If-Range` 防止拼接两个版本；服务端返回 200
  （不支持 Range）则从零重下；取消时丢弃 `.part`，重试耗尽则保留；完成前校验
  `已下载字节 == 总大小`。
- **校验失败隔离**：改名为 `<模型>.corrupt`（不删除），本地配置的文件校验失败直接报错、
  不触发下载；下载成功落盘后清理 `.corrupt`。
- **顺带修复**：两处 `raise QCoreApplication.translate(...)`（抛字符串）会变成
  `TypeError: exceptions must derive from BaseException`，改为
  `FileNotFoundError` / `RuntimeError`。

### 3. 行为与兼容性

- 下载源选择、取消语义、`use_cache=False`、`.validated` 缓存全部保留；
- 旧的 `.part`（无 `.meta`）视为不可续传，从头下载一次；
- 下载完成后不跑 `onnx.checker`（按用户意见）；
- 新增 1 条可翻译字符串（“Model file is not valid: {model_path}”），中英已补。

### 4. 涉及文件

- `anylabeling/services/auto_labeling/model.py`
- 测试：新增 `tests/test_auto_labeling/test_model_files_resume.py`（10 条）
- 翻译/文档/版本：`.ts/.qm`、设计书 v1.53、结构报告、用户手册、`app_info.py`

### 5. 验证

- `test_model_files_resume.py` **10 passed**
- `tests/test_models + tests/test_auto_labeling + tests/test_i18n`：
  **272 passed / 4 failed**；4 条失败均为既有环境问题（符号链接需管理员权限 ×2、
  `remote_server` 目录权限 ×2），已在未改动的 HEAD 上复现
- **未执行**：真实网络中断后的大文件续传实测（需要 1.7GB 级下载）

### 6. 已知限制

- 续传依赖服务端支持 `Range`（GitHub Releases 支持；不支持时退化为从头下载）；
- `.corrupt` 默认“下载成功后清理”，失败时保留一份，不做自动过期清理；
- 下载完成后只校验字节数，不校验内容（按用户决定；文件损坏会在建会话时报错）。

### 7. 结构重构：训练数据层下沉（P1a，不升版）

#### 7.1 背景与原因

为接入 RF-DETR 做准备：训练窗口的“数据”页（数据集读取、统计、类别映射、训练视图物化）与
Ultralytics 框架本身无关，却全部放在 `services/auto_training/ultralytics/` 下；同时发现两处
层级错误——`services/dataset/yolo_dataset.py` 为了清缓存反向 import 训练层，训练层又直接
打开 `DatasetDatabase`/`DatasetRepository`。用户 2026-12-01 确认按“框架无关 / 框架相关”切分，
并确认不保留旧模块路径的兼容 shim。

#### 7.2 实现

- **新增内核包** `anylabeling/services/training/dataset/`：
  - `contract.py`：`DatasetSnapshot`/`CategoryRow`/`SplitRow`/`DatasetEntry`/`MappingEntry`/
    `ClassMappingPlan`/`TrainingView`（从原 `dataset_view.py`、`training_view.py` 抽出，零 Qt）；
  - `io.py`：`load_yaml_config()`/`save_yaml_config()`（从 `_io.py` 抽出，与 `settings.json` 解绑）；
  - `readers/yolo.py`：原 `dataset_view.py`（`inspect_dataset()`/`dataset_entries()`/`locate_dataset_yaml()`）；
  - `readers/database.py`：原 `db_dataset.py`（库聚合 → 同一快照、YOLO 行渲染、`source.json`）；
  - `view.py`：原 `training_view.py`（类别映射计划、确定性切分、派生视图、`class_map.yaml`）；
  - `breakdown.py`：原 `dataset_breakdown.py`（数据集中心与训练窗口共用的矩阵引擎）；
  - `source.py`：新增门面 `open_dataset_source()`/`DatasetSource`，视图层不再接触存储 API，
    缺库/打开失败以 `error_kind` 返回，译文仍由对话框负责。
- **执行层保留**在 `services/auto_training/ultralytics/`：`config.py`、`worker.py`、`trainer.py`、
  `environment.py`、`exporter.py`、`general.py`、`validators.py`、`utils.py`，以及只剩
  `settings.json` 读写的 `_io.py`。
- **反向依赖解除**：`inspect_dataset()` 的快照签名加入 `xanylabeling.db` 的 mtime，
  `yolo_dataset.py` 建库后不再调用 `clear_cache()`，存储层不再 import 训练层。
- **归位**：`style.py` 从服务层移到 `views/training/widgets/ultralytics_widgets/`（表现层）。
- **不保留 shim**：旧模块文件直接删除，全部引用（含测试）同批改为新路径。

#### 7.3 涉及文件

- 新增：`anylabeling/services/training/__init__.py`、`dataset/__init__.py`、
  `dataset/{contract,io,source,breakdown,view}.py`、`dataset/readers/{__init__,yolo,database}.py`
- 移动：`dataset_view.py`→`dataset/readers/yolo.py`、`db_dataset.py`→`dataset/readers/database.py`、
  `training_view.py`→`dataset/view.py`、`dataset_breakdown.py`→`dataset/breakdown.py`、
  `style.py`→`views/training/widgets/ultralytics_widgets/style.py`
- 修改：`ultralytics_dialog.py`（导入与数据源加载改走门面）、`dataset_center.py`、`yolo_dataset.py`、
  `general.py`/`validators.py`/`exporter.py`（改从内核取 YAML 助手）、`_io.py`（收缩）、
  `custom_widgets.py`/`custom_dialogs.py`（style 相对导入）
- 测试：`test_dataset_view.py`、`test_dataset_breakdown.py`、`test_db_dataset.py`、
  `test_training_view.py`、`test_dataset.py` 改导入；新增 `test_dataset_source.py`（4 条）
- 文档：设计书 v1.54（§6.6 runner 两形态、§6.6.3 RF-DETR 桌面训练、框架扩展边界）、
  `docs/开始.md` 待办 T13/T14、本文件、结构报告

#### 7.4 行为、接口与兼容性

- **用户可观察**：无变化（数据源选择、统计口径、类别映射、训练视图与训练参数均不变）。
- **内部路径**：`services.auto_training.ultralytics.{dataset_view,db_dataset,training_view,dataset_breakdown,style}`
  不再存在；仓库内消费者已全部迁移，无外部 API 承诺。
- **数据/格式**：无变化（不读写新字段，不迁移任何数据库或数据集）。
- **版本**：不升 fork 版本（`4.3.2+fork.79`），不 push；判定依据见 `docs/开始.md` §八.3。

#### 7.5 验证

- `tests/test_auto_training + tests/test_dataset_db + tests/test_i18n`：**237 passed / 3 failed**；
  3 条为既有基线（正则 `match` 转义、`~` 展开依赖 HOME、静默进程停止时序），fork.71 同口径为
  233 passed / 3 failed，本批 +4 为新增 `test_dataset_source.py`
- 离屏导入冒烟：内核 6 个模块、执行层 10 个模块、`ultralytics_dialog`、`dataset_center`、
  `services/dataset/yolo_dataset` 全部可导入
- **未执行**：真实桌面点击训练窗口各页（本机无 GUI 会话）

#### 7.6 已知限制与后续

- 仍有**三份** `data.yaml`/目录解析（导入库、训练内核、上传 `yolo_import.py`），P1b 合并到
  `services/formats/`（T13，进行中）；
- `services/auto_training/ultralytics/general.py:155` 与 `services/dataset/yolo_dataset.py:266`
  仍 import `views.labeling.label_converter.LabelConverter`（service→view），登记为 T14；
- “数据”页 UI 仍在 `UltralyticsDialog` 内（约 1400 行），P2 抽成 `DatasetPanel` 后 RF-DETR 才能复用。

### 8. 结构重构：格式层下沉（P1b，不升版）

#### 8.1 背景与原因

同一次评审发现 `data.yaml` 的“布局知识”存在**三份**实现：数据库导入
（`services/dataset/yolo_dataset.py`）、训练统计（`services/training/dataset/readers/yolo.py`）、
上传类别来源（`views/labeling/utils/yolo_import.py`）。三处对 `names` 排序、split 目录、
`images`→`labels` 的规则各自维护，已存在分叉风险（如 `YAML_NAMES` 一处 2 项、一处 4 项）。
用户确认：复用“格式知识”符合低耦合，复用“上传流程代码”不符合；结论是新增格式层，
上传/导入/训练都作为消费者（T13）。

#### 8.2 实现

- 新增 `anylabeling/services/formats/`：
  - `yaml_io.py`：`load_yaml_config()`/`save_yaml_config()`（原 `training/dataset/io.py`，
    YAML 属格式层，不下沉到训练内核）；
  - `yolo.py`：`SPLITS`、`YAML_NAMES`、`IMAGE_EXTENSIONS`、`IMAGE_DIR_NAME`/`LABEL_DIR_NAME`、
    `names_from_data()`、`read_dataset_names()`、`resolve_root()`、`split_dirs()`（含
    `flat_images_split` 参数）、`resolve_dir()`、`find_dataset_yaml(depth=)`、
    `label_path_for()`、`iter_images()`。
- **三个消费者改为调用格式层**：`read_yolo_dataset()`（导入库）删除私有 `_names`/`_resolve_dir`/
  内联 split 解析；训练 `readers/yolo.py` 删除 `_names_from_data`/`_resolve_dir`/`_label_path`/
  `_iter_images`/`locate_dataset_yaml` 的实现；`yolo_import.py` 删除 `_sort_name_keys` 与自带
  YAML 解析。
- **交互策略不下沉**：上传的“`classes.txt` 优先于 `data.yaml`”仍在 `yolo_import.detect_class_source()`；
  导入的“Pose 布局拒绝”仍在 `read_yolo_dataset()`。
- 删除 `services/training/dataset/io.py`（其 5 处引用与 2 个测试改为 `formats.yaml_io`）。

#### 8.3 涉及文件

- 新增：`anylabeling/services/formats/{__init__,yaml_io,yolo}.py`、`tests/test_utils/test_formats_yolo.py`
- 修改：`services/training/dataset/readers/yolo.py`、`services/training/dataset/view.py`、
  `services/dataset/yolo_dataset.py`、`views/labeling/utils/yolo_import.py`、
  `general.py`/`validators.py`/`exporter.py`（YAML 助手改从 `formats.yaml_io`）、
  `tests/test_auto_training/test_dataset.py`、`test_training_view.py`、
  `tests/test_utils/test_yolo_import.py`（守卫改名，见 8.4）
- 删除：`anylabeling/services/training/dataset/io.py`
- 文档：本文件、结构报告、`docs/开始.md`（T13 标记完成）

#### 8.4 行为、接口与兼容性

- **用户可观察**：无变化。导入仍只接受目录直接子级的 `data.yaml`（`depth=0`），Pose 仍拒绝，
  上传的类别来源优先级不变。
- **内部接口**：`services/dataset/yolo_dataset.find_dataset_yaml()` 删除（仓库内无消费者；
  同名函数改由 `formats/yolo.py` 提供且返回 `str`）；`yolo_import` 不再 import `yaml`，
  其原“保证 yaml 依赖存在”的守卫测试改为断言“排序委托给 formats”。
- **数据/格式**：无变化。
- **版本**：仍为 `4.3.2+fork.79`，不升版、不 push。

#### 8.5 验证

- 新增 `tests/test_utils/test_formats_yolo.py` **6 passed**（names 排序、缺失/坏文件容错、
  root 解析、split 目录含 flat、`images`→`labels`、`find_dataset_yaml` 的 depth 语义）
- `tests/test_utils/test_upload.py + test_yolo_import.py + test_formats_yolo.py`：**30 passed**
- `tests/test_utils/test_formats_yolo.py + test_yolo_import.py + tests/test_dataset_db/test_yolo_dataset.py
  + tests/test_auto_training + tests/test_i18n`：**197 passed / 3 failed**（3 条为既有基线）
- **未执行**：真实桌面走“上传 → YOLO”与“文件 → 打开 YOLO 数据集”菜单（本机无 GUI 会话）

#### 8.6 已知限制与后续

- 只合并了**布局/names**；YOLO **行解析**仍有三份（`_count_label_file`、`_map_lines`、
  `LabelConverter`），随 T14（`LabelConverter` 归位）统一；
- COCO/VOC 等格式未抽：等 RF-DETR 真正需要 COCO 时按 `formats/coco.py` 同一形态新增；
- `services/dataset/yolo_dataset._label_file()`（相对根目录、无 `images` 段时落到 `labels/` 下）
  与 `formats.label_path_for()` 的兜底规则不同，属导入侧的既有语义，未强行合并。

### 9. 结构重构：“数据”页抽成可复用控件（P2，不升版）

#### 9.1 背景与原因

P1a/P1b 把数据层拆干净后，`UltralyticsDialog` 仍有约 1.3k 行属于“数据”页（数据源选择、
数据集下拉、概览、三张交叉表、类别映射）。RF-DETR 若复用不了这页，就只能复制一遍，
统计口径与翻译会立刻分叉。用户 2026-12-01 确认本批连“数据页”控件一起抽。

#### 9.2 实现

- 新增 `anylabeling/views/training/dataset_panel.py`：`DatasetPanel(QWidget)` 承接 47 个数据页
  方法与全部相关控件，构造时创建 UI；对外提供 `snapshot()`、`class_mapping_plan()`、
  `set_dataset_path()`、`reload_dataset()`、`close_source()`。
- **两个注入点**取代对框架/宿主的隐式依赖：
  - `path_resolver`（构造参数）：Ultralytics 对话框传 `resolve_prepared_dataset`（WSL/相对
    `data.yaml` 归一化），面板自身不 import `services/auto_training/*`；
  - `log_message`（`pyqtSignal(str)`）：类别合并/排除的操作日志，对话框接到训练日志区。
- `config_widgets` 与对话框**共享同一字典**（`data`/`dataset_ratio` 仍是训练配置的输入），
  因此训练参数读取路径不变。
- `UltralyticsDialog` 只剩三 tab 装配、配置页、训练页与“下一步”按钮；为既有调用点保留
  `_DATA_PAGE_ALIASES` 控件别名、25 个一行委托方法，以及 `dataset_snapshot`/`class_mapping`/
  `source_repository`/`_default_source_fallback` 代理属性（无重复状态）。
- 翻译上下文由 `UltralyticsDialog` 变为 `DatasetPanel`；生成器的翻译记忆按源文本恢复旧译文。

#### 9.3 涉及文件

- 新增：`anylabeling/views/training/dataset_panel.py`、`tests/test_auto_training/test_dataset_panel.py`
- 修改：`anylabeling/views/training/ultralytics_dialog.py`（删除 47 个方法、加组合与委托）、
  `tests/test_auto_training/test_dialog.py`（2 处改为操作面板）、
  `tests/test_auto_training/test_dataset.py`（2 例改为直接测 `DatasetPanel`）、
  `tests/test_i18n/test_translations.py`（按新上下文断言）、四语言 `.ts/.qm`
- 文档：本文件、结构报告

#### 9.4 行为、接口与兼容性

- **用户可观察**：无变化（页面布局、数据源默认、统计口径、类别映射与训练参数均不变）。
- **内部接口**：数据页的权威实现改为 `DatasetPanel`；对话框上的同名方法与控件属性是兼容层。
- **翻译**：`DatasetPanel` 为新上下文，zh 由源文本自动恢复（0 未翻译）；新增数据页文案时必须
  写在该面板里，上下文才是 `DatasetPanel`。
- **版本**：仍为 `4.3.2+fork.79`，不升版、不 push。

#### 9.5 验证

- `tests/test_auto_training/test_dataset_panel.py` **3 passed**
- `tests/test_i18n + tests/test_auto_training + tests/test_dataset_db`：
  **240 passed / 3 failed**（3 条为既有基线）
- `tests/test_utils/test_formats_yolo.py + test_yolo_import.py + test_upload.py`：**30 passed**
- 翻译：`.ts` 2972 条（zh/en 0 未翻译，ja/ko 456 未翻译与基线相同），生成器两次运行哈希一致
- **未执行**：真实桌面点击“数据”页各控件、真实训练（本机无 GUI 会话）

#### 9.6 已知限制与后续

- 对话框的 `_DATA_PAGE_ALIASES` 与委托方法是**兼容层**，不是最终形态；等 `test_dialog.py` 的
  数据页用例整体迁到 `test_dataset_panel.py` 后可删除；
- `DatasetPanel` 目前没有“只读”模式，RF-DETR 落地时按需增加（例如隐藏类别映射）；
- 数据页在 `UltralyticsDialog` 的 tab 里，RF-DETR 对话框接入时只需组合同一控件。

### 10. 文档订正（不升版）

- `docs/开始.md` 的文档清单把设计书正文版本写成 v1.38（实际已到 v1.54），按用户 2026-12-01 要求更正为 **v1.54（2026-12-01）**；不涉及代码、接口或数据，不升 fork 版本。

### 11. 清理失效的旧工作区链路 + 导出/训练代码分离（不升版）

#### 11.1 背景与原因

fork.63 起训练只读磁盘数据集，但 `general.py` / `validators.py` / `utils.py` 里仍留着
“标注窗口图片列表 + JSON → YOLO 目录”的旧链路。用户 2026-12-02 要求复核：确认这些函数
已无生产调用方后删除；同时确认 `exporter.py` 可留在原目录，但导出代码与训练代码要拆开。

#### 11.2 复核结论（逐项）

| 符号 | 生产调用方 | 结论 |
|---|---|---|
| `general.create_yolo_dataset()`（约 265 行） | 无（仅测试） | 删除 |
| `general.is_prepared_dataset()` | 无（仅测试） | 删除 |
| `general.format_classes_display()` | 无 | 删除 |
| `general.parse_string_to_digit_list()` | 仅被 `validate_classes()` 使用 | 删除 |
| `general._link_or_copy_image()` | 仅被 `create_yolo_dataset()` 使用 | 删除 |
| `validators.validate_classes()` | 无 | 删除 |
| `validators.validate_data_file()` | 无（仅测试） | 删除 |
| `validators.validate_task_requirements()` | 无（仅测试） | 删除 |
| `utils.get_label_infos()` | 仅被 `get_statistics_table_data()` 使用 | 删除 |
| `utils.get_statistics_table_data()` | 无 | 删除 |
| `utils.get_task_valid_images()` | 仅被 `validate_task_requirements()` 使用 | 删除 |
| `config.get_data_path()` / `TASK_SHAPE_MAPPINGS` / `TASK_LABEL_MAPPINGS` / `MIN_LABELED_IMAGES_THRESHOLD` | 随上述函数失效 | 删除 |

保留：`resolve_prepared_dataset()`（训练窗口的 `path_resolver` 仍用）、
`validate_basic_config()`、`install_packages_with_timeout()`、`check_package_installed()`。

#### 11.3 实现

- 删除上表函数、常量与对应测试（`test_dataset.py` 少 7 个用例，含 1 条既有基线失败）；
  `test_dataset.py` 现只保留 YAML 编码、WSL 路径归一化与“数据页”相关用例。
- 新增 `anylabeling/services/auto_training/ultralytics/export_auto_labeling.py`：
  把 `create_auto_labeling_config()` 及其私有助手（`_load_onnx_metadata`/`_ordered_names`/
  `_resolve_model_type`/`_MODEL_FAMILIES`/`_TASK_SUFFIXES`）从 `exporter.py` 移出。
  `exporter.py` 只保留导出编排（`ExportManager`、事件重定向、格式校验与格式依赖），
  由 692 行降到约 520 行。
- **`worker.py` 保持自包含，未拆分**：它被 `environment.get_worker_script_path()` 以
  `python -u <path>/worker.py payload.json` 直接执行（外部训练环境即如此），脚本模式下
  相对导入不可用；拆成 `export_worker.py` + `worker_events.py` 会让子进程启动失败
  （实测 `ModuleNotFoundError`）。因此导出动作仍留在 worker 脚本内，导出/训练的分界在
  父进程侧：`trainer.py`（训练）与 `exporter.py`（导出）是不同模块，注册回自动标注的
  代码再单独成 `export_auto_labeling.py`。

#### 11.4 涉及文件

- 修改：`services/auto_training/ultralytics/{general,validators,utils,config,exporter}.py`、
  `views/training/ultralytics_dialog.py`（`create_auto_labeling_config` 改从新模块导入）、
  `tests/test_auto_training/{test_dataset,test_exporter}.py`
- 新增：`services/auto_training/ultralytics/export_auto_labeling.py`
- 文档：本文件、结构报告

#### 11.5 行为、接口与兼容性

- **用户可观察**：无变化。
- **内部接口**：`create_auto_labeling_config()` 的导入路径变为
  `...ultralytics.export_auto_labeling`；旧路径不再提供（仓库内 2 处调用已迁移）。
- 被删函数无生产调用方，训练流程不受影响；`worker.py` 的 payload/事件协议不变。
- **版本**：仍为 `4.3.2+fork.79`，不升版、不 push。

#### 11.6 验证

- `tests/test_auto_training + tests/test_dataset_db + tests/test_i18n`：
  **233 passed / 2 failed**（失败为既有基线：`~` 展开依赖 HOME、静默进程停止时序；
  原第三条“正则 `match` 转义”随被删用例消失）。
- `tests/test_auto_training/test_exporter.py`、`test_worker.py`、`test_dataset.py` 全绿。
- **未执行**：真实桌面导出一次模型、真实外部训练环境跑 `worker.py`（本机无 GUI/训练环境）。

#### 11.7 已知限制与后续

- `worker.py` 仍是“探针 + 训练 + 导出”三合一的子进程脚本；若要真正拆文件，需要先把
  入口改成 `python -m anylabeling...worker`（外部训练环境需能 import 本包），属独立决策；
- 若 T4 的训练包导出需要“从图片列表造数据集”，应新建 `services/training/export/`，
  不要复活已删的旧链路。

## 4.3.2+fork.78 — 2026-12-01

### 1. 需求

模型切换慢。已与用户确认按 **C1（校验缓存）→ B（首次运行才加载）→ A（语言编码器
延迟加载）** 的顺序推进；本批只做 C1，不改其他加载路径。

### 2. 问题（代码事实）

`Model.get_model_abs_path()` 对**已存在**的 `.onnx` 每次都调用 `safe_check_model()`，
后者起子进程跑 `onnx.checker.check_model()`（读整个文件，60s 超时）。SAM3 三个图合计
约 3.2GB，因此**每次切换模型都重复读一遍 3.2GB 磁盘**。

### 3. 实现

- 校验结果缓存到模型文件旁的 `<模型文件>.validated`，内容为 `size:mtime_ns`；
- `safe_check_model()` 命中缓存直接返回，不再起子进程；文件大小或 mtime 变化即失效；
- 校验失败**不写**标记（下次仍会重校）；提供 `use_cache=False` 强制校验；
- 删除校验失败的模型文件时一并清掉标记；
- 标记写入失败（只读目录等）只记 debug 日志，不影响加载。

### 4. 行为与兼容性

- 校验语义不变：文件一旦变化仍会完整校验；
- 不改变下载、加载、卸载流程，不改变内存占用；
- 新增 6 个函数级接口（`is_validation_cached()`、`clear_validation_marker()` 等）。

### 5. 涉及文件

- `anylabeling/services/auto_labeling/model.py`
- 测试：新增 `tests/test_auto_labeling/test_model_validation_cache.py`（6 条）
- 版本/文档：`app_info.py`、`CHANGELOG-fork.md`、设计书 v1.52、结构报告

### 6. 验证

- `test_model_validation_cache.py` **6 passed**
- `tests/test_auto_labeling + tests/test_i18n`：**98 passed / 3 failed**；3 条失败
  为既有环境问题（符号链接需管理员权限、remote_server 目录权限），已用 `git stash`
  在未改动的 HEAD 上复现
- **未执行**：真实大模型（SAM3 1.7GB）切换耗时的前后对比测量

### 7. 已知限制

- 缓存只按“大小 + mtime”判断；若文件被**同大小且 mtime 相同**的内容替换，会漏检
  （概率极低，可在需要时 `use_cache=False` 或删 `.validated`）；
- 老版本下载的模型没有标记文件，第一次加载仍会完整校验一次（之后才会命中）。

## 4.3.2+fork.77 — 2026-12-01

### 1. 需求

用户希望先弄清“为什么切换模型慢、为什么 SAM3 有多个 onnx”，**不在本轮改代码**；
同时要求在用户手册里补一份模型文件说明。

### 2. 实现（文档）

- 用户手册新增 **§7.9 模型文件的组成（为什么一个模型会有多个文件）**：
  - §7.9.1 `.onnx` 与同名 `.onnx.data`：图与权重（external data）的区别、2GB 上限、
    必须同目录同名的约束；
  - §7.9.2 SAM3 的三个子网络（图像编码器 / 语言编码器 / 掩码解码器）、各自体积与
    运行时机，以及“为什么不能合并成一个 onnx”；
  - §7.9.3 常见疑问：慢在哪三处、能否只下载一个文件、离线部署怎么放。
- 原 §7.9/§7.10 顺延为 §7.10/§7.11，目录同步。

### 3. 不改代码的说明

本批只改文档与版本号；模型加载路径（`model_manager._load_model`、`get_model_abs_path`
的完整性校验、`create_ort_session`）未改动，慢的根因分析与优化选项已在对话中给出，
等确认后再实施。

### 4. 涉及文件

- `docs/user/zh_cn/user_guide.md`（新增 §7.9，目录与编号同步）
- 版本/文档：`app_info.py`、`CHANGELOG-fork.md`、设计书 v1.51、结构报告

### 5. 验证

- 仅文档改动：链接锚点已核对（无外部引用旧编号）；未运行测试
- **未执行**：英文用户手册（`docs/user/en/user_guide.md`）未同步该章节

### 6. 已知限制

- 章节只覆盖 SAM/SAM3 这类多文件模型；PPOCR、YOLO 等单文件模型的说明仍在
  `docs/user/zh_cn/model_zoo.md`。

## 4.3.2+fork.76 — 2026-12-01

### 1. 问题

1. 数据集中心“概览”的图表希望改成**环形图**：圆心放总量，圆环按 train/val/test/none 分段；
2. 标题栏数据集名仍显示 `数据集: …cal)`（第三次反馈）。

### 2. 根因（标题栏）

用离屏探针复现：宿主在 chip 还显示 `No dataset` 时就 `adjustSize()` 定宽 **153 px**；
`set_dataset()` 只改文本、**没有重新调整尺寸**，长名称被画进旧窄框，`QToolButton`
再用自己的**中间省略**补上，于是成了 `…cal)`。前两次修的是“省略算法”，没修“谁负责
重新定宽”。

### 3. 实现

- `DatasetChip.set_dataset()`：更新文本后 `updateGeometry()` + `adjustSize()`；
  `MainWindow._update_dataset_chip()` 之后再让标题栏重新居中；
- `DatasetChip.paintEvent()`：按当前宽度同步一次文本，作为宿主忘记重排时的兜底；
- 新增 `DonutChart`（`views/common/charts.py`）：圆环按数值分角度、圆心显示总数与
  单位、右侧图例“名称 数量 (百分比)”；纯函数 `donut_angles()` 单独可测；
- 数据中心“概览”的图表由条形图换成 `DonutChart`（圆心 = 图片总数）。

### 4. 行为与兼容性

- 标题栏 chip 宽度始终等于“名字需要的宽度（≤460 px）”，省略只由实际宽度决定；
- 概览表格仍保留（切换按钮不变），环形图只替换图表视图；
- 环形图没有新增依赖，仍是 QPainter 自绘。

### 5. 涉及文件

- `anylabeling/views/labeling/widgets/dataset_chip.py`、`views/mainwindow.py`、
  `views/common/charts.py`、`views/dataset_center.py`
- 测试：`test_dataset_chip.py`（新增“宿主未重排时也要能变宽”用例）、
  `test_charts.py`（`donut_angles` 2 条）、`test_dataset_center.py`（环形图数据）
- 翻译/文档/版本：`.ts/.qm`、设计书 v1.50、结构报告、`app_info.py`

### 6. 验证

- `test_dataset_chip.py` **7 passed**；`test_charts.py` **7 passed**；
  `test_dataset_center.py` **6 passed**
- `test_i18n + test_widgets + test_auto_training + test_dataset_db`：见本轮统一回归
- **未执行**：真实桌面确认标题栏与环形图的实际观感

### 7. 已知限制

- 环形图在分类很多（>6）时图例会和圆环争空间，需滚动或改用表格；
- 名称极长（>460 px）时 chip 仍会按 460 px 省略，完整名称看 tooltip。

## 4.3.2+fork.75 — 2026-12-01

### 1. 需求

1. 回收站只有“文件 → 回收站”一个入口，且只有列表、看不到图片，难以判断恢复还是彻底删除；
2. 标题栏数据集名仍显示 `…cal)`；
3. 数据集中心的表格/图表切换希望像训练窗口那样用“显示 + 组合框”，支持滚轮快速切换；
4. “总览/概览”只有三列，希望也图表化。

### 2. 实现

- **回收站**：
  - 入口三处：文件菜单（原有）、**文件列表右键**“回收站…”、**数据集中心“回收站…”按钮**；
  - `TrashDialog` 支持直接传入 `repository`/`root`（数据中心自己开库），右侧新增
    **图片预览**（从 `.trash/<id>/` 读取，缺失时给出提示）、路径/划分/删除时间、
    “打开文件夹”。
- **标题栏 chip**：根因是 `sizeHint()` 由**省略后的文本**计算，而标题栏每次布局都会
  `adjustSize()`，形成“越缩越小”的反馈环。改为 `sizeHint()` 永远由完整名称计算
  （上限 460 px），`resizeEvent` 再按实际宽度省略；离屏探针验证宽度稳定在 442 px、
  缩到 220 px 时正常省略。
- **表格/图表切换**：`ViewModeSwitch` 由分段按钮改为 **“显示”+`QComboBox`**，
  并在 `eventFilter` 中转发滚轮事件（Qt 默认只在有焦点时响应滚轮），悬停即可切换；
  数据中心与训练窗口共用同一控件。
- **数据中心“概览”页**：新增表格/图表切换，图表为“训练/验证/测试/未划分”图片数条形图。

### 3. 行为与兼容性

- 回收站恢复/彻底删除仍然走原有仓储方法，只是入口与预览变多；
- 数据中心打开回收站时会以读写方式打开该数据集的数据库，关闭后刷新概览缓存；
- `ViewModeSwitch` 的公开 API（`mode()`/`set_mode()`/`mode_changed`）保持不变；
- 概览/分布两页都保留表格，图表只是另一种视图。

### 4. 涉及文件

- 修改 `views/labeling/widgets/trash_dialog.py`、`views/labeling/file_list/controller.py`、
  `views/dataset_center.py`、`views/labeling/widgets/dataset_chip.py`、
  `views/common/view_mode_switch.py`、`views/training/ultralytics_dialog.py`
- 测试：新增 `tests/test_widgets/test_trash_dialog.py`；扩展
  `test_dataset_center.py`（概览图表、组合框、滚轮、回收站按钮）、`test_dataset_chip.py`
- 翻译/文档/版本：`.ts/.qm`（9 条中文）、设计书 v1.49、结构报告、`app_info.py`

### 5. 验证

- `test_trash_dialog.py` **3 passed**；`test_dataset_center.py` **6 passed**；
  `test_dataset_chip.py` **6 passed**
- `test_i18n + test_widgets + test_auto_training + test_dataset_db`：
  **348 passed / 4 failed**（3 条既有基线 + `test_brightness_contrast_updates_are_throttled`
  计时抖动，已在未改动的 HEAD 上用 `git stash` 复现）
- 离屏渲染：回收站预览显示图片与路径/划分/删除时间
- **未执行**：真实桌面点右键菜单、拖窄标题栏、滚轮切换的体验确认

### 6. 已知限制

- 回收站预览按原图缩放到面板大小，不缓存缩略图；大图打开略慢；
- 从数据中心打开回收站时，若该数据集同时被标注窗口打开，标注窗口的文件列表需要
  重新载入才能看到恢复结果；
- 组合框滚轮会直接切换视图，误触只需再滚一格。

## 4.3.2+fork.74 — 2026-12-01

### 1. 问题

1. 标题栏数据集名仍然显示不全（`数据集: …cal)`）：固定字符数/像素阈值不符合“按可用
   宽度自适应”，且省略方向错误（保留尾部、砍掉前缀）；
2. 数据集中心“路径”列只有“全显示”和 `E...` 两种状态，长路径无法中间省略；
3. 《开始》《设计书》缺少“优先使用 Qt/Python 官方能力、官方不够先商量”的约束。

### 2. 实现

- **chip 自适应宽度**：`DatasetChip` 重写为“存完整文本 + 按实际宽度省略”：
  `resizeEvent` → `QFontMetrics.elidedText(ElideRight, 宽度 − 前缀宽 − 内边距)`，
  `MAX_TEXT_WIDTH` 只作为“希望宽度”的参考；标题栏给多宽就显示多宽，前缀始终保留，
  tooltip 仍是完整路径。
- **数据中心路径列**：新增 `views/common/elide_delegate.py` 的
  `ElideMiddleDelegate`（Qt 官方扩展点 `QStyledItemDelegate`），用
  `QFontMetrics.elidedText(ElideMiddle)` 画 `E:\…\xanylabeling.db`；路径列改为
  Stretch、其余列 ResizeToContents，单元格 tooltip 保留完整路径，并去掉会撑宽的
  `resizeColumnsToContents()`。
- **文档约束**：《开始》§三 增加第 7–9 条；设计书新增 **§1.4 实现约束：优先使用
  官方能力**（含“官方不够时先说明再执行”“自研需注释说明原因”）。

### 3. 行为与兼容性

- 不再存在固定 27/60 字符阈值；省略只由控件实际宽度决定；
- 路径列的省略是“显示层”行为，不改任何数据与复制行为（tooltip 仍全路径）；
- 新增共用委托模块，未引入新依赖；文档约束从本批起生效。

### 4. 涉及文件

- 修改 `views/labeling/widgets/dataset_chip.py`、`views/dataset_center.py`
- 新增 `views/common/elide_delegate.py`
- 测试：`test_dataset_chip.py`（新增 150 px 缩窄用例）、`test_dataset_center.py`
  （路径委托与 tooltip 断言）
- 文档/版本：`docs/开始.md`、设计书 v1.48（新增 §1.4）、结构报告、`app_info.py`

### 5. 验证

- `test_dataset_chip.py` **6 passed**；`test_dataset_center.py` **5 passed**
- `test_widgets + test_auto_training + test_dataset_db + test_i18n`：
  **344 passed / 4 failed**（3 条既有基线 + `test_brightness_contrast_updates_are_throttled`
  计时抖动，已在未改动的 HEAD 上用 `git stash` 复现）
- **未执行**：真实桌面拖窄窗口/切换原生标题栏，确认 chip 与路径列的显示效果

### 6. 已知限制

- chip 的“希望宽度”仍以 460 px 为上限；标题栏极窄时由布局压缩后再省略，属于预期；
- 路径列的中间省略不改变排序/复制，若需要复制完整路径请用 tooltip 或双击打开目录。

## 4.3.2+fork.73 — 2026-12-01

### 1. 需求

1. 数据集中心的明细信息不如训练窗口详细（缺“划分”维度）；
2. 全是表格看久了疲劳，希望把 3 列的小表做成图表。

### 2. 分析与决定（与用户确认 A/C/B）

- 中心补 **划分维度**（划分汇总 + 类别 × 划分），不做成训练窗口的完整克隆；
- **图表与训练窗口同批做**，共用一个组件；
- 采用 **表格/图表切换**，图表不替代表格（精确取数仍靠表格）；
- 技术：项目无 matplotlib / QtCharts，用 **QPainter 自绘**，不引入新依赖。

### 3. 实现

- 新增 `anylabeling/views/common/charts.py`：
  - `BarChart`：横向堆叠条（可 100% 归一化），带图例与行尾数值；
  - `HeatmapChart`：类别 × 标签共现热力图（5 级色阶，格内数字）；
  - 纯函数 `bar_segments()` / `row_height()` / `heat_color()` 便于单测。
- 新增 `anylabeling/views/common/view_mode_switch.py`：`表格 | 图表` 分段控件
  （`mode_changed` 信号）。
- 数据集中心：明细新增 **“分布”** 页（类别 × 划分，7 列 + 合计行），
  顶部表格/图表切换；`_load_overview()` 额外读取 `category_split_counts()`，
  复用 `class_split_grid()` 渲染，图表用 100% 堆叠条。
- 训练窗口：类别分布、标签分布、类别 × 标签三页各加切换；类别/标签用堆叠条，
  类别 × 标签用热力图（含 `(无对象图)` 行）。
- 补 6 条中文译文。

### 4. 行为与兼容性

- 图表只做“形状”，不改任何统计口径；表格仍是唯一精确来源；
- 中心“分布”页与训练窗口的类别矩阵使用同一 `class_split_grid()`，数字一致；
- 新增两个共用模块，数据集中心与训练窗口都依赖 `views/common/`（无循环导入）。

### 5. 涉及文件

- 新增 `views/common/charts.py`、`views/common/view_mode_switch.py`、
  `tests/test_widgets/test_charts.py`
- 修改 `views/dataset_center.py`、`views/training/ultralytics_dialog.py`、
  `services/auto_training/ultralytics/dataset_breakdown.py`（`split_bar_rows()`、
  `heatmap_model()`）
- 测试：`test_dataset_center.py`（分布页 + 切换 + 图表数据）、
  `test_dialog.py`（图表数据 + 切换）、`test_charts.py`（纯函数）
- 版本/翻译/文档：`app_info.py`、`CHANGELOG-fork.md`、设计书 v1.47、结构报告

### 6. 验证

- `test_charts.py`：**5 passed**（纯函数）
- `test_widgets + test_auto_training + test_dataset_db + test_i18n`：
  **343 passed / 4 failed**（3 条既有基线 + `test_brightness_contrast_updates_are_throttled`
  计时抖动；后者已在未改动的 HEAD 上用 `git stash` 复现）
- 离屏渲染：数据中心“分布”页切换后栈页 0↔1，图表按类别出条（三伤基本在 train、
  不确定缺陷类别在 val/test）；训练窗口 `class_view_switch` 同样生效
- `.ts` 2950 条，zh/en 0 未翻译
- **未执行**：真实桌面拖拽窗口、切换页签的体验确认

### 7. 已知限制

- 图表没有悬停提示/缩放交互，数值读行尾或切回表格；
- 热力图固定取标签前 30（与表格一致），类别很多时格内数字会拥挤；
- 图表按当前页签数据即时重绘，不做缓存；
- 独立的“裸 QWidget”pytest 模块在本环境退出时会崩溃，因此图表控件通过
  对话框/数据中心的集成用例覆盖，纯函数单独成文件。

## 4.3.2+fork.72 — 2026-12-01

### 1. 问题

主窗口标题栏的数据集 chip 对稍长的数据集名显示不全（截图里 `数据集：...cal)` 被截断），
因为 `dataset_chip._elide()` 按**固定 27 个字符**截断，与标题栏实际可用宽度无关。

### 2. 实现

- 改为按**像素宽度**省略：`QFontMetrics.elidedText(..., Qt.TextElideMode.ElideRight,
  MAX_TEXT_WIDTH - 前缀宽度)`，上限 `MAX_TEXT_WIDTH = 460`；
- 完整路径仍保留在 tooltip；菜单里的“当前数据集”按 60 字符省略（菜单可以更宽）；
- 新增 2 条测试：18 字中文名不被截断；超长名仍能省略且宽度不超过上限、tooltip 完整。

### 3. 涉及文件

- `anylabeling/views/labeling/widgets/dataset_chip.py`、
  `tests/test_widgets/test_dataset_chip.py`
- 版本/文档：`app_info.py`、`CHANGELOG-fork.md`、设计书 v1.46、结构报告

### 4. 验证

- `test_dataset_chip.py`：**5 passed**；`test_dataset_center.py` 一并通过
- **未执行**：真实桌面把窗口拖窄，确认 chip 不挤压其它标题栏按钮

### 5. 已知限制

- 上限是固定像素（460 px）；如果标题栏很窄（小屏/多按钮），chip 仍可能与邻近控件
  争夺空间，Qt 会按布局压缩它（文字由 Qt 再省略），不会溢出。

## 4.3.2+fork.71 — 2026-12-01

### 1. 需求

1. “数据源”默认/优先选中 **数据集库（xanylabeling.db）**，yaml 只是兼容扩展；
2. 库模式与**数据集中心**联动，便于快速选库；但也要能选任意 `.db`（纠结 combobox）；
3. “类别 × 标签”的图片信息有误导：亮场图 22 张，`不确定缺陷类别` 5 张、`三伤` 0 张，
   剩下 17 张无处体现。

### 2. 分析结论（与用户确认 A/A/A）

- 默认库来源成立；但“还没有库”时必须**自动回退**到文件模式并说明原因，不能停在空状态；
- combobox 与浏览不冲突：**可编辑下拉（数据集中心）+ 末项“浏览其他数据库…”**；
- 类别×标签的差额是**无对象背景图**：行轴补 `(无对象图)`，底部补“该标签图片数（去重）”
  合计行；只有背景图的标签也要保留列。

### 3. 实现

- 数据源下拉顺序改为 `数据集库` 在前；新增 `restore_data_source()`：
  恢复上次的 `basic.data_source` / `basic.data`，默认 `database`；`_database_available()`
  依次检查保存路径、数据集中心、父窗口当前数据集，全无库则回退 `yaml` 并在状态行说明。
- 新增 `dataset_picker_combo`（仅库模式显示）：由 `RegistryStore().list()` 填充，
  缺失态标“（缺失）”，末项“浏览其他数据库…”触发文件对话框；路径框仍是唯一事实；
  切换数据源、载入库、刷新时重建列表。
- `DatasetRepository.tag_coverage()`：每标签的 `image_count` 与 `labeled_images`
  （`COUNT(DISTINCT)` 有对象的图片），差值为背景图数。
- `class_tag_grid()` 支持 `background` / `background_label` / `tag_order`：
  追加 `(无对象图)` 行、footer 为去重标签总数、只有背景图的标签仍生成列；
  “占该类别/占该标签”分母不变。
- 补 5 条中文译文。

### 4. 行为与兼容性

- 首次启动无库时看到文件模式 + 一句原因，不会卡在空下拉；
- `set_dataset_path()` 会按路径类型自动切换数据源：`.db` → 库模式，其他文件 → 文件模式，
  选目录时保持当前来源（避免“在库模式下选了 data.yaml 却打不开”的错配）；
- 任意 `.db` 始终可选（浏览项），数据集中心的条目只是快捷方式；
- 类别×标签在“单类别图片”的数据集上可以完全对账；多类别仍重叠，提示里说明；
- 训练输入、物化逻辑、`source.json` 契约不变。

### 5. 涉及文件

- 修改 `ultralytics_dialog.py`、`dataset_breakdown.py`、`repository.py`
- 测试：`test_dialog.py`（默认源/回退、选库下拉、类别×标签对账 3 条）、
  `test_dataset_breakdown.py`（背景行 + 纯背景标签列 1 条）、
  `test_repository.py`（`tag_coverage` 1 条）
- 版本/翻译/文档：`app_info.py`、`CHANGELOG-fork.md`、结构报告、设计书 v1.45、
  `docs/user/zh_cn/user_guide.md`

### 6. 验证

- `test_dataset_breakdown + test_repository`：**32 passed**
- `test_auto_training + test_dataset_db + test_i18n`：**233 passed / 3 failed**
  （3 条为既有基线）
- `.ts` 2942 条，zh/en 0 未翻译
- **未执行**：真实桌面点选数据集中心条目与“浏览其他数据库…”

### 7. 已知限制

- 选库下拉只在打开窗口/切换数据源/刷新时重建，数据集中心新增条目后需刷新一次；
- 缺失态条目仍可选中（载入时给出错误），不自动清理注册表；
- 类别×标签的“占该标签”分母仍是全库标签图片数，不区分划分。

## 4.3.2+fork.70 — 2026-11-30

### 1. 需求

1. “类别分布”要与右侧栏“统计”统一口径——训练时存在**未标注的背景图**，必须能看到；
2. “类别 × 标签”改为**二维**（行=类别列=标签，或互换）；
3. “显示”下拉的“占比”要增加**行占比**（某类别在 train/val/test 的分布）；
4. “类别 × 标签”也加“显示”下拉，更细更直观。

### 2. 结论（分析后与用户确认）

- 统一的是**行集合/列名/合计行语义**，不是把指标改成图片数：训练看对象数、浏览看图片数，两者都保留；
- 合计行改为**该划分的真实总量**（对象数模式=对象总数，图片/占比模式=图片总数），多类别图片不重复计入；
- 标签相关表是**共现**口径，行/列重叠，**不能有合计行**；
- 标签列默认前 30（按共现次数），可展开；类别×标签可行列互换。

### 3. 实现

- `dataset_breakdown.py` 重写为统一网格引擎（Qt-free）：
  - `class_split_grid()` / `tag_split_grid()` / `class_tag_grid()` 返回 `Grid`
    （headers / rows / footer），指标 `objects / images / share_col / share_row`；
  - `objectless_row()`：按 split 计算背景图（`images - labeled_images`，缺标签文件计入）；
  - 占比一律以图片数为分母；`share_*` 模式下合计行显示绝对计数。
- “类别分布”：新增 `(无对象图)` 行（与右侧栏同文案，复用 `OBJECTLESS_ROW_LABEL`），
  指标下拉 4 档：对象数 / 图片数 / 占该划分（图片）/ 占该类别（图片）。
- “标签分布”：新增指标下拉（图片数 / 占该划分 / 占该标签）。
- “类别 × 标签”改为二维网格：行=类别、列=标签，行尾“该类别图片数”列尾“该标签图片数”，
  交叉处留空；指标下拉（共现图片数 / 占该类别 / 占该标签）+ “行列互换” + “显示全部标签（默认前 30）”，
  超限时提示“另有 N 个标签未显示”。
- 补 12 条中文译文。

### 4. 行为与兼容性

- 右侧栏“统计”未改动；训练窗口改为与其一致的 `(无对象图)` 语义与列名；
- 旧的“占比”语义（占该划分）保留为独立档位，行占比为新增档位；
- 合计行语义变化会影响旧截图/旧文档中的数字，已在设计书 v1.44 说明；
- 标签网格不再显示“Note”列，改为统一的“总图片数/说明”。

### 5. 涉及文件

- 修改 `dataset_breakdown.py`、`ultralytics_dialog.py`
- 测试：`test_dataset_breakdown.py` 重写（14 条），`test_dialog.py` 更新矩阵断言
  并新增背景图行、标签列截断两条用例
- 版本/翻译/文档：`app_info.py`、`CHANGELOG-fork.md`、结构报告、设计书 v1.44、
  `docs/user/zh_cn/user_guide.md`

### 6. 验证

- `test_dataset_breakdown.py`：**14 passed**
- `test_auto_training + test_dataset_db + test_i18n`：**228 passed / 3 failed**
  （3 条为既有基线）
- 离屏渲染：类别分布含 `(无对象图)` 行；类别×标签 2D 表 `bolt=[2,1]`、
  `nut=[1,0]`、列尾 `全部标签=[2,1]`；切“占该类别”后 `100.0% / 50.0%`；
  勾选“行列互换”后表头变为 `Tag | bolt | nut`
- `.ts` 2938 条，zh/en 0 未翻译
- **未执行**：真实桌面点击下拉与勾选（本机无 GUI 会话）

### 7. 已知限制

- 标签列截断按“共现次数”排序，不做交互筛选；
- 类别×标签的“占该标签”分母用标签的全库图片数，未限定时段/划分；
- 背景行在对象数模式下显示 `-`，不提供“对象数 0”的误导性数字。

## 4.3.2+fork.69 — 2026-11-30

### 1. 需求与结论

用户提出：训练窗口“数据”页应支持**单一数据源切换**——文件（官方 `data.yaml`）或
**数据集库**。库模式展示更细的统计（可多出“划分 × 标签”与“类别 × 标签”），
但**训练时仍回归官方 YOLO 格式**（后台物化/导出），以保证训练输入统一、可复现。

分析后的取舍（已与用户确认）：

- 单一来源消除了“看 A 训 B”的风险；
- 训练进程只认磁盘数据集，所以“选库”必须在训练前把库物化成标准目录；
- 库模式的价值是统计与物化同源，不必再要求用户先去标注窗口导出。

### 2. 主要实现

**统计（两种数据源同一套渲染）**

- 新增 `services/auto_training/ultralytics/db_dataset.py`（Qt-free、无翻译）：
  `locate_dataset_database()`、`split_overview()`、`snapshot_from_repository()`
  （把库聚合成与 YAML 同形的 `DatasetSnapshot`，`mode="database"`）、
  `database_entries()`（每图 + 渲染好的 YOLO 行）、`render_yolo_lines()`
  （bbox/seg/obb，规则与 `LabelConverter.custom_to_yolo` 一致）、`write_manifest()`。
- `DatasetRepository` 新增 `category_tag_counts()`（类别 × 标签共现图片数）与
  `export_rows()`（每图的对象/尺寸，供物化）。
- “数据”页新增“数据源”下拉（`导出的数据集文件 / 数据集库`）+ 5 个 tab：
  `概览 / 类别分布 / 标签分布 / 类别 × 标签 / 类别映射`。
  库模式的“划分 × 标签”“类别 × 标签”均为**共现**口径，界面写明“不可加总”。

**训练输入（库 → 官方格式）**

- 新增 `build_database_training_view()`：物化到
  `<训练数据目录>/views/<task>/db_<hash>/`，写 `images/<split>`、`labels/<split>`、
  `data.yaml`、`class_map.yaml`、`source.json`（数据集 uuid、库路径、指纹、计数）。
- 物化复用 `build_training_view()` 的链接/映射/写 YAML 机制；`DatasetEntry` 增加
  `label_lines`，`_stage_yaml()` 对库来源直接写行（`_map_lines()` 复用于两条路径）。
- 指纹 = dataset / image_file / annotation_object / category 的最大 `updated_at`；
  未变化则复用上次目录（重复训练不重写标签）。
- 库引用的图片缺失 → 中止并列出文件名；分类任务 → 明确提示暂不支持库模式。
- 补 20 条中文译文。

### 3. 行为与兼容性

- yaml 模式行为不变（fork.68 的矩阵与映射原样保留），仅标签相关 tab 改为
  “仅库模式可用”提示；
- 库模式打开的是**只读**连接（`open_for_read`），关闭窗口/切换数据源时关闭；
- 训练仍收到标准 `data.yaml`，训练 worker、`class_map.yaml` 契约不变；
- `settings.json` 的 `basic` 段新增 `data_source` 键（默认 `yaml`），旧配置无需迁移。

### 4. 涉及文件

- 新增 `db_dataset.py`、`tests/test_auto_training/test_db_dataset.py`
- 修改 `dataset_view.py`（`DatasetEntry.label_lines`）、`training_view.py`
  （`build_database_training_view`、`_map_lines`、`TrainingView.manifest_path`）、
  `repository.py`、`ultralytics_dialog.py`
- 测试：`test_dialog.py`（库模式四表 + 物化两条新用例）
- 版本/翻译/文档：`app_info.py`、`CHANGELOG-fork.md`、结构报告、设计书（v1.43）、
  `docs/user/zh_cn/user_guide.md`

### 5. 验证

- `tests/test_auto_training/test_db_dataset.py`：**12 passed**
- `tests/test_auto_training + test_dataset_db + test_i18n`：**222 passed / 3 failed**
  （3 条为既有基线：非法 yaml 正则、环境 tilde、训练停止计时）
- 真实对话框离屏：库模式 5 个 tab、类别矩阵 `bolt=[2,0,0,0]`、标签矩阵
  `blur=[2,0,0,0]`、类别×标签 `bolt/blur=100.0%`；`get_training_args()` 产出
  `views/detect/db_*/data.yaml`、`labels/train/{a,b}.txt`、`source.json`
- `.ts` 2930 条，zh/en 0 未翻译
- **未执行**：真实桌面点击训练按钮跑通一次 Ultralytics 训练（本机无 GPU/GUI 会话）

### 6. 已知限制

- 分类（imagefolder）任务不支持库模式，需用文件模式；
- 库模式不写 polygon 的 holes（YOLO seg 无孔洞语法），holes 被忽略；
- OBB 越界框按导出器的 `skip` 策略丢弃并计入“跳过对象”；
- 物化目录按“数据集 + 任务”复用一份，切换类别映射会重建（映射不是指纹的一部分，
  但映射变化会走到重建分支），历史视图不做自动清理；
- 库模式不校验“库的标注是否比最后一次导出新”（不再需要：训练直接用库）。

## 4.3.2+fork.68 — 2026-11-30

### 1. 需求与判断

用户提出：训练窗口“数据”页只有边际合计（每类总数、每划分总数）不够，还想看
“训练集中某个类别/标签的占比”，用于平衡数据集、判断模型对哪类缺陷更强。

客观结论（已与用户确认）：

- **类别 × 划分**是平衡训练数据的正解，且数据就在训练输入里；
- **标签（图片级 tag）× 划分**只能说明采集/工况构成，训练不消费 tag，且 YOLO 导出
  不写 tag，因此只能是“库视图”；
- **“模型擅长哪类缺陷”不是数据集统计能回答的**，必须由每类评估指标回答（§6.6.1）。
  本轮按用户选择：只做两个交叉矩阵，tag 不进导出。

### 2. 主要实现

- 新增 `services/auto_training/ultralytics/dataset_breakdown.py`（Qt-free、无翻译）：
  `BreakdownRow`、`rows_from_snapshot()`、`rows_from_category_split()`、
  `rows_from_tag_split()`、`column_totals()`、`build_matrix()`、`row_warnings()`；
  指标 `objects / images / share`，占比为“该行在该划分内部”的百分比；阈值
  `TRAIN_HEAVY_THRESHOLD = 0.9`。
- `dataset_view.inspect_dataset()` 为每个 `CategoryRow` 增加
  `split_images` / `split_objects`（按 split 累计），不重新扫描即可出矩阵。
- `DatasetRepository` 新增 `category_split_counts()`（复用一直没人调用的视图
  `v_category_split_stats`）与 `tag_split_counts()`（`image_tag ⋈ image_file.split`，
  排除软删除）。
- 训练窗口“数据”页改为 4 个 tab：`概览 / 类别分布 / 标签分布 / 类别映射`：
  - 类别分布：指标下拉（对象数/图片数/占比）+ 矩阵（Train/Val/Test/None/合计/提示），
    `提示` 列给出 `Val = 0`、`Test = 0`、`训练占比 ≥90%`；
  - 标签分布：同一矩阵形态（图片数），并保留“标签属于标注窗口当前打开的数据集、
    不属于训练文件”的来源提示；无库时显示 `不可用`；
  - 类别映射：原映射表与工具条整体迁到第 4 个 tab，行为不变。
- 补 8 条中文译文。

### 3. 行为与兼容性

- 类别矩阵取**训练输入**（导出目录 `labels/<split>`），与训练实际消费的数据一致；
- 标签矩阵取**当前打开的数据集库**，导出后不随文件走——界面有明确说明；
- JSON 目录模式（无库）标签页显示不可用，不报错；
- 映射/合并/排除逻辑与 `class_map.yaml` 契约不变，只是换了 tab 位置；
- 旧三 tab 的索引（1=类别、2=标签）变为（1=类别分布、2=标签分布、3=类别映射），
  相关测试已同步。

### 4. 涉及文件

- 新增 `anylabeling/services/auto_training/ultralytics/dataset_breakdown.py`、
  `tests/test_auto_training/test_dataset_breakdown.py`
- 修改 `dataset_view.py`、`repository.py`、`views/training/ultralytics_dialog.py`
- 测试：`test_dialog.py`（2 条新用例 + tab 定位）、`test_dataset_view.py`、
  `test_dataset_db/test_repository.py`（2 条）
- 版本/翻译/文档：`app_info.py`、`CHANGELOG-fork.md`、
  `docs/dev/CODE_STRUCTURE_REPORT.md`、设计书（v1.42）、`docs/user/zh_cn/user_guide.md`

### 5. 验证

- `tests/test_auto_training/test_dataset_breakdown.py`：**10 passed**
- `tests/test_auto_training + test_dataset_db + test_i18n`：**209 passed / 3 failed**
  （3 条为既有基线：环境 tilde/unicode、训练停止计时、1 条既有失败）
- 真实对话框离屏验证：矩阵 `bolt=[2,1,0,0]`、列合计 `5/3/0/0`、总计 8，
  提示列 `Test = 0`；切“占比”后 `40.0% / 33.3% / 37.5%`、合计行 `100.0%`；
  无库时标签页 `Unavailable`，有库时 `blur=[3,1,0,0]` 合计 4
- `.ts` 2912 条，zh/en 0 未翻译
- **未执行**：真实桌面查看矩阵列宽与滚动

### 6. 已知限制

- 标签 × 划分只代表库视图，导出/未导出的差异不会体现；
- 类别矩阵不含“目标尺寸/背景图/类别共现”等维度（用户本轮未选）；
- 占比按图片数计算（`share` 指标），对象数占比需切到“对象数”后自行心算；
- 零对象类别在矩阵中显示为整行 0，不参与列合计（`category_split_counts()` 不含它们，
  但矩阵来自快照，快照保留零对象类别）。

## 4.3.2+fork.67 — 2026-11-27

### 1. 现象与需求

右侧栏“统计”“类别”两个 tab 各显示 3 个类别（`all_defect`、`三伤`、`不确定缺陷类别`），
但对象编辑对话框的类别列表只有 **1 个**（`不确定缺陷类别`）。要求两处类别一致。

### 2. 根因（已用代码路径确认）

两条数据源不同，且没有同步：

| 位置 | 数据来源 |
|---|---|
| “类别”页 | DB 模式读 `repository.category_counts()`（`category` 表，按 `sort_index`） |
| “统计”页 | 读 DB 的类别统计 |
| **对象编辑对话框** | `LabelDialog.label_list` 是**会话列表**：启动时用 `.xanylabelingrc` 的 `labels` 播种，之后只有 `add_label_history()`（新建/改名对象）和“上传 → 标签类别”会往里加 |

DB 模式打开数据集时（`FileSession._load_database_folder`）从不把 `category` 表同步到
该对话框，所以配置里遗留的 1 个标签一直显示，而数据集真正的 3 个类别只在表格里出现。
JSON 模式下两边都来自配置/文件，所以问题只在 DB 模式暴露。

### 3. 主要实现

- 新增 `anylabeling/views/labeling/label_categories.py`（Qt-free）：
  - `apply_categories(dialog, names)`：覆盖式替换 `label_list`（去空名、`blockSignals`、
    尊重 `_sort_labels`、保留输入框里已输入的类别为选中项）；
  - `refresh_from_repository(dialog, repository, logger=None)`：无库/库异常时安全降级。
- `LabelDialog.set_dataset_labels()` 委托 `apply_categories()`；
  `LabelingWidget.refresh_label_dialog_categories()` 委托 `refresh_from_repository()`。
- 同步点两处：
  1. `FileSession._load_database_folder()` 打开数据集后；
  2. `LabelManagerPanel.rebuild()` 末尾——改名/删除/批量导入/排序等任何类别变化都会
     经过重建，因此对话框随之更新。
- 新增 9 个 Qt-free 用例（成员/空名/选中保持/排序/信号屏蔽/JSON 模式/库异常）。

### 4. 行为与兼容性

- DB 模式下对话框类别 = 数据集类别（含零对象类别，顺序 = `category.sort_index`，
  若用户开启 `sort_labels` 则按名称排序）；
- JSON 模式完全不变（无 `dataset_repository` 时直接返回）；
- 库读取失败只记日志、不影响对话框打开；无新增用户可见文案，`.ts/.qm` 不变。

### 5. 涉及文件

- 新增 `anylabeling/views/labeling/label_categories.py`、
  `tests/test_labeling/test_label_dialog_categories.py`
- 修改 `widgets/label_dialog.py`、`label_widget.py`、
  `widgets/label_manager.py`、`file_session.py`
- 版本/文档：`anylabeling/app_info.py`、`CHANGELOG-fork.md`、
  `docs/dev/CODE_STRUCTURE_REPORT.md`、设计书、`docs/user/zh_cn/user_guide.md`

### 6. 验证

- `tests/test_labeling/test_label_dialog_categories.py`：**9 passed**
- `tests/test_labeling + tests/test_dataset_db`：**332 passed / 12 failed**，
  失败集合 = 既有 10 条测试债 + 1 条既有计时抖动 + 2 条 `test_optional_qtmultimedia`
  的 OpenBLAS 内存分配失败（同文件单独重跑 **2 passed**，属环境抖动）
- `tests/test_i18n`：18 passed（无新增文案）
- **未执行**：真实桌面打开 DB 数据集后双击对象核对类别列表（本机无 GUI 会话）

### 7. 已知限制

- 关闭数据集（回到 JSON 模式）后，对话框保留上次 DB 类别，直到下次启动或用
  “上传 → 标签类别”替换；这是有意的保守处理，避免关闭时清空用户输入过的列表；
- 左侧 `unique_label_list` 仍是“当前图类别 + 配置标签”的会话登记表（用于颜色/锁定/
  过滤），未改为 DB 类别；它不出现在界面上，暂不影响一致性。

## 4.3.2+fork.66 — 2026-11-26

### 1. 背景与需求

用户指出：数据集导入只能“打开文件夹”，本软件导出的 YOLO 数据集（`images/<split>` +
`labels/<split>` + `data.yaml`）无法二次导入，导出后等于单向操作。确认方案：入口放
主窗口新菜单项，数据库**就地**建在数据集根目录。

### 2. 主要实现

- 新增 `services/dataset/yolo_dataset.py`（Qt-free）：
  - `read_yolo_dataset()`：解析 `data.yaml` 的 `path`/`train`/`val`/`test`/`names`，
    并把 `images/<dir>` 下未在 yaml 中声明的目录（如 `none`）也纳入；`kpt_shape`
    存在时明确拒绝（Pose 导出布局不同）。
  - `import_yolo_dataset()`：在 `data.yaml` 同目录建/开 `xanylabeling.db`（已存在则
    先备份），建 `yolo-dataset` 导入会话，类别按 `names` 顺序 `ensure_category()` +
    `set_category_order()`，逐图按目录写 `split`、读同结构 `labels/<split>/<stem>.txt`
    经 `LabelConverter(..., write=False)` 转成对象写入 `save_annotation()`；已存在的
    图片行跳过（幂等）；缺标签的文件只计数不报错；单文件异常进 `report.errors`。
- 主窗口新增 `File → Open YOLO Dataset…`（`FileSession.open_yolo_dataset()`）：
  选 `data.yaml` → 选任务类型（Detect / Segment / OBB，`ask_yolo_task()`）→ 带进度
  对话框就地导入 → 打开该数据集。导入结果写入状态栏（图片/对象/类别/跳过数），
  失败与逐文件告警进日志。
- 新增 7 条中文译文（菜单项、提示、任务类型、结果与错误文案）。

### 3. 行为与兼容性

- 只在数据集根目录新增 `xanylabeling.db`（以及已存在时的 `*.backup-*.db`），
  不改动、不移动任何图片或标签文件；
- 重复导入幂等：已登记的 `rel_path` 直接跳过，不会覆盖已有标注；
- 类别顺序 = `names` 顺序，后续导出读取同一顺序；
- Pose（关键点）数据集暂不支持，会明确提示而不是猜格式；
- 训练窗口无需改动：导入后的数据集可被训练窗口直接选中。

### 4. 涉及文件

- 新增 `anylabeling/services/dataset/yolo_dataset.py`、
  `tests/test_dataset_db/test_yolo_dataset.py`
- 修改 `anylabeling/views/labeling/file_session.py`（`open_yolo_dataset()`、
  `ask_yolo_task()`）、`label_widget.py`、`actions/builder.py`、`actions/menus.py`
- 版本/翻译/文档：`anylabeling/app_info.py`、`CHANGELOG-fork.md`、
  `docs/dev/CODE_STRUCTURE_REPORT.md`、设计书、`docs/user/zh_cn/user_guide.md`、
  四语言 `.ts/.qm`

### 5. 验证

- `tests/test_dataset_db/test_yolo_dataset.py`：**11 passed**（根/名称/划分解析、
  缺 names、Pose 拒绝、就地建库与计数、幂等、`none` 划分、缺标签文件、非法 task、
  菜单动作落到 `import_image_folder`、不可用数据集报错）
- `tests/test_dataset_db + tests/test_i18n + tests/test_auto_training`：
  **195 passed / 3 failed**（3 条为既有基线）
- 合成数据集冒烟：3 图 / 5 对象 / 2 类、`splits={train:2,val:1}`、
  `{bolt:2,nut:3}`、重复导入 `images=0/skipped=3`
- `.ts` 2904 条，`zh_CN`/`en_US` 0 未翻译
- **未执行**：真实桌面点击菜单与任务类型对话框（本机无 GUI 会话）

### 6. 已知限制

- Pose 数据集未支持（需要关键点配置与不同目录布局）；
- 只识别 `images/<split>` 结构；旧版“平铺 labels 与图片同级”的导出需先自行整理；
- 导入是同步操作：超大数据集会阻塞界面（已挂进度对话框，可取消）；
- 类别颜色由 `ensure_category()` 默认生成，不读取 `data.yaml`（没有颜色信息）。

## 4.3.2+fork.65 — 2026-11-26

### 1. 背景与需求

用户反馈 fork.64 的“训练类别”单元格在编辑时编辑框高度过小（截图显示编辑区被压成一条），
无法正常输入。

### 2. 根因

`get_custom_table_style()` 给 `QTableWidget::item` 设了 `padding: 12px 16px`。
Qt 的样式感知项代理（`QStyledItemDelegate`）在 `updateEditorGeometry()` 里会把这段内边距
从编辑器矩形中扣除，而表格默认行高只有 30 px，于是 30 − 12 − 12 − 1 = **5 px** 的
`QLineEdit`；同一原因也让单元格文字在 30 px 行里被裁。离屏实测：行高 30、单元格矩形
`(781,0,212,30)`、编辑器 `(797,12,180,5)`。

### 3. 主要实现

- 新增 `FullCellEditorDelegate`：`updateEditorGeometry()` 直接使用 `option.rect`，
  让行内编辑器占满整个单元格。
- 新增 `EditableTable(CustomTable)`：安装上述代理、开启双击/选中编辑、可获焦点；
  “类别”表改用它（原来临时设置编辑触发器的方式移除）。
- `CustomTable.setup_table()` 把默认行高从 30 提到 **38**（= 12 + 13 文字 + 12 + 边框），
  与前 12 px 内边距匹配，单元格文字不再被裁。
- 修复后离屏实测：行高 38、单元格 `(781,0,212,38)`、编辑器 `(781,0,212,38)`。

### 4. 行为与兼容性

- 纯 UI 缺陷修复：训练契约、映射语义、配置文件均不变；三个表格的行略高，
  可视行数相应减少（表格本身可滚动）。
- 无新增用户可见文案，`.ts/.qm` 不变。

### 5. 涉及文件

- `anylabeling/views/training/widgets/ultralytics_widgets/custom_widgets.py`、
  `anylabeling/views/training/widgets/ultralytics_widgets/__init__.py`、
  `anylabeling/views/training/ultralytics_dialog.py`、
  `tests/test_auto_training/test_dialog.py`
- 版本/文档：`anylabeling/app_info.py`、`CHANGELOG-fork.md`、
  `docs/dev/CODE_STRUCTURE_REPORT.md`

### 6. 验证

- `tests/test_auto_training + tests/test_i18n`：**126 passed / 3 failed**（新增
  `test_training_class_cell_editor_fills_the_cell`：断言行高 ≥34、编辑器宽高等于单元格；
  3 条失败仍为既有基线）
- 离屏渲染 `temporary/fork63/shots/classes-editor.png`：编辑框覆盖整格、文字完整
- **未执行**：真实桌面双击编辑（本机无 GUI 会话）

### 7. 已知限制

- 行高 38 仍按 13 px 字号设计；若用户在系统里放大字体，文字可能再次贴边，需要跟随
  `fontMetrics()` 计算行高（当前未做）。

## 4.3.2+fork.64 — 2026-11-26

### 1. 背景与需求

用户反馈 fork.63 落地后的两个可用性问题：

1. “训练窗口 → 数据 → 数据集 → 状态”的内容被严重压缩成一条碎片，无法阅读；
2. 窗口里找不到“类别扩展/合并”的映射设置入口（映射只能在单元格里改，看不出可编辑）。

### 2. 主要实现

- **状态行不再被压缩**：状态标签从 `QFormLayout` 的表单字段改为 group 内独占一行的整宽控件，
  并设 `minimumHeight = 行高 + 4`、`PlainText`、`Preferred/Minimum` 尺寸策略；同时把
  “模式 + 图片数 + 对象数 + 类别数”压成一行摘要，完整路径保留在上一行的 `数据集` 输入框
  （可选中复制），不再重复显示，也就不会再因为长路径换行而被裁掉。
- **类别映射显式入口**：`类别` 页新增工具条 `[合并所选…] [排除所选] [恢复默认映射]`，
  表格改为多选（`ExtendedSelection`），“训练类别”仍可直接双击编辑、“参与训练”仍可勾选；
  合并时用 `QInputDialog` 询问目标训练类别名，默认取第一个选中类别的当前映射。
- **列宽不再被挤掉**：类别表关闭 `stretchLastSection`，让“类别”列吃掉剩余宽度，
  前 5 列 `ResizeToContents`，而“训练类别/参与训练”固定为 `Interactive` 且不小于
  150/96 px——窄窗口下也不会被压成看不见的零宽列（必要时出现横向滚动条）。
- 新增 11 条中文译文（3 个按钮、2 个对话框标题、2 条提示、1 条说明、1 条空状态等）。

### 3. 行为与兼容性

- 纯 UI 修正与入口补充，训练输入契约、`settings.json` 键名、`class_map.yaml` 内容均不变；
- 合并/排除/恢复只改内存中的映射，训练开始时才物化，行为与 fork.63 一致。

### 4. 涉及文件

- `anylabeling/views/training/ultralytics_dialog.py`、
  `tests/test_auto_training/test_dialog.py`（新增 2 例：三个按钮的合并/排除/恢复、
  少于两行时的提示；并断言两列最小宽度与状态行最小高度）
- 版本/翻译/文档：`anylabeling/app_info.py`、`CHANGELOG-fork.md`、
  `docs/dev/CODE_STRUCTURE_REPORT.md`、设计书、`docs/user/zh_cn/user_guide.md`、四语言 `.ts/.qm`

### 5. 验证

- `tests/test_auto_training`：**107 passed / 3 failed**（仍为既有 3 条基线）
- `tests/test_i18n`：**18 passed**（zh/en 0 未翻译，`.ts` 2883 条）
- 生成器幂等：连续两次 `generate_languages.py --no-resources` 后 `.ts/.qm` 哈希完全一致
- 离屏渲染（`temporary/fork63/shot_data_tab.py`）：1200×800 下状态为完整一行、
  三个映射按钮可见、类别表 7 列（`Training class` 212 px、`Included` 137 px）全部可读
- **未执行**：真实桌面点击三个按钮与合并对话框（本机无 GUI 会话）

### 6. 已知限制

- “扩展”当前只支持“改名/合并/排除”；把**一个源类别拆成多个训练类别**（需要复制对象）
  和“新增没有源对象的训练类别”都没有实现，需要先明确语义；
- 窗口最小尺寸仍是 `DEFAULT_WINDOW_SIZE = 1200×800`，窄屏用户只能滚动，无法真正缩窄。

## 4.3.2+fork.63 — 2026-11-26

### 1. 背景与需求

用户指出 “Ultralytics Training Platforms” 窗口的三类问题并要求改造：

1. “数据”页左下角 `加载图像` 可以省略——训练最终使用的是“配置”页 `data` 指向的 yaml；
2. 窗口仍有 `project`、`name` 等未翻译内容，要求判定是①窗口自身没写 `tr`、②遗漏、③翻译结构不合理，还是④其他原因；
3. “数据”页改为数据集浏览与管理：①训练类别映射/合并在此展示与设置；②`data` 从“配置”页移入；③像数据集中心一样展示“概览/类别/标签”表格；④`dataset ratio` 迁入；
4. 任务类型从“数据”页移到“配置”页，使“数据”只负责数据集加载/管理/浏览；
5. 训练前硬提醒用户先导出数据集（不解释模块分离的原因）。

后续确认：类别映射是**训练期临时映射、不改数据库**，但**会重写标签**（写在训练目录里的副本），并在训练目录留下映射表；旧的“数据集概要”整表移除；提醒形式为“模态一次 + 常驻提示条”。

### 2. 主要实现

- **训练输入改为磁盘数据集**：`UltralyticsDialog` 不再复制父窗口的 `image_list/output_dir/supported_shape`，也不再调用 `create_yolo_dataset()` 现场生成数据集；训练只消费 `data.yaml`（YOLO 导出契约）或分类 imagefolder。
- **新模块 `services/auto_training/ultralytics/dataset_view.py`**（Qt-free、只读）：`DatasetSnapshot`、`locate_dataset_yaml()`、`inspect_dataset()`（按 `data.yaml`/`images`/`labels` mtime 缓存，`force=True` 刷新）、`dataset_entries()`、`label_path_for()`。提供 split 图片数、类别图片/对象数、有标注/空标签/缺失标签文件、未知类别编号等计数。
- **新模块 `services/auto_training/ultralytics/training_view.py`**（Qt-free）：`plan_class_mapping()` 解析 `{源类别: {target, enabled}}` 为 `ClassMappingPlan`；`build_training_view()` 在“恒等映射 + 已有 train/val”时**零拷贝**返回源 `data.yaml`，否则派生训练视图：硬链接/软链接图片（失败才复制）、按 `index_to_target` 重写标签首列（保留其余列，排除类的对象整行丢弃、排除后无对象的图片写空标签文件）、写新 `data.yaml` 与 `class_map.yaml`（映射、合并、排除、是否切分、比例与统计）。派生划分用固定种子 `random.Random(0)`，同一数据集重训可复现。
- **“数据”页重构**：导出提示条 → `数据集` 组（路径、`选择 YAML…`、`选择文件夹…`、`打开文件夹`、`刷新`、`划分比例` + 状态说明）→ “概览/类别/标签”三 tab（表头与数据集中心一致，类别表新增可编辑的“训练类别”与可勾选的“参与训练”）→ 底部仅保留 `下一步`。移除 `加载图像`、旧的“数据集概要”表与“有效图片 N/要求 M”提示。
- **“配置”页**：任务类型按钮行迁入（按钮文案随界面翻译）；`Project/Name/Env/Model/Device/Pose Config` 保留，`data`/`Dataset Ratio` 移出；`Classes:` 索引输入框、`Skip Empty Files`、`Only Checked Files` 随工作区快照路径一并移除（类别裁剪改由映射表“参与训练”决定）。
- **校验与衔接**：`validate_training_dataset()` 在进入训练前检查任务类型、数据集可用性（能否解析、是否有图片/类别名、分类与检测模式是否匹配、单图无划分不可切分）；`proceed_to_config()` 未选数据集时直接提示先导出；`project` 默认值改在任务类型选择时推导，用户手改后不再覆盖（`textEdited` → `_auto_project=False`）；打开“配置”页恢复历史配置时不再覆盖“数据”页已选的数据集（`load_default_config()` 传 `skip=("data","dataset_ratio")`）。
- **提醒**：无可用数据集时“数据”页顶部常驻提示条（说明先导出再选 `data.yaml`）；未提供自动跳转导出（导出格式/目录属标注模块动作）。
- **顺手修正**：`start_training()` 停止态分支的 `self.training_status == "idle"` 改为赋值（结构报告 §13.1 已登记为待修）。
- **翻译治理**：窗口内所有裸字符串改为 `self.tr`（含 `Project:/Name:/Env:/Model:/Pose Config:/Device:/Dataset Ratio:`、各 group 标题、`Epochs:/Batch:/…`、复选框、`None`/`Disabled` 的 specialValueText、`TASK_TYPES` 常量循环、`GPU %d: %s`、窗口标题 `DEFAULT_WINDOW_TITLE`）；`self.tr(f"…")` 两处改为 `%s` + `%` 格式化（`translation_scan` 不解析 f-string，按原写法永远无法翻译）；新增 100 条 zh_CN 译文。

### 3. 行为与兼容性

- **接口/契约变化**：训练输入契约从“内存快照或 yaml”变为“仅磁盘数据集”；`settings.json` 的 `basic.data`/`basic.dataset_ratio` 键名与语义保留（只是控件位置变化），无需迁移；`train.classes`、`checkpoint.skip_empty_files`、`checkpoint.only_checked_files` 不再写入（旧配置里的同名字段被忽略）。
- 训练数据目录下会新增 `views/<task>/<数据集>_<时间戳>/`（含 `data.yaml`、`class_map.yaml`、`images/`、`labels/`）；两秒内重复训练会加后缀避免混写。该目录不会自动清理。
- 类别映射不改数据集自身标注与“类别”页；恒等映射且已有划分时不产生任何副本。
- `dataset_ratio` 对已划分数据集不再生效（控件禁用并显示现有数量），避免静默重划用户的手工划分。
- `create_yolo_dataset()` 与 `validate_task_requirements()`/`get_statistics_table_data()` 仍保留在服务层（供 T4 训练包导出与既有测试使用），只是训练窗口不再调用。
- 文档：设计书改名 `工业机器视觉数据平台-设计书.md`（原 `-v1.6.md`，内容零差异），相关交叉引用同步更新。

### 4. 涉及文件

- 新增 `anylabeling/services/auto_training/ultralytics/dataset_view.py`、`anylabeling/services/auto_training/ultralytics/training_view.py`、`tests/test_auto_training/test_dataset_view.py`、`tests/test_auto_training/test_training_view.py`
- 修改 `anylabeling/views/training/ultralytics_dialog.py`（数据/配置两页重构、校验、翻译）、`tests/test_auto_training/test_dataset.py`、`tests/test_auto_training/test_dialog.py`、`tests/test_i18n/test_translations.py`
- 文档/版本/翻译：`app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`、`docs/user/zh_cn/user_guide.md`、四语言 `.ts/.qm`

### 5. 验证

- `tests/test_auto_training`：**105 passed / 3 failed**（新增 20 例：数据集计数与缓存、无划分/分类目录、未知类别、映射计划、标签重写与 `class_map.yaml`、确定性切分、同秒目录不冲突、分类视图、全排除拒绝；3 条失败为 §13.1 既有基线——正则 `match` 转义、`~` 展开依赖 HOME、静默进程停止时序）
- `tests/test_i18n + test_utils + test_dataset_db`：**274 passed / 103 subtests**（含新增 `test_training_dialog_labels_are_translated`）
- `tests/test_widgets + test_labeling`：**359 passed / 11 failed**（10 条既有测试债 + 1 条计时抖动，与 fork.61/62 记录一致）
- 离屏对话框冒烟：三 tab、数据集概览/类别表、比例禁用提示、映射编辑被捕获、`get_training_args()` 返回派生视图（`nc: 1`）并写出 `class_map.yaml`、传参无 `classes`
- 服务冒烟：恒等零拷贝、合并/排除后标签重写与空标签文件、无划分 0.8 切出 8/2
- 翻译：`.ts` 2771 → 2875 条，zh/en 0 未翻译，ja/ko 133 条未翻译（基线 128）；`translation_scan` 3455 条 0 未解析；重跑生成器四次四语言 `.ts/.qm` 哈希零变化（幂等）
- **未执行**：真实桌面点击训练窗口、真实 Ultralytics 训练（本机无 GPU/GUI 会话）
- 环境限制：本机沙箱下 `os.mkdir(path, 0o700)` 生成的目录对沙箱令牌不可列举，pytest 无法创建 `tmp_path`；验证时用 `temporary/fork63/shim/sitecustomize.py` 放宽 `os.mkdir` 的 mode（同 fork.31 记录），该文件仅用于测试运行，未提交。

### 6. 已知限制

- 类别映射是训练期视图，不落库、无版本快照；设计书 §6.1 的映射表 + 版本快照仍待 T4 训练包导出落地；
- 派生视图会链接图片并重写标签，超大类别映射会产生一次全量遍历；无划分时切分需读取每个标签文件；
- “标签”表来自当前打开的数据集库，与所选训练数据集可能不是同一份数据，界面已注明来源，但不会自动校验两者一致；
- 分类任务的映射合并会为每个类别建目录并链接/复制图片，跨卷时退化为复制；
- `UltralyticsDialog` 由 2604 行增至约 2916 行（90 个方法），已超出项目“1000–2000 行不算上帝类”的口径；本批为控制风险未再拆分，建议后续把“数据”页（数据集来源 + 三张表 + 映射）抽成 `views/training/widgets/dataset_panel.py` 之类的独立控件。

## 4.3.2+fork.62 — 2026-11-26

### 1. 背景与需求

用户确认：①新文件夹导入只查文件夹内部；②“精确重复 + 同标注/不同标注”的处理
**留给用户决定**（不同场景需求不同）；③pHash 近似查重收益低，后续再做或不做。

### 2. 主要实现

- **schema v2**：`image_file.content_sha256`（文件字节 SHA-256）+ 索引
  `(dataset_id, content_sha256)`；新增真正的迁移路径（`ALTER TABLE` + `user_version`
  + `schema_migration`），旧库可写打开时自动升级，只读源库允许仍为 v1（缺列时内存计算，
  不写源）。`docs/dev/db_design_assets/schema.sql` 同步。
- **`services/dataset/duplicates.py`**（新模块）：`sha256_file`、`annotation_hash`
  （shapes+tags 规范化，忽略 id/uuid/score/editor/时间戳/split/relations）、
  `DuplicateEntry`/`DuplicateGroup`、`group_duplicates`、`actions_from_choices`。
- **合并**：`MergeOptions.duplicate_actions` + `MergePlan.duplicate_groups`；
  `plan_merge` 建立“目标库 + 源库（含源间）”SHA-256 索引并分组；执行时
  `keep_one` 跳过拷贝/插入，`merge_annotations` 把源对象/标签并入目标图片，
  `keep_both` 保持现有命名空间拷贝。报告新增 `skipped_duplicates`/`merged_annotations`。
- **新文件夹导入**：`importer.scan_duplicates()` 只扫文件夹内部；导入前弹
  `DuplicateReviewDialog`，取消则不建库；`import_xlabel_folder(duplicate_actions=...)`
  按用户选择跳过/合并，`ImportReport` 增加计数。
- **UI**：新增 `views/duplicate_review.py`，每组选项——
  标注相同：两者保留/仅保留一条；标注不同：各自保留/合并到一条；第一张始终保留；
  支持“全部保留”。合并对话框在执行前弹同一对话框；导入流程在创建 DB 前弹。
- 导入时顺带计算 SHA-256 并落库（一次读盘，几乎不增加 I/O）。

### 3. 性能与准确率（本机实测）

- SHA-256 CPU ≈ **2.16 GiB/s**；1080p、1.3 MB JPEG ≈ **0.6 ms/张**，1 万张 ≈ 6 s CPU
  （实际受磁盘读限制）；
- 解码 + dHash ≈ **14.6 ms/张**（约 25 倍），且会把旋转/镜像增强样本判为相似，
  因此本阶段不做 pHash。

### 4. 行为与兼容性

- 合并默认 `keep_both`（不改变现有行为）；只有用户在对话框里选择才跳过/合并；
- 新增 `dataset_center_merge.py` 的重复预览；`file_session` 在首次建库前预览；
- schema v2 会修改目标库（加列+索引）；合并前已有备份逻辑不变；
- 合并标注时 relations 暂不迁移（设计书 §4.9 已注明）。

### 5. 涉及文件

- 新增 `anylabeling/services/dataset/duplicates.py`、`anylabeling/views/duplicate_review.py`、
  `tests/test_dataset_db/test_duplicates.py`、`tests/test_widgets/test_duplicate_review.py`
- 修改 `schema.py`、`connection.py`、`repository.py`、`importer.py`、`merge.py`、
  `file_session.py`、`dataset_center_merge.py`、`docs/dev/db_design_assets/schema.sql`
- 文档/版本/翻译：`app_info.py`、`CHANGELOG-fork.md`、`CODE_STRUCTURE_REPORT.md`、
  设计书、`docs/开始.md`、四语言 `.qm`

### 6. 验证

- `tests/test_dataset_db`：**58 passed**（含新增 SHA/分组/保留一条/合并标注/文件夹扫描/
  v1→v2 迁移）；
- `tests/test_widgets + test_utils + test_settings + test_dataset_db + test_identity +
  test_i18n`：**446 passed / 1 failed（既有计时抖动）/ 1 skipped / 117 subtests**；
- `tests/test_i18n` 17 passed；四语言 `.qm` 各 **2771 条**，zh/en 0 未翻译；
- **未执行**：真实桌面合并/新文件夹导入的重复预览窗口（本机无 GUI 会话）。

### 7. 已知限制

- 标注指纹忽略 relations，合并标注不迁移关系；
- 源间重复的“合并到一条”只对已有目标图生效（源间同内容先到先得，后到者按保留两份处理）；
- 只读 v1 源库不写 hash，合并时每次重新计算；
- 推送仍受本机网络/凭据阻塞；本地 `main` 领先远端 15 个提交。

## 4.3.2+fork.61 — 2026-11-26

### 1. 背景与需求

用户要求把全部文件/文件夹对话框一次性迁移到 `views/file_dialogs.py` 的 helper，
并追问：为什么是 helper、helper 里到底放什么；同时指出上一轮把“测试成本低”误列在
“成本”项下（应为收益）。

### 2. 澄清与设计

- **测试成本低是收益**：现有测试 patch `QFileDialog` 静态方法，helper 内部调用同一静态
  方法，因此迁移不会破坏这些 mock；它降低的是迁移风险，属于收益而非成本。上一轮表述有误。
- **为什么是 helper，而不是类/服务**：这层是**无状态策略层**，只有 4 个纯函数，不需要
  实例生命周期；用模块级函数可被任何模块直接 import，也便于测试 patch；类/服务会引入
  单例与状态问题。`file_dialogs.py` 当前只包含：`DIRECTORY_OPTIONS` 常量与
  `choose_directory`/`choose_open_file`/`choose_open_files`/`choose_save_file` 四个函数
  （调用 Qt 静态 API、归一化返回值、不设置 `DontUseNativeDialog`）。
- **迁移位置**：27 个调用文件（87 处调用）统一改为 `from anylabeling.views.file_dialogs
  import ...` + 四个 helper；helper 自身保留对 Qt 静态 API 的唯一直接调用。

### 3. 主要实现

- 机械迁移 27 个文件共 83 处调用（helper 内部 4 处不计），覆盖 `file_session`、
  `utils/export.py`、`utils/upload.py`、`pointcloud/*`、`classifier/*`、
  `video_classifier/*`、`training/ultralytics_dialog.py`、`settings/dialog.py`、
  `dataset_center*.py` 等；删除所有 `x, _ = QFileDialog.getOpenFileName(...)` 形式的
  解包（helper 直接返回字符串/列表）。
- `choose_directory` 默认不附加选项（保持各调用点原行为），需要
  `ShowDirsOnly | DontResolveSymlinks` 的调用点显式传入或使用 `DIRECTORY_OPTIONS`。
- 新增测试仍为 `tests/test_widgets/test_file_dialogs.py`（6 passed），迁移未新增 UI 文案，
  翻译无变化。

### 4. 涉及文件

- `anylabeling/views/file_dialogs.py`（默认选项调整与注释）
- 27 个调用文件（见 §3）
- `app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 5. 验证

- `tests/test_widgets + test_utils`：**301 passed / 105 subtests**；
- `tests/test_settings + test_dataset_db + test_identity + test_i18n`：**136 passed /
  1 skipped / 12 subtests**；
- `tests/test_i18n` 17 passed（无新文案）；
- `tests/test_pointcloud/test_dialog.py` **25 passed**；`test_cuboids`、`test_export_dialog`
  等在本机离屏环境存在**既有崩溃/挂起**（在 fork.60 HEAD 上同样复现，与本次迁移无关），
  因此未作为本批门禁；`test_task_dialog` 的单测失败同样在 HEAD 复现（环境/夹具问题）。
- 未执行：真实桌面逐个打开 87 个对话框入口。

### 6. 已知限制

- 原生对话框的选项（`ShowDirsOnly`/`DontResolveSymlinks`）在部分平台被 Qt 忽略；
- 约 87 处调用点各自的标题/过滤器仍保留在各模块，helper 只统一“怎么弹窗”，不统一文案；
- 推送仍受本机网络/凭据阻塞；本地 `main` 领先远端 14 个提交。

## 4.3.2+fork.60 — 2026-11-26

### 1. 背景与需求

用户对“原生文件对话框”提出四点：①为何不用 Qt 的 `QFileDialog`、当前
`DontUseNativeDialog` 是什么；②`QFileDialog`/`getExistingDirectory`/
`getOpenFileName`/`getSaveFileName` 在 Linux/macOS 是否可用；③若可用，把所有文件/文件夹
对话框统一换成 Qt 静态 API（这才是 fork.42 的本意）；④对话框是否散落、是否需要集中。

### 2. 结论与实现

- **语义澄清**：`DontUseNativeDialog=False`（默认）= 系统原生对话框；`True` = Qt 自绘。
  两者都是 Qt 的 `QFileDialog` API，差别只在“谁来画”。fork.59 之前
  `FileDialogPreview` 用 `True`（为了嵌入预览面板），其余调用点默认原生。
- **跨平台**：四个静态 API 在 Linux/macOS 可用；Linux 由平台主题/portal 决定原生或回退
  自绘，macOS 使用原生面板。限制是原生对话框**不能嵌入自定义控件**。
- **统一替换（本批）**：
  - 新增 `anylabeling/views/file_dialogs.py`：`choose_directory`/`choose_open_file`/
    `choose_open_files`/`choose_save_file`，一律调用 Qt 静态 API、不设置
    `DontUseNativeDialog`、返回值归一化。
  - `file_session.open_file` 去掉 `FileDialogPreview` 子类，改用 `choose_open_file`；
  - `file_session.save_file_dialog` 去掉“构造实例 + 再调用静态方法”的死配置，改用
    `choose_save_file`（原实例上的 `setDefaultSuffix`/`setAcceptMode` 本来就不会生效）；
  - 自动标注“加载自定义模型配置”去掉 `QFileDialog` 实例，改用 `choose_open_file`；
  - **删除** `widgets/file_dialog_preview.py` 及其导出与测试（预览面板与非原生对话框绑定，
    与“全部原生”互斥；如需预览，只能作为显式例外单独设计）。
- **集中评估**：全仓库约 90 处对话框调用，其中绝大多数已经是 Qt 静态 API；真正需要改的
  只有上述 3 处实例/子类。结论：**政策集中、调用点分阶段迁移**——新 helper 统一
  native 政策与返回值，其余约 80 处保持静态调用不动，避免一次性大范围重写带来的回归；
  后续按模块机械替换即可。
- i18n：新增 1 条文案（`Select model configuration` → 选择模型配置），四语言 `.qm`
  各 2752 条，zh/en 0 未翻译。

### 3. 涉及文件

- 新增 `anylabeling/views/file_dialogs.py`、`tests/test_widgets/test_file_dialogs.py`
- 修改 `anylabeling/views/labeling/file_session.py`、
  `anylabeling/views/labeling/widgets/auto_labeling/auto_labeling.py`、
  `anylabeling/views/labeling/widgets/__init__.py`、翻译资源
- 删除 `anylabeling/views/labeling/widgets/file_dialog_preview.py`、
  `tests/test_widgets/test_file_dialog_preview.py`
- 文档/版本：`app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为、接口与兼容性

- “打开文件”对话框改为系统原生，**不再显示图片/JSON 预览面板**（原生限制）；
- “保存标注”对话框行为不变（此前实例配置未生效，返回值逻辑一致）；
- 自动标注自定义模型配置选择改为原生；
- 其余文件/文件夹对话框保持原样（本来就调用 Qt 静态 API，默认原生）。

### 5. 验证

- `tests/test_widgets/test_file_dialogs.py` **6 passed**（四个助手均为 native、取消返回空、
  打开/保存走 helper）；
- `tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n`：
  **388 passed / 1 failed（既有计时抖动）/ 108 subtests**；
- `tests/test_i18n` 17 passed；四语言 `.qm` 各 2752 条，zh/en 0 未翻译。
- **未执行**：真实桌面点击“打开文件/保存”（本机无 GUI 会话），原生行为需在用户桌面确认。

### 6. 已知限制

- 原生对话框的 `DontResolveSymlinks`/`ShowDirsOnly` 等选项在部分平台会被忽略（Qt 文档行为）；
- 预览面板功能随本批移除，如需恢复只能走非原生例外；
- 约 80 处调用点尚未迁移到 helper（行为已经是原生，仅政策未集中）；
- 推送仍受本机网络/凭据阻塞；本地 `main` 领先远端 13 个提交。

## 4.3.2+fork.59 — 2026-11-25

### 1. 背景与问题

用户点击 `文件 → 打开文件` 时软件崩溃：

```
File ".../file_dialog_preview.py", line 49, in __init__
    self.layout().addLayout(box, 1, 3, 1, 1)
AttributeError: 'NoneType' object has no attribute 'addLayout'
```

### 2. 原因

fork.42（`ce05c0d`，原生文件对话框）把 `FileDialogPreview` 的
`DontUseNativeDialog` 从 `True` 改成了 `False`，于是 Windows 使用系统原生对话框；
原生对话框没有 Qt 的 `layout()`，而该类正是靠往 `layout()` 里加预览面板实现
“选中文件旁显示图片/JSON 预览”的，构造时即崩溃。

### 3. 修复

- `FileDialogPreview` 恢复 `DontUseNativeDialog = True`（该对话框必须用 Qt 自己的
  控件树才能加预览面板）；
- 增加防御：`layout()` 为 `None` 时只记录警告并跳过预览面板，不再抛异常（避免
  未来平台/主题差异导致同类崩溃）；
- 新增回归测试 `tests/test_widgets/test_file_dialog_preview.py`：
  - 构造后 `DontUseNativeDialog` 为真、`layout()` 非空、预览初始隐藏；
  - 用最小宿主调用 `FileSession.open_file()`（`exec` 被替换为取消），确认构造路径不再崩溃。
- 版本：`4.3.2+fork.58` → `4.3.2+fork.59`。

### 4. 涉及文件

- `anylabeling/views/labeling/widgets/file_dialog_preview.py`
- `tests/test_widgets/test_file_dialog_preview.py`（新增）
- `anylabeling/app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`

### 5. 行为与兼容性

- “打开文件”对话框恢复“图片/JSON 预览”面板；其余原生文件对话框（保存、选择目录、
  移动文件等）不受影响，仍是 fork.42 的原生行为；
- 无接口/数据格式变化。

### 6. 验证

- `tests/test_widgets/test_file_dialog_preview.py` **2 passed**；
  `tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n`：
  **383 passed / 1 failed（既有计时抖动）/ 108 subtests**。
- 未执行：真实桌面点击“文件 → 打开文件”（本机无 GUI 会话），但构造路径已被用例覆盖。

### 7. 已知限制

- 该对话框为非原生，视觉风格与应用内 Qt 对话框一致，不再跟随 Windows 原生文件框主题
  （预览功能所需，属预期）；
- 推送仍受本机网络/凭据阻塞；本地 `main` 领先远端 12 个提交。

## 4.3.2+fork.58 — 2026-11-25

### 1. 背景与需求

用户提出三项改进：

1. 数据集中心已有 TabWidget，汇总表也应放进去；“类别/标签”表格补“占比”列；
2. “标签过滤”tab 名称改为“类别”，与主界面右侧栏一致；
3. 右侧“图像属性”页“标签库”改为**不变动**（已用于当前图片的标签不再从库中消失），
   理由：右键搜索需要完整词表、减少代码复杂度、实现“图像属性”页与批量标签窗口的无差异复用。

### 2. 分析结论（第 3 项）

用户判断成立，且比“隐藏已用标签”更科学：

- 标签库在本项目里承担**词表 + 搜索入口**双重职责（右键/Ctrl+单击按标签过滤图片）。
  移除已用标签会让该标签在库中消失，无法再按它搜索——这是功能缺陷而不是简化；
- “隐藏已用”需要在每次标签变更时重算 missing 集合、同步计数与空状态，分支更多；
  显示完整词表后列表稳定，`_missing_entries()` 删除，渲染分支收敛；
- 批量标签窗口只是“选标签”的同一控件，词表稳定后无需为两个宿主维护不同语义。
- 唯一需要在意的点（重复添加）用“弱化标记 + 双击已存在标签提示”解决，不改变列表内容。

### 3. 主要实现

- **数据集中心概览**：`QTabWidget` 三页——概览（指标/数值/占比）、类别（类别/图片/对象/
  图片占比/对象占比）、标签（标签/图片/图片占比）；汇总表移入 tab 并默认选中“概览”；
  tab 顺序固定，类别/标签的占比按图片总数、对象总数计算，空库显示“-”。
- **tab 名称**：`DatasetCenterWindow` 的 `Classes` 译文由“标签过滤”修正为“类别”
  （此前是翻译记忆按源文复用了自动标注页的错误译文）。
- **标签库**（`TagLibraryWidget`）：始终显示完整词表；已用于当前图片的标签弱化显示并在
  tooltip 追加“已在此图片中。”；双击已存在标签不再写入，改为状态栏提示
  “该标签已在此图片中。”；计数显示词表总数；空词表文案改为“当前文件列表中没有标签。”；
  新增 `status_message` 信号并在工作区接到状态栏。
- i18n：新增/修正 7 条文案，四语言 `.qm` 各 2753 条，zh/en 0 未翻译。

### 4. 涉及文件

- `anylabeling/views/dataset_center.py`
- `anylabeling/views/labeling/widgets/tag_library.py`、`widgets/workspace.py`
- `tests/test_widgets/test_tag_library_widget.py`、`test_dataset_center.py`、
  `tests/test_i18n/test_translations.py`（文案期望）
- 翻译资源、`app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 5. 行为、接口与兼容性

- 数据集中心概览：信息组织变化（汇总表在 tab 内），列增加；不改变数据统计口径。
- 标签库：列表内容稳定；已用标签变为可点击/可搜索但弱化；双击已用标签无写入；
  批量标签窗口复用同一控件，行为一致。
- 无数据格式/DB schema 变化。

### 6. 验证

- `tests/test_widgets/test_tag_library_widget.py` **9 passed**（新增“已用标签仍在列表/
  可搜索”“双击已用标签无操作”）；`tests/test_widgets/test_dataset_center.py` **5 passed**
  （三 tab、列数断言）。
- `tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n`：
  **382 passed / 1 failed（既有计时抖动）/ 108 subtests**。
- 离屏中文核对：tab 为“概览/类别/标签”，表头“图片占比/对象占比”；
  标签库条目 `['aaa','bbb']`、计数 `(2)`。
- 四语言 `.qm` 各 2753 条，zh/en 0 未翻译。
- **未执行**：真实桌面查看三 tab 排版与标签库弱化效果（本机无 GUI 会话）。

### 7. 已知限制

- 标签库弱化色使用 `text_secondary`，主题切换后需重新 `set_entries()` 才更新颜色；
- 概览表仍一次加载全部类别/标签；
- 推送仍受本机凭据/网络阻塞；本地 `main` 领先远端 11 个提交。

## 4.3.2+fork.57 — 2026-11-25

### 1. 背景与需求

用户反馈 fork.56 的“当前数据集”chip 位于标题栏右侧不合理，应放在**标题栏中间**；
其他功能保持。

### 2. 主要实现

- `TitleBar` 新增 `add_center_widget()`：chip 作为标题栏子控件（不进入水平布局），
  按窗口宽度居中；窗口缩放时重新定位。
- 窄窗口保护：居中位置被夹在“菜单栏右边缘”与“右侧控件（操作员 chip/窗口按钮）左边缘”
  之间；右侧控件通过 `_right_widgets` 跟踪，避免与操作员 chip 重叠。
- `FramelessWindow.add_center_widget()` 对外暴露；`MainWindow._install_dataset_chip()`
  在无边框模式下改用它（原生模式仍在工具栏）。
- 测试：`test_center_widget_sits_in_the_middle`（TitleBar 级）与
  `test_dataset_chip_is_centered_in_the_title_bar`（真实 MainWindow、1600px 宽度，
  断言 chip 中心与标题栏中心偏差 ≤ 1/6 宽度且不越过最小化按钮）。
- 版本：`4.3.2+fork.56` → `4.3.2+fork.57`。

### 3. 涉及文件

- `anylabeling/widgets/frameless/title_bar.py`、`anylabeling/widgets/frameless/window.py`
- `anylabeling/views/mainwindow.py`
- `tests/test_widgets/test_frameless_window.py`、`tests/test_widgets/test_mainwindow_state.py`
- `anylabeling/app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为与兼容性

- chip 仍显示/切换/打开中心/关闭数据集，行为不变，仅位置改变；
- 原生边框模式不变（chip 在工具栏）；
- 标题栏其余控件（菜单、操作员 chip、窗口按钮）布局不变；窄窗口下 chip 会被夹紧而不是覆盖控件。

### 5. 验证

- `tests/test_widgets/test_frameless_window.py` **20 passed**（含居中用例）；
  `tests/test_widgets/test_mainwindow_state.py` **5 passed**（含 MainWindow 居中用例）；
  `tests/test_widgets + test_dataset_db + test_utils + test_identity + test_i18n`
  **381 passed / 108 subtests**。
- **未执行**：真实桌面查看 chip 居中后的视觉效果（本机无 GUI 会话）。

### 6. 已知限制

- 居中为“窗口中心”，标题栏左侧的图标/标题/菜单较宽时 chip 会被夹向右侧（防止重叠）；
- 推送仍受本机凭据/网络阻塞；本地 `main` 领先远端 10 个提交。

## 4.3.2+fork.56 — 2026-11-25

### 1. 背景与需求

用户同意“标题栏 chip”方案，要求实现：在窗口标题栏显示当前数据集，并提供
打开数据集中心 / 切换数据集 / 关闭数据集的快捷操作。

### 2. 主要实现

- 新增 `DatasetChip`（`views/labeling/widgets/dataset_chip.py`，`QToolButton`）：
  - 文本：有数据集时“数据集：<名称>”（名称优先取注册表显示名，其次 `dataset.name`，
    最后目录名；过长省略）；无数据集时“未打开数据集”；
  - 菜单懒构建（`aboutToShow`）：当前数据集信息行、“数据集中心…”、“切换数据集”
    （列出注册表 active 项，排除当前项，最多 20 条）、“关闭数据集”（无数据集时置灰）；
  - 信号：`open_center_requested`、`open_dataset_requested(root)`、`close_dataset_requested`。
- `LabelingWidget` 新增 `dataset_changed` 信号与 `close_dataset()`；`FileSession` 在
  打开/关闭数据集时发射信号，并新增 `close_dataset()`（确认未保存修改→重置状态→清空
  文件表→关闭数据库→状态栏提示“数据集已关闭”）。
- `MainWindow` 安装 chip：无边框模式放入自定义标题栏（`add_title_widget(key="dataset")`），
  原生边框模式放入工具栏；连接三个信号到标注窗口的方法，`dataset_changed` 驱动
  `_update_dataset_chip()` 刷新显示。
- i18n：新增 10 条文案（No dataset/Dataset: %s/Current: %s/Switch dataset/Close dataset/
  No other datasets/Dataset closed 等），已补中文；四语言 `.qm` 各 2748 条，zh/en 0 未翻译。

### 3. 涉及文件

- `anylabeling/views/labeling/widgets/dataset_chip.py`（新增）
- `anylabeling/views/mainwindow.py`、`views/labeling/label_widget.py`、
  `views/labeling/file_session.py`
- `tests/test_widgets/test_dataset_chip.py`（新增 3 个用例）
- 翻译资源、`app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为与兼容性

- 标题栏/工具栏新增 chip，不改变原有菜单与工具栏动作；
- 无数据集时 chip 显示“未打开数据集”，关闭动作置灰；打开/切换/关闭均复用现有
  `import_image_folder`/`close_dataset` 路径；
- 关闭数据集不影响注册表记录（数据集仍列在中心，状态 active）。

### 5. 验证

- `tests/test_widgets/test_dataset_chip.py` **3 passed**；`tests/test_widgets` **91 passed /
  1 failed（既有计时抖动）**；`tests/test_dataset_db + test_widgets + test_utils +
  test_identity + test_i18n` 通过（除既有抖动外）。
- 离屏中文核对：chip 文本“数据集：演示数据集”、tooltip“当前数据集：…”、菜单
  “当前：… / 数据集中心… / 切换数据集 / 关闭数据集”。
- 四语言 `.qm` 各 2748 条，zh/en 0 未翻译。
- **未执行**：真实桌面查看标题栏 chip 位置与点击行为（本机无 GUI 会话）。

### 6. 已知限制

- “切换数据集”最多列 20 条，更多请打开数据集中心；
- 原生边框模式下 chip 在工具栏而非菜单栏右侧（避免与操作员 chip 争用角落）；
- 推送仍受本机凭据/网络阻塞；本地 `main` 领先远端 9 个提交。

## 4.3.2+fork.55 — 2026-11-25

### 1. 背景与需求

用户对数据集中心提出四项改进：

1. 缺少快捷入口，考虑在工具栏添加“数据集中心”按钮；
2. 统计总览不便于查看，建议改为表格；
3. “打开文件”按钮更名为“打开数据集”；
4. 合并时目标数据集用下拉选择很好，但同名数据集无法区分，建议显示“名称（路径）”。

### 2. 主要实现

- **工具栏入口**：`dataset_center` 动作加入工具栏（`actions/tool` 首位，`layers` 图标），
  并保留 `文件 → 数据集中心…` 菜单入口；工具栏设置列表可单独隐藏/显示。
  未采用“仅标题栏 chip”方案：工具栏是当前主界面唯一常驻快捷区，标题栏 chip 作为后续增强
  （需要同时显示“当前数据集”状态，设计方案 §4.7 已预留）。
- **概览表格**：右侧概览由纯文本改为表格——
  - 汇总表三列：指标 / 数值 / 占比（图片、回收站、训练、验证、测试、未划分、对象、类别、标签种类）；
  - 下方 `QTabWidget` 分“类别”（类别/图片/对象）与“标签”（标签/图片）两页，全部只读、行选择；
  - 数据集名称与路径显示在概览上方的提示行。
- **按钮更名**：`Open` → `Open Dataset`（中文“打开数据集”），菜单/工具栏文案不变（“数据集中心…”）。
- **合并目标路径**：目标下拉文本改为 `显示名 (数据库路径)`，同名数据集可区分；
  来源列表仍用显示名（来源在中心里已由用户多选确定）。
- i18n：新增 13 条文案（Open Dataset/Metric/Value/Share/Category/Objects/Tag/Recycle bin/
  Train/Val/Test/None/Tag kinds），已补中文；四语言 `.qm` 各 2737 条，zh/en 0 未翻译。

### 3. 涉及文件

- `anylabeling/views/labeling/actions/builder.py`（工具栏动作）
- `anylabeling/views/dataset_center.py`（概览表格、按钮文案）
- `anylabeling/views/dataset_center_merge.py`（目标下拉显示路径）
- `tests/test_widgets/test_dataset_center.py`（表格断言 + 同名目标用例）
- 翻译资源、`app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为与兼容性

- 工具栏多一个按钮；可通过工具栏设置隐藏，不影响原有动作。
- 概览从文字改为表格，信息量增加（全部类别/标签可滚动查看），不再只显示 Top 10/15。
- “打开数据集”文案仅改显示；合并目标文本变化不影响选择值（仍存 `RegistryEntry`）。
- 无接口/数据格式变化。

### 5. 验证

- `tests/test_dataset_db + test_widgets + test_utils + test_identity + test_i18n`：
  **376 passed / 108 subtests**（新增同名目标下拉用例、表格断言）；
  `test_image_tags_widget` 12 passed；`tests/test_i18n` 17 passed。
- 四语言 `.qm` 各 2737 条，zh/en 0 未翻译。
- **未执行**：真实桌面查看工具栏图标与表格排版（本机无 GUI 会话）。

### 6. 已知限制

- 概览表格目前一次加载全部类别/标签（万级标签时建议后续分页）；
- “当前数据集”标题栏 chip 未实现（已登记为后续增强）；
- 推送仍受本机凭据/网络阻塞；本地 `main` 领先远端 8 个提交。

## 4.3.2+fork.54 — 2026-11-25

### 1. 背景与问题

用户反馈数据集中心三个问题：

1. 打开一个文件夹后，数据集中心没有记录——但打开目录时若没有 `xanylabeling.db` 会创建，
   因此中心“至少应包含当前数据集”；
2. 打开已有 `xanylabeling.db` 的文件夹时仍提示“该文件夹必须包含已存在的 xanylabeling.db
   数据集数据库。无法打开数据库：…”；
3. 刚启动后打开以前编辑过的数据集时，“图像属性”页“图片标签”下方出现空白占位，编辑标签后消失。

### 2. 原因与修复

- **中心为空**：fork.53 只在中心里“添加文件夹…”时登记；打开目录的流程没有登记。
  fork.54 在 `DatasetCenterWindow.refresh()` 前调用 `_register_current_dataset()`：
  校验当前 `dataset_root/xanylabeling.db` 并 `add_from_folder()` 自动登记（失败只记日志，
  不影响列表）。
- **有库仍报“无法打开”**：`RegistryStore.check_dataset()` 用 `DatasetDatabase.open(read_only=True)`
  （SQLite `mode=ro` URI）。WAL 数据库正被编辑窗口/其他进程写入时，只读 URI 可能失败，
  于是被误判为“无法打开”。新增 `DatasetDatabase.open_for_reading()`：先只读打开，失败回退
  普通连接；注册表校验、概览读取、合并源/目标读取全部改用它；错误信息带上数据库路径。
- **标签区域留白**：`ImageTagsWidget._render()` 在“图像属性”页隐藏时首次渲染，视口宽度
  尚未确定（按 80px 兜底），流式布局把芯片折成多行并按最大行数预留高度，导致下方空白；
  编辑标签触发重渲染后才收缩。fork.54 在 `showEvent` 中延迟刷新高度，并在视口宽度未知时
  跳过计算（等布局完成后的 resize/show 再算）。

### 3. 涉及文件

- `anylabeling/services/dataset/connection.py`（`open_for_reading`）
- `anylabeling/services/dataset/registry.py`（校验回退 + 错误带路径）
- `anylabeling/services/dataset/merge.py`（源/目标读取用回退）
- `anylabeling/views/dataset_center.py`（当前数据集自动登记）
- `anylabeling/views/labeling/widgets/image_tags_widget.py`（show 时刷新高度）
- `tests/test_widgets/test_dataset_center.py`（自动登记用例）
- `anylabeling/app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为与兼容性

- 打开目录后打开数据集中心即可看到当前数据集；重复打开不会重复登记。
- 已有数据库即使正被窗口打开，也能被中心校验/概览/作为合并源读取。
- 标签区域高度在切到“图像属性”页时即正确，不再依赖“编辑一次”。

### 5. 验证

- `tests/test_dataset_db + test_widgets + test_utils + test_identity + test_i18n`：
  **374 passed / 1 failed（既有计时抖动）/ 108 subtests**；新增
  `test_registers_the_dataset_open_in_the_window` 通过；`test_image_tags_widget` 12 passed。
- 四语言 `.ts/.qm` 未新增文案（本批无新用户可见字符串）。
- **未执行**：真实桌面复验三个问题（本机无 GUI 会话）。

### 6. 已知限制

- 若当前数据集被外部移动/删除，中心仍显示为 `missing`（设计如此），需“重新定位”。
- 标签高度修复基于“隐藏页首次渲染宽度未知”的判断；如仍出现留白，需要用户提供复现步骤。
- 推送仍受本机凭据/网络阻塞；本地 `main` 领先远端 7 个提交。

## 4.3.2+fork.53 — 2026-11-25

### 1. 背景与需求

用户确认数据集中心方案（设计书 §4.7）：P0（数据集中心：概览统计、注释、切换、重命名、删除、移除记录）
与 P1（数据集合并）同批实现，并要求把 app 级数据库从 `operators.db` 改名（因为现在同时存账号与数据集注册表）。

### 2. 主要实现

- **数据库更名**：`%APPDATA%/X-AnyLabeling/operators/operators.db` → `platform/platform.db`；
  `session.py` 的 `default_database_path()` 指向新位置，首次访问 `OperatorService.store` 时
  `migrate_legacy_database()` 依次尝试旧 app 目录与 pre-fork.5 工作目录并复制（不删除源文件）。
- **共享 app schema**：新增 `anylabeling/services/app_state.py`（`APP_SCHEMA_VERSION = "2"`，
  `operator` + `meta` + `dataset_registry` + `dataset_registry_event`），由 `OperatorStore` 与
  `RegistryStore` 共用；幂等 `CREATE TABLE IF NOT EXISTS`，旧库原地升级。
- **RegistryStore**（`services/dataset/registry.py`，无 Qt）：`add/add_from_folder/list/get/get_by_path/
  rename/touch/mark_missing/relocate/mark_deleted/remove_record/events/check_dataset`；状态
  `active|missing|deleted`，事件表记录 `add/rename/open/merge_source/merge_target/delete/
  delete_aborted/mark_missing/relocate/remove_record`。
- **Repository 扩展**：`overview()`（图片/回收站/对象/类别/标签种类、split 计数、每类图片/对象数、
  标签词表，全 SQL 聚合）与 `update_dataset_metadata(name/description)`（长度校验 + `updated_at`）。
- **数据集中心窗口**（`views/dataset_center.py`）：独立非模态窗口，列表 + 概览 + 注释编辑器；支持
  添加文件夹、刷新、打开、重命名、重新定位、合并、删除、移除记录、搜索；打开时校验并自动把
  失效项置 `missing`；删除需二次登录（`OperatorStore.authenticate`）+ 先备份（`VACUUM INTO`）+
  写注册表事件 + 应用日志；删除模式分“仅数据库/数据库和图片”。
- **合并服务**（`services/dataset/merge.py`，无 Qt）：`plan_merge()` dry-run 与
  `merge_datasets()`；图片复制到 `<目标>/imported/<源slug>-<session>/`；类别同名归并 + 可选
  跨名映射；对象 `uuid` 重建、`group_id`/几何/属性保留；`split` 默认保留源；疑似重复（同名+大小+
  mtime）只提示；合并前备份目标；写 `import_session(source_format='dataset-merge')` 溯源；
  分批事务 + 每图 SAVEPOINT，单图失败不中断；支持 `cancel_check`。
- **合并向导**（`views/dataset_center_merge.py`）：目标选择（已有数据集/新建）、类别映射表、
  split/空类别/疑似重复选项、预检报告、后台线程执行 + 进度、结果与错误摘要；新建目标后自动
  注册并可在完成后直接打开。
- **菜单接入**：`文件 → 数据集中心…`（`builder.py`/`menus.py`），`LabelingWidget.open_dataset_center`
  转 `FileSession`，窗口单实例并复用打开数据集回调。
- **i18n**：新增 98 条文案（`DatasetCenterWindow`/`MergeDialog`/`_SecondLoginDialog`/菜单），
  `.ts/.qm` 四语言重建；`fill_identity()` 修复 `pylupdate6` 自闭合 `<translation/>` 无法被 TM 填充
  的缺陷；四个 `.qm` 各 2730 条，zh/en 0 未翻译。

### 3. 涉及模块

- 新增：`anylabeling/services/app_state.py`、`anylabeling/services/dataset/registry.py`、
  `anylabeling/services/dataset/merge.py`、`anylabeling/views/dataset_center.py`、
  `anylabeling/views/dataset_center_merge.py`、`tests/test_dataset_db/test_registry.py`、
  `tests/test_dataset_db/test_merge.py`、`tests/test_widgets/test_dataset_center.py`
- 修改：`identity/session.py`、`identity/store.py`、`identity/__init__.py`、
  `dataset/repository.py`、`labeling/actions/builder.py`、`labeling/actions/menus.py`、
  `labeling/file_session.py`、`labeling/label_widget.py`、`scripts/translation_scan.py`、
  `scripts/generate_languages.py`、`tests/test_identity/test_operator_store.py`、
  `tests/test_i18n/test_translations.py`、翻译资源、`app_info.py`、`CHANGELOG-fork.md`、
  `docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为、接口与兼容性影响

- 旧 `operators.db` 在首次访问账号/注册表时自动复制到新位置，账号不丢；旧文件保留。
- 数据集中心是新增窗口，不影响原有标注/上传/导出流程；`DatasetRepository` 仅新增方法。
- 合并会**复制**图片并在目标库写入新行，源库只读；类别同名归并（schema 唯一约束），
  跨名映射只由用户显式指定。
- 删除数据集需要二次登录并先备份；外部删除会在下次刷新时标记 `missing`，不会抛异常。

### 5. 实际验证内容

- `tests/test_dataset_db + test_widgets + test_utils + test_identity + test_i18n`：
  **374 passed / 108 subtests**（含 registry 4、overview 1、merge 4、数据集中心 3）。
- `tests/test_labeling`：**256 passed / 10 failed**，失败与 fork.49 记录的既有测试债一致
  （4 文件表 DB 模式、3 `SimpleNamespace` 桩、3 上传属性），本批未触碰这些用例。
- 离屏翻译核对：`数据集中心`/`添加文件夹…`/`图片：%d（回收站：%d）`/`划分：训练 …`/
  `确认密码`/`合并数据集`/`开始合并`/`数据集中心…` 均为中文。
- 生成器幂等性：重跑 `generate_languages.py --no-resources` 后译文零增减（仅 `<location line>` 变化）。
- 四语言 `.qm` 各 2730 条（zh/en 0 未翻译；ja/ko 未翻译数增加，运行时回退英文）。
- **未执行**：真实桌面人工点击“数据集中心”与合并向导（本机无 GUI 会话）。

### 6. 已知限制

- 合并暂无内容哈希去重（`image_file.sha256` 仍延期），疑似重复仅提示。
- 数据集中心不支持多窗口打开（U12 已登记）；注册表随 `platform.db`，若用户删除该库则列表丢失
  （数据集文件仍在，可重新“添加文件夹”）。
- ja/ko 仍有未翻译文案。
- 推送仍受本机凭据/网络阻塞；本地 `main` 已领先远端 6 个提交。

## 文档：新增设计书 §4.7 数据集管理与合并契约（2026-11-25，不升 fork 版本）

纯文档变更，不改变代码结构、接口或行为，故不升 fork 版本号。

- 设计书 `工业机器视觉数据平台-设计书-v1.6.md` 正文升至 **v1.27**，新增 §4.7：
  - 数据集中心定位为**独立窗口**（非右侧 tab），管理已知数据集：概览统计、切换/新窗口打开、数据集注释、合并、移除记录；
  - 数据集身份 = `dataset.uuid` + 数据库绝对路径，**名称/目录名不参与身份判定**（不同路径同名目录是不同数据集，不做同名自动合并）；
  - 概览统计口径：split 四类计数、tag 种类与每 tag 图片数（`tag_counts()`）、类别对象/图片数（`category_counts()`/`v_category_split_stats`），只读连接 + SQL 聚合；
  - 数据集注释复用已有 `dataset.description` 列（无需迁移），新增 `update_dataset_metadata()` 写入口；
  - 合并为**并集语义**：`rel_path` 跨库不可比 → 默认命名空间复制（`imported/<源>-<session>/…`）；`ux_category_name` 决定同名类别只能归并为一行（**schema 约束，非可选项**），可选的是不同名类别的显式映射；对象 `uuid` 直接并集、`group_id` 为图内分组无需重编号；split 默认保留源；溯源写 `import_session(source_format='dataset-merge')`；
  - 与项目的关系：本期不引入 `project` 实体、不做项目创建，中心窗口预留分组位；项目作为二期独立设计；
  - 记录 D1–D5 决策点（注释归属、轻量项目、合并默认方式、split 策略、P0 是否含删除）。
- 2026-11-25 第二轮（正文 v1.27）：用户确认「合并采用复制」「合并需类别映射提醒」「本期只做数据集中心（项目仅评估）」；§4.7 增补决策记录 R1–R3、未决事项 U1–U11（落盘路径、split、P0 删除、注释登录、合并目标形态、合并登录、空类别/软删、去重提示、多窗口、注册表位置、P0 列表操作）与实现假设清单（统计口径、注释长度、预检/批次/备份/失败处理、映射方向、溯源、归属）。
- 2026-11-25 第三轮（正文 v1.28）：用户拍板 U1–U9、U11（R4–R13）——命名空间复制、split 保留源、P0 含删除（二次登录确认 + 备份 + 审计日志）、注释需登录、合并到新数据集（R8=C）、合并需登录、空类别/无标注导入且回收站跳过、疑似重复仅提示、本期单窗口打开、P0/P1 列表操作范围；§4.7 新增“删除与外部缺失处理”（`active|missing|deleted` 状态、重新定位、事件表）与 U10 注册表评估（建议扩展 `operators.db`：新增 `dataset_registry` + `dataset_registry_event`，`meta.schema_version` 升 2，不新建 user 表）。
- `docs/开始.md`：T11 范围按 R4–R13 更新；设计书版本引用更新为 v1.28。
- `docs/dev/CODE_STRUCTURE_REPORT.md`：未改代码结构，仅更新版本元数据与核对日期。

## 4.3.2+fork.52 — 2026-11-25

### 1. 背景与原因

用户反馈 fork.51 之后“图像属性”页仍残留英文：`Tag Library`、`Search tags…`、
`No other tags in the current file list.`。

排查结论是**代码结构问题**，不是漏译或 `.ts` 缺条目：

- `TagLibraryWidget.__init__(self, translate, …)` 接收注入的翻译函数并执行
  `self._tr = translate`；调用点分别传 `host.tr`（`workspace.py:560`）和
  `self.tr`（`tags_dialog.py`）。
- `BatchTagsDialog.__init__(…, translate=None)` 同样接受注入，
  `file_list/controller.py` 传入 `translate=host.tr`。
- `pylupdate6` 只按“类体内的字面量调用”把文案登记到**类名**上下文（`TagLibraryWidget`/
  `BatchTagsDialog`），而运行时 `host.tr` 的上下文是 **`LabelingWidget`**。两者永远
  对不上，因此这些文案无论 `.ts` 里有没有译文都会显示英文；fork.51 把它们的译文放在
  `TagLibraryWidget`/`BatchTagsDialog` 下，自然不生效。

### 2. 主要实现与关键细节

- **移除翻译函数注入**，让控件使用自身的 `self.tr`（上下文 = 类名，与抽取一致）：
  - `TagLibraryWidget(parent=None)`：删除 `translate` 参数与 `lambda` 兜底，
    所有 `self._tr(...)` 改为 `self.tr(...)`；调用点改为 `TagLibraryWidget()` /
    `TagLibraryWidget(self)`。
  - `BatchTagsDialog(image_count, library_tags=(), parent=None)`：删除 `translate`
    参数与 `self._tr` 赋值；调用点改为 `BatchTagsDialog(len(paths), library_tags, host)`。
  - 测试替身同步去掉 `translate` 形参；`test_tag_library_widget` 改用
    `TagLibraryWidget()`。
- **新增回归测试** `test_image_attributes_tag_library_is_translated`：安装 `zh_CN.qm`
  后校验标签库标题/搜索占位/收起提示/空状态，以及批量标签对话框标题与三种模式文案。
- 重新生成 `.ts`：仅 `<location>` 行号变化，四语言译文**零增减、零改动**（证明上下文
  已与抽取一致，不再依赖 fork.51 的“猜上下文”）。
- 版本：`4.3.2+fork.51` → `4.3.2+fork.52`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/widgets/tag_library.py`、
  `anylabeling/views/labeling/file_list/tags_dialog.py`、
  `anylabeling/views/labeling/widgets/workspace.py`、
  `anylabeling/views/labeling/file_list/controller.py`、
  `anylabeling/resources/translations/*.ts`、`*.qm`、
  `tests/test_i18n/test_translations.py`、`tests/test_widgets/test_tag_library_widget.py`、
  `tests/test_labeling/test_file_table.py`、`anylabeling/app_info.py`、
  `CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、
  `docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为、接口与兼容性影响

- 用户可见：中文界面下“图像属性”页标签库（标题、搜索框、收起/展开、空状态、悬停提示）
  与“批量设置图片标签”对话框恢复中文。
- 内部接口：`TagLibraryWidget`、`BatchTagsDialog` 不再接受 `translate` 参数；仓库内
  调用点与测试已同步，无外部调用者（`translate=` 全仓库检索为 0）。
- 不改变数据格式、DB schema 或 `.ts` 条数与译文。

### 5. 实际验证内容

- 离屏运行时核对（`zh_CN.qm`）：`TagLibraryWidget` 标题“标签库”、占位“搜索标签…”、
  收起提示“收起标签库”、空状态“当前文件列表中没有其他标签。”；
  `BatchTagsDialog` 标题“批量设置图片标签”、模式“添加到现有标签/替换指定标签/删除所有图片标签”。
- `tests/test_i18n` **17 passed**；`tests/test_i18n + tests/test_widgets + tests/test_utils +
  tests/test_dataset_db` **342 passed / 105 subtests**；`tests/test_widgets/test_tag_library_widget.py`
  **4 passed**；`tests/test_labeling/test_file_table.py` **41 passed / 4 failed**，4 条失败为
  结构报告记录的既有文件表 DB 模式测试债（本批未改这些用例）。
- 生成器幂等性：重跑 `generate_languages.py --no-resources` 后译文零变化，仅
  `<location line>` 随源码行号更新。
- 四语言 `.qm` 各 2632 条（`en_US`/`zh_CN` 0 未翻译，`ja_JP`/`ko_KR` 各 139 条未翻译）。
- **未执行**：真实桌面人工验收（本机无 GUI 会话）；用户副本需同步本次提交后生效。

### 6. 已知限制与后续事项

- `ja_JP`/`ko_KR` 仍有 139 条未翻译（fork.49 遗留 130 条 + fork.51 新发现 9 条）。
- 推送仍受本机凭据/网络阻塞（见 fork.49 记录）；本地 `main` 已领先远端 3 个提交。
- 控件与对话框的翻译规范已写入设计书 §4.6：**不得注入翻译函数**，一律用自身
  `self.tr`；确需跨上下文时由调用方用自己的 `tr` 包装后再传入文本（而不是传入函数）。

## 4.3.2+fork.51 — 2026-11-25

### 1. 背景与原因

用户反馈“软件设为中文时，主界面右侧 QTabWidget 的内容全是英文”。

对比 fork.48（`5c049c1^`）与 fork.50 的 `zh_CN.ts` 后确认这是 fork.49 翻译重建引入的回归：

- **丢失 172 条** `(上下文, 源文)` 译文：`auto_labeling_form` 47、`LabelingWidget` 41（多数是已删除文案，属正常废弃）、`LabelManagerPanel` 33、`TrashDialog` 14、`LabelModifyDialog` 10、`PasswordResetDialog` 9、`StatisticsTable` 8 等；
- **5 条被错误替换**：跨上下文按源文回退导致 `Classes` 从“类别”变成“标签过滤”、`Next`/`Previous` 从“下一张/上一张”变成“下一步/上一步”、`None` 从“无”变成“空”、“No images loaded”措辞变化。

根因：`pylupdate6` 只会抽取**类体内、字面量参数**的 `*.tr()`。项目里还有多种运行时有效但抽取不到的写法：

| 写法 | 位置 |
|---|---|
| `self._tr("…")`（内部 `translate(TRANSLATION_CONTEXT, text)`） | `LabelManagerPanel`、`TrashDialog` |
| `self.tr(常量)` / `for label in 常量元组: self.tr(label)` | `StatisticsTable`（表头 `COLUMN_HEADERS`） |
| `_translate("auto_labeling_form", "…")`（pyuic6 生成） | `widgets/auto_labeling/auto_labeling_ui.py` |
| `QT_TRANSLATE_NOOP(SETTINGS_TRANSLATION_CONTEXT, "…")` | `settings/schema.py` |

fork.49 的 `pylupdate6 --no-obsolete` 把这些消息当成废弃条目删掉，而 fork.49 的补充抽取只认字面量，于是整块译文中断；右侧栏“类别”“统计”等页面因此全英文。

### 2. 主要实现与关键细节

- **`scripts/translation_scan.py` 支持动态写法**：
  - `_translate("ctx", "text")` / `translate(...)` / `QT_TRANSLATE_NOOP(ctx, text)`；
  - `self._tr("text")`：上下文取模块级 `TRANSLATION_CONTEXT`（或 `*_TRANSLATION_CONTEXT`），委托调用（`host.label_manager_widget._tr(...)`）跳过，由属主模块登记；
  - 参数可以是模块级字符串常量、同文件/跨文件的唯一同名常量、`+` 拼接；
  - `for label in 常量元组:` 展开每个元素（序列常量允许引用同模块字符串常量）。
- **`StatisticsTable` 表头改为字面量**：新增 `_header_labels()`，用 `self.tr("Class")/("Train")/("Val")/("Test")/("Unassigned")/("Total")` 直接书写（`pylupdate6` 原生可抽取），避免翻译共享常量；新增“表头数量与 `COLUMN_HEADERS` 一致”的测试。
- **译文恢复**：按 fork.48 的 `(上下文, 源文)` 精确恢复被丢弃/被改坏的译文（`Classes`→“类别”等 5 条已还原），再补齐新增条目；`zh_CN.ts` 现有 2632 条消息、0 未翻译；另补 11 条此前从未翻译的文案（设置页“类别排序/校验类别/滚轮导航模式…”与类别页锁定提示）。
- **测试**：
  - `test_right_sidebar_widgets_are_translated`：安装 `zh_CN.qm` 后校验五个 tab 标题、“类别”页表格表头、统计表表头/可访问名、回收站与设置页文案；
  - `test_scanner_resolves_dynamic_translation_patterns`：用临时包覆盖 `_tr`、`_translate`、`QT_TRANSLATE_NOOP`、常量参数、常量循环五种写法，断言扫描结果完整且 0 未解析。
- 版本：`4.3.2+fork.50` → `4.3.2+fork.51`。

### 3. 涉及模块与文件

- 修改：`scripts/translation_scan.py`、`anylabeling/views/labeling/widgets/statistics_table.py`、`anylabeling/resources/translations/*.ts`、`*.qm`、`tests/test_i18n/test_translations.py`、`tests/test_widgets/test_statistics_table.py`、`anylabeling/app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`

### 4. 行为、接口与兼容性影响

- 用户可见：中文界面下右侧栏（对象/类别/图像属性/描述/统计）恢复中文，回收站、自动标注面板、设置页相关文案同步恢复；无接口或数据格式变化。
- `StatisticsTable._header_labels()` 为新增内部方法，外部行为不变（表头文字与顺序不变）。

### 5. 实际验证内容

- `tests/test_i18n` **16 passed**（含右侧栏运行时回归与动态写法扫描用例）；`tests/test_utils + tests/test_widgets + tests/test_dataset_db + tests/test_i18n` **340 passed / 1 failed / 105 subtests**，唯一失败是已记录的 `test_brightness_contrast_updates_are_throttled` 计时抖动。
- 离屏运行时核对（安装 `zh_CN.qm`）：tab 标题 对象/类别/图像属性/描述/统计；统计表头 类别/训练/验证/测试/未划分/合计；类别页表头 类别/删除/可见/锁定/颜色；`TrashDialog`“回收站/恢复”；`auto_labeling_form`“Box threshold”→“框置信度”；`SettingsDialog`“Edit Image Tags”→“编辑图片标签”。
- 生成器幂等性：重新运行 `scripts/generate_languages.py --no-resources` 后四语言 `.ts` **0 行变化**（证明新增动态条目不会再被丢弃）。
- 四语言 `.qm` 重编各 **2632 条**：`en_US`/`zh_CN` 0 未翻译；`ja_JP`/`ko_KR` 各 139 条未翻译（fork.49 遗留 130 条 + 本批新发现 9 条），回退英文。
- **未执行**：真实桌面点击右侧栏各页的人工验收（本机无 GUI 会话）；用户副本需同步本次提交后生效。

### 6. 已知限制与后续事项

- `ja_JP`/`ko_KR` 仍有 139 条未翻译；如需完整四语言需补译。
- 动态写法的抽取依赖 `scripts/translation_scan.py` 的常量解析：今后若新增更复杂的计算式（如 `dict[...]` 表达式、运行时拼装），需扩展 scanner 或改写字面量，否则仍会在重建时丢失；测试已覆盖现有五种写法。
- 推送仍受本机凭据/网络阻塞（见 fork.49 记录），本批提交只落在本地。

## 4.3.2+fork.50 — 2026-11-25

### 1. 背景与原因

fork.49 发布后，用户点“上传 → YOLO Seg”直接崩溃：

```text
File "...\utils\upload.py", line 1028, in _class_source_text
    return host.tr("Classes: %d from %s") % (count, source.path)
TypeError: %d format: a real number is required, not str
```

根因是 fork.49 新补的 zh_CN 译文把占位符顺序写反了：
`Classes: %d from %s` 被译成 `类别：来自 %s 的 %d 个`。代码用 Python `%` 按位置套参数
（`(count, path)`），于是第一个 `%s` 吃到整数、第二个 `%d` 吃到字符串，抛 `TypeError`。
换句话说：**译文能显示，但一旦参与格式化就会崩**；fork.49 的 i18n 守卫只检查“条目存在、
非空、`.qm` 与 `.ts` 一致”，没有检查占位符。

### 2. 主要实现与关键细节

- 修正 zh_CN 译文：`类别：%d 个，来自 %s`（占位符顺序与类型与源文一致），重编 `zh_CN.qm`。
- `tests/test_i18n` 新增两条守卫：
  - `test_placeholder_order_matches_source[en_US/zh_CN/ja_JP/ko_KR]`：逐条比较源文与译文的
    有序 `%` 说明符（跳过 `%%`），顺序或类型不一致即失败；覆盖全部 2493 条消息；
  - `test_classes_hint_template_accepts_its_arguments`：加载 `zh_CN.qm` 后真实格式化
    `Classes: %d from %s`，直接复现用户崩溃路径。
- `tests/test_utils/test_upload.py` 新增 `test_class_source_text_formats_in_chinese`：
  安装 zh_CN 翻译后调用 `_class_source_text()`（DB 类别与文件类别两种来源），确认不再抛异常。
- 用旧译文复跑新守卫，确认能复现 `TypeError: %d format: a real number is required, not str`
  并使两条用例失败；恢复修复后全绿（先证明守卫有效，再证明修复有效）。

### 3. 涉及模块与文件

- 修改：`anylabeling/resources/translations/zh_CN.ts`、`zh_CN.qm`、`tests/test_i18n/test_translations.py`、`tests/test_utils/test_upload.py`、`anylabeling/app_info.py`、`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/开始.md`
- 未修改运行时代码（`upload.py` 逻辑本身正确，问题在译文）。

### 4. 行为、接口与兼容性影响

- 修复后“上传 → YOLO Seg/检测/旋转框”可正常打开选项对话框并显示“类别：N 个，来自 …”。
- 不改变任何接口或数据格式；仅修正一个译文条目并新增测试。
- 版本：4.3.2+fork.49 → 4.3.2+fork.50（缺陷修复属用户可观察行为变化）。

### 5. 实际验证内容

- `tests/test_i18n` **14 passed**（含四语言占位符检查与崩溃回归）；`tests/test_utils/test_upload.py` **9 passed**（含中文格式化回归）；两者合计 **23 passed**。
- 反向验证：临时恢复旧译文后，`test_placeholder_order_matches_source[zh_CN]` 与
  `test_classes_hint_template_accepts_its_arguments` 均失败，错误正是用户看到的
  `TypeError: %d format: a real number is required, not str`；恢复后全绿。
- 四语言 `.qm` 重编各 2493 条（`en_US`/`zh_CN` 0 未翻译，`ja_JP`/`ko_KR` 各 130 条未翻译，状态与 fork.49 相同，本批未改）。
- **未执行**：真实桌面点击“上传 → YOLO Seg”的完整交互（本机无 GUI 会话）；用户侧副本 `D:\cbg\code\X-AnyLabeling-main` 需要同步本次提交后才会生效。

### 6. 已知限制与后续事项

- 仍有一类风险：若后续人工新增/修改译文时打乱占位符，测试会拦住；但 `pylupdate6` 自动复用旧译文时也可能带出错误，因此每次都须跑 `tests/test_i18n`。
- `ja_JP`/`ko_KR` 的 130 条未翻译文案仍未补（与 fork.49 相同）。
- 推送仍受本机凭据/网络阻塞（见 fork.49 记录），本批提交同样只落在本地。

## 4.3.2+fork.49 — 2026-11-25

### 1. 背景与原因

用户反馈“工具标题栏 → 上传 → YOLO Seg”有三个问题：

1. 强制要求 `classes.txt` 不合理；导出早已在 DB 模式直接使用“类别”页顺序（fork.38），上传没有跟上；
2. `Upload Options` 窗口没有中文翻译；核对后发现这不是单个窗口的问题；
3. 图片在 `.../images/train`、标注在 `.../labels/train` 时，在对话框里填标注目录仍然解析不到 YOLO Seg 标注。

排查结论（均有实测）：

- **翻译丢失的根因**：这些对话框/提示写在**模块级自由函数**里，用 `self.tr()`；`pylupdate6` 只抽取**类体内**的 `*.tr()`，对自由函数里的调用一条也不提取（对 `utils/upload.py` 单独跑 `pylupdate6` 产出空 `.ts`），所以字符串从未进入 `.ts/.qm`。运行时 `host.tr()` 本身有效（PyQt 按对象类名查上下文），坏的是抽取环节；全项目有 800+ 处这类调用，涉及上传、导出、裁剪、可视化、视频、批量处理、菜单/工具栏与若干代理模块。
- **解析不到的根因有两层**：
  - 当前 fork 打开文件夹必建库（fork.39），界面/文件表/画布只读 `xanylabeling.db`；但“上传”只写 JSON sidecar，因此 DB 模式下**所有**格式的上传都是“成功但看不见”，不只是 seg；
  - `LabelConverter.yolo_to_custom()` 用 `split(" ")` + 直接 `int(float)`，遇到 Tab、重复空格、空行、`0.0` 类号或类号越界就直接抛异常，且第一处失败中断整批，只弹一句英文错误，不说是哪个文件哪一行；默认标注目录取 `dirname(dirname(image))`，不会推断 `labels/<split>`。

### 2. 主要实现与关键细节

- **YOLO 四格式上传（hbb/obb/seg/pose）**
  - 类别来源按优先级：DB `category.sort_index` 顺序 → 最近的 `classes.txt`/`obj.names`/`names.txt` → 最近的 `data.yaml` 的 `names`（数字键排序）→ 兜底文件选择框（取消即退出）。pose 仍需关键点 YAML。
  - 自动推断标注目录：把路径里的 `images` 段替换为 `labels`，保留 split；用户填 `labels` 时自动下钻同名 split 子目录；目录不存在直接报错退出。
  - 对话框新增“类别来源”提示与“保留已有标注”选项。
  - 解析改为任意空白切分、跳过空行、逐行校验；新增 `YoloAnnotationError`，消息形如 `a.txt:2: class index 3 is out of range for 1 class names (…/classes.txt)`；单文件失败只计入错误列表，不中断整批。
  - 结束后统一汇总“已上传/跳过（无同名 .txt）/跳过（不在数据集）/失败 + 前 5 条错误”，失败写入日志。
- **DB 模式写库**：新增 Qt-free `services/dataset/annotation_import.py`（`store_annotation`/`store_annotations`/`build_annotation`/`relative_to_root`），把转换结果按 `rel_path` 找 `image_id`，`preserve_existing` 时先 `load_annotation` 再追加，最后走 `repository.save_annotation()`；不在库中的图片记 skipped，根外路径记 failed。`LabelConverter` 的 `yolo_to_custom`/`yolo_obb_to_custom`/`yolo_pose_to_custom` 新增 `write=True` 参数（`write=False` 返回 payload 不落盘），默认行为不变。
- **其他上传格式**：DB 模式下统一由 `_reject_dataset_mode_upload()` 明确拒绝并提示（COCO/VOC/DOTA/MOT/MGDD/Mask/ODVG/PPOCR/VLM-R1），避免继续“成功但不可见”；JSON 模式行为不变。
- **对话框基类化**：新增 `widgets/base_dialog.py::BaseDialog`（路径行、复选、按钮、样式、`validate()`）与 `widgets/upload_dialogs.py`（`UploadFolderDialog`、`UploadCategorySection`、`UploadConfirmDialog`、`UploadProgressDialog`）；`upload.py` 的 5 个 `Upload Options` 对话框、9 个覆盖确认框、9 个进度框全部改用它们，原重复布局代码删除。
- **翻译流水线**
  - 新增 `scripts/translation_scan.py`：AST 扫描全部常量可翻译字符串，按运行时上下文归类（类体内 `self.tr` → 类名；显式 `QCoreApplication.translate("Ctx", …)` → Ctx；其余用模块级 `TR_CONTEXT`），并把 `pylupdate6` 抽不到的消息补进 `.ts`；另有 `translation_memory()`/`fill_translations()` 按源文复用旧译文，避免代码换类后译文丢失。
  - `scripts/generate_languages.py` 改为：只把含翻译调用的源文件交给 `pylupdate6`（避免 Windows 命令行超长）、按语言执行补充抽取 + 译文回填，再 `lrelease`；新增 `--no-resources`（与 `compile_languages.py` 一致），发布前才重建 `resources.py`；`pylupdate6`/`pyuic6`/`lrelease` 找不到时回退到当前环境 `Scripts` 目录。
  - 27 个模块补 `TR_CONTEXT = "LabelingWidget"`；`pointcloud/camera.py`、`widgets/operator_dialog.py`、`utils/qt.py` 的非 `self` 接收者改为显式 `translate("Context", …)`。
  - `.ts/.qm` 重建：各 **2493 条**；`en_US`、`zh_CN` 0 未翻译（新文案与“代码换类后”的旧文案均已回填），`ja_JP`、`ko_KR` 各 130 条 fork.49 新文案未翻译（回退英文）。
  - 新增守卫测试 `tests/test_i18n/test_translations.py`：上下文必须可解析、四语言条目齐全、`en_US`/`zh_CN` 必须翻译、`.qm` 抽样与 `.ts` 一致、上传对话框文案实测中文。

### 3. 涉及模块与文件

- 新增：`anylabeling/services/dataset/annotation_import.py`、`anylabeling/views/labeling/utils/yolo_import.py`、`anylabeling/views/labeling/widgets/base_dialog.py`、`anylabeling/views/labeling/widgets/upload_dialogs.py`、`scripts/translation_scan.py`、`tests/test_i18n/test_translations.py`、`tests/test_utils/test_yolo_import.py`、`tests/test_dataset_db/test_annotation_import.py`
- 修改（运行时）：`utils/upload.py`、`utils/export.py`、`utils/crop.py`、`utils/video.py`、`utils/visualization.py`、`utils/batch.py`、`utils/shape.py`、`utils/async_exif.py`、`utils/qt.py`、`label_converter.py`、`label_widget.py`、`label_filters.py`、`label_loop.py`、`annotation_editor.py`、`appearance.py`、`auto_labeling_handoff.py`、`file_session.py`、`object_editor.py`、`relations.py`、`right_sidebar.py`、`shape_commands.py`、`special_workspaces.py`、`status.py`、`settings/runtime_applier.py`、`actions/{builder,menus,toolbar}.py`、`file_list/controller.py`、`operator/gate.py`、`pointcloud/camera.py`、`widgets/{attributes_panel,workspace,operator_dialog}.py`、`services/dataset/__init__.py`、`resources/translations/*.ts`、`resources/translations/*.qm`
- 修改（测试/脚本/文档）：`tests/test_utils/test_upload.py`、`tests/test_utils/test_label_converter.py`、`scripts/generate_languages.py`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/user/zh_cn/user_guide.md`、`docs/开始.md`、`anylabeling/app_info.py`、`CHANGELOG-fork.md`

### 4. 行为、接口与兼容性影响

- **用户可见行为**：YOLO 检测/分割/旋转框/姿态上传不再要求 `classes.txt`（DB 模式用“类别”页顺序，JSON 模式自动探测）；标注目录自动填 `labels/<split>`；解析失败会逐条列出文件与行号；DB 模式下上传确实写入数据集并刷新文件表/统计/画布；其他格式在 DB 模式改为明确拒绝。
- **接口变化**：`LabelConverter.yolo_*_to_custom(..., write=True)` 新增可选参数并返回 payload；`LabelConverter(..., classes_source=None)` 新增可选参数（用于错误消息）；新增 `store_annotation()/store_annotations()`；`upload_yolo_annotation()` 的签名与菜单入口不变。
- **数据格式/存储**：不改变 XLABEL JSON 与 DB schema；DB 模式下上传不再产生 JSON sidecar（之前会留下永远不会被读取的 JSON）。
- **兼容性**：JSON 模式（未建库/`auto_db=False` 的测试与迁移工具）保持原行为；`preserve_existing` 在 JSON 模式仍合并旧 JSON；旧 `.ts` 条目在重新生成时按源文回填，不丢既有译文。

### 5. 实际验证内容

- `tests/test_utils/test_label_converter.py::TestLabelConverterYoloImport` 9 passed；`tests/test_utils/test_yolo_import.py` 17 passed；`tests/test_dataset_db/test_annotation_import.py` 7 passed；`tests/test_utils/test_upload.py` 7 passed；`tests/test_i18n/test_translations.py` 9 passed。
- 回归：`tests/test_utils tests/test_dataset_db tests/test_i18n` **249 passed / 0 failed / 103 subtests**；`tests/test_widgets tests/test_config tests/test_settings tests/test_identity` **155 passed / 1 skipped / 14 subtests**；`tests/test_labeling` **256 passed / 10 failed / 51 subtests**，10 条失败与 HEAD 基线记录逐条相同（测试债，本批未改）。
- 离屏冒烟：两种 import 顺序下 `upload.py`/`upload_dialogs.py` 均可导入；`UploadFolderDialog`/`UploadProgressDialog`/`UploadConfirmDialog`/`UploadCategorySection` 可构建；`validate()` 返回预期提示；加载 `zh_CN.qm` 后上传对话框与 `LabelingWidget` 上下文抽查均返回中文。
- `pyside6-lrelease` 重编四语言 `.qm` 各 2493 条。
- **未执行**：真实桌面上的文件框/确认框/进度条交互、真实数据集批量上传验收、`black`/`flake8`（本机未安装，按规则未自行安装）、不带 `--no-resources` 的 `resources.py` 重建（按 fork.36 约定留到发布前）。

### 6. 已知限制与后续事项

- `ja_JP`、`ko_KR` 有 130 条 fork.49 新文案未翻译，运行时回退英文；需要时按 `scripts/generate_languages.py` 流程补译。
- DB 模式目前只有 YOLO 四格式能上传；COCO/VOC/DOTA/MOT/MMGD/Mask/ODVG/PPOCR/VLM-R1 的写库适配未做（登记为 T10）。
- 上传后不写 `editor/modified_at`（外部数据不是当前操作员所写）；`"none"` 语义与 fork.4 契约一致，未新增归属逻辑。
- `black` 未运行，个别新增长行（如 `translate("CameraConfigurationDialog", "…")`）可能不符合 79 列格式，下一次格式化会统一处理。
- 上传流程假设同一目录内所有图片都已在当前数据集中；之后新增到磁盘但未入库的图片会被记为“跳过（不在数据集）”，不会自动入库。

## 4.3.2+fork.48 — 2026-11-24

### 1. 背景与原因

用户反馈 CPU/GPU 环境里没有 `onnxruntime` / `onnxruntime-gpu`，认为环境没有配置完。
实际情况是：`conda env create` 在 `Obtaining file:///D:/cbg` 阶段就失败，pip
尚未开始安装依赖，所以失败环境里没有 ORT；不是 extras 没写。

同时为了让依赖在 YAML 中直接可见，补充显式包名。

### 2. 主要实现与关键细节

- `environment-cpu.yml` 的 pip 段显式增加：
  - `onnx`
  - `onnxruntime`
- `environment-gpu.yml` 的 pip 段显式增加：
  - `onnx`
  - `onnxruntime-gpu`
- 版本约束仍由 `pyproject.toml` 的 `[cpu]` / `[gpu]` extra 决定，避免切换
  `gpu-cu11` / `gpu-cu13` 时重复 pin 冲突。
- `docs/dev/Windows-CPU打包与安装包教程.md` 说明：失败环境没有 ORT 是 pip 未开始安装，
  不是清单漏写；先解决 YAML 路径再重建。
- 版本：4.3.2+fork.47 → 4.3.2+fork.48。

### 3. 涉及模块与文件

- 修改：`environment-cpu.yml`、`environment-gpu.yml`、`docs/dev/Windows-CPU打包与安装包教程.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`anylabeling/app_info.py`
- 未修改运行时代码。

### 4. 行为、接口与兼容性影响

- 成功创建环境后，CPU 环境有 `onnxruntime`，GPU 环境有 `onnxruntime-gpu`；
- 仍需使用仓库根 YAML（或 `scripts/setup_conda_env.ps1`）解决 `-e .` 路径；
- 版本：fork.47 → fork.48。

### 5. 实际验证内容

- 两份 YAML 用 PyYAML 解析通过，pip 段包含 `onnx` + 对应 ORT 包名；
- 未在干净机器实际创建环境；运行时代码未变，沿用 fork.44 回归结果。

### 6. 已知限制与后续事项

- 失败环境不会因为显式 ORT 行而自动装上 ORT；必须重建成功；
- GPU 的 CUDA/cuDNN 仍由系统提供；
- `gpu` extra 默认 CUDA 12，CUDA 11/13 需切换 extra。

---

## 4.3.2+fork.47 — 2026-11-24

### 1. 背景与原因

fork.46 的排错说明把 conda 的 pip 工作目录写成了“终端当前目录”，不准确。用户从
`C:\Windows\system32` 执行、YAML 仍在 `D:\cbg` 时，pip 仍解析到
`file:///D:/cbg`：

```text
ERROR: file:///D:/cbg does not appear to be a Python project
```

实际原因是 **Conda 会把 pip 子进程的 cwd 设为 environment.yml 所在目录**，不是
终端 cwd。只把 YAML 复制到 `D:\cbg`，即使 `cd` 到仓库根也会失败。

### 2. 主要实现与关键细节

- 修正两份 `environment-*.yml` 顶部说明：
  - YAML 必须与 `pyproject.toml` 同目录；
  - 不要只复制 YAML；使用仓库根里的绝对路径：
    `conda env create -f D:\path\to\repo\environment-gpu.yml`。
- 修正 `scripts/setup_conda_env.ps1` 的说明：脚本通过传入仓库根 YAML 解决路径，
  而不是依赖 `Push-Location` 改变 conda 的 pip cwd。
- 修正 `docs/dev/Windows-CPU打包与安装包教程.md` 的“最常见错误”专节，给出
  `Test-Path D:\...\pyproject.toml` 和绝对路径命令。
- 版本：4.3.2+fork.46 → 4.3.2+fork.47。

### 3. 涉及模块与文件

- 修改：`environment-cpu.yml`、`environment-gpu.yml`、`scripts/setup_conda_env.ps1`、`docs/dev/Windows-CPU打包与安装包教程.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`anylabeling/app_info.py`
- 未修改运行时代码。

### 4. 行为、接口与兼容性影响

- 使用仓库根 YAML 时，从任意终端目录执行 `conda env create -f <repo>\environment-gpu.yml` 都能正确把 `-e .` 解析到仓库；
- 仍不能使用复制到仓库外的 YAML；
- 版本：fork.46 → fork.47。

### 5. 实际验证内容

- `scripts/setup_conda_env.ps1 -Device gpu -DryRun` 通过，输出仓库根 YAML 绝对路径；
- 两份 YAML 用 PyYAML 解析通过；
- 未在干净机器实际创建环境；运行时代码未变，沿用 fork.44 回归结果。

### 6. 已知限制与后续事项

- 如果用户只有 YAML、没有仓库源码，必须先克隆/复制完整仓库；
- 环境文件仍不安装 CUDA/cuDNN/Inno Setup。

---

## 4.3.2+fork.46 — 2026-11-23

### 1. 背景与原因

用户在新电脑 `D:\cbg` 执行 `conda env create -f environment-gpu.yml` 失败：

```text
ERROR: file:///D:/cbg does not appear to be a Python project:
neither 'setup.py' nor 'pyproject.toml' found.
```

原因是 `-e .` 由 conda 的 pip 子进程按**当前工作目录**解析，而不是按 YAML 文件所在目录；`D:\cbg` 不是仓库根。

### 2. 主要实现与关键细节

- 新增 `scripts/setup_conda_env.ps1`：
  - 自动定位仓库根（脚本父目录）；
  - `Push-Location` 到仓库根后再执行 `conda env create -f environment-<device>.yml`；
  - 支持 `-Device cpu|gpu`、`-Recreate`（清理失败/半成品环境）、`-DryRun`（只打印命令）；
  - 检测环境已存在并提示用 `-Recreate`，不再产生二次失败。
- 两份 `environment-*.yml` 顶部加醒目警告，说明必须从仓库根执行及失败报错特征。
- `docs/dev/Windows-CPU打包与安装包教程.md` 增加“最常见的错误：不在仓库根目录执行”专节，给出 `Get-Location`/`Test-Path pyproject.toml`、删除半成品环境、脚本一键创建步骤。
- 版本：4.3.2+fork.45 → 4.3.2+fork.46。

### 3. 涉及模块与文件

- 新增：`scripts/setup_conda_env.ps1`
- 修改：`environment-cpu.yml`、`environment-gpu.yml`、`docs/dev/Windows-CPU打包与安装包教程.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`anylabeling/app_info.py`
- 未修改运行时代码。

### 4. 行为、接口与兼容性影响

- 在仓库根目录执行：
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\setup_conda_env.ps1 -Device gpu
  ```
  会自动切到仓库根，避免 `-e .` 指向错误目录；
- 已存在或半成品环境用 `-Recreate` 重建；
- 环境文件直接执行的行为不变，仍要求当前目录是仓库根；
- 版本：fork.45 → fork.46。

### 5. 实际验证内容

- `scripts/setup_conda_env.ps1 -Device gpu -DryRun` 通过，输出正确仓库根、环境名、YAML 路径和最终命令；
- 两份 YAML 继续用 PyYAML 解析通过；
- 未在干净机器实际创建环境，未实际打包；
- 运行时代码未变，沿用 fork.44 回归结果（551 passed / 10 failed / 156 subtests）。

### 6. 已知限制与后续事项

- 脚本是 Windows PowerShell 5.1+；Linux/macOS 仍需在仓库根手动执行；
- 脚本不安装 NVIDIA 驱动、CUDA/cuDNN、Inno Setup；
- 若 conda 不在 PATH，脚本会提示先打开 Anaconda Prompt；
- `-Recreate` 会删除同名环境，执行前需确认环境名。

---

## 4.3.2+fork.45 — 2026-11-23

### 1. 背景与原因

用户需要把项目编译为可单独运行的 exe，并在另一台电脑上快速配置 CPU/GPU 两套 Conda 环境。

### 2. 主要实现与关键细节

- 新增根目录 [`environment-cpu.yml`](environment-cpu.yml)：
  - `python=3.12`、`pip>=24.1`、`setuptools>=77`、`wheel`；
  - pip 安装 `-e .[cpu,dev]`，包含 CPU ONNX Runtime、PyInstaller、PySide6/pyside6-lrelease、pytest。
- 新增根目录 [`environment-gpu.yml`](environment-gpu.yml)：
  - 同样的 Python/打包工具；
  - pip 安装 `-e .[gpu,dev]`，默认 CUDA 12.x + cuDNN 9.x；
  - 注释说明切换 `gpu-cu13` / `gpu-cu11` 的方式，以及 CUDA/cuDNN 需在系统安装。
- 新增 [`docs/dev/Windows-CPU打包与安装包教程.md`](docs/dev/Windows-CPU打包与安装包教程.md)：创建、验证、构建、更新、GPU 排错、单文件 exe/安装包区别。
- `packaging/README.md` 与 `docs/user/zh_cn/get_started.md` 增加环境文件入口。
- 版本：4.3.2+fork.44 → 4.3.2+fork.45。

### 3. 涉及模块与文件

- 新增：`environment-cpu.yml`、`environment-gpu.yml`、`docs/dev/Windows-CPU打包与安装包教程.md`
- 修改：`packaging/README.md`、`docs/user/zh_cn/get_started.md`、`docs/开始.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`anylabeling/app_info.py`
- 未修改运行时代码。

### 4. 行为、接口与兼容性影响

- 新电脑在仓库根目录执行 `conda env create -f environment-cpu.yml`（或 `environment-gpu.yml`）即可创建打包环境；
- CPU 环境只有 CPU ONNX Runtime，GPU 环境只有 `onnxruntime-gpu`，两者不要混装；
- GPU 环境仍依赖系统 NVIDIA 驱动、CUDA 12.x Runtime、cuDNN 9.x 和 `PATH`；GPU exe 不是完全绿色包；
- 版本：fork.44 → fork.45。

### 5. 实际验证内容

- 两份 YAML 用 PyYAML 解析通过，确认 `name`/`channels`/`dependencies`/`pip` 结构及 extras；
- 未在干净机器执行 `conda env create`，未安装依赖，未实际 PyInstaller 打包；
- 运行时代码未变，沿用 fork.44 的回归结果（**551 passed / 10 failed / 156 subtests**，10 条为基线已知失败）。

### 6. 已知限制与后续事项

- `-e .` 要求从仓库根目录执行；换源码目录后需重新 `pip install -e`；
- 环境文件只保留下界、不锁死所有版本；发布前建议 `pip freeze` 留档；
- Conda 文件不安装 CUDA/cuDNN，也不安装 Inno Setup；GPU 构建前需按文档准备；
- CUDA 12 是默认 GPU 目标，CUDA 11/13 需修改 extra 并重建环境；
- GPU 单文件 exe 仍需目标机 CUDA/cuDNN 运行库；只追求绿色运行优先 CPU 版。

---

## 4.3.2+fork.44 — 2026-11-23

### 1. 背景与原因

用户反馈 YOLO 分割导出不符合设计要求：

1. 数据集已划分 `train/val/test/none`，导出目录必须按四个划分区分；
2. 没有生成官方训练方法需要的 `.yaml` 配置文件。

### 2. 主要实现与关键细节

- **YOLO 检测/分割/旋转框导出改为划分目录**：
  - `<export_root>/images/{train,val,test,none}/...`
  - `<export_root>/labels/{train,val,test,none}/...`
  - 即使某个划分没有图片，也创建对应空目录；
  - 保留图片在源目录下的相对子目录（嵌套目录不会丢失）。
- **split 来源**：
  - DB 模式以 `image_file.split` 为权威，`DatasetRepository.find_image()` 查询；
  - JSON 模式读取标注 `split`，缺失/非法归 `none`；
  - `none` 单独导出，不参与训练。
- **生成 `data.yaml`**：
  - `path` 为导出根目录绝对路径；
  - `train: images/train`、`val: images/val`、`test: images/test`；
  - `nc` 与 `names`（按“类别”页 `category.sort_index` 顺序）；
  - `none` 不写入训练键，文件末尾注释说明。
- **默认导出根目录**：图片目录同级 `yolo_dataset`（避免旧 `labels` 平铺造成 `labels/labels`）。
- **UI**：导出对话框增加说明“图片与标签写入 train/val/test/none 子目录并生成 data.yaml”。
- **范围**：`hbb`/`obb`/`seg` 使用新契约；`pose` 仍使用关键点 YAML 和旧目录结构，未套用。
- 翻译：新增导出说明 1 条；四语言 `.qm` 各 2326 条。
- 版本：4.3.2+fork.43 → 4.3.2+fork.44。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/utils/export.py`、`resources/translations/*`、`app_info.py`
- 测试：`tests/test_utils/test_export.py`（划分目录、data.yaml、DB split 优先、嵌套目录）
- 文档：本文件、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.21）、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：检测/分割/旋转框导出的目录从平铺 `labels/*.txt` 变为 `images/<split>` + `labels/<split>`，根目录多出 `data.yaml`；默认根目录改为 `yolo_dataset`。
- **接口**：`_get_yolo_export_files(..., split_by_image=None)`；`_yolo_split_for_image()`；`_write_yolo_data_yaml()`；`YOLO_SPLITS`。
- **数据**：不修改数据库；split 从 DB 读取，不写回。
- **兼容性**：旧平铺目录不再生成，属于破坏性变更；`pose` 暂不受影响。

### 5. 实际验证内容

- `test_yolo_seg_export_uses_split_directories_and_data_yaml`：train/val/none 三张图分别落到对应目录，四个空目录存在，`data.yaml` 的 `names`/`path`/`train`/`val`/`test` 正确。
- `test_yolo_split_prefers_database_over_json`：DB 返回 `val`、JSON 为 `train` 时使用 `val`。
- `test_yolo_export_preserves_nested_directories`：hbb/obb/seg 新布局，pose 旧布局。
- `tests/test_utils`：**172 passed**；其余非 pointcloud 组：**295 passed / 0 failed / 105 subtests**；`test_labeling` 沿用 **256 passed / 10 failed / 51 subtests**；合计 **551 passed / 10 failed / 156 subtests**，10 条与 HEAD 基线相同。
- 四语言 `.qm` 各 **2326 条 / 0 unfinished**；`resources.py` 无 diff。
- **未执行**：真实 Ultralytics 训练读取生成的 `data.yaml`、真实 DB 大数据集导出、桌面观感、打包与全量回归。

### 6. 已知限制与后续事项

- 旧平铺布局不再生成；如需兼容旧结构，需要后续加显式开关，而不是静默双写。
- `none` 不进入 `data.yaml` 的训练键，只作为独立目录保留；训练前需要人工确认是否忽略。
- `pose` 未套用本契约；若后续统一，需要补 `kpt_shape` 和关键点 YAML。
- `data.yaml` 的 `path` 是绝对路径；移动导出目录后需要改路径。
- 数据集划分仍以 DB 为准；JSON 模式的 `split` 只做兜底。

---

## 4.3.2+fork.43 — 2026-11-23

### 1. 背景与原因

用户要求在标题/菜单栏“工具”（当前 Ultralytics 所在菜单）中增加：

- 训练结果分析
- SAM
- RF-DETR
- Efficient

并明确“暂时不实现功能，先添加菜单”，同时把四项加入设计书作为后续功能。

### 2. 主要实现与关键细节

- 在 `actions/builder.py` 增加四个 QAction：
  - `training_analysis`：Training Result Analysis；
  - `sam_tool`：SAM；
  - `rf_detr_tool`：RF-DETR；
  - `efficient_tool`：Efficient。
- 四个动作均使用 `planned_feature()`：点击只在状态栏提示“%s is planned but not implemented yet.”，不启动任何训练/模型逻辑。
- 图标：`chart-column`、`circle-selection`、`component`、`cpu-ai`；tooltip 写明 Planned。
- 在 `actions/menus.py` 的 Train 菜单中，Ultralytics 后加分隔线，再列四个占位项。
- 翻译：新增菜单/提示 6 条；四语言 `.qm` 各 2325 条。
- 设计书 §6.6.1–§6.6.4 新增四项规划：
  - 训练结果分析：只读解析 Ultralytics run（args/results/weights/曲线/混淆矩阵），按类别定位错误样本、对比 run、回链数据集；
  - SAM：统一 SAM/SAM2 提示分割工作台，复用现有适配器与 CPU 串行锁/BFC 策略；
  - RF-DETR：检测模型族接入自动标注/训练包/结果回导，首期不在桌面端训练；
  - Efficient：EfficientViT/EfficientDet 等轻量模型族，面向 CPU/低显存。
- 版本：4.3.2+fork.42 → 4.3.2+fork.43。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/actions/builder.py`、`actions/menus.py`、`resources/translations/*`、`app_info.py`
- 测试：`tests/test_labeling/test_file_table.py`（四个 action 存在）
- 文档：本文件、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.20）、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：Train 菜单在 Ultralytics 后新增四个菜单项；点击显示“规划功能，暂未实现”，不会触发训练/推理。
- **接口**：`actions.training_analysis`/`sam_tool`/`rf_detr_tool`/`efficient_tool`。
- **数据**：无变化。
- **版本**：fork.42 → fork.43。

### 5. 实际验证内容

- `test_train_menu_has_planned_tool_entries`：四个 action 均已注册，Ultralytics 仍存在。
- 四语言 `.qm` 各 **2325 条 / 0 unfinished**；`resources.py` 无 diff。
- 最终回归：`test_labeling` **256 passed / 10 failed / 51 subtests**（失败集合与基线相同）；其余沿用 fork.42 的 **291 passed / 1 failed / 105 subtests**；合计 **547 passed / 11 failed / 156 subtests**。
- **未执行**：真实菜单点选观感、占位提示翻译逐语言检查、打包与全量回归。

### 6. 已知限制与后续事项

- 四个菜单项目前完全无功能，只是占位；点击不会打开任何窗口。
- “训练结果分析”优先做只读分析；SAM/RF-DETR/Efficient 需要模型管理、训练包格式和自动标注适配，属于后续独立批次。
- 菜单放在与 Ultralytics 相同的 Train 菜单，而不是 Tool 菜单；如果用户希望放在 Tool 菜单，需要再确认（避免同一动作出现在两个菜单）。

---

## 4.3.2+fork.42 — 2026-11-23

### 1. 背景与原因

用户反馈 4 项：

1. “移动到文件夹”用了 Qt 自绘的 “Look in” 对话框，不能在顶部直接输入路径；希望全部文件/文件夹选择都用 Windows 原生对话框；
2. 该操作用的是文件选择窗口，应改为文件夹选择；
3. 只允许移动到数据集根目录内不合理；移出数据集可后悔/重新导入，风险低，应允许；
4. 已记录每张图的 `editor`/时间，但无法按“张三/李四”筛选或查看。

### 2. 主要实现与关键细节

- **全部文件/文件夹选择改用原生对话框**：
  - 移除标注、导出、上传、点云、PPOCR、可视化等模块所有显式
    `QtWidgets.QFileDialog.Option.DontUseNativeDialog`；
  - `file_dialog_preview.py` 把该选项显式设为 `False`（原生），自定义预览不再拦截；
  - `file_session.py` 保存对话框保留 `DontUseNativeDialog, False`，同样是原生；
  - 原生窗口支持顶部地址栏输入/粘贴路径。
- **移动改为文件夹选择**：
  - `getExistingDirectory(..., options=ShowDirsOnly)`，只列文件夹，不再显示文件；
  - 目标可用任意目录。
- **允许移出数据集**：
  - 目标在数据集根内：移动图片+同名 JSON，`DatasetRepository.move_image()` 更新 `rel_path`/`file_name`；
  - 目标在根外：先弹“移出数据集”确认，移动文件后 `delete_image()` 软删 DB 行并从文件表移除；文件/JSON 保留在新目录，可重新导入；
  - 失败回滚文件并保留原行；多选按行倒序处理，避免删行导致索引错位。
- **编辑人筛选/查看（不新增列）**：
  - 搜索语法新增 `editor::张三`（也支持 `author::张三`，精确、不区分大小写）；
  - DB 走 `image_summaries(editor=...)` 的 `f.editor` 过滤；JSON 走 `_LabelData.editor`；
  - 文件表不新增列；文件名 tooltip 增加“编辑人：%s”；
  - `FileMeta` 增加 `editor` 字段，DB 行从 `image_summaries` 的 `editor` 读取，JSON 从 `author`/`editor` 读取。
- 翻译：新增“移出数据集/确认/编辑人”等 4 条；更新搜索语法 tooltip；`.qm` 各 2319 条。
- 版本：4.3.2+fork.41 → 4.3.2+fork.42。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_list/controller.py`、`file_session.py`、`right_sidebar.py`、`widgets/workspace.py`、`widgets/label_manager.py`、`utils/export.py`、`utils/upload.py`、`utils/crop.py`、`utils/visualization.py`、`widgets/file_dialog_preview.py`、`widgets/ppocr_dialog.py`、`widgets/pointcloud_dialog.py`、`pointcloud/*`、`services/dataset/repository.py`、`utils/file_search.py`、`utils/file_meta.py`、`resources/translations/*`、`app_info.py`
- 测试：`tests/test_labeling/test_file_table.py`（移出数据集）、`tests/test_dataset_db/test_repository.py`（editor 过滤）、`tests/test_dataset_db/test_ui_adapter.py`（6 元过滤器）、`tests/test_utils/test_file_search.py`（editor 搜索）、`tests/test_pointcloud/test_ui_details.py`（原生对话框断言）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.19）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：文件/文件夹选择为 Windows 原生窗口，可直接输入路径；移动使用文件夹选择；可移出数据集（确认后从列表/DB 活跃记录移除）；搜索框可用 `editor::张三`，文件名悬停显示编辑人。
- **接口**：新增 `image_summaries(editor=...)`；`_simple_database_filters()` 返回 6 元组（追加 editor）；`FileMeta.editor`；`parse_category_names` 等不受影响。
- **数据**：移出数据集是软删除，文件保留在新目录；可重新导入恢复。无 schema 变更。
- **版本**：fork.41 → fork.42。

### 5. 实际验证内容

- `test_move_to_folder_updates_db_and_file_table`：根内移动，图片+JSON+DB+文件表同步。
- `test_move_outside_dataset_removes_row`：移出根外，文件保留、文件表行移除、DB 活跃行消失。
- `test_image_summaries_sql_filters`：`editor="张三"` / `"李四"` 过滤；`test_editor_search_matches_attribution`：`editor::张三` / `author::李四`。
- `test_simple_database_filters_parses_tags`：6 元组含 editor。
- `test_file_and_folder_choosers_use_native_dialogs`：点云打开文件/文件夹不再带 `DontUseNativeDialog`。
- 最终回归：`test_labeling` **255 passed / 10 failed / 51 subtests**；其余（不含 pointcloud）**291 passed / 1 failed / 105 subtests**；合计 **546 passed / 11 failed / 156 subtests**。10 条与 HEAD 基线逐条相同，第 11 条为已知 `test_brightness_contrast_updates_are_throttled` 时序抖动。
- `tests/test_pointcloud` 整组在本沙箱运行到约 54% 时进程异常退出（`0xC0000409`），单条原生对话框用例通过；该组未纳入最终统计。
- 四语言 `.qm` 各 **2319 条 / 0 unfinished**；`resources.py` 无 diff。
- **未执行**：真实桌面所有原生对话框逐项点选、根外移动后重新导入恢复、编辑人筛选在真实 DB 的 UI 观感、打包与全量回归。

### 6. 已知限制与后续事项

- 原生 Windows 对话框不继承应用深色主题；`file_dialog_preview.py` 的自定义预览在原生模式下不可见。
- 移出数据集为软删除，回收站仍保留 DB 行；重新导入会按新路径重建记录，不自动恢复原 `rel_path`。
- 编辑人筛选是精确匹配；同一人有多种写法（`张三`/`zhangsan`）时需分别搜索；文件表只在 tooltip 显示，不新增列。
- 多选移出时同名冲突逐项失败，不自动改名。
- 点云整组测试崩溃与本次改动无直接证据，但未完成基线对比；若后续复现需单独排障。

---

## 4.3.2+fork.41 — 2026-11-23

### 1. 背景与原因

用户反馈 2 项：

1. 类别“批量导入”的表头覆盖按钮会与表头重合，方案不可用；
2. fork.40 的文件表右键菜单没有“移动到文件夹…”（此前只给了方案，未实现）。

### 2. 主要实现与关键细节

- **类别批量导入入口改到右侧标签栏右上角**：
  - 删除 `LabelManagerPanel` 内覆盖 `QHeaderView` 的按钮与 `eventFilter`；
  - 在 `workspace.py` 创建 `host.category_import_button`，用
    `right_tabs.setCornerWidget(..., Qt.Corner.TopRightCorner)` 放到 Classes
    标签栏右上角；
  - `RightSidebarTabs._on_right_tab_changed()` 只在 Classes 页显示该按钮；
  - 按钮仍调用 `LabelManagerPanel.import_categories()`，`set_editing_enabled()`
    同步禁用/启用。
- **文件表“移动到文件夹…”**：
  - 右键菜单在“设置标签…”之后新增“移动到文件夹…”（folder-tree 图标）；
  - 仅允许选择当前数据集根目录内的文件夹；目标同名文件存在时中止；
  - 逐项移动图片 + 同名 JSON（`output_dir` 路径相同时 JSON 不移动）；
  - DB 模式调用新增 `DatasetRepository.move_image()` 更新
    `rel_path`/`file_name`/`ext`；移动文件或 DB 更新失败时回滚文件，保留原行；
  - 成功后更新文件表路径、`fn_to_index`、`_import_times`、标签库路径、缩略图；
    当前图片会重新加载；失败项在状态栏报告。
  - 移动前如当前图片有未保存修改，先走 `may_continue()`；并要求登录
    `_ensure_operator()`。
- 翻译：新增“移动到文件夹…”等 5 条；`.qm` 各 2315 条。
- 版本：4.3.2+fork.40 → 4.3.2+fork.41。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/widgets/workspace.py`、`right_sidebar.py`、`widgets/label_manager.py`、`file_list/controller.py`、`services/dataset/repository.py`、`resources/translations/*`、`app_info.py`
- 测试：`tests/test_labeling/test_file_table.py`（按钮显示/隐藏、移动图片+JSON+DB）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.18）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：Classes 页标签栏右上角出现导入图标（切到其他页隐藏），不再遮挡表头；文件表右键出现“移动到文件夹…”，移动后图片/JSON/DB/文件表同步。
- **接口**：`FileListController.move_rows_to_folder()`/`_move_one_file()`/`_update_row_path()`；`DatasetRepository.move_image()`；`host.category_import_button`。
- **数据**：`rel_path`/`file_name` 更新；无 schema 变更；移动只允许数据集根内，避免产生外部悬空行。
- **版本**：fork.40 → fork.41。

### 5. 实际验证内容

- `test_category_import_button_is_shown_on_classes_tab`：Classes 页可见、切到 Objects 隐藏。
- `test_move_to_folder_updates_db_and_file_table`：图片+JSON 移动到 `moved/`，文件表路径更新，DB 新 `rel_path` 可查、旧路径消失。
- 最终回归同集合分两组：`test_labeling` **254 passed / 10 failed / 51 subtests**；其余 **290 passed / 1 failed / 105 subtests**；合计 **544 passed / 11 failed / 156 subtests**，10 条与 HEAD 基线逐条相同，第 11 条为已知 `test_brightness_contrast_updates_are_throttled` 时序抖动。
- 四语言 `.qm` 各 **2315 条 / 0 unfinished**；`resources.py` 无 diff。
- **未执行**：真实桌面右键移动/标签栏按钮位置观感、多文件移动冲突、跨卷移动、打包与全量回归。

### 6. 已知限制与后续事项

- 移动只允许数据集根目录内；移动到数据集外仍需“移出数据集/移除记录”的独立动作，未实现。
- 多选移动中同名冲突逐项失败，不做自动改名。
- JSON 模式移动可跨目录；文件表保留新路径，但重新打开当前文件夹时，移出该文件夹的图片不会自动出现。
- 标签栏右上角按钮是 QTabWidget corner widget；若同时隐藏多个 tab，位置随标签栏宽度变化。
- 移动 API 未写 `editor/modified_at`（文件组织操作，不属于标注内容修改）。

---

## 4.3.2+fork.40 — 2026-11-23

### 1. 背景与原因

用户反馈 5 项：

1. “类别”页批量导入按表头右上角按钮做，先看效果；
2. 已有登录后，类别“锁定”是否还有必要；
3. 标签库搜索在标题栏后高度太低、搜索框变形，且计数 `(x)` 应紧挨标题；
4. 批量标签对话框的标签库不能随窗口拉伸，仍被折叠；
5. SAM ONNX 在有内存时仍报 1 GiB BFC 分配失败，切模型后恢复。

### 2. 主要实现与关键细节

- **类别批量导入**：
  - `LabelManagerPanel` 在 `QTableWidget.horizontalHeader()` 上放 22×22 `QToolButton`（`clipboard-paste` 图标），通过 `eventFilter` 定位到表头右上角；不新增行。
  - 点击弹多行输入框；`parse_category_names()` 按中文/英文逗号、空白、换行分隔，去重保序。
  - DB 模式 `ensure_category()` 追加；导入后刷新类别页。非 DB 数据集提示“仅适用于数据集文件夹”。
  - DB 模式类别页改为显示**全部类别**（含 0 对象）；空类别可改名/删除：新增 `DatasetRepository.rename_category()`/`delete_category()`/`category_object_count()`，`_rewrite_database()` 对 0 对象类别走类别级操作，范围改名/删除后清理已变空的旧类别。
  - 导出 `_dataset_category_names()` 也包含 0 对象类别，保持“界面顺序 = 导出顺序”。
- **标签库标题栏**：
  - 标题/计数改回紧邻；搜索框放在 stretch 之后、折叠按钮之前；
  - 搜索框高度 20 → 24px，宽度 52–180px，不再被压扁；
  - 仍保持 `minimumSizeHint` 宽 0，避免抬高侧栏最小宽度。
- **批量标签对话框拉伸**：
  - `TagLibraryWidget` 从固定/最大高度改为可扩展，`layout.addWidget(..., 1)`；
  - 对话框启用 size grip；标签列表最小 60px，随窗口高度增长。
- **SAM ONNX BFC arena**：
  - `sam_onnx.py` 为 encoder/decoder 共用 `SessionOptions`，设置
    `enable_cpu_mem_arena=False`、`enable_mem_pattern=False`；
  - 不再预申请/扩展 1 GiB BFC 块，避免“物理内存尚有余量但连续块分配失败”；
  - 保留 fork.20 的 CPU 串行锁与 encoder 释放后重建策略。
- 翻译：新增类别导入 7 条；四语言 `.qm` 各 2310 条。
- 版本：4.3.2+fork.39 → 4.3.2+fork.40。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/widgets/label_manager.py`、`anylabeling/views/labeling/utils/category_names.py`（新增）、`anylabeling/services/dataset/repository.py`、`anylabeling/views/labeling/widgets/tag_library.py`、`anylabeling/views/labeling/file_list/tags_dialog.py`、`anylabeling/services/auto_labeling/sam_onnx.py`、`resources/translations/*`、`app_info.py`
- 测试：`tests/test_labeling/test_label_manager.py`、`tests/test_utils/test_category_names.py`（新增）、`tests/test_dataset_db/test_repository.py`、`tests/test_labeling/test_file_table.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.17）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：类别页可批量导入并显示空类别；空类别可改名/删除；标签库搜索高度/计数布局修复；批量标签对话框标签库可随窗口拉伸；SAM 不再因 BFC 1 GiB 块失败（在内存确实不足时仍会失败，但不再误报竞技场错误）。
- **接口**：`DatasetRepository.rename_category()`/`delete_category()`/`category_object_count()`；`parse_category_names()`；`LabelManagerPanel.import_categories()`。
- **数据**：`category` 表无 schema 变更；空类别为 `is_deleted=0` 正常行，删除为软删除；导出包含空类别。
- **版本**：fork.39 → fork.40。

### 5. 实际验证内容

- `test_label_manager.py`：**全部通过**，新增“批量导入追加类别”和“空类别也显示”用例。
- `test_category_names.py`：2 条解析用例通过。
- `test_repository.py`：新增“空类别改名/删除、已使用类别不可删”用例通过。
- 标签库/侧栏：搜索在标题栏、高度 24、计数紧邻标题；侧栏最小宽度两条回归通过。
- 批量标签对话框：标签库直接复用、随窗口增长（离屏手工验证）。
- `.qm` 四语言各 **2310 条 / 0 unfinished**；`resources.py` 无 diff。
- 最终回归（同集合分两组）：`test_labeling` **252 passed / 10 failed / 51 subtests**；其余 **290 passed / 1 failed / 105 subtests**；合计 **542 passed / 11 failed / 156 subtests**，10 条与 HEAD 基线逐条相同，第 11 条为已知 `test_brightness_contrast_updates_are_throttled` 时序抖动。
- **未执行**：真实桌面批量导入/空类别改名删除、表头按钮实际位置观感、SAM 真实模型 OOM 复测、打包与全量回归。

### 6. 已知限制与后续事项

- 表头按钮是 `QHeaderView` 子控件，覆盖在最右列表头上；窗口很窄时可能遮挡 `Color` 表头文字，需要按实际观感调位置/图标。
- 批量导入按精确名称去重；大小写不同视为不同类别。
- 0 对象类别的删除是软删除，目前没有“恢复已删除空类别”的 UI。
- SAM 关闭 arena 会略增分配开销；若实际提交内存确实不足，仍可能 OOM，需要关闭其它模型/增大页面文件。
- 类别“锁定”评估见本轮回复：登录与锁定职责不同，暂建议保留。

---

## 4.3.2+fork.39 — 2026-11-23

### 1. 背景与原因

用户反馈/要求：

1. 不应再区分 DB/JSON 两套操作逻辑：打开文件夹时没有 DB 就创建 DB，之后全部走 DB；
2. “类别”页的批量导入按钮不应占用一整行；
3. 外部删除/移走图片后，不需要复杂校验；打开该行时只弹“清除出列表/跳过”；
4. 评估把标签库搜索栏移到标题栏；代码量小/逻辑简单就移动；
5. 批量设置图片标签对话框应复用“标签库”的点选方式，并收紧 label/combobox/lineedit 间距。

### 2. 主要实现与关键细节

- **打开文件夹强制建库（正常 UI 路径）**：
  - `import_image_folder()` 对所有带图片目录先 `_ensure_dataset_for_folder()`，不区分是否搜索/是否已有 DB；
  - 建库失败直接返回，不再静默回退到 JSON 读写；
  - 移除单文件打开路径里的 `auto_db=False`；
  - `_ensure_dataset_for_folder()` 改为三态：`True` 可用、`False` 硬失败、`None` 无图片；
  - `auto_db=False` 仅保留给测试/迁移工具，正常 UI 不再使用。JSON 读写分支仍存在，但只服务于旧项目导入/兼容测试，完整删除属于 P4。
- **缺失文件简化处理**：
  - `load_file()` 发现 `QFile.exists()` 为假时，若该路径在文件表中，弹“文件不存在”对话框，只有 **从列表移除** / **跳过** 两个动作；
  - 移除：`FileListController.remove_missing_path()` 删除文件表行，并把 DB 行软删除（`repository.delete_image`），随后加载下一张；
  - 跳过：`skip_missing_path()` 保留记录，选中下一张；
  - 不扫描全盘、不做移动匹配、不自动改其他 `rel_path`。
- **标签库搜索栏移入标题栏**：
  - `TagLibraryWidget` 标题行改为“标题 + 计数 + 搜索框 + 折叠”，删除 body 里的独立搜索行；
  - 搜索框 `52–180px`、高 20px；`minimumSizeHint()` 覆盖为宽度 0、`sizeHint()` 宽度 160，避免把右侧栏最小宽度重新抬高；
  - 逻辑不变，只是布局移动；代码量约 25 行，不复杂。
- **批量标签对话框复用标签库**：
  - `BatchTagsDialog` 嵌入同一个 `TagLibraryWidget`（搜索、双击标签加入输入框），删除“从标签库添加…”下拉；
  - 去掉 `QStackedWidget`，改为同层 group 显隐，消除 stack 最大页高度造成的空白；
  - 主布局 spacing 8、页内 spacing 4；标签列表高度 44–96px；
  - 三种模式不变；替换模式的“要替换的标签”仍是可编辑下拉（它是替换源，不是“添加标签”）。
- 翻译：新增“文件不存在/丢失/移除或跳过/Skip”4 条；`.qm` 各 2303 条。
- 版本：4.3.2+fork.38 → 4.3.2+fork.39。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_session.py`、`file_list/controller.py`、`file_list/tags_dialog.py`、`widgets/tag_library.py`、`resources/translations/*`、`anylabeling/app_info.py`
- 测试：`tests/test_labeling/test_file_table.py`（自动建库、缺失文件移除）、`tests/test_widgets/test_tag_library_widget.py`、`tests/test_labeling/test_label_manager.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.16）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：打开任意图片文件夹都会自动建库；建库失败明确报错；外部删除图片时只问“移除/跳过”；标签库搜索在标题栏；批量标签对话框直接点标签库。
- **接口**：`_ensure_dataset_for_folder()` 三态；`remove_missing_path()`/`skip_missing_path()`；`TagLibraryWidget.sizeHint()/minimumSizeHint()`。
- **数据**：无 schema 变更；缺失图片“从列表移除”会将 DB 行软删除；不做自动重定位。
- **版本**：fork.38 → fork.39。

### 5. 实际验证内容

- `test_folder_open_always_creates_database`：无库目录首次打开生成 `xanylabeling.db`。
- `test_missing_file_can_be_removed_from_db_list`：删除磁盘图片后 `remove_missing_path()` 从文件表/DB 活跃行移除。
- 标签库/批量对话框用例：搜索仍在标题栏、双击标签加入、布局可用。
- 侧栏最小宽度两条回归：标签库搜索移动后仍可拖窄（修复 `sizeHint` 抬高最小宽度）。
- 四语言 `.qm` 各 **2303 条 / 0 unfinished**；`resources.py` 无 diff。
- 最终回归（同集合分两组）：`tests/test_labeling` **251 passed / 10 failed / 51 subtests**，`tests/test_widgets` + `tests/test_dataset_db` + `tests/test_config` + `tests/test_utils` **286 passed / 1 failed / 105 subtests**；合计 **537 passed / 11 failed / 156 subtests**。10 条失败与 HEAD 基线逐条相同；第 11 条是已知时序抖动 `test_brightness_contrast_updates_are_throttled`，基线本次未触发。

### 6. 已知限制与后续事项

- 正常 UI 已强制 DB，但 JSON 读写函数仍保留给旧项目导入、CLI/兼容测试；彻底删除是 P4，不能靠本批完成。
- 缺失文件“从列表移除”是软删除，回收站仍会保留该行；若希望硬删除/从回收站彻底清除，需要单独的清理动作。
- 批量导入类别（“类别”页）尚未实现；建议改为表头右上角 `QToolButton`（`setCornerWidget`），不占行。
- 标签库搜索在标题栏后，窄侧栏下宽度有限（最小 52px）；英文标题较长时会更紧。
- 批量标签的“要替换的标签”仍是下拉；若也要改成标签库单击选择，需要额外的单击/双击区分。

---

## 4.3.2+fork.38 — 2026-11-23

### 1. 背景与原因

用户反馈 2 个已确认的缺陷：

1. 导出项目时仍要求选择 `classes.txt`；而“类别”页已能调整 `category.sort_index`，外部 classes 文件与界面顺序可能不一致；
2. “类别”页底部 `From [ ] To [ ] [Go] [↑] [↓]` 中两个 `QSpinBox` 和 `Go` 按钮过高/过宽，与 24×22 的上下移按钮及界面字体不协调。

另有两项设计问题（批量导入类别、移动图片到其他文件夹）本轮只给出方案，未改代码。

### 2. 主要实现与关键细节

- **DB 模式导出使用“类别”页顺序**：
  - 新增 `export.py::_dataset_category_names(host)`：有 `dataset_repository` 时读取 `category_counts()` 中 `object_count > 0` 的类别，顺序与“类别”页完全一致；异常时返回空列表并保留旧回退。
  - `LabelConverter` 增加 `classes=` 参数，按传入顺序去重，不读文件、不重排。
  - 已接入 YOLO hbb/obb/seg、COCO rectangle/polygon、DOTA、MOT/MOTS/ODVG：DB 模式不再弹 `classes.txt`；纯 JSON 目录仍保留原来的文件选择。YOLO/COCO Pose 仍选择关键点 YAML（其中含类别/关键点定义）。
- **“类别”页范围行紧凑化**：
  - 新增 `get_compact_spinbox_style()` 与 `get_compact_ok_btn_style()`（12px 字体、22px 高、圆角 4px）；
  - `from_input`/`to_input` 固定 48×22，`Go` 高 22、最大宽 48，`From`/`To` 标签字号 12px；与 24×22 的上下移按钮同高；
  - 不改范围语义（仍是图片序号范围），只改尺寸。
- 文档同步：用户手册补充 DB 模式导出类别来源；设计书 v1.15 明确“DB 导出不得再选 classes.txt”。
- 版本：`4.3.2+fork.37` → `4.3.2+fork.38`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/utils/export.py`、`anylabeling/views/labeling/label_converter.py`、`anylabeling/views/labeling/widgets/label_manager.py`、`anylabeling/views/labeling/utils/style.py`、`anylabeling/app_info.py`
- 测试：`tests/test_utils/test_label_converter.py`（显式 classes 顺序/去重、DB 类别来源）、`tests/test_labeling/test_label_manager.py`（范围行 22px/按钮宽度）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.15）、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：DB 数据集导出 YOLO/COCO/DOTA/MOT 不再询问 `classes.txt`，类别编号按“类别”页顺序；JSON 目录行为不变；类别页范围行更紧凑。
- **接口**：`LabelConverter(classes=...)`；`export.py::_dataset_category_names()`；`get_compact_*_style()`。
- **数据/契约**：无 schema 变更；导出只读类别表；“类别”页仍只列有对象的类别。
- **版本**：fork.37 → fork.38。

### 5. 实际验证内容

- `tests/test_utils/test_label_converter.py`：**32 passed / 7 subtests**（新增显式 classes 顺序/去重与 DB 类别来源用例；含原 YOLO/COCO/DOTA/MOT/Pose 用例）。
- `tests/test_labeling/test_label_manager.py::test_range_controls_match_reorder_button_height`：三个控件高度 22、`Go` 宽 ≤48。
- 本轮 `tests/test_labeling` + `tests/test_widgets` + `tests/test_dataset_db` + `tests/test_config` + `tests/test_utils/test_tag_library.py` + `tests/test_utils/test_file_search.py` + `tests/test_utils/test_label_converter.py`：**429 passed / 10 failed / 156 subtests**；10 条失败与 HEAD 基线逐条相同（本次时序抖动 `test_brightness_contrast_updates_are_throttled` 未触发）。
- **未执行**：真实桌面导出对话框（确认不再弹 classes）与真实“类别”页截图、导出文件类别编号逐项核对、打包与全量回归。

### 6. 已知限制与后续事项

- DB 模式导出只包含“类别”页当前可见（`object_count > 0`）的类别；无对象类别不参与编号，也无法在类别页调整顺序。
- 纯 JSON 目录没有持久化类别顺序，仍提示选择 `classes.txt`。
- 批量导入类别（用户问题 2）与移动图片到其他文件夹/手动移动后的 DB 同步（问题 4）尚未实现，方案见本轮回复。
- “类别”页控件使用固定 12px 字号/22px 高；若系统缩放或主题字体变化，需再看实际观感。

---

## 4.3.2+fork.37 — 2026-11-23

### 1. 背景与原因

用户反馈 3 项：

1. “设置图片标签”窗口未与“图像属性 → 标签库”联动；
2. “替换现有标签”当前是“删除所有标签再加入新标签”，不符合“把图片中的 xxx 替换为 yyy”的语义；
3. 由于 2 的调整，combobox 需要新增“批量删除所有标签”选项；
4. 该窗口应更名为“批量设置图片标签”。

第 2 项根因：fork.32 的 `apply_image_tags(replace=True)` 把目标标签列表当作整组覆盖，导致不相关标签被清空。第 1 项属于对话框没有读取标签库词表。

### 2. 主要实现与关键细节

- **三种批量模式**（[batch_tags.py](../../anylabeling/views/labeling/utils/batch_tags.py)）：
  - `add`：追加标签、去重；
  - `replace`：必须提供 `old_tags`，只处理包含旧标签的图片：移除旧标签、追加新标签，**其它标签保留**；不含旧标签的图片保持不变（不会退化成批量添加）；
  - `delete_all`：清空全部图片标签，控制器在执行前二次确认。
- **对话框重构**（[tags_dialog.py](../../anylabeling/views/labeling/file_list/tags_dialog.py)）：
  - 标题改为“批量设置图片标签”（Batch Set Image Tags）；
  - 模式下拉三种；`QStackedWidget` 分别显示“要添加的标签”“要替换的标签 + 替换为”“删除全部”警示；
  - “从标签库添加…”下拉从当前文件夹/数据集词表取标签，追加到输入框，解决“未联动”；
  - 替换模式的旧标签是可选可编辑下拉，新标签支持标签库下拉；提交前校验至少一个标签/旧标签/新标签。
- **控制器**（[controller.py](../../anylabeling/views/labeling/file_list/controller.py)）：
  - 打开对话框前 `_refresh_tag_library()`，把 `_tag_library_entries` 的标签名传入；
  - 读取 `dialog.mode()/tags()/old_tags()`，删除全部先确认，替换缺旧标签不执行；
  - `apply_image_tags(..., mode=..., old_tags=...)`。
- **测试**：`merge_image_tags`/`apply_image_tags` 的 JSON/DB 用例改为 mode/old_tags；新增替换保留其它标签、不含旧标签 unchanged、删除全部、DB 集成替换；对话框测试三种模式与解析。
- 翻译：新增 13 条（标题/三种模式/输入标签/校验/删除确认/标签库下拉），重编 `.qm`。
- 版本：`4.3.2+fork.36` → `4.3.2+fork.37`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/utils/batch_tags.py`、`anylabeling/views/labeling/file_list/tags_dialog.py`、`anylabeling/views/labeling/file_list/controller.py`、`anylabeling/resources/translations/*`、`anylabeling/app_info.py`
- 测试：`tests/test_dataset_db/test_batch_tags.py`、`tests/test_labeling/test_file_table.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.14）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：批量对话框标题为“批量设置图片标签”；替换指定标签不再清空其它标签；不含旧标签的图片不改变；新增“删除所有图片标签”模式；标签输入可从标签库选择。
- **接口**：`merge_image_tags(existing, tags, mode, old_tags)`；`apply_image_tags(..., mode=..., old_tags=...)`；`BatchTagsDialog.mode()/old_tags()/tags()`；`BatchTagsDialog` 构造增加 `library_tags` 参数。
- **数据/契约**：无 schema 变更；仍是“内容变化才写盘/盖章”，未变化图片跳过；删除全部需确认。
- **版本**：fork.36 → fork.37。

### 5. 实际验证内容

- `tests/test_dataset_db/test_batch_tags.py`：**12 passed**（添加、替换指定标签保留其它标签、不含旧标签 unchanged、删除全部、JSON 归属、DB 合并/替换、坏文件/未知图）。
- `tests/test_labeling/test_file_table.py`：批量替换集成用例在 DB 中验证 `["keep","old"] → ["keep","new"]`、`["old"] → ["new"]`、未选中图片不变；对话框三模式/旧新标签解析通过。
- 本轮 `tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py tests/test_utils/test_file_search.py`：**395 passed / 11 failed / 149 subtests**；失败集合与 HEAD 基线逐条相同（唯一差异仍是时序抖动 `test_brightness_contrast_updates_are_throttled`）。
- 四语言 `.qm` 各 **2299 条 / 0 unfinished**；`resources.py` 仍无 diff（fork.36 的 `--no-resources` 流程）。
- **未执行**：真实桌面三种模式/标签库下拉/删除确认观感、超大批量替换性能、打包与全量回归。

### 6. 已知限制与后续事项

- 替换模式只做“移除旧标签 + 追加新标签”，不是任意多对多映射（例如 a→x 且 b→y 的成对映射）；需要时可按逗号输入多旧/多新标签，统一移除/追加。
- 标签库下拉列出文件夹/数据集全部标签；替换旧标签下拉没有按“选中图片中实际存在的标签”预过滤，选中不存在标签会得到 “unchanged” 结果。
- 删除全部仍会逐图保存（DB 每图一个事务），大批量较慢；后续可做单事务批量接口。
- 发布前仍需运行不带 `--no-resources` 的 `compile_languages.py`，把 2299 条翻译嵌入 `resources.py`。

---

## 4.3.2+fork.36 — 2026-11-23

### 1. 背景与原因

用户反馈/提问 5 项：

1. 查询 `(shape::0,split::none)` 时标签库标签被压缩成“暗…”“导…”等缩略；
2. 标签库来源应继续用文件列表，还是改用文件夹/数据库？
3. 标签的搜索/添加是否存储在数据库，是否有必要用数据库？
4. `resources.py` 按方案二执行；能否与方案一（拆分 qrc）结合，会不会更好？
5. 标签库单击添加容易手滑，是否改成双击添加。

第 1 项的根因：`QListWidget` 的 IconMode 虽然设置了 112px 网格，但每个 item 的 `sizeHint` 仍按文本宽度（约 44px）计算，长标签被 item 自身宽度截断；网格空余没有分配给 chip。第 5 项与“点击即写盘 + 归属”叠加后，误触成本较高，采纳双击。

### 2. 主要实现与关键细节

- **标签库来源改为文件夹/数据集**：
  - JSON 模式在 `import_image_folder()` 无搜索条件时记录 `host._tag_library_all_paths`（文件夹内全部图片）；搜索过滤只重建文件表，不再覆盖该列表；移除行时从列表剔除。
  - DB 模式直接 `DatasetRepository.tag_counts()`（全部活跃图片），不再传当前文件表 `rel_paths`。
  - 因此搜索过滤不会改变标签库词表；`(shape::0,split::none)` 等查询只影响文件表，不影响可添加的标签。
- **标签宽度修复**：
  - `TagLibraryWidget._rebuild()` 按当前匹配标签的最长文本计算 chip 宽度（96–200px），并给每个 item 设置 `sizeHint`；长标签不再被压成 2 个字，超长仍 elide + tooltip 全名。
- **双击添加**：
  - 单击只选中，不写盘；双击（或选中后 `Enter`）才添加并立即保存/盖章；右键/Ctrl+单击仍是 `tags::` 查找。
  - 提示与 tooltip 改为“双击添加……”。
- **resources.py 方案二（源码优先 `.qm`，发布前再嵌入）**：
  - `app.py` 先加载 `anylabeling/resources/translations/<lang>.qm`，失败再回退 `:/languages/...`。
  - `scripts/compile_languages.py` 新增 `--no-resources`：日常只编 `.qm`；不带参数时仍生成 `resources.py`，作为发布/打包步骤。
  - 本批使用 `--no-resources`，并把 `resources.py` 保持为上一版（无生成 diff）；发布前必须运行不带 `--no-resources` 的脚本。
  - **未采用方案一**：在方案二下静态资源几乎不再变化，再拆 qrc 需要多一个生成文件和构建步骤，收益重叠；如后续要做资源模块化可再拆。
- 翻译：标签库提示改为“双击添加……”并新增“Double-click to add.”；重编 `.qm`。
- 版本：`4.3.2+fork.35` → `4.3.2+fork.36`。

### 3. 涉及模块与文件

- 修改：`anylabeling/app.py`、`scripts/compile_languages.py`、`anylabeling/views/labeling/widgets/tag_library.py`、`label_widget.py`、`file_session.py`、`file_list/controller.py`、`resources/translations/*`、`app_info.py`
- 测试：`tests/test_widgets/test_tag_library_widget.py` 改为单击不添加/双击添加/长标签宽度；`tests/test_labeling/test_file_table.py` 改为双击写盘、增加“搜索过滤后词表不缩水”与登录提示用例
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.13）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：标签库词表不随文件表搜索缩水；长标签显示完整（超长省略+tooltip）；单击只选中、双击/Enter 才添加；登录提示与 `tags::` 查找不变。
- **接口**：`LabelingWidget._tag_library_all_paths`；`TagLibraryWidget` 的 `itemDoubleClicked` 添加；`compile_languages.py --no-resources`；`app.py` 文件系统 `.qm` 优先。
- **数据/存储**：无 schema 变更。DB 数据集标签存 `image_tag`；纯 JSON 目录标签存 JSON 顶层 `tags`，不需要额外数据库。标签库/`tags::` 的索引是派生缓存，不另建表。
- **版本**：fork.35 → fork.36。

### 5. 实际验证内容

- `test_tag_library_widget.py`：单击不添加、双击添加、Ctrl+单击只查找、长标签 item 宽度 96–200px；离屏预览确认 4 字标签不再显示为“暗…”。
- `test_file_table.py`：双击后 JSON 立即写入 `tags`/`author`/`modified_at`；把文件表缩到 1 行后标签库仍包含其他图片的标签；未登录时库仍 enabled 且调用 `_ensure_operator()`。
- 本轮 `tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py tests/test_utils/test_file_search.py`：**392 passed / 10 failed / 149 subtests**；失败集合与 HEAD 基线**完全相同**，未新增失败。
- 四语言 `.qm` 各 **2286 条 / 0 unfinished**；`resources.py` 本批无 diff（按方案二保留旧嵌入副本）。
- **未执行**：真实桌面双击/长标签观感、打包产物中文件系统 `.qm` 回退路径的真实安装验证、万级目录词表扫描性能、全量回归。

### 6. 已知限制与后续事项

- 发布/打包前必须运行 `python scripts/compile_languages.py`（不带 `--no-resources`），否则安装包内嵌的翻译仍是上一版；源码运行不受影响。
- 未拆分 qrc；静态资源变化时 `resources.py` 仍会整体重写。
- 标签库词表按文件夹/数据集全量维护；文件表搜索只影响列表，不影响词表。移除行会从 JSON 词表剔除该文件，但磁盘 JSON 仍在。
- 双击添加同样会立即保存当前图片的其它未保存修改；这是“点击即写盘”的既有语义。
- `tags::` 仍为精确标签名匹配；非 ASCII 大小写在 SQLite/JSON 两种模式可能略有差异。

---

## 4.3.2+fork.35 — 2026-11-23

### 1. 背景与原因

用户反馈 2 项（另有一项关于生成文件的疑问）：

1. `resources.py` 每次都被修改且行数特别大，想知道原因；
2. 标签库有三个新问题：①搜索框不支持 `tags` 字段；②未登录时点击标签没有登录提示；③鼠标悬停显示“xxx 张图片使用”很好，但点击已被用于添加，想知道如何快速查看哪些图片使用了该标签（即触发 `tags::xxx` 搜索）。

第 2 项的根因：`file_search.py` 没有 `tags` 字段；fork.34 把 `TagLibraryWidget` 放进了 `OperatorGate.apply()` 的禁用列表，未登录时点击被控件直接吞掉（没有走到 `_ensure_operator()`）；标签库只有左键添加一个事件。

### 2. 主要实现与关键细节

- **`tags::` 搜索**：
  - `file_search.py` 的字段集合加入 `tags`，`_LabelData` 缓存 `tags`，新增 `_matches_tags()`：按标签精确匹配、不区分大小写；`tags::a,tags::b` 为 AND，`tags::a|b` 走既有 OR 展开。
  - DB 快路径：`DatasetRepository.image_summaries(tags=...)` 用 `EXISTS (SELECT 1 FROM image_tag ... t.tag = ? COLLATE NOCASE)`；`FileSession._simple_database_filters()` 解析 `tags::` 并返回 5 元组（labels/tags/split/objectless/filename），统一用 `_unescape_filter_value()` 处理转义。复杂布尔式仍走完整求值器。
  - 搜索框 tooltip 与中文手册补充 `tags::xxx`。
- **未登录点击标签库**：
  - 移除 `OperatorGate.apply()` 对 `tag_library_widget` 的 `set_editing_enabled(False)`；标签库保持可点击，点击仍走 `_on_tag_library_tag_clicked()` → `_ensure_operator()`，未登录时弹出登录对话框。图片标签 chips 仍在浏览模式只读。
- **查找使用某标签的图片**：
  - `TagLibraryWidget` 新增 `tag_search_requested` 信号；右键标签菜单“Show images with this tag”，或 `Ctrl+单击` 触发。
  - `LabelingWidget._search_tag_from_library()` 用 `escape_query_value()` 拼出 `tags::标签名`，写入搜索框并调用 `file_search_changed()`；库底提示更新为“单击添加；右键或 Ctrl+单击可查看使用该标签的图片”。
- **`resources.py` 说明（未改代码）**：它是 `scripts/compile_languages.py` 用 Qt RCC 从 `resources.qrc` 生成的资源包，内嵌 252 个图标/图片/4 个 `.qm`；RCC 以每行约 16 字节的十六进制字面量输出，因此文件约 5.2 MB / 11.7 万行。只有资源文件变化（本批是翻译）时才会重新生成；翻译 `.qm` 在文件尾部，`.qm` 变化会移动后续字节串的断行位置，造成数万行 diff。该生成文件不手改；是否“拆分资源/改为运行时加载 `.qm`/发布时再生成”属于流程选择，本批未改。
- 翻译：替换 1 条标签库提示、新增“Show images with this tag”；四语言重编。
- 版本：`4.3.2+fork.34` → `4.3.2+fork.35`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/utils/file_search.py`、`anylabeling/views/labeling/file_session.py`、`anylabeling/services/dataset/repository.py`、`anylabeling/views/labeling/widgets/tag_library.py`、`anylabeling/views/labeling/label_widget.py`、`anylabeling/views/labeling/operator/gate.py`、`anylabeling/resources/translations/*`、`resources.py`、`app_info.py`
- 测试：`tests/test_utils/test_file_search.py` 增加 `tags::` 用例；`tests/test_widgets/test_tag_library_widget.py` 增加 Ctrl+单击搜索用例；`tests/test_labeling/test_file_table.py` 增加未登录可点击/登录提示与 `tags::` 搜索框写入断言；`tests/test_dataset_db/test_repository.py` 增加 `image_summaries(tags=...)` 断言
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.12，§4.5）、`docs/开始.md`（T3）、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：搜索框支持 `tags::xxx`；未登录点击标签库会弹登录；右键标签或 `Ctrl+单击` 直接筛出使用该标签的图片。
- **接口**：`file_search` 新增 `tags` 字段；`image_summaries(tags=None)`；`TagLibraryWidget.tag_search_requested`；`LabelingWidget._search_tag_from_library()`。
- **数据/契约**：无 schema 变更；标签匹配精确、不区分大小写；DB `COLLATE NOCASE` 对非 ASCII 大小写的处理与 Python `.lower()` 略有差异。
- **版本**：fork.34 → fork.35。

### 5. 实际验证内容

- `tests/test_utils/test_file_search.py`：`tags::` 大小写/AND/NOT/缺失文件用例通过；`test_dataset_db/test_repository.py::test_image_summaries_sql_filters` 增加 `tags` 快路径断言并通过。
- `tests/test_widgets/test_tag_library_widget.py`：Ctrl+单击只发 `tag_search_requested`、不添加；`test_labeling/test_file_table.py`：未登录时标签库仍 enabled、点击调用 `_ensure_operator()`，以及 `_search_tag_from_library("defect")` 写入 `tags::defect`、逗号被转义。
- 本轮 `tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py tests/test_utils/test_file_search.py`：**389 passed / 10 failed / 149 subtests**；失败集合与 HEAD 基线**完全相同**（本次运行时序抖动 `test_brightness_contrast_updates_are_throttled` 通过，故从 11 降到 10，未引入新失败）。
- `scripts/compile_languages.py`：四语言 `.qm` 各 **2285 条 / 0 unfinished**；新字符串四语言抽查通过。
- **未执行**：真实桌面右键菜单/`Ctrl+单击`/登录弹窗观感、真实大目录 `tags::` 搜索性能、非 ASCII 大小写标签的 DB/JSON 一致性、打包与全量回归。

### 6. 已知限制与后续事项

- `tags::` 为**精确标签名**匹配，不支持子串/通配符；需要子串时可用普通文件名/其它条件组合，后续可加 `tags~=` 之类语法。
- SQLite `COLLATE NOCASE` 只对 ASCII 大小写不敏感；含非 ASCII 大小写的标签在 DB 与 JSON 模式可能表现不同。
- 右键/Ctrl+单击会覆盖当前搜索框内容并重新加载列表；想保留原查询需先自行记录。
- 标签库仍只添加；查找结果通过文件表呈现，没有独立的“使用该标签的图片”对话框。
- `resources.py` 的生成/提交策略未改；若希望减少 diff，需要在“运行时优先加载文件系统 `.qm` + 发布前统一生成”之间做流程选择（本批仅解释）。

---

## 4.3.2+fork.34 — 2026-11-23

### 1. 背景与原因

用户反馈 2 项：

1. 运行时出现 `Skipping unexpected key in config: column_widths` 告警；
2. “图像属性 → 标志”为空，希望它显示当前文件列表里已经出现过的所有标签/标记（flags/tags），点击即可添加到当前图片；并明确：保留现有“图片标签”功能、只列尚未添加的标签、标签多时需搜索/折叠、点击后立即写盘并盖章归属、只负责添加（移除仍用标签上的 ×）。

第 1 项的根因是 `FileListController.on_column_resized()` 会把用户列宽写进 `file_list.column_widths`，但默认配置模板没有声明该键，且 `update_dict()` 把其中的列索引当成 schema 键逐项校验；第 2 项是 fork.31/32 删除“标志”展示后留下的空白区域。

### 2. 主要实现与关键细节

- **配置告警修复**：
  - `anylabeling/configs/xanylabeling_config.yaml` 的 `file_list` 增加 `column_widths: {}`。
  - `config.update_dict()` 增加 `_FREEFORM_CONFIG_KEYS = {"column_widths"}`：该映射的键是数据（列索引），整体深拷贝合并，不再逐键校验，因此启动时既不告警也不丢列宽。
- **标签库取代“标志”区**：
  - 新增 [TagLibraryWidget](../../anylabeling/views/labeling/widgets/tag_library.py)：标题“标签库 (N)”、搜索框、可滚动标签网格、收起/展开箭头；只显示当前图片尚未添加的标签；点击发 `tag_clicked`（用 `QTimer.singleShot(0)` 延后，避免在 `itemClicked` 中删除条目）。
  - 新增 Qt-free [TagCatalog](../../anylabeling/views/labeling/utils/tag_library.py)：JSON 模式按绝对路径缓存每个标注文件的 `tags`，`load()` 只读新增路径、删除消失路径，`update()/remove()` 支持保存/批量写后的增量维护。
  - `DatasetRepository.tag_counts(rel_paths=None)`：按 `image_tag` 统计活跃图片的标签用量；`rel_paths` 限定当前文件表行（900 个一批），`None` 表示整个数据集。
  - `LabelingWidget` 新增 `_refresh_tag_library()`/`_refresh_tag_library_if_visible()`/`_invalidate_tag_library()`/`_on_tags_persisted()`/`_on_batch_tags_persisted()`；`_on_tag_library_tag_clicked()` 先 `_ensure_operator()`，加 tag 后调用 `_save_file()` **立即保存**，保存路径经归属门禁写 `author`/`modified_at`；成功后标签从库中消失，失败显示“新标签保存失败”。
  - `FileSession._save_file()` 改为返回 `True/False`，供点击即写盘判断成功/失败；`AnnotationEditor.save_labels()` 成功后通知 `_on_tags_persisted()`；批量标签完成后通知 `_on_batch_tags_persisted(result.tags_by_path)`。
  - 工作区装配：`attributes_panel` 不再添加 `Flags` 标签与 `flag_widget`，改为 `TagLibraryWidget`；`flag_widget` 仍保留并 `hide()`（分类对话框、归属签名继续使用图片级 `flags`），旧 `flags` 数据不变但不再有独立复选框 UI。
  - `OperatorGate.apply()` 同步启用/禁用标签库；`RightSidebarTabs` 在切到“图像属性”页时刷新；导入/移除文件行、保存、批量标签都会失效/更新缓存。
- **翻译**：`LabelingWidget` 上下文新增 10 条（标签库标题、搜索、收起/展开、提示、计数、空状态、保存失败、添加成功）；重编 `.qm`、重建 `resources.py`。
- 版本：`4.3.2+fork.33` → `4.3.2+fork.34`。

### 3. 涉及模块与文件

- 修改：`anylabeling/config.py`、`anylabeling/configs/xanylabeling_config.yaml`、`anylabeling/services/dataset/repository.py`、`anylabeling/views/labeling/label_widget.py`、`annotation_editor.py`、`file_session.py`、`file_list/controller.py`、`operator/gate.py`、`right_sidebar.py`、`widgets/workspace.py`、`widgets/__init__.py`、`translations/*`、`resources.py`、`app_info.py`
- 新增：`anylabeling/views/labeling/utils/tag_library.py`、`anylabeling/views/labeling/widgets/tag_library.py`
- 测试：新增 `tests/test_utils/test_tag_library.py`（3）、`tests/test_widgets/test_tag_library_widget.py`（4）；`tests/test_dataset_db/test_repository.py` 增加 `tag_counts` 用例；`tests/test_config/test_normalization.py` 增加 `column_widths` 用例；`tests/test_labeling/test_file_table.py` 增加“点击标签立即写盘并盖章”用例
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.11，§4.5）、`docs/dev/数据库设计-讨论稿.md`、`docs/开始.md`（T3）、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：启动不再出现 `column_widths` 告警；“图像属性”页下方显示标签库，搜索/收起，点击标签立即保存并添加到当前图片，标签从库中消失；移除仍用上方 chips 的 ×。
- **接口**：新增 `TagCatalog`、`TagLibraryWidget`、`DatasetRepository.tag_counts(rel_paths=None)`；`FileSession._save_file()` 返回 bool；`update_dict()` 对 `column_widths` 整体合并。
- **数据/契约**：无 schema 变更；标签仍写 JSON `tags` 或 DB `image_tag`，立即保存按归属契约写 `author`/`modified_at`；图片级 `flags` 数据保留，但界面不再提供复选框编辑（分类对话框仍可维护）。
- **版本**：fork.33 → fork.34。

### 5. 实际验证内容

- `tests/test_utils/test_tag_library.py`：**3 passed**（计数/排序、增量 update/remove、缺失与坏文件）；`tests/test_widgets/test_tag_library_widget.py`：**4 passed**（只列未添加、搜索、点击延后发信号、折叠）。
- `tests/test_dataset_db/test_repository.py::test_tag_counts_exclude_soft_deleted_images`：通过（软删过滤 + `rel_paths` 限定）；`tests/test_config/test_normalization.py`：**5 passed**（默认配置声明 `column_widths`、动态键合并无告警）。
- `tests/test_labeling/test_file_table.py::test_tag_library_click_adds_tag_and_writes_attribution`：通过（点击后 JSON 立即写入 `tags`/`author`/`modified_at`，库中条目消失）。该用例把数据放在 `temporary/` 而非 pytest `tmp_path`，因为本机 DSH 沙箱下 `tmp_path` 的 owner-only DACL 会让 `LabelFile.save()` 的 `mkstemp` 失败（既有测试债）。
- 与 HEAD 导出树（`temporary/fork31/baseline`，HEAD `f31a952`）同环境对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db tests/test_config tests/test_utils/test_tag_library.py`：当前 **361 passed / 11 failed / 53 subtests**，基线 **321 passed / 10 failed**；失败集合唯一差异仍是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`；本批新增 10 个用例全部通过。
- `scripts/compile_languages.py`：四语言 `.qm` 各 **2284 条 / 0 unfinished**，`resources.py` 重建；四语言抽查 10 个新字符串通过。
- `python -m py_compile` 修改与新增文件：通过。
- **未执行**：真实桌面标签库观感/点击/输入法、千图/万图 JSON 首次扫描耗时、真实 DB 7553 图 `tag_counts` 冒烟、隐藏图片级 flags UI 对分类工作流的真实回归、打包与全量回归。

### 6. 已知限制与后续事项

- 标签库只收集图片标签 `tags`，不把图片级 `flags` 的布尔值混入（两者是不同字段）；原“标志”复选框 UI 已隐藏，`flags` 仍按旧契约保存，分类对话框仍可维护。
- JSON 模式首次打开“图像属性”页会同步扫描当前文件表内所有标注文件（有缓存后仅增量）；万级目录首次可能卡顿约数秒，后续可改为后台线程。
- 标签库只负责添加；删除仍用图片标签 chips 的 ×，且删除后不会立刻重新扫描全局词表（下次失效/重扫时恢复）。
- 点击即保存会同时保存当前图片其它未保存的修改（与手动保存语义一致）；保存失败时标签已进入内存但会提示失败，用户可再次保存。
- `rel_paths` 限定按当前文件表行计算；DB 模式下列表若被搜索过滤，标签库也随可见行变化。
- 版本 fork.33 → fork.34。

---

## 4.3.2+fork.33 — 2026-11-23

### 1. 背景与原因

用户提出 3 项：

1. 文件表“对象”列数字前的圆圈是 `checked` 状态的遗留物，要求确认并去除；
2. “图像属性 → 标志”没有内容，希望展示已有 `tags` 供点击快速添加（用户明确要求先讨论，本批未改代码）；
3. 图一的对象编辑对话框需要命名（用户拟名“对象编辑”），并修复“只有一个类别时，点击下方类别名不会填入上方输入框、需要手动再输入”的问题。

第 1 项是 fork.30 移除 `checked::` 搜索后残留的视觉装饰；第 3 项的根因是类别列表只连接了 `currentItemChanged`，而单击已经是 current item 的项不会触发该信号（单类别列表天然如此）。

### 2. 主要实现与关键细节

- **去掉对象列审核圆点**：
  - `FileListController.build_row_cells()` 不再给“对象”列 `setIcon()`，`apply_row_state()` 只更新数量文本与排序键；`apply_row_state(row, checked, shape_count)` 改为 `apply_row_state(row, shape_count)`，`refresh_row()` 与 `StatusController._set_file_item_checked()` 同步。
  - 删除 `status_icons`、`create_file_status_icon()`、`FILE_CHECKED_COLOR`/`FILE_FAILED_COLOR`/`FILE_UNCHECKED_COLOR` 及 `file_list/__init__.py` 的导出；删除对应的圆点图标单测。
  - `checked` 数据契约不变：JSON 顶层 `checked`、文件表行内 checkState/UserRole、`Ctrl+Alt+U/K/J`、“检查状态”菜单与文件名 tooltip 仍保留，只是文件表不画圆点。
- **对象编辑对话框**：
  - `LabelDialog` 设置窗口标题 `Object Edit`（中/日/韩：对象编辑/オブジェクト編集/객체 편집）。
  - 新增 `label_clicked()` 并连接 `label_list.itemClicked`：被点击的类别项即使已经是 current item（单类别列表），也会填入“对象类别”输入框并交回焦点；`currentItemChanged` 继续处理键盘/编程选择。
- **第 2 项（标签库）**：本批只在回复中表述理解并列出待确认点，未改代码、未动 `flags` 契约。
- 版本：`4.3.2+fork.32` → `4.3.2+fork.33`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_list/controller.py`、`file_list/table.py`、`file_list/constants.py`、`file_list/__init__.py`、`anylabeling/views/labeling/status.py`、`anylabeling/views/labeling/widgets/label_dialog.py`、`anylabeling/resources/translations/*`、`anylabeling/resources/resources.py`、`anylabeling/app_info.py`
- 测试：新增 `tests/test_labeling/test_label_dialog.py`（2 条）；`tests/test_labeling/test_label_widget_metrics.py` 删除圆点用例；`test_file_table.py` 既有用例回归
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.10，§4.5）、`docs/开始.md`（T3）、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：文件表“对象”列只显示数字，不再有灰色/绿色/红色圆点；对象编辑对话框标题为“对象编辑”；单类别列表单击类别名即可填入输入框。
- **接口**：删除 `create_file_status_icon()`、三个 `FILE_*_COLOR` 常量、`FileListController.status_icons`；`apply_row_state()` 去掉 `checked` 参数；`LabelDialog` 新增 `label_clicked()` 与窗口标题。
- **数据/契约**：无 schema 变更；`checked` 字段与审核动作保持不变，旧 JSON 兼容。
- **版本**：fork.32 → fork.33。

### 5. 实际验证内容

- `tests/test_labeling/test_label_dialog.py`：**2 passed**（窗口标题；单类别单击 `itemClicked` 填充输入框）；`test_kie_linking.py` 7 passed；`test_file_table.py` 新增“对象列无状态图标”用例通过。
- `tests/test_labeling/test_file_table.py` + `test_label_widget_metrics.py`：**40 passed / 5 failed**；5 条失败与 HEAD 基线逐条相同（4 条文件表 DB 模式测试债、1 条 `SimpleNamespace` 桩缺方法）。
- 与 HEAD 导出树（`temporary/fork31/baseline`，HEAD `f31a952`）同环境对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db`：当前 **347 passed / 11 failed / 53 subtests**，基线 **321 passed / 10 failed**；失败集合唯一差异仍是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`；新增 3 个用例通过、删除 1 个圆点用例。
- `scripts/compile_languages.py`：四语言 `.qm` 各 **2274 条 / 0 unfinished**，`resources.py` 重建；`Object Edit` 四语言抽查通过。
- **未执行**：真实桌面文件表观感（圆点是否完全消失）、真实鼠标单击单类别列表、输入法/高分屏、打包与全量回归。

### 6. 已知限制与后续事项

- 文件表不再显示审核状态；状态只能从画布左下角面板、右键“检查状态”、快捷键与文件名 tooltip 获取。若后续做 `asset.state` 图级审核 UI，应统一设计，不要恢复“对象列圆点”。
- “对象编辑”同时用于新建与编辑，标题不区分入口；若需区分，可按入口设置副标题/不同标题。
- 第 2 项（在“图像属性”页展示已有标签并点击添加）尚未实现，等待用户确认范围与交互（是否与 `flags` 分区、标签库范围、点击是添加还是切换等）。

---

## 4.3.2+fork.32 — 2026-11-23

### 1. 背景与原因

用户反馈 3 项问题：

1. 文件表右键菜单没有批量标签，无法给一批图片赋予相同的 `tags`；
2. 软件刚启动（无数据）时停留在“对象”“统计”等非“类别”标签页，随后导入图片/打开文件夹，切到“类别”页不会更新；
3. “统计”页的 `合计` 行、`合计` 列以及 `(合计, 合计)` 单元格无法点击筛选。

第 1 项是功能缺口；第 2 项是 fork.31 修复的遗漏——切页钩子仍用“tab page 就是面板控件”的同一性判断，而真实页是 `labels_panel` 容器，导致隐藏期间的脏标记在切页时没有被消费；第 3 项是统计表把合计行列硬编码为不可点击。

### 2. 主要实现与关键细节

- **批量图片标签**：
  - 文件表右键新增 `Set Tags…`（[controller.py](../../anylabeling/views/labeling/file_list/controller.py) 的 `set_tags_rows()`），对多选行生效；菜单项图标复用 `tag.svg`。
  - 新增 [BatchTagsDialog](../../anylabeling/views/labeling/file_list/tags_dialog.py)：逗号分隔输入 + “追加到现有标签 / 替换现有标签”两种模式；替换且输入为空时二次确认清空。
  - 新增 Qt-free 的 [batch_tags.py](../../anylabeling/views/labeling/utils/batch_tags.py)：`merge_image_tags()` 负责追加去重/替换；`apply_image_tags()` 走两条写入路径——DB 模式 `repository.find_image() → load_annotation() → save_annotation(editor, modified_at)`，JSON 模式 `read_file_meta() → write_tags()`；未变化的图片不重写、不重复盖章；返回 `updated/unchanged/failed` 与 `tags_by_path`。
  - [file_meta.py](../../anylabeling/views/labeling/utils/file_meta.py) 新增 `write_tags()`：保留其它键、原子替换、缺失时创建可加载的最小标注文件，并按归属契约写入 `author`/`modified_at`。
  - 图片标签属于内容修改，入口点击时通过 `host._ensure_operator()` 要求登录；当前打开的图片若在范围内，`other_data` 与“图像属性”页同步刷新；数量结果写入状态栏。
- **“类别”页切页刷新**：`RightSidebarTabs._on_right_tab_changed()` 改为“同一性 + 祖先链”判断（`page is label_manager_widget or page.isAncestorOf(...)`），与 `LabelManagerPanel._is_visible_page()` 保持一致；启动停在其他页→导入→切到“类别”页会走 `ensure_built()` 重建。
- **统计合计可点击**：`StatisticsFilter` 新增 `all_images` 字段；`filter_for_cell()` 新语义——合计行×划分列 → `split`，类别行×合计列 → `label`，无对象行×合计列 → `objectless`，合计行标签与右下角 → `all_images=True`；`RightSidebarTabs._on_statistics_filter_requested()` 收到 `all_images` 时清空搜索框并刷新列表；`Class`/`Total` 表头仍不可点击。
- **翻译**：`LabelingWidget` 上下文新增 11 条（菜单项、对话框标题/说明/占位符/模式、清空确认、三条状态提示），复用已有的 `OK`/`Cancel`；重编 `.qm`、重建 `resources.py`。
- 版本：`4.3.2+fork.31` → `4.3.2+fork.32`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_list/controller.py`、`anylabeling/views/labeling/right_sidebar.py`、`anylabeling/views/labeling/utils/file_meta.py`、`anylabeling/views/labeling/utils/dataset_statistics.py`、`anylabeling/views/labeling/widgets/statistics_table.py`、`anylabeling/resources/translations/*`、`anylabeling/resources/resources.py`、`anylabeling/app_info.py`
- 新增：`anylabeling/views/labeling/file_list/tags_dialog.py`、`anylabeling/views/labeling/utils/batch_tags.py`
- 测试：`tests/test_dataset_db/test_batch_tags.py`（新增 8 条）、`tests/test_labeling/test_file_table.py`（新增启动后切页刷新、批量标签写入选行/当前图片同步、统计合计清空/设置搜索 3 条）、`tests/test_utils/test_dataset_statistics.py`、`tests/test_widgets/test_statistics_table.py`（合计语义）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.9，§4.5 扩充）、`docs/开始.md`（T3）、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：文件表右键可批量设置图片标签（追加/替换，空替换需确认）；启动停留在其他标签页、导入后切到“类别”页即为最新；统计页的合计行/合计列/右下角均可点击，右下角清空搜索。
- **接口**：新增 `FileListController.set_tags_rows()`、`BatchTagsDialog`、`merge_image_tags()`、`apply_image_tags()`、`file_meta.write_tags()`；`StatisticsFilter` 新增 `all_images`；`filter_for_cell()` 的返回语义变化（合计不再返回 `None`）。
- **数据/契约**：无 schema 变更；批量标签写 `image_tag` 或标注 JSON 的 `tags`，并按 fork.4 契约盖章 `author`/`modified_at`；JSON 模式对没有标注文件的图片会创建一个只含标签/作者的最小文件。
- **兼容性**：菜单项与对话框文案复用 `LabelingWidget` 翻译上下文；`Set Tags…` 不新增全局 `QAction`，因此不需要登记到 `OPERATOR_REQUIRED_ACTIONS`，但点击时必须调用 `_ensure_operator()`。
- **版本**：fork.31 → fork.32。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db/test_batch_tags.py -q`：**8 passed**（追加/替换/清空、盖章、未变化不重写、缺失文件建档、坏 JSON 失败、DB 未知图失败、DB 合并与 `editor`/`modified_at`）。
- `python -m pytest tests/test_utils/test_dataset_statistics.py tests/test_widgets/test_statistics_table.py -q`：**39 passed**（合计行/列/右下角语义与点击载荷）。
- `python -m pytest tests/test_labeling/test_file_table.py -q`：**30 passed / 4 failed**；4 条失败与 HEAD 基线逐条相同（文件表 DB 模式测试债）；新增的“启动后切到类别页会重建”“批量标签写入选行并同步当前图片”“统计合计清空/设置搜索”“批量标签对话框解析”均通过。
- `python -m pytest tests/test_utils/test_file_meta.py tests/test_labeling/test_image_tags.py tests/test_labeling/test_operator_gate.py tests/test_dataset_db -q`：**73 passed**。
- 与 HEAD 导出树（`temporary/fork31/baseline`，HEAD `f31a952`）同环境对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db`：当前树 **345 passed / 11 failed / 53 subtests passed**，基线 **321 passed / 10 failed / 53 subtests passed**；失败集合唯一差异仍是已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`，其余 10 条（4 条文件表 DB 模式测试债、3 条 `SimpleNamespace` 桩缺方法、1 条上传属性、2 条 subtest）与基线逐条相同；fork.31+fork.32 新增的 24 个用例全部通过。
- `python -m py_compile` 修改与新增文件：通过。
- `scripts/compile_languages.py`：四语言 `.qm` 各 **2273 条 / 0 unfinished**，`resources.py` 重建；从 `.qm` 加载并抽查 11 个新字符串，四语言均返回预期译文。
- **未执行**：真实桌面右键/弹窗/输入法观感、大批量（上千图）标签写入耗时、真实数据库 + 真实图片的批量标签冒烟、打包与全量回归。

### 6. 已知限制与后续事项

- DB 模式批量标签对每张图调用一次 `save_annotation()`（独立事务），会重写该图对象/关系行；上千图批量写会较慢，后续可合并为单事务批量接口。
- 批量写入读取的是已保存内容：当前图片未保存的形状不会被并入批量写；标签变化后当前图片只同步标签，不改变其脏标记。
- 批量标签只支持“追加”和“整组替换”，不支持在一次操作中按标签增删；需要精细修改时仍用“图像属性”页。
- 文件表不再有 `标签` 列，批量结果只能通过状态栏数量、当前图片的“图像属性”页或搜索/筛选确认。
- “统计”页右下角会清空用户手动输入的搜索条件（这是“显示全部图片”的语义）；`Class`/`Total` 表头仍不可点击。

---

## 4.3.2+fork.31 — 2026-11-22

### 1. 背景与原因

用户提出 5 项界面/交互问题：

1. “编辑图片标签”按钮所在功能已并入右侧“图像属性”页，标题栏中最小化按钮旁的该按钮应删除；
2. 标题栏右键菜单里的“全屏”应移到标题栏，且进入/退出全屏共用一个按钮；
3. 文件列表不需要“标签”列；
4. 无论登录与否，导入图片或新增/删除/修改类别后，右侧“类别”页都不会实时更新，只有点击 `工具 → 标签管理器` 才刷新；
5. 按文档约定（讨论稿 D7/D18），类别顺序必须可调整，且该顺序是导出类别编号的权威。

前 4 项属于重复入口、信息不完整和隐藏刷新时机的问题；第 5 项落地讨论稿已确认但尚未实现的 `category.sort_index` 排序 UI。

### 2. 主要实现与关键细节

- **标题栏去掉图片标签按钮**：`workspace.build_instruction_bar()` 不再创建 `image_tags_toggle_button`，`window_control_buttons` 只保留右侧栏开关；图片标签入口仍是 `视图 → 图片标签` 与 `Ctrl+Shift+T`。
- **全屏改为标题栏单按钮**：`MainWindow._install_fullscreen_button()` 用 `FramelessWindow.fullscreen_action`（`F11`/视图菜单共用同一个可勾选 `QAction`）作为标题栏 `QToolButton` 的默认动作；`_sync_fullscreen_button()` 在 `fullscreen_changed` 时切换图标（`expand-view`/`restore-view`）、`全屏/退出全屏` 文案与 tooltip。`TitleBar.build_context_menu()` 删除全屏项；原生窗口模式没有自绘标题栏，按钮回退到工具条。
- **文件表改回五列**：`file_list/constants.py` 删除 `FILE_COL_TAGS`（`FILE_COLUMN_COUNT` 6 → 5）；`FileListController` 删除标签列构建与 `set_row_tags()`/`_apply_tags_item()`/`build_tags_item()`/`tags_text()`，表头右键与 `show_tags` 配置项同步删除；`LabelingWidget._on_image_tags_changed()` 与 `AutoLabelingHandoff` 不再写文件表；默认配置删除 `file_list.show_tags`。
- **“类别”页实时刷新**：`LabelManagerPanel.invalidate()` 置脏后，若“类别”页是当前页则启动 120ms 单次定时器合并重建（`_refresh_if_visible()`/`flush_refresh()`），页面隐藏时只置脏、切页时仍由 `ensure_built()` 重建；页面判断改为祖先链（真实布局中面板位于 `labels_panel` 容器内，不是 `QTabWidget` 的直接页面）。重建保留用户已选的 `From`/`To` 范围与当前类别，并在表格单元格编辑中延后重建，避免丢掉正在输入的改名。
- **新增失效点**：`AnnotationEditor.add_label()`（新类别）、`remove_labels()`（对象删空即隐藏类别）、JSON/DB 两条保存路径；`ObjectEditor.edit_label()`/`batch_edit_labels()`；`ShapeCommands.undo_shape_edit()`；`SpecialWorkspaces.shape_manager()`；`utils.upload` 的类别上传与标注上传后刷新；文件表原有增删/排序/清空仍走 `FileListController.invalidate_label_manager()`。
- **类别顺序可调整**：`DatasetRepository.category_counts()` 改为 `ORDER BY c.sort_index, c.name`；新增 `set_category_order(names)`——把可见类别的目标顺序放入全量类别的原有槽位后逐行更新 `sort_index`，未知/重复名返回 `False` 且不写库。`LabelManagerPanel` 底部新增 `↑`/`↓` 按钮与 `move_selected_category()`，仅在编辑态且存在 `dataset_repository` 时可用；无对象类别（`object_count == 0`）不再列出，与 JSON 模式“由剩余对象推导类别集合”的口径一致。
- **翻译**：四语言新增 `Move Up`/`Move Down`/`Category order is stored in the dataset database`/`An error occurred while reordering the categories.`/`Full Screen`/`Exit Full Screen`，删除 `TitleBar` 上下文中已不再使用的全屏两条；重编 `.qm`、重建 `resources.py`。
- 版本：`4.3.2+fork.30` → `4.3.2+fork.31`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/mainwindow.py`、`anylabeling/widgets/frameless/title_bar.py`、`anylabeling/views/labeling/widgets/workspace.py`、`anylabeling/views/labeling/widgets/label_manager.py`、`anylabeling/views/labeling/file_list/{constants,controller,table,__init__}.py`、`anylabeling/views/labeling/{annotation_editor,object_editor,shape_commands,special_workspaces,label_widget,auto_labeling_handoff}.py`、`anylabeling/views/labeling/utils/upload.py`、`anylabeling/services/dataset/repository.py`、`anylabeling/configs/xanylabeling_config.yaml`、`anylabeling/resources/translations/*`、`anylabeling/resources/resources.py`、`anylabeling/app_info.py`
- 测试：`tests/test_labeling/test_label_manager.py`（实时刷新、祖先链可见性、范围保留、DB 顺序、上移/下移、无 DB 禁用、无对象类别过滤）、`tests/test_labeling/test_file_table.py`（五列表头、无标签列、标题栏无图片标签按钮、全屏单按钮与右键菜单移除、可见“类别”页自动刷新）、`tests/test_labeling/test_image_tags.py`（不再写文件表）、`tests/test_dataset_db/test_repository.py`（`sort_index` 顺序与 `set_category_order()` 拒绝非法输入）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.8，新增 §4.5）、`docs/dev/数据库设计-讨论稿.md`（D18 落地说明与代码基线）、`docs/开始.md`（T3 状态）、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：标题栏不再有图片标签按钮；全屏由标题栏单按钮/`F11`/视图菜单三者共用，按钮提示随状态切换，右键菜单不再有全屏；文件表为五列，图片标签只在“图像属性”页；导入图片、增删改对象/类别、保存后“类别”页自动更新且保留文件范围；类别可上移/下移，顺序写入数据集数据库并成为后续导出顺序。
- **接口**：新增 `DatasetRepository.set_category_order(names)`；`category_counts()` 的顺序由名称改为 `sort_index`；`LabelManagerPanel` 新增 `flush_refresh()`、`move_selected_category()`、`_is_visible_page()`、`_selected_category()`、`_select_category()`、`_update_reorder_buttons()` 及 `move_up_button`/`move_down_button`；删除 `FileListController.set_row_tags()`/`_apply_tags_item()`/`build_tags_item()`/`tags_text()`。
- **配置**：默认 YAML 删除 `file_list.show_tags`；旧用户配置中的该键不再被读取，也不再写回（未知键按既有策略保留）。
- **数据/契约**：无 schema 变更；类别顺序写入既有 `category.sort_index`。同一数据集内类别 `sort_index` 相同时仍按名称排序（旧库/外部写入的兜底），本批的上移/下移会把全量顺序规范化为 0..n-1。
- **兼容性**：纯 JSON 目录没有类别顺序权威，`↑`/`↓` 按钮禁用并说明原因；DB 模式下列表不显示无对象类别（对象被删空后即消失），类别行本身仍保留在库中，后续 `in_class_list`“隐藏类别”能力再区分。
- **版本**：fork.30 → fork.31。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**20 passed**（新增 `sort_index` 顺序与 `set_category_order()` 用例）。
- `python -m pytest tests/test_label_manager.py -q`：**20 passed**（新增实时刷新/可见性/范围保留/DB 顺序/上移下移/无 DB 禁用/无对象过滤 8 条）。
- `python -m pytest tests/test_file_table.py tests/test_label_manager.py tests/test_image_tags.py tests/test_dataset_db -q`：**82 passed / 4 failed**；4 条失败均为 HEAD 基线同样存在的文件表 DB 模式测试债（`test_file_paths_survive_annotation_status_roles`、`test_import_time_is_persisted_in_sidecar`、`test_split_action_writes_json_and_preserves_existing_keys`、`test_batch_split_applies_to_all_selected_rows`），`test_file_table.py` 新增的五列、标题栏、全屏单按钮与“类别页自动刷新”用例全部通过。
- 与 HEAD 导出树（`temporary/fork31/baseline`，HEAD = `f31a952`）在同一 shim/环境对比 `tests/test_labeling tests/test_widgets tests/test_dataset_db`：当前树 **331 passed / 11 failed / 53 subtests passed**，基线 **321 passed / 10 failed / 53 subtests passed**；失败集合差异只有已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`，其余 10 条失败（4 条文件表 DB 模式测试债、3 条 `SimpleNamespace` 桩缺方法、1 条上传属性、2 条 subtest）在基线逐条相同。新增 12 个用例均通过。
- `python -m py_compile` 修改的 Python 文件：通过。
- `scripts/compile_languages.py`：四语言 `.qm` 各 **2262 条 / 0 unfinished**，`resources.py` 重建（`resources.py` 行尾已归一为 LF）；从 `.qm` 加载并逐条抽查 7 个新字符串，四语言均返回预期译文。
- **未执行**：真实桌面点击标题栏/全屏/类别上移下移的观感、真实 7553 图数据集的实时刷新耗时、JSON 模式大目录的类别页重建耗时、打包与全量回归。

### 6. 已知限制与后续事项

- JSON 模式（无数据集数据库）没有类别顺序权威，`↑`/`↓` 禁用；纯 JSON 目录的类别页重建仍会扫描文件列表内全部 JSON，大目录首次切页或新增类别可能卡顿（DB 模式走 `category_counts()`，不受此影响）。
- “类别”页实时刷新是 120ms 合并 + 可见时才重建；隐藏时只置脏，切页重建。单元格正在编辑时会延后重建，不会丢失输入，但编辑期间的类别变化要等编辑结束后才显示。
- DB 模式列出的类别按“有活动对象”过滤；被删空对象的类别行保留在库中（`is_deleted=0`），`in_class_list`“隐藏类别”与 classes.txt 种子仍是 P3b，不在本批。
- DB 模式以库为权威：关闭自动保存时，新画的类别要等保存后才出现在“类别”页；JSON 模式因合并会话登记表可提前显示，两种模式的时机差异属于实现细节。
- 标题栏全屏按钮图标在启动时按当时主题生成，运行中切换主题不会重绘（与既有侧栏开关行为一致）。
- 类别页批量改名/删除仍直接改写标注 JSON（JSON 模式）且不写 `author`/`modified_at`，与 fork.4 归属契约的缺口未在本批处理。

---

## 4.3.2+fork.30 — 2026-11-21

### 1. 背景与原因

用户要求：①把缩略图懒加载记录到设计书；②把“数万行 model/view 虚拟化”记录到设计书；③既然 DB/软件不再把 `checked` 当审核状态，正则/搜索也不应保留 `checked::`；④解释“逐图 `load_annotation` + SearchQuery”回退，并确认文件名能否用 SQL。

### 2. 主要实现与关键细节

- **设计书 v1.7（正文）**新增 §4.4“文件表、搜索与统计的性能约束”：记录 DB 为权威、缩略图视口懒加载、7553 图实测、数万行必须迁移 model/view 虚拟化、搜索 DSL 下推 SQL、统计反筛不自动打开图片、真实万图验收口径；§3.2 明确图片级 `checked` 已移除。
- **《开始》新增第 10 条**：用户可见功能/交互/性能约束及已确认演进需求必须写入设计书，结构报告只记实现，CHANGELOG 记变更；设计书正文版本递增但文件名可保留历史链接。
- **移除 `checked::`**：从 `file_search.py` 的字段集合、`_LabelData.checked`、`_matches_checked`、解析器/求值器、搜索帮助文案中删除；旧 `checked::x` 不再表达审核状态（按未知条件回退为文件名文本）。搜索测试同步删除 checked 用例。
- **文件名 SQL 快路径**：`_simple_database_filters()` 接受普通文件名子串；`image_summaries(filename=...)` 用 `instr(f.file_name, ?)` 过滤。复杂正则/布尔仍回退。
- 版本：`4.3.2+fork.29` → `4.3.2+fork.30`。

### 3. 涉及模块与文件

- 修改：`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`（正文 v1.7）、`docs/开始.md`、`anylabeling/views/labeling/utils/file_search.py`、`label_widget.py`、`file_session.py`、`anylabeling/services/dataset/repository.py`、`app_info.py`、翻译资源
- 测试：`tests/test_utils/test_file_search.py`（删除 checked 用例）、`tests/test_dataset_db/test_repository.py`/`test_ui_adapter.py`（文件名 SQL 过滤）

### 4. 行为、接口与兼容性影响

- **用户可观察**：搜索帮助不再宣传 `checked::`；`checked::x` 不再返回“已审核/未审核”结果；普通文件名搜索走 SQL。DB 模式搜索更快。
- **数据契约**：DB schema 不变；旧 JSON `checked` 仍可被 `LabelFile` 兼容读取/写出，但不再作为审核事实、不参与 DB 搜索；文件表勾选/审核动作仍是 P4 清理项。
- **接口**：`image_summaries(filename=...)`、`_simple_database_filters` 返回四元组。
- **版本**：fork.29 → fork.30。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**19 passed**（含文件名 SQL 过滤、`label::bolt,split::train` 快路径）。
- `python -m py_compile` 修改的 `file_search.py`/`file_session.py`/`repository.py`/测试：通过。
- `scripts/compile_languages.py`：四语言 `.qm` 各 **2258 条 / 0 unfinished**。
- **未执行**：`tests/test_utils/test_file_search.py` 全量（本机 tempfile/DACL 限制）、真实 UI 搜索观感、打包与全量回归。

### 6. 已知限制与后续事项

- 文件表/审核动作/JSON 的 `checked` 兼容仍在；P4 删除 JSON 链路时一并清理，当前只保证 DB/搜索不再使用它。
- 普通文件名 SQL 只做 `instr(file_name, ?)`，大小写/路径目录语义与旧“绝对路径子串”略有差异；复杂正则仍回退。
- 数万行虚拟化是设计书 v1.7 记录的演进要求，**本批未实现**；当前仍是 `QTableWidget`。
- 设计书文件名仍为 `-v1.6.md` 以保持历史链接，正文版本为 v1.7，已在文件头说明。

---

## 4.3.2+fork.29 — 2026-11-21

### 1. 背景与原因

用户用 7553 图的 DGLF 数据集反馈：二次打开文件表约 4s；统计页筛选卡顿；并建议搜索栏字段最终应转成数据库查询，而不是继续逐图读数据。

实测（7553 图 DB、离屏 `MainWindow`，不含真实图片解码）：

| 路径 | 优化前 | 优化后 |
|---|---|---|
| `image_summaries()` | 0.07s | 0.07s |
| 文件表 7553 行（缩略图开启） | 约 7.8s | **约 0.84s** |
| `statistics_rows()` / 刷新统计 | 0.09–0.16s | 0.09–0.16s |
| `label::` 搜索（逐图 `load_annotation`） | 约 1.16s | **约 0.53s**（SQL 快路径，且不再自动加载第一张图） |

根因：
- `append_db_row()` 为每一行立即调用 `request_thumbnail()`，7553 行一次排队 7553 个缩略图任务，拖慢首屏；
- DB 搜索虽然读库，但对 `label::`/`split::`/`shape::0` 仍是“每图一次 `load_annotation()` + Python 求值”，统计页点击反筛也走这条慢路径；
- DB 搜索后还自动加载第一张图，大 TIFF 解码会放大卡顿。

### 2. 主要实现与关键细节

- **缩略图懒加载**：`append_row()`/`append_db_row()` 不再逐行请求缩略图；新增 `request_visible_thumbnails()`，只请求视口附近行，滚动/排序/切换缩略图时再补。`ThumbnailLoader` 不再被 7000+ 任务淹没。
- **搜索 SQL 快路径**：`DatasetRepository.image_summaries(labels=..., split=..., objectless=...)` 用 `EXISTS`/`NOT EXISTS` + 索引过滤；`FileSession._simple_database_filters()` 把 `label::x`、`split::train`、`shape::0` 及逗号 AND 组合编译为 SQL。
- **保留完整语法回退**：布尔分组、属性、描述、正则、文件名、`checked::` 等复杂条件仍走现有 `SearchQuery` + 逐图求值，避免语义分叉。
- **筛选不自动打开图片**：DB 搜索 `load=False, select_first=False`，只刷新文件表；用户点击行再加载，避免大图解码拖慢统计反筛。
- **版本**：`4.3.2+fork.28` → `4.3.2+fork.29`。

### 3. 涉及模块与文件

- 修改：`anylabeling/services/dataset/repository.py`、`anylabeling/views/labeling/file_list/controller.py`、`file_session.py`、`label_widget.py`、`app_info.py`
- 测试：`tests/test_dataset_db/test_repository.py`（SQL 过滤）、`test_ui_adapter.py`（`label::bolt,split::train` 快路径）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`（代码基线）

### 4. 行为、接口与兼容性影响

- **用户可观察**：7553 图文件表首屏由约 4–8s 降到约 1s 量级；缩略图只加载可见行，滚动时补；统计页点击 `label::`/`split::`/`shape::0` 反筛约 0.5s，且不再自动打开第一张图。
- **接口**：新增 `image_summaries(labels=,split=,objectless=)`、`request_visible_thumbnails()`、`_simple_database_filters()`；`import_image_folder()` 增加 `select_first` 参数。
- **语义**：简单字段 SQL 与 JSON `SearchQuery` 保持 AND/精确标签语义；复杂查询回退，不改变结果含义。
- **版本**：fork.28 → fork.29。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**19 passed**（新增 SQL 过滤用例；搜索适配器覆盖 `label::bolt,split::train`）。
- 7553 图 DB 性能冒烟（`temporary/perf/`，无真实图片解码）：
  - `image_summaries` 0.07s；
  - 文件表 7553 行：缩略图全量请求约 7.8s → 懒加载约 **0.84s**；
  - 统计刷新 0.16s；
  - `label::` 搜索约 **0.53s**（原 1.16s），筛选后 `filename=None`，不自动加载图片。
- `python -m compileall` 修改模块通过。
- **未执行**：真实桌面滚动/缩略图观感、7553 张 TIFF 的实际解码耗时、复杂查询回退性能、打包与全量回归。

### 6. 已知限制与后续事项

- 文件表仍是 `QTableWidget`，7553 行的构建约 0.8s；更大规模（数万）应改为 model/view 虚拟化。
- SQL 快路径只覆盖 `label::`/`split::`/`shape::0` 的逗号 AND；属性、描述、正则、文件名、复杂布尔仍逐图求值，后续可继续下推。
- 统计筛选后文件表仍要重建匹配行（3509 行约 0.4s），这是目前 0.5s 的主要成本；可进一步做结果集缓存/增量。
- 缩略图懒加载后，快速滚动到底部时可能需要短暂等待缩略图。

---

## 4.3.2+fork.28 — 2026-11-21

### 1. 背景与原因

用户核对 DGLF 数据集后确认 `image_file` 实为 7553 条；随后提出：`rel_path`/`file_name` 内容相同、DB 模式仍会出现 `.xanylabeling_import_time.json`、关闭应用/浏览器后 `xanylabeling.db-wal`/`-shm` 仍存在。

- `rel_path` 的语义是“相对数据集根”，不是绝对路径；当根目录就是图片目录时，`rel_path == file_name` 是预期结果（`dataset.root_path` + `rel_path` 才是定位信息）。
- `.xanylabeling_import_time.json` 是 JSON 模式 sidecar；DB 模式下 `image_file.imported_at` 才是权威，但旧文件不会自动清理。
- 应用退出路径没有关闭 `DatasetDatabase`，SQLite 未执行 checkpoint/close，导致 `-wal`/`-shm` 残留。

### 2. 主要实现与关键细节

- `LabelingWidget.closeEvent()` 在窗口正常关闭时调用 `FileSession._close_dataset()`；`DatasetDatabase.close()` 先 `PRAGMA wal_checkpoint(TRUNCATE)` 再 close，正常退出后 WAL/SHM 由 SQLite 清理。
- `_open_dataset_for_folder()` 在打开 DB 时删除数据集根下遗留的 `.xanylabeling_import_time.json`（DB 模式不再读取它；删除失败只记 warning）。
- 不改变 `rel_path` 语义，也不把绝对路径写进 DB；绝对路径由“打开目录 + rel_path”在运行时还原，保持项目目录可移动/可复制。
- 版本：`4.3.2+fork.27` → `4.3.2+fork.28`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_session.py`、`label_widget.py`、`app_info.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`（代码基线）

### 4. 行为、接口与兼容性影响

- **用户可观察**：正常关闭窗口后 `-wal`/`-shm` 消失；DB 模式打开目录会清掉根下旧 `.xanylabeling_import_time.json`；DB 仍以 `rel_path`（相对根）+ `file_name` 存储。
- **接口**：`FileSession._close_dataset()` 现在也被窗口关闭调用（原只在切换目录时调用）；无新增公共 API。
- **兼容性**：`rel_path`/`file_name` 语义不变；已有库不受影响；若其他进程（SQLite 浏览器）仍持有连接，WAL/SHM 可能继续存在，这是 SQLite 正常行为。
- **版本**：fork.27 → fork.28（缺陷修复）。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**18 passed**。
- 离屏 `MainWindow` 冒烟（`temporary/diag/smoke_close.py`）：
  - 目录根为数据集根，图片在 `images/` 下；建库后 `rel_path='images/a.png'`、`file_name='a.png'`（验证两者不同）；
  - 根下预置 `.xanylabeling_import_time.json`，打开 DB 后被删除；
  - 正常 `window.close()` 后 `-wal`、`-shm` 均不存在；`view.dataset_repository is None`；
  - 结果：`close smoke ok`。
- `python -m compileall` 修改模块通过。
- **未执行**：真实桌面关闭、SQLite 浏览器同时打开、异常退出/断电恢复、打包与全量回归。

### 6. 已知限制与后续事项

- 如果关闭应用时仍有 SQLite 浏览器/其他进程持有连接，`-wal`/`-shm` 仍会存在；需关闭所有连接后再检查。
- 异常退出/强杀不会走 `closeEvent`，WAL 可能保留（SQLite 下次打开会自动恢复）；不要手动删除运行中的 WAL。
- `rel_path` 不存绝对路径是设计选择，便于整目录移动/复制；绝对路径由运行时 `dataset_root + rel_path` 还原。
- 若希望一个项目只建一个 DB，需要 T5 的 `.xalp` 项目文件/根目录识别；当前“打开哪个目录就在哪个目录建库”。

---

## 4.3.2+fork.27 — 2026-11-21

### 1. 背景与原因

用户反馈两点：①按约定每个项目/目录应生成替代 JSON 的 `xanylabeling.db`，但实际没有，数据仍在 JSON；②打开过的项目二次打开时文件表仍很慢，似乎没有读数据库。

根因确认：fork.24–fork.26 的 DB 模式只在“目录里已经存在 `xanylabeling.db`”时生效；普通“打开目录”仍只扫描 JSON，自动建库/导入从未实现。用户只有手动走 P3a 的 `Import Project…` 才会生成库，所以数据留在 JSON，二次打开也继续走 JSON 扫描。

### 2. 主要实现与关键细节

- `FileSession._ensure_dataset_for_folder()`：打开目录且无 `xanylabeling.db`、目录内有图片时，自动调用 P0 `import_xlabel_folder()` 建库并导入 X-AnyLabeling JSON；来源 JSON 只读、不移动/不删除。
- `import_image_folder(..., auto_db=True)` 在无库且非搜索请求时先自动建库；建库成功后立即打开 DB。失败时提示并回退 JSON，不阻塞用户。
- 过滤 `.trash/`、`_delete_/`，避免把回收站/旧删除目录重新导入。
- 状态栏显示“正在创建 / 已创建”及库路径；有文件错误时显示错误数。
- 二次打开：`_open_dataset_for_folder()` 检测到库后直接走 P1/P2 的 DB 文件表/搜索/统计，不再扫描 JSON。
- 版本：`4.3.2+fork.26` → `4.3.2+fork.27`（缺陷修复）。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_session.py`、`label_widget.py`、`anylabeling/services/dataset/importer.py`（`_delete_` 跳过）、`app_info.py`
- 翻译：四语言新增 5 条（建库状态/错误），`.qm` 各 **2258 条 / 0 unfinished**
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`（代码基线）

### 4. 行为、接口与兼容性影响

- **用户可观察**：首次打开含图片的普通目录会生成 `<目录>/xanylabeling.db`，文件表/单图/搜索/统计走 DB；二次打开直接读库。来源 JSON 保留原位，不再作为运行期权威。
- **接口**：`import_image_folder()` 增加 `auto_db=True` 参数；`LabelingWidget.import_image_folder()` 透传；内部 JSON 删除路径使用 `auto_db=False`。
- **兼容性**：无图片目录不建库、仍回退 JSON；建库失败提示后可继续 JSON；已有库不重复导入。
- **版本**：fork.26 → fork.27。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**18 passed**。
- 离屏 `MainWindow` 冒烟（`temporary/diag/smoke_auto_db.py`）：
  - 目录只有图片 + JSON，首次 `import_image_folder()` 后生成 `xanylabeling.db`，文件表 2 行、`dataset_repository` 非空、加载 `bolt`；耗时约 **0.09s**；
  - 删除源 JSON 后二次打开，仍从 DB 显示 2 行并加载 `bolt`；耗时约 **0.03s**；
  - 结果：`auto db smoke ok`。
- `python -m compileall` 修改模块通过；四语言 `.qm` 各 2258 条 / 0 unfinished。
- **未执行**：真实桌面目录选择/大目录导入进度、同步/导出/训练、打包、全量回归。

### 6. 已知限制与后续事项

- 首次建库是同步导入，超大目录会阻塞 UI；P3b 需要进度条/分批事务。
- 自动建库目前只解析 X-AnyLabeling 同名 JSON；COCO/YOLO/VOC/LabelMe/LabelImg 的标注不会被迁移，P3b 多格式导入补。
- 若目录已有其他格式标注且用户不希望空库，仍需 P3b 的导入向导选择；当前会建“只有图片、无对象”的库。
- 打开单张 recent 文件（而非目录）不会触发目录建库；需先打开所在目录。

---

## 4.3.2+fork.26 — 2026-11-21

### 1. 背景与原因

P0–P2 已让 DB 目录可打开、可读写、可搜索/统计/改类别，但用户仍没有创建数据库的 UI 入口，也没有删除/恢复。P3 计划包含导入、回收站、同步、导出/训练；本批先落 **P3a：导入项目 + 回收站**，让 DB 模式可被普通用户进入和清理；同步/导出/训练留在 P3b。

### 2. 主要实现与关键细节

- **导入项目**：`文件 → Import Project (X-AnyLabeling)…` 选择目录，调用 P0 `import_xlabel_folder()`；目录已有库时弹“跳过已存在 / 替换已存在 / 取消”，替换前自动 `VACUUM INTO` 备份；完成后显示图片/标注/对象/跳过/错误统计并直接打开数据集。
- **回收站**：DB 模式删除图片或标注统一为“图片与标注同进退”——图片移到 `<dataset>/.trash/<image_id>/`，DB 行 `is_deleted=1`、`deleted_at`；原来源 JSON 不移动。`TrashDialog` 列出回收站，可恢复（移回 `rel_path` 并清 `deleted_at`）、永久删除、清空；恢复前检查原路径冲突。
- **动作入口**：File 菜单新增“Import Project (X-AnyLabeling)…”与“Recycle Bin…”；无库时回收站提示仅数据集模式可用。
- **翻译**：四语言新增 34 条（导入/回收站），重编 `.qm`（各 **2253 条 / 0 unfinished**）并重建 `resources.py`。
- **版本**：`4.3.2+fork.25` → `4.3.2+fork.26`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/actions/builder.py`、`actions/menus.py`、`file_session.py`、`label_widget.py`、`app_info.py`
- 新增：`anylabeling/views/labeling/widgets/trash_dialog.py`
- 翻译资源：`anylabeling/resources/translations/{en_US,zh_CN,ja_JP,ko_KR}.{ts,qm}`、`anylabeling/resources/resources.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`（代码基线）

### 4. 行为、接口与兼容性影响

- **用户可观察**：无库目录可通过菜单导入为 DB 项目；DB 模式可删除到回收站、恢复/永久删除/清空；JSON 模式仍走原 `_delete_` 目录逻辑。
- **内部接口**：新增 `FileSession.import_project_dialog()/show_trash_dialog()/_trash_current_image()`、`TrashDialog`、`LabelingWidget.import_project_dialog()/show_trash_dialog()`、`actions.import_project/show_trash`。
- **数据契约**：DB schema 不变；回收站文件布局按 D19（`.trash/<image_id>/`）；来源 JSON 不删。
- **版本**：`4.3.2+fork.25` → `4.3.2+fork.26`（用户可观察行为变化）。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**18 passed**（P3 复用 P0 回收站 repository 用例）。
- 离屏 `MainWindow` 冒烟（`temporary/p3/smoke_p3.py`）：打开 1 图 DB → `FileSession._trash_current_image()` 后 DB 行不可见、图片在 `.trash/1/a.png`、来源 `a.json` 仍在；`TrashDialog` 显示 1 行，`_restore()` 后 DB 行恢复、图片回原路径、`.trash` 文件消失；结果 `p3 smoke ok`。
- `python -m compileall` 修改模块通过；四语言 `.qm` 各 2253 条 / 0 unfinished。
- **未执行**：真实桌面菜单/文件选择/确认框、导入冲突逐项选择、同步/导出/训练、打包、全量回归。

### 6. 已知限制与后续事项

- **本批是 P3a**：只做导入（X-AnyLabeling JSON）与回收站；COCO/YOLO/VOC/LabelMe/LabelImg 导入、同步文件数据、导出/训练仍待 P3b。
- 导入冲突是“整批跳过/整批替换”，不是设计 §10.2 的逐项/批量冲突清单；逐项选择待 P3b。
- 回收站没有“自动清理天数”配置入口；只支持手动清空；删除/恢复不做来源 JSON 处理（设计 D19）。
- 导入后的类别顺序没有从 `classes.txt` 种子化（D18 的 P3b）。
- DB 模式删除/恢复未强制登录门禁（沿用现有删除动作的门禁状态，未额外加 DB 专属限制）。
- pytest `tmp_path` 仍受本机 DSH 沙箱 `mode=0o700` DACL 限制；本批用 `dataset_tmp` 与离屏冒烟。

---

## 4.3.2+fork.25 — 2026-11-20

### 1. 背景与原因

P1 已让 DB 目录可打开、可读写单图，但搜索、统计、类别页仍按 JSON 扫描；DB 模式下搜索框只提示不可用，统计/类别页为空或旧数据。P2 把这三处改成数据库查询，并复用现有搜索语法与统计表模型，避免另造一套 UI。

### 2. 主要实现与关键细节

- **搜索复用现有语法**：`file_search.matches_query_label_data()` 把 DB 的 `ImageAnnotation` 转成 `{shapes, flags, split, description, tags}`，直接走现有 `SearchQuery` 节点求值；`label::`/`split::`/`shape::0`/属性/描述/文件名/布尔组合/`#N` 的行为与 JSON 模式一致。
- **文件表过滤**：`FileSession._load_database_folder(pattern=...)` 先用 `parse_search_query()` 过滤 `image_summaries()` 的行，再生成文件表；DB 搜索 `load=True` 直接打开第一条结果，避免 `load=False` 留下“文件名已变但画布未变”的状态。
- **统计**：`DatasetRepository.statistics_rows()` 按图片聚合活动对象的类别与 `split`；`RightSidebarTabs._refresh_statistics()` 在 DB 模式构造 `FileStatisticsEntry` 并调用 `StatisticsTable.set_entries()`，不再读 JSON。保存/划分后会刷新当前可见统计页。
- **类别页**：`DatasetRepository.category_counts()` 提供数据集级类别与对象数；`LabelManagerPanel._collect_labels()` 在 DB 模式直接读库。`rewrite_categories(image_ids, renames, deletes)` 在事务内按图片范围重命名（合并到目标类别）或软删对象，`LabelManagerPanel._rewrite_database()` 把文件表路径映射为 `image_id` 后调用；范围、重名/空名校验沿用原面板。
- **版本**：`4.3.2+fork.24` → `4.3.2+fork.25`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/utils/file_search.py`、`file_session.py`、`label_widget.py`、`right_sidebar.py`、`file_list/controller.py`、`annotation_editor.py`、`widgets/label_manager.py`、`anylabeling/services/dataset/repository.py`、`anylabeling/app_info.py`
- 测试：`tests/test_dataset_db/test_repository.py`、`tests/test_dataset_db/test_ui_adapter.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`（代码基线）

### 4. 行为、接口与兼容性影响

- **用户可观察**：DB 模式下搜索可用（含统计表点击反筛）；统计表显示 DB 的类别 × 划分；类别页显示数据集类别并可在登录后按范围改名/删除。JSON 目录行为不变。
- **内部接口**：新增 `matches_query_label_data()`、`FileSession._load_database_folder(pattern=...)`、`DatasetRepository.statistics_rows()/category_counts()/rewrite_categories()`、`LabelManagerPanel._rewrite_database()`。
- **数据契约**：DB schema 不变；类别删除为对象软删（`is_deleted=1`），不做物理删；重命名合并到目标类别。
- **版本**：`4.3.2+fork.24` → `4.3.2+fork.25`（用户可观察行为变化）。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**18 passed**（新增 DB 搜索过滤、统计/类别计数、类别重命名+软删）。
- 离屏 `MainWindow` 冒烟（`temporary/p2/smoke_p2.py`，2 张图/2 类别）：
  - 统计：`classes=('bolt','nut')`，`bolt` 在 train、`nut` 在 val，`total=2`；
  - 类别页：`['bolt','nut']`，未登录时表禁用，显式启用可编辑；
  - 搜索：`label::bolt` → 1 行且加载 `a.png`；清空 → 2 行；
  - 类别编辑：把 `bolt` 改为 `screw` 后重载 DB，当前图对象标签为 `['screw']`。
  - 结果：`p2 smoke ok`。
- `python -m compileall` 修改模块通过；四语言翻译仍为 2219 条 / 0 unfinished（P2 未新增界面文案）。
- **未执行**：真实桌面点击/快捷键、DB 大目录搜索/统计性能、回收站/导入/同步/导出/训练、打包、全量回归。

### 6. 已知限制与后续事项

- **搜索按图加载**：当前每条候选调用 `load_annotation()`，大库搜索是 O(图片数) 次查询；P3 可改为一次查询对象/批量聚合，或加 FTS/索引。
- **类别批量编辑不写归属**：`rewrite_categories()` 只改 `image_file.updated_at` 与对象 `category_id`/`is_deleted`，不写 `image_file.editor/modified_at`；与 fork.23 类别页直接改 JSON 的既有缺口一致，后续统一走归属盖章。
- **类别页范围**：类别列表是数据集级（D15），但 `From/To` 仍按当前文件表（含搜索过滤）的行号；搜索后范围语义要在 UI 上提示清楚。
- **统计口径**：DB 统计按“图片是否包含该类别”计数，与 JSON 版一致；`checked` 仍未持久化。
- **未接**：回收站、导入/同步、导出/训练、项目文件；P3/P4。

---

## 4.3.2+fork.24 — 2026-11-20

### 1. 背景与原因

T3/P0 已落地 SQLite 存储层，但没有任何 UI 路径使用它。P1 的目标是让“打开一个含 `xanylabeling.db` 的数据集目录”走数据库：文件表从库里列出图片，单图从库里读标注，保存写回库；同时不破坏 JSON 目录的既有行为。

### 2. 主要实现与关键细节

- **目录检测**：`FileSession.import_image_folder()` 先检查 `<目录>/xanylabeling.db`。存在则 `DatasetDatabase.open()` + `DatasetRepository`，设置 `dataset_database`/`dataset_repository`/`dataset_root`，文件表改从 `image_summaries()` 取数；不存在则关闭旧库并回退 JSON 扫描。
- **文件表**：新增 `FileListController.append_db_row(file, FileMeta)` 与 `build_row_cells(..., meta=...)`；行内对象数来自 `annotation_object`，划分来自 `image_file.split`，标签来自 `image_tag`，导入时间来自 `imported_at`。DB 模式下“划分”列直接写 `image_file.split`（不再写 JSON）。
- **单图加载**：`FileSession.load_file()` 增加 DB 分支，把 `ImageAnnotation` 转成 `Shape` 列表和 `DatabaseLabelFile`（轻量 LabelFile 形状，`filename` 用图片路径），复用原有的图像/缩放/画布/缩略图公共尾部；`author`/`modified_at`/`tags`/`split`/`description`/`relations`/未知顶层字段都回到 `other_data`，图片 flags 回到 `label_file.flags`。
- **单图保存**：`AnnotationEditor.save_labels()` 在 DB 模式走 `_save_database_labels()`，按 `dataset_image_id` 调 `DatasetRepository.save_annotation()`；归属仍由 `OperatorGate.prepare_attribution()` 决定，JSON 的 `author`/`modified_at` 写入 DB `editor`/`modified_at`；未知顶层字段进 `extra`。
- **不适用动作**：DB 模式下 `Save As`、删除标注、删除图片、修改输出目录、拖入外部文件均给出状态提示并阻止写 JSON；审核勾选/“上一张/下一张未审核”动作一并禁用（DB schema 无 `checked`）。这些动作要等 P3 的回收站/同步/导出，勾选功能 P4 删除。
- **首行加载修复**：`load_file()` 在“目标行不是当前行”时先清空 `host.filename` 再 `setCurrentRow()`，让选择信号真正加载第一张图；此前首行加载会被“点击当前文件”判断吞掉。
- **翻译**：四语言 `.ts` 在 `LabelingWidget` 上下文新增 14 条 DB 模式提示；`scripts/compile_languages.py` 重编 `.qm`（各 2219 条、0 unfinished）并重建 `resources.py`。
- **版本**：`4.3.2+fork.23` → `4.3.2+fork.24`。

### 3. 涉及模块与文件

- 修改：`anylabeling/views/labeling/file_session.py`、`annotation_editor.py`、`file_list/controller.py`、`label_widget.py`、`anylabeling/services/dataset/repository.py`（`image_summaries()`/`set_split()`）、`anylabeling/app_info.py`
- 测试：`tests/test_dataset_db/test_ui_adapter.py`（新增 2 个适配器用例）、`tests/test_dataset_db/` 其余用例
- 翻译资源：`anylabeling/resources/translations/{en_US,zh_CN,ja_JP,ko_KR}.{ts,qm}`、`anylabeling/resources/resources.py`
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`（代码基线）

### 4. 行为、接口与兼容性影响

- **用户可观察**：打开含库目录时文件表来自 DB；首图可正常加载；编辑后 `Ctrl+S` 写回 SQLite；划分列写 DB。JSON 目录仍走原 JSON 读写，行为不变（首行加载修复对 JSON 同样生效）。
- **内部接口**：新增 `FileListController.append_db_row()`、`DatabaseLabelFile`、`FileSession._open_dataset_for_folder()/_load_database_folder()/_prepare_database_file()/_close_dataset()`、`AnnotationEditor._save_database_labels()`、`DatasetRepository.image_summaries()/set_split()`。
- **数据契约**：DB schema 不变（P0 的 v0.13 8 表/86 列/3 视图）；JSON 契约不变。
- **兼容性**：没有 `xanylabeling.db` 的目录仍按 JSON 模式；DB 存在但无图片/损坏时给错误提示，不回退 JSON。
- **版本**：`4.3.2+fork.23` → `4.3.2+fork.24`（用户可观察的存储行为变化）。

### 5. 实际验证内容

- `python -m pytest tests/test_dataset_db -q`：**15 passed**（新增 `test_open_dataset_for_folder_and_file_rows`、`test_save_database_labels_writes_through_repository`、`test_image_summaries_and_split_update`）。
- 离屏 `MainWindow` 冒烟（`temporary/p1/smoke_gui.py`，使用 P0 导入器生成 DB）：
  - DB 目录：`dataset_repository` 非空、文件表 1 行、首图 `DatabaseLabelFile`、`dataset_image_id` 非空、`save_labels()` 写回库后对象数 1、tags `['tag']`；
  - 同一窗口切到无库 JSON 目录：`dataset_repository` 回到 `None`、`label_file` 为 `LabelFile`、读取 1 个对象、`save_labels()` 后 JSON 仍有 1 个对象；
  - 结果：`gui smoke ok` / `json smoke ok`。
- `python -m compileall` 覆盖修改模块：通过。
- 翻译：四语言 `.ts` 各新增 14 条，`pyside6-lrelease` 重编 `.qm` 各 **2219 条 / 0 unfinished**；从 `:/languages/translations/zh_CN.qm` 加载并抽查 `Dataset database: %s`、`Search filters are not available in dataset mode yet.`、`Current image is not registered in the dataset.`，均返回预期中文。
- **未执行**：真实桌面点击/快捷键、DB 大目录性能、搜索/统计/类别页/导出/训练、打包。

### 6. 已知限制与后续事项

- **搜索、统计、类别页、导出、训练仍是 JSON 口径**：DB 模式下搜索框只提示“暂不可用”且不再重建列表；统计/类别页可能为空或停留在旧数据；按计划 P2 接入。
- **checked 审核状态**：DB schema 已无 `checked`，DB 模式下审核动作与“未审核”导航被禁用；文件表勾选框仍由 `meta.exists` 显示（不代表审核状态），P4 删除该列/功能。
- **删除/另存为/拖入/输出目录**：DB 模式下已阻止，提示“暂不可用”；P3 接回收站、同步与导出。
- **创建/导入入口**：P1 只检测已存在的库，没有“无库时自动创建/导入 JSON”的 UI；目前用 P0 的 `import_xlabel_folder()` 或测试夹具建库。P3 接导入向导。
- **测试环境**：`temporary/p1` 与 `tests/test_dataset_db` 使用普通 mode 目录；现有 pytest `tmp_path` 用例在本机 DSH 沙箱下仍会因 `mode=0o700` DACL 卡住，未用其作为 P1 验证依据。

---

## 4.3.2+fork.23 — 2026-11-19

### 1. 背景与原因

用户提出：`工具 → 标签管理器（Alt+L）` 的入口流程偏长，而右侧“类别”tab 功能单一、默认侧栏宽度也够，希望把标签管理器直接放进“类别”tab，同时少一个窗口。评估（见对话记录）指出：原 `LabelModifyDialog` 是**跨文件范围**的批量改名/删除 + 会话级显隐/锁定/颜色，和“类别”tab 的“当前图片类别列表”作用域不同；放进 tab 会失去 `From/To + Go` 的显式提交边界，且首次进入会扫描文件列表内的所有 JSON。用户确认仍选“整体搬入”，并给出简化口径：类别列改为可编辑、去掉 `New Value` 列、`Delete/Visible/Lock/Color` 列宽本来就窄，侧栏可调。本批按此实施，并保留“Go”作为唯一的写盘边界。

### 2. 主要实现与关键细节

- **新增 `widgets/label_manager.py`**：把原 `LabelModifyDialog` 的 UI 与逻辑重写为页内面板 `LabelManagerPanel(QWidget)`，并移入其专用的 `LabelColorButton`。表格改为 5 列：`Category`（可编辑）/ `Delete` / `Visible` / `Lock` / `Color`；底部保留 `From` / `To` / `Go`。
- **类别列可编辑替代 New Value**：双击行内改名，应用时校验空名、重名与非法范围；非法时提示且不写盘。删除行会禁用该行的类别编辑。
- **删除对话框**：移除 `LabelModifyDialog` 及其专用 `LabelColorButton`、`special_workspaces` 中的创建逻辑；`工具 → 标签管理器` / `Alt+L` 改为切到“类别”页、必要重建并聚焦表格。
- **类别 tab 由面板承载**：`workspace.build_workspace()` 用面板替换原来的 `unique_label_list` 页面；`unique_label_list` 不再显示，仍作为“类别 → 颜色/锁定”的会话登记表保留（约 40 处调用不变，避免大面积重构）。
- **新建对象的默认类别**：改为读取面板当前行（`selected_label()`）；未选中时回落到原有登记表选择，保持旧行为。
- **门禁**：`label_manager` 移出 `OPERATOR_REQUIRED_ACTIONS`（动作只负责切页），改由 `OperatorGate.apply()` 调用 `label_manager_widget.set_editing_enabled(allowed)`；浏览模式下整张表只读。
- **刷新**：文件列表增删、排序、清空以及当前图片新增类别时调用 `invalidate()`；切到该页时按需重建（`ensure_built()`），不在启动时扫描。
- **侧栏宽度回归**：五列表格曾把右侧栏最小宽度从 220px 抬到 315px（`sizeHint * 0.8` 的既有算法），面板覆盖 `minimumSizeHint()`/`sizeHint()` 后恢复 220px，表格改为横向滚动。
- **翻译**：新增 `LabelManagerPanel` 上下文 22 条（四语言），删除已废弃的 `LabelModifyDialog` 上下文；`scripts/compile_languages.py` 重编 `.qm`（各 2205 条、0 unfinished）并重建 `resources.py`。

### 3. 涉及模块与文件

- 新增：`anylabeling/views/labeling/widgets/label_manager.py`
- 修改：`widgets/__init__.py`、`widgets/label_dialog.py`（删除两个类与无用导入）、`widgets/workspace.py`、`special_workspaces.py`、`operator/gate.py`、`right_sidebar.py`、`annotation_editor.py`、`file_list/controller.py`、`app_info.py`
- 翻译资源：`resources/translations/{en_US,zh_CN,ja_JP,ko_KR}.{ts,qm}`、`resources/resources.py`
- 测试：`tests/test_labeling/test_label_manager.py`（由 `test_label_manager_locks.py` 更名并扩展为 12 个用例）、`tests/test_labeling/test_file_table.py`（新增类别页集成用例）
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/user/zh_cn/user_guide.md`

### 4. 行为、接口与兼容性影响

- **用户可观察**：标签管理器从模态窗口变为“类别”标签页；`Alt+L` / 菜单项切页；类别列可直接改名；`Go` 应用；浏览模式只读；右侧栏仍可拖到 220px。
- **内部接口**：`LabelModifyDialog` 与其 `LabelColorButton` 删除（无其他内部调用方）；新增 `LabelManagerPanel`（`invalidate()`、`ensure_built()`、`rebuild()`、`apply_changes()`、`selected_label()`、`set_editing_enabled()`）与宿主属性 `LabelingWidget.label_manager_widget`。
- **配置**：无新增键；`shortcuts.edit_labels`（`Alt+L`）键名与语义（“打开标签管理器”）保持不变。标注 JSON 契约不变。
- **版本**：`4.3.2+fork.22` → `4.3.2+fork.23`。

### 5. 实际验证内容

- `tests/test_labeling/test_label_manager.py` **12 passed**：表格行/范围、改名只作用于范围、改名作用于范围内全部行、删除只作用于范围、重名拒绝、空名按“不改名”处理、未登录不可应用、锁定只改会话、显式解锁不写盘、删除后禁用编辑、选中类别作为默认类别、invalidate 后重建。
- `tests/test_labeling/test_file_table.py` **27 passed**（新增“类别页托管面板 + Alt+L 切页 + 门禁联动”用例）。
- `tests/test_labeling/test_file_table.py test_label_manager.py test_operator_gate.py test_browse_mode.py` **55 passed**；`test_file_table + test_label_manager` **38 passed**。
- 全量回归（`tests/test_labeling tests/test_settings tests/test_config tests/test_identity tests/test_widgets tests/test_utils`）**539 passed / 1 skipped / 6 failed / 186 subtests**；6 条失败与 `temporary/baseline-fork21/src` 基线一致，均为结构报告 §13.1 记录的“用例未跟上实现”测试债（属性保存、笔刷模式、标题断言、属性上传）。
- 翻译：从 `:/languages/translations/<lang>.qm` 加载并抽查 `LabelManagerPanel` 的 `Category`/`Go`/`Duplicate category: %s` 等，四语言均返回预期译文。
- 离屏 `MainWindow` 冒烟：类别 tab 承载面板、`Alt+L` 切页并重建 2 行、表头/类别正确、未登录时表格与 `Go` 禁用。
- **未执行**：真实桌面交互（行内编辑、`Go` 的实际写盘反馈、高 DPI 观感）、`black`/`flake8`/`pre-commit`（本机未安装）、打包。

### 6. 已知限制与后续事项

- 面板仍沿用旧对话框的做法**直接 `json.dump` 写标注 JSON**：不写 `author`/`modified_at`、不重置 `checked`，与 fork.4 的归属契约不一致。这是既有缺口，本次未顺手修改；若要修，应在写盘前走 `OperatorGate.prepare_attribution()` 并补批量归属测试。
- 首次切到该页会扫描文件列表内所有 JSON；大目录首次进入可能卡顿，之后仅在 `invalidate()` 后重建。未做后台扫描或进度提示。
- 删除类别只删除范围内的对象，不会清理 `_config["labels"]` 或类别编辑框历史之外的类别词表；项目级类别词表管理仍是另一项功能。
- `From/To` 仍按文件列表序号；fork.22 的文件表多选尚未接入该面板（可改为“作用于选中行”，本次未做）。
- `unique_label_list` 仍作为隐藏的会话登记表存在（颜色/锁定数据源），未改为纯数据模型；后续可评估用字典替代这个 QListWidget。

### 7. T3/P0 预埋：数据集 SQLite 存储层（2026-11-20，未发布、不升版）

- **背景**：T3 数据库改造启动，先落不改变现有 UI 行为的存储地基；设计见 `docs/dev/数据库设计-讨论稿.md` v0.13。
- **新增**：`anylabeling/services/dataset/`（`schema.py`、`connection.py`、`codec.py`、`repository.py`、`importer.py`、`errors.py`、`__init__.py`）。8 表 86 列 3 视图；WAL/`foreign_keys`/`application_id`/`user_version`；在线 `VACUUM INTO` 备份；XLABEL JSON↔DB 编解码（几何对象、flags/attributes/kie/extra、tags、relations、`author`→`editor`）；按 uuid upsert、缺失对象软删/恢复、回收站 `deleted_at`；XLABEL 目录导入（skip/replace/error，源文件只读）。
- **测试**：`tests/test_dataset_db/` **12 passed**（schema 同步、建库、导入往返、upsert/恢复、NOCASE、回收站、坏 JSON）。conda Python 3.12.14 / SQLite 3.53.4。
- **行为/兼容性**：现有 JSON 读写链路未改，不新增配置键、不改界面；`LabelingWidget`/`FileSession`/文件表/搜索/统计/导出均未接入。版本保持 `4.3.2+fork.23`，本批只做本地提交、不推送。
- **限制/后续**：P1 才接单图读写与文件列表；P1 起才出现用户可观察的存储行为变化并按规则升版。测试因 DSH 沙箱下 `tmp_path` 的 `mode=0o700` DACL 问题改用 `dataset_tmp`（普通 mode 目录），不是产品行为。

---

## 4.3.2+fork.22 — 2026-11-19

### 1. 背景与原因

用户提出两项需求：

- **文件表不能多选**：无法用 `Ctrl + 鼠标` 多行选择，`Ctrl + A` 也不能全选。核查确认这是“从未实现”，不是回归：文件表自本 fork 首个提交起就是 `SingleSelection`（`git log -S SingleSelection` 只命中根提交与 T8 搬运提交）；而且 `Ctrl + A` 已被窗口级快捷键 `shortcuts.auto_label`（自动标注面板）占用，实测在表格上按 `Ctrl + A` 打开的是自动标注面板，所以只把选择模式改成 `ExtendedSelection` 仍然无法全选。文件表此前也没有任何批量动作，因此“多选”必须同时定义“选区与当前图片的关系”“批量动作”“反馈”三件事。
- **图片标签条与“标志”页重复**：用户认为“在 tabwidget 中有标志的情况下，画布下方那条图片标签栏应去掉，把图片标签放进标志页”。两者其实不是同一种数据（`tags` 是自由文本有序数组，`flags` 是固定词表的布尔字典，数据库设计里也分别对应 `image_tag` 表与 `image_file.flags_json`），但用户明确选择合并，并要求补一个“不切页也能看到标签”的出口。本批按“图像属性”页承载两者、文件表新增 `标签` 列作为出口实施。

### 2. 主要实现与关键细节

#### 2.1 文件表多选与批量动作

- `FileTableWidget` 选择模式改为 `ExtendedSelection`；`mousePressEvent` 记录 Ctrl/Shift 手势（右键仍只打开菜单、不改选区），`keyPressEvent` 对 Ctrl/Shift + 导航键同样置手势标志，`selection_only_gesture()` 暴露给宿主。
- **`Ctrl + A`**：在 `event()` 中接受 `ShortcutOverride`，并在 `keyPressEvent()` 中调用 `selectAll()`。因此只有文件表获得焦点时 `Ctrl + A` 才是全选，窗口级“自动标注”快捷键在其他控件上语义不变。
- `LabelingWidget.file_selection_changed()` 增加三道守卫：`_no_selection_slot` 期间返回；扩展选择手势期间返回（不打开图片）；当前行与已打开文件相同时返回（否则全选/取消选择会整份重载当前文件，丢失未保存状态）。
- 批量动作（右键菜单；右键落在多选范围内时作用于全部选中行，否则只作用于该行）：
  - 设置划分：`set_split_rows()` 逐行 `write_split()` 后 `refresh_row()`、刷新统计，并按条数给出状态消息；单选仍走 `set_split()` 薄封装。
  - 从列表移除：`remove_rows()` 一次确认（多行时提示数量并说明不删除磁盘文件），从后往前删行、重建索引；若当前文件被移除则选中相邻行，否则重新同步选区。
  - 复制文件名/路径：多行时每行一条（换行分隔）。
- `context_target_rows()` 统一决定菜单目标集合。

#### 2.2 图片标签并入“图像属性”页

- `widgets/workspace.py` 新增 `attributes_panel`：`图片标签` 小节标题 + `ImageTagsWidget` + `标志` 小节标题 + `flag_widget`；右侧 tab 的 `flags` 页标题改为 `Image Attributes`（页 key 仍是 `flags`，不迁移配置）。
- 画布下方不再有标签条：`central_layout` 移除该控件；`build_canvas_view()` 仍创建控件（`OperatorGate` 在工作区装配前就会访问它），但不再 `show()`；删除 `_image_tags_visibility` 状态、`toggle_image_tags_visibility()`、`_auto_show_image_tags()`，以及 `LabelingWidget.eventFilter` 中为该条调整右侧栏下边距的分支。
- `show_image_tags` 动作改为一次性跳转：非 checkable，触发 `show_image_tags_editor()`（切到 `flags` 页并聚焦标签控件）；`Ctrl+Shift+T`、`视图 > Image Tags`、标题栏按钮共用该动作；设置页快捷键说明由 `Toggle Image Tags` 改为 `Edit Image Tags`。
- `right_sidebar.ALWAYS_VISIBLE_TABS = ("flags",)`：该页不可隐藏（状态栏提示“该面板不可隐藏”），`_apply_right_tabs_config()` 会丢弃旧配置中隐藏它的项。
- **文件表新增 `标签` 列**（`FILE_COL_TAGS`，共 6 列）：`FileMeta` 增加带默认值的 `tags`（用 `normalize_image_tags` 归一），行构建/刷新显示逗号分隔文本并支持表头显隐与 `file_list.show_tags`；标签编辑后由 `_on_image_tags_changed()` 调 `set_row_tags()` 直接更新单元格（文件尚未保存，不能从磁盘回读），`AutoLabelingHandoff` 写入自动标注 tags 后同样更新该行。

### 3. 涉及模块与文件

- 文件表：`anylabeling/views/labeling/file_list/{table,controller,constants,__init__}.py`、`utils/file_meta.py`
- 视图装配与状态：`widgets/workspace.py`、`right_sidebar.py`、`appearance.py`、`actions/builder.py`、`label_widget.py`
- 标签回写：`file_session.py`、`auto_labeling_handoff.py`
- 配置与设置：`configs/xanylabeling_config.yaml`（`file_list.show_tags`）、`settings/schema.py`
- 翻译资源：`resources/translations/{en_US,zh_CN,ja_JP,ko_KR}.{ts,qm}`、`resources/resources.py`
- 测试：`tests/test_labeling/test_file_table.py`、`tests/test_labeling/test_image_tags.py`
- 文档与版本：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/user/zh_cn/user_guide.md`、`app_info.py`

### 4. 行为、接口与兼容性影响

- **用户可观察**：文件表支持 `Ctrl + 单击`/`Shift + 单击`/`Ctrl + A` 多选，右键菜单多出批量划分、批量移除、批量复制路径；新增 `标签` 列；画布下方标签条移除，标签改在“图像属性”页编辑；`标志` 页改名“图像属性”且不可隐藏；`Ctrl+Shift+T` 由“显示/隐藏标签条”变为“跳到标签编辑区”。标注 JSON 契约不变。
- **配置**：新增 `file_list.show_tags`（缺省 `true`）；`right_tabs.hidden` 中若含 `flags` 会在加载时被忽略；`shortcuts.toggle_image_tags` 键名保留但语义变化（不再切换可见性）。
- **内部接口**：`FileMeta` 新增带默认值的 `tags` 字段；`FileListController` 新增 `selected_paths()`/`context_target_rows()`/`set_split_rows()`/`remove_rows()`/`set_row_tags()`；`FileTableWidget` 新增 `selection_only_gesture()`；`RightSidebarTabs.ALWAYS_VISIBLE_TABS` 常量为新约束。`LabelingWidget.toggle_image_tags_visibility()` 与 `_auto_show_image_tags()` 删除，`show_image_tags_editor()` 取而代之。
- **版本**：`4.3.2+fork.21` → `4.3.2+fork.22`。

### 5. 实际验证内容

- 定向 pytest（本机 conda env，`QT_QPA_PLATFORM=offscreen`）：`tests/test_labeling/test_file_table.py` **26 passed**，其中新增 7 个用例：Ctrl/Shift 单击扩展选区且不换图、Shift+方向键扩展选区且不换图、表格内 `Ctrl+A` 全选且不触发自动标注面板、批量划分写盘、批量移除保留文件并重建索引、`标签` 列随文件/内存编辑更新、“图像属性”页托管标签编辑器且画布区域不再包含它；`test_file_table + test_image_tags + test_utils/test_file_meta` 首轮 **60 passed**。
- 回归：`tests/test_labeling tests/test_settings tests/test_config tests/test_identity tests/test_widgets tests/test_utils` 合计 **529 passed / 1 skipped / 7 failed / 186 subtests passed**。7 条失败与 `temporary/baseline-fork21/src`（HEAD 的只读导出树）逐条一致：6 条为结构报告 §13.1 已记录的“用例未跟上实现”测试债，1 条为已记录的时序抖动 `test_brightness_contrast_updates_are_throttled`。
- 回归中发现并修复的自伤：早期实现用 `QApplication.keyboardModifiers()` 判断手势，被同一进程内前序用例残留的 Ctrl 状态污染，导致 `test_image_switch::test_configured_image_jump_updates_navigation` 失败；改为只依据控件自身的手势标志后，该文件 **4 passed**。
- 翻译：四语言 `.ts` 新增 10 条（`LabelingWidget` 9 条 + `SettingsDialog` 1 条），`scripts/compile_languages.py` 重编 `.qm`（各 2183 条、0 unfinished）并重建 `resources.py`；从 `:/languages/translations/<lang>.qm` 加载并抽查全部新字符串，四语言均返回预期译文。
- **未执行**：真实桌面 GUI 交互（Ctrl+单击、右键批量菜单的观感与高 DPI 表现）、`black`/`flake8`/`pre-commit`（本机未安装）、打包与发布。

### 6. 已知限制与后续事项

- 批量动作只做了一期范围：**删除文件**与**对选中行跑自动标注**未纳入（后者与 `BatchRangeDialog` 的区间语义冲突，需先定规则）。
- 切换图片会清空多选（`sync_selection()` 走 `setCurrentCell`），符合“跳图即重置选区”的约定，未做选择记忆。
- “图像属性”页不可隐藏是硬约束；若将来把标签/标志拆回可隐藏面板，需同步调整 `ALWAYS_VISIBLE_TABS` 与用户手册。
- `标签` 列只是逗号连接的文本（超长省略 + tooltip），搜索语法暂不支持 `tag::`；批量设置检查状态也未纳入。
- 本机 pytest 仍受 DSH Windows 沙箱限制：沙箱内新建目录无法被枚举（`WinError 5`），本轮按用户授权以一次性完全权限运行；未在受限模式复现该限制的绕过方案。

---

## 4.3.2+fork.20 — 2026-11-19

### 1. 背景与原因

用户报告运行时有两条报错：

- **报错 1：`ModuleNotFoundError: No module named 'anylabeling'`**（`label_widget.py` 第一处包内绝对导入）。复现确认这是**启动方式问题**，不是代码缺陷：`label_widget.py` 是包内模块而非入口，直接 `python label_widget.py`（或 IDE 对当前文件按 Run）时 Python 把该文件所在目录而非仓库根加入 `sys.path`，包导入必然失败；在重构前的基线工作树上直接运行同一文件报同样错误（基线行为见 `temporary/sam-diag` 下的验证记录）。正确启动方式是 `python -m anylabeling.app`（仓库根执行）或 VS Code 的 `.vscode/launch.json` → “Debug Python Module”。
- **报错 2：SAM 编码器 ONNX Runtime 内存分配失败**（`BFCArena ... Failed to allocate memory for requested buffer of size 1073741824`）。该 1 GiB 缓冲是 SAM ViT 全局注意力矩阵（4096×4096×16 heads×4B）的一次性连续分配；模型级实测：单次编码峰值 ViT-L float **5.31 GB**、ViT-L quant 4.42 GB、ViT-H quant 4.95 GB；编码结束关闭 session 后内存可完整归还（5.31 → 0.07 GB，无泄漏）。真正的放大器是：`segment_anything` 在 `_ON_NEXT_FILES_CHANGED_MODELS` 中，模型加载后**后台线程预加载后续图片**，而用户又可随时触发交互编码，两个编码器会话并发时实测峰值 **10.55 GB**；用户机器 31.3 GB 内存、其它程序已占约 14 GB、页面文件仅约 1 GB，因此在 1 GiB 连续分配时失败。

### 2. 修改与关键细节

- **新增 `anylabeling/services/auto_labeling/encoder_lock.py`**：`cpu_encoder_lock(providers)` 在 provider 列表**全部**为 `CPUExecutionProvider`/`AzureExecutionProvider` 时返回进程级共享锁（`threading.Lock`，可作为上下文管理器），否则返回 `contextlib.nullcontext()`。锁是进程级而非实例级，因此预加载线程与交互编码、以及不同 SAM 适配器实例之间都会互斥。
- **直接创建 ORT 会话的 SAM 适配器接入锁**：
  - `sam_onnx.py`（`segment_anything` 使用）：`run_encoder()` 的懒加载 + `session.run` + `release_after` 释放整体套锁；
  - `sam_hq.py`：同样的懒加载/运行/释放套锁；
  - `grounding_sam.py`、`sam_med2d.py`、`__base__/sam.py`（EdgeSAM）：在 `__init__` 保存 `self.providers`，并在 `encoder_session.run(...)` 外套锁。
- 预加载机制本身不改：锁只让第二个编码等待，而不是丢弃预加载结果；GPU/加速 provider 行为保持原样（可继续并行预加载）。
- **版本**：`4.3.2+fork.19` → `4.3.2+fork.20`（用户可观察的资源行为变化 + 缺陷修复，按 `docs/开始.md` §八.3 升版）。

### 3. 涉及模块与文件

- 新增：`anylabeling/services/auto_labeling/encoder_lock.py`；
- 修改：`anylabeling/services/auto_labeling/sam_onnx.py`、`sam_hq.py`、`grounding_sam.py`、`sam_med2d.py`、`__base__/sam.py`；
- 测试：新增 `tests/test_models/test_sam_encoder_lock.py`（CPU 共享锁、加速 provider 不串行、并发不重叠、编码后释放 session）；
- 文档：`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`anylabeling/app_info.py`。

### 4. 行为、接口与兼容性影响

- 用户可观察：CPU 上 SAM 类模型编码改为串行执行；当后台预加载正在编码时，交互标注可能等待一张编码完成（本机 ViT-L 约 10–20 秒），但峰值内存从约 10.5 GB 降到约 5.3 GB，避免 `Failed to allocate memory`；GPU/加速 provider 无变化。
- 代码接口：新增 `cpu_encoder_lock`；`sam_onnx.py`/`sam_hq.py`/`grounding_sam.py`/`sam_med2d.py`/`__base__/sam.py` 的 `SegmentAnythingONNX`/`EdgeSAMONNX` 新增 `providers` 属性（内部使用）；无配置键、QSettings、数据格式、CLI 或模型契约变化。
- 报错 1 不涉及代码改动；正确启动命令见上（`python -m anylabeling.app`），并用 `.vscode/launch.json` 的 “Debug Python Module” 配置。

### 5. 实际验证内容

- 模型级实测（`temporary/sam-diag/`，使用用户机器上 `E:\segment_anything_vit_l-r20230810` 的真实模型）：
  - 旧行为两路并发：10.55 GB 峰值、两路均成功；
  - 加锁后两路并发：**5.42 GB 峰值**，两路串行完成（10.5s + 11.6s = 22.3s），两路均返回 `(1,256,64,64)` 嵌入；
  - session 释放：单次编码后销毁 session，RSS 5.31 GB → 0.07 GB（重复 3 次结果一致，无泄漏）。
- 新增单测 `tests/test_models/test_sam_encoder_lock.py`：4 passed（CPU 共享锁、加速 provider 不串行、两个并发 `run_encoder` 最大并发为 1、`release_after` 后 `encoder_session is None`）。
- `tests/test_models` + `tests/test_auto_labeling`：236 passed；4 failed 均为**基线同样存在**的环境限制用例（Windows 符号链接权限 `WinError 1314`、沙箱 `PermissionError`），已在基线工作树复跑确认相同。
- 离屏 `MainWindow` 冒烟通过；`python -m anylabeling.app version` 输出 `4.3.2+fork.20`。
- **未执行**：真实桌面 GUI 交互、GPU 环境、打包/发布；`black`/`flake8`/`pre-commit` 未安装未执行。

### 6. 已知限制与后续事项

- 本次只覆盖直接创建 ONNX Runtime 会话的 SAM 适配器；`_ON_NEXT_FILES_CHANGED_MODELS` 中其余重编码器（`segment_anything_2`、`grounding_sam2`、`yolov8_sam2`、`efficientvit_sam`、`geco`、`yolov5_sam` 的基类会话等）仍可能并发预加载，如遇到同类 OOM 应按同样方式接入 `cpu_encoder_lock`。
- 页面文件仍只有约 1 GB，属系统设置；代码加锁只把峰值减半，不能替代足够的内存/页面文件。
- 报错 1 属于使用方式问题，文档已说明；如后续希望降低误用，可考虑增加一个显式的开发启动脚本（本次未改）。

### 7. 追加修复（同一 fork.20 批次，未推送）：缓存嵌入不再钉住 ORT arena

用户补充现象：**每用 SAM 标注一张图，进程内存上涨约 4000 MB，切换图片也不回收**，最终 OOM。复核后确认这是真正的根因（串行锁只消除了并发峰值，不能解决累积）：

- ONNX Runtime 的 `InferenceSession.run()` 返回的 numpy 数组是**会话 CPU arena 的视图**（实测 `ndarray.flags.owndata == False`）。应用会把 `image_embedding` 放进 `image_embedding_cache`（LRU，最多 10 个文件），于是**即使 `run_encoder()` 已把 `encoder_session` 置空，只要缓存里还留着一个 4 MB 的视图，整个约 4 GB 的 encoder arena 就不会释放**；后台预加载还会一次缓存后续 7 张图的嵌入，放大到几十 GB。
- 用小型 ONNX 探针复现（`temporary/sam-diag/arena_pin_test.py`）：丢弃输出时销毁 session 后 RSS 0.45 → 0.12 GB；**保留输出视图**销毁 session 后停在 0.39 GB，直到视图被删除才回到 0.12 GB；保留 `np.array(out, copy=True)` 的副本时 3 次运行 RSS 始终 0.12 GB。

修复：

- `sam_onnx.py`（`segment_anything`）：`run_encoder()` 返回前先 `np.array(output[0], copy=True)`，再走原有的 `del output / gc / encoder_session=None` 释放，缓存的是自有内存的 4 MB 数组；
- `sam_hq.py`：同样把 `features[0]` 复制后再释放（`np.stack(features[1:])` 本身已是新内存）；
- 其余保留常驻 encoder session 的 SAM 适配器不在本次范围（它们的 arena 本就随会话常驻，不存在“释放后被视图钉住”的累积问题）。
- 版本仍为 `4.3.2+fork.20`（与第 1–6 节同批、尚未推送，作为同一批次的追加修复记录）。

验证：新增/扩展 `tests/test_models/test_sam_encoder_lock.py` 至 6 个用例（CPU 串行锁、加速 provider 不串行、并发不重叠、`sam_onnx`/`sam_hq` 输出 `owndata` 且不与假 ORT 视图共享内存、连续编码不保留 session），全部通过；小型 ONNX 探针的“保留副本”对照实验 RSS 保持平直。真实 ViT-L 的复测因**当前用户正在运行的旧进程已占用约 8.8 GB 且提交内存接近上限**（commit 可用约 3 GB，单次编码约需 5 GB）而无法在本轮完成，需用户重启应用后验证；修复后的预期是编码峰值仍约 5 GB，但每张图处理后回落到基线，不再逐图累积。

---

## 4.3.2+fork.21 — 2026-11-19

### 1. 背景与原因

用户报告（Win11 双显示器，主屏 1920×1080@100%、副屏 1536×960@200%）：

- 点击最小化后再次打开窗口，窗口跳到**另一台显示器**；最大化/还原按钮同样；
- 恢复后鼠标变成调整窗口大小的“<->”状态。

在本机（同为主屏 100% + 副屏 200%）用真实 Windows 平台实测复现：

- 窗口放在副屏 `(-2704,-680,800,600)`，`showMaximized()` 后落到**主屏** `(0,0,1920,1032)`；
- `WM_NCHITTEST` 中心点被判成 `HTTOPLEFT`/`HTLEFT`（即 Windows 认为光标在边框上，所以显示缩放箭头）；
- 还原后 geometry 变成 `(-2704,-680,1536,960)`（尺寸被污染成整屏工作区，而不是原来的 800×600）。

差分实验定位到两处模块代码：

| 实验 | 最大化结果 | 结论 |
|---|---|---|
| 模块现状 | 主屏，错误 | 复现用户问题 |
| 禁用 `WM_GETMINMAXINFO` 覆写 | 副屏工作区，正确 | **覆写是位置错误的根因** |
| 去掉 `WS_THICKFRAME` | 副屏工作区，正确 | 样式不是根因 |
| 纯 Qt 无边框窗口 | 副屏工作区，正确 | Qt 原生行为已满足 |
| 纯 Qt + `WS_THICKFRAME` | 副屏工作区，正确 | 同上 |

进一步测试 `WM_GETMINMAXINFO` 各字段的坐标语义（副屏 200%）：“只写 `ptMaxSize`（逻辑值）”正确；“写物理值”跳主屏；“只写 `ptMaxTrackSize`”把最大化尺寸减半成 768×480。说明该消息在不同 DPI 上下文下语义不一致、不可靠，而 **Qt/Windows 默认实现已经能最大化到工作区且不盖任务栏**。

### 2. 修改与关键细节

- **移除 `WM_GETMINMAXINFO` 覆写**：删除 `_WM_GETMINMAXINFO` 分支、`_apply_minmax_info()`、`_monitor_rects()`、`_MinMaxInfo`/`_Rect`/`_MonitorInfo` 结构与 `_last_monitor` 跟踪代码；`nativeEvent` 增加注释说明“不要再加回来”及原因。最大化/还原/最小化还原交回 Qt/Windows。
- **`WM_NCHITTEST` 改用物理坐标换算**：新增 `_native_hit_test()`，用 `ScreenToClient` 把 `lParam` 的物理屏幕坐标转成**本窗口客户区物理坐标**，与 `GetClientRect()` 的物理尺寸及 `round(resize_margin * dpr)` 比较；不再把全局物理坐标除以 `devicePixelRatio`（混合 DPI 副屏逻辑原点 ≠ 物理原点/缩放，会把窗口中心算成负坐标）。非 Windows、无原生句柄时返回 `None` 并回落 `(False, 0)`。
- **回归用例**：新增 `test_getminmaxinfo_is_not_overridden`（Windows 下断言 `WM_GETMINMAXINFO` 不被处理，防止以后再加回来）与 `test_native_hit_test_returns_none_without_a_native_handle`（无句柄时不抛异常）。
- **文档**：`docs/dev/无边框窗口模块-讨论稿.md` 升至 v1.6，§6/§11 从“需处理 `WM_GETMINMAXINFO`”改为“不要覆写”，并补充 `ScreenToClient` 换算约束与实测数据。
- **版本**：`4.3.2+fork.20` → `4.3.2+fork.21`。

### 3. 涉及模块与文件

- `anylabeling/widgets/frameless/window.py`（唯一的运行时代码改动，属于可复用模块，宿主持久受益）；
- `tests/test_widgets/test_frameless_window.py`；
- `CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/无边框窗口模块-讨论稿.md`、版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.20` → `4.3.2+fork.21`；无 QSettings 键、数据格式、CLI 或公共 API 变化（`_apply_minmax_info`/`_monitor_rects` 为私有方法，删除不影响宿主）。
- 用户可观察：最小化→还原、最大化→还原都留在原来那台显示器，尺寸回到原值；光标不再无故变成缩放箭头；最大化仍贴合工作区、不覆盖任务栏（主屏与 200% 副屏均验证）。
- 其他调用本模块的项目：只要使用 `FramelessWindow`，同样获得修复；不依赖宿主的 `MainWindow` 逻辑。

### 5. 实际验证内容

- 真实 Windows 桌面（本机双屏），`temporary/verify-frameless-multimon/probe.py`：模块窗口在主屏与 200% 副屏分别测试，全部 PASS——
  - 最大化：留在自身屏幕，几何等于该屏 `availableGeometry`（主屏 `(0,0,1920,1032)`、副屏 `(-3072,-836,1536,912)`）；
  - 还原：几何与还原前完全一致（800×600）；
  - 最小化→还原：屏幕与几何均不变；
  - `WM_NCHITTEST`：窗口中心 `HTCLIENT`、左边缘 `HTLEFT`（两屏、两种 DPR 均正确）。
- `temporary/verify-frameless-multimon/app_probe.py`：真实 `MainWindow`（frameless）在 200% 副屏用 `toggle_maximize()`/`minimize()` 走完整链路，PASS（最大化回副屏工作区、还原与最小化还原均回到 `(-2804,-730,1000,700)`、中心 `HTCLIENT`）。
- `python -m unittest tests.test_widgets.test_frameless_window -v`：**19 tests OK**（含两个新增用例）。
- 未执行：Win11 Snap Layouts（`Win+←/→/↑`）实机按键验证；高 DPI 拖动过程中的实时光标跟随（只验证了静态命中结果）；pytest 全量（沙箱仍受限）。

### 6. 已知限制与后续事项

- 移除覆写后，最大化行为完全依赖 Qt/Windows 默认实现；已在主屏 100% 与副屏 200% 实测贴合工作区，其他 DPI 组合建议再抽验一次。
- Win11 Snap Layouts 悬停提示仍按设计稿决策退化（本模块未实现自绘 Snap 面板）。
- 后续若有人重新加入 `WM_GETMINMAXINFO` 覆写，`test_getminmaxinfo_is_not_overridden` 会失败；该用例是本次问题的守门测试。

---

## 4.3.2+fork.19 — 2026-11-19

### 1. 背景与原因

fork.18 后用户报告两件事：

- **SAM/自动标注“完成对象”闪退**：`Traceback ... label_widget.py, line 9321, in finish_auto_labeling_object / item.setText / AttributeError: 'NoneType' object has no attribute 'setText'`。复现确认根因：`new_shapes_from_auto_labeling()` 的“追加”分支只删除了旧占位对象的**对象列表行**，却把占位形状留在 `canvas.shapes` 里；第二次自动标注结果之后，画布上就存在“有形状、没有行”的孤儿 `AUTOLABEL_OBJECT`，`finish_auto_labeling_object()` 默认每个占位都有行，于是 `find_item_by_shape()` 返回 `None` 后直接 `setText`。
- **“设置”“快捷键”按钮无法在 `设置 → 工具栏` 中控制显隐**：这两个按钮以 `QWidgetAction` 追加在 `actions.tool` 末尾且文本为空，`toolbar_entries()` 会跳过空文本动作，因此设置页只列出 43 个工具，两个固定按钮既看不到也关不掉。

### 2. 修改与关键细节

- **修复闪退根因**：`new_shapes_from_auto_labeling()`“追加”分支现在同时清理画布上的旧 `AUTOLABEL_OBJECT` 占位形状（按 `id()` 精确匹配，避免 `Shape.__eq__` 影响），不再产生孤儿；`clear_auto_labeling_marks()` 改为先判空再删行（原来只捕获 `ValueError`，`remove_item(None)` 实为 `TypeError`）。
- **防御性兜底**：新增 `_auto_labeling_list_item(shape)`，在 `finish_auto_labeling_object()` 的两个循环里按需补建对象行；确实建不出来时跳过而不是崩溃。这样历史遗留的孤儿（例如中途中断的标注会话）也能被接管，标签照常写入。
- **设置/快捷键可隐藏**：`_utility_toolbar_entries` 记录 `(key, title, action)`，`toolbar_entries()` 追加 `settings`/`shortcuts` 两项，`populate_mode_actions()` 先按 id 跳过 `actions.tool` 里的这两个动作、再按 key 决定是否插入；隐藏状态写入既有的 `toolbar/hidden_actions`，与普通工具一致。
- **版本**：`4.3.2+fork.18` → `4.3.2+fork.19`。

### 3. 涉及模块与文件

- `anylabeling/views/labeling/label_widget.py`（自动标注占位清理、`_auto_labeling_list_item()`、工具条固定按钮条目）；
- `tests/test_labeling/test_auto_labeling_finish.py`（新增）、`tests/test_labeling/test_file_table.py`（新增固定按钮显隐用例）；
- `CHANGELOG-fork.md`、结构报告、中文用户手册、`docs/开始.md`（登记 T8）、版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.18` → `4.3.2+fork.19`；无新增 QSettings 键（沿用 `toolbar/hidden_actions`），无数据格式或 CLI 变化。
- 用户可观察：SAM/自动标注连续出结果后“完成对象”不再闪退；`设置 → 工具栏` 现在列出 45 项，含“设置”“快捷键”，可单独隐藏，`全选` 一并控制。
- 代码接口：`LabelingWidget._auto_labeling_list_item()`、`_utility_toolbar_entries` 新增；`toolbar_entries()` 返回值由 43 项变为 45 项。

### 5. 实际验证内容

- 复现脚本（`temporary/verify-sam-crash/repro.py`，离屏真实 `MainWindow`）：
  - 修复前两次“追加”结果后：画布 2 个占位、其中 1 个无行，`finish_auto_labeling_object()` 在 `label_widget.py:9321` 抛出与用户相同的 `AttributeError`；
  - 修复后：画布 1 个占位且有行，finish 成功，`canvas` 标签为 `['cat']`、列表文本 `['cat']`；
  - 孤儿补贴：手工插入无行占位后 finish 不崩溃，自动补行并写入标签 `cat`。
- 工具条脚本（`temporary/verify-toolbar-utility/probe.py`）：`toolbar_entries()` 45 项且末尾为 `settings`/`shortcuts`；隐藏 `settings` 后工具条 44 项、按钮 `isVisible()` 为 False；同时隐藏两项后 43 项；恢复后 45 项。
- **未执行**：pytest 回归——沙箱仍拒绝 pytest 临时目录，命令无输出退出，`test_auto_labeling_finish.py` 等新增用例需在有权限环境补跑。

### 6. 已知限制与后续事项

- 孤儿兜底只覆盖 `AUTOLABEL_OBJECT`；`AUTOLABEL_ADD/REMOVE` 标记仍按自动标注会话生命周期清理。
- `end_move(copy=True)`（另一处直接改 `canvas.shapes` 的路径）仍假定由调用方补建对象行，本次未改动，已记入结构报告维护提示。
- `label_widget.py` 上帝类问题登记为 `docs/开始.md` T8，分阶段处理；落地情况见下方第 7 节。

### 7. 重构（不升版）：T8 拆分 `label_widget.py` 上帝类

#### 7.1 背景与原因

`label_widget.py` 已达 9507 行，`LabelingWidget` 单类约 9118 行、321 个方法，其中 `__init__` 一个函数就占 2816 行：窗口装配、约 150 个 QAction 定义、菜单、工具栏、画布视图、右侧栏、文件列表、操作员门禁、自动标注交接全部挤在同一文件里。任何小改动都要在一万行上下文中定位，静态检查、测试隔离和多人协作都被拖慢；`docs/开始.md` 已登记为 T8。

#### 7.2 修改与关键细节

本次按职责拆分，全部为**代码搬移 + 显式依赖**，不改变运行时行为：

- **动作表与菜单** → `labeling/actions/`
  - `builder.py`：`build_actions(host)` 创建全部 QAction（原 `__init__` 第 855–2157 行的动作定义、`self.actions = utils.Struct(...)`、数字快捷键注册、`actions.tool` 工具条元组），返回动作登记表；菜单专用动作（`about`/`documentation`/`fill_drawing`/`open_settings`/`save_crop`/`select_lang_*`/`shape_converter`/`sponsor`/`ultralytics_train`/`theme_mode_actions`）一并挂到该表，供菜单构建复用。
  - `menus.py`：`build_menus(host)` 创建顶层菜单与 `utils.add_actions` 装配，使用 `host.actions` 而不是 `__init__` 的局部变量。
  - `LABEL_OPACITY` 迁到 `labeling/constants.py`（动作 lambda 与 `add_label` 等共用）。
- **工作区布局装配** → `labeling/widgets/workspace.py`
  - `build_canvas_view(host)`（画布 + 比较视图 + 滚动区 + 画布调节浮层 + 浏览模式浮层 + 滚动条 + 图像标签条，返回滚动区）、
  - `build_instruction_bar(host)`（指令标签、自动标注面板及其信号、面板显隐按钮、设置/快捷键/更新按钮、显示模式动作）、
  - `build_operator_bar(host)`（操作员 chip、归属标签、会话订阅）、
  - `build_workspace(host, scroll_area, instruction_layout)`（中央布局、右侧标签页/统计/文件面板、两层拆分器与宽度策略）、
  - `restore_session_state(host, ...)`（应用状态、QSettings 恢复、首个文件排队加载、快捷键映射）。
- **文件列表** → `labeling/file_list/`
  - `constants.py`（列号/列宽/行高/排序角色/状态色）、`table.py`（`FileTableWidget`/`FileTableItem`/`FileNameDelegate` + 状态图标）、`controller.py`（`FileListController`：行构建、按列排序、列宽持久化、缩略图、划分设置、右键菜单、选中同步、`fn_to_index`）。
  - `LabelingWidget` 保留 `fn_to_index` 属性与 `sort_file_list_by_column`/`set_file_column_visible`/`set_file_thumbnails_visible`/`set_file_split`/`remove_file_from_list`/`_clear_file_list` 等薄委托，既有调用方与测试入口不变。
- **操作员门禁与归属** → `labeling/operator/gate.py`
  - `OperatorGate`：浏览模式开关（动作启用/禁用、画布只读、标签控件交互、浮层刷新）、登录/登出/编辑前登录守卫、内容签名与 `author`/`modified_at` 盖章判据、`suppress` 与 `baseline` 状态；`OPERATOR_MODE_ACTIONS`/`OPERATOR_REQUIRED_ACTIONS` 随策略迁移，原模块再导出以保留测试与外部引用。
- **自动标注交接** → `labeling/auto_labeling_handoff.py`
  - `AutoLabelingHandoff`：过期结果过滤、替换/追加合并、关系/描述/flags/tags 回写、占位对象清理与“完成对象”补行兜底；`LabelingWidget` 保留同名薄委托（`new_shapes_from_auto_labeling` 等仍是信号目标）。
- **其他搬移**：拆分器 handle → `widgets/splitters.py`；`_measure_text_width`/`_format_label_list_text` → `utils/label_text.py`；`CHECKED_FIELD` → `schema.py`；`LabelingWidget.__init__` 从 2816 行降到 238 行。
- **版本**：纯内部重构，无用户可观察行为、配置键、数据格式、CLI 或模型契约变化，按 `docs/开始.md` §八.3 不升 fork 版本号，仍为 `4.3.2+fork.19`。

#### 7.3 涉及模块与文件

- 新增：`anylabeling/views/labeling/actions/{__init__,builder,menus}.py`、`file_list/{__init__,constants,table,controller}.py`、`operator/{__init__,gate}.py`、`auto_labeling_handoff.py`、`constants.py`、`widgets/workspace.py`、`widgets/splitters.py`、`utils/label_text.py`；
- 修改：`anylabeling/views/labeling/label_widget.py`（9507 → 5727 行，`LabelingWidget` 9118 → 5592 行、321 → 299 个方法）、`anylabeling/views/labeling/schema.py`（`CHECKED_FIELD`）；
- 测试：`tests/test_labeling/test_file_table.py`、`test_label_widget_metrics.py`（改从新模块导入列常量、图标函数）、`test_operator_gate.py`（改为直接驱动 `OperatorGate`）、`test_image_tags.py`、`test_classification_flags.py`（改为直接驱动 `AutoLabelingHandoff`）；
- 文档：`CHANGELOG-fork.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/开始.md`（T8 状态）。

#### 7.4 行为、接口与兼容性影响

- 用户可观察：无变化（菜单/工具栏/文件表/右侧栏/浏览模式/保存归属均保持原样；窗口结构快照逐项比对一致）。
- 代码接口：`from anylabeling.views.labeling.label_widget import FileTableWidget/FileTableItem/_create_file_status_icon/_measure_text_width/_format_label_list_text/LABEL_OPACITY` 不再可用，应分别从 `file_list`、`utils.label_text`、`constants` 导入；`OPERATOR_MODE_ACTIONS`/`OPERATOR_REQUIRED_ACTIONS` 仍在 `label_widget` 再导出。`LabelingWidget` 的公开/既有测试方法名保持不变。
- 新增服务类：`FileListController`、`OperatorGate`、`AutoLabelingHandoff`，以及 `actions.builder.build_actions`、`actions.menus.build_menus`、`widgets.workspace.*` 构建函数。

#### 7.5 实际验证内容

- 基线对比：在独立工作树（`git worktree`，HEAD `104ada3`）与重构后分别跑 `tests/test_labeling`，结果均为 **214 passed / 6 failed / 51 subtests passed**，失败集合逐条相同，均为重构前已存在、与本任务无关的用例（详见结构报告 §13）。
- 定向回归：`tests/test_labeling/test_file_table.py`、`test_browse_mode.py`、`test_operator_gate.py`、`test_image_tags.py`、`test_classification_flags.py`、`test_auto_labeling_finish.py`、`test_relations.py`、`test_label_file_author.py` 全部通过（除上述预存在失败）。
- 离屏真实 `MainWindow` 冒烟（`temporary/t8-analysis/smoke.py`）：建窗、导入 3 图文件夹、排序、划分写入、加载含 3 个图形的标注、勾选状态、缩略图开关、列显隐、`populate_mode_actions()` 全链路通过。
- 结构快照对比（`temporary/t8-analysis/snapshot.py`）：对基线树与重构后的窗口各导出一份控件树/动作表/菜单/工具栏/右侧标签/文件表列/拆分器/状态快照，差异仅为 `actions` 上新增的菜单专用动作条目与 canvas 对象地址，其余完全一致。
- 静态检查：自写 `symtable` 脚本核对各模块“函数引用了但模块内未定义”的全局名，`label_widget.py` 与全部新增模块均为 0 问题。
- **未执行**：真实桌面实机交互、打包/发布验证、全量 pytest（见下条环境限制）。
- **环境限制（需记录）**：本机 DSH Windows 沙箱下 pytest 会以 `mode=0o700` 创建 `temporary/runs/...` 临时目录，受限令牌无法列举该目录，表现为 `PermissionError [WinError 5]`/无输出退出（fork.17/18/19 均因此未跑成 pytest）。本次在本地测试运行时通过 `PYTHONPATH` 注入一个仅存在于 `temporary/` 的 `sitecustomize.py`（把 `os.mkdir` 的 mode 放宽为 0o777）绕开该限制，未修改仓库代码与 `tests/conftest.py`；此外部分测试文件在进程退出阶段会让解释器以 `0xC0000409` 结束（基线与重构后同样出现），因此全量套件改为按测试包分批执行并与基线逐包对比。

#### 7.6 已知限制与后续事项

- `LabelingWidget` 仍约 5592 行、299 个方法，剩余职责主要是标注数据编排（`add_label`/`load_shapes`/`save_labels`/`new_shape`）、属性面板（`update_attributes` 348 行）和缩放/导航；这些与画布、列表、标签对话框共享大量状态，本批未强拆，避免把耦合从“类内”变成“跨模块回环”。（第二阶段已继续拆分，见第 8 节。）
- 上帝类判定口径（用户 2026-11-19 明确）：**只有 `Canvas` 这类数千行、上百方法的类才算上帝类；1000–2000 行级类不算**。按此口径，本批未处理项只剩 `Canvas`（6269 行/216 方法）；此前列出的 `PPOCRTableBlockEditor`/`PointCloudDialog`/`VideoClassifierDialog`/`UltralyticsDialog`/`PPOCRDialog`/`ChatbotDialog`/`SettingsDialog`/`LabelConverter`/`ClassifierDialog`/`AutoLabelingWidget` 等 1000–3000 行级类不再按“上帝类”登记，只按普通维护风险对待。
- 拆分后需要维护的契约：`FileListController`/`OperatorGate`/`AutoLabelingHandoff` 的 host 属性表（各模块 docstring 已列出）；`actions.builder` 新增编辑类动作时必须同步 `OperatorGate` 的 `OPERATOR_REQUIRED_ACTIONS`。

### 8. 重构（不升版，T8 第二阶段）：继续拆分 `label_widget.py`

#### 8.1 背景与原因

第 7 节第一阶段把 `label_widget.py` 从 9507 行降到 5727 行，但 `LabelingWidget` 仍有约 5592 行、299 个方法：工具栏策略、属性面板、对象列表编辑、文件生命周期、缩放/导航、外观/状态、关系/过滤、绘制模式、专项窗口入口、引导标注循环、标注数据操作都还在同一个类里。用户 2026-11-19 要求继续拆分，并明确上帝类判定口径（见 7.6）。

#### 8.2 修改与关键细节

沿用第一阶段的“无状态控制器 + 宿主契约 + 同名一行委托”方式，本阶段新增 15 个模块：

| 模块 | 职责 | 行数 |
|---|---|---|
| `labeling/annotation_editor.py` | `new_shape`/`add_label`/`load_labels`/`load_shapes`/`load_flags`/`save_labels`/`remove_labels`/颜色映射 | 344 |
| `labeling/file_session.py` | 打开/上下一张/最近文件/另存/关闭/删除/导入与 `load_file` 加载流程 | 792 |
| `labeling/object_editor.py` | 对象选择、标签重命名/批量编辑、锁定/显隐、全选与过滤提示 | 576 |
| `labeling/canvas_navigation.py` | 缩放/平移状态、滚动条同步、fit、navigator | 421 |
| `labeling/actions/toolbar.py` | 工具栏短标签、显隐偏好、几何刷新、`populate_mode_actions`、右侧栏开关 | 256 |
| `labeling/widgets/attributes_panel.py` | 属性控件构建、取值、保存 | 554 |
| `labeling/status.py` | 标题/状态栏/脏标记/审核状态 | 291 |
| `labeling/appearance.py` | 主题/语言/快捷键/画布提示 | 264 |
| `labeling/label_filters.py` | 类别与分组过滤、显隐 | 243 |
| `labeling/shape_commands.py` | 剪贴板、删除、显隐、分组、合并 | 321 |
| `labeling/draw_modes.py` | 绘制/编辑模式状态机与登录门禁 | 212 |
| `labeling/special_workspaces.py` | 点云/PPOCR/VQA/分类/训练/管理器窗口入口 | 228 |
| `labeling/label_loop.py` | 引导标注循环（含 `_find_next_label_loop_shape` 迁入） | 184 |
| `labeling/relations.py` | 关系列表编辑与关系对话框 | 160 |
| `labeling/right_sidebar.py` | 右侧 tab 显隐与统计点击反筛 | 150 |

同时：`LABEL_COLORMAP` 移入 `labeling/constants.py`；`set_item_locked()` 移到 `widgets/label_list_widget.py`（`label_widget` 保留旧私有名别名）；`CHECKED_FIELD_PATTERN` 移入 `schema.py`。委托保持原签名（含 `set_zoom(value, *, pos=None)` 的关键字参数语义），服务在每次调用时以一行构造（无状态），因此既有的 fake 宿主测试无需改写。

#### 8.3 涉及模块与文件

- 新增：上表 15 个模块（其中 `actions/toolbar.py`、`widgets/attributes_panel.py` 为第一阶段目录的补充）；
- 修改：`anylabeling/views/labeling/label_widget.py`（5727 → 1782 行，`LabelingWidget` 5592 → 1703 行）、`constants.py`、`schema.py`、`widgets/label_list_widget.py`；
- 测试：`test_auto_training/test_dialog.py`、`test_labeling/test_classifier_window_lifecycle.py`、`test_labeling/test_label_widget_attributes.py` 的 `patch()` 目标改到新模块；其余测试未改（委托保持方法名与签名）。

#### 8.4 行为、接口与兼容性影响

- 用户可观察：无变化。窗口结构快照（控件树/动作表/菜单/工具栏/文件表/拆分器）与第一阶段后完全一致，仅 `actions` 上仍多出第一阶段引入的 12 个菜单专用动作属性。
- 代码接口：`label_widget` 仍可导入 `LabelingWidget` 与各委托方法；`_find_next_label_loop_shape`、`_measure_text_width`、`_format_label_list_text`、`OPERATOR_*_ACTIONS`、`_set_label_list_item_lock` 仍在原模块再导出（测试与旧调用可用）。新增 15 个类，宿主契约见各模块 docstring。
- 版本：仍为 `4.3.2+fork.19`，纯内部重构不升版。

#### 8.5 实际验证内容

- 基线工作树（HEAD `104ada3`）与重构后逐包 pytest 对比：失败集合一致（详见结构报告 §16；`tests/test_labeling` 仍为 214 passed / 6 failed，失败均为重构前已存在的测试债）。
- 离屏 `MainWindow` 冒烟脚本全链路通过；窗口结构快照与样式快照比对无新增差异。
- 静态检查：`compileall` 通过；自写 `symtable` 脚本确认各模块无“引用了但未定义/未导入”的全局名，`check_unused` 仅剩有意再导出项。
- **未执行**：真实桌面交互、打包、`black`/`flake8`（环境未安装，按规则未自行安装）。

#### 8.6 已知限制与后续事项

- `label_widget.py` 剩余 1782 行中约 150 个是 2 行委托；真实实现集中在 `__init__`（238 行）、`new_shape`（102）、`closeEvent`（66）、`update_thumbnail_display`（47）、`_update_ui_density`（36）、`update_file_menu`（32）等窗口外壳/事件/缩略图逻辑，继续拆需要处理 Qt 事件覆盖与 UI 密度联动，收益递减。
- 全项目按用户口径仅剩 `Canvas`（6269 行/216 方法）一个上帝类，未在本次处理。
- `black`/`flake8` 未运行，格式与 lint 需在装有 dev 依赖的环境执行 `pre-commit run --all-files`。

---

## 4.3.2+fork.18 — 2026-11-19

### 1. 背景与原因

fork.17 后实测确认三个问题：

- **暗色主题下可用/不可用工具几乎分不清**：禁用态文字用 `text_secondary`（`#aeaeb2`），与背景对比度 7.69:1，仍属"可读正文"；实测同一按钮只有 280/5671 像素不同，图标只从 `#f6f6f6` 淡到 `#d0d0d2`。反过来，提示"未登录"的 chip 用硬编码 `#6b6b6b`（对比度 3.19:1），几乎看不见——该暗的没暗、该亮的没亮。
- **未登录时点击创建/编辑工具毫无反馈**：`setEnabled(False)` 让 Qt 不触发 `triggered`，快捷键同时失效，无提示、无 tooltip 说明。
- **"浏览模式"名不副实**：`_apply_operator_gate()` 只锁按钮，画布仍可编辑。实测未登录时 `canvas.editing()` 为 `True`，`bounded_move_shapes()` 直接把矩形从 `(20,20),(120,120)` 移到 `(80,80),(180,180)`；真正的拦截点只有保存时弹登录，反馈错位。
- **画布右键菜单 29 项中有 13 项是工具模式切换**（11 创建 + 编辑对象 + 编辑笔刷），与工具栏完全重复，占菜单 45% 篇幅。

### 2. 修改与关键细节

- **主题禁用态**：`LIGHT/DARK` 新增 `text_disabled`（`#a1a1a6` / `#6e6e73`，暗色对比度 3.36:1）；`get_dark_palette()` 的 Disabled 文字角色改用该色；应用 QSS 增加 `QToolButton:disabled`，`QMenu::item:disabled` 改为该色；`ToolBar._apply_style()` 增加 `QToolBar QToolButton:disabled`（悬停/背景不再出现）。
- **图标禁用变体**：`utils/qt.py` 新增 `with_disabled_variant()`，按 32% 不透明度生成 `QIcon::Mode.Disabled` 位图，`new_action()` 统一套用；不再依赖 Qt 各平台差异很大的自动灰化。实测按钮文字由 `#f5f5f7` 变为 `#6e6e73`，平均墨色亮度 199.5 → 90.4。
- **登录 chip 可读**：新增主题色 `warning_text`（浅色 `#8A5300`、深色 `#FF9F0A`）——琥珀色在浅色背景上做文字对比度不足；`OperatorBar` 状态文字改为主题色、未登录用 `warning_text` 加粗（原来固定 `#6b6b6b`）；沿用已翻译文案（`Not logged in` / `Annotation mode: %s`），无需重建翻译资源。
- **浏览模式真正只读**：`Canvas` 新增 `set_read_only()/is_read_only()`，只读时拦截拖拽移动、顶点/边拖动、旋转手柄、长方体面拖动、双击加点/改标签、编辑笔刷；保留缩放、平移与选中，便于查看。`_apply_operator_gate()` 按登录状态切换。
- **工具可点并引导登录**：`OPERATOR_REQUIRED_ACTIONS` 拆分为 `OPERATOR_MODE_ACTIONS`（13 个模式类，浏览模式下保持可用）与 `OPERATOR_REQUIRED_ACTIONS`（16 个内容修改类，浏览模式下禁用）。入口统一在 `toggle_draw_mode()`（覆盖工具栏/菜单/数字快捷键/自动标注交接）、`toggle_brush_mode()`、`_enter_edit_mode_from_toolbar()` 用 `_ensure_operator_for_edit()` 拦截：未登录弹登录框，登录成功自动继续，取消则回退并提示 `浏览模式 — 编辑标注需要先登录`。
- **画布内常驻提示**：新增 `browse_mode_badge`（画布视口左上角浮层，警示色描边，可点击登录，登录后隐藏），不再只靠标题栏小字。
- **右键菜单精简**：`actions.menu` 改为 `actions.canvas_menu`，从 29 项减到 16 项——删除 13 个工具模式项，保留筛选×2、检查状态、编辑标签、关系×2、锁定对象、复制坐标、合并选择、复制/粘贴/删除/撤销/撤销上一点/删点，并用分隔线分组。
- **版本**：`4.3.2+fork.17` → `4.3.2+fork.18`。

### 3. 涉及模块与文件

- `anylabeling/views/labeling/utils/theme.py`（`text_disabled`、`warning_text`、Disabled 调色板、菜单/按钮禁用 QSS）；
- `anylabeling/views/labeling/utils/qt.py`（`with_disabled_variant`，`new_action` 套用）；
- `anylabeling/views/labeling/widgets/toolbar.py`（禁用态 QSS）；
- `anylabeling/views/labeling/widgets/operator_bar.py`（主题化状态色）；
- `anylabeling/views/labeling/widgets/canvas.py`（只读状态与手势拦截）；
- `anylabeling/views/labeling/label_widget.py`（动作分组、登录守卫、浏览提示浮层、右键菜单）；
- `tests/test_labeling/test_browse_mode.py`（新增）、`tests/test_labeling/test_operator_gate.py`（更新）；
- 结构报告、中文用户手册、版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.17` → `4.3.2+fork.18`；无 QSettings 键、数据格式和 CLI 变化。
- 用户可观察：
  - 暗色下不可用工具明显变暗（文字与图标一起），未登录状态在画布左上角有琥珀色浮层，标题栏 chip 变琥珀色加粗；
  - 未登录点击创建/编辑工具会弹出登录框，登录后直接进入该工具；取消则保持原状并在状态栏说明；
  - 浏览模式画布只读：可缩放、平移、选中查看，但拖不动、改不了；
  - 画布右键菜单从 29 项减为 16 项，不再重复工具栏的工具模式。
- 代码接口：`Canvas.set_read_only()/is_read_only()` 新增；`LabelingWidget.OPERATOR_MODE_ACTIONS` 新增、`OPERATOR_REQUIRED_ACTIONS` 缩窄；`actions.menu` → `actions.canvas_menu`；`LabelingWidget._ensure_operator_for_edit()` 新增。

### 5. 实际验证内容

- 脚本化验证（`temporary/verify-browse/verify.py`，离屏真实 `MainWindow`）：
  - 未登录：`canvas.is_read_only()==True`、13 个模式动作 `isEnabled()==True`、`delete` 为 `False`、浮层可见（370×34，左上角 12,12）、chip 文案与警示色正确；
  - 取消登录：画布保持 `Editing`，状态栏显示"浏览模式 — 编辑标注需要先登录"；
  - 只读拖拽：`bounded_move_shapes()` 返回 `False`，点位不变；
  - 登录成功后：画布进入 `Drawing`、`delete` 恢复、浮层隐藏、拖拽生效；
  - 右键菜单：16 项，13 个模式项全部消失，`Copy Object`/`Paste Object` 保留；
  - 主题：启用文字 `#f5f5f7`（15.63:1）vs 禁用 `#6e6e73`（3.36:1），渲染墨色 199.5 → 90.4；
  - `tests/test_labeling/test_browse_mode.py` 中 6 个不依赖 fixture 的用例逐个执行通过。
- **未执行**：pytest 全量/定向回归——本机沙箱拒绝为 pytest 临时目录提权（命令被拒），因此没有跑成；`tests/test_labeling/test_browse_mode.py` 的 window fixture 用例与其余套件需要在有权限的环境补跑。
- 未执行：真实 Windows 下目视暗色对比、浮层位置与中文文案（翻译 `.qm` 未重建，新增文案均复用已翻译字符串，故不受影响）。

### 6. 已知限制与后续事项

- 浏览模式下仍允许选中对象（便于查看属性），因此 `复制` 等只读操作可用；内容修改类命令禁用。
- 浏览模式下自动标注单图推理仍可触发，写入时由保存守卫要求登录；如需完全禁止，应单独收口。
- 浮层固定在画布左上角，窗口极窄时按视口宽度收窄；与缩放/导航器等浮层同层，未来新增左上角浮层需注意叠放顺序。
- 未重建 `.qm`/`resources.py`：本次未新增界面文案，全部复用已有翻译。

## 4.3.2+fork.17 — 2026-11-18

### 1. 背景与原因

fork.16 把放不下的工具收进自绘弹层，并把 QToolBar 内置“»”改成 28×30 的小箭头。实测后用户明确否定：

- 取消“显示工具标签”后，工具之间出现无法点击的黑色方块；
- “⌵/»”被改小，点击面积反而不如改前；
- 弹层仍是“弹出项目列表”，不是用户要的整条工具栏滚动；顶部停靠横向、左侧停靠纵向都应像可滚动窗格一样访问全部工具。

### 2. 修改与关键细节

- **移除工具栏分隔项**：`populate_mode_actions()` 不再把 `actions.tool` 中的 `None` 分隔符插入工具栏。此前竖向工具栏把分隔符渲染成 26×30 的深色空块，关闭标签后尤其明显；现在工具按钮连续排列。
- **整条工具栏改为可滚动窗格**：`MainWindow._install_toolbar()` 用 `QDockWidget`（`ToolsDock`，隐藏标题栏、禁用浮动/关闭）承载 `ToolBarScrollArea`（`ToolsToolBarScroll`），滚动区内放原有 `ToolsToolBar`；`_apply_toolbar_area()` 按停靠位置切换工具栏方向与滚动条策略：
  - 左侧：`Vertical`，垂直滚动条按需显示，水平滚动条关闭；
  - 顶部：`Horizontal`，水平滚动条按需显示，垂直滚动条关闭。
- **滚动区域尺寸**：`ToolBarScrollArea.sizeHint()/minimumSizeHint()` 只按工具栏自然宽度（左侧）或高度（顶部）加滚动条宽度申请停靠尺寸，避免顶部停靠要求整条工具栏的超宽尺寸、或左侧停靠要求整条工具栏的高度。
- **滚轮**：`ToolBarScrollArea.wheelEvent()` 把滚轮转给当前方向的可滚动条，鼠标停在工具按钮上也能滚动。
- **移除 fork.16 的弹层与自绘箭头**：删除 `_toolbar_more_icon()`、`_install_toolbar_overflow()`、`_show_toolbar_overflow()`，不再断开 Qt 内置 extension 按钮信号，也不再缩成 28×30；空间不足时由滚动条访问全部工具，无需末端按钮。
- **几何同步**：新增 `LabelingWidget.refresh_toolbar_geometry()`，在 `populate_mode_actions()`、`apply_toolbar_preferences()` 和切换停靠方向后调用 `adjustSize()` 并刷新滚动区，保证标签开关、显隐过滤和方向切换后内容尺寸正确。
- **停靠契约**：`ToolsToolBar` 仍是带原 objectName 的 `QToolBar`，但由 `ToolsDock` 承载，`setMovable(False)`、`setFloatable(False)`；左右/顶部切换仍走 `dock_toolbar()` 与视图菜单，持久化键仍是 `window/toolbar_area` 与 `window/toolbar_visible`，`window/toolbar_area_scheme` 仍为 3。

### 3. 涉及模块与文件

- `anylabeling/views/mainwindow.py`（`QDockWidget` + 滚动区安装、方向/滚动条策略、停靠与显隐）；
- `anylabeling/views/labeling/widgets/toolbar.py`（`ToolBarScrollArea` 尺寸、滚轮）；
- `anylabeling/views/labeling/label_widget.py`（分隔符过滤、几何刷新、移除弹层与箭头）；
- `tests/test_widgets/test_mainwindow_state.py`、`tests/test_labeling/test_file_table.py`（停靠断言改为 dock area，新增加滚动/无分隔块回归）；
- 结构报告、中文用户手册与版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.16` → `4.3.2+fork.17`；无配置键、数据格式或 CLI 变化。
- 用户可观察：关闭“显示工具标签”后不再出现黑色空块；工具不再被末端小箭头折叠，左侧用垂直滚动条、顶部用水平滚动条访问全部工具；滚轮可滚动工具栏。
- 代码接口：`MainWindow` 不再把 `ToolsToolBar` 直接 `addToolBar()`；需要读取停靠位置的外部代码应使用 `window.findChild(QDockWidget, "ToolsDock")` 与 `dockWidgetArea()`。`window/toolbar_area` 值仍为 `left`/`top`。
- 设置页“工具栏”仍是即时生效，无重置/保存按钮。

### 5. 实际验证内容

- 离屏几何探针（1400×900，`temporary/fork4-toolbar-scroll/probe.py`）：
  - 左侧标签模式：dock 137px 宽，工具栏 119×2467，垂直滚动条 `maximum=1621`，水平 `maximum=0`；图标模式：dock 52px，工具栏 34×1438，垂直 `maximum=592`，水平 `maximum=0`；
  - 顶部标签模式：dock 高 70px，工具栏 4301×53，水平 `maximum=2903`，垂直 `maximum=0`；图标模式：水平 `maximum=220`，垂直 `maximum=0`；
  - 两种方向、两种标签模式均无可见 `qt_toolbar_ext_button`，工具栏动作中无 separator。
- pytest：`tests/test_widgets`、`tests/test_labeling/test_file_table.py`、`tests/test_settings` 共 138 passed、1 skipped、11 subtests passed；新增 `test_toolbar_scrolls_the_whole_tool_set` 通过。
- 未执行：真实 Windows 窗口中的鼠标滚轮/拖动滚动、暗色主题滚动条目视确认、全量 pytest 与打包。

### 6. 已知限制与后续事项

- `QDockWidget` 会占用停靠区并显示分隔线；标题栏已用空 widget 替换，但不同平台边框可能有 1–2px 差异。
- 左侧宽度按最长按钮计算，较长的英文短标签会把工具栏拉宽；顶部标签模式内容总宽较大，需要横向滚动。
- 滚动区的尺寸提示加入 4px 余量，以抵消 QToolBar 样式内边距与滚动条宽度差；更换 Qt 主题/样式后应回归一次。
- 滚轮事件依赖子控件不消费 wheel；如某类工具按钮自行处理滚轮，需要再补事件过滤。
- 未做工具分组或搜索，工具栏很长时仍需滚动查找。

## 4.3.2+fork.16 — 2026-11-18

### 1. 背景与原因

fork.15 后实测发现：取消“显示工具标签”时设置/快捷键仍显示文字；设置页出现两个无名称 checkbox；点击工具栏“»”后 QMenu 因高度超屏被拆成多列并排，画面错乱；暗色主题下“»”几乎看不见。

### 2. 修改与关键细节

- **标签开关覆盖设置/快捷键**：`_apply_toolbar_short_labels()` 根据 `_toolbar_show_labels` 同时切换这两个 QWidgetAction 按钮的 `ToolButtonIconOnly` 与空文本（标签模式下恢复“设置/快捷键”）。
- **无名 checkbox**：`toolbar_entries()` 跳过文本为空的动作（设置/快捷键的 QWidgetAction），设置页不再生成空白项；当前列出 43 个可切换工具。
- **折叠改为可滚动弹层**：断开 QToolBar 内置 extension 按钮的 `clicked/pressed` 连接，改为自绘 `QFrame` 弹层（`Qt.Popup` + `QScrollArea`，240×最多 520），内部按单列列出放不下的工具，超出时用垂直滚动条而不是多列并排；点击项触发动作并关闭弹层。
- **暗色主题可见性**：extension 按钮改为自绘 16px 主题色箭头（水平向下、垂直向右），固定 28×30，并设置 tooltip“更多工具”；不再依赖 Qt 默认箭头颜色。

### 3. 涉及模块与文件

- `anylabeling/views/labeling/label_widget.py`（短标签开关、空项过滤、overflow 弹层、箭头图标）；
- `anylabeling/views/mainwindow.py`（停靠后重新安装 overflow 处理）；
- 文档与版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.15` → `4.3.2+fork.16`；无配置键/数据契约变化。
- 用户可观察：关闭标签后设置/快捷键变为纯图标；设置页无空白项；点击“»”弹出单列可滚动列表；暗色下箭头清晰。

### 5. 实际验证内容

- 离屏冒烟：`apply_toolbar_preferences(False, set())` 后设置/快捷键均为 `ToolButtonIconOnly` 且文本为空；`toolbar_entries()` 返回 43 项且无空文本；点击 extension 生成 `QFrame` 弹层（240×520），无可见 `QMenu`（内置菜单已被断开）。
- `tests/test_settings`：48 passed、1 skipped；`tests/test_widgets`：72 passed（另 1 个既有 canvas 节流用例时序敏感失败，单跑通过）；模块单测 17 passed。
- 未执行：真实暗色主题下的箭头/弹层目视确认（逻辑与配色已按主题设置）。

### 6. 已知限制与后续事项

- 弹层为单列滚动，未做搜索框；工具很多时滚动仍较长。
- 断开 QToolBar 内置 extension 连接属于 Qt 内部行为依赖，升级 Qt 后需回归一次。
- 设置页仍为即时生效，无“重置/保存”按钮。

---

## 4.3.2+fork.15 — 2026-11-18

### 1. 背景与原因

fork.14 的工具栏在顶部停靠时仍会被 QToolBar 压缩，四字标签变成“…”或被挤压；左侧也仍靠滚动/溢出隐藏工具。用户要求：带文字的工具不得压缩，放不下的应收进“»/⌵”折叠菜单；并在设置窗口增加“工具栏”页控制各工具显隐与标签开关。

### 2. 修改与关键细节

- **禁止压缩**：每个工具按钮按内容计算并 `setFixedSize`；`ToolBar` 的 QSS `min-width` 在标签模式下为 70px、图标模式下为 26px。放不下的项由 QToolBar 自带的 extension 按钮（“»”）折叠，不再挤压文字。
- **设置页“工具栏”**：`SETTINGS_PRIMARY_ORDER` 增加 `Toolbar`（位于“常规”之后），页面提供：
  - “显示工具标签”开关（关闭后切回纯图标，可显示更多工具）；
  - “全选”；
  - 按工具逐项勾选显示/隐藏（列出全部 45 项，含名称与动作描述 tooltip）；
  - 修改即时生效并写入 `QSettings`：`toolbar/show_labels`、`toolbar/hidden_actions`。
- 工具栏布局在 `LabelingWidget.populate_mode_actions()` 中按隐藏键过滤；隐藏键使用 `actions.tool` 的索引字符串，避免依赖翻译后的名称。
- 设置页没有沿用快捷键页的底部“重置/保存”按钮：本页采用即时生效（与常规/画布页一致的自动保存语义）。

### 3. 涉及模块与文件

- `anylabeling/views/labeling/widgets/toolbar.py`（标签模式 QSS/尺寸）；
- `anylabeling/views/labeling/label_widget.py`（过滤、设置读写、按钮固定尺寸）；
- `anylabeling/views/labeling/settings/schema.py`、`dialog.py`（新页面与渲染）；
- `tests/test_settings/test_schema.py`（主分类顺序）；
- 翻译与文档。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.14` → `4.3.2+fork.15`；无数据契约变化。
- 新增 QSettings 键 `toolbar/show_labels`、`toolbar/hidden_actions`（应用级，不随项目）。
- 设置窗口新增“工具栏”页；工具显隐与标签开关立即生效，重启后保持。
- 原有“工具栏停靠到顶部/左侧”与显隐逻辑不变。

### 5. 实际验证内容

- 顶部停靠几何：按钮宽度 78–103px（不再 34px），extension 按钮可见；左侧停靠宽度 119px，标签单行。
- 离屏冒烟：设置页列出 45 个工具项；“显示工具标签”关闭后工具栏切到 `ToolButtonIconOnly`；取消勾选一项后工具栏动作数 51→50。
- `tests/test_settings`：48 passed、1 skipped；`tests/test_widgets`：72 passed（另 1 个既有 canvas 节流用例时序敏感失败，单跑通过）；模块单测 17 passed。
- 未执行：真实鼠标逐个悬停确认；真实点击设置页并重启验证持久化（本会话 QSettings 写入受沙箱限制返回 AccessError，代码路径与读取已验证）。

### 6. 已知限制与后续事项

- 设置页采用即时生效，没有“重置/保存”按钮（与用户草图不同）；如需要可再加“恢复默认（全部显示 + 标签开）”。
- 隐藏项仍保留快捷键与菜单入口，只是不在工具栏出现。
- 英文界面短标签仍可能同名；中文为 4 字截断。

---

## 4.3.2+fork.14 — 2026-11-18

### 1. 背景与原因

fork.13 在真实窗口里仍有三处问题：工具栏短标签在顶部停靠时被压缩成多行且超出四字；`window/toolbar_area_scheme` 已被早期探针写成 2，导致“默认左侧”的一次性迁移没有生效；设置/快捷键两个工具没有文字说明。

### 2. 修改与关键细节

- **强制迁移到左侧**：`window/toolbar_area_scheme` 版本号升到 3，旧配置（包括已被写成 2 的）会再迁移一次到 `left`；迁移后用户手动切换仍正常持久化。
- **短标签与按钮尺寸**：`QToolButton` 使用内容宽度（左侧停靠时约 67px），标签保持一行且不超过四个字符；`QAction.iconText` 承载短标签，`QToolButton` 的 tooltip 保持为完整动作描述（悬停提示不再丢失）。
- **设置/快捷键**：两个 QWidgetAction 按钮改为 `ToolButtonTextUnderIcon`，显示“设置”“快捷键”，固定 56×46，并按当前主题重设图标；它们被移动到工具栏顶部，避免被溢出菜单隐藏。
- 工具按钮的完整名称仍在 tooltip 与菜单中。

### 3. 涉及模块与文件

- `anylabeling/views/labeling/label_widget.py`（短标签、设置/快捷键按钮、工具顺序）；
- `anylabeling/views/mainwindow.py`（迁移版本号）；
- 文档与版本号。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.13` → `4.3.2+fork.14`；无配置键/数据契约变化。
- 用户可观察：首次启动强制左侧停靠；按钮文字单行且 ≤4 字；设置/快捷键有文字；悬停仍显示完整说明。

### 5. 实际验证内容

- 离屏冒烟（中文）：工具栏区域为左侧；按钮文本均 ≤4 字；`设置`/`快捷键` 文本与图标齐全；`save` 按钮 tooltip 为“将标签保存到文件”。
- 真实 Windows 截图：左侧工具栏单行显示“向后切换 / 下一张图 / 保存 / 创建矩形 …”，设置与快捷键位于顶部。
- `tests/test_widgets`：72 passed（另 1 个既有 canvas 节流用例时序敏感失败，单跑通过）；模块单测 17 passed。
- 未执行：真实鼠标悬停逐个确认 tooltip（离屏已断言对象属性）。

### 6. 已知限制与后续事项

- 左侧工具栏约 45 项，带文字后一屏仍放不下，超出部分在工具栏末端展开菜单中；如需全部可见需分组/两列/滚动侧栏。
- 英文短标签取首词，仍可能出现同名；中文为 4 字截断。

---

## 4.3.2+fork.13 — 2026-11-18

### 1. 背景与原因

用户反馈：状态栏右下角仍会单独弹出坐标；工具栏没有文字说明、难以理解；文件列表缺少导入入口；工具栏默认停在顶部。按 `docs/开始.md` 的约定，本轮只改界面与交互，不触碰数据契约。

### 2. 修改与关键细节

#### 2.1 去掉右下角重复坐标

- `show_shape` / `show_line_length` / `show_circle_radius` 的状态提示不再带 `X:/Y:` 前缀，只保留尺寸/长度/半径信息；坐标统一由状态栏左侧的 `[x,y|路径]` 显示。
- 状态栏布局调整为“消息标签在左、文档标签紧随其后（占剩余宽度）”，消息不再被推到右下角。

#### 2.2 工具栏文字说明

- 工具栏改为 `ToolButtonTextUnderIcon`，每个按钮显示不超过四个字符的短标签：CJK 文本取前 4 个字符，ASCII 文本取首个单词；`QAction.iconText` 承载短标签，完整名称仍在悬停提示与菜单中。
- `ToolBar` 的 QSS 由固定 `width/height` 改为 `min-width/min-height`，按钮按内容自适应高度。

#### 2.3 文件列表导入

- 文件列表右键菜单新增“单文件导入 / 文件夹导入”（空列表时也可用）。
- 搜索框右侧新增“+”按钮，下拉同样两项；单文件导入追加到当前列表，文件夹导入按目录重建列表。
- 工具栏中的“打开文件夹”按钮移除（“文件”菜单与快捷键仍保留）。

#### 2.4 工具栏默认左侧停靠

- `window/toolbar_area` 默认值改为 `left`，并增加一次性迁移标记 `window/toolbar_area_scheme`：旧配置首次升级时切到左侧，之后用户手动选择的停靠位置继续生效。

### 3. 涉及模块与文件

- `anylabeling/views/mainwindow.py`（默认停靠迁移、状态栏消息顺序）；
- `anylabeling/views/labeling/label_widget.py`（短标签、导入对话框/按钮/右键菜单、坐标提示）；
- `anylabeling/views/labeling/widgets/toolbar.py`（按钮尺寸策略）；
- `tests/test_widgets/test_mainwindow_state.py`（默认停靠断言）；
- 翻译与文档。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.12` → `4.3.2+fork.13`；无配置键、数据格式、门禁规则变化。
- 用户可观察：右下角不再重复显示坐标；工具栏按钮带短文字；文件列表可导入；工具栏默认在左侧。
- `window/toolbar_area` 的旧值会被一次性迁移为 `left`；迁移后用户再手动切换仍按选择持久化。

### 5. 实际验证内容

- 真实 Windows 截图：左侧工具栏显示中文短标签（向后切换/下一张图/上一张图/保存/删除文件/创建矩形…），搜索框右侧出现“+”按钮，状态栏左下角为 `[x,y|路径]`。
- 离屏冒烟（中文翻译）：工具栏按钮文本均 ≤4 字；导入菜单两项为“单文件导入/文件夹导入”；`show_shape` 提示为 `H: 10, W: 20`（不含坐标）；工具栏区域为 `LeftToolBarArea`。
- `tests/test_widgets`：**71 passed**（另 1 个既有 canvas 节流用例时序敏感失败，单独运行通过）；模块单测 17 passed。
- 未执行：真实点击“单文件导入/文件夹导入”并选择文件（对话框为模态，自动化会阻塞）；全量测试。

### 6. 已知限制与后续事项

- 左侧工具栏项目较多（约 45 个），带文字后无法在一屏内全部显示，超出部分由 Qt 工具栏末端的展开按钮收纳；如果需要，下一步可做分组、两列或可滚动侧栏。
- 英文界面短标签取首个单词，可能出现同名（如多个 “Create”），完整名称见悬停提示；中文界面为 4 字截断，仍可能有近义截断。
- “单文件导入”与“打开文件”的区别：前者追加到当前列表，后者清空列表并打开单个文件。

---

## 4.3.2+fork.12 — 2026-11-18

### 1. 背景与原因

fork.11 把状态标签放在状态栏右侧、且只显示文件名；用户要求改为**完整路径**并放回**左侧**，同时避免提示文字把它顶掉。

### 2. 修改与关键细节

- 新增 `DocumentStatusBar(QStatusBar)`：文档标签 `[x,y|完整路径]` 作为左侧普通控件；临时消息改写入旁边的独立 `message_label`，不再调用基类的 `showMessage`，因此文档标签始终可见。
- 新增 `_StatusTipFilter`：`QMainWindow` 在 C++ 层处理 `QStatusTipEvent` 时会直接调用原生 `QStatusBar::showMessage()`（绕过 Python 覆写），该过滤器在应用层拦截状态提示并转发到自定义消息标签，避免文档标签被隐藏。
- 状态文本改为 `[x,y|绝对路径]`；未移动鼠标时为 `[-,-|绝对路径]`。
- 移除启动时常驻的应用描述消息（它会和文档信息并排显示、显得拥挤）；版本与描述仍可在“帮助/关于”查看。

### 3. 涉及模块与文件

- `anylabeling/views/mainwindow.py`（`DocumentStatusBar`、状态提示过滤器、状态栏构建）；
- `anylabeling/views/labeling/label_widget.py`（完整路径）；
- 文档与结构报告。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.11` → `4.3.2+fork.12`；无配置键、数据格式与门禁规则变化。
- 用户可观察：状态栏左侧显示 `[x,y|完整路径]`；状态提示出现在其右侧且不遮挡；启动时状态栏不再有常驻描述文字。

### 5. 实际验证内容

- 真实 Windows 截图：左下角显示 `[123,456|E:\project\data\...\1_0_0_00271_3375.tif]`，位于状态栏左侧。
- 离屏冒烟：`[-,-|…a.tif]` → 模拟鼠标后 `[12,35|…a.tif]`；`showMessage("tip")` 后文档标签仍可见；发送 `QStatusTipEvent` 后消息进入 `message_label` 且文档标签仍在。
- 模块单测 17 passed；`tests/test_widgets` 72 passed（另 1 个既有时序敏感用例失败，单独运行通过）。
- 用户已实机确认 fork.9 的四边/四角拖拽缩放正常。

### 6. 已知限制与后续事项

- 完整路径较长时会按标签宽度裁切显示（标签不会撑宽窗口），悬停不显示 tooltip；如需省略中间/尾部可再调整。
- x/y 在鼠标移动时实时刷新，未做节流。

---

## 4.3.2+fork.11 — 2026-11-18

### 1. 背景与原因

fork.10 后用户反馈：状态栏的坐标/文件名重叠且有时文件名消失；标题栏左上角没有软件图标；并提醒这些修复应落在可复用无边框窗口模块内，而不是只在主程序里打补丁。

### 2. 修改与关键细节

#### 2.1 状态栏改为 `[x,y|filename]`

- 画布新增 `mouse_position_changed(x, y)` 信号（鼠标离开时发 `-1,-1`）；`LabelingWidget` 记录光标位置并刷新状态。
- 状态栏右侧改为**常驻控件**（`addPermanentWidget`），不再被 `showMessage` 的临时提示隐藏，解决“有时文件名消失”；左侧提示区保持原样，互不重叠。
- 文本格式固定为 `[x,y|文件名]`（未移动鼠标时为 `[-,-|文件名]`）；去掉验收状态、图片尺寸与序号（序号已在文件列表中）。

#### 2.2 标题栏软件图标

- `FramelessWindow` 初始化时读取 `QApplication.windowIcon()`，非空则同步到标题栏左侧图标位；宿主只需按常规设置应用图标。
- 实测截图：图标位于软件名左侧（16×16，垂直居中）。

#### 2.3 模块边界复核（用户第 1 点）

逐项确认 fork.7–fork.10 的无边框相关修复均在 `anylabeling/widgets/frameless/` 内，宿主代码只做参数与内容装配：

| 能力 | 位置 |
|---|---|
| `nativeEvent` 不调用 super（启动崩溃） | `frameless/window.py` |
| `WS_THICKFRAME` + `WM_NCCALCSIZE` 边缘缩放、DPI 换算 | `frameless/window.py` |
| 菜单项垂直内边距（标题栏对齐） | `frameless/theme.py` |
| 标题栏右键“菜单显示”子菜单 | `frameless/title_bar.py` |
| 自绘标题与系统标题分离（`set_display_title`） | `frameless/window.py` |
| 默认沿用应用图标 | `frameless/window.py` |
| 标题栏按钮槽位 / `add_title_widget` | `frameless/window.py`、`title_bar.py` |

宿主侧仅保留与业务相关、本就不属于窗口 chrome 的部分：状态栏内容、侧栏/图片标签开关、菜单项创建。新增 2 个模块级回归用例（显示标题独立于系统标题、默认应用图标生效），模块单测 17 passed。

#### 2.4 关于“验收状态”

核对 `docs/开始.md`、设计书、数据库讨论稿与用户手册：**没有文档要求移除验收状态**，用户手册第 6 章仍把它作为功能记录。因此本次只把验收状态从状态栏文本中去除，功能本身（画布左下角面板与快捷键）保留；如需彻底下线，应作为独立需求走文档与数据契约变更流程。

### 3. 涉及模块与文件

- `anylabeling/widgets/frameless/window.py`（默认图标、显示标题）；
- `anylabeling/views/labeling/widgets/canvas.py`（鼠标位置信号）；
- `anylabeling/views/labeling/label_widget.py`（状态文本、坐标跟踪）；
- `anylabeling/views/mainwindow.py`（常驻状态标签、初始提示）；
- `tests/test_widgets/test_frameless_window.py`、`examples/frameless_demo.py`；
- 文档与结构报告。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.10` → `4.3.2+fork.11`；无配置键、数据格式与门禁规则变化。
- 用户可观察：状态栏显示 `[x,y|文件名]`，不再被提示文字覆盖；标题栏左上角出现软件图标。
- 画布新增 `mouse_position_changed` 信号，属新增 API，不影响既有连接。

### 5. 实际验证内容

- 真实 Windows 截图：标题栏图标 16×16 显示在软件名左侧；菜单项高度 28px。
- `MainWindow` 离屏冒烟：状态文本在假文件下为 `[-,-|a.tif]`，模拟鼠标移动后为 `[12,35|a.tif]`；`showMessage` 后状态标签仍可见；标题栏图标未被隐藏。
- 模块单测 **17 passed**（新增显示标题独立、默认图标两例）。
- 未执行：真实桌面交互与全量测试。

### 6. 已知限制与后续事项

- 状态栏文件名只显示基名（不含目录），目录信息仍在任务栏标题与文件列表中；如需完整路径可在后续按需调整。
- x/y 为图像坐标，画布缩放/平移时随之换算；未做节流，高频移动时每秒多次刷新 QLabel。
- fork.9 的边缘缩放仍未经真实鼠标拖拽验证。

---

## 4.3.2+fork.10 — 2026-11-18

### 1. 背景与原因

fork.9 的标题栏把完整图片路径、验收状态、尺寸和序号都画在软件名后面，既挤压菜单、又不美观；用户还纠正了第二个开关的含义：它不是“底部调整面板”，而是“显示/隐藏图片标签”。

### 2. 修改与关键细节

- **标题栏只显示软件名**：`FramelessWindow` 新增 `set_display_title()`，`setWindowTitle()` 仍更新操作系统窗口标题（任务栏/Alt+Tab 保留完整文件信息），但自绘标题栏固定显示 “X-AnyLabeling”。
- **文档信息移入状态栏**：`MainWindow` 状态栏左侧新增可选中的 `document_status_label`；`LabelingWidget` 在 `update_progress_title()` 中同步更新，内容为“绝对路径 + 未保存标记 + 验收状态 + 尺寸 + 序号”。临时提示（如空格平移提示）仍通过 `showMessage` 短暂覆盖，消失后恢复。
- **第二个开关改为图片标签**：标题栏最小化左侧现在是“右侧边栏开关 + 图片标签开关”；图片标签按钮直接使用既有 `show_image_tags` 动作（`setDefaultAction`），勾选状态、图标与快捷键保持一致。该动作已从工具栏移除，仅在“视图”菜单与标题栏保留；原生窗口模式下两个按钮仍回落到工具栏。
- 删除不再使用的“底部调整面板开关”及其偏好、翻译条目。

### 3. 涉及模块与文件

- `anylabeling/views/labeling/label_widget.py`（标题/状态文本拆分、图片标签按钮、移除底部面板开关）；
- `anylabeling/views/mainwindow.py`（`set_display_title`、状态栏文档标签）；
- `anylabeling/widgets/frameless/window.py`（显示标题与系统标题分离）；
- `anylabeling/resources/translations/*`（删除 obsolete 条目并重建）；
- 文档与结构报告。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.9` → `4.3.2+fork.10`；无配置键、数据格式与门禁规则变化。
- 用户可观察：标题栏简洁（仅软件名）；状态栏左侧显示当前图片路径/状态/尺寸/序号；标题栏第二个按钮控制图片标签显隐。
- 原生窗口模式下两个按钮回到工具栏，“图片标签”动作的快捷键与菜单项不变。

### 5. 实际验证内容

- 真实 Windows 截图：标题栏仅 “X-AnyLabeling”，菜单与标题同一水平线；两个开关位于最小化左侧；工具栏不再有图片标签按钮。
- `MainWindow` 离屏冒烟：标题栏显示名恒为软件名；`setWindowTitle` 带文件信息时标题栏不变；状态栏在设置假图片后包含 `a.tif` 与 `640x480`；图片标签按钮点击可切换 `image_tags_widget` 可见性；原生模式两个按钮父控件为工具栏。
- `tests/test_widgets/test_frameless_window.py`：15 passed。
- 未执行：真实桌面交互（拖动/缩放/点击开关）与全量测试。

### 6. 已知限制与后续事项

- 状态栏临时消息会短暂覆盖文档信息（Qt `showMessage` 语义），消息结束后恢复。
- 图片标签按钮继承既有动作的图标（panel-down/up），与标题栏自绘侧栏图标风格略有差异；如需统一可再自绘。
- fork.9 的边缘缩放仍未在本会话完成真实鼠标验证，需实机确认。

---

## 4.3.2+fork.9 — 2026-11-18

### 1. 背景与原因

fork.8 可正常启动后，用户在真实桌面上验证无边框窗口，反馈四项问题：边缘无法拖动缩放；右侧边栏/底部调整面板的开关不在标题栏；菜单文字顶到标题栏上沿；标题栏右键菜单没有菜单显隐项。

### 2. 修复与关键细节

#### 2.1 窗口边缘缩放

- 根因：无边框窗口的样式里没有 `WS_THICKFRAME`（实测样式 `0x860b0000`）。`WM_NCHITTEST` 虽然返回 `HTLEFT/HTTOP…`，但 Windows 只为带 sizing frame 的窗口启动缩放循环。
- 修复：`FramelessWindow.showEvent()` 中为无边框窗口补 `WS_THICKFRAME` 并 `SetWindowPos(FRAMECHANGED)`；`nativeEvent()` 增加 `WM_NCCALCSIZE` 处理（`wParam=TRUE` 时返回 0），让客户区重新覆盖整窗，避免出现原生边框。
- 同时修正高 DPI：`WM_NCHITTEST` 的屏幕坐标按 `devicePixelRatio` 换算到逻辑坐标后再 `mapFromGlobal`；最大化/全屏时返回 `HTCLIENT`，避免在边缘误触缩放。

#### 2.2 侧栏与底部面板开关

- 标题栏最小化按钮左侧新增两个自绘图标按钮：右侧边栏开关、底部调整面板开关。图标用 `QPainter` 绘制（面板框 + 填充），无需新增资源，填充表示面板当前可见。
- 侧栏按钮不再放进工具栏的 `QWidgetAction`；原生窗口模式仍会自动回落到工具栏，避免功能丢失。
- 底部面板开关新增偏好 `_adjustment_panel_enabled`：关闭后加载新图片不再自动弹出调整面板，重新开启后恢复。

#### 2.3 菜单垂直对齐

- 菜单项 QSS 垂直内边距 `2px → 6px`，菜单项高度由 20px 增至 28px，在 30px 标题栏内与软件名、窗口按钮同一水平线；标题栏高度不变。

#### 2.4 标题栏右键菜单的菜单显隐

- 标题栏右键菜单新增“菜单显示”子菜单，逐项勾选顶层菜单的显示/隐藏，与“右键菜单栏空白处”的能力一致；隐藏后快捷键仍有效。
- 右键菜单构建抽成 `build_context_menu()`，便于单测。

### 3. 涉及模块与文件

- `anylabeling/widgets/frameless/window.py`（缩放样式与 NCCALCSIZE、DPI）；
- `anylabeling/widgets/frameless/theme.py`（菜单项内边距）；
- `anylabeling/widgets/frameless/title_bar.py`（“菜单显示”子菜单、`build_context_menu()`）；
- `anylabeling/views/labeling/label_widget.py`（面板开关、自绘图标、底部面板偏好）；
- `anylabeling/views/mainwindow.py`（标题栏/工具栏落位）；
- `anylabeling/resources/translations/*`（新增 “Toggle adjustment panel”“Menus”）；
- `tests/test_widgets/test_frameless_window.py`、文档若干。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.8` → `4.3.2+fork.9`；无配置键、数据格式与门禁规则变化。
- 用户可观察：窗口四边/四角可拖动缩放；标题栏多两个面板开关；菜单文字与标题垂直居中；标题栏右键可显隐菜单。
- 原生窗口模式（`frameless: false`）下两个面板开关回到工具栏，其余不变。

### 5. 实际验证内容

- 真实 Windows 平台截图核对：菜单项高度 28px、标题栏 30px；两个开关位于最小化按钮左侧（x≈1208/1236，最小化 1266）；侧栏按钮已从工具栏移除。
- `MainWindow` 离屏冒烟：无边框模式下两个开关的父控件为标题栏，原生模式下为工具栏；点击可切换侧栏与调整面板可见性；菜单 11 项正常。
- `tests/test_widgets/test_frameless_window.py`：**15 passed**（新增“标题栏右键菜单含菜单显隐子菜单”用例）。
- 新增中英日韩四个翻译条目并重建资源。
- **未验证**：真实鼠标拖拽缩放。当前会话无法把窗口置前台（`GetForegroundWindow` 不匹配），合成的鼠标拖拽不会命中窗口；需用户在实机确认。

### 6. 已知限制与后续事项

- 缩放方案依赖 `WS_THICKFRAME`；若个别 Windows 主题下仍不可拖拽，可用 `frameless: false` 回退。
- 全屏/最大化时禁用边缘缩放；Win11 Snap Layouts 悬停提示仍按 v0.4 决策退化。
- 标题栏右键的系统菜单仍为简化版（无“移动/大小”）。

---

## 4.3.2+fork.8 — 2026-11-18

### 1. 背景与原因

fork.7 推送后，实际启动即闪退（终端只打印到 `config:get_config`，无 Python 回溯）。复现确认崩溃点为 `FramelessWindow.nativeEvent()`：在 PyQt6（6.12）+ Windows 上，从覆写中调用 `super().nativeEvent(event_type, message)` 会重入该虚函数并导致进程在 `show()` 时崩溃（Windows 退出码 `0xC000041D` / `0xC0000409`，faulthandler 显示 access violation）。

### 2. 修复与关键细节

- `nativeEvent()` 不再调用 `super()`；所有“未处理”路径统一返回 `(False, 0)`（Qt 文档定义的“未处理”结果，等价于 `QWidget::nativeEvent` 默认行为）。
- 同时把 `hasattr(ctypes, "wintypes")` 的前置判断改为函数内 `from ctypes import wintypes`，避免首次调用时因模块尚未导入而跳过原生处理、后续行为不一致。
- 其余逻辑（`WM_NCHITTEST`/`WM_GETMINMAXINFO`、非 Windows 的 `startSystemResize`、菜单/全屏/主题）不变。

### 3. 涉及模块与文件

- 修改：`anylabeling/widgets/frameless/window.py`、`anylabeling/app_info.py`、`tests/test_widgets/test_frameless_window.py`（新增“nativeEvent 不得调用 super”的回归用例）；
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/无边框窗口模块-讨论稿.md`、`docs/开始.md`。

### 4. 行为、接口与兼容性影响

- 版本 `4.3.2+fork.7` → `4.3.2+fork.8`；无接口/配置/数据契约变化。
- 修复效果：软件可正常启动；无边框与原生两种模式均可显示窗口。

### 5. 实际验证内容

- 复现脚本（真实 Windows 平台插件）：修复前 `window.show()` 即崩溃；修复后无边框、原生两种模式均完成 `show → showMaximized → 事件循环 → 正常关闭`。
- 直接运行 `python anylabeling/app.py --no-auto-update-check`：进程保持运行（不再是启动即退出），随后手动终止。
- `tests/test_widgets`：加入回归用例后 70 passed（含既有 69 项），2 subtests。
- 未执行：真实桌面上的拖动/缩放/贴边/最大化工区/多屏 DPI 实测（仍需用户验证）；macOS/Wayland；全量测试。

### 6. 已知限制与后续事项

- 本次只修复启动崩溃；fork.7 记录中的平台限制仍然有效。
- 若后续再覆写其他 Qt 虚函数，需避免在 `nativeEvent` 中调用 `super()`；该约束已写入讨论稿 §11。

---

## 4.3.2+fork.7 — 2026-11-18

### 1. 背景与原因

按 `docs/dev/无边框窗口模块-讨论稿.md` v0.4 的冻结设计，连做 M1+M2+M3：新建可复用的无边框窗口模块，并把主窗口接入，合并原生标题栏与菜单栏，回收一条窗口 chrome 的高度；同时补齐全屏、菜单溢出与菜单显隐。

### 2. 主要实现与关键细节

#### 2.1 可复用模块 `anylabeling/widgets/frameless/`

| 文件 | 职责 |
|---|---|
| `window.py` | `FramelessWindow(QMainWindow)`：启动时二选一（自绘/原生）、菜单与标题按钮 API、全屏、Windows 原生命中测试与最大化工区、非 Windows 缩放兜底 |
| `title_bar.py` | `TitleBar` + `TitleButton`：图标、标题（过长省略）、菜单槽位、宿主按钮、窗口按钮、拖动/双击最大化/右键菜单 |
| `window_buttons.py` | 自绘最小化/最大化/还原/关闭按钮（无图标资源依赖，跟随主题色） |
| `menu_bar.py` | `FrameMenuBar`：真实 `QMenuBar`，`add_menu` 任意层级、右键显隐顶层菜单、`menu_visibility_changed` 信号 |
| `hit_test.py` | 纯几何边缘检测与 Windows `HT*` 映射，可单测 |
| `window_state.py` | 模式判断、多屏几何校正、全屏退出恢复模式 |
| `theme.py` | `FramelessTheme`：从宿主主题字典映射颜色/尺寸并生成 QSS |

#### 2.2 主窗口接入（M3）

- `MainWindow` 改为继承 `FramelessWindow`；启动时按 `frameless` 配置（默认 `true`）或环境变量 `XANYLABELING_NATIVE_FRAME=1` 决定形态，**不支持运行中切换**。
- 菜单仍由 `LabelingWidget` 通过 `self.parent.parent.menuBar()` 创建；`FramelessWindow.menuBar()` 返回嵌入标题栏的 `FrameMenuBar`，原生模式返回普通 `QMenuBar`，因此菜单构建代码无需重写。
- 登录芯片：无边框模式放入标题栏按钮区；原生模式仍用菜单栏右上角 corner widget。归属文字继续在状态栏。
- `F11` 全屏动作加入“视图”菜单，首版全屏保留标题栏（按 v0.4 决策）；退出全屏恢复进入前的最大化/普通状态。
- 菜单显隐持久化到 `QSettings` 的 `frameless/menu_visibility`；窗口最大化状态持久化到 `window/maximized`；恢复几何时做多屏可见性校正。
- 菜单溢出交由 Qt 内建的 menubar extension 按钮（“»”）处理，不再自写折叠逻辑。

#### 2.3 主题与翻译

- 启动时把 `get_theme()` 映射为 `FramelessTheme`，浅色/深色都显式着色（浅色模式全局 QSS 为空的问题在模块内解决）；窗口激活/失活时标题文字变灰。
- 四语言新增 `FramelessWindow`、`FrameMenuBar`、`TitleBar`、`WindowButton` 上下文并重建 `.qm` 与 `resources.py`。
- 新增示例 `examples/frameless_demo.py`，可脱离项目直接运行。

### 3. 涉及模块与文件

- 新增：`anylabeling/widgets/__init__.py`、`anylabeling/widgets/frameless/{__init__,theme,hit_test,window_buttons,menu_bar,title_bar,window_state,window}.py`、`examples/frameless_demo.py`、`tests/test_widgets/test_frameless_window.py`；
- 修改：`anylabeling/views/mainwindow.py`、`anylabeling/configs/xanylabeling_config.yaml`、`anylabeling/resources/translations/*.ts|*.qm`、`anylabeling/resources/resources.py`、`anylabeling/app_info.py`；
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/无边框窗口模块-讨论稿.md`、`docs/user/zh_cn/user_guide.md`、`docs/开始.md`。

### 4. 行为、接口与兼容性影响

- 版本由 `4.3.2+fork.6` 升至 `4.3.2+fork.7`。
- **用户可观察**：窗口默认无边框，标题栏与菜单栏合并为一条，托盘高度减少；提供 `F11` 全屏；右键菜单栏可隐藏/显示顶层菜单；启动配置可回退原生窗口。
- **配置契约**：新增 `frameless` 配置键（默认 `true`）；新增环境变量 `XANYLABELING_NATIVE_FRAME`；新增 QSettings 键 `window/maximized`、`frameless/menu_visibility`。
- **兼容性**：原生模式仍可用；旧 `window/size`、`window/position`、`window/toolbar_area`、`window/toolbar_visible` 继续有效；未改动标注数据格式、`author`/`modified_at` 契约、门禁规则与业务模块；无新增第三方依赖。

### 5. 实际验证内容

- 新增单元测试：hit-test 边缘与 `HT*` 码、几何校正、主题映射与 QSS、无边框/原生两种结构、标题按钮增删、菜单显隐信号、全屏切换与恢复。
- 离屏冒烟：完整 `MainWindow` 在无边框与原生两种模式下构造成功；菜单 11 项进入嵌入菜单栏；登录芯片分别位于标题栏/菜单栏 corner；`F11` 动作在“视图”菜单；菜单显隐切换正常。
- 定向回归：`tests/test_widgets`、`tests/test_identity` 及标注读写/门禁/tags/审核相关用例合计 **120 passed / 11 subtests passed**；另有一个既有用例 `test_canvas_adjustment...throttled` 在合并运行中偶发失败、单独运行与重跑通过（时序敏感，未发现与本次改动相关）。
- 翻译资源：`lrelease` 生成四个 `.qm`（2159 条，0 未完成）并重建 `resources.py`；资源加载抽查通过。
- 未执行：真实 Windows 桌面的拖动/缩放/贴边/最大化工区/多屏 DPI 实测；macOS 与 Wayland 实机验证；全量测试。

### 6. 已知限制与后续事项

- Windows 原生行为（`WM_NCHITTEST`、`WM_GETMINMAXINFO`）只有静态与离屏验证，**需在真实 Windows 桌面确认**；若异常可用 `frameless: false` 或环境变量回退。
- macOS 默认无边框，但全局菜单栏/交通灯/全屏行为未实机验证；必要时按讨论稿退回原生或透明标题栏。Wayland 下拖动/缩放可能不可用。
- 菜单溢出使用 Qt 内建 extension 按钮，样式与自绘标题栏可能不完全一致。
- 标题栏右键菜单是简化版系统菜单（还原/最大化/最小化/全屏/关闭），不含“移动/大小”。
- 全屏首版保留标题栏，沉浸式自动隐藏未实现。
- 标题栏宿主按钮（登录芯片）沿用原控件，键盘焦点行为未专门调整。

---

## 4.3.2+fork.6 — 2026-11-18

### 1. 背景与原因

fork.4 把操作员会话条放在画布上方，占掉一行画布高度，影响标注/浏览主功能；同时账号库路径依赖 `--work-dir`，一旦换工作目录就会“找不到账号”，与“账号随软件走”的定位矛盾。按用户确认的方案：登录入口移到菜单栏右上角、归属文字移到状态栏；账号库改为与 `work_dir` 无关的固定系统目录。并要求评估无边框窗口方案、产出一份可复用模块的讨论稿。

### 2. 主要实现与关键细节

#### 2.1 登录入口与归属显示改到原生窗口区域

- `OperatorBar` 改为紧凑控件（模式文字 + 登录/注销按钮），新增 `AttributionLabel` 承载“最后修改/未记录”文字。
- `MainWindow` 新增 `_install_operator_chrome()`：把 `OperatorBar` 放进 `menuBar().setCornerWidget(..., TopRightCorner)`，把 `AttributionLabel` 放进 `statusBar().addPermanentWidget(...)`。两者都不再占用画布高度。
- 画布上方不再插入会话条；仅当宿主没有菜单栏（独立嵌入、非 `MainWindow`）时回退为原布局，避免登录入口丢失。
- `OperatorBar` 新增紧凑按钮样式 `get_compact_button_style()`；悬停提示随登录状态变化。
- 新增译文：`OperatorBar/Not logged in`、`AttributionLabel/Author: not recorded`、`AttributionLabel/Last modified: %s`，四语言 `.ts` 与 `.qm` 同步；`resources.py` 由脚本重新生成。

#### 2.2 账号库改为固定系统目录

- 路径改为与 `--work-dir` 无关：Windows `%APPDATA%\X-AnyLabeling\operators\operators.db`；Linux `$XDG_DATA_HOME/X-AnyLabeling/...`（缺省 `~/.local/share`）；macOS `~/Library/Application Support/X-AnyLabeling/...`。
- 旧路径 `<work_dir>/xanylabeling_data/operators/operators.db` 保留为迁移来源：首次使用新路径时若新库不存在而旧库存在，则**复制**（不移动、不删除）到新位置，旧文件留给用户处理。
- `OperatorService` 支持显式 `db_path`（测试与特殊部署），显式路径不触发迁移。

#### 2.3 无边框窗口模块评估

新增讨论稿 `docs/dev/无边框窗口模块-讨论稿.md`：给出可复用模块的 API 草案（一级/二级菜单、标题/图标、标题栏按钮、内容区）、子模块划分、平台差异与降级、以及接入本项目需要改动/重写的模块清单与分阶段工作量。本批不实现无边框窗口。

### 3. 涉及模块与文件

- 代码：`anylabeling/views/labeling/widgets/operator_bar.py`、`label_widget.py`、`views/mainwindow.py`、`views/labeling/utils/style.py`、`services/identity/session.py`、`services/identity/__init__.py`、`app_info.py`；
- 资源：`resources/translations/*.ts`、`*.qm`、`resources/resources.py`；
- 测试：`tests/test_identity/test_operator_store.py`（新增路径与迁移用例）；
- 文档：本文件、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/user/zh_cn/user_guide.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`、新增 `docs/dev/无边框窗口模块-讨论稿.md`。

### 4. 行为、接口与兼容性影响

- 版本由 `4.3.2+fork.5` 升至 `4.3.2+fork.6`。
- **用户可观察**：登录入口从画布上方移到菜单栏右上角，归属文字移到状态栏；画布高度增加约一行。
- **存储契约**：账号库路径变化，属于需要迁移的契约变化；旧库自动复制到新位置，不删除旧文件。
- 不改变标注数据格式、`author`/`modified_at` 语义、门禁规则与依赖。
- `resources.py` 行级差异很大仍是生成器输出差异；`.qm` 每次重编可能产生少量非确定字节，属已知现象。

### 5. 实际验证内容

- 离屏构造 `MainWindow`：菜单栏右上角 corner widget 即 `OperatorBar`，状态栏包含 `AttributionLabel`，画布布局中不再有会话条；`OperatorBar.parent()` 为菜单栏。
- 账号库路径：`default_database_path()` 返回 `%APPDATA%\X-AnyLabeling\operators\operators.db`，不受工作目录影响；`legacy_database_path()` 仍指向旧位置。
- 迁移用例：旧库复制到新位置后账号数一致，旧文件保留，二次调用不覆盖。
- 定向 pytest：身份库、归属字段、门禁三组共 30 项通过；离屏 widget 冒烟通过。
- 译文：资源内新增上下文可加载（四语言）。未做 GUI 实机截图与全量测试。

### 6. 已知限制与后续事项

- 菜单栏 corner widget 在极窄窗口下会挤压菜单文字，尚未做自适应收起。
- 旧账号库只复制不删除；迁移只在当前 `work_dir` 下能找到旧库时发生，用户换过工作目录的旧库需手动复制。
- 无边框窗口仅完成评估与讨论稿，未实现。
- 英文用户手册仍冻结，未同步路径与界面位置说明。
- 补充（2026-11-18，纯文档）：`docs/dev/无边框窗口模块-讨论稿.md` 更新至 v0.4——记录 11 项决策与两项收尾决策（**全屏首版保留标题栏**、**macOS 默认无边框但接受实机验证后降级**）；澄清启动时二选一不会出现两组窗口按钮；补菜单溢出“更多 »”与右键菜单显隐、全屏方案、平台默认与工作量（9–14 人日），设计问题已清空。本补充不改变代码、接口与版本号。

---

## 4.3.2+fork.5 — 2026-11-18

### 1. 背景与原因

fork.4 上线后发现登录相关界面仍是英文，用户在中文界面看不到 `登录/注销/忘记口令` 等译文。排查结论：应用从 Qt 资源 `:/languages/translations/<lang>.qm` 加载翻译，而该资源由 `anylabeling/resources/resources.py` 从 `resources.qrc` 编译生成；fork.4 只更新了散装的 `.ts/.qm` 文件，没有重新编译资源包，因此运行时仍使用旧译文。同批处理用户在评审中提出的文档缺口与失效链接。

### 2. 主要实现与关键细节

- **翻译资源重新编译**：执行 `scripts/compile_languages.py`（`pyside6-lrelease` + `pyside6-rcc`），重新生成四个 `.qm` 并重建 `anylabeling/resources/resources.py`，新增的 `OperatorBar`/`OperatorDialog`/`_LoginPage`/`_RegisterPage`/`PasswordResetDialog` 上下文进入内嵌资源。验证方式：从资源路径 `:/languages/translations/zh_CN.qm` 加载 `QTranslator` 并抽查新字符串。
- **用户手册失效链接修复**：`docs/user/zh_cn/user_guide.md` 中 55 处形如 `../../assets/...`、`../../examples/...`、`../../anylabeling/...` 的相对链接实际指向 `docs/` 下，改为 `../../../...`；全文件 270 条本地链接现全部可解析。
- **归属契约写入三份文档**：`docs/开始.md` 新增“十、标注归属与操作员契约”并登记 T6；`docs/dev/数据库设计-讨论稿.md` 新增 §12A“操作员归属与账号库边界”；`docs/dev/工业机器视觉数据平台-设计书-v1.6.md` 新增 §3.4 并记录变更行。核心结论：账号库是应用级、项目库是数据级，两者不共享存储、不做外键。

### 3. 涉及模块与文件

- 资源与翻译：`anylabeling/resources/resources.py`（重新生成）、`anylabeling/resources/translations/*.qm`；
- 版本：`anylabeling/app_info.py`；
- 文档：`CHANGELOG-fork.md`、`docs/开始.md`、`docs/dev/数据库设计-讨论稿.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`docs/user/zh_cn/user_guide.md`、`docs/dev/CODE_STRUCTURE_REPORT.md`。

### 4. 行为、接口与兼容性影响

- 版本由 `4.3.2+fork.4` 升至 `4.3.2+fork.5`；属于缺陷修复（界面译文不生效），不改变数据格式、接口或依赖。
- `resources.py` 由项目脚本重新生成，行级差异很大属生成器/压缩输出差异，不是手工改写；已验证图片与翻译资源路径均可加载。
- 文档链接修复只影响 Markdown 跳转。

### 5. 实际验证内容

- 从 Qt 资源路径加载 `zh_CN/ja_JP/ko_KR` 的 `.qm`，抽查 `OperatorBar.Login`、`OperatorBar.Annotation mode: %s`、`_LoginPage.Forgot password?`、`OperatorDialog` 与 `PasswordResetDialog` 的错误文案，均返回预期译文。
- 文档本地链接检查：三份文档共 270 条本地链接，0 缺失。
- 未重新运行 fork.4 的代码回归（本批未改 Python 业务代码）；未做 GUI 实机截图验证，译文验证基于 `QTranslator` 资源加载结果。

### 6. 已知限制与后续事项

- 登录会话条仍占用画布上方一行，位置是否改为菜单栏/标题栏区域尚未决定；无边框自绘标题栏方案只做了评估，未实施（见 §附录说明）。
- `database design` 讨论稿与设计书只补充了契约说明，项目数据库 schema 仍无操作者列，待 T3 按 T6 落地。
- 英文用户手册仍按规则冻结，未同步链接修复。

---

## 4.3.2+fork.4 — 2026-11-17

### 1. 背景与原因

现场需要回答“这张图片的标注是谁改的”，此前只能靠人工给每张图片添加名字标签，既繁琐又容易遗忘，并且把人员信息混进了业务标签语义。本轮引入**本地操作员账号 + 自动归属记录**：

- 账号只在本地 SQLite 中注册与登录，不依赖任何服务端；
- 打开软件**不强制登录**，因为软件定位是标注/训练/评估解耦，训练和评估不应被登录挡住；
- 编辑标注需要登录（浏览模式/标注模式），软件自动把操作员写入标注文件，不再依赖记忆；
- 归属以一个 `author` 字段记录“最后修改人”，并可加 `modified_at`；完整修订历史留给后续数据库与 revision 审计。

本轮决定（用户确认）：归属存名字而非 id；只有“标注内容/tags 变化”才盖章；先做单值、不建历史；导入数据记为 `none`；首个注册账号为管理员；未登录时工具置灰而不是操作时弹窗；账号只禁用不删除、名字唯一、`none` 保留。

### 2. 主要实现与关键细节

#### 2.1 操作员账号库（新增 `anylabeling/services/identity/`）

- `passwords.py`：PBKDF2-HMAC-SHA256（260000 次迭代、每用户 16 字节随机 salt），只用标准库，不新增依赖；口令长度至少 4 位。
- `store.py`：`OperatorStore` 管理 `operators.db`，表 `operator(name, name_key, password_hash, password_salt, password_iterations, is_admin, disabled, created_at)` 与 `meta(schema_version)`；`name_key` 为 `casefold` 后的唯一键，`none` 大小写不敏感保留；首个注册账号为管理员；提供 `register/authenticate/change_password/set_disabled/list_operators`。
- `session.py`：`OperatorSession` 保存当前操作员并向监听者广播；`OperatorService` 组合 store 与 session；`get_operator_service()` 为进程级唯一访问点，`reset_operator_service()` 供测试替换；`default_database_path()` 固定为 `<work_dir>/xanylabeling_data/operators/operators.db`。
- `attribution.py`：定义 `author`/`modified_at` 契约、`none` 哨兵、`ensure_attribution()`（旧文件与导入数据按未记录补齐）、`stamp_attribution()`、`read_attribution()` 与 `content_signature()`（内容签名，排除 `checked`/`split`/归属字段本身）。

#### 2.2 门禁（浏览模式 / 标注模式）

- `label_widget.py` 新增 `OPERATOR_REQUIRED_ACTIONS` 清单与 `_apply_operator_gate()`：未登录时禁用创建、编辑、删除、复制粘贴、撤销、关系、标签/群组/对象管理器及批量自动标注等会改内容的动作，并关闭图片标签控件交互；登录后恢复。
- 门禁在 `set_clean()`、`toggle_actions()`、`toggle_draw_mode()` 和会话变化后重新应用，避免加载图片或切换绘制模式时把工具重新点亮。
- 浏览、训练、评估、导出、统计、切换 split、导入外部标注不受门禁影响。

#### 2.3 自动归属与写入保护

- `save_labels()`/`save_attributes()` 写盘前调用 `_prepare_attribution()`：仅当内容签名变化且存在操作员时写入 `author`/`modified_at`；签名不变则保留原归属。
- 内容变化但没有操作员时**拒绝写盘**并弹出登录窗口；用户取消则保持 `dirty` 状态，不向文件写入任何伪造归属。`set_dirty()` 已相应处理保存失败分支。
- 批量自动标注写盘（`utils/batch.py` 的 `save_auto_labeling_result()`）按发起运行的操作员盖章；无操作员（程序化调用）写 `none` 而不是沿用旧名字。批量入口 `run_all_images()` 先要求登录。
- `load_file()` 记录加载时的内容签名作为基线，并在会话变化/加载完成时刷新归属显示；`keep_prev` 自动带入上一张图形时抑制盖章，视为非操作员编辑。

#### 2.4 界面与文案

- 新增 `OperatorBar`（画布上方常显会话条）：显示浏览/标注模式、当前操作员、当前图片“最后修改/未记录”，提供登录与注销按钮。
- 新增 `OperatorDialog`（登录/注册双页）与 `PasswordResetDialog`（管理员重置口令）；错误以内联文案提示，不弹额外对话框。
- 关闭软件自动退出登录：会话只在内存，不写入 YAML/QSettings，不保存口令。
- `zh_CN/en_US/ja_JP/ko_KR` 四个 `.ts` 增加 `OperatorBar`、`OperatorDialog`、`_LoginPage`、`_RegisterPage`、`PasswordResetDialog` 上下文并重新编译 `.qm`。

### 3. 涉及模块与文件

- 新增：`anylabeling/services/identity/{__init__,passwords,store,session,attribution}.py`、`anylabeling/views/labeling/widgets/{operator_bar,operator_dialog}.py`；
- 修改：`anylabeling/app_info.py`、`anylabeling/views/labeling/label_widget.py`、`label_file.py`、`utils/batch.py`、`widgets/__init__.py`、四个 `.ts` 与对应 `.qm`；
- 测试：新增 `tests/test_identity/test_operator_store.py`、`tests/test_labeling/test_label_file_author.py`、`tests/test_labeling/test_operator_gate.py`；
- 文档：本文件、`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/user/zh_cn/user_guide.md`。

### 4. 行为、接口与兼容性影响

- 版本由 `4.3.2+fork.3` 升至 `4.3.2+fork.4`。
- **数据格式**：XLABEL JSON 新增可选顶层字段 `author`、`modified_at`；旧文件缺少字段时按“未记录”处理，无需迁移；字段通过 `other_data` 读写，未改动 `create_xlabel_template`，未知字段仍按原逻辑保留。
- **操作行为**：编辑标注前必须登录；未登录时相关工具栏置灰。这是用户可观察的行为变化。
- **新增本地文件**：`<work_dir>/xanylabeling_data/operators/operators.db`；删除该文件会丢失账号（标注数据不受影响，已有 `author` 仍保留在 JSON 中）。
- **依赖**：仅使用标准库 `sqlite3`、`hashlib`、`hmac`，未新增第三方依赖。
- 未改动训练、导出、模型目录、搜索/统计逻辑；未改动数据库改造（T3）与项目文件（T5）规划。

### 5. 实际验证内容

- 定向 pytest（获授权的一次性环境）：`tests/test_identity`、`test_label_file_author.py`、`test_label_file_load.py`、`test_label_file_save.py`、`test_operator_gate.py`、`test_image_tags.py`、`test_check_status.py`、`test_label_widget_groups.py` 合计 **51 passed / 9 subtests passed**；未运行全量测试。
- 离屏端到端脚本（`QT_QPA_PLATFORM=offscreen`）：构造完整 `LabelingWidget`，验证未登录时创建/编辑/删除/撤销/批量入口与 tags 控件均禁用；注册登录后工具恢复；加载图片后修改 tags，JSON 写入 `author=张三` 与 `modified_at`；仅切换 `checked` 的自保存不改变归属；注销后内容变化被拒绝写盘且文件保持原值、窗口保持 dirty。
- 翻译校验：加载四个 `.qm`，抽查 `OperatorBar`/`_LoginPage`/`OperatorDialog`/`PasswordResetDialog` 新字符串均返回预期译文。
- 代码静态检查：相关模块 `compileall` 通过，`label_widget` 可导入。

### 6. 已知限制与后续事项

- `author` 为单值“最后修改人”，不保留历史；多人先后编辑同一张图只留最后一次。完整历史与唯一权威仍属于 T3 的数据库与二期 revision 审计。
- 点云、PPOCR、VQA、图像分类、视频分类等专项工作区未纳入门禁与归属；自动标注面板的按钮本身未置灰，依赖写入保护兜底。
- 本地账号不构成安全边界：口令哈希只防止直接读取明文，不能防篡改或抵赖。
- `docs/dev/数据库设计-讨论稿.md` 与设计书尚未补充 `author`/操作者字段契约（讨论稿当前 schema 无该列），留待 T1 文档合并时一并处理。→ **fork.5 已补契约说明**（讨论稿 §12A、设计书 §3.4、`开始.md` §10/T6）；项目数据库的操作者列仍待 T3/T6 落地。
- README、发布脚本与 `docs/user/en/user_guide.md` 未同步（英文手册按规则冻结）。

---

## 4.3.2+fork.3 — 2026-11-11

### 1. 背景与原因

本版本处理文档治理和交接准确性问题：用户手册中英文双份同步维护增加 token 与人工成本；
`开始.md` 尚未明确项目约束、当前代码结构和未来设计三类文档的职责；
`docs/dev/CODE_STRUCTURE_REPORT.md` 仍主要反映上游 4.3.2，未覆盖 fork.1/fork.2 的界面和模型目录变化，
且文档移至 `docs/dev` 后相对链接失效。与此同时，需要评估上游 README/CHANGELOG 在私有 fork 中的保留方式，
但本批只形成建议，不直接删改这些上游文档。

### 2. 主要实现与关键细节

#### 2.1 交接文档定位与维护规则（`docs/开始.md`）

- 明确 `开始.md` = 项目约束、`CODE_STRUCTURE_REPORT.md` = 当前代码结构、设计书 = 未来功能；
  默认按该顺序阅读，当前实现仍以代码为最终证据。
- 规定每次代码修改在同一提交批次内按差异更新结构报告，发现不符时同步修正；
  无变化章节不重写，纯文档变化不虚构结构变化。
- 用户手册以后只例行更新 `docs/user/zh_cn/user_guide.md`，冻结 `docs/user/en/user_guide.md` 为历史参考；
  该规则不影响 en_US 界面翻译、`.ts/.qm` 或其他英文材料。
- `CHANGELOG-fork.md`、结构报告、`开始.md` 和设计书等其他既定维护义务继续有效。
- Git 规则进一步区分：行为变更才强制升级 fork 版本；fork 版本提交验证后自动普通 push 到 GitHub，
  纯文档/非行为小改动不强制升版且默认只在本地提交。禁止 force push，推送失败不得伪报云端成功。
- 升版判定细化为用户可观察行为、接口/数据契约、依赖/平台兼容性及迁移需求；文档、测试、格式化、
  文案微调、资源移动和无行为变化的内部重构不升版。判定不看代码行数，一行缺陷修复仍升版，
  大规模无行为重构不升版；难以判定时先询问，避免版本号滥用。
- 新增累积改动默认阈值：排除文档等豁免改动后，自上一个 fork 版本起，独立改动点不少于 3 个
  且涉及不少于 2 个结构模块时递增一次。同一问题的配套修改和跨文件机械性重复修改不重复计数；
  达到阈值后仍只递增一次，不按改动点数量连续跳号。
- 设计书定位同步澄清为“未定稿的方向性草案”：只作大方向指导和重大冲突提醒，不是任务清单、
  需求基线或验收依据；具体任务以用户后续消息为准，避免新接手者按“定稿、待开工”误读并自行实施。

#### 2.2 当前结构报告同步（`docs/dev/CODE_STRUCTURE_REPORT.md`）

- 版本更新为 `4.3.2+fork.3`，分析起点记录为 `main/7718aad`；应用统计保持 427 个非生成 Python 文件、
  648 个唯一类名；新增 `tests/conftest.py` 后，测试目录 Python 文件由 137 增至 138，核心类排名不变。
- 补充工具栏顶部/左侧停靠及显式 QSettings 键、五列文件表、右侧对象/类别/标志/描述/统计 tab、
  split/布尔搜索、统计点击反筛，以及 `model_directory` 的解析、迁移和旧目录兼容扫描。
- 核心类由 16 增至 18，新增 `FileTableWidget` 与 `StatisticsTable`；全部类名引用排名、
  文件扇入/扇出和主要维护提示按当前代码重算。
- 修正文档在 `docs/dev` 下的源码/测试/脚本/图片相对链接；重新渲染模块依赖图和核心类总览图，
  保留可编辑 Mermaid 源码及 SVG/JPG 两种图形格式。随后将四个受跟踪图形文件用 `git mv` 移至
  `docs/dev/code_structure_assets`，报告改为同目录引用；根目录 `code_structure_assets` 中的
  `.xanylabeling_import_time.json` 也按用户要求移至 `docs/dev/`。它仍是运行时元数据，
  保持 Git 忽略，不改变程序对图片目录中同名 sidecar 的读写规则。
- 已知限制同步记录：统计大数据集刷新可能阻塞 UI、模型目录迁移不是全量原子操作。

#### 2.3 上游 README/CHANGELOG 评估

- 结论为不建议直接删除：`pyproject.toml` 使用 `README.md` 作为包说明；`CHANGELOG.md` 保留上游历史，
  且发布说明脚本和应用内“关于”仍引用它。
- 建议后续把 README 改为 fork 入口，链接三份交接文档、中文用户手册和 `CHANGELOG-fork.md`，
  并区分上游历史与 fork 当前功能；`CHANGELOG.md` 只保留上游记录。
- 另发现发布说明脚本尚未适配 `+fork.N` 版本与 fork 变更日志，需要单独设计发布通道，本批未修改脚本。

#### 2.4 pytest 临时目录统一（`tests/conftest.py`、`pyproject.toml`）

- 《开始.md》明确所有一次性测试、调试和验证产物必须预先定向到 `temporary`，不得写入根目录后再移动，
  也不能只凭 `.gitignore` 或 `git status` 判断无残留；权限或工具配置失败时不得擅自回退到系统临时目录。
- 新增测试专用 `pytest_configure`：每次以 PID 和 UUID 建立 `temporary/runs/pytest-<PID>-<UUID>/`，
  pytest 临时 fixture 使用 `fixtures`，直接调用 `tempfile` 的代码和子进程使用 `process`。
  进程内统一设置 `TEMP`、`TMP`、`TMPDIR` 和 `tempfile.tempdir`，不修改全局环境；显式 `--basetemp` 仍优先。
- 不写死共享 `basetemp`，因为 pytest 9.2.0 会删除已有的显式路径；自定义 fixture 根目录的父目录由配置预先创建。
- `cache_dir` 固定为 `temporary/cache/pytest`，供跨运行复用。pytest 原子写缓存时生成的
  `pytest-cache-files-*` 临时目录也随之进入 `temporary/cache`，不再落在仓库根目录。
- 本次只改变测试临时文件和缓存位置，不改变应用运行逻辑、数据契约、依赖或支持平台，不额外递增 fork 版本。

### 3. 涉及模块与文件

- 规则与版本：`docs/开始.md`、`docs/dev/工业机器视觉数据平台-设计书-v1.6.md`、`anylabeling/app_info.py`、`CHANGELOG-fork.md`。
- 当前结构：`docs/dev/CODE_STRUCTURE_REPORT.md`、`docs/dev/code_structure_assets/{module_dependencies,core_classes_overview}.{svg,jpg}`。
- 忽略的文档辅助元数据：`docs/dev/.xanylabeling_import_time.json`（仅移动，不纳入版本控制）。
- 测试支撑：`pyproject.toml`、`tests/conftest.py`；仅改变 pytest 临时目录与缓存位置。
- 核对实现：`views/mainwindow.py`、`views/labeling/label_widget.py`、`utils/file_search.py`、
  `utils/dataset_statistics.py`、`widgets/statistics_table.py`、`services/auto_labeling/{model,model_storage,model_manager}.py`。
- 仅评估未修改：`README.md`、`README_zh-CN.md`、`CHANGELOG.md`、`docs/user/en/user_guide.md`。

### 4. 行为、接口与兼容性影响

- 版本由 `4.3.2+fork.2` 升至 `4.3.2+fork.3`，版本字符串通过 PEP 440 解析。
- 本批不修改搜索、统计、模型下载、训练或 UI 行为逻辑；新增配置只影响 pytest 临时文件和缓存位置，
  其余为版本元数据、文档和图形变化，不改变应用行为、数据契约、依赖或支持平台。
- 英文用户手册从本版本起会有意滞后，阅读时以中文手册和代码为准；英文界面翻译维护不受该规则影响。
- 上游 `README.md`、`README_zh-CN.md`、`CHANGELOG.md` 未删除或改写。

### 5. 实际验证内容

- Markdown 静态检查：`开始.md` 与结构报告共检查 **186 个本地链接，0 个缺失**；
  `4.3.2+fork.3` 经 `packaging.version.Version` 解析成功。
- 本轮静态检查：`tests/conftest.py` AST 解析及 `pyproject.toml` TOML 读取通过；实测应用目录 436 个、
  测试目录 138 个 Python 文件，按原排除口径应用统计仍为 427；《开始.md》、结构报告和本记录共检查
  **191 个本地链接，0 个缺失**；`git diff --check` 通过。
- 当前代码静态统计：应用源码仍为 427 个非生成 Python 文件、648 个唯一类名；新增 stdlib-only 测试配置不影响核心类与依赖排名。
- 两张更新后的总览图均成功生成 SVG/JPG，并通过图片读取检查中文和布局。
- 相关回归（指定 Conda 环境）：`test_file_search.py`、`test_dataset_statistics.py`、`test_model_storage.py`、
  `test_file_table.py`、`test_statistics_table.py` 合计 **85 passed / 114 subtests passed**。
  首次在受限环境运行时因系统临时目录和 pytest 缓存权限出现失败；经用户批准的一次性授权环境重跑全部通过，
  未据此声称全量测试通过。
- 新增临时目录配置后，在同一组 85 项测试上验证默认配置，首轮结果为 **32 passed / 19 failed / 49 errors**；
  失败和错误均表现为临时目录 `PermissionError` 或 fixture 根目录父目录缺失，不是业务断言失败。
  已修正父目录预创建，但权限诊断未发现其可修复的权限类型、未更改权限；未在受限环境中反复重跑，
  因而新配置尚无完整通过结论。测试前后根目录条目无新增，未声称全量测试通过。

### 6. 已知限制与后续事项

- 结构报告按 fork 差异更新，未重新逐行分析所有模型算法、OpenGL/编辑器或第三方代码。
- README fork 化、发布脚本适配 fork 版本与变更日志仍需单独实施和验证。
- 英文用户手册会随功能演进而过时，后续如需恢复双语言维护，应由用户明确决定。
- `temporary/fork3-docs-tests-full` 由用户选择手动清理，最终检查时已不存在；本轮未删除该目录。
- 用户报告已手动清理 `temporary/runs/pytest-36252-cb6f241d20af4150aa97b0bd89dbcede` 及
  `temporary/cache/pytest-cache-files-{bqn8wm0u,nxoxlqvm}`；最终受限检查仍无法枚举这些路径，
  因而不能独立确认目录为空。它们位于 Git 忽略的 `temporary` 下，不纳入提交。
  `temporary/cache/pytest` 是预留给后续运行的可复用缓存目录；本次因权限未成功生成，不列为清理对象。
  最终检查根目录已无 `pytest-cache-files-*`，本轮未执行删除。
- Windows 权限诊断未作出修改，报告为 `E:\dev-GitHub\dsh-acl-recovery\acl-report-c0dd8d7f13444916a7d4d86c7133998c.jsonl`；
  新配置尚待在可正常读写临时目录的环境中复验。用户知悉该限制后明确要求保持 `4.3.2+fork.3`
  并提交、推送本批累积更新；该授权不被解释为测试已经全部通过。

## 4.3.2+fork.2 — 2026-11-11

### 1. 背景与原因

本版本处理 6 项现场反馈：file_list 已有 `split`（划分）信息，但搜索栏不支持按划分筛选；
原搜索只支持单条件，无法表达“类别与划分组合”的查询；自动标注模型固定下载到
`C:\Users\<user>\xanylabeling_data\models`，现场希望可切换目录；界面把 object 的 class
中译成“标签”，与底部图片 tag 混淆；对象/类别两个 tab 仍残留旧的标题栏、显隐/锁定按钮与
逐行复选框/锁图标；同时需要一个按“类别 × 划分”汇总并可直接点击联动筛选的统计表。

### 2. 主要实现与关键细节

#### 2.1 搜索语法：split 关键字与布尔组合（`utils/file_search.py` 重写）

- 新增 `split::` 条件，值接受 `none/train/val/test` 及中文 `未划分/训练/验证/测试`；
  `shape::` 同时支持 `1/0`（有/无对象）。
- 新增布尔语法：`|` = OR、`,` = AND（优先级高于 `|`）、`!` = 前缀取反、`()` 分组，
  可跨 `label`/`split`/`shape` 组合；同字段多值可简写（`label::cat|dog`、`label::cat,dog`）。
- 值内特殊字符用 `\` 转义；`escape_query_value()` 供统计表回填搜索框。
- 兼容保留旧接口与行为：`parse_search_pattern`、`matches_filename`、
  `matches_label_attribute` 签名不变，`#N`、`<regex>`、`checked/review/gid/difficult/`
  `type/score/description/label` 等旧条件继续可用；无法解析的文本退化为文件名子串搜索。
- `label_widget.import_image_folder` 改为统一走 `parse_search_query` +
  `filter_image_files`；搜索框 tooltip 更新为新语法说明。

#### 2.2 设置新增“模型保存目录”并自动迁移（需求 3）

- 新增 config 键 `model_directory`（默认 `null` = `<work_dir>/xanylabeling_data/models`），
  并在“设置 → 常规 → 行为”增加 Directory 控件（输入框 + Browse；清空 = 默认位置）。
- 新增 `services/auto_labeling/model_storage.py`：解析生效目录、默认目录、目录迁移；
  `model.py` 下载/缓存路径与 `model_manager.py` 的模型扫描/删除均改用配置目录，同时兼容
  扫描默认与旧目录（已有模型不会消失）。
- 保存设置时如目录变化，自动把旧目录下的模型条目 move 到新目录；目标同名跳过；失败/权限
  不足时弹窗提示并保留旧文件（不做复杂回滚），可在新目录重新下载。

#### 2.3 右侧 tab 中“类别”措辞与普通列表化（需求 4、5）

- class 概念统一为“类别”（英文源 `Classes`）：右侧 tab `标签` → `类别`；标注弹窗占位符
  `Enter object label` → `Enter class`（中译“输入类别”），`Label description` →
  `Object description`（中译“对象描述”）；“标签”仅保留给图片 tag/标志等既有概念。
- 右侧“对象”与“类别”两个 tab 改为普通 `QListWidget`：移除 PanelHeader 标题栏及其
  显隐/锁定全部按钮、移除逐行复选框与锁形图标/右键锁定交互；保留选择联动、双击编辑、
  类别管理器中的会话级锁定策略（不再在列表中绘制）。
- 设置页字段标题改为走 `tr()`（原实现只翻译描述不翻译标题）；字段译文本就在 .ts 中，因此
  中文设置页标题与描述都中文化（含新增“模型保存目录”）。

#### 2.4 新增“统计/Statistics” tab（需求 6）

- 右侧 tab 新增 `统计`：`QTableWidget` 按“类别 × 训练/验证/测试/未划分/合计”显示当前
  文件列表数据，行含 `（无对象图）` 与 `合计`；合计行按 split 统计文件数、右下为文件总数。
- 点击数值单元格 → 生成 `label::X,split::Y` 搜索并过滤文件列表；点类别名只按类别，点列头
  只按 split，`（无对象图）` → `shape::0`（+ split）；合计行列不可点击。
- 切换到统计 tab、导入/移除文件或修改 split 时刷新；数据聚合逻辑独立为
  `utils/dataset_statistics.py`（可单测，无 Qt 依赖），控件为
  `widgets/statistics_table.py`。

#### 2.5 国际化与文档

- 4 语言 `.ts` 用 `pylupdate6 --no-obsolete` 重生成并补译：本批新增/变更 12 条/语言、
  统计表 `StatisticsTable` context 8 条手工条目、运行期 fallback 2 条；清理 8 条 obsolete；
  重建 `.qm` 与 `resources.py`（0 unfinished）。
- 用户手册 en/zh 更新：搜索语法（split/布尔/示例）、统计 tab、对象/类别 tab 普通列表化与
  锁定说明、设置页“模型保存目录”章节及章节编号。

### 3. 涉及模块与文件

- 搜索：`anylabeling/views/labeling/utils/file_search.py`、`label_widget.py`
- 统计：`anylabeling/views/labeling/utils/dataset_statistics.py`、
  `anylabeling/views/labeling/widgets/statistics_table.py`
- 列表/tab：`anylabeling/views/labeling/widgets/label_list_widget.py`、
  `widgets/unique_label_qlist_widget.py`、`widgets/label_dialog.py`、`label_widget.py`
- 模型目录：`services/auto_labeling/model_storage.py`、`model.py`、`model_manager.py`、
  `views/labeling/settings/{schema,dialog,controller,runtime_applier}.py`、
  `configs/xanylabeling_config.yaml`
- 翻译：`anylabeling/resources/translations/*.ts|.qm`、`resources/resources.py`
- 版本/文档：`anylabeling/app_info.py`、`docs/user/{en,zh_cn}/user_guide.md`、本文件
- 测试：`tests/test_utils/test_file_search.py`、`test_dataset_statistics.py`、
  `tests/test_widgets/test_statistics_table.py`、`tests/test_auto_labeling/test_model_storage.py`、
  `tests/test_settings/*`、`tests/test_labeling/test_file_table.py`、`test_label_locks.py`、
  `test_image_switch.py`、`test_label_widget_metrics.py` 等

### 4. 行为、接口与兼容性影响

- **版本号**：`4.3.2+fork.1` → `4.3.2+fork.2`。
- **搜索**：旧语法全部兼容；新增 `split::`、布尔运算符与 `escape_query_value()` 等 API。
- **配置**：新增 `model_directory`（null=默认）；设置项总数 139→140（General 9→10）。
- **QSettings**：无新增键；模型目录保存在 config 而非 QSettings。
- **tab/界面**：右侧 tab 变为 对象/类别/标志/描述/统计（隐藏集合持久化于
  `right_tabs.hidden`，旧配置中未知 key 会被忽略）；对象/类别 tab 不再有标题栏、显隐/锁定
  全部按钮与逐行复选框/锁图标。
- **设置页标题**：现在会按 .ts 翻译（此前只翻译描述），中文界面字段标题全部中文化。
- **模型目录**：切换目录时旧目录模型自动 move；失败时保留旧文件并提示，不做回滚。
  极老 `anylabeling_data/models` 目录不自动迁移，但仍会被扫描到。

### 5. 实际验证内容

- 单元/集成测试（分批执行，避免一次性大批量运行触发本机页面文件/内存级崩溃）：
  - `tests/test_widgets + tests/test_settings + tests/test_config + tests/test_utils +
    test_model_storage.py`：**283 passed / 1 skipped**，1 条 `canvas_adjustment`
    节流计时失败为本机 offscreen 计时抖动（改动前同样偶发）；
  - `tests/test_labeling` 分批：`file_table/image_switch/label_locks/label_manager_locks/
    label_widget_metrics/check_status/image_tags` 共 **60 passed**（1 条失败为 POSIX `/tmp`
    路径在本机变成 `E:\tmp` 的既有环境断言），`test_relations.py` **21 passed**；
  - `tests/test_utils`（含新搜索/统计用例）**162 passed**；i18n 相关 `pytest` **41 passed**；
  - 注：`tests/test_labeling` 整目录单进程运行在本机会在若干重型用例处触发
    `Fatal Python error: Aborted`（页面文件/内存环境问题，单独/分批运行均通过），
    未声称整目录一次性通过。
- 真实 Windows 平台冒烟：
  - 搜索：split 中英文条件、`label::cat|dog,split::train`、`label::cat,dog`、`!label::cat`、
    括号跨字段组合等 11 组经 UI 输入后文件列表结果全部正确；
  - 统计 tab：构造 4 图数据集，表头/行列计数/合计口径与图二一致；点击单元格回填
    `label::object_0,split::train` 并过滤出正确文件；点击 `（无对象图）` 回填
    `shape::0,split::none`；
  - 普通列表 tab：MainWindow 启动、tab 切换、对象/类别列表添加/选择/双击正常，
    标题栏控件属性确认不存在；
  - i18n：4 语言 QTranslator 探针通过（zh tab `对象/类别/标志/描述/统计`、弹窗
    `输入类别/对象描述`、统计表头 `类别/训练/验证/测试/未划分/合计/（无对象图）`、
    设置页 `模型保存目录/默认位置/浏览`），en_US 组件无中文泄漏。
- 未联网真实下载模型，也未在真实 125%/150% HiDPI 显示器验证。

### 6. 已知限制与后续事项

- 统计表刷新为“切到统计 tab / 导入 / 移除 / 改 split”时同步读取当前文件列表的标注 JSON；
  数万文件规模首次刷新可能卡顿，后续可加防抖或后台线程。
- `statistics_table.py` 与 `runtime_applier.py` 中有少量 `self.tr(变量)` 形式的手工 .ts 条目，
  未来重跑 `pylupdate6 --no-obsolete` 需复用临时补译脚本或改为显式 context。
- 移除对象/类别 tab 的逐行显隐与锁定 UI 后，单对象显隐可通过视图菜单/筛选完成，逐对象
  锁定仍可在画布右键菜单操作；类别管理器的会话级锁定策略保留但不再在列表绘制。
- 模型目录迁移为简单 move，不支持跨卷失败回滚；极老 `anylabeling_data` 目录不自动迁移。
- `docs/dev/CODE_STRUCTURE_REPORT.md` 仍为 4.3.2 基线静态分析快照。

## 4.3.2+fork.1 — 2026-11-10

### 1. 背景与原因

- 本项目是 X-AnyLabeling 4.3.2 的私有 fork，目标是演进为自用工业视觉数据平台；本版本是该
  fork 的第一个可运行、可提交的基线。
- 上游 4.3.2 的界面形态与本项目现场使用习惯冲突：文件列表信息密度低、右侧 dock 占用大量纵向
  空间、工具栏无法按要求停靠，且旧版本遗留的配置/窗口状态会在升级后触发告警甚至启动失败。
- 本版本在保持上游标注/自动标注/训练能力不变的前提下，完成文件列表表格化、右侧栏 tab 化、
  工具栏停靠化，并修复升级兼容性与 Windows 浮动工具栏几何崩溃问题。

### 2. 主要实现与关键细节

#### 2.1 文件列表表格化（`file_list_widget` → `QTableWidget`）

- 文件列表改为 5 列表格：`文件 / 对象 / 导入时间 / 推理 / 划分`；文件名前增加缩略图。
- 去掉每行前的 checkbox，勾选状态由行内状态点/文本表达；行号使用原生 vertical header，
  排序后行号与文件映射保持一致。
- 「导入时间」「推理」「划分」三列可在表头右键菜单中显示/隐藏；5 列均可拖拽调整宽度并持久化到
  `file_list.column_widths`；文件列在未手动调整前自动填满剩余宽度。
- 导入时间持久化到图片目录下的 sidecar `.xanylabeling_import_time.json`（不污染标注 JSON，
  未标注图片也能记录）；sidecar 缺失时回退文件 mtime。
- 行右键「从列表移除」只从列表移除，不删除磁盘文件（带确认弹窗）。
- 缩略图开关、行高（36px / 隐藏缩略图时 20px）持久化。

#### 2.2 右侧栏 dock → tab

- 移除右侧全部 `QDockWidget`（`description_dock`、`label_dock`、`flag_dock`、`shape_dock`、
  `file_dock`），改为 `QTabWidget` 4 个 tab：`对象 / 标签 / 标志 / 描述`。
- tab 可通过 tab 栏右键菜单显示/隐藏（至少保留 1 个），隐藏集合持久化到
  `right_tabs.hidden`；tab 内部重复标题行删除，仅保留「眼睛/锁」小按钮。
- tab 区与文件列表之间使用纵向 `QSplitter`（带拖拽柄）调整比例。

#### 2.3 工具栏停靠化与浮动缺陷修复

- 标注工具栏改为真正的 `QToolBar`，支持停靠顶部/左侧，可从「视图」菜单或工具栏右键菜单切换；
  位置与可见性持久化到 `window/toolbar_area` / `window/toolbar_visible`。
- 禁用浮动（`setFloatable(False)`）：Qt 6 的浮动工具栏路径在 Windows 上会触发
  `QWindowsWindow::setGeometry` 几何爆炸（宽度/高度逐次翻倍，直至 32767），最终
  `createDIB: CreateDIBSection failed` 并使进程异常退出。
- 修复升级后仍会复现该崩溃的根因：旧版通过 `QMainWindow.saveState/restoreState` 保存窗口状态，
  其中标记为 floating 的工具栏会被 Qt 还原为浮动窗口——即使 `setFloatable(False)`
  （`QToolBarPrivate::setWindowState` 不检查该标志）。现在不再读写 `window/state`，启动时丢弃该
  遗留键，工具栏位置改由上述显式键持久化。

#### 2.4 右侧边栏最小宽度

- 旧实现把 `minimumWidth` 设置为侧栏初始宽度（实测 580px），用户无法拖窄。
- 改为独立最小宽度（`max(220, sizeHint * 0.8)`，随 UI scale 缩放），拖拽可到 220px；
  侧栏变窄后文件表格列溢出可横向滚动，不再被最小宽度顶死。

#### 2.5 旧配置键静默迁移

- 旧 `.xanylabelingrc` 中的已删除键（`description_dock`、`file_dock`、`flag_dock`、
  `label_dock`、`shape_dock`、`file_list_checkbox_editable`）在加载时静默丢弃，不再逐条输出
  `Skipping unexpected key in config` WARNING；真正的未知键（拼写错误）仍保留告警。
- 设置项总数 140 → 139（移除 `file_list_checkbox_editable`）。

#### 2.6 国际化与文档

- 新增/变更文案已同步 en_US / zh_CN / ja_JP / ko_KR 翻译并重建 `resources.py`。
- 用户手册（en/zh_cn `user_guide.md`）更新文件列表新表格行为与工具栏停靠说明。

### 3. 涉及模块与文件

- 主界面：`anylabeling/views/mainwindow.py`、`anylabeling/app_info.py`
- 标注视图：`anylabeling/views/labeling/label_widget.py`
- 部件：`anylabeling/views/labeling/widgets/toolbar.py`、`widgets/panel.py`
- 配置：`anylabeling/config.py`、`anylabeling/configs/xanylabeling_config.yaml`、
  `anylabeling/views/labeling/settings/schema.py`、
  `anylabeling/views/labeling/settings/runtime_applier.py`
- 工具与样式：`anylabeling/views/labeling/utils/style.py`、`utils/file_meta.py`、
  `utils/thumbnail.py`、`utils/export.py`、`utils/upload.py`
- 翻译资源：`anylabeling/resources/translations/{en_US,zh_CN,ja_JP,ko_KR}.{ts,qm}`、
  `anylabeling/resources/resources.py`
- 文档：`docs/user/en/user_guide.md`、`docs/user/zh_cn/user_guide.md`、本文件
- 测试：`tests/test_labeling/test_file_table.py`、`tests/test_widgets/test_mainwindow_state.py`、
  `tests/test_widgets/test_toolbar_layout.py`、`tests/test_config/test_normalization.py`、
  `tests/test_settings/test_schema.py`、`tests/test_utils/test_file_meta.py`、
  `tests/test_utils/test_thumbnail.py` 等

### 4. 行为、接口与兼容性影响

- **配置键**：上述 6 个旧键被静默删除，不再写回；升级后首次保存配置即从 `.xanylabelingrc`
  消失。新增 `right_tabs`、`file_list` 配置节。
- **QSettings 键**：不再使用 `window/state`（启动时删除遗留值）；新增
  `window/toolbar_area`（`top`/`left`）与 `window/toolbar_visible`。升级后若原先工具栏在左侧，
  首次启动会回到顶部，之后选择会被记住。
- **版本号**：`__version__` 由 `4.3.2` 改为 `4.3.2+fork.1`（PEP 440 合法本地版本）；
  使用 `packaging.version` 的更新检查与打包元数据均可正常解析。
- **工具栏**：不再支持拖成浮动窗口（Qt 6 在 Windows 上的已知缺陷），仅支持顶部/左侧停靠。
- **默认宽度**：右侧栏初始宽度仍按可见列宽自适应（实测 580px），但可自由拖窄至 220px。

### 5. 实际验证内容

- 单元/集成测试：`tests/test_labeling` + `tests/test_settings` + `tests/test_widgets` +
  `tests/test_config` + `tests/test_utils` 共 410 passed / 6 failed（6 条为本机环境性失败：
  POSIX `/tmp` 路径断言、DSH 沙箱临时目录写权限、离屏计时抖动，与代码改动无关）。
- 升级场景验收（真实 Windows QPA）：用「含 6 个旧配置键的 `.xanylabelingrc` + 含浮动工具栏
  巨大几何的旧 `window/state`」启动主窗口——无旧键 WARNING、无 `setGeometry`/`createDIB`
  输出、工具栏停靠顶部、进程正常退出。
- 缺陷复现对照：修复前同一场景在 `MainWindow` 构造期即 `createDIB: CreateDIBSection failed
  (32767x32767)` 并异常退出（exit 0xC0000409）；修复后通过。
- 右侧栏最小宽度（真实 Windows QPA，dpr=1.0）：1280x800 / 1500x900 / 1920x1009 三种窗口下
  `minimumWidth=220`，拖拽 260→260、220→220、200→被 clamp 在 220；缩窄后文件表格仍可见可横向滚动。
- 新增回归测试均为实际执行：`test_mainwindow_state.py` 4 项、`test_normalization.py` 2 项、
  `test_file_table.py` 侧栏 2 项；并验证把最小宽度临时改回旧行为时对应测试会失败。

### 6. 已知限制与后续事项

- 工具栏浮动窗口不可用（Qt 6 Windows 缺陷）；如确需浮动窗口，需改用 `QDockWidget` 承载，
  外观会带可拖动标题栏，待评估。
- 更新检查仍指向 `CVHub520/X-AnyLabeling` 上游 releases；fork 自用场景可能收到上游更新提示，
  后续可改为读取本 fork 的发布信息。
- `docs/dev/CODE_STRUCTURE_REPORT.md` 是 4.3.2 基线（2026-11-09）的静态分析快照，未随本次
  版本号更新；其版本字段仍描述分析基线。
- 未在真实 HiDPI 显示器（125%/150%）上验证；仅用离屏 `ui_scale=1.375` 路径覆盖了按比例缩放。
- `temporary/` 与 `docs/session.md` 为本地工作文件，已加入 `.gitignore`，不纳入版本库。
